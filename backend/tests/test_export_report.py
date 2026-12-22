"""Contract tests for the standalone HTML match-report export.

Covers ``GET /api/export/matches/report``:

* it requires bearer auth (401 for anonymous callers);
* the response is a ``text/html; charset=utf-8`` attachment named
  ``jobpilot-match-report.html`` and is marked ``Cache-Control: no-store``;
* every database value is HTML-escaped, so a ``<script>`` in a job title or
  company is rendered as text, never as executable markup;
* exports are strictly per-user (another user's job never appears);
* the summary tallies the strong/good/fair/weak verdict buckets and the total;
* an empty report still renders a valid document with an empty-state message;
* rows are newest-first (id desc).

Rows are seeded directly against the per-test in-memory engine, mirroring the
conventions used by ``test_export_data.py`` (no network, no LLM key configured).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import Job, MatchReport, Resume

_REPORT_URL = "/api/export/matches/report"


# ---------------------------------------------------------------------------
# Seeding helpers
# ---------------------------------------------------------------------------


def _me(client: TestClient, headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _seed_job(
    engine,
    user_id: int,
    *,
    title: str = "Backend Engineer",
    company: str = "Example Co",
    city: str = "Shanghai",
    salary_text: str = "20-30K",
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site="boss",
            external_id=str(uuid.uuid4()),
            url="https://example.test/jobs/1",
            title=title,
            company=company,
            city=city,
            salary_text=salary_text,
            salary_min=20000,
            salary_max=30000,
            salary_unit="CNY",
            tags=["后端", "Python"],
            source="fixture",
            crawled_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def _seed_resume(engine, user_id: int) -> int:
    with Session(engine) as session:
        resume = Resume(user_id=user_id, name="Resume", data={})
        session.add(resume)
        session.commit()
        session.refresh(resume)
        return resume.id


def _seed_match(
    engine,
    user_id: int,
    job_id: int,
    resume_id: int,
    *,
    score: int = 82,
    verdict: str = "strong",
    matched_skills: list[str] | None = None,
    missing_skills: list[str] | None = None,
    reasons: list[str] | None = None,
    gaps: list[str] | None = None,
) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=score,
            verdict=verdict,
            dimensions={},
            matched_skills=matched_skills
            if matched_skills is not None
            else ["Python", "FastAPI"],
            missing_skills=missing_skills
            if missing_skills is not None
            else ["Kubernetes"],
            reasons=reasons if reasons is not None else ["技能与岗位要求高度吻合。"],
            gaps=gaps if gaps is not None else [],
            engine="rules",
            model=None,
        )
        session.add(report)
        session.commit()
        session.refresh(report)
        return report.id


def _body(response) -> str:
    assert response.headers["content-type"].startswith("text/html")
    return response.content.decode("utf-8")


# ---------------------------------------------------------------------------
# Auth + headers
# ---------------------------------------------------------------------------


def test_report_requires_auth(client):
    response = client.get(_REPORT_URL)
    assert response.status_code == 401


def test_report_content_type_attachment_and_no_store(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)
    _seed_match(engine, user_id, job_id, resume_id)

    response = client.get(_REPORT_URL, headers=auth_headers)
    assert response.status_code == 200
    content_type = response.headers["content-type"].lower()
    assert content_type.startswith("text/html")
    assert "charset=utf-8" in content_type
    disposition = response.headers["content-disposition"].lower()
    assert "attachment" in disposition
    assert "jobpilot-match-report.html" in disposition
    assert response.headers["cache-control"] == "no-store"

    body = _body(response)
    assert "<title>JobPilot 匹配报告</title>" in body
    assert "Backend Engineer" in body
    assert "Example Co" in body
    assert "Shanghai" in body
    assert "20-30K" in body
    assert "生成时间（UTC）" in body


# ---------------------------------------------------------------------------
# Escaping
# ---------------------------------------------------------------------------


def test_report_escapes_script_markup(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(
        engine,
        user_id,
        title="<script>alert('title')</script>",
        company="<script>alert('company')</script>",
        salary_text="<b>bold</b>",
    )
    resume_id = _seed_resume(engine, user_id)
    _seed_match(
        engine,
        user_id,
        job_id,
        resume_id,
        matched_skills=["<img src=x onerror=alert(1)>"],
        missing_skills=["<script>gap()</script>"],
        reasons=["<script>reason()</script>"],
    )

    body = _body(client.get(_REPORT_URL, headers=auth_headers))
    assert "<script>" not in body
    assert "</script>" not in body
    assert "&lt;script&gt;" in body
    assert "&lt;img src=x onerror=alert(1)&gt;" in body
    assert "<b>bold</b>" not in body
    assert "&lt;b&gt;bold&lt;/b&gt;" in body


# ---------------------------------------------------------------------------
# User isolation
# ---------------------------------------------------------------------------


def test_report_is_user_isolated(
    client, auth_headers, other_auth_headers, engine
):
    mine = _me(client, auth_headers)
    theirs = _me(client, other_auth_headers)

    my_job = _seed_job(engine, mine, title="My Private Job")
    their_job = _seed_job(engine, theirs, title="Their Secret Job")
    my_resume = _seed_resume(engine, mine)
    their_resume = _seed_resume(engine, theirs)
    _seed_match(engine, mine, my_job, my_resume)
    _seed_match(engine, theirs, their_job, their_resume)

    my_body = _body(client.get(_REPORT_URL, headers=auth_headers))
    assert "My Private Job" in my_body
    assert "Their Secret Job" not in my_body

    their_body = _body(client.get(_REPORT_URL, headers=other_auth_headers))
    assert "Their Secret Job" in their_body
    assert "My Private Job" not in their_body


# ---------------------------------------------------------------------------
# Summary counts + ordering
# ---------------------------------------------------------------------------


def test_report_counts_and_newest_first(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id)

    # Newest first by id: create in a known order, one per verdict bucket.
    verdicts = ["weak", "fair", "good", "strong", "strong"]
    jobs: list[int] = []
    for index, verdict in enumerate(verdicts):
        job = _seed_job(engine, user_id, title=f"Job {index}")
        jobs.append(job)
        _seed_match(
            engine,
            user_id,
            job,
            resume_id,
            score=90 if verdict == "strong" else 60,
            verdict=verdict,
        )

    body = _body(client.get(_REPORT_URL, headers=auth_headers))
    assert 'data-count="total">5<' in body
    assert 'data-count="strong">2<' in body
    assert 'data-count="good">1<' in body
    assert 'data-count="fair">1<' in body
    assert 'data-count="weak">1<' in body

    # Newest first: the last-created job (Job 4) precedes Job 0.
    assert body.index("Job 4") < body.index("Job 0")


# ---------------------------------------------------------------------------
# Empty report
# ---------------------------------------------------------------------------


def test_empty_report_renders_empty_state(client, auth_headers):
    response = client.get(_REPORT_URL, headers=auth_headers)
    assert response.status_code == 200
    body = _body(response)
    assert "<title>JobPilot 匹配报告</title>" in body
    assert "暂无匹配记录" in body
    assert 'data-count="total">0<' in body
