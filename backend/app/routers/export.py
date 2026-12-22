"""PDF export and the public print-data endpoint that feeds the print page.

Flow:

1. ``GET /api/export/resume/{id}.pdf`` (Bearer auth) checks ownership, mints a
   one-time print token and asks Playwright to print
   ``{web_base_url}/print/resume/{id}?token=...`` to PDF bytes.
2. The browser page loads the public ``GET /api/print/resume/{id}?token=``
   endpoint (no Bearer header) which verifies the token and returns the resume
   ``data`` so the page can render the template.

The PDF endpoint is a plain ``def`` (not ``async def``): FastAPI runs sync
endpoints in a worker thread, which keeps synchronous Playwright off the event
loop.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.deps import get_current_user
from app.export.docx_export import build_docx
from app.export.markdown_export import to_markdown
from app.export.pdf_export import render_pdf
from app.models import Application, Job, MatchReport, Resume, User
from app.security_print import PrintTokenError, create_print_token, verify_print_token

router = APIRouter(prefix="/api", tags=["export"])

_NOT_FOUND = "Resume not found"
_DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
_CSV_MEDIA_TYPE = "text/csv; charset=utf-8"
_ERR_BAD_FORMAT = "Unsupported export format."

# Safe, allow-listed columns per data-export kind. Order defines the CSV header.
_EXPORT_COLUMNS: dict[str, list[str]] = {
    "jobs": [
        "id",
        "site",
        "title",
        "company",
        "city",
        "salary_text",
        "salary_min",
        "salary_max",
        "salary_unit",
        "experience_text",
        "exp_level",
        "degree_text",
        "degree_level",
        "tags",
        "url",
        "source",
        "crawled_at",
    ],
    "matches": [
        "id",
        "job_id",
        "job_title",
        "company",
        "score",
        "verdict",
        "engine",
        "matched_skills",
        "missing_skills",
        "created_at",
    ],
    "applications": [
        "id",
        "job_id",
        "job_title",
        "company",
        "status",
        "applied_at",
        "next_follow_up_at",
        "notes",
        "created_at",
        "updated_at",
    ],
}


def _get_owned_resume(session: Session, resume_id: int, user: User) -> Resume:
    """Load ``resume_id`` for ``user`` or raise the shared 404 (no ownership leak)."""
    resume = session.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        )
    return resume


def _attachment(filename: str) -> dict[str, str]:
    """A Content-Disposition header that forces a file download."""
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


def _iso(value: datetime | None) -> str | None:
    """Serialize an optional datetime to ISO 8601 (``None`` stays ``None``)."""
    return value.isoformat() if value is not None else None


def _join_list(values: list[str] | None) -> str:
    """Join a string list with ``;`` (the CSV convention for this export)."""
    return ";".join(values or [])


def _ensure_format(fmt: str) -> None:
    """Reject any export format other than csv/json with a fixed 400."""
    if fmt not in ("csv", "json"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=_ERR_BAD_FORMAT
        )


def _owned_job(session: Session, user_id: int, job_id: int) -> Job | None:
    """Load one job only when it belongs to ``user_id`` (else ``None``)."""
    return session.exec(
        select(Job).where(Job.id == job_id, Job.user_id == user_id)
    ).first()


def _job_rows(session: Session, user_id: int) -> list[dict[str, Any]]:
    """The caller's jobs, newest first, projected onto the safe CSV columns."""
    jobs = session.exec(
        select(Job).where(Job.user_id == user_id).order_by(Job.id.desc())
    ).all()
    return [
        {
            "id": job.id,
            "site": job.site,
            "title": job.title,
            "company": job.company,
            "city": job.city,
            "salary_text": job.salary_text,
            "salary_min": job.salary_min,
            "salary_max": job.salary_max,
            "salary_unit": job.salary_unit,
            "experience_text": job.experience_text,
            "exp_level": job.exp_level,
            "degree_text": job.degree_text,
            "degree_level": job.degree_level,
            "tags": _join_list(job.tags),
            "url": job.url,
            "source": job.source,
            "crawled_at": _iso(job.crawled_at),
        }
        for job in jobs
    ]


def _match_rows(session: Session, user_id: int) -> list[dict[str, Any]]:
    """The caller's match reports, newest first, with a compact job summary."""
    reports = session.exec(
        select(MatchReport)
        .where(MatchReport.user_id == user_id)
        .order_by(MatchReport.id.desc())
    ).all()
    rows: list[dict[str, Any]] = []
    for report in reports:
        job = _owned_job(session, user_id, report.job_id)
        rows.append(
            {
                "id": report.id,
                "job_id": report.job_id,
                "job_title": job.title if job is not None else "",
                "company": job.company if job is not None else "",
                "score": report.score,
                "verdict": report.verdict,
                "engine": report.engine,
                "matched_skills": _join_list(report.matched_skills),
                "missing_skills": _join_list(report.missing_skills),
                "created_at": _iso(report.created_at),
            }
        )
    return rows


def _application_rows(session: Session, user_id: int) -> list[dict[str, Any]]:
    """The caller's applications, newest first, with a compact job summary."""
    applications = session.exec(
        select(Application)
        .where(Application.user_id == user_id)
        .order_by(Application.id.desc())
    ).all()
    rows: list[dict[str, Any]] = []
    for application in applications:
        job = _owned_job(session, user_id, application.job_id)
        rows.append(
            {
                "id": application.id,
                "job_id": application.job_id,
                "job_title": job.title if job is not None else "",
                "company": job.company if job is not None else "",
                "status": application.status,
                "applied_at": _iso(application.applied_at),
                "next_follow_up_at": _iso(application.next_follow_up_at),
                "notes": application.notes or "",
                "created_at": _iso(application.created_at),
                "updated_at": _iso(application.updated_at),
            }
        )
    return rows


def _export_response(
    kind: str, fmt: str, rows: list[dict[str, Any]]
) -> Response:
    """Render rows as either a BOM-prefixed CSV or an ISO-datetime JSON list."""
    headers = {"Cache-Control": "no-store"}
    if fmt == "json":
        payload = json.dumps(rows, ensure_ascii=False)
        return Response(
            content=payload,
            media_type="application/json",
            headers={**_attachment(f"jobpilot-{kind}.json"), **headers},
        )

    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer, fieldnames=_EXPORT_COLUMNS[kind], extrasaction="ignore"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    # Prepend a UTF-8 BOM so Excel opens CJK text correctly.
    content = ("\ufeff" + buffer.getvalue()).encode("utf-8")
    return Response(
        content=content,
        media_type=_CSV_MEDIA_TYPE,
        headers={**_attachment(f"jobpilot-{kind}.csv"), **headers},
    )


@router.get("/export/jobs")
def export_jobs_data(
    format: str = "csv",
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download the caller's jobs as CSV or JSON (newest first)."""
    _ensure_format(format)
    return _export_response("jobs", format, _job_rows(session, current_user.id))


@router.get("/export/matches")
def export_matches_data(
    format: str = "csv",
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download the caller's match reports as CSV or JSON (newest first)."""
    _ensure_format(format)
    return _export_response("matches", format, _match_rows(session, current_user.id))


@router.get("/export/applications")
def export_applications_data(
    format: str = "csv",
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download the caller's applications as CSV or JSON (newest first)."""
    _ensure_format(format)
    return _export_response(
        "applications", format, _application_rows(session, current_user.id)
    )


class PrintResumeOut(BaseModel):
    """The minimal document the public print page needs to render a template."""

    id: int
    template_id: str
    data: dict[str, Any]


@router.get("/export/resume/{resume_id}.pdf")
def export_resume_pdf(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Render one of the caller's resumes to PDF (404 for unowned ids)."""
    _get_owned_resume(session, resume_id, current_user)

    settings = get_settings()
    token = create_print_token(resume_id)
    url = f"{settings.web_base_url}/print/resume/{resume_id}?token={token}"
    pdf_bytes = render_pdf(url)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/export/resume/{resume_id}.docx")
def export_resume_docx(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download one of the caller's resumes as a plain, editable DOCX."""
    resume = _get_owned_resume(session, resume_id, current_user)
    return Response(
        content=build_docx(resume.data or {}),
        media_type=_DOCX_MEDIA_TYPE,
        headers=_attachment(f"resume-{resume_id}.docx"),
    )


@router.get("/export/resume/{resume_id}.md")
def export_resume_markdown(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download one of the caller's resumes as Markdown."""
    resume = _get_owned_resume(session, resume_id, current_user)
    return Response(
        content=to_markdown(resume.data or {}),
        media_type="text/markdown",
        headers=_attachment(f"resume-{resume_id}.md"),
    )


@router.get("/export/resume/{resume_id}.json")
def export_resume_json(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download a resume's JSON Resume ``data`` verbatim."""
    resume = _get_owned_resume(session, resume_id, current_user)
    payload = json.dumps(resume.data or {}, ensure_ascii=False)
    return Response(
        content=payload,
        media_type="application/json",
        headers=_attachment(f"resume-{resume_id}.json"),
    )


@router.get("/print/resume/{resume_id}", response_model=PrintResumeOut)
def get_print_resume(
    resume_id: int,
    response: Response,
    token: str = Query(...),
    session: Session = Depends(get_session),
) -> PrintResumeOut:
    """Return a resume's render data for the public print page (token-only auth)."""
    # The payload is private document data loaded for a one-shot render; never
    # let a browser or intermediary cache it.
    response.headers["Cache-Control"] = "no-store"
    try:
        token_resume_id = verify_print_token(token)
    except PrintTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired print token",
        ) from None

    if token_resume_id != resume_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Print token does not match this resume",
        )

    resume = session.get(Resume, resume_id)
    if resume is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        )

    return PrintResumeOut(
        id=resume.id,
        template_id=resume.template_id,
        data=resume.data or {},
    )
