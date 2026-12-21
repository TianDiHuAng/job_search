"""Authenticated, user-scoped application tracking APIs (M6 kanban).

All routes live under ``/api``, are bearer-authenticated and scoped to the caller.
Creating an application is idempotent per ``(user, job)``; cross-user or absent
jobs, resumes and applications always return a fixed ``404`` so a caller cannot
probe another user's data. An unknown or blocked status move is a fixed ``422``.

``ApplicationOut`` is an explicit allow-list: the application's own scalar fields,
a compact job summary (``id, title, company, city, url, site``), an optional match
score and the status timeline. It never exposes raw job fields (``raw``, ``jd``,
salary text, etc.), LLM keys, or credentials.

Nothing here submits a form, drives a browser, or talks to a recruitment site: the
status/timeline API only records what the user reports doing themselves.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Response,
    status as http_status,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, select

from app.applications import service as applications_service
from app.applications.repository import (
    ApplicationRepository,
    InvalidStatusTransition,
)
from app.applications.status import ALLOWED_STATUSES
from app.db import get_session
from app.deps import get_current_user
from app.models import (
    Application,
    ApplicationEvent,
    Job,
    MatchReport,
    Resume,
    User,
)
from app.routers.materials import MaterialOut

router = APIRouter(prefix="/api", tags=["applications"])

_DEFAULT_LIST_LIMIT = 20
_MAX_LIST_LIMIT = 100

# Fixed, non-leaking error messages (never echo ids, titles, JD, or keys).
_ERR_JOB_NOT_FOUND = "Job not found."
_ERR_RESUME_NOT_FOUND = "Resume not found."
_ERR_DEFAULT_RESUME_NOT_FOUND = "No default resume available."
_ERR_APPLICATION_NOT_FOUND = "Application not found."
_ERR_INVALID_STATUS = "Invalid application status."


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class ApplicationCreate(BaseModel):
    """Body for creating (or returning) the application for one owned job."""

    job_id: int
    resume_id: int | None = None


class ApplicationUpdate(BaseModel):
    """Body for a partial update: a status move, notes edit and/or follow-up date."""

    status: str | None = None
    notes: str | None = Field(default=None, max_length=2000)
    next_follow_up_at: datetime | None = None


class ApplicationPrepare(BaseModel):
    """Body for the semi-automatic prepare assist."""

    job_id: int
    resume_id: int | None = None
    use_llm: bool = False


class JobSummary(BaseModel):
    """Compact job reference — allow-listed fields only, never raw job data."""

    id: int
    title: str
    company: str
    city: str | None = None
    url: str
    site: str


class ApplicationEventOut(BaseModel):
    """One status/timeline event of an application."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    note: str
    sequence: int
    created_at: datetime


class ApplicationOut(BaseModel):
    """Application payload — allow-listed fields, compact job, score, events."""

    id: int
    job_id: int
    resume_id: int | None = None
    status: str
    notes: str
    applied_at: datetime | None = None
    next_follow_up_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    job: JobSummary
    score: int | None = None
    events: list[ApplicationEventOut]


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]
    total: int
    limit: int
    offset: int


class PrepareMaterials(BaseModel):
    """The two guaranteed materials returned by the prepare assist."""

    tailored_resume: MaterialOut
    greeting: MaterialOut


class ApplicationPrepareOut(BaseModel):
    """Prepare payload: the application, the job URL, and the prepared materials."""

    application: ApplicationOut
    job_url: str
    materials: PrepareMaterials


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _owned_job(session: Session, job_id: int, user_id: int) -> Job:
    job = session.exec(
        select(Job).where(Job.id == job_id, Job.user_id == user_id)
    ).first()
    if job is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail=_ERR_JOB_NOT_FOUND
        )
    return job


def _owned_resume(session: Session, user_id: int, resume_id: int) -> Resume:
    resume = session.exec(
        select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    ).first()
    if resume is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail=_ERR_RESUME_NOT_FOUND
        )
    return resume


def _resolve_resume(
    session: Session, user_id: int, resume_id: int | None
) -> Resume:
    """Resolve an explicit resume, else the caller's default resume (404 if none)."""
    if resume_id is None:
        resume = session.exec(
            select(Resume).where(
                Resume.user_id == user_id,
                Resume.is_default == True,  # noqa: E712 - SQL boolean comparison
            )
        ).first()
        if resume is None:
            raise HTTPException(
                status_code=http_status.HTTP_404_NOT_FOUND,
                detail=_ERR_DEFAULT_RESUME_NOT_FOUND,
            )
        return resume
    return _owned_resume(session, user_id, resume_id)


def _match_score(session: Session, user_id: int, application: Application) -> int | None:
    """Best-effort score for this application (or ``None`` when no report exists)."""
    conditions: list[Any] = [
        MatchReport.user_id == user_id,
        MatchReport.job_id == application.job_id,
    ]
    if application.resume_id is not None:
        conditions.append(MatchReport.resume_id == application.resume_id)
        row = session.exec(select(MatchReport).where(*conditions)).first()
    else:
        row = session.exec(
            select(MatchReport)
            .where(*conditions)
            .order_by(MatchReport.updated_at.desc(), MatchReport.id.desc())
        ).first()
    return int(row.score) if row is not None else None


def _events_out(session: Session, application_id: int) -> list[ApplicationEventOut]:
    rows = session.exec(
        select(ApplicationEvent)
        .where(ApplicationEvent.application_id == application_id)
        .order_by(ApplicationEvent.sequence.asc())
    ).all()
    return [
        ApplicationEventOut(
            id=row.id,
            kind=row.kind,
            note=row.note,
            sequence=row.sequence,
            created_at=row.created_at,
        )
        for row in rows
    ]


def _application_out(
    session: Session, user_id: int, application: Application
) -> ApplicationOut:
    job = _owned_job(session, application.job_id, user_id)
    return ApplicationOut(
        id=application.id,
        job_id=application.job_id,
        resume_id=application.resume_id,
        status=application.status,
        notes=application.notes or "",
        applied_at=application.applied_at,
        next_follow_up_at=application.next_follow_up_at,
        created_at=application.created_at,
        updated_at=application.updated_at,
        job=JobSummary(
            id=job.id,
            title=job.title,
            company=job.company,
            city=job.city,
            url=job.url,
            site=job.site,
        ),
        score=_match_score(session, user_id, application),
        events=_events_out(session, application.id),
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/applications", response_model=ApplicationOut)
def create_application(
    payload: ApplicationCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApplicationOut:
    """Create-or-return the caller's application for an owned job (idempotent)."""
    job = _owned_job(session, payload.job_id, current_user.id)
    if payload.resume_id is not None:
        _owned_resume(session, current_user.id, payload.resume_id)

    application = ApplicationRepository(session).create_or_get(
        current_user.id, job.id, payload.resume_id
    )
    return _application_out(session, current_user.id, application)


@router.post("/applications/prepare", response_model=ApplicationPrepareOut)
def prepare_application(
    payload: ApplicationPrepare,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApplicationPrepareOut:
    """Prepare materials for an owned job/resume and record a ``preparing`` application.

    Sync ``def`` on purpose: the materials engine drives ``asyncio.run`` for the
    optional per-user LLM path and must run in a threadpool. This route never
    contacts a recruitment site; it only returns the job URL for the user to open
    and submit themself.
    """
    job = _owned_job(session, payload.job_id, current_user.id)
    resume = _resolve_resume(session, current_user.id, payload.resume_id)

    result = applications_service.prepare_application(
        session, current_user, job, resume, use_llm=payload.use_llm
    )
    return ApplicationPrepareOut(
        application=_application_out(session, current_user.id, result["application"]),
        job_url=result["job_url"],
        materials=PrepareMaterials(
            tailored_resume=MaterialOut.model_validate(
                result["materials"]["tailored_resume"]
            ),
            greeting=MaterialOut.model_validate(result["materials"]["greeting"]),
        ),
    )


@router.get("/applications", response_model=ApplicationPage)
def list_applications(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    status: str | None = None,
    limit: int = _DEFAULT_LIST_LIMIT,
    offset: int = 0,
) -> ApplicationPage:
    """List the caller's applications (newest first) with status filter + paging."""
    if status is not None and status not in ALLOWED_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=_ERR_INVALID_STATUS,
        )

    limit = max(1, min(_MAX_LIST_LIMIT, int(limit)))
    offset = max(0, int(offset))

    items, total = ApplicationRepository(session).list(
        current_user.id, status=status, limit=limit, offset=offset
    )
    return ApplicationPage(
        items=[
            _application_out(session, current_user.id, application)
            for application in items
        ],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/applications/{application_id}", response_model=ApplicationOut)
def get_application(
    application_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApplicationOut:
    """Return one owned application (with its events), else a fixed 404."""
    application = ApplicationRepository(session).get(current_user.id, application_id)
    if application is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail=_ERR_APPLICATION_NOT_FOUND,
        )
    return _application_out(session, current_user.id, application)


@router.patch("/applications/{application_id}", response_model=ApplicationOut)
def update_application(
    application_id: int,
    payload: ApplicationUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ApplicationOut:
    """Move status and/or edit notes/follow-up for one owned application."""
    repository = ApplicationRepository(session)

    if payload.status is not None:
        try:
            application = repository.update_status(
                current_user.id, application_id, payload.status, note=""
            )
        except InvalidStatusTransition:
            raise HTTPException(
                status_code=422,
                detail=_ERR_INVALID_STATUS,
            ) from None
    else:
        application = repository.get(current_user.id, application_id)

    if application is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail=_ERR_APPLICATION_NOT_FOUND,
        )

    if payload.notes is not None:
        updated = repository.update_notes(
            current_user.id, application_id, payload.notes
        )
        if updated is not None:
            application = updated

    if "next_follow_up_at" in payload.model_fields_set:
        updated = repository.update_follow_up(
            current_user.id, application_id, payload.next_follow_up_at
        )
        if updated is not None:
            application = updated

    return _application_out(session, current_user.id, application)


@router.delete(
    "/applications/{application_id}", status_code=http_status.HTTP_204_NO_CONTENT
)
def delete_application(
    application_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Delete one owned application and its timeline (204); cross-user/absent 404."""
    deleted = ApplicationRepository(session).delete(current_user.id, application_id)
    if not deleted:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail=_ERR_APPLICATION_NOT_FOUND,
        )
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
