"""Contract tests for the user-scoped data export endpoints.

Covers ``GET /api/export/{jobs,matches,applications}?format=csv|json``:

* every endpoint requires bearer auth (401 for anonymous callers);
* CSV responses carry an ``text/csv; charset=utf-8`` content type, a UTF-8 BOM,
  the exact allow-listed header row, and the expected values;
* JSON responses are an ``application/json`` list of ISO-datetime dicts;
* exports are strictly per-user: two users' rows never bleed into each other;
* an invalid ``format`` is a fixed 400;
* an empty export yields only the header row (CSV) / an empty list (JSON);
* rows are ordered newest-first (id desc).

Rows are seeded directly against the per-test in-memory engine, mirroring the
conventions used by the existing API tests (no network, no LLM key configured).
"""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlmodel import Session

from app.models import Application, Job, MatchReport, Resume

_ENDPOINTS = ("jobs", "matches", "applications")

_JOBS_HEADER = [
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
]

_MATCHES_HEADER = [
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
]

_APPLICATIONS_HEADER = [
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
]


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
    site: str = "boss",
    tags: list[str] | None = None,
    crawled_at: datetime | None = None,
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site=site,
            external_id=str(uuid.uuid4()),
            url="https://example.test/jobs/1",
            title=title,
            company=company,
            city=city,
            salary_text="20-30K",
            salary_min=20000,
            salary_max=30000,
            salary_unit="CNY",
            experience_text="3-5年",
            exp_level="mid",
            degree_text="本科",
            degree_level="bachelor",
            tags=tags if tags is not None else ["后端", "Python"],
            source="fixture",
            crawled_at=crawled_at or datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc),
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
) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=score,
            verdict="strong" if score >= 80 else "fair",
            dimensions={},
            matched_skills=["Python", "FastAPI"],
            missing_skills=["Kubernetes"],
            reasons=[],
            gaps=[],
            engine="rules",
            model=None,
        )
        session.add(report)
        session.commit()
        session.refresh(report)
        return report.id


def _seed_application(
    engine,
    user_id: int,
    job_id: int,
    *,
    status: str = "applied",
    notes: str = "已投递，等待回复。",
    applied_at: datetime | None = datetime(2026, 2, 3, 4, 5, 6, tzinfo=timezone.utc),
    next_follow_up_at: datetime | None = datetime(2026, 2, 10, 9, 0, 0, tzinfo=timezone.utc),
) -> int:
    with Session(engine) as session:
        application = Application(
            user_id=user_id,
            job_id=job_id,
            status=status,
            notes=notes,
            applied_at=applied_at,
            next_follow_up_at=next_follow_up_at,
        )
        session.add(application)
        session.commit()
        session.refresh(application)
        return application.id


def _csv_rows(response) -> list[list[str]]:
    """Decode a BOM-prefixed CSV response and return its parsed rows."""
    raw = response.content
    assert raw.startswith(b"\xef\xbb\xbf"), "CSV must start with a UTF-8 BOM"
    text = raw.decode("utf-8-sig")
    return list(csv.reader(io.StringIO(text)))


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def test_all_export_endpoints_require_auth(client):
    for kind in _ENDPOINTS:
        for fmt in ("csv", "json"):
            response = client.get(f"/api/export/{kind}?format={fmt}")
            assert response.status_code == 401, (kind, fmt, response.text)


# ---------------------------------------------------------------------------
# CSV content
# ---------------------------------------------------------------------------


def test_jobs_csv_content_type_bom_header_and_values(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)

    response = client.get("/api/export/jobs?format=csv", headers=auth_headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "charset=utf-8" in response.headers["content-type"].lower()
    assert "attachment" in response.headers["content-disposition"].lower()
    assert "jobpilot-jobs.csv" in response.headers["content-disposition"]

    rows = _csv_rows(response)
    assert rows[0] == _JOBS_HEADER
    assert len(rows) == 2
    record = dict(zip(rows[0], rows[1]))
    assert record["id"] == str(job_id)
    assert record["title"] == "Backend Engineer"
    assert record["company"] == "Example Co"
    assert record["city"] == "Shanghai"
    assert record["tags"] == "后端;Python"
    assert record["salary_min"] == "20000"
    assert record["crawled_at"] == "2026-01-02T03:04:05+00:00"


def test_matches_csv_content(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id, title="ML Engineer", company="Acme")
    resume_id = _seed_resume(engine, user_id)
    match_id = _seed_match(engine, user_id, job_id, resume_id, score=88)

    response = client.get("/api/export/matches?format=csv", headers=auth_headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = _csv_rows(response)
    assert rows[0] == _MATCHES_HEADER
    assert len(rows) == 2
    record = dict(zip(rows[0], rows[1]))
    assert record["id"] == str(match_id)
    assert record["job_id"] == str(job_id)
    assert record["job_title"] == "ML Engineer"
    assert record["company"] == "Acme"
    assert record["score"] == "88"
    assert record["verdict"] == "strong"
    assert record["matched_skills"] == "Python;FastAPI"
    assert record["missing_skills"] == "Kubernetes"


def test_applications_csv_content(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id, title="Data Engineer", company="Beta")
    app_id = _seed_application(engine, user_id, job_id)

    response = client.get(
        "/api/export/applications?format=csv", headers=auth_headers
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    rows = _csv_rows(response)
    assert rows[0] == _APPLICATIONS_HEADER
    assert len(rows) == 2
    record = dict(zip(rows[0], rows[1]))
    assert record["id"] == str(app_id)
    assert record["job_title"] == "Data Engineer"
    assert record["company"] == "Beta"
    assert record["status"] == "applied"
    assert record["notes"] == "已投递，等待回复。"
    assert record["applied_at"] == "2026-02-03T04:05:06+00:00"
    assert record["next_follow_up_at"] == "2026-02-10T09:00:00+00:00"


# ---------------------------------------------------------------------------
# JSON shape
# ---------------------------------------------------------------------------


def test_json_exports_are_lists_with_iso_datetimes(client, auth_headers, engine):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)
    _seed_match(engine, user_id, job_id, resume_id)
    _seed_application(engine, user_id, job_id)

    jobs = client.get("/api/export/jobs?format=json", headers=auth_headers)
    assert jobs.status_code == 200
    assert jobs.headers["content-type"].startswith("application/json")
    assert "jobpilot-jobs.json" in jobs.headers["content-disposition"]
    jobs_body = jobs.json()
    assert isinstance(jobs_body, list) and len(jobs_body) == 1
    assert jobs_body[0]["id"] == job_id
    assert jobs_body[0]["title"] == "Backend Engineer"
    assert jobs_body[0]["tags"] == "后端;Python"
    assert jobs_body[0]["crawled_at"] == "2026-01-02T03:04:05+00:00"

    matches = client.get("/api/export/matches?format=json", headers=auth_headers)
    assert matches.status_code == 200
    assert matches.headers["content-type"].startswith("application/json")
    matches_body = matches.json()
    assert isinstance(matches_body, list) and len(matches_body) == 1
    assert matches_body[0]["job_title"] == "Backend Engineer"
    assert matches_body[0]["score"] == 82
    assert isinstance(matches_body[0]["created_at"], str)

    apps = client.get(
        "/api/export/applications?format=json", headers=auth_headers
    )
    assert apps.status_code == 200
    assert "jobpilot-applications.json" in apps.headers["content-disposition"]
    apps_body = apps.json()
    assert isinstance(apps_body, list) and len(apps_body) == 1
    assert apps_body[0]["applied_at"] == "2026-02-03T04:05:06+00:00"


# ---------------------------------------------------------------------------
# Ordering + isolation
# ---------------------------------------------------------------------------


def test_exports_are_newest_first_and_user_isolated(
    client, auth_headers, other_auth_headers, engine
):
    mine = _me(client, auth_headers)
    theirs = _me(client, other_auth_headers)

    first_job = _seed_job(engine, mine, title="First")
    second_job = _seed_job(engine, mine, title="Second")
    other_job = _seed_job(engine, theirs, title="Theirs")

    my_resume = _seed_resume(engine, mine)
    their_resume = _seed_resume(engine, theirs)
    _seed_match(engine, mine, first_job, my_resume, score=70)
    _seed_match(engine, mine, second_job, my_resume, score=90)
    _seed_match(engine, theirs, other_job, their_resume, score=50)

    _seed_application(engine, mine, first_job)
    _seed_application(engine, theirs, other_job, status="saved", notes="their note")

    # Jobs: only mine, newest (highest id) first.
    mine_jobs = _csv_rows(
        client.get("/api/export/jobs?format=csv", headers=auth_headers)
    )
    assert [row[0] for row in mine_jobs[1:]] == [str(second_job), str(first_job)]
    their_jobs = client.get("/api/export/jobs?format=csv", headers=other_auth_headers)
    their_rows = _csv_rows(their_jobs)
    assert [row[0] for row in their_rows[1:]] == [str(other_job)]

    # Matches: each user sees only their own rows, newest first.
    my_matches = client.get("/api/export/matches?format=json", headers=auth_headers).json()
    assert [row["score"] for row in my_matches] == [90, 70]
    their_matches = client.get(
        "/api/export/matches?format=json", headers=other_auth_headers
    ).json()
    assert [row["score"] for row in their_matches] == [50]

    # Applications: per-user, and only the caller's notes leak into their export.
    my_apps = client.get(
        "/api/export/applications?format=json", headers=auth_headers
    ).json()
    assert len(my_apps) == 1
    their_apps = client.get(
        "/api/export/applications?format=json", headers=other_auth_headers
    ).json()
    assert [row["notes"] for row in their_apps] == ["their note"]
    assert all("their note" != row["notes"] for row in my_apps)


# ---------------------------------------------------------------------------
# Invalid format + empty export
# ---------------------------------------------------------------------------


def test_invalid_format_is_fixed_400(client, auth_headers):
    for kind in _ENDPOINTS:
        response = client.get(
            f"/api/export/{kind}?format=xml", headers=auth_headers
        )
        assert response.status_code == 400
        assert response.json()["detail"] == "Unsupported export format."


def test_empty_exports_have_header_only_or_empty_list(client, auth_headers):
    jobs_csv = client.get("/api/export/jobs?format=csv", headers=auth_headers)
    assert jobs_csv.status_code == 200
    rows = _csv_rows(jobs_csv)
    assert rows == [_JOBS_HEADER]

    for kind in _ENDPOINTS:
        response = client.get(
            f"/api/export/{kind}?format=json", headers=auth_headers
        )
        assert response.status_code == 200
        assert response.json() == []
