"""Focused API + repository tests for the M4 user-scoped match endpoints.

These tests prove the Task 3 contract end to end against the isolated in-memory
database used by the rest of the suite (no network, no LLM key configured):

* all routes require bearer auth (401);
* a single match creates one report, and a re-match updates that same row
  (idempotent upsert keyed on user/job/resume) instead of adding a second;
* default-resume fallback works and an absent/differently-owned resume is a
  fixed 404;
* cross-user job/resume/report access is always a fixed 404;
* batch matching is bounded to 50 jobs, only touches the caller's jobs, and
  counts non-owned ids as skipped;
* list filters (min_score / verdict / job_id) and pagination work, ordered by
  score desc then id;
* report output never leaks raw job fields or credentials;
* the LLM-enabled routes are plain sync ``def`` so FastAPI runs them in a
  threadpool (build_report's internal ``asyncio.run`` needs that).
"""

from __future__ import annotations

import inspect
import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import Job, MatchReport, Resume, User
from app.routers import matching as matching_module


# ---------------------------------------------------------------------------
# Seeding helpers (direct DB writes against the per-test engine)
# ---------------------------------------------------------------------------


def _me(client: TestClient, headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _overlap_resume() -> dict:
    return {
        "basics": {"headline": "Python Developer"},
        "summary": "",
        "skills": [
            {"name": "Python", "keywords": ["SQL", "Django"]},
            {"name": "REST"},
        ],
        "education": [{"studyType": "bachelor"}],
        "work": [{"startDate": "2018", "endDate": "2023"}],
    }


def _seed_job(
    engine,
    user_id: int,
    *,
    title: str = "Python Developer",
    company: str = "Acme",
    tags: list[str] | None = None,
    jd: str = "Python SQL backend",
    city: str = "Shanghai",
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site="boss",
            external_id=str(uuid.uuid4()),
            url="https://example.test/jobs/1",
            title=title,
            company=company,
            tags=tags if tags is not None else ["Python", "SQL"],
            jd=jd,
            city=city,
            salary_text="20-30K",
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def _seed_resume(
    engine,
    user_id: int,
    *,
    is_default: bool = False,
    name: str = "Resume",
    data: dict | None = None,
) -> int:
    with Session(engine) as session:
        resume = Resume(
            user_id=user_id,
            name=name,
            is_default=is_default,
            data=data if data is not None else _overlap_resume(),
        )
        session.add(resume)
        session.commit()
        session.refresh(resume)
        return resume.id


def _seed_report(
    engine,
    user_id: int,
    job_id: int,
    resume_id: int,
    *,
    score: int,
    verdict: str,
) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=score,
            verdict=verdict,
            dimensions={},
            matched_skills=[],
            missing_skills=[],
            reasons=[],
            gaps=[],
            engine="rules",
            model=None,
        )
        session.add(report)
        session.commit()
        session.refresh(report)
        return report.id


def _count_reports(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(MatchReport).where(MatchReport.user_id == user_id)
            ).all()
        )


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def test_all_match_routes_require_bearer_auth(client):
    assert client.post("/api/jobs/1/match", json={}).status_code == 401
    assert client.post("/api/match/batch", json={}).status_code == 401
    assert client.get("/api/matches").status_code == 401
    assert client.get("/api/matches/1").status_code == 401
    assert client.get("/api/jobs/1/match").status_code == 401


def test_match_routes_are_sync_def_for_threadpool():
    # build_report calls asyncio.run(llm_review); FastAPI must run these in a
    # threadpool, so the route callables must NOT be coroutine functions.
    assert inspect.iscoroutinefunction(matching_module.match_job) is False
    assert inspect.iscoroutinefunction(matching_module.match_batch) is False


# ---------------------------------------------------------------------------
# Single match: create then idempotent update
# ---------------------------------------------------------------------------


def test_single_match_creates_then_rematches_single_row(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)

    first = client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json={})
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["job_id"] == job_id
    assert body["resume_id"] == resume_id
    assert 0 <= body["score"] <= 100
    assert body["verdict"] in {"strong", "good", "fair", "weak"}
    assert body["engine"] in {"rules", "llm", "hybrid"}
    assert _count_reports(engine, user_id) == 1
    first_id = body["id"]

    # Re-match the same triplet: one row, same id, refreshed timestamps.
    with Session(engine) as session:
        row = session.exec(select(MatchReport)).first()
        row.created_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        row.updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        session.add(row)
        session.commit()

    second = client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json={})
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first_id
    assert _count_reports(engine, user_id) == 1

    with Session(engine) as session:
        row = session.exec(select(MatchReport)).first()
        assert row.created_at.year == 2000  # created_at preserved on update
        assert row.updated_at.year >= 2020  # updated_at bumped on update


def test_match_output_excludes_raw_job_fields_and_secrets(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)

    response = client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json={})
    assert response.status_code == 200
    body = response.json()

    assert set(body.keys()) == {
        "id",
        "job_id",
        "resume_id",
        "score",
        "verdict",
        "dimensions",
        "matched_skills",
        "missing_skills",
        "reasons",
        "gaps",
        "engine",
        "model",
        "created_at",
        "updated_at",
    }
    text = response.text.lower()
    assert "raw" not in body
    assert "api_key" not in text
    assert "authorization" not in text


# ---------------------------------------------------------------------------
# Default resume selection
# ---------------------------------------------------------------------------


def test_default_resume_fallback_and_404_when_absent(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)

    # No resume at all -> fixed 404.
    missing = client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json={})
    assert missing.status_code == 404
    assert missing.json()["detail"] == matching_module._ERR_DEFAULT_RESUME_NOT_FOUND

    # A non-default resume does not satisfy the omitted resume_id.
    _seed_resume(engine, user_id, is_default=False)
    still_missing = client.post(
        f"/api/jobs/{job_id}/match", headers=auth_headers, json={}
    )
    assert still_missing.status_code == 404
    assert (
        still_missing.json()["detail"]
        == matching_module._ERR_DEFAULT_RESUME_NOT_FOUND
    )

    # A default resume is used automatically.
    default_id = _seed_resume(engine, user_id, is_default=True)
    ok = client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json={})
    assert ok.status_code == 200
    assert ok.json()["resume_id"] == default_id


def test_explicit_resume_id_must_belong_to_caller(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    other_resume = _seed_resume(engine, other_id, is_default=True)

    cross = client.post(
        f"/api/jobs/{job_id}/match",
        headers=auth_headers,
        json={"resume_id": other_resume},
    )
    assert cross.status_code == 404
    assert cross.json()["detail"] == matching_module._ERR_RESUME_NOT_FOUND


# ---------------------------------------------------------------------------
# Cross-user isolation
# ---------------------------------------------------------------------------


def test_cross_user_job_and_report_are_404(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)
    _seed_report(engine, user_id, job_id, _seed_resume(engine, user_id), score=90, verdict="strong")

    # Another user's token cannot see/match this job or its report.
    assert (
        client.post(f"/api/jobs/{job_id}/match", headers=other_auth_headers, json={})
        .status_code
        == 404
    )
    assert (
        client.get(f"/api/jobs/{job_id}/match", headers=other_auth_headers).status_code
        == 404
    )
    with Session(engine) as session:
        report_id = session.exec(
            select(MatchReport).where(MatchReport.user_id == user_id)
        ).first().id
    assert (
        client.get(f"/api/matches/{report_id}", headers=other_auth_headers).status_code
        == 404
    )


def test_absent_job_and_report_are_404(client, auth_headers):
    assert (
        client.post("/api/jobs/999999/match", headers=auth_headers, json={}).status_code
        == 404
    )
    assert (
        client.get("/api/jobs/999999/match", headers=auth_headers).status_code == 404
    )
    missing = client.get("/api/matches/999999", headers=auth_headers)
    assert missing.status_code == 404
    assert missing.json()["detail"] == matching_module._ERR_REPORT_NOT_FOUND


# ---------------------------------------------------------------------------
# Latest report for a job
# ---------------------------------------------------------------------------


def test_latest_for_job_returns_latest_and_404_before_match(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)

    assert (
        client.get(f"/api/jobs/{job_id}/match", headers=auth_headers).status_code == 404
    )

    created = client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json={})
    assert created.status_code == 200
    latest = client.get(f"/api/jobs/{job_id}/match", headers=auth_headers)
    assert latest.status_code == 200
    assert latest.json()["id"] == created.json()["id"]


# ---------------------------------------------------------------------------
# Batch matching
# ---------------------------------------------------------------------------


def test_batch_skips_non_owned_ids_and_counts_them(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    _seed_resume(engine, user_id, is_default=True)
    owned = [_seed_job(engine, user_id) for _ in range(3)]
    other_job = _seed_job(engine, other_id)

    response = client.post(
        "/api/match/batch",
        headers=auth_headers,
        json={"job_ids": [*owned, other_job, 999999]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["matched"] == 3
    assert body["skipped"] == 2
    assert len(body["report_ids"]) == 3
    assert _count_reports(engine, user_id) == 3


def test_batch_is_capped_at_fifty(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    _seed_resume(engine, user_id, is_default=True)
    for _ in range(55):
        _seed_job(engine, user_id)

    response = client.post(
        "/api/match/batch",
        headers=auth_headers,
        json={"limit": 100},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["matched"] == 50
    assert body["skipped"] == 0
    assert len(body["report_ids"]) == 50
    assert _count_reports(engine, user_id) == 50


def test_batch_requires_a_usable_resume(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    _seed_job(engine, user_id)
    response = client.post("/api/match/batch", headers=auth_headers, json={})
    assert response.status_code == 404
    assert response.json()["detail"] == matching_module._ERR_DEFAULT_RESUME_NOT_FOUND


# ---------------------------------------------------------------------------
# Listing filters + pagination
# ---------------------------------------------------------------------------


def test_list_filters_and_pagination(client, engine, auth_headers, other_auth_headers):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    job_a = _seed_job(engine, user_id, title="Job A")
    job_b = _seed_job(engine, user_id, title="Job B")
    job_c = _seed_job(engine, user_id, title="Job C")
    _seed_report(engine, user_id, job_a, resume_id, score=90, verdict="strong")
    _seed_report(engine, user_id, job_b, resume_id, score=70, verdict="good")
    _seed_report(engine, user_id, job_c, resume_id, score=50, verdict="fair")

    everything = client.get("/api/matches", headers=auth_headers).json()
    assert everything["total"] == 3
    assert [item["score"] for item in everything["items"]] == [90, 70, 50]
    assert everything["limit"] >= 3

    filtered = client.get(
        "/api/matches?min_score=60", headers=auth_headers
    ).json()
    assert filtered["total"] == 2
    assert [item["score"] for item in filtered["items"]] == [90, 70]

    by_verdict = client.get("/api/matches?verdict=good", headers=auth_headers).json()
    assert by_verdict["total"] == 1
    assert by_verdict["items"][0]["score"] == 70

    by_job = client.get(
        f"/api/matches?job_id={job_a}", headers=auth_headers
    ).json()
    assert by_job["total"] == 1
    assert by_job["items"][0]["job_id"] == job_a

    page = client.get(
        "/api/matches?limit=1&offset=1", headers=auth_headers
    ).json()
    assert page["total"] == 3
    assert page["limit"] == 1
    assert page["offset"] == 1
    assert len(page["items"]) == 1
    assert page["items"][0]["score"] == 70

    # Another user's listing is empty (nothing leaks across users).
    assert client.get("/api/matches", headers=other_auth_headers).json()["total"] == 0


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------


def test_bad_request_bodies_are_422(client, auth_headers):
    assert (
        client.post(
            "/api/jobs/1/match", headers=auth_headers, json={"resume_id": "abc"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/match/batch", headers=auth_headers, json={"job_ids": "not-a-list"}
        ).status_code
        == 422
    )


# ---------------------------------------------------------------------------
# LLM opt-in degrades safely without a configured key
# ---------------------------------------------------------------------------


def test_use_llm_without_config_degrades_to_rules(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)

    response = client.post(
        f"/api/jobs/{job_id}/match", headers=auth_headers, json={"use_llm": True}
    )
    assert response.status_code == 200, response.text
    assert response.json()["engine"] == "rules"


# ---------------------------------------------------------------------------
# Repository unit coverage
# ---------------------------------------------------------------------------


def test_repository_upsert_get_latest_and_list(client, session, auth_headers, engine):
    from app.matching.repository import MatchRepository

    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    user = session.exec(select(User).where(User.id == user_id)).first()

    repository = MatchRepository(session)
    base = {
        "user_id": user.id,
        "job_id": job_id,
        "resume_id": resume_id,
        "score": 42,
        "verdict": "fair",
        "dimensions": {},
        "matched_skills": ["Python"],
        "missing_skills": [],
        "reasons": ["r"],
        "gaps": [],
        "engine": "rules",
        "model": None,
    }

    first = repository.upsert_report(dict(base))
    assert first.id is not None
    assert first.score == 42

    updated = repository.upsert_report({**base, "score": 88, "verdict": "strong"})
    assert updated.id == first.id
    assert updated.score == 88
    assert updated.verdict == "strong"

    assert repository.get_report(user.id, first.id).score == 88
    assert repository.get_report(user.id, 999999) is None
    assert repository.latest_for_job(user.id, job_id).id == first.id

    items, total = repository.list_reports(user.id, min_score=60, limit=10, offset=0)
    assert total == 1
    assert items[0].score == 88
    items, total = repository.list_reports(user.id, min_score=99, limit=10, offset=0)
    assert total == 0
    assert items == []
