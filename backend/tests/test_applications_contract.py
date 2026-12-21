"""Deterministic M6 application / kanban contract tests (Task 5 integrated acceptance).

These pin the end-to-end acceptance criteria for the M6 semi-automatic apply and
kanban APIs through the same HTTP surface the frontend uses, against the isolated
in-memory database. They never touch the network, a recruitment site, a browser, or
the real runtime database: the deterministic prepare path is exercised with
``use_llm=False`` and ``httpx.AsyncClient`` is patched to raise, so any accidental
outbound call would surface as a test failure.

The contract:

(a) the prepare assist creates the *missing* tailored-resume and greeting
    materials, moves the application to ``preparing`` with exactly one timeline
    event, and returns ``job_url`` + both materials -- with no external site call
    (``httpx.AsyncClient`` patched to raise);
(b) status moves append exactly one contiguous event each and stamp ``applied_at``
    only on the first entry into ``applied``; an unknown or blocked status is a
    fixed 422;
(c) an application is unique per ``(user, job)``: re-creating is idempotent and
    leaves exactly one DB row;
(d) cross-user create/get/update/delete is always a fixed 404;
(e) ``ApplicationOut`` is an allow-list: compact job summary + optional match score
    + events, with no raw/jd/salary data, LLM keys, or credentials;
(f) ``DELETE`` returns 204 then 404 on repeat and removes the timeline events;
(g) there is no auto-submit endpoint and ``job_url`` is returned for the user to
    open and submit themself -- no browser/crawler network path is involved.
"""

from __future__ import annotations

import inspect
import re
import uuid

import pytest
from sqlmodel import Session, select

import app.applications.service as applications_service
import app.materials.llm as materials_llm
from app.models import Application, ApplicationEvent, Job, MatchReport, Resume
from app.routers import applications as applications_module

# Exact response contracts (allow-listed fields only).
_APPLICATION_OUT_FIELDS = {
    "id",
    "job_id",
    "resume_id",
    "status",
    "notes",
    "applied_at",
    "next_follow_up_at",
    "created_at",
    "updated_at",
    "job",
    "score",
    "events",
}
_JOB_SUMMARY_FIELDS = {"id", "title", "company", "city", "url", "site"}
_EVENT_FIELDS = {"id", "kind", "note", "sequence", "created_at"}
_MATERIAL_OUT_FIELDS = {
    "id",
    "job_id",
    "resume_id",
    "kind",
    "content",
    "text",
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


def _base_resume() -> dict:
    return {
        "basics": {"name": "张三", "headline": "后端工程师"},
        "summary": "五年后端开发经验。",
        "skills": [
            {"name": "Python", "keywords": ["SQL", "Django"]},
            {"name": "SQL"},
        ],
        "work": [{"company": "OldCo", "position": "后端工程师"}],
        "education": [{"school": "示例大学", "studyType": "本科"}],
    }


def _seed_job(
    engine,
    user_id: int,
    *,
    title: str = "后端开发工程师",
    company: str = "字节跳动",
    city: str = "Shanghai",
    site: str = "boss",
    url: str = "https://example.test/jobs/42",
    tags: list[str] | None = None,
    jd: str = "Python SQL backend role",
    raw: dict | None = None,
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site=site,
            external_id=str(uuid.uuid4()),
            url=url,
            title=title,
            company=company,
            city=city,
            tags=tags if tags is not None else ["Python", "SQL"],
            jd=jd,
            salary_text="20-30K",
            raw=raw if raw is not None else {"secret_cookie": "should-not-leak"},
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def _seed_resume(engine, user_id: int, *, data: dict | None = None) -> int:
    with Session(engine) as session:
        resume = Resume(
            user_id=user_id,
            name="Resume",
            is_default=False,
            data=data if data is not None else _base_resume(),
        )
        session.add(resume)
        session.commit()
        session.refresh(resume)
        return resume.id


def _seed_match(engine, user_id: int, job_id: int, resume_id: int, *, score: int) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=score,
            verdict="strong" if score >= 80 else "fair",
            dimensions={},
            matched_skills=["Python"],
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


def _count_applications(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(Application).where(Application.user_id == user_id)
            ).all()
        )


def _count_events(engine, application_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(ApplicationEvent).where(
                    ApplicationEvent.application_id == application_id
                )
            ).all()
        )


def _create(client, headers, job_id: int, resume_id: int | None = None):
    body: dict = {"job_id": job_id}
    if resume_id is not None:
        body["resume_id"] = resume_id
    return client.post("/api/applications", headers=headers, json=body)


def _prepare(client, headers, job_id: int, resume_id: int | None = None):
    body: dict = {"job_id": job_id}
    if resume_id is not None:
        body["resume_id"] = resume_id
    return client.post("/api/applications/prepare", headers=headers, json=body)


def _patch_status(client, headers, application_id: int, status: str):
    return client.patch(
        f"/api/applications/{application_id}",
        headers=headers,
        json={"status": status},
    )


# ---------------------------------------------------------------------------
# (a) Prepare: create missing materials, preparing + one event, job_url, no network
# ---------------------------------------------------------------------------


def test_prepare_creates_materials_sets_preparing_and_makes_no_site_network(
    client, engine, auth_headers, monkeypatch
):
    # Any attempt to open the async HTTP client used by the LLM path would raise
    # and fail the test: the deterministic prepare must make zero network calls.
    def _raise(*args, **kwargs):  # pragma: no cover - must never be called
        raise AssertionError("prepare must not make any external network call")

    monkeypatch.setattr(materials_llm.httpx, "AsyncClient", _raise)

    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)
    _seed_match(engine, user_id, job_id, resume_id, score=82)

    # No materials exist yet: the assist must create both.
    response = _prepare(client, auth_headers, job_id, resume_id)
    assert response.status_code == 200, response.text
    body = response.json()

    # Payload shape and the job URL the user will open and submit themself.
    assert set(body.keys()) == {"application", "job_url", "materials"}
    assert body["job_url"] == "https://example.test/jobs/42"
    assert set(body["materials"].keys()) == {"tailored_resume", "greeting"}

    # Both materials were generated deterministically (rules engine, no LLM).
    tailored = body["materials"]["tailored_resume"]
    greeting = body["materials"]["greeting"]
    assert tailored["kind"] == "tailored_resume"
    assert tailored["engine"] == "rules"
    assert tailored["content"].get("summary")
    assert greeting["kind"] == "greeting"
    assert greeting["engine"] == "rules"
    assert greeting["text"] and greeting["text"] == greeting["content"]["text"]
    for material in (tailored, greeting):
        assert set(material.keys()) == _MATERIAL_OUT_FIELDS

    # Application moved to ``preparing`` with exactly one contiguous event.
    application = body["application"]
    assert application["status"] == "preparing"
    assert [event["sequence"] for event in application["events"]] == [1]
    assert application["events"][0]["kind"] == "status"
    assert _count_applications(engine, user_id) == 1
    assert _count_events(engine, application["id"]) == 1

    # The prepare service/router never import the crawler/browser network stack.
    for module in (applications_service, applications_module):
        source = inspect.getsource(module)
        assert "from app.crawler" not in source
        assert "import app.crawler" not in source


def test_prepare_reuses_existing_materials_and_is_idempotent(
    client, engine, auth_headers, monkeypatch
):
    def _raise(*args, **kwargs):  # pragma: no cover - must never be called
        raise AssertionError("prepare must not make any external network call")

    monkeypatch.setattr(materials_llm.httpx, "AsyncClient", _raise)

    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    first = _prepare(client, auth_headers, job_id, resume_id)
    assert first.status_code == 200, first.text
    second = _prepare(client, auth_headers, job_id, resume_id)
    assert second.status_code == 200, second.text

    first_body, second_body = first.json(), second.json()
    assert second_body["application"]["id"] == first_body["application"]["id"]
    assert (
        second_body["materials"]["tailored_resume"]["id"]
        == first_body["materials"]["tailored_resume"]["id"]
    )
    assert (
        second_body["materials"]["greeting"]["id"]
        == first_body["materials"]["greeting"]["id"]
    )
    # One application, one event, no duplicate materials.
    assert _count_applications(engine, user_id) == 1
    assert _count_events(engine, first_body["application"]["id"]) == 1


# ---------------------------------------------------------------------------
# (b) Status moves: contiguous events + applied_at only on first applied
# ---------------------------------------------------------------------------


def test_status_moves_append_contiguous_events_and_applied_at_only_on_first(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    preparing = _patch_status(client, auth_headers, application_id, "preparing")
    assert preparing.status_code == 200, preparing.text
    assert preparing.json()["applied_at"] is None
    assert [e["sequence"] for e in preparing.json()["events"]] == [1]

    applied = _patch_status(client, auth_headers, application_id, "applied")
    assert applied.status_code == 200, applied.text
    assert applied.json()["applied_at"] is not None
    first_applied_at = applied.json()["applied_at"]
    assert [e["sequence"] for e in applied.json()["events"]] == [1, 2]

    interviewing = _patch_status(client, auth_headers, application_id, "interviewing")
    assert interviewing.status_code == 200, interviewing.text
    assert [e["sequence"] for e in interviewing.json()["events"]] == [1, 2, 3]
    assert interviewing.json()["applied_at"] == first_applied_at

    # Re-entering ``applied`` appends one more contiguous event but must NOT
    # overwrite the original ``applied_at``.
    reentered = _patch_status(client, auth_headers, application_id, "applied")
    assert reentered.status_code == 200, reentered.text
    assert reentered.json()["applied_at"] == first_applied_at
    assert [e["sequence"] for e in reentered.json()["events"]] == [1, 2, 3, 4]
    assert _count_events(engine, application_id) == 4


def test_invalid_and_blocked_status_moves_are_fixed_422(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    unknown = _patch_status(client, auth_headers, application_id, "teleported")
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == applications_module._ERR_INVALID_STATUS

    # archived -> applied is blocked by the board rules; still a fixed 422.
    archived = _patch_status(client, auth_headers, application_id, "archived")
    assert archived.status_code == 200, archived.text
    blocked = _patch_status(client, auth_headers, application_id, "applied")
    assert blocked.status_code == 422
    assert blocked.json()["detail"] == applications_module._ERR_INVALID_STATUS


# ---------------------------------------------------------------------------
# (c) One application per (user, job); recreate is idempotent
# ---------------------------------------------------------------------------


def test_one_application_per_user_and_job_recreate_is_idempotent(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    first = _create(client, auth_headers, job_id, resume_id)
    assert first.status_code == 200, first.text
    second = _create(client, auth_headers, job_id, resume_id)
    assert second.status_code == 200, second.text

    assert first.json()["id"] == second.json()["id"]
    assert first.json()["status"] == "saved"
    assert _count_applications(engine, user_id) == 1

    # Preparing the same job never adds a second application row either.
    prepared = _prepare(client, auth_headers, job_id, resume_id)
    assert prepared.status_code == 200, prepared.text
    assert prepared.json()["application"]["id"] == first.json()["id"]
    assert _count_applications(engine, user_id) == 1


# ---------------------------------------------------------------------------
# (d) Cross-user create/get/update/delete -> fixed 404
# ---------------------------------------------------------------------------


def test_cross_user_create_get_update_delete_are_fixed_404(
    client, engine, auth_headers, other_auth_headers
):
    owner_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    assert owner_id != other_id

    owner_job = _seed_job(engine, owner_id)
    other_job = _seed_job(engine, other_id)
    owner_app = _create(client, auth_headers, owner_job).json()["id"]

    # Create against another user's job is a fixed 404 (job not found).
    cross_create = _create(client, other_auth_headers, owner_job)
    assert cross_create.status_code == 404
    assert cross_create.json()["detail"] == applications_module._ERR_JOB_NOT_FOUND

    # Get / update / delete another user's application are fixed 404s.
    cross_get = client.get(
        f"/api/applications/{owner_app}", headers=other_auth_headers
    )
    assert cross_get.status_code == 404
    assert cross_get.json()["detail"] == applications_module._ERR_APPLICATION_NOT_FOUND

    cross_update = _patch_status(
        client, other_auth_headers, owner_app, "applied"
    )
    assert cross_update.status_code == 404
    assert (
        cross_update.json()["detail"]
        == applications_module._ERR_APPLICATION_NOT_FOUND
    )

    cross_delete = client.delete(
        f"/api/applications/{owner_app}", headers=other_auth_headers
    )
    assert cross_delete.status_code == 404

    # The owner's application is untouched by any cross-user attempt.
    assert _count_applications(engine, owner_id) == 1
    assert (
        client.get(f"/api/applications/{owner_app}", headers=auth_headers).status_code
        == 200
    )


# ---------------------------------------------------------------------------
# (e) ApplicationOut allow-list: compact job + optional score + events, no leaks
# ---------------------------------------------------------------------------


def test_application_out_is_allow_list_with_compact_job_score_and_events(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    raw_marker = "RAW-ONLY-SECRET-MARKER"
    job_id = _seed_job(
        engine,
        user_id,
        title="Staff Backend",
        company="Initech",
        raw={"jd": raw_marker, "html": f"<div>{raw_marker}</div>"},
    )
    resume_id = _seed_resume(engine, user_id)
    _seed_match(engine, user_id, job_id, resume_id, score=87)

    created = _create(client, auth_headers, job_id, resume_id)
    assert created.status_code == 200, created.text
    body = created.json()

    # Exactly the allow-listed application keys, with a compact job summary.
    assert set(body.keys()) == _APPLICATION_OUT_FIELDS
    assert set(body["job"].keys()) == _JOB_SUMMARY_FIELDS
    assert body["job"] == {
        "id": job_id,
        "title": "Staff Backend",
        "company": "Initech",
        "city": "Shanghai",
        "url": "https://example.test/jobs/42",
        "site": "boss",
    }
    # Optional match score comes through as an int.
    assert body["score"] == 87

    # Events (after one status move) use the allow-listed event shape.
    _patch_status(client, auth_headers, body["id"], "preparing")
    got = client.get(f"/api/applications/{body['id']}", headers=auth_headers)
    assert got.status_code == 200, got.text
    got_body = got.json()
    assert len(got_body["events"]) == 1
    assert set(got_body["events"][0].keys()) == _EVENT_FIELDS

    # No score when no MatchReport exists.
    no_report_job = _seed_job(engine, user_id, title="No Report")
    assert _create(client, auth_headers, no_report_job).json()["score"] is None

    # No raw/jd/salary data, LLM keys, or credentials in the payload.
    text = created.text.lower()
    assert raw_marker.lower() not in text
    for forbidden in (
        '"raw"',
        '"jd"',
        "salary_text",
        "salary_min",
        "salary_max",
        "api_key",
        "apikey",
        "authorization",
        "bearer",
        "storage_ref",
        "cookie",
        "secret_key",
    ):
        assert forbidden not in text


# ---------------------------------------------------------------------------
# (f) DELETE -> 204 then 404 and removes events
# ---------------------------------------------------------------------------


def test_delete_returns_204_then_404_and_removes_events(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]
    _patch_status(client, auth_headers, application_id, "applied")
    assert _count_events(engine, application_id) == 1

    deleted = client.delete(
        f"/api/applications/{application_id}", headers=auth_headers
    )
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert _count_events(engine, application_id) == 0
    assert _count_applications(engine, user_id) == 0

    assert (
        client.get(f"/api/applications/{application_id}", headers=auth_headers).status_code
        == 404
    )
    again = client.delete(
        f"/api/applications/{application_id}", headers=auth_headers
    )
    assert again.status_code == 404
    assert again.json()["detail"] == applications_module._ERR_APPLICATION_NOT_FOUND


# ---------------------------------------------------------------------------
# (g) No auto-submit endpoint; job_url returned for explicit user action
# ---------------------------------------------------------------------------


def test_no_auto_submit_endpoint_and_job_url_is_returned_for_user_action(
    client, engine, auth_headers, monkeypatch
):
    # No route may perform a automatic submission / anti-bot form fill.
    auto_submit_pattern = re.compile(
        r"submit|auto[-_]?apply|auto[-_]?fill|autofill|captcha|bypass",
        re.IGNORECASE,
    )
    all_paths = set(client.app.openapi()["paths"].keys())
    for path in all_paths:
        assert not auto_submit_pattern.search(path), (
            f"unexpected auto-submit-like route: {path}"
        )

    # The application surface is exactly the expected record/prepare/CRUD routes.
    app_paths = {path for path in all_paths if path.startswith("/api/applications")}
    assert app_paths == {
        "/api/applications",
        "/api/applications/prepare",
        "/api/applications/{application_id}",
    }

    # Prepare returns a plain job URL for the user to click and submit themself;
    # no browser/crawler HTTP path is exercised (AsyncClient patched to raise).
    def _raise(*args, **kwargs):  # pragma: no cover - must never be called
        raise AssertionError("no browser/crawler network during prepare")

    monkeypatch.setattr(materials_llm.httpx, "AsyncClient", _raise)

    user_id = _me(client, auth_headers)
    job_url = "https://example.test/jobs/999"
    job_id = _seed_job(engine, user_id, url=job_url)
    resume_id = _seed_resume(engine, user_id)

    prepared = _prepare(client, auth_headers, job_id, resume_id)
    assert prepared.status_code == 200, prepared.text
    assert prepared.json()["job_url"] == job_url
    # The application itself never stores/returns a "submitted" flag or state;
    # the board only records what the user reports doing.
    application = prepared.json()["application"]
    assert application["status"] == "preparing"
    assert "submitted_at" not in application
