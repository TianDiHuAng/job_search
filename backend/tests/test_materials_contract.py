"""Deterministic M5 tailored-materials contract tests (Task 5 integrated acceptance).

These tests pin the end-to-end acceptance criteria for the M5 material APIs against
the isolated in-memory database. They never touch the network, a live LLM endpoint,
or the real runtime database: the deterministic path is exercised with
``use_llm=False`` and the LLM-failure path is forced *inside* the process (a bad
``base_url`` / an unusable config), so a real network call would make the test fail.

The contract, through the same HTTP surface the frontend uses:

(a) generating a greeting + a tailored resume with ``use_llm=False`` returns a 200
    with ``engine="rules"``, bounded lengths, present greeting/text, and a tailored
    ``content`` dict carrying ``summary`` + ``skills`` whose ``work``/``education``
    are copied verbatim from the base resume (no fabricated employer/school/skill);
(b) re-generating the same ``(user, job, resume, kind)`` keeps exactly one
    ``Material`` row (DB count) and reuses the same id (idempotent upsert);
(c) cross-user generate/get/delete is always a fixed 404 and never mutates the
    owner's row;
(d) an LLM failure (bad ``base_url`` / unusable config) degrades to
    ``engine="rules"`` with a 200 -- never a 500, no network call, no key leak;
(e) ``MaterialOut`` exposes exactly the allow-listed keys; no raw job data,
    credentials, or LLM key ever appears in the payload;
(f) ``DELETE`` returns 204 (empty body) then 404 on a repeat delete.
"""

from __future__ import annotations

import uuid

import pytest
from sqlmodel import Session, select

from app.materials.builders import (
    MAX_COVER_LETTER_CHARS,
    MAX_GREETING_CHARS,
    MAX_SUMMARY_CHARS,
)
from app.models import Job, Material, Resume
from app.routers import materials as materials_module

# Exact response contract: allow-listed fields only (no raw job fields, no secrets).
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
    """A base JSON Resume with real employer/school facts to prove non-fabrication."""
    return {
        "basics": {"name": "张三", "headline": "后端工程师"},
        "summary": "五年后端开发经验。",
        "skills": [
            {"name": "Python", "keywords": ["SQL", "Django"]},
            {"name": "SQL"},
            {"name": "REST"},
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
    jd: str = "Python SQL Django REST backend",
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
            data=data if data is not None else _base_resume(),
        )
        session.add(resume)
        session.commit()
        session.refresh(resume)
        return resume.id


def _count_materials(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(Material).where(Material.user_id == user_id)
            ).all()
        )


def _seed_material(
    engine, user_id: int, job_id: int, resume_id: int, *, kind: str = "greeting"
) -> int:
    with Session(engine) as session:
        material = Material(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            kind=kind,
            content={"text": "您好"},
            text="您好",
            engine="rules",
            model=None,
        )
        session.add(material)
        session.commit()
        session.refresh(material)
        return material.id


# ---------------------------------------------------------------------------
# (a) Deterministic greeting + tailored resume: rules engine, bounded, no fabrication
# ---------------------------------------------------------------------------


def test_deterministic_greeting_and_tailored_resume_use_rules_without_network(
    client, engine, auth_headers, monkeypatch
):
    # Any attempt to reach the network would raise and surface as a 500; the
    # deterministic path must never call it.
    import app.materials.llm as llm_module

    monkeypatch.setattr(
        llm_module.httpx,
        "AsyncClient",
        lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("network must not be used for use_llm=False")
        ),
    )

    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_base_resume())
    job_id = _seed_job(engine, user_id)

    # --- greeting ---------------------------------------------------------
    greeting_resp = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting", "resume_id": resume_id, "use_llm": False},
    )
    assert greeting_resp.status_code == 200, greeting_resp.text
    greeting = greeting_resp.json()
    assert greeting["kind"] == "greeting"
    assert greeting["engine"] == "rules"
    assert greeting["model"] is None
    assert greeting["text"]  # non-empty human-readable greeting
    assert greeting["content"]["text"] == greeting["text"]
    assert 0 < len(greeting["text"]) <= MAX_GREETING_CHARS
    # Greeting references the target company and the candidate (no fabrication
    # here: name/headline come straight from the base resume).
    assert "张三" in greeting["text"]
    assert "Acme" in greeting["text"]

    # --- tailored resume --------------------------------------------------
    tailored_resp = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "tailored_resume", "resume_id": resume_id, "use_llm": False},
    )
    assert tailored_resp.status_code == 200, tailored_resp.text
    tailored = tailored_resp.json()
    assert tailored["kind"] == "tailored_resume"
    assert tailored["engine"] == "rules"
    assert tailored["model"] is None
    assert tailored["text"] == ""  # flattened text is empty for tailored resumes

    content = tailored["content"]
    assert isinstance(content, dict)
    assert isinstance(content.get("summary"), str) and content["summary"]
    assert len(content["summary"]) <= MAX_SUMMARY_CHARS
    assert isinstance(content.get("skills"), list) and content["skills"]

    # Non-fabrication: every structured fact section is copied verbatim from the
    # base resume (no invented employer, school, or date).
    base = _base_resume()
    assert content["work"] == base["work"]
    assert content["education"] == base["education"]
    base_skill_names = {
        entry["name"] for entry in base["skills"] if isinstance(entry, dict)
    }
    tailored_skill_names = {
        entry["name"]
        for entry in content["skills"]
        if isinstance(entry, dict) and entry.get("name")
    }
    assert tailored_skill_names <= base_skill_names  # no invented skills

    # --- cover letter bounds (part of the same deterministic contract) ----
    cover_resp = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "cover_letter", "resume_id": resume_id, "use_llm": False},
    )
    assert cover_resp.status_code == 200, cover_resp.text
    cover = cover_resp.json()
    assert cover["engine"] == "rules"
    assert cover["text"]
    assert 0 < len(cover["text"]) <= MAX_COVER_LETTER_CHARS


# ---------------------------------------------------------------------------
# (b) Regenerating the same quadruple keeps exactly one row (idempotent upsert)
# ---------------------------------------------------------------------------


def test_regenerate_same_user_job_resume_kind_keeps_exactly_one_row(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_base_resume())
    job_id = _seed_job(engine, user_id)

    payload = {"kind": "greeting", "resume_id": resume_id, "use_llm": False}
    responses = [
        client.post(f"/api/jobs/{job_id}/materials", headers=auth_headers, json=payload)
        for _ in range(3)
    ]
    for response in responses:
        assert response.status_code == 200, response.text

    # Every regeneration updates the same row (same id) and never inserts a
    # duplicate: exactly one Material row for the user, keyed by the quadruple.
    ids = {response.json()["id"] for response in responses}
    assert len(ids) == 1
    assert _count_materials(engine, user_id) == 1

    # A different kind is a *different* row for the same job/resume.
    other = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "tailored_resume", "resume_id": resume_id, "use_llm": False},
    )
    assert other.status_code == 200, other.text
    assert _count_materials(engine, user_id) == 2


# ---------------------------------------------------------------------------
# (c) Cross-user generate/get/delete is always a fixed 404
# ---------------------------------------------------------------------------


def test_cross_user_generate_get_delete_are_404(
    client, engine, auth_headers, other_auth_headers
):
    owner_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    assert owner_id != other_id

    owner_resume = _seed_resume(engine, owner_id, data=_base_resume())
    owner_job = _seed_job(engine, owner_id)

    created = client.post(
        f"/api/jobs/{owner_job}/materials",
        headers=auth_headers,
        json={"kind": "greeting", "resume_id": owner_resume, "use_llm": False},
    )
    assert created.status_code == 200, created.text
    material_id = created.json()["id"]

    # The second user cannot generate for the owner's job (fixed 404).
    cross_generate = client.post(
        f"/api/jobs/{owner_job}/materials",
        headers=other_auth_headers,
        json={"kind": "greeting"},
    )
    assert cross_generate.status_code == 404
    assert cross_generate.json()["detail"] == materials_module._ERR_JOB_NOT_FOUND

    # The second user cannot read or delete the owner's material (fixed 404).
    cross_get = client.get(f"/api/materials/{material_id}", headers=other_auth_headers)
    assert cross_get.status_code == 404
    assert cross_get.json()["detail"] == materials_module._ERR_MATERIAL_NOT_FOUND

    cross_delete = client.delete(
        f"/api/materials/{material_id}", headers=other_auth_headers
    )
    assert cross_delete.status_code == 404
    assert cross_delete.json()["detail"] == materials_module._ERR_MATERIAL_NOT_FOUND

    # The owner's row is untouched and still visible to the owner.
    assert _count_materials(engine, owner_id) == 1
    assert client.get(f"/api/materials/{material_id}", headers=auth_headers).status_code == 200


# ---------------------------------------------------------------------------
# (d) LLM failure degrades to rules; no 500; no network; no key leak
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("config", "expect_warning"),
    [
        # Usable config, malformed base_url: httpx.URL cannot parse it -> safe
        # config error -> rules fallback with one bounded warning.
        (("http://[::1", "api-secret", "review-model"), True),
        (("not a url", "api-secret", "review-model"), True),
        ((":://bad", "api-secret", "review-model"), True),
        # Unusable (empty) config: the LLM is skipped entirely, pure rules, no warning.
        (("", "", ""), False),
    ],
)
def test_llm_failure_degrades_to_rules_without_500(
    client, engine, auth_headers, monkeypatch, config, expect_warning
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_base_resume())
    job_id = _seed_job(engine, user_id)

    # Any attempt to reach the network would raise and surface as a 500, proving
    # the fallback happens purely in-process.
    import app.materials.llm as llm_module

    def _no_network(*args, **kwargs):
        raise AssertionError("LLM network must not be called for a bad config")

    monkeypatch.setattr(llm_module.httpx, "AsyncClient", _no_network)

    # Force the router to resolve a per-user config with the bad shape/URL.
    monkeypatch.setattr(
        materials_module,
        "_resolve_llm_config",
        lambda session, user, use_llm: config,
    )

    for kind in ("greeting", "tailored_resume"):
        response = client.post(
            f"/api/jobs/{job_id}/materials",
            headers=auth_headers,
            json={"kind": kind, "resume_id": resume_id, "use_llm": True},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["engine"] == "rules"
        assert body["model"] is None
        # No key/credential leaks through the response or the fallback warning.
        assert "api-secret" not in response.text
        if kind == "greeting":
            assert body["text"]
        else:
            assert isinstance(body["content"], dict)
        if expect_warning:
            assert body["content"].get("warning")
        else:
            assert "warning" not in body["content"]


# ---------------------------------------------------------------------------
# (e) MaterialOut exposes only the allow-list; no raw data or credentials
# ---------------------------------------------------------------------------


def test_material_output_is_exact_allow_list_without_raw_or_credentials(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    resume_id = _seed_resume(engine, user_id, data=_base_resume())
    raw_marker = "RAW-ONLY-SECRET-MARKER"
    job_id = _seed_job(
        engine,
        user_id,
        raw={"jd": raw_marker, "html": f"<div>{raw_marker}</div>"},
    )

    response = client.post(
        f"/api/jobs/{job_id}/materials",
        headers=auth_headers,
        json={"kind": "greeting", "resume_id": resume_id, "use_llm": False},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    # Exactly the allow-listed keys: nothing extra (no raw, no user_id, no secrets).
    assert set(body.keys()) == _MATERIAL_OUT_FIELDS
    assert "raw" not in body
    assert "user_id" not in body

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


# ---------------------------------------------------------------------------
# (f) Delete returns 204 then 404
# ---------------------------------------------------------------------------


def test_delete_returns_204_then_404(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id, data=_base_resume())
    material_id = _seed_material(engine, user_id, job_id, resume_id)

    deleted = client.delete(f"/api/materials/{material_id}", headers=auth_headers)
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert _count_materials(engine, user_id) == 0

    assert (
        client.get(f"/api/materials/{material_id}", headers=auth_headers).status_code
        == 404
    )
    again = client.delete(f"/api/materials/{material_id}", headers=auth_headers)
    assert again.status_code == 404
    assert again.json()["detail"] == materials_module._ERR_MATERIAL_NOT_FOUND
