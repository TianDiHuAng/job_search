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
import html
import io
import json
from datetime import datetime, timezone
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
_HTML_MEDIA_TYPE = "text/html; charset=utf-8"
_ERR_BAD_FORMAT = "Unsupported export format."

# Newest N match reports rendered into the standalone HTML report.
_MATCH_REPORT_LIMIT = 500

# Human-readable verdict labels shared by the summary and each job card.
_VERDICT_LABELS: dict[str, str] = {
    "strong": "强匹配",
    "good": "较匹配",
    "fair": "一般匹配",
    "weak": "匹配较弱",
}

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


def _match_report_rows(session: Session, user_id: int) -> list[dict[str, Any]]:
    """The caller's match reports joined with their jobs, newest first.

    Only rows whose report *and* job both belong to ``user_id`` are included, so
    no other user's job text can ever appear in the report. Capped at
    ``_MATCH_REPORT_LIMIT`` to keep the generated document bounded.
    """
    statement = (
        select(MatchReport, Job)
        .join(Job, Job.id == MatchReport.job_id)
        .where(MatchReport.user_id == user_id, Job.user_id == user_id)
        .order_by(MatchReport.id.desc())
        .limit(_MATCH_REPORT_LIMIT)
    )
    rows: list[dict[str, Any]] = []
    for report, job in session.exec(statement).all():
        reason = ""
        if report.reasons:
            reason = report.reasons[0]
        elif report.gaps:
            reason = report.gaps[0]
        rows.append(
            {
                "title": job.title or "",
                "company": job.company or "",
                "city": job.city or "",
                "salary_text": job.salary_text or "",
                "score": report.score,
                "verdict": report.verdict,
                "matched_skills": list(report.matched_skills or []),
                "missing_skills": list(report.missing_skills or []),
                "reason": reason,
            }
        )
    return rows


def _verdict_counts(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Count rows per verdict bucket, plus the total, for the summary tiles."""
    counts = {"total": len(rows), "strong": 0, "good": 0, "fair": 0, "weak": 0}
    for row in rows:
        verdict = row["verdict"]
        if verdict in ("strong", "good", "fair", "weak"):
            counts[verdict] += 1
    return counts


_REPORT_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0;
  background: #f6f7f9;
  color: #1f2933;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto,
    Helvetica, Arial, sans-serif;
  line-height: 1.55;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 960px; margin: 0 auto; padding: 40px 24px 64px; }
.report-head { margin-bottom: 8px; }
h1 { font-size: 26px; margin: 0 0 6px; letter-spacing: .01em; }
.generated { color: #6b7785; font-size: 13px; }
.summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(110px, 1fr));
  gap: 12px;
  margin: 24px 0 32px;
}
.metric {
  background: #fff; border: 1px solid #e4e8ee; border-radius: 12px;
  padding: 14px 16px; text-align: center;
}
.metric-value {
  display: block; font-size: 26px; font-weight: 700; color: #1f2933;
  font-variant-numeric: tabular-nums;
}
.metric-label { display: block; margin-top: 2px; font-size: 12px; color: #6b7785; }
.cards { display: grid; gap: 16px; }
.card {
  background: #fff; border: 1px solid #e4e8ee; border-radius: 14px;
  padding: 18px 20px; break-inside: avoid;
}
.card-head { display: flex; align-items: baseline; justify-content: space-between; gap: 12px; }
.job-title { font-size: 18px; margin: 0; }
.score {
  font-size: 22px; font-weight: 700; color: #2563eb;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.meta { margin: 6px 0 0; color: #52606d; font-size: 14px; }
.verdict {
  display: inline-block; margin: 10px 0 0; padding: 2px 10px; border-radius: 999px;
  font-size: 12px; font-weight: 600; background: #eef2ff; color: #3730a3;
}
.details {
  margin: 14px 0 0; display: grid; grid-template-columns: 96px 1fr;
  gap: 6px 12px; font-size: 14px;
}
.details dt { color: #6b7785; font-weight: 600; }
.details dd { margin: 0; color: #1f2933; word-break: break-word; }
.empty {
  background: #fff; border: 1px dashed #cbd2da; border-radius: 14px;
  padding: 40px; text-align: center; color: #6b7785;
}
footer { margin-top: 36px; color: #9aa5b1; font-size: 12px; text-align: center; }
@media print {
  body { background: #fff; }
  .wrap { max-width: none; padding: 0; }
  .card, .metric { border-color: #d7dde4; }
  .card { page-break-inside: avoid; }
}
"""


def _render_match_report_html(rows: list[dict[str, Any]]) -> str:
    """Render rows as a fully self-contained, escaped HTML document.

    Every value taken from the database is passed through :func:`html.escape`,
    so job titles or companies containing markup can never inject HTML. The
    document references no external assets (no CDN, fonts, or images), so it
    opens and prints correctly offline.
    """
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    counts = _verdict_counts(rows)

    summary = "".join(
        [
            '<div class="metric"><span class="metric-value" data-count="total">'
            f'{counts["total"]}</span><span class="metric-label">总数</span></div>',
            '<div class="metric"><span class="metric-value" data-count="strong">'
            f'{counts["strong"]}</span><span class="metric-label">强匹配</span></div>',
            '<div class="metric"><span class="metric-value" data-count="good">'
            f'{counts["good"]}</span><span class="metric-label">较匹配</span></div>',
            '<div class="metric"><span class="metric-value" data-count="fair">'
            f'{counts["fair"]}</span><span class="metric-label">一般匹配</span></div>',
            '<div class="metric"><span class="metric-value" data-count="weak">'
            f'{counts["weak"]}</span><span class="metric-label">匹配较弱</span></div>',
        ]
    )

    if rows:
        cards: list[str] = []
        for row in rows:
            title = html.escape(str(row["title"]))
            company = html.escape(str(row["company"]))
            city = html.escape(str(row["city"]))
            salary = html.escape(str(row["salary_text"]))
            score = html.escape(str(row["score"]))
            verdict_raw = str(row["verdict"])
            verdict_label = html.escape(
                _VERDICT_LABELS.get(verdict_raw, verdict_raw)
            )
            matched = "、".join(
                html.escape(str(item)) for item in row["matched_skills"]
            ) or "—"
            missing = "、".join(
                html.escape(str(item)) for item in row["missing_skills"]
            ) or "—"
            reason = html.escape(str(row["reason"])) or "—"
            meta_parts = [part for part in (company, city, salary) if part]
            meta = " · ".join(meta_parts) if meta_parts else "—"
            cards.append(
                '<article class="card">'
                '<div class="card-head">'
                f'<h2 class="job-title">{title}</h2>'
                f'<span class="score">{score}</span>'
                "</div>"
                f'<p class="meta">{meta}</p>'
                f'<span class="verdict" data-verdict="{html.escape(verdict_raw)}">'
                f"{verdict_label}</span>"
                '<dl class="details">'
                f"<dt>匹配技能</dt><dd>{matched}</dd>"
                f"<dt>缺失技能</dt><dd>{missing}</dd>"
                f"<dt>推荐理由</dt><dd>{reason}</dd>"
                "</dl>"
                "</article>"
            )
        body = f'<div class="cards">{"".join(cards)}</div>'
    else:
        body = '<p class="empty">暂无匹配记录。</p>'

    return (
        "<!DOCTYPE html>"
        '<html lang="zh-CN">'
        "<head>"
        '<meta charset="utf-8" />'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />'
        "<title>JobPilot 匹配报告</title>"
        f"<style>{_REPORT_CSS}</style>"
        "</head>"
        "<body>"
        '<main class="wrap">'
        '<header class="report-head">'
        "<h1>JobPilot 匹配报告</h1>"
        f'<p class="generated">生成时间（UTC）：{html.escape(generated)}</p>'
        "</header>"
        f'<section class="summary">{summary}</section>'
        f"{body}"
        "<footer>本报告由 JobPilot 自动生成，仅供本人参考。</footer>"
        "</main>"
        "</body>"
        "</html>"
    )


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


@router.get("/export/matches/report")
def export_matches_report(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download the caller's match reports as a standalone HTML report."""
    rows = _match_report_rows(session, current_user.id)
    return Response(
        content=_render_match_report_html(rows),
        media_type=_HTML_MEDIA_TYPE,
        headers={
            **_attachment("jobpilot-match-report.html"),
            "Cache-Control": "no-store",
        },
    )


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
