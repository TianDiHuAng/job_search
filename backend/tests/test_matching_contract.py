"""Deterministic M4 matching/report contract tests (Task 5 integrated acceptance).

These tests pin the end-to-end acceptance criteria for the M4 matching engine and
report APIs against the isolated in-memory database. They never touch a real
recruitment site, the network, a live LLM endpoint, or a background worker:

(a) a job whose skills overlap the resume scores ``strong``; a job with disjoint
    skills scores ``weak``;
(b) re-matching the same ``(user, job, resume)`` triplet keeps exactly one
    ``MatchReport`` row (idempotent upsert);
(c) any cross-user match/read of another user's job or report is a fixed 404;
(d) an LLM failure (malformed config / bad ``base_url``) degrades to
    ``engine="rules"`` with a 200 response -- never a 500 and never a network call;
(e) ``MatchReportOut`` returns only derived fields: no raw job data, no
    credentials, no LLM key.

The tests are intentionally black-box through the HTTP API (the same surface the
frontend uses) so they stay valid even if the internal scorer/repository change.
"""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session, select

from app.models import Job, MatchReport, Resume
from app.routers import matching as matching_module

# Exact response contract: derived fields only (no raw job fields, no secrets).
_MATCH_REPORT_OUT_FIELDS = {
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


# ---------------------------------------------------------------------------
# Seeding helpers (direct DB writes against the per-test engine)
# ---------------------------------------------------------------------------


def _me(client, headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _python_resume() -> dict:
    """A resume whose skill vocabulary overlaps a Python backend role."""
    return {
        "basics": {"headline": "Python Developer"},
        "summary": "",
        "skills": [
            {"name": "Python", "keywords": ["SQL", "Django"]},
            {"name": "REST"},
        ],
    }


def _seed_job(
    engine,
    user_id: int,
    *,
    title: str = "Python Developer",
    company: str = "Acme",
    tags: list[str] | None = None,
    jd: str = "Python SQL Django REST",
    city: str | None = "Shanghai",
    raw: dict | None = None,
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site="boss",
            external_id=str(uuid.uuid4()),
            url="https://example.test/jobs/1",
            title=title,
            company=company,
            tags=tags if tags is not None else ["Python", "SQL", "Django"],
            jd=jd,
            city=city,
            salary_text="20-30K",
            raw=raw if raw is not None else {},
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def _seed_resume(
    engine,
    user_id: int,
    *,
    is_default: bool = True,
    name: str = "Resume",
    data: dict | None = None,
) -> int:
    with Session(engine) as session:
        resume = Resume(
            user_id=user_id,
            name=name,
            is_default=is_default,
            data=data if data is not None else _python_resume(),
        )
        session.add(resume)
        session.commit()
        session.refresh(resume)
        return resume.id


def _count_reports(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(MatchReport).where(MatchReport.user_id == user_id)
            ).all()
        )


def _all_report_ids(engine) -> list[int]:
    with Session(engine) as session:
        return [row.id for row in session.exec(select(MatchReport)).all()]


# ---------------------------------------------------------------------------
# (a) Overlapping skills -> strong; disjoint skills -> weak
# ---------------------------------------------------------------------------


def test_overlapping_job_scores_strong_and_disjoint_job_scores_weak(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_python_resume())

    overlap_job = _seed_job(
        engine,
        user_id,
        title="Python Developer",
        tags=["Python", "SQL", "Django"],
        jd="Python SQL Django REST backend",
    )
    disjoint_job = _seed_job(
        engine,
        user_id,
        title="Registered Nurse",
        tags=["Nursing", "Patient Care"],
        jd="Provide patient care on the ward",
        city=None,
    )

    strong_resp = client.post(
        f"/api/jobs/{overlap_job}/match",
        headers=auth_headers,
        json={"resume_id": resume_id},
    )
    assert strong_resp.status_code == 200, strong_resp.text
    strong = strong_resp.json()
    assert strong["score"] >= 80
    assert strong["verdict"] == "strong"
    assert {"Python", "SQL", "Django", "REST"} & set(strong["matched_skills"])

    weak_resp = client.post(
        f"/api/jobs/{disjoint_job}/match",
        headers=auth_headers,
        json={"resume_id": resume_id},
    )
    assert weak_resp.status_code == 200, weak_resp.text
    weak = weak_resp.json()
    assert weak["score"] < 40
    assert weak["verdict"] == "weak"
    # The disjoint job asks for things the resume does not cover.
    assert weak["missing_skills"]
    assert weak["score"] < strong["score"]


# ---------------------------------------------------------------------------
# (b) Re-matching the same triplet keeps exactly one row
# ---------------------------------------------------------------------------


def test_rematch_same_user_job_resume_keeps_exactly_one_row(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_python_resume())
    job_id = _seed_job(engine, user_id)

    payload = {"resume_id": resume_id, "use_llm": False}
    responses = [
        client.post(f"/api/jobs/{job_id}/match", headers=auth_headers, json=payload)
        for _ in range(3)
    ]
    for response in responses:
        assert response.status_code == 200, response.text

    # Every re-match updates the same row (same id), never inserts a duplicate.
    ids = {response.json()["id"] for response in responses}
    assert len(ids) == 1
    assert _count_reports(engine, user_id) == 1
    assert _all_report_ids(engine) == list(ids)


# ---------------------------------------------------------------------------
# (c) Cross-user match/read of another user's job/report is always 404
# ---------------------------------------------------------------------------


def test_cross_user_match_and_read_of_job_and_report_are_404(
    client, engine, auth_headers, other_auth_headers
):
    owner_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    assert owner_id != other_id

    owner_resume = _seed_resume(engine, owner_id, data=_python_resume())
    owner_job = _seed_job(engine, owner_id)

    created = client.post(
        f"/api/jobs/{owner_job}/match",
        headers=auth_headers,
        json={"resume_id": owner_resume},
    )
    assert created.status_code == 200, created.text
    report_id = created.json()["id"]

    # The second user cannot match, read the latest report for, or read the
    # report of the first user's job/report.
    cross_match = client.post(
        f"/api/jobs/{owner_job}/match", headers=other_auth_headers, json={}
    )
    assert cross_match.status_code == 404
    assert cross_match.json()["detail"] == matching_module._ERR_JOB_NOT_FOUND

    cross_latest = client.get(
        f"/api/jobs/{owner_job}/match", headers=other_auth_headers
    )
    assert cross_latest.status_code == 404

    cross_report = client.get(f"/api/matches/{report_id}", headers=other_auth_headers)
    assert cross_report.status_code == 404
    assert cross_report.json()["detail"] == matching_module._ERR_REPORT_NOT_FOUND

    # The other user's listing never reveals the owner's rows.
    assert client.get("/api/matches", headers=other_auth_headers).json()["total"] == 0

    # The owner still sees their own report.
    assert client.get(f"/api/matches/{report_id}", headers=auth_headers).status_code == 200


# ---------------------------------------------------------------------------
# (d) LLM failure degrades to rules; no 500; no network
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("config", "expect_warning"),
    [
        # Usable config, malformed base_url: httpx cannot parse it -> safe config
        # error -> rules fallback with a warning reason.
        (("http://[::1", "api-secret", "review-model"), True),  # invalid port
        (("not a url", "api-secret", "review-model"), True),  # no scheme
        ((":://bad", "api-secret", "review-model"), True),  # no scheme/host
        # Unusable (empty) config: LLM is skipped entirely, pure rules, no warning.
        (("", "", ""), False),
    ],
)
def test_llm_failure_degrades_to_rules_without_500(
    client, engine, auth_headers, monkeypatch, config, expect_warning
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_python_resume())
    job_id = _seed_job(engine, user_id)

    # Any attempt to reach the network would raise and surface as a 500, failing
    # this test -- proving the fallback happens purely in-process.
    import app.matching.llm as llm_module

    def _no_network(*args, **kwargs):
        raise AssertionError("LLM network must not be called for a bad config")

    monkeypatch.setattr(llm_module.httpx, "AsyncClient", _no_network)

    # Force the router to resolve a per-user config with the bad shape/URL.
    monkeypatch.setattr(
        matching_module,
        "_resolve_llm_config",
        lambda session, user, use_llm: config,
    )

    response = client.post(
        f"/api/jobs/{job_id}/match",
        headers=auth_headers,
        json={"resume_id": resume_id, "use_llm": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["engine"] == "rules"
    assert body["model"] is None
    assert 0 <= body["score"] <= 100
    # No key/credential leaks through the response or the fallback reason.
    assert "api-secret" not in response.text
    if expect_warning:
        assert any("LLM" in reason for reason in body["reasons"])


# ---------------------------------------------------------------------------
# (e) MatchReportOut excludes raw job fields and credentials
# ---------------------------------------------------------------------------


def test_report_output_excludes_raw_job_fields_and_credentials(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_python_resume())
    raw_marker = "RAW-ONLY-SECRET-MARKER"
    job_id = _seed_job(
        engine,
        user_id,
        title="Python Developer",
        tags=["Python", "SQL", "Django"],
        jd="Python SQL Django REST backend",
        raw={"jd": raw_marker, "html": f"<div>{raw_marker}</div>"},
    )

    response = client.post(
        f"/api/jobs/{job_id}/match",
        headers=auth_headers,
        json={"resume_id": resume_id},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    # Exactly the derived allow-list: nothing extra (no raw, no credentials).
    assert set(body.keys()) == _MATCH_REPORT_OUT_FIELDS
    assert "raw" not in body
    assert body["job_id"] == job_id
    assert body["resume_id"] == resume_id

    text = response.text.lower()
    # The raw page HTML (stored only in ``Job.raw``) is never echoed back.
    assert raw_marker.lower() not in text
    # No credential-bearing keys or values appear anywhere in the payload.
    for forbidden in (
        '"raw"',
        "api_key",
        "apikey",
        "authorization",
        "bearer",
        "storage_ref",
        "cookie",
        "secret_key",
    ):
        assert forbidden not in text
