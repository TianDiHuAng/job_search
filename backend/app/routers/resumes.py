"""Resume CRUD, strictly scoped to the authenticated user.

Every read/write filters on ``Resume.user_id == current_user.id``. A resume id
that belongs to another user is reported as **404** (never 403 or 200) so the
API does not leak the existence of other users' resources.

``PATCH`` also supports optimistic concurrency: the client may echo the
``updated_at`` it last saw as ``base_updated_at``; a mismatch is reported as
**409** and the document is left untouched, so an editor that was open on a
stale copy can never clobber a newer version.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import update
from sqlmodel import Session, select

from app.db import get_session
from app.deps import get_current_user
from app.models import Resume, User
from app.resume_schema import ResumeData, default_resume_data

router = APIRouter(prefix="/api/resumes", tags=["resumes"])

_DEFAULT_NAME = "未命名简历"
_DEFAULT_TEMPLATE = "ats-single"
_STALE_DETAIL = "Resume was modified since it was loaded; reload it before saving again"


class ResumeListItem(BaseModel):
    """Lightweight resume representation for list views."""

    id: int
    name: str
    template_id: str
    is_default: bool
    updated_at: datetime


class ResumeOut(BaseModel):
    """Full resume document."""

    id: int
    name: str
    data: dict[str, Any]
    template_id: str
    theme: dict[str, Any]
    is_default: bool
    created_at: datetime
    updated_at: datetime


class ResumeCreate(BaseModel):
    """Payload for ``POST /api/resumes``; every field is optional."""

    name: str | None = None
    template_id: str | None = None
    data: dict[str, Any] | None = None


class ResumeUpdate(BaseModel):
    """Payload for ``PATCH /api/resumes/{id}``; only provided fields change.

    ``base_updated_at`` is the optional optimistic-concurrency token: the
    ``updated_at`` value the caller last observed. ``extra="allow"`` keeps
    forward compatibility for other future fields.
    """

    model_config = ConfigDict(extra="allow")

    name: str | None = None
    data: dict[str, Any] | None = None
    template_id: str | None = None
    theme: dict[str, Any] | None = None
    base_updated_at: str | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    """Normalize a timestamp to aware UTC.

    SQLite stores naive UTC text, and depending on the driver/version a value
    read back may still be naive; a token sent by a client may carry ``Z`` or a
    numeric offset. Comparing aware against naive raises, so normalize first.
    """
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_timestamp(raw: str) -> datetime | None:
    """Parse an ISO-8601 timestamp token, returning ``None`` when unusable."""
    text = raw.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = f"{text[:-1]}+00:00"
    try:
        return _as_utc(datetime.fromisoformat(text))
    except ValueError:
        return None


def _bump_updated_at(previous: datetime) -> datetime:
    """Return the next ``updated_at``, strictly newer than ``previous``.

    Wall clocks are coarse (Windows ticks around a millisecond), so two edits
    in quick succession can otherwise share a timestamp: a stale token would
    then look fresh and overwrite the newer edit. Advancing by at least one
    microsecond keeps the token monotonic.
    """
    now = _now()
    if _as_utc(now) <= _as_utc(previous):
        return _as_utc(previous) + timedelta(microseconds=1)
    return now


def _validation_detail(exc: ValidationError) -> list[dict[str, Any]]:
    """Turn a pydantic error into a small JSON-safe ``detail`` list."""
    return [
        {
            "loc": list(error.get("loc", ())),
            "msg": error.get("msg", ""),
            "type": error.get("type", ""),
        }
        for error in exc.errors()
    ]


def _normalize_data(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Validate against the JSON Resume baseline, filling omitted keys.

    Unknown JSON Resume sections are preserved (``extra="allow"``). A malformed
    payload (e.g. ``{"basics": "oops"}``) is reported as **422** rather than
    escaping as a 500 from a pydantic ``ValidationError`` raised inside the
    handler.
    """
    if raw is None:
        return default_resume_data()
    try:
        return ResumeData.model_validate(raw).model_dump()
    except ValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=_validation_detail(exc),
        ) from None


def _get_owned_or_404(session: Session, resume_id: int, user: User) -> Resume:
    """Load a resume only if it belongs to ``user``; otherwise raise 404."""
    resume = session.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Resume not found"
        )
    return resume


def _to_out(resume: Resume) -> ResumeOut:
    return ResumeOut(
        id=resume.id,
        name=resume.name,
        data=resume.data or {},
        template_id=resume.template_id,
        theme=resume.theme or {},
        is_default=resume.is_default,
        created_at=resume.created_at,
        updated_at=resume.updated_at,
    )


@router.get("", response_model=list[ResumeListItem])
def list_resumes(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> list[ResumeListItem]:
    """List only the caller's resumes, newest first."""
    rows = session.exec(
        select(Resume)
        .where(Resume.user_id == current_user.id)
        .order_by(Resume.updated_at.desc(), Resume.id.desc())
    ).all()
    return [
        ResumeListItem(
            id=row.id,
            name=row.name,
            template_id=row.template_id,
            is_default=row.is_default,
            updated_at=row.updated_at,
        )
        for row in rows
    ]


@router.post("", response_model=ResumeOut, status_code=status.HTTP_201_CREATED)
def create_resume(
    payload: ResumeCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ResumeOut:
    """Create a resume owned by the caller."""
    resume = Resume(
        user_id=current_user.id,
        name=payload.name or _DEFAULT_NAME,
        data=_normalize_data(payload.data),
        template_id=payload.template_id or _DEFAULT_TEMPLATE,
        theme={},
    )
    session.add(resume)
    session.commit()
    session.refresh(resume)
    return _to_out(resume)


@router.get("/{resume_id}", response_model=ResumeOut)
def get_resume(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ResumeOut:
    """Return one of the caller's resumes, or 404."""
    return _to_out(_get_owned_or_404(session, resume_id, current_user))


@router.patch("/{resume_id}", response_model=ResumeOut)
def update_resume(
    resume_id: int,
    payload: ResumeUpdate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> ResumeOut:
    """Update ``name``/``data``/``template_id``/``theme`` and bump ``updated_at``.

    When ``base_updated_at`` is supplied it must match the stored ``updated_at``
    exactly (after normalizing to UTC); otherwise the request is refused with
    **409** and nothing is written.

    The comparison happens **inside** the ``UPDATE``'s ``WHERE`` clause, so the
    check and the write are one atomic statement: a row that changed after this
    request read it matches zero rows, and the guard cannot be lost to the
    read→write window.
    """
    resume = _get_owned_or_404(session, resume_id, current_user)

    base: datetime | None = None
    if payload.base_updated_at is not None:
        base = _parse_timestamp(payload.base_updated_at)
        if base is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=_STALE_DETAIL
            )

    values: dict[str, Any] = {}
    if payload.name is not None:
        values["name"] = payload.name
    if payload.data is not None:
        values["data"] = _normalize_data(payload.data)
    if payload.template_id is not None:
        values["template_id"] = payload.template_id
    if payload.theme is not None:
        values["theme"] = payload.theme
    values["updated_at"] = _bump_updated_at(resume.updated_at)

    statement = update(Resume).where(
        Resume.id == resume_id, Resume.user_id == current_user.id
    )
    if base is not None:
        statement = statement.where(Resume.updated_at == base)

    result = session.execute(
        statement.values(**values).execution_options(synchronize_session=False)
    )
    if result.rowcount == 0:
        # The row moved on (or vanished) between the read and the write; the
        # conditional UPDATE wrote nothing.
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_STALE_DETAIL)

    session.commit()
    session.refresh(resume)
    return _to_out(resume)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_resume(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Delete one of the caller's resumes, or 404."""
    resume = _get_owned_or_404(session, resume_id, current_user)
    session.delete(resume)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
