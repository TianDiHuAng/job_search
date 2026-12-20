"""Authenticated, user-scoped match report APIs.

All routes live under ``/api``, are bearer-authenticated and scoped to the
caller. Cross-user or absent jobs/resumes/reports always return a fixed 404 so a
caller cannot probe another user's data. Responses expose only the report's
derived fields (score, dimensions, explanations, timestamps) and never raw job
fields, LLM keys, or storage references.

Concurrency contract: the endpoints that call :func:`app.matching.engine.build_report`
with LLM support are declared as plain ``def`` (not ``async def``). FastAPI then
runs them in a threadpool, which is required because ``build_report`` drives its
async LLM review through ``asyncio.run`` and raises if a loop is already running.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func
from sqlmodel import Session, select

from app.db import get_session
from app.deps import get_current_user
from app.llm.user_config import resolve_user_llm_config
from app.matching.engine import build_report
from app.matching.repository import MatchRepository
from app.models import Job, JobPreference, MatchReport, Resume, User

router = APIRouter(prefix="/api", tags=["matching"])

# Batch matching is bounded so one call can never fan out unbounded work.
MAX_BATCH = 50
_DEFAULT_BATCH_LIMIT = 20
_MAX_LIST_LIMIT = 100
_MAX_FILTER_CHARS = 100

# Fixed, non-leaking error messages (never echo ids, titles, JD, or keys).
_ERR_JOB_NOT_FOUND = "Job not found."
_ERR_RESUME_NOT_FOUND = "Resume not found."
_ERR_DEFAULT_RESUME_NOT_FOUND = "No default resume available."
_ERR_REPORT_NOT_FOUND = "Match report not found."


# ---------------------------------------------------------------------------
# Schemas
# ---------------------------------------------------------------------------


class MatchRequest(BaseModel):
    """Body for a single-job match. Every field is optional."""

    resume_id: int | None = None
    use_llm: bool = False


class BatchFilters(BaseModel):
    """Optional job-pool filters for a filter-driven batch match."""

    site: str | None = None
    title: str | None = None
    company: str | None = None
    location: str | None = None


class BatchMatchRequest(BaseModel):
    """Body for batch matching: either explicit ``job_ids`` or ``filters``."""

    resume_id: int | None = None
    job_ids: list[int] | None = None
    filters: BatchFilters | None = None
    use_llm: bool = False
    limit: int | None = None


class MatchReportOut(BaseModel):
    """Report payload — derived fields only; no raw job data or credentials."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    resume_id: int
    score: int
    verdict: str
    dimensions: dict[str, Any]
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
    gaps: list[str]
    engine: str
    model: str | None = None
    created_at: datetime
    updated_at: datetime


class MatchPage(BaseModel):
    items: list[MatchReportOut]
    total: int
    limit: int
    offset: int


class BatchMatchResult(BaseModel):
    matched: int
    skipped: int
    report_ids: list[int]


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


def _preference(session: Session, user_id: int) -> JobPreference | None:
    return session.exec(
        select(JobPreference).where(JobPreference.user_id == user_id)
    ).first()


def _resolve_llm_config(
    session: Session, user: User, use_llm: bool
) -> tuple[str, str, str] | None:
    # Only touch the encrypted per-user config when LLM scoring is requested.
    if not use_llm:
        return None
    return resolve_user_llm_config(session, user)


def _report_out(row: MatchReport) -> MatchReportOut:
    return MatchReportOut(
        id=row.id,
        job_id=row.job_id,
        resume_id=row.resume_id,
        score=row.score,
        verdict=row.verdict,
        dimensions=row.dimensions or {},
        matched_skills=row.matched_skills or [],
        missing_skills=row.missing_skills or [],
        reasons=row.reasons or [],
        gaps=row.gaps or [],
        engine=row.engine,
        model=row.model,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _contains(column: Any, term: str) -> Any:
    return func.lower(column).contains(term.casefold(), autoescape=True)


def _bounded_filter(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())[:_MAX_FILTER_CHARS]
    return text or None


def _select_batch_jobs(
    session: Session, user_id: int, payload: BatchMatchRequest
) -> tuple[list[Job], int]:
    """Resolve the caller's jobs for a batch call and the skipped count.

    Explicit ``job_ids`` are looked up only among the caller's jobs; every id
    that is absent or owned by another user is counted in ``skipped``. Only the
    first :data:`MAX_BATCH` ids are scored; surplus ids are also counted skipped.
    Without ``job_ids`` the caller's jobs matching ``filters`` are selected, up to
    a bounded ``limit`` — those are all owned, so ``skipped`` is zero.
    """
    job_ids = payload.job_ids or []
    if job_ids:
        ordered: list[int] = []
        seen: set[int] = set()
        for job_id in job_ids:
            if job_id in seen:
                continue
            seen.add(job_id)
            ordered.append(job_id)

        processed = ordered[:MAX_BATCH]
        skipped = len(ordered) - len(processed)

        rows = (
            session.exec(
                select(Job).where(
                    Job.id.in_(processed), Job.user_id == user_id
                )
            ).all()
            if processed
            else []
        )
        owned = {job.id: job for job in rows}
        jobs: list[Job] = []
        for job_id in processed:
            job = owned.get(job_id)
            if job is None:
                skipped += 1
            else:
                jobs.append(job)
        return jobs, skipped

    conditions: list[Any] = [Job.user_id == user_id]
    filters = payload.filters
    if filters is not None:
        site = _bounded_filter(filters.site)
        if site:
            conditions.append(Job.site == site)
        title = _bounded_filter(filters.title)
        if title:
            conditions.append(_contains(Job.title, title))
        company = _bounded_filter(filters.company)
        if company:
            conditions.append(_contains(Job.company, company))
        location = _bounded_filter(filters.location)
        if location:
            conditions.append(_contains(Job.city, location))

    raw_limit = payload.limit if payload.limit is not None else _DEFAULT_BATCH_LIMIT
    limit = max(1, min(MAX_BATCH, int(raw_limit)))
    jobs = session.exec(
        select(Job)
        .where(*conditions)
        .order_by(Job.created_at.desc(), Job.id.desc())
        .limit(limit)
    ).all()
    return list(jobs), 0


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@router.post("/jobs/{job_id}/match", response_model=MatchReportOut)
def match_job(
    job_id: int,
    payload: MatchRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MatchReportOut:
    """Score one owned job against an owned (default) resume; upsert the report."""
    job = _owned_job(session, job_id, current_user.id)
    resume = _resolve_resume(session, current_user.id, payload.resume_id)
    preference = _preference(session, current_user.id)
    llm_config = _resolve_llm_config(session, current_user, payload.use_llm)

    data = build_report(
        current_user.id,
        job,
        resume,
        preference,
        use_llm=payload.use_llm,
        llm_config=llm_config,
    )
    row = MatchRepository(session).upsert_report(data)
    return _report_out(row)


@router.post("/match/batch", response_model=BatchMatchResult)
def match_batch(
    payload: BatchMatchRequest,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> BatchMatchResult:
    """Score up to :data:`MAX_BATCH` owned jobs; skip non-owned ids (counted)."""
    resume = _resolve_resume(session, current_user.id, payload.resume_id)
    preference = _preference(session, current_user.id)
    llm_config = _resolve_llm_config(session, current_user, payload.use_llm)
    jobs, skipped = _select_batch_jobs(session, current_user.id, payload)

    repository = MatchRepository(session)
    report_ids: list[int] = []
    for job in jobs:
        data = build_report(
            current_user.id,
            job,
            resume,
            preference,
            use_llm=payload.use_llm,
            llm_config=llm_config,
        )
        row = repository.upsert_report(data)
        report_ids.append(row.id)

    return BatchMatchResult(
        matched=len(report_ids), skipped=skipped, report_ids=report_ids
    )


@router.get("/matches", response_model=MatchPage)
def list_reports(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    min_score: int | None = None,
    verdict: str | None = None,
    job_id: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> MatchPage:
    """List the caller's reports (score desc then id) with filters + pagination."""
    limit = max(1, min(_MAX_LIST_LIMIT, int(limit)))
    offset = max(0, int(offset))

    items, total = MatchRepository(session).list_reports(
        current_user.id,
        min_score=min_score,
        verdict=verdict,
        job_id=job_id,
        limit=limit,
        offset=offset,
    )
    return MatchPage(
        items=[_report_out(row) for row in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/matches/{report_id}", response_model=MatchReportOut)
def get_report(
    report_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MatchReportOut:
    """Return one owned report, else a fixed 404."""
    row = MatchRepository(session).get_report(current_user.id, report_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_REPORT_NOT_FOUND
        )
    return _report_out(row)


@router.get("/jobs/{job_id}/match", response_model=MatchReportOut)
def match_for_job(
    job_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> MatchReportOut:
    """Return the latest report for an owned job, else a fixed 404."""
    _owned_job(session, job_id, current_user.id)
    row = MatchRepository(session).latest_for_job(current_user.id, job_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_ERR_REPORT_NOT_FOUND
        )
    return _report_out(row)
