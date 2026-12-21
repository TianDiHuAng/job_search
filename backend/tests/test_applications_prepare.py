"""Focused tests for the M6 Task 3 semi-automatic prepare assist.

These prove the prepare contract end to end against the isolated in-memory
database used by the rest of the suite, with the materials LLM/network mocked so
no real request ever leaves the process:

* the prepare route requires bearer auth (401) and is a plain sync ``def`` (it
  must run in a FastAPI threadpool because the materials engine drives
  ``asyncio.run`` for the optional LLM path);
* preparing a new application creates the missing ``tailored_resume`` and
  ``greeting`` materials from ``resume.data`` + the ``MatchReport``, creates the
  application, moves it to ``preparing`` with exactly one timeline event, and
  returns ``{application, job_url, materials}``;
* existing materials are reused, never regenerated;
* re-preparing is idempotent (one application, two materials, one event) and does
  not regress an application that is already ``applied``;
* job/resume ownership is enforced (fixed 404) and the default resume is used when
  ``resume_id`` is omitted (fixed 404 when there is none);
* no recruitment-site network call happens -- the only possible network is the
  per-user LLM call, here fully mocked;
* the payload is an allow-list with no raw job fields, keys or credentials.
"""

from __future__ import annotations

import inspect
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.materials.engine as engine_module
import app.materials.llm as materials_llm
from app.models import (
    Application,
    ApplicationEvent,
    Job,
    Material,
    MatchReport,
    Resume,
)
from app.routers import applications as applications_module


# ---------------------------------------------------------------------------
# Seeding helpers (direct DB writes against the per-test engine)
# ---------------------------------------------------------------------------


def _me(client: TestClient, headers: dict[str, str]) -> int:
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
    tags: list[str] | None = None,
    jd: str = "Python SQL backend role",
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site=site,
            external_id=str(uuid.uuid4()),
            url="https://example.test/jobs/42",
            title=title,
            company=company,
            city=city,
            tags=tags if tags is not None else ["Python", "SQL"],
            jd=jd,
            salary_text="20-30K",
            raw={"secret_cookie": "should-not-leak"},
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
            data=data if data is not None else _base_resume(),
        )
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
    matched_skills: list[str] | None = None,
) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=82,
            verdict="strong",
            dimensions={},
            matched_skills=matched_skills if matched_skills is not None else [],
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


def _seed_material(
    engine,
    user_id: int,
    job_id: int,
    resume_id: int,
    *,
    kind: str,
    text: str = "",
    content: dict | None = None,
) -> int:
    with Session(engine) as session:
        material = Material(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            kind=kind,
            content=content if content is not None else {"text": text},
            text=text,
        )
        session.add(material)
        session.commit()
        session.refresh(material)
        return material.id


def _materials_by_kind(engine, user_id: int, job_id: int, resume_id: int) -> dict:
    with Session(engine) as session:
        rows = session.exec(
            select(Material).where(
                Material.user_id == user_id,
                Material.job_id == job_id,
                Material.resume_id == resume_id,
            )
        ).all()
        return {row.kind: row for row in rows}


def _count_applications(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(Application).where(Application.user_id == user_id)
            ).all()
        )


def _application_events(engine, application_id: int) -> list:
    with Session(engine) as session:
        return list(
            session.exec(
                select(ApplicationEvent)
                .where(ApplicationEvent.application_id == application_id)
                .order_by(ApplicationEvent.sequence.asc())
            ).all()
        )


def _prepare(
    client: TestClient,
    headers: dict[str, str],
    job_id: int,
    *,
    resume_id: int | None = None,
    use_llm: bool | None = None,
):
    body: dict = {"job_id": job_id}
    if resume_id is not None:
        body["resume_id"] = resume_id
    if use_llm is not None:
        body["use_llm"] = use_llm
    return client.post("/api/applications/prepare", headers=headers, json=body)


# ---------------------------------------------------------------------------
# Auth + sync-route contract
# ---------------------------------------------------------------------------


def test_prepare_route_requires_bearer_auth(client):
    assert (
        client.post("/api/applications/prepare", json={"job_id": 1}).status_code == 401
    )


def test_prepare_route_is_a_sync_def():
    # The materials engine runs asyncio.run for the optional LLM path; FastAPI
    # must therefore run the prepare route in a threadpool, so it must NOT be a
    # coroutine function.
    assert inspect.iscoroutinefunction(applications_module.prepare_application) is False


# ---------------------------------------------------------------------------
# Happy path: missing materials created, preparing status + event, payload
# ---------------------------------------------------------------------------


def test_prepare_creates_materials_sets_preparing_and_returns_payload(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)
    _seed_match(engine, user_id, job_id, resume_id, matched_skills=["Python"])

    response = _prepare(client, auth_headers, job_id, resume_id=resume_id)
    assert response.status_code == 200, response.text
    body = response.json()

    # Payload shape.
    assert set(body.keys()) == {"application", "job_url", "materials"}
    assert body["job_url"] == "https://example.test/jobs/42"
    assert set(body["materials"].keys()) == {"tailored_resume", "greeting"}

    # Application moved to preparing with exactly one contiguous status event.
    application = body["application"]
    assert application["status"] == "preparing"
    assert application["job_id"] == job_id
    assert application["resume_id"] == resume_id
    assert [event["sequence"] for event in application["events"]] == [1]
    assert application["events"][0]["kind"] == "status"
    assert application["job"]["url"] == "https://example.test/jobs/42"

    # Both materials exist and are properly built.
    tailored = body["materials"]["tailored_resume"]
    greeting = body["materials"]["greeting"]
    assert tailored["kind"] == "tailored_resume"
    assert tailored["content"].get("summary")
    assert tailored["text"] == ""
    assert greeting["kind"] == "greeting"
    assert greeting["text"] == greeting["content"]["text"]
    # resume.data was passed as a plain dict: the candidate name survives.
    assert "张三" in greeting["text"]
    assert "字节跳动" in greeting["text"]
    # The MatchReport was passed: the matched skill appears.
    assert "Python" in greeting["text"]

    # Persistence: one application, one event, exactly two material rows.
    assert _count_applications(engine, user_id) == 1
    rows = _materials_by_kind(engine, user_id, job_id, resume_id)
    assert set(rows.keys()) == {"tailored_resume", "greeting"}
    assert len(_application_events(engine, application["id"])) == 1


def test_prepare_reuses_existing_materials(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)
    tailored_id = _seed_material(
        engine,
        user_id,
        job_id,
        resume_id,
        kind="tailored_resume",
        text="",
        content={"summary": "EXISTING tailored"},
    )
    greeting_id = _seed_material(
        engine,
        user_id,
        job_id,
        resume_id,
        kind="greeting",
        text="EXISTING greeting",
    )

    response = _prepare(client, auth_headers, job_id, resume_id=resume_id)
    assert response.status_code == 200, response.text
    materials = response.json()["materials"]

    assert materials["tailored_resume"]["id"] == tailored_id
    assert materials["tailored_resume"]["content"]["summary"] == "EXISTING tailored"
    assert materials["greeting"]["id"] == greeting_id
    assert materials["greeting"]["text"] == "EXISTING greeting"

    rows = _materials_by_kind(engine, user_id, job_id, resume_id)
    assert len(rows) == 2


# ---------------------------------------------------------------------------
# Idempotency + no regression of an already-applied application
# ---------------------------------------------------------------------------


def test_prepare_is_idempotent_on_reprepare(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    first = _prepare(client, auth_headers, job_id, resume_id=resume_id)
    assert first.status_code == 200, first.text
    first_body = first.json()

    second = _prepare(client, auth_headers, job_id, resume_id=resume_id)
    assert second.status_code == 200, second.text
    second_body = second.json()

    # Same application and materials; no duplicate rows or events.
    assert second_body["application"]["id"] == first_body["application"]["id"]
    assert (
        second_body["materials"]["tailored_resume"]["id"]
        == first_body["materials"]["tailored_resume"]["id"]
    )
    assert (
        second_body["materials"]["greeting"]["id"]
        == first_body["materials"]["greeting"]["id"]
    )
    assert _count_applications(engine, user_id) == 1
    assert len(_materials_by_kind(engine, user_id, job_id, resume_id)) == 2
    assert len(_application_events(engine, first_body["application"]["id"])) == 1
    assert second_body["application"]["status"] == "preparing"


def test_prepare_does_not_regress_an_applied_application(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    created = client.post(
        "/api/applications",
        headers=auth_headers,
        json={"job_id": job_id, "resume_id": resume_id},
    ).json()
    application_id = created["id"]
    applied = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "applied"},
    )
    assert applied.status_code == 200, applied.text
    applied_at = applied.json()["applied_at"]
    assert [e["sequence"] for e in applied.json()["events"]] == [1]

    # Preparing an already-applied application keeps ``applied`` (and its
    # applied_at) and does not append a duplicate status event, but still
    # returns both materials.
    response = _prepare(client, auth_headers, job_id, resume_id=resume_id)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["application"]["id"] == application_id
    assert body["application"]["status"] == "applied"
    assert body["application"]["applied_at"] == applied_at
    assert [e["sequence"] for e in body["application"]["events"]] == [1]
    assert set(body["materials"].keys()) == {"tailored_resume", "greeting"}


# ---------------------------------------------------------------------------
# Ownership + default resume
# ---------------------------------------------------------------------------


def test_prepare_cross_user_and_absent_are_404(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    other_job = _seed_job(engine, other_id)
    other_resume = _seed_resume(engine, other_id)

    absent = _prepare(client, auth_headers, 999999, resume_id=_seed_resume(engine, user_id))
    assert absent.status_code == 404
    assert absent.json()["detail"] == applications_module._ERR_JOB_NOT_FOUND

    cross_job = _prepare(client, auth_headers, other_job)
    assert cross_job.status_code == 404
    assert cross_job.json()["detail"] == applications_module._ERR_JOB_NOT_FOUND

    cross_resume = _prepare(client, auth_headers, job_id, resume_id=other_resume)
    assert cross_resume.status_code == 404
    assert cross_resume.json()["detail"] == applications_module._ERR_RESUME_NOT_FOUND

    # Nothing was created for the caller by the failed attempts.
    assert _count_applications(engine, user_id) == 0


def test_prepare_uses_default_resume_and_404_when_absent(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)

    missing = _prepare(client, auth_headers, job_id)
    assert missing.status_code == 404
    assert missing.json()["detail"] == applications_module._ERR_DEFAULT_RESUME_NOT_FOUND

    default_id = _seed_resume(engine, user_id, is_default=True)
    ok = _prepare(client, auth_headers, job_id)
    assert ok.status_code == 200, ok.text
    assert ok.json()["application"]["resume_id"] == default_id


# ---------------------------------------------------------------------------
# No recruitment-site network; the only LLM call is mocked
# ---------------------------------------------------------------------------


def test_prepare_makes_no_site_network_and_llm_path_is_mockable(
    client, engine, auth_headers, monkeypatch
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    # Any attempt to open a real LLM HTTP client would blow up here.
    def _boom(*args, **kwargs):  # pragma: no cover - must never be called
        raise AssertionError("unexpected network call during prepare")

    monkeypatch.setattr(materials_llm.httpx, "AsyncClient", _boom)

    calls = {"tailored": 0, "text": 0}

    async def fake_tailored(base_data, job, match, llm_config, timeout=45.0):
        calls["tailored"] += 1
        return {"summary": "LLM 定制简介", "skills": []}

    async def fake_text(kind, base_data, job, match, llm_config, timeout=45.0):
        calls["text"] += 1
        return "LLM 问候语"

    monkeypatch.setattr(engine_module, "llm_tailored_resume", fake_tailored)
    monkeypatch.setattr(engine_module, "llm_text", fake_text)

    # Rules-only prepare: the engine never touches the LLM (no network at all).
    rules = _prepare(client, auth_headers, job_id, resume_id=resume_id, use_llm=False)
    assert rules.status_code == 200, rules.text
    assert rules.json()["materials"]["greeting"]["engine"] == "rules"
    assert calls == {"tailored": 0, "text": 0}

    # LLM prepare with a (mocked) usable per-user config: the engine calls the
    # mocked helpers and still never opens an HTTP client.
    job2 = _seed_job(engine, user_id, title="数据工程师", company="Another Co")
    monkeypatch.setattr(
        "app.applications.service.resolve_user_llm_config",
        lambda session, user: ("https://llm.invalid", "key", "mock-model"),
    )
    llm = _prepare(client, auth_headers, job2, resume_id=resume_id, use_llm=True)
    assert llm.status_code == 200, llm.text
    llm_body = llm.json()
    assert llm_body["materials"]["tailored_resume"]["engine"] == "llm"
    assert llm_body["materials"]["tailored_resume"]["model"] == "mock-model"
    assert (
        llm_body["materials"]["tailored_resume"]["content"]["summary"]
        == "LLM 定制简介"
    )
    assert llm_body["materials"]["greeting"]["engine"] == "llm"
    assert llm_body["materials"]["greeting"]["text"] == "LLM 问候语"
    assert calls == {"tailored": 1, "text": 1}


def test_prepare_use_llm_without_config_degrades_to_rules(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    response = _prepare(client, auth_headers, job_id, resume_id=resume_id, use_llm=True)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["materials"]["tailored_resume"]["engine"] == "rules"
    assert body["materials"]["greeting"]["engine"] == "rules"


# ---------------------------------------------------------------------------
# Output allow-list / no raw data
# ---------------------------------------------------------------------------


def test_prepare_payload_is_an_allow_list(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    response = _prepare(client, auth_headers, job_id, resume_id=resume_id)
    assert response.status_code == 200, response.text
    body = response.json()

    assert set(body.keys()) == {"application", "job_url", "materials"}
    assert set(body["application"].keys()) == {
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
    assert set(body["application"]["job"].keys()) == {
        "id",
        "title",
        "company",
        "city",
        "url",
        "site",
    }
    for material in body["materials"].values():
        assert set(material.keys()) == {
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

    text = response.text.lower()
    assert "secret_cookie" not in text
    assert "should-not-leak" not in text
    assert "raw" not in body["application"]
    assert "api_key" not in text
    assert "authorization" not in text
