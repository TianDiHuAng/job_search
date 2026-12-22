"""Authenticated crawler session, preference, task, event (SSE) and job APIs.

All endpoints are scoped to the bearer-authenticated user. Task status changes
delegate to :class:`CrawlRepository`, which owns the legal state machine; this
module never re-implements lifecycle rules. Session login uses the injected
browser provider and never returns cookie/storage values. The SSE stream is
authorized with the same bearer token (never a JWT query parameter) and is
authorized against the specific task owner.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.crawler.browser import BrowserProviderError, BrowserSessionProvider
from app.crawler.repository import CrawlRepository
from app.crawler.types import LoginState, SiteId
from app.db import get_session
from app.deps import get_current_user
from app.models import CrawlTask, CrawlTaskEvent, Job, JobPreference, SiteSession, User
from app.security import decode_token

router = APIRouter(prefix="/api", tags=["crawler"])

_SUPPORTED_SITES = {site.value for site in SiteId}
_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
_ACTIVE_STATUSES = {"queued", "running"}
# A paused task still owns the (user, site) slot: creating a second active task
# for the same user/site is rejected so a later resume cannot collide with it on
# the partial unique index uq_crawl_task_active_user_site.
_BLOCKING_STATUSES = {"queued", "running", "paused"}
_EVENT_KIND = re.compile(r"[^A-Za-z0-9_-]")
_UNSET = object()

# Bounds for crawl ``filters`` JSON so a caller cannot persist an unbounded or
# deeply nested blob.
_FILTERS_MAX_BYTES = 8192
_FILTERS_MAX_DEPTH = 5
_FILTERS_MAX_ITEMS = 100


@dataclass(frozen=True)
class SseLimits:
    """Injectable SSE resource bounds (module-level default; tests override)."""

    poll_interval: float = 0.5
    heartbeat_interval: float = 15.0
    idle_timeout: float = 30.0
    max_lifetime: float = 300.0


sse_limits = SseLimits()

# Safe, fixed error messages. They never echo task/session internals.
_ERR_SESSION_NOT_READY = "Site session is not ready."
_ERR_ACTIVE_EXISTS = "An active crawl task already exists for this site."
_ERR_BROWSER_UNAVAILABLE = "Browser session is unavailable."
_ERR_TASK_NOT_FOUND = "Crawl task not found."
_ERR_JOB_NOT_FOUND = "Job not found."
_ERR_SITE_UNSUPPORTED = "Unsupported site."
_ERR_LOGIN_FLOW_NOT_FOUND = "Login flow not found."


# ---------------------------------------------------------------------------
# Provider / repository dependencies (overridable in tests)
# ---------------------------------------------------------------------------

_provider: Any | None = None


def _provider_from_env() -> Any:
    """Build the browser provider selected by the deployment environment.

    In a container the API has no headed display or browser profile, so login
    must be served by the separate browser service. When ``BROWSER_SERVICE_URL``
    is set the authenticated browser-service provider is used; if
    ``BROWSER_WORKER_TOKEN`` is missing we fail closed rather than silently
    falling back to the local headed provider (which cannot run in the API
    container and would turn login into a 503). Only when
    ``BROWSER_SERVICE_URL`` is *not* set do we use the local provider for direct
    (non-compose) development.
    """
    service_url = (os.getenv("BROWSER_SERVICE_URL") or "").strip()
    worker_token = (os.getenv("BROWSER_WORKER_TOKEN") or "").strip()
    if service_url:
        if not worker_token:
            raise BrowserProviderError(
                "BROWSER_WORKER_TOKEN is required when BROWSER_SERVICE_URL is set."
            )
        from app.crawler.browser_remote import BrowserServiceLoginProvider

        return BrowserServiceLoginProvider(service_url, worker_token)
    return BrowserSessionProvider()


def get_browser_provider() -> Any:
    """Return the process-wide browser provider, created lazily."""
    global _provider
    if _provider is None:
        _provider = _provider_from_env()
    return _provider


def get_crawl_repository(session: Session = Depends(get_session)) -> CrawlRepository:
    """Bind the shared request session to the crawler repository."""
    return CrawlRepository(session)


def get_session_factory() -> Any:
    """Return a factory for short-lived sessions (overridable in tests).

    SSE polling must not hold the request-scoped session for the whole stream,
    so each poll opens and closes its own session from this factory.
    """
    from app.db import SessionLocal

    return SessionLocal


_stream_bearer = HTTPBearer(auto_error=False)


def _stream_unauthorized() -> HTTPException:
    # Mirrors app.deps._unauthorized so the 401 contract is identical.
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_stream_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_stream_bearer),
    session_factory: Any = Depends(get_session_factory),
) -> int:
    """Authenticate an SSE request without holding a session for the stream.

    The bearer token is decoded directly (same rules as ``get_current_user``)
    and the user is verified with a session opened and closed immediately,
    before ``StreamingResponse`` is returned. The endpoint then uses only the
    integer id and per-poll short-lived sessions.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _stream_unauthorized() from None
    try:
        payload = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise _stream_unauthorized() from None
    sub = payload.get("sub")
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        raise _stream_unauthorized() from None
    with session_factory() as session:
        user = session.get(User, user_id)
    if user is None:
        raise _stream_unauthorized() from None
    return user_id


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    site: str
    status: str
    last_error: str | None = None
    updated_at: datetime | None = None


class LoginFlowOut(BaseModel):
    flow_id: str
    state: str
    message: str | None = None


class PreferenceIn(BaseModel):
    target_roles: list[str] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)
    salary_min: int | None = None
    salary_max: int | None = None
    job_type: str | None = None
    experience_level: str | None = None
    degree: str | None = None
    remote_ok: bool = False

    @model_validator(mode="after")
    def _salary_range(self) -> "PreferenceIn":
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("salary_min must be less than or equal to salary_max")
        return self


class PreferenceOut(BaseModel):
    target_roles: list[str]
    cities: list[str]
    salary_min: int | None
    salary_max: int | None
    job_type: str | None
    experience_level: str | None
    degree: str | None
    remote_ok: bool
    updated_at: datetime | None = None


class CrawlParamsIn(BaseModel):
    keywords: list[str] = Field(default_factory=list)
    cities: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=1, ge=1, le=100)
    filters: dict[str, Any] = Field(default_factory=dict)

    @field_validator("filters")
    @classmethod
    def _bounded_filters(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            raise ValueError("filters must be JSON-serializable") from None
        if len(serialized.encode("utf-8")) > _FILTERS_MAX_BYTES:
            raise ValueError("filters is too large")
        _check_json_bounds(value)
        return value


class CrawlTaskCreate(BaseModel):
    site: str = Field(min_length=1, max_length=64)
    params: CrawlParamsIn = Field(default_factory=CrawlParamsIn)


class CrawlTaskOut(BaseModel):
    id: int
    site: str
    status: str
    params: dict[str, Any]
    checkpoint: dict[str, Any]
    progress: dict[str, Any]
    stats: dict[str, Any]
    error_code: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class JobOut(BaseModel):
    id: int
    site: str
    external_id: str | None = None
    url: str
    title: str
    company: str
    company_info: str | None = None
    city: str | None = None
    salary_text: str | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    salary_unit: str | None = None
    experience_text: str | None = None
    exp_level: str | None = None
    degree_text: str | None = None
    degree_level: str | None = None
    tags: list[str] = Field(default_factory=list)
    jd: str | None = None
    detail: dict[str, Any] | None = None
    source: str | None = None
    crawled_at: datetime
    created_at: datetime
    updated_at: datetime


class JobPage(BaseModel):
    items: list[JobOut]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _require_site(site: str) -> str:
    if site not in _SUPPORTED_SITES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_ERR_SITE_UNSUPPORTED)
    return site


def _bounded_list(values: list[str], *, limit: int, size: int) -> list[str]:
    result: list[str] = []
    for value in values[:limit]:
        if not isinstance(value, str):
            continue
        text = " ".join(value.split())[:size]
        if text:
            result.append(text)
    return result


def _safe_text(value: Any, *, size: int = 200) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())[:size]
    return text or None


def _task_out(task: CrawlTask) -> CrawlTaskOut:
    return CrawlTaskOut(
        id=task.id,
        site=task.site,
        status=task.status,
        params=task.params or {},
        checkpoint=task.checkpoint or {},
        progress=task.progress or {},
        stats=task.stats or {},
        error_code=task.error_code,
        error_message=task.error_message,
        created_at=task.created_at,
        updated_at=task.updated_at,
        started_at=task.started_at,
        finished_at=task.finished_at,
    )


def _job_out(job: Job) -> JobOut:
    # ``raw`` is deliberately omitted: it is internal structured data and must
    # never cross the API boundary (no raw HTML/credentials).
    detail = job.raw.get("detail") if isinstance(job.raw, dict) else None
    return JobOut(
        id=job.id,
        site=job.site,
        external_id=job.external_id,
        url=job.url,
        title=job.title,
        company=job.company,
        company_info=job.company_info,
        city=job.city,
        salary_text=job.salary_text,
        salary_min=job.salary_min,
        salary_max=job.salary_max,
        salary_unit=job.salary_unit,
        experience_text=job.experience_text,
        exp_level=job.exp_level,
        degree_text=job.degree_text,
        degree_level=job.degree_level,
        tags=job.tags or [],
        jd=job.jd,
        detail=detail if isinstance(detail, dict) else None,
        source=job.source,
        crawled_at=job.crawled_at,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def _owned_task(session: Session, task_id: int, user_id: int) -> CrawlTask:
    task = session.exec(
        select(CrawlTask).where(CrawlTask.id == task_id, CrawlTask.user_id == user_id)
    ).first()
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_TASK_NOT_FOUND)
    return task


def _upsert_session(
    session: Session,
    user_id: int,
    site: str,
    *,
    state: str,
    storage_ref: Any = _UNSET,
    last_error: Any = _UNSET,
) -> SiteSession:
    row = session.exec(
        select(SiteSession).where(SiteSession.user_id == user_id, SiteSession.site == site)
    ).first()
    now = datetime.now(timezone.utc)
    if row is None:
        row = SiteSession(
            user_id=user_id,
            site=site,
            status=state,
            storage_ref=None if storage_ref is _UNSET else storage_ref,
            last_error=None if last_error is _UNSET else last_error,
        )
        session.add(row)
    else:
        row.status = state
        if storage_ref is not _UNSET:
            row.storage_ref = storage_ref
        if last_error is not _UNSET:
            row.last_error = last_error
        row.updated_at = now
    session.commit()
    session.refresh(row)
    return row


def _contains(column: Any, term: str) -> Any:
    return func.lower(column).contains(term.casefold(), autoescape=True)


def _check_json_bounds(value: Any, depth: int = 0) -> None:
    """Reject overly deep or wide filter JSON before it is persisted."""
    if depth > _FILTERS_MAX_DEPTH:
        raise ValueError("filters is nested too deeply")
    if isinstance(value, dict):
        if len(value) > _FILTERS_MAX_ITEMS:
            raise ValueError("filters has too many keys")
        for item in value.values():
            _check_json_bounds(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        if len(value) > _FILTERS_MAX_ITEMS:
            raise ValueError("filters has too many items")
        for item in value:
            _check_json_bounds(item, depth + 1)
    elif isinstance(value, str) and len(value) > 2000:
        raise ValueError("filters value is too long")


def _login_payload(flow: Any) -> LoginFlowOut:
    """Select only fields allowed to cross the API boundary (never storage/cookies)."""
    return LoginFlowOut(
        flow_id=flow.flow_id,
        state=flow.state.value,
        message=(
            "Browser session could not be checked safely."
            if flow.state is LoginState.ERROR
            else None
        ),
    )


# ---------------------------------------------------------------------------
# Site sessions + human-in-the-loop login
# ---------------------------------------------------------------------------


@router.get("/site-sessions", response_model=list[SessionOut])
def list_site_sessions(
    site: str | None = None,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[SessionOut]:
    # Optional ``site`` filter mirrors the frontend ``listSiteSessions(site?)``
    # contract: when provided it must be a supported site (a fixed 400 otherwise)
    # and only that site's status row is returned; when omitted every supported
    # site is listed, exactly as before.
    if site is not None:
        _require_site(site)
        targets = [site]
    else:
        targets = sorted(_SUPPORTED_SITES)
    rows = {
        row.site: row
        for row in session.exec(
            select(SiteSession).where(SiteSession.user_id == current_user.id)
        ).all()
    }
    result: list[SessionOut] = []
    for site_id in targets:
        row = rows.get(site_id)
        if row is None:
            result.append(
                SessionOut(
                    site=site_id,
                    status="needs_login",
                    last_error=None,
                    updated_at=None,
                )
            )
        else:
            result.append(
                SessionOut(
                    site=row.site,
                    status=row.status,
                    last_error=row.last_error,
                    updated_at=row.updated_at,
                )
            )
    return result


@router.post("/site-sessions/{site}/login", response_model=LoginFlowOut)
async def begin_site_login(
    site: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    provider: Any = Depends(get_browser_provider),
) -> LoginFlowOut:
    _require_site(site)
    try:
        flow = await provider.begin_login(str(current_user.id), site)
    except BrowserProviderError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_ERR_BROWSER_UNAVAILABLE)
    _upsert_session(session, current_user.id, site, state="needs_login", last_error=None)
    return _login_payload(flow)


@router.get("/site-sessions/{site}/login/{flow_id}", response_model=LoginFlowOut)
async def read_site_login(
    site: str,
    flow_id: str,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    provider: Any = Depends(get_browser_provider),
) -> LoginFlowOut:
    _require_site(site)
    try:
        flow = await provider.get_login_flow(str(current_user.id), flow_id)
    except BrowserProviderError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_LOGIN_FLOW_NOT_FOUND)

    # A flow id is only valid for the site it was issued for; never let a
    # flow for one site be read (or mark a session ready) under another site.
    if getattr(flow, "site", None) != site:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_LOGIN_FLOW_NOT_FOUND)

    if flow.state is LoginState.READY:
        try:
            storage_ref = provider.storage_ref_for_flow(str(current_user.id), flow_id)
        except BrowserProviderError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_ERR_BROWSER_UNAVAILABLE
            )
        _upsert_session(
            session, current_user.id, site, state="ready", storage_ref=storage_ref, last_error=None
        )
    elif flow.state is LoginState.EXPIRED:
        _upsert_session(
            session,
            current_user.id,
            site,
            state="expired",
            last_error="The site session expired. Please sign in again.",
        )
    elif flow.state is LoginState.ERROR:
        _upsert_session(
            session,
            current_user.id,
            site,
            state="error",
            last_error="Browser session could not be checked safely.",
        )
    else:
        _upsert_session(session, current_user.id, site, state="needs_login", last_error=None)

    return _login_payload(flow)


# ---------------------------------------------------------------------------
# Preferences
# ---------------------------------------------------------------------------


def _preference_out(row: JobPreference | None) -> PreferenceOut:
    if row is None:
        return PreferenceOut(
            target_roles=[],
            cities=[],
            salary_min=None,
            salary_max=None,
            job_type=None,
            experience_level=None,
            degree=None,
            remote_ok=False,
            updated_at=None,
        )
    return PreferenceOut(
        target_roles=row.target_roles or [],
        cities=row.cities or [],
        salary_min=row.salary_min,
        salary_max=row.salary_max,
        job_type=row.job_type,
        experience_level=row.experience_level,
        degree=row.degree,
        remote_ok=row.remote_ok,
        updated_at=row.updated_at,
    )


@router.get("/preferences", response_model=PreferenceOut)
def get_preferences(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> PreferenceOut:
    row = session.exec(
        select(JobPreference).where(JobPreference.user_id == current_user.id)
    ).first()
    return _preference_out(row)


@router.put("/preferences", response_model=PreferenceOut)
def put_preferences(
    payload: PreferenceIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> PreferenceOut:
    row = session.exec(
        select(JobPreference).where(JobPreference.user_id == current_user.id)
    ).first()
    if row is None:
        row = JobPreference(user_id=current_user.id)
    row.target_roles = _bounded_list(payload.target_roles, limit=50, size=100)
    row.cities = _bounded_list(payload.cities, limit=50, size=100)
    row.salary_min = payload.salary_min
    row.salary_max = payload.salary_max
    row.job_type = _safe_text(payload.job_type, size=40)
    row.experience_level = _safe_text(payload.experience_level, size=40)
    row.degree = _safe_text(payload.degree, size=40)
    row.remote_ok = bool(payload.remote_ok)
    row.updated_at = datetime.now(timezone.utc)
    session.add(row)
    session.commit()
    session.refresh(row)
    return _preference_out(row)


# ---------------------------------------------------------------------------
# Crawl tasks
# ---------------------------------------------------------------------------


@router.post("/crawl-tasks", response_model=CrawlTaskOut, status_code=status.HTTP_201_CREATED)
def create_crawl_task(
    payload: CrawlTaskCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> CrawlTaskOut:
    site = _require_site(payload.site)

    ready = session.exec(
        select(SiteSession).where(
            SiteSession.user_id == current_user.id,
            SiteSession.site == site,
            SiteSession.status == "ready",
        )
    ).first()
    if ready is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ERR_SESSION_NOT_READY)

    active = session.exec(
        select(CrawlTask).where(
            CrawlTask.user_id == current_user.id,
            CrawlTask.site == site,
            CrawlTask.status.in_(tuple(_BLOCKING_STATUSES)),
        )
    ).first()
    if active is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ERR_ACTIVE_EXISTS)

    params = {
        "keywords": _bounded_list(payload.params.keywords, limit=20, size=200),
        "cities": _bounded_list(payload.params.cities, limit=20, size=200),
        "max_pages": payload.params.max_pages,
        "filters": payload.params.filters,
    }
    task = CrawlTask(user_id=current_user.id, site=site, status="queued", params=params)
    session.add(task)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ERR_ACTIVE_EXISTS)
    session.refresh(task)
    return _task_out(task)


@router.get("/crawl-tasks", response_model=list[CrawlTaskOut])
def list_crawl_tasks(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    limit: int = 50,
    offset: int = 0,
) -> list[CrawlTaskOut]:
    limit = max(1, min(200, int(limit)))
    offset = max(0, int(offset))
    tasks = session.exec(
        select(CrawlTask)
        .where(CrawlTask.user_id == current_user.id)
        .order_by(CrawlTask.created_at.desc(), CrawlTask.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [_task_out(task) for task in tasks]


@router.get("/crawl-tasks/{task_id}", response_model=CrawlTaskOut)
def get_crawl_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> CrawlTaskOut:
    return _task_out(_owned_task(session, task_id, current_user.id))


_TRANSITION_PAST = {"pause": "paused", "resume": "resumed", "cancel": "cancelled"}


def _transition(
    action: str,
    task_id: int,
    current_user: User,
    session: Session,
    repository: CrawlRepository,
) -> CrawlTaskOut:
    _owned_task(session, task_id, current_user.id)
    try:
        changed = getattr(repository, f"{action}_task")(task_id)
    except IntegrityError:
        # Resuming a paused task while another active task exists for the same
        # user/site violates the partial unique index; report a fixed 409 rather
        # than leaking a 500.
        session.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_ERR_ACTIVE_EXISTS)
    if not changed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Crawl task cannot be {_TRANSITION_PAST[action]} in its current state.",
        )
    session.expire_all()
    task = session.get(CrawlTask, task_id)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_TASK_NOT_FOUND)
    return _task_out(task)


@router.post("/crawl-tasks/{task_id}/pause", response_model=CrawlTaskOut)
def pause_crawl_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    repository: CrawlRepository = Depends(get_crawl_repository),
) -> CrawlTaskOut:
    return _transition("pause", task_id, current_user, session, repository)


@router.post("/crawl-tasks/{task_id}/resume", response_model=CrawlTaskOut)
def resume_crawl_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    repository: CrawlRepository = Depends(get_crawl_repository),
) -> CrawlTaskOut:
    return _transition("resume", task_id, current_user, session, repository)


@router.post("/crawl-tasks/{task_id}/cancel", response_model=CrawlTaskOut)
def cancel_crawl_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    repository: CrawlRepository = Depends(get_crawl_repository),
) -> CrawlTaskOut:
    return _transition("cancel", task_id, current_user, session, repository)


# ---------------------------------------------------------------------------
# SSE task events
# ---------------------------------------------------------------------------


def _last_event_id(request: Request) -> int:
    raw = request.headers.get("last-event-id")
    if raw is None:
        raw = request.query_params.get("last_event_id")
    try:
        value = int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        return 0
    return max(0, value)


def _format_event(event: CrawlTaskEvent) -> str:
    kind = _EVENT_KIND.sub("", event.kind) or "message"
    data = json.dumps(
        {
            "sequence": event.sequence,
            "kind": event.kind,
            "message": event.message,
            "payload": event.payload or {},
            "created_at": event.created_at.isoformat() if event.created_at else None,
        },
        ensure_ascii=False,
        default=str,
    )
    return f"id: {event.sequence}\nevent: {kind}\ndata: {data}\n\n"


def _collect_events(
    session: Session, task_id: int, last_sequence: int
) -> tuple[list[str], int, str | None]:
    rows = session.exec(
        select(CrawlTaskEvent)
        .where(CrawlTaskEvent.task_id == task_id, CrawlTaskEvent.sequence > last_sequence)
        .order_by(CrawlTaskEvent.sequence)
    ).all()
    chunks = [_format_event(row) for row in rows]
    if rows:
        last_sequence = rows[-1].sequence
    task = session.get(CrawlTask, task_id)
    task_status = task.status if task is not None else None
    # Release the read transaction so later polls observe new committed events.
    session.rollback()
    return chunks, last_sequence, task_status


@router.get("/crawl-tasks/{task_id}/events")
async def stream_crawl_task_events(
    task_id: int,
    request: Request,
    user_id: int = Depends(get_stream_user_id),
    session_factory: Any = Depends(get_session_factory),
) -> StreamingResponse:
    # Authorize against the specific task owner with a short-lived session, then
    # never hold a request-scoped session for the lifetime of the stream.
    with session_factory() as check_session:
        _owned_task(check_session, task_id, user_id)
    last_sequence = _last_event_id(request)
    limits = sse_limits

    def _drain() -> tuple[list[str], int, str | None]:
        with session_factory() as poll_session:
            return _collect_events(poll_session, task_id, last_sequence)

    async def generate() -> Any:
        nonlocal last_sequence
        loop = asyncio.get_running_loop()
        started = loop.time()
        last_activity = started
        last_heartbeat = started
        while True:
            chunks, new_sequence, task_status = await asyncio.to_thread(_drain)
            now = loop.time()
            last_sequence = new_sequence
            if chunks:
                last_activity = now
                for chunk in chunks:
                    yield chunk
            if task_status is None or task_status in _TERMINAL_STATUSES:
                # Drain any events committed together with the terminal status.
                trailing, new_sequence, _ = await asyncio.to_thread(_drain)
                if trailing:
                    last_sequence = new_sequence
                    for chunk in trailing:
                        yield chunk
                return
            if now - last_heartbeat >= limits.heartbeat_interval:
                last_heartbeat = now
                yield ": keep-alive\n\n"
            if now - last_activity >= limits.idle_timeout:
                yield 'event: idle\ndata: {"reason":"idle"}\n\n'
                return
            if now - started >= limits.max_lifetime:
                yield 'event: timeout\ndata: {"reason":"max_lifetime"}\n\n'
                return
            remaining = limits.max_lifetime - (loop.time() - started)
            await asyncio.sleep(max(0.0, min(limits.poll_interval, remaining)))

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


# ---------------------------------------------------------------------------
# Job pool
# ---------------------------------------------------------------------------


@router.get("/jobs", response_model=JobPage)
def list_jobs(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    site: str | None = None,
    title: str | None = None,
    company: str | None = None,
    location: str | None = None,
    limit: int = 20,
    offset: int = 0,
) -> JobPage:
    limit = max(1, min(100, int(limit)))
    offset = max(0, int(offset))

    conditions = [Job.user_id == current_user.id]
    if site:
        site_value = _safe_text(site, size=64)
        if site_value:
            conditions.append(Job.site == site_value)
    for column, raw_term in ((Job.title, title), (Job.company, company), (Job.city, location)):
        if raw_term:
            term = _safe_text(raw_term, size=100)
            if term:
                conditions.append(_contains(column, term))

    total = session.exec(select(func.count(Job.id)).where(*conditions)).one()
    rows = session.exec(
        select(Job)
        .where(*conditions)
        .order_by(Job.created_at.desc(), Job.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return JobPage(
        items=[_job_out(row) for row in rows],
        total=int(total or 0),
        limit=limit,
        offset=offset,
    )


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(
    job_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> JobOut:
    job = session.exec(
        select(Job).where(Job.id == job_id, Job.user_id == current_user.id)
    ).first()
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_JOB_NOT_FOUND)
    return _job_out(job)
