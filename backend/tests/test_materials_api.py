"""Focused API + repository tests for the M5 user-scoped material endpoints.

These tests prove the Task 3 contract end to end against the isolated in-memory
database used by the rest of the suite (no network, no LLM key configured):

* every material route requires bearer auth (401);
* generating a material creates exactly one row and re-generating the same
  ``(user, job, resume, kind)`` upserts that row (idempotent), preserving
  ``created_at`` and bumping ``updated_at``;
* the default resume is used when ``resume_id`` is omitted (fixed 404 if none);
* an explicit resume / job belonging to another user is always a fixed 404;
* the generation route is a plain sync ``def`` (threadpool) and the engine is
  fed the plain JSON-Resume ``dict`` (``resume.data``) *and* the matching
  ``MatchReport`` so the greeting can use the candidate name and matched skills;
* list filters (job_id / kind) and pagination work, user-scoped;
* delete returns 204 then 404, and cross-user delete is a fixed 404;
* the output allow-list never leaks raw job fields, user_id, or credentials;
* ``use_llm`` with no usable config degrades to ``engine="rules"``.
"""

from __future__ import annotations

import inspect
import uuid
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.models import Job, Material, MatchReport, Resume, User
from app.routers import materials as materials_module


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
    score: int = 82,
    verdict: str = "strong",
) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=score,
            verdict=verdict,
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
    kind: str = "greeting",
    text: str = "您好",
    content: dict | None = None,
    updated_at: datetime | None = None,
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
        if updated_at is not None:
            material.updated_at = updated_at
        session.add(material)
        session.commit()
        session.refresh(material)
        return material.id


def _count_materials(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(Material).where(Material.user_id == user_id)
            ).all()
        )


# ---------------------------------------------------------------------------
# Auth + sync-route contract
# ---------------------------------------------------------------------------


def test_all_material_routes_require_bearer_auth(client):
    assert (
        client.post("/api/jobs/1/materials", json={"kind": "greeting"}).status_code
        == 401
    )
    assert client.get("/api/materials").status_code == 401
    assert client.get("/api/materials/1").status_code == 401
    assert client.delete("/api/materials/1").status_code == 401


def test_generation_route_is_sync_def_for_threadpool():
    # build_material drives asyncio.run for the optional LLM path; FastAPI must
    # run the generation route in a threadpool, so it must NOT be a coroutine.
    assert inspect.iscoroutinefunction(materials_module.create_material) is False


# ---------------------------------------------------------------------------
# Generation: create then idempotent regenerate
# ---------------------------------------------------------------------------


def test_generate_creates_then_regenerates_single_row(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)

    first = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["job_id"] == job_id
    assert body["resume_id"] == resume_id
    assert body["kind"] == "greeting"
    assert body["engine"] == "rules"
    assert body["content"]["text"] == body["text"]
    assert body["text"]
    assert _count_materials(engine, user_id) == 1
    first_id = body["id"]

    # Freeze timestamps so the update path is observable.
    with Session(engine) as session:
        row = session.exec(select(Material)).first()
        row.created_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        row.updated_at = datetime(2000, 1, 1, tzinfo=timezone.utc)
        session.add(row)
        session.commit()

    second = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first_id
    assert _count_materials(engine, user_id) == 1

    with Session(engine) as session:
        row = session.exec(select(Material)).first()
        assert row.created_at.year == 2000  # preserved on update
        assert row.updated_at.year >= 2020  # bumped on update


def test_tailored_resume_kind_persists_structured_content(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id, title="Backend Engineer", company="Acme")
    _seed_resume(engine, user_id, is_default=True)

    response = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "tailored_resume"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["kind"] == "tailored_resume"
    assert isinstance(body["content"], dict)
    assert body["content"].get("summary")
    assert body["text"] == ""  # flattened text is empty for tailored resumes


def test_greeting_uses_resume_dict_and_matched_skills(client, engine, auth_headers):
    """Contract: base_resume must be resume.data and the MatchReport is passed.

    If the ORM ``Resume`` row were passed instead of its ``data`` dict,
    ``build_material`` would collapse it to ``{}`` and the greeting would lose
    the candidate name; if the match were not passed the matched skill would be
    missing. Asserting both appear proves the route honours the contract.
    """
    user_id = _me(client, auth_headers)
    job_id = _seed_job(
        engine, user_id, title="后端开发工程师", company="字节跳动", tags=["Python"]
    )
    resume_id = _seed_resume(engine, user_id, is_default=True)
    _seed_match(engine, user_id, job_id, resume_id, matched_skills=["Python"])

    response = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert response.status_code == 200, response.text
    text = response.json()["text"]
    assert "张三" in text  # comes from resume.data (proves dict, not ORM row)
    assert "字节跳动" in text
    assert "Python" in text  # comes from the MatchReport matched skills


# ---------------------------------------------------------------------------
# Default resume / ownership
# ---------------------------------------------------------------------------


def test_default_resume_fallback_and_404_when_absent(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)

    missing = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == materials_module._ERR_DEFAULT_RESUME_NOT_FOUND

    _seed_resume(engine, user_id, is_default=False)
    still_missing = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert still_missing.status_code == 404
    assert (
        still_missing.json()["detail"]
        == materials_module._ERR_DEFAULT_RESUME_NOT_FOUND
    )

    default_id = _seed_resume(engine, user_id, is_default=True)
    ok = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert ok.status_code == 200
    assert ok.json()["resume_id"] == default_id


def test_explicit_resume_must_belong_to_caller(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    other_resume = _seed_resume(engine, other_id, is_default=True)

    cross = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting", "resume_id": other_resume},
    )
    assert cross.status_code == 404
    assert cross.json()["detail"] == materials_module._ERR_RESUME_NOT_FOUND


def test_missing_or_cross_user_job_is_404(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    _seed_resume(engine, user_id, is_default=True)
    job_id = _seed_job(engine, user_id)

    absent = client.post(
        "/api/jobs/999999/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert absent.status_code == 404
    assert absent.json()["detail"] == materials_module._ERR_JOB_NOT_FOUND

    cross = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=other_auth_headers,
        json={"kind": "greeting"},
    )
    assert cross.status_code == 404
    assert cross.json()["detail"] == materials_module._ERR_JOB_NOT_FOUND


# ---------------------------------------------------------------------------
# Output allow-list
# ---------------------------------------------------------------------------


def test_material_output_allow_list_excludes_raw_and_secrets(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)

    response = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting"},
    )
    assert response.status_code == 200
    body = response.json()

    assert set(body.keys()) == {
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
    assert "user_id" not in body
    assert "raw" not in body
    assert "api_key" not in text
    assert "authorization" not in text


# ---------------------------------------------------------------------------
# Get one
# ---------------------------------------------------------------------------


def test_get_cross_user_and_absent_are_404(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    material_id = _seed_material(engine, user_id, job_id, resume_id)

    mine = client.get(f"/api/materials/{material_id}", headers=auth_headers)
    assert mine.status_code == 200
    assert mine.json()["id"] == material_id

    assert (
        client.get(f"/api/materials/{material_id}", headers=other_auth_headers)
        .status_code
        == 404
    )
    absent = client.get("/api/materials/999999", headers=auth_headers)
    assert absent.status_code == 404
    assert absent.json()["detail"] == materials_module._ERR_MATERIAL_NOT_FOUND


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------


def test_delete_returns_204_then_404(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    material_id = _seed_material(engine, user_id, job_id, resume_id)

    deleted = client.delete(f"/api/materials/{material_id}", headers=auth_headers)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert _count_materials(engine, user_id) == 0

    assert client.get(f"/api/materials/{material_id}", headers=auth_headers).status_code == 404
    again = client.delete(f"/api/materials/{material_id}", headers=auth_headers)
    assert again.status_code == 404
    assert again.json()["detail"] == materials_module._ERR_MATERIAL_NOT_FOUND


def test_delete_cross_user_is_404_and_preserves_row(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    material_id = _seed_material(engine, user_id, job_id, resume_id)

    denied = client.delete(f"/api/materials/{material_id}", headers=other_auth_headers)
    assert denied.status_code == 404
    assert _count_materials(engine, user_id) == 1


# ---------------------------------------------------------------------------
# Listing filters + pagination
# ---------------------------------------------------------------------------


def test_list_filters_and_pagination(client, engine, auth_headers, other_auth_headers):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    job_a = _seed_job(engine, user_id, title="Job A")
    job_b = _seed_job(engine, user_id, title="Job B")

    day1 = datetime(2021, 1, 1, tzinfo=timezone.utc)
    day2 = datetime(2021, 1, 2, tzinfo=timezone.utc)
    day3 = datetime(2021, 1, 3, tzinfo=timezone.utc)
    _seed_material(
        engine, user_id, job_a, resume_id, kind="greeting", text="g", updated_at=day1
    )
    _seed_material(
        engine, user_id, job_a, resume_id, kind="cover_letter", text="c", updated_at=day2
    )
    _seed_material(
        engine, user_id, job_b, resume_id, kind="tailored_resume", content={"summary": "s"}, text="", updated_at=day3
    )

    everything = client.get("/api/materials", headers=auth_headers)
    assert everything.status_code == 200
    body = everything.json()
    assert body["total"] == 3
    assert body["limit"] >= 3
    assert body["offset"] == 0
    # Ordered by updated_at desc, id desc.
    assert [item["kind"] for item in body["items"]] == [
        "tailored_resume",
        "cover_letter",
        "greeting",
    ]

    by_job = client.get(f"/api/materials?job_id={job_a}", headers=auth_headers).json()
    assert by_job["total"] == 2
    assert {item["job_id"] for item in by_job["items"]} == {job_a}

    by_kind = client.get("/api/materials?kind=greeting", headers=auth_headers).json()
    assert by_kind["total"] == 1
    assert by_kind["items"][0]["kind"] == "greeting"

    page = client.get("/api/materials?limit=1&offset=1", headers=auth_headers).json()
    assert page["total"] == 3
    assert page["limit"] == 1
    assert page["offset"] == 1
    assert len(page["items"]) == 1
    assert page["items"][0]["kind"] == "cover_letter"

    # Another user sees nothing.
    assert client.get("/api/materials", headers=other_auth_headers).json()["total"] == 0


def test_list_limit_is_capped(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    job_id = _seed_job(engine, user_id)
    _seed_material(engine, user_id, job_id, resume_id)

    body = client.get("/api/materials?limit=100000", headers=auth_headers).json()
    assert body["limit"] == materials_module._MAX_LIST_LIMIT


# ---------------------------------------------------------------------------
# Request validation
# ---------------------------------------------------------------------------


def test_bad_request_bodies_are_422(client, auth_headers):
    assert (
        client.post(
            "/api/jobs/1/materials",
            headers=auth_headers,
            json={"kind": "greeting", "resume_id": "abc"},
        ).status_code
        == 422
    )
    # Missing required ``kind``.
    assert (
        client.post("/api/jobs/1/materials", headers=auth_headers, json={}).status_code
        == 422
    )


def test_invalid_kind_is_400(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)

    response = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "not_a_kind"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == materials_module._ERR_INVALID_KIND


# ---------------------------------------------------------------------------
# LLM opt-in degrades safely without a configured key
# ---------------------------------------------------------------------------


def test_use_llm_without_config_degrades_to_rules(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    _seed_resume(engine, user_id, is_default=True)

    response = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting", "use_llm": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["engine"] == "rules"


# ---------------------------------------------------------------------------
# Repository unit coverage
# ---------------------------------------------------------------------------


def test_repository_upsert_get_list_delete(client, session, auth_headers, engine):
    from app.materials.repository import MaterialRepository

    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, is_default=True)
    user = session.exec(select(User).where(User.id == user_id)).first()

    repository = MaterialRepository(session)
    base = {
        "user_id": user.id,
        "job_id": job_id,
        "resume_id": resume_id,
        "kind": "greeting",
        "content": {"text": "您好"},
        "text": "您好",
        "engine": "rules",
        "model": None,
    }

    first = repository.upsert_material(dict(base))
    assert first.id is not None
    assert first.kind == "greeting"

    updated = repository.upsert_material(
        {**base, "content": {"text": "您好，更新"}, "text": "您好，更新"}
    )
    assert updated.id == first.id
    assert updated.text == "您好，更新"

    assert repository.get_material(user.id, first.id).text == "您好，更新"
    assert repository.get_material(user.id, 999999) is None

    items, total = repository.list_materials(user.id, kind="greeting", limit=10, offset=0)
    assert total == 1
    assert items[0].id == first.id
    items, total = repository.list_materials(user.id, kind="cover_letter", limit=10, offset=0)
    assert total == 0
    assert items == []

    assert repository.delete_material(user.id, first.id) is True
    assert repository.get_material(user.id, first.id) is None
    assert repository.delete_material(user.id, first.id) is False
