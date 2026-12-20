"""Offline, in-process end-to-end acceptance for the whole JobPilot pipeline.

One deterministic test drives every milestone through the real FastAPI test
client and a per-test in-memory database, with **no external network**:

    release surface -> register/login -> resume create+PATCH -> seeded jobs
    -> rules match (strong vs disjoint) -> materials (rules) -> prepare
    (materials LLM mocked) -> status applied -> cross-user isolation.

Only the optional LLM helpers are monkeypatched; the recruitment-site crawler is
never invoked. Job rows are seeded directly through the SQLModel session to stand
in for crawled postings (two different sites), so nothing here touches a browser.
"""

from __future__ import annotations

import uuid

from sqlmodel import Session, select

import app.materials.engine as materials_engine
import app.materials.llm as materials_llm
from app.models import ApplicationEvent, Job

# The resume's known skill vocabulary used to build a strong vs disjoint job.
_RESUME_SKILLS = [{"name": "Python", "keywords": ["SQL", "Docker"]}]


def _auth(client, email: str) -> dict[str, str]:
    """Register then log in a fresh user; return a ready ``Bearer`` header."""
    credentials = {"email": email, "password": "e2e-pass-123"}
    registered = client.post("/api/auth/register", json=credentials)
    assert registered.status_code == 201, registered.text
    login = client.post("/api/auth/login", json=credentials)
    assert login.status_code == 200, login.text
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _user_id(client, headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _seed_job(
    engine,
    user_id: int,
    *,
    site: str,
    title: str,
    company: str,
    tags: list[str],
    jd: str,
    url: str,
) -> int:
    """Insert one job row directly (standing in for a crawled posting)."""
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site=site,
            external_id=str(uuid.uuid4()),
            url=url,
            title=title,
            company=company,
            city="Shanghai",
            salary_text="20-30K",
            tags=tags,
            jd=jd,
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def test_offline_end_to_end_pipeline(client, engine, monkeypatch):
    # --- 0. Release surface is up (name only; the dedicated version test owns
    #        the exact value/secret assertions). ------------------------------
    version = client.get("/api/version")
    assert version.status_code == 200, version.text
    assert version.json()["name"] == "JobPilot"

    # --- 1. Register + login two isolated users. ---------------------------
    headers = _auth(client, "e2e-main@x.com")
    other_headers = _auth(client, "e2e-other@x.com")
    user_id = _user_id(client, headers)
    other_id = _user_id(client, other_headers)
    assert user_id != other_id

    # --- 2. Create a resume, then PATCH in a known skill set. --------------
    created = client.post(
        "/api/resumes",
        headers=headers,
        json={
            "name": "E2E Resume",
            "data": {"basics": {"name": "张三", "headline": "后端工程师"}},
        },
    )
    assert created.status_code == 201, created.text
    resume_id = created.json()["id"]

    patched = client.patch(
        f"/api/resumes/{resume_id}",
        headers=headers,
        json={
            "data": {
                "basics": {"name": "张三", "headline": "后端工程师"},
                "summary": "五年后端开发经验。",
                "skills": _RESUME_SKILLS,
                "work": [
                    {
                        "company": "OldCo",
                        "position": "后端工程师",
                        "startDate": "2018",
                        "endDate": "2023",
                    }
                ],
                "education": [{"school": "示例大学", "studyType": "本科"}],
            }
        },
    )
    assert patched.status_code == 200, patched.text
    stored_skills = {skill["name"] for skill in patched.json()["data"]["skills"]}
    assert "Python" in stored_skills

    # --- 3. Seed two jobs (two sites): strong overlap vs disjoint. ---------
    strong_job = _seed_job(
        engine,
        user_id,
        site="boss",
        title="Python SQL Docker Engineer",
        company="Acme",
        tags=["Python", "SQL", "Docker"],
        jd="Python SQL Docker backend role",
        url="https://example.test/jobs/strong",
    )
    weak_job = _seed_job(
        engine,
        user_id,
        site="liepin",
        title="Java Kubernetes Rust Developer",
        company="Beta",
        tags=["Java", "Kubernetes", "Rust"],
        jd="Java Kubernetes Rust services",
        url="https://example.test/jobs/weak",
    )

    # --- 4. Rules-only match: strong >=80/strong, disjoint <40/weak. --------
    strong_match = client.post(
        f"/api/jobs/{strong_job}/match",
        headers=headers,
        json={"resume_id": resume_id},
    )
    assert strong_match.status_code == 200, strong_match.text
    strong_body = strong_match.json()
    assert strong_body["engine"] == "rules"
    assert strong_body["score"] >= 80, strong_body
    assert strong_body["verdict"] == "strong", strong_body

    weak_match = client.post(
        f"/api/jobs/{weak_job}/match",
        headers=headers,
        json={"resume_id": resume_id},
    )
    assert weak_match.status_code == 200, weak_match.text
    weak_body = weak_match.json()
    assert weak_body["engine"] == "rules"
    assert weak_body["score"] < 40, weak_body
    assert weak_body["verdict"] == "weak", weak_body

    # --- 5. Deterministic materials (use_llm=false), bounded. --------------
    greeting = client.post(
        f"/api/jobs/{strong_job}/materials",
        headers=headers,
        json={"kind": "greeting", "resume_id": resume_id, "use_llm": False},
    )
    assert greeting.status_code == 200, greeting.text
    greeting_body = greeting.json()
    assert greeting_body["engine"] == "rules"
    assert greeting_body["text"]
    assert len(greeting_body["text"]) <= 300
    assert greeting_body["content"]["text"] == greeting_body["text"]

    tailored = client.post(
        f"/api/jobs/{strong_job}/materials",
        headers=headers,
        json={"kind": "tailored_resume", "resume_id": resume_id, "use_llm": False},
    )
    assert tailored.status_code == 200, tailored.text
    tailored_body = tailored.json()
    assert tailored_body["engine"] == "rules"
    assert tailored_body["text"] == ""
    assert isinstance(tailored_body["content"], dict)
    assert tailored_body["content"].get("summary")
    assert len(tailored_body["content"]["summary"]) <= 300

    # --- 6. Prepare (materials LLM mocked -> no socket) -------------------
    # Any real HTTP client would blow up; the LLM helpers are replaced with
    # deterministic fakes so no request can ever leave the process.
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

    monkeypatch.setattr(materials_engine, "llm_tailored_resume", fake_tailored)
    monkeypatch.setattr(materials_engine, "llm_text", fake_text)

    prepared = client.post(
        "/api/applications/prepare",
        headers=headers,
        json={"job_id": strong_job, "resume_id": resume_id, "use_llm": False},
    )
    assert prepared.status_code == 200, prepared.text
    prepared_body = prepared.json()
    assert prepared_body["application"]["status"] == "preparing"
    assert prepared_body["job_url"] == "https://example.test/jobs/strong"
    assert set(prepared_body["materials"].keys()) == {"tailored_resume", "greeting"}
    prep_events = prepared_body["application"]["events"]
    assert len(prep_events) == 1
    assert prep_events[0]["kind"] == "status"
    application_id = prepared_body["application"]["id"]
    # Existing materials were reused, so the patched LLM was never touched.
    assert calls == {"tailored": 0, "text": 0}

    # The patched LLM path is genuinely the one that runs when asked for: a
    # second prepare with a mocked usable config produces engine="llm" output
    # with zero real HTTP.
    monkeypatch.setattr(
        "app.applications.service.resolve_user_llm_config",
        lambda session, user: ("https://llm.invalid", "key", "mock-model"),
    )
    llm_prepared = client.post(
        "/api/applications/prepare",
        headers=headers,
        json={"job_id": weak_job, "resume_id": resume_id, "use_llm": True},
    )
    assert llm_prepared.status_code == 200, llm_prepared.text
    llm_body = llm_prepared.json()
    assert llm_body["materials"]["tailored_resume"]["engine"] == "llm"
    assert llm_body["materials"]["greeting"]["engine"] == "llm"
    assert calls == {"tailored": 1, "text": 1}

    # --- 7. Move to applied: applied_at set, events contiguous. -----------
    applied = client.patch(
        f"/api/applications/{application_id}",
        headers=headers,
        json={"status": "applied"},
    )
    assert applied.status_code == 200, applied.text
    applied_body = applied.json()
    assert applied_body["status"] == "applied"
    assert applied_body["applied_at"] is not None
    assert [event["sequence"] for event in applied_body["events"]] == [1, 2]

    with Session(engine) as session:
        events = session.exec(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == application_id)
            .order_by(ApplicationEvent.sequence.asc())
        ).all()
    assert [event.sequence for event in events] == [1, 2]

    # --- 8. Cross-user isolation: a couple of fixed 404s. -----------------
    assert (
        client.get(f"/api/jobs/{strong_job}/match", headers=other_headers).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/jobs/{strong_job}/match", headers=other_headers, json={}
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"/api/applications/{application_id}", headers=other_headers
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/applications/prepare",
            headers=other_headers,
            json={"job_id": strong_job, "resume_id": resume_id},
        ).status_code
        == 404
    )
