"""Resume CRUD, strictly scoped to the authenticated user.

Every read/write filters on ``Resume.user_id == current_user.id``. A resume id
that belongs to another user is reported as **404** (never 403 or 200) so the
API does not leak the existence of other users' resources.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, select

from app.db import get_session
from app.deps import get_current_user
from app.models import Resume, User
from app.resume_schema import ResumeData, default_resume_data

router = APIRouter(prefix="/api/resumes", tags=["resumes"])

_DEFAULT_NAME = "未命名简历"
_DEFAULT_TEMPLATE = "ats-single"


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

    ``extra="allow"`` keeps forward compatibility (e.g. Task 7's
    ``base_updated_at`` concurrency token) without rejecting the request.
    """

    model_config = ConfigDict(extra="allow")

    name: str | None = None
    data: dict[str, Any] | None = None
    template_id: str | None = None
    theme: dict[str, Any] | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _normalize_data(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Validate against the JSON Resume baseline, filling omitted keys.

    Unknown JSON Resume sections are preserved (``extra="allow"``).
    """
    if raw is None:
        return default_resume_data()
    return ResumeData.model_validate(raw).model_dump()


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
    """Update ``name``/``data``/``template_id``/``theme`` and bump ``updated_at``."""
    resume = _get_owned_or_404(session, resume_id, current_user)

    if payload.name is not None:
        resume.name = payload.name
    if payload.data is not None:
        resume.data = _normalize_data(payload.data)
    if payload.template_id is not None:
        resume.template_id = payload.template_id
    if payload.theme is not None:
        resume.theme = payload.theme
    resume.updated_at = _now()

    session.add(resume)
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
