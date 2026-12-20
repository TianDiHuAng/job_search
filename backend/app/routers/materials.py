"""Authenticated, user-scoped material generation and management APIs.

All routes live under ``/api``, are bearer-authenticated and scoped to the
caller. Cross-user or absent jobs/resumes/materials always return a fixed 404 so a
caller cannot probe another user's data. Responses expose only the material's
allow-listed fields and never raw job fields, LLM keys, or credentials.

Concurrency contract: the generation endpoint calls
:func:`app.materials.engine.build_material`, which drives its async LLM helpers
through ``asyncio.run`` when the LLM is requested. It is therefore declared as a
plain ``def`` (not ``async def``) so FastAPI runs it in a threadpool; an
``async def`` route would raise ``MaterialEngineEventLoopError``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict
from sqlmodel import Session, select

from app.db import get_session
from app.deps import get_current_user
from app.llm.user_config import resolve_user_llm_config
from app.materials.engine import build_material
from app.materials.repository import MaterialRepository
from app.models import Job, MatchReport, Material, Resume, User

router = APIRouter(prefix="/api", tags=["materials"])

_ALLOWED_KINDS = frozenset({"tailored_resume", "greeting", "cover_letter"})

_DEFAULT_LIST_LIMIT = 20
_MAX_LIST_LIMIT = 100

# Fixed, non-leaking error messages (never echo ids, titles, JD, or keys).
_ERR_JOB_NOT_FOUND = "Job not found."
_ERR_RESUME_NOT_FOUND = "Resume not found."
_ERR_DEFAULT_RESUME_NOT_FOUND = "No default resume available."
_ERR_MATERIAL_NOT_FOUND = "Material not found."
_ERR_INVALID_KIND = "Unsupported material kind."


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class MaterialCreate(BaseModel):
    """Body for generating/regenerating a material for one job."""

    kind: str
    resume_id: int | None = None
    use_llm: bool = False


class MaterialOut(BaseModel):
    """Material payload — allow-listed fields only; no raw job data or secrets."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    resume_id: int
    kind: str
    content: dict[str, Any]
    text: str
    engine: str
    model: str | None = None
    created_at: datetime
    updated_at: datetime


class MaterialPage(BaseModel):
    items: list[MaterialOut]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _owned_job(session: Session, job_id: int, user_id: int) -> Job:
    job = session.exec(
        select(Job).where(Job.id == job_id, Job.user_id == user_id)
    ).first()
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_JOB_NOT_FOUND
        )
    return job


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
                status_code=status.HTTP_404_NOT_FOUND,
                detail=_ERR_DEFAULT_RESUME_NOT_FOUND,
            )
        return resume

    resume = session.exec(
        select(Resume).where(Resume.id == resume_id, Resume.user_id == user_id)
    ).first()
    if resume is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_RESUME_NOT_FOUND
        )
    return resume


def _match_report(
    session: Session, user_id: int, job_id: int, resume_id: int
) -> MatchReport | None:
    """Best-effort lookup of the caller's report for this triplet (or ``None``)."""
    return session.exec(
        select(MatchReport).where(
            MatchReport.user_id == user_id,
            MatchReport.job_id == job_id,
            MatchReport.resume_id == resume_id,
        )
    ).first()


def _resolve_llm_config(
    session: Session, user: User, use_llm: bool
) -> tuple[str, str, str] | None:
    # Only touch the encrypted per-user config when LLM generation is requested.
    if not use_llm:
        return None
    return resolve_user_llm_config(session, user)


def _material_out(row: Material) -> MaterialOut:
    return MaterialOut(
        id=row.id,
        job_id=row.job_id,
        resume_id=row.resume_id,
        kind=row.kind,
        content=row.content or {},
        text=row.text or "",
        engine=row.engine,
        model=row.model,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/jobs/{job_id}/materials", response_model=MaterialOut)
def create_material(
    job_id: int,
    payload: MaterialCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MaterialOut:
    """Generate (or regenerate) one material for an owned job/resume.

    Sync ``def`` on purpose: :func:`build_material` drives ``asyncio.run`` for the
    optional LLM path and must run in a threadpool. ``base_resume`` is the plain
    JSON-Resume ``dict`` (``resume.data``), never the ``Resume`` ORM row, because
    the engine collapses any non-dict to ``{}``.
    """
    if payload.kind not in _ALLOWED_KINDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_ERR_INVALID_KIND
        )

    job = _owned_job(session, job_id, current_user.id)
    resume = _resolve_resume(session, current_user.id, payload.resume_id)
    match = _match_report(session, current_user.id, job.id, resume.id)
    llm_config = _resolve_llm_config(session, current_user, payload.use_llm)

    data = build_material(
        payload.kind,
        resume.data,
        job,
        match,
        use_llm=payload.use_llm,
        llm_config=llm_config,
    )
    row = MaterialRepository(session).upsert_material(
        {
            "user_id": current_user.id,
            "job_id": job.id,
            "resume_id": resume.id,
            **data,
        }
    )
    return _material_out(row)


@router.get("/materials", response_model=MaterialPage)
def list_materials(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    job_id: int | None = None,
    kind: str | None = None,
    limit: int = _DEFAULT_LIST_LIMIT,
    offset: int = 0,
) -> MaterialPage:
    """List the caller's materials (newest first) with filters + pagination."""
    limit = max(1, min(_MAX_LIST_LIMIT, int(limit)))
    offset = max(0, int(offset))

    items, total = MaterialRepository(session).list_materials(
        current_user.id,
        job_id=job_id,
        kind=kind,
        limit=limit,
        offset=offset,
    )
    return MaterialPage(
        items=[_material_out(row) for row in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/materials/{material_id}", response_model=MaterialOut)
def get_material(
    material_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MaterialOut:
    """Return one owned material, else a fixed 404."""
    row = MaterialRepository(session).get_material(current_user.id, material_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_MATERIAL_NOT_FOUND
        )
    return _material_out(row)


@router.delete("/materials/{material_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_material(
    material_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Delete one owned material (204); cross-user/absent is a fixed 404."""
    deleted = MaterialRepository(session).delete_material(
        current_user.id, material_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_MATERIAL_NOT_FOUND
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
