"""API contract tests for the authenticated crawler/session/job endpoints."""

from __future__ import annotations

import inspect

import pytest
from fastapi.params import Depends as DependsParam
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.crawler.browser import BrowserProviderError
from app.crawler.types import LoginFlow, LoginState
from app.db import get_session
from app.deps import get_current_user
from app.main import create_app
from app.models import CrawlTask, CrawlTaskEvent, Job, SiteSession, User
from app.routers import crawler as crawler_module
from app.routers.crawler import get_browser_provider, get_session_factory, get_stream_user_id
from app.security import create_access_token


class FakeLoginProvider:
    """Deterministic provider that never touches a real browser."""

    def __init__(self) -> None:
        self.valid: dict[tuple[str, str], str] = {}
        self.state = LoginState.NEEDS_LOGIN

    async def begin_login(self, user_id: str, site: str) -> LoginFlow:
        flow_id = "opaque-flow-id"
        self.valid[(str(user_id), flow_id)] = site
        return LoginFlow(flow_id=flow_id, state=LoginState.NEEDS_LOGIN, site=site)

    async def get_login_flow(self, user_id: str, flow_id: str) -> LoginFlow:
        if (str(user_id), flow_id) not in self.valid:
            raise BrowserProviderError()
        return LoginFlow(
            flow_id=flow_id,
            state=self.state,
            site=self.valid[(str(user_id), flow_id)],
        )

    def storage_ref_for_flow(self, user_id: str, flow_id: str) -> str:
        if (str(user_id), flow_id) not in self.valid or self.state is not LoginState.READY:
            raise BrowserProviderError()
        return "opaque-storage-ref"


@pytest.fixture
def provider() -> FakeLoginProvider:
    return FakeLoginProvider()


@pytest.fixture(name="api")
def api_fixture(engine, provider):
    app = create_app()

    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_session_factory] = lambda: (
        lambda: Session(engine)
    )
    app.dependency_overrides[get_browser_provider] = lambda: provider
    with TestClient(app) as test_client:
        yield test_client


def _register(api: TestClient, email: str) -> dict[str, str]:
    password = "pass123"
    api.post("/api/auth/register", json={"email": email, "password": password})
    login = api.post("/api/auth/login", json={"email": email, "password": password})
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _user_id(api: TestClient, headers: dict[str, str]) -> int:
    return api.get("/api/auth/me", headers=headers).json()["id"]


@pytest.fixture(name="auth")
def auth_fixture(api):
    return _register(api, "one@x.com")


@pytest.fixture(name="other")
def other_fixture(api):
    return _register(api, "two@x.com")


def _seed_session(engine, user_id: int, *, site: str = "boss", status: str = "ready") -> None:
    with Session(engine) as session:
        session.add(SiteSession(user_id=user_id, site=site, status=status, storage_ref="seed-ref"))
        session.commit()


def _create_task(api: TestClient, headers: dict[str, str], *, site: str = "boss"):
    return api.post(
        "/api/crawl-tasks",
        headers=headers,
        json={"site": site, "params": {"keywords": ["python"], "cities": ["Shanghai"], "max_pages": 2}},
    )


def _seed_job(engine, user_id: int, *, title: str, company: str, city: str, site: str = "boss") -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site=site,
            external_id=f"{title}-{company}-{user_id}",
            url="https://www.zhipin.com/job_detail/1.html",
            title=title,
            company=company,
            city=city,
            salary_text="20-30K",
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def test_all_crawler_routes_require_bearer_auth(api):
    assert api.get("/api/site-sessions").status_code == 401
    assert api.get("/api/preferences").status_code == 401
    assert api.put("/api/preferences", json={}).status_code == 401
    assert api.get("/api/crawl-tasks").status_code == 401
    assert api.post("/api/crawl-tasks", json={"site": "boss", "params": {}}).status_code == 401
    assert api.post("/api/site-sessions/boss/login").status_code == 401
    assert api.get("/api/crawl-tasks/1/events").status_code == 401
    assert api.get("/api/jobs").status_code == 401
    assert api.get("/api/jobs/1").status_code == 401


def test_login_flow_never_returns_secrets_and_marks_session_ready(api, provider, engine, auth):
    started = api.post("/api/site-sessions/boss/login", headers=auth)
    assert started.status_code == 200
    body = started.json()
    assert body["flow_id"]
    assert body["state"] == "needs_login"
    assert "storage_ref" not in started.text
    assert "cookie" not in started.text.lower()

    # Still signing in.
    pending = api.get(f"/api/site-sessions/boss/login/{body['flow_id']}", headers=auth)
    assert pending.status_code == 200
    assert pending.json()["state"] == "needs_login"
    assert api.get("/api/site-sessions", headers=auth).json()[0]["status"] == "needs_login"

    provider.state = LoginState.READY
    ready = api.get(f"/api/site-sessions/boss/login/{body['flow_id']}", headers=auth)
    assert ready.status_code == 200
    assert ready.json()["state"] == "ready"
    assert "opaque-storage-ref" not in ready.text
    assert "storage_ref" not in ready.text

    sessions = api.get("/api/site-sessions", headers=auth).json()
    assert sessions[0]["site"] == "boss"
    assert sessions[0]["status"] == "ready"
    assert "storage_ref" not in sessions[0]

    with Session(engine) as session:
        row = session.exec(select(SiteSession).where(SiteSession.site == "boss")).first()
        assert row.status == "ready"
        assert row.storage_ref == "opaque-storage-ref"


def test_unknown_login_flow_is_404_and_unsupported_site_rejected(api, auth):
    assert api.get("/api/site-sessions/boss/login/does-not-exist", headers=auth).status_code == 404
    assert api.post("/api/site-sessions/unknown/login", headers=auth).status_code == 400


def test_list_site_sessions_optional_site_filter(api, auth, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id, site="liepin", status="ready")

    # Valid site -> only that site's status row.
    only = api.get("/api/site-sessions", headers=auth, params={"site": "liepin"})
    assert only.status_code == 200
    assert [row["site"] for row in only.json()] == ["liepin"]
    assert only.json()[0]["status"] == "ready"

    # Unsupported site -> fixed 400.
    unknown = api.get("/api/site-sessions", headers=auth, params={"site": "unknown"})
    assert unknown.status_code == 400

    # Omitted -> every supported site.
    all_rows = api.get("/api/site-sessions", headers=auth).json()
    assert {row["site"] for row in all_rows} == {"boss", "liepin", "shixiseng"}


def test_preference_roundtrip_and_user_isolation(api, auth, other):
    put = api.put(
        "/api/preferences",
        headers=auth,
        json={
            "target_roles": ["Backend Engineer"],
            "cities": ["Shanghai"],
            "salary_min": 20000,
            "salary_max": 40000,
            "job_type": "full_time",
            "experience_level": "mid",
            "degree": "bachelor",
            "remote_ok": True,
        },
    )
    assert put.status_code == 200
    assert put.json()["target_roles"] == ["Backend Engineer"]
    assert put.json()["remote_ok"] is True

    mine = api.get("/api/preferences", headers=auth).json()
    assert mine["cities"] == ["Shanghai"]
    assert mine["salary_min"] == 20000

    # The second user sees defaults, never the first user's row.
    theirs = api.get("/api/preferences", headers=other).json()
    assert theirs["target_roles"] == []
    assert theirs["cities"] == []
    assert theirs["salary_min"] is None


def test_create_task_requires_ready_session(api, auth, engine):
    missing = _create_task(api, auth)
    assert missing.status_code == 409

    with Session(engine) as session:
        user_id = session.exec(select(User.id).where(User.email == "one@x.com")).first()
    _seed_session(engine, user_id, status="needs_login")
    still_missing = _create_task(api, auth)
    assert still_missing.status_code == 409


def test_create_list_and_get_task_scoped_to_user(api, auth, other, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id)

    created = _create_task(api, auth)
    assert created.status_code == 201
    task = created.json()
    assert task["site"] == "boss"
    assert task["status"] == "queued"
    assert task["params"]["keywords"] == ["python"]

    mine = api.get("/api/crawl-tasks", headers=auth).json()
    assert [item["id"] for item in mine] == [task["id"]]
    assert api.get(f"/api/crawl-tasks/{task['id']}", headers=auth).status_code == 200

    # Another user cannot list, read, or control it.
    assert api.get("/api/crawl-tasks", headers=other).json() == []
    assert api.get(f"/api/crawl-tasks/{task['id']}", headers=other).status_code == 404
    assert api.post(f"/api/crawl-tasks/{task['id']}/pause", headers=other).status_code == 404
    assert api.post(f"/api/crawl-tasks/{task['id']}/cancel", headers=other).status_code == 404
    assert api.get(f"/api/crawl-tasks/{task['id']}/events", headers=other).status_code == 404


def test_duplicate_active_task_is_rejected(api, auth, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id)
    assert _create_task(api, auth).status_code == 201
    assert _create_task(api, auth).status_code == 409


def test_task_lifecycle_pause_resume_cancel(api, auth, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id)
    task_id = _create_task(api, auth).json()["id"]

    paused = api.post(f"/api/crawl-tasks/{task_id}/pause", headers=auth)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    resumed = api.post(f"/api/crawl-tasks/{task_id}/resume", headers=auth)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "queued"

    cancelled = api.post(f"/api/crawl-tasks/{task_id}/cancel", headers=auth)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # Illegal transitions are fixed safe conflicts, not state detail leaks.
    assert api.post(f"/api/crawl-tasks/{task_id}/pause", headers=auth).status_code == 409
    assert api.post(f"/api/crawl-tasks/{task_id}/resume", headers=auth).status_code == 409


def test_absent_task_id_is_404(api, auth):
    assert api.get("/api/crawl-tasks/999", headers=auth).status_code == 404
    assert api.post("/api/crawl-tasks/999/pause", headers=auth).status_code == 404


def test_job_filters_pagination_and_isolation(api, auth, other, engine):
    mine_id = _user_id(api, auth)
    other_id = _user_id(api, other)
    _seed_job(engine, mine_id, title="Python Engineer", company="Acme", city="Shanghai")
    _seed_job(engine, mine_id, title="Java Developer", company="Beta", city="Beijing")
    _seed_job(engine, other_id, title="Python Engineer", company="Acme", city="Shanghai")

    by_title = api.get("/api/jobs?title=python", headers=auth).json()
    assert by_title["total"] == 1
    assert by_title["items"][0]["title"] == "Python Engineer"

    by_company = api.get("/api/jobs?company=beta", headers=auth).json()
    assert by_company["total"] == 1
    assert by_company["items"][0]["company"] == "Beta"

    by_location = api.get("/api/jobs?location=shanghai", headers=auth).json()
    assert by_location["total"] == 1
    assert "raw" not in by_location["items"][0]

    page = api.get("/api/jobs?limit=1&offset=0", headers=auth).json()
    assert page["total"] == 2
    assert len(page["items"]) == 1


def test_job_detail_is_user_scoped(api, auth, other, engine):
    other_id = _user_id(api, other)
    other_job = _seed_job(engine, other_id, title="Secret Role", company="Hidden", city="Shanghai")
    assert api.get(f"/api/jobs/{other_job}", headers=auth).status_code == 404
    assert api.get("/api/jobs/999", headers=auth).status_code == 404


def test_job_out_includes_detail_only_when_raw_detail_is_a_dict(api, auth, engine):
    user_id = _user_id(api, auth)
    with Session(engine) as session:
        with_detail = Job(
            user_id=user_id,
            site="boss",
            external_id="detail-1",
            url="https://www.zhipin.com/job_detail/detail-1.html",
            title="数据工程师",
            company="示例公司",
            raw={
                "site": "boss",
                "page": 1,
                "detail": {
                    "contact_name": "王女士",
                    "address": "北京·海淀区",
                    "benefits": ["五险一金", "弹性工作"],
                },
            },
        )
        no_detail = Job(
            user_id=user_id,
            site="boss",
            external_id="detail-2",
            url="https://www.zhipin.com/job_detail/detail-2.html",
            title="后端工程师",
            company="示例公司",
            raw={"site": "boss", "detail": "not-a-dict"},
        )
        session.add(with_detail)
        session.add(no_detail)
        session.commit()
        session.refresh(with_detail)
        session.refresh(no_detail)
        with_detail_id = with_detail.id
        no_detail_id = no_detail.id

    body = api.get(f"/api/jobs/{with_detail_id}", headers=auth).json()
    assert body["detail"] == {
        "contact_name": "王女士",
        "address": "北京·海淀区",
        "benefits": ["五险一金", "弹性工作"],
    }
    assert "raw" not in body

    other_body = api.get(f"/api/jobs/{no_detail_id}", headers=auth).json()
    assert other_body["detail"] is None


def test_sse_replays_only_events_after_last_event_id(api, auth, engine):
    user_id = _user_id(api, auth)
    with Session(engine) as session:
        task = CrawlTask(user_id=user_id, site="boss", status="completed", params={})
        session.add(task)
        session.commit()
        session.refresh(task)
        task_id = task.id
        for sequence, kind in ((1, "started"), (2, "progress"), (3, "completed")):
            session.add(
                CrawlTaskEvent(
                    task_id=task_id,
                    sequence=sequence,
                    kind=kind,
                    message="ok",
                    payload={"sequence": sequence},
                )
            )
        session.commit()

    with api.stream(
        "GET",
        f"/api/crawl-tasks/{task_id}/events",
        headers={**auth, "Last-Event-ID": "1"},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())

    assert "id: 2" in text
    assert "id: 3" in text
    assert "id: 1\n" not in text
    assert "event: progress" in text
    assert "event: completed" in text


def test_sse_without_last_event_id_replays_all_and_hides_other_users(api, auth, other, engine):
    user_id = _user_id(api, auth)
    with Session(engine) as session:
        task = CrawlTask(user_id=user_id, site="boss", status="completed", params={})
        session.add(task)
        session.commit()
        session.refresh(task)
        task_id = task.id
        session.add(CrawlTaskEvent(task_id=task_id, sequence=1, kind="completed", message="done"))
        session.commit()

    with api.stream("GET", f"/api/crawl-tasks/{task_id}/events", headers=auth) as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())
    assert "id: 1" in text
    assert "event: completed" in text

    assert api.get(f"/api/crawl-tasks/{task_id}/events", headers=other).status_code == 404


# ---------------------------------------------------------------------------
# Review fix round 1: SSE resource bounds, login-flow site binding, M2 bounds
# ---------------------------------------------------------------------------


def _seed_task(engine, user_id: int, *, status: str = "running") -> int:
    with Session(engine) as session:
        task = CrawlTask(user_id=user_id, site="boss", status=status, params={})
        session.add(task)
        session.commit()
        session.refresh(task)
        return task.id


def test_login_flow_is_bound_to_its_issued_site(api, provider, auth, monkeypatch):
    started = api.post("/api/site-sessions/boss/login", headers=auth)
    flow_id = started.json()["flow_id"]

    # Temporarily treat a second site as supported so we can request the boss
    # flow id under a different site path.
    monkeypatch.setattr(crawler_module, "_SUPPORTED_SITES", {"boss", "liepin"})
    mismatch = api.get(f"/api/site-sessions/liepin/login/{flow_id}", headers=auth)
    assert mismatch.status_code == 404
    assert "storage_ref" not in mismatch.text
    # The same flow is still readable under the site it was issued for.
    assert api.get(f"/api/site-sessions/boss/login/{flow_id}", headers=auth).status_code == 200


def test_create_task_rejects_oversized_or_deep_filters(api, auth, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id)

    deep: dict = {}
    node = deep
    for _ in range(8):
        node["n"] = {}
        node = node["n"]
    too_deep = api.post(
        "/api/crawl-tasks",
        headers=auth,
        json={"site": "boss", "params": {"max_pages": 1, "filters": deep}},
    )
    assert too_deep.status_code == 422

    too_large = api.post(
        "/api/crawl-tasks",
        headers=auth,
        json={"site": "boss", "params": {"max_pages": 1, "filters": {"q": "x" * 9000}}},
    )
    assert too_large.status_code == 422

    # A small valid filters blob is still accepted.
    assert _create_task(api, auth).status_code == 201


def test_preference_rejects_inverted_salary_range(api, auth):
    inverted = api.put(
        "/api/preferences",
        headers=auth,
        json={"salary_min": 50000, "salary_max": 10000},
    )
    assert inverted.status_code == 422

    valid = api.put(
        "/api/preferences",
        headers=auth,
        json={"salary_min": 10000, "salary_max": 50000},
    )
    assert valid.status_code == 200
    assert valid.json()["salary_min"] == 10000


def test_sse_non_terminal_stream_ends_after_idle_timeout(api, auth, engine, monkeypatch):
    user_id = _user_id(api, auth)
    task_id = _seed_task(engine, user_id, status="running")
    with Session(engine) as session:
        session.add(CrawlTaskEvent(task_id=task_id, sequence=1, kind="started", message="go"))
        session.commit()

    monkeypatch.setattr(
        crawler_module,
        "sse_limits",
        crawler_module.SseLimits(
            poll_interval=0.01, heartbeat_interval=30.0, idle_timeout=0.15, max_lifetime=10.0
        ),
    )
    with api.stream("GET", f"/api/crawl-tasks/{task_id}/events", headers=auth) as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())

    assert "id: 1" in text
    assert "event: idle" in text
    assert "event: completed" not in text


def test_sse_emits_keepalive_heartbeats_and_bounded_lifetime(api, auth, engine, monkeypatch):
    user_id = _user_id(api, auth)
    task_id = _seed_task(engine, user_id, status="running")

    monkeypatch.setattr(
        crawler_module,
        "sse_limits",
        crawler_module.SseLimits(
            poll_interval=0.01, heartbeat_interval=0.03, idle_timeout=30.0, max_lifetime=0.15
        ),
    )
    with api.stream("GET", f"/api/crawl-tasks/{task_id}/events", headers=auth) as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())

    assert ": keep-alive" in text
    assert "event: timeout" in text


def _endpoint_dependency_functions(func) -> list:
    """Return the direct dependency callables declared by an endpoint."""
    result = []
    for parameter in inspect.signature(func).parameters.values():
        default = parameter.default
        if isinstance(default, DependsParam):
            result.append(default.dependency)
    return result


def test_sse_route_dependency_graph_has_no_request_scoped_session():
    """Regression F1: the SSE route must not pull get_session/get_current_user."""
    route_deps = _endpoint_dependency_functions(crawler_module.stream_crawl_task_events)
    assert get_session not in route_deps
    assert get_current_user not in route_deps
    assert get_stream_user_id in route_deps
    assert get_session_factory in route_deps

    # The lightweight auth dependency must also avoid a request-scoped session;
    # it only uses the (session-free) factory dependency.
    auth_deps = _endpoint_dependency_functions(get_stream_user_id)
    assert get_session not in auth_deps
    assert get_current_user not in auth_deps
    assert get_session_factory in auth_deps


def test_sse_auth_rejects_bad_token_and_unknown_user(api):
    bad = api.get(
        "/api/crawl-tasks/1/events",
        headers={"Authorization": "badtoken-without-bearer-scheme"},
    )
    assert bad.status_code == 401

    # A structurally valid token whose ``sub`` has no matching user is rejected
    # using the short-lived existence check (not a request-scoped session).
    unknown = api.get(
        "/api/crawl-tasks/1/events",
        headers={"Authorization": f"Bearer {create_access_token('999999')}"},
    )
    assert unknown.status_code == 401


# ---------------------------------------------------------------------------
# I1: paused task owns the (user, site) slot; resume conflicts are 409 not 500
# ---------------------------------------------------------------------------


def test_paused_task_blocks_creating_second_active_task(api, auth, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id)
    task_id = _create_task(api, auth).json()["id"]

    paused = api.post(f"/api/crawl-tasks/{task_id}/pause", headers=auth)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    blocked = _create_task(api, auth)
    assert blocked.status_code == 409
    assert "active crawl task" in blocked.json()["detail"].lower()


def test_resume_after_conflict_returns_409_not_500(api, auth, engine):
    user_id = _user_id(api, auth)
    _seed_session(engine, user_id)
    with Session(engine) as session:
        paused = CrawlTask(user_id=user_id, site="boss", status="paused", params={})
        running = CrawlTask(user_id=user_id, site="boss", status="running", params={})
        session.add(paused)
        session.add(running)
        session.commit()
        session.refresh(paused)
        paused_id = paused.id

    resumed = api.post(f"/api/crawl-tasks/{paused_id}/resume", headers=auth)
    assert resumed.status_code == 409
    assert "active crawl task" in resumed.json()["detail"].lower()
