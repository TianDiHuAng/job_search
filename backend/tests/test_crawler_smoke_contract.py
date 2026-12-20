"""Deterministic M3 deployment / login-integration contract tests.

These tests never touch a real recruitment site, the network, Docker, or a real
browser. They pin the *wiring* that makes the crawler deployable:

* the API's production ``get_browser_provider`` resolves to the browser-service
  backed provider (never the local headed provider, which cannot run in the API
  container);
* the browser service exposes authenticated server-to-server login RPCs and the
  opaque ``storage_ref`` only crosses that authenticated channel -- never an
  end-user API response;
* ``docker-compose.yml`` wires web/api/worker/browser with the shared data and
  profile volumes, the shared worker token, and health checks.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.crawler.browser import BrowserProviderError, BrowserSessionProvider
from app.crawler.browser_api import create_app
from app.crawler.browser_remote import BrowserServiceLoginProvider
from app.crawler.types import LoginFlow, LoginState

_WORKTREE_ROOT = Path(__file__).resolve().parents[2]


class FakeLoginProvider:
    """In-memory browser provider: no display, no Playwright, no network."""

    def __init__(self) -> None:
        self.flows: dict[tuple[str, str], str] = {}
        self.state = LoginState.NEEDS_LOGIN
        self.storage_ref = "opaque-storage-ref-xyz"

    async def begin_login(self, user_id: str, site: str) -> LoginFlow:
        flow_id = f"flow-{site}"
        self.flows[(str(user_id), flow_id)] = site
        return LoginFlow(flow_id=flow_id, state=LoginState.NEEDS_LOGIN, site=site)

    async def get_login_flow(self, user_id: str, flow_id: str) -> LoginFlow:
        site = self.flows.get((str(user_id), flow_id))
        if site is None:
            raise BrowserProviderError()
        return LoginFlow(flow_id=flow_id, state=self.state, site=site)

    def storage_ref_for_flow(self, user_id: str, flow_id: str) -> str:
        if (str(user_id), flow_id) not in self.flows or self.state is not LoginState.READY:
            raise BrowserProviderError()
        return self.storage_ref

    async def check_readiness(self) -> bool:
        return True

    async def close_readiness(self) -> None:
        return None


# ---------------------------------------------------------------------------
# 1. API production provider is browser-service backed
# ---------------------------------------------------------------------------


def test_provider_from_env_is_browser_service_backed_when_configured(monkeypatch):
    from app.routers import crawler as crawler_module

    monkeypatch.setenv("BROWSER_SERVICE_URL", "http://browser:8765")
    monkeypatch.setenv("BROWSER_WORKER_TOKEN", "shared-rpc-token")

    provider = crawler_module._provider_from_env()

    assert isinstance(provider, BrowserServiceLoginProvider)
    # It must NOT be the local headed provider the API container cannot run.
    assert not isinstance(provider, BrowserSessionProvider)
    assert provider.base_url == "http://browser:8765"
    assert provider.worker_token == "shared-rpc-token"
    asyncio.run(provider.close())


def test_provider_from_env_falls_back_to_local_without_service(monkeypatch):
    from app.routers import crawler as crawler_module

    monkeypatch.delenv("BROWSER_SERVICE_URL", raising=False)
    monkeypatch.delenv("BROWSER_WORKER_TOKEN", raising=False)

    provider = crawler_module._provider_from_env()

    assert isinstance(provider, BrowserSessionProvider)


# ---------------------------------------------------------------------------
# 2. Browser-service login RPC requires auth and never leaks the storage ref
# ---------------------------------------------------------------------------


def test_login_rpc_requires_internal_auth_and_returns_only_opaque_flow(engine):
    provider = FakeLoginProvider()
    token = "rpc-login-token"
    app = create_app(provider, session_factory=lambda: Session(engine), worker_token=token)

    with TestClient(app) as client:
        # Unauthenticated internal RPC is rejected.
        assert client.post("/internal/login/begin", json={"user_id": 1, "site": "boss"}).status_code == 401
        assert client.post(
            "/internal/login/poll", json={"user_id": 1, "flow_id": "flow-boss"}
        ).status_code == 401

        headers = {"Authorization": f"Bearer {token}"}
        begin = client.post("/internal/login/begin", json={"user_id": 1, "site": "boss"}, headers=headers)
        assert begin.status_code == 200
        body = begin.json()
        assert body["flow_id"]
        assert body["state"] == "needs_login"
        # Begin must never return cookies/storage.
        assert "storage_ref" not in begin.text
        assert "cookie" not in begin.text.lower()

        flow_id = body["flow_id"]

        # Not signed in yet: state only, no storage ref.
        pending = client.post(
            "/internal/login/poll", json={"user_id": 1, "flow_id": flow_id}, headers=headers
        )
        assert pending.status_code == 200
        assert pending.json()["state"] == "needs_login"
        assert "storage_ref" not in pending.text
        assert "cookie" not in pending.text.lower()

        # Signed in: the opaque storage ref is returned over the authenticated
        # server-to-server channel only.
        provider.state = LoginState.READY
        ready = client.post(
            "/internal/login/poll", json={"user_id": 1, "flow_id": flow_id}, headers=headers
        )
        assert ready.status_code == 200
        assert ready.json()["state"] == "ready"
        assert ready.json()["storage_ref"] == "opaque-storage-ref-xyz"
        assert "cookie" not in ready.text.lower()


def test_remote_login_provider_roundtrip_hides_storage_from_begin_and_login_flow():
    provider = FakeLoginProvider()
    token = "wire-token"
    app = create_app(provider, worker_token=token)
    requests: list[tuple[str, bytes]] = []

    async def capture(request):
        requests.append((request.url.path, request.content))

    transport = httpx.ASGITransport(app=app)

    async def exercise():
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://browser",
            headers={"Authorization": f"Bearer {token}"},
            event_hooks={"request": [capture]},
        ) as client:
            remote = BrowserServiceLoginProvider("http://browser", token, client=client)
            flow = await remote.begin_login("7", "boss")
            assert flow.flow_id == "flow-boss"
            assert flow.state is LoginState.NEEDS_LOGIN
            assert not hasattr(flow, "storage_ref")

            pending = await remote.get_login_flow("7", flow.flow_id)
            assert pending.state is LoginState.NEEDS_LOGIN
            with pytest.raises(BrowserProviderError):
                remote.storage_ref_for_flow("7", flow.flow_id)

            provider.state = LoginState.READY
            ready = await remote.get_login_flow("7", flow.flow_id)
            assert ready.state is LoginState.READY
            assert not hasattr(ready, "storage_ref")
            # The opaque ref is surfaced only through the dedicated internal
            # accessor, not through the user-facing LoginFlow object.
            assert remote.storage_ref_for_flow("7", flow.flow_id) == "opaque-storage-ref-xyz"

    asyncio.run(exercise())

    wire = b" ".join(body for _, body in requests).lower()
    assert b"cookie" not in wire
    # The begin/poll *request* payloads never carry the storage ref.
    assert b"opaque-storage-ref-xyz" not in wire


# ---------------------------------------------------------------------------
# 3. End-user API never exposes storage_ref / cookies
# ---------------------------------------------------------------------------


def test_end_user_login_api_never_exposes_storage_or_cookies(engine, monkeypatch):
    from app.db import get_session
    from app.main import create_app as create_api_app
    from app.models import SiteSession, User
    from app.routers.crawler import get_browser_provider, get_session_factory
    from app.security import create_access_token

    provider = FakeLoginProvider()
    app = create_api_app()

    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    app.dependency_overrides[get_session_factory] = lambda: (lambda: Session(engine))
    app.dependency_overrides[get_browser_provider] = lambda: provider

    with Session(engine) as session:
        user = User(email="contract@example.test", password_hash="x")
        session.add(user)
        session.commit()
        session.refresh(user)
        user_id = user.id
    token = create_access_token(str(user_id))
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        started = client.post("/api/site-sessions/boss/login", headers=headers)
        assert started.status_code == 200
        assert "storage_ref" not in started.text
        assert "cookie" not in started.text.lower()

        flow_id = started.json()["flow_id"]
        provider.state = LoginState.READY
        polled = client.get(f"/api/site-sessions/boss/login/{flow_id}", headers=headers)
        assert polled.status_code == 200
        assert polled.json()["state"] == "ready"
        # The end user never receives the opaque storage reference.
        assert "opaque-storage-ref-xyz" not in polled.text
        assert "storage_ref" not in polled.text
        assert "cookie" not in polled.text.lower()

        listed = client.get("/api/site-sessions", headers=headers)
        assert "opaque-storage-ref-xyz" not in listed.text
        assert "storage_ref" not in listed.text

    # ...but the API persists it server-side, exactly as before.
    with Session(engine) as session:
        row = session.exec(select(SiteSession).where(SiteSession.user_id == user_id)).first()
        assert row.status == "ready"
        assert row.storage_ref == "opaque-storage-ref-xyz"


def test_login_flow_schema_exposes_only_flow_state_message():
    from app.routers.crawler import LoginFlowOut

    assert set(LoginFlowOut.model_fields) == {"flow_id", "state", "message"}


# ---------------------------------------------------------------------------
# 4. docker-compose.yml wiring contract
# ---------------------------------------------------------------------------


def _load_compose() -> dict:
    import yaml

    path = _WORKTREE_ROOT / "docker-compose.yml"
    assert path.is_file(), f"missing docker-compose.yml at {path}"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _env(service: dict) -> dict:
    value = service.get("environment") or {}
    if isinstance(value, list):
        return {item.split("=", 1)[0]: (item.split("=", 1)[1] if "=" in item else None) for item in value}
    return value


def test_compose_defines_the_four_services():
    compose = _load_compose()
    services = compose["services"]
    assert {"web", "api", "worker", "browser"}.issubset(set(services))
    for name in ("web", "api", "worker", "browser"):
        assert "build" in services[name], f"{name} must build from this repo"


def test_compose_shares_worker_token_and_browser_service_url():
    services = _load_compose()["services"]

    # api reaches the browser service and shares the internal RPC token.
    api_env = _env(services["api"])
    assert api_env.get("BROWSER_SERVICE_URL") == "http://browser:8765"
    assert "BROWSER_WORKER_TOKEN" in api_env

    # worker shares the same token and reaches the browser service.
    worker_env = _env(services["worker"])
    assert worker_env.get("BROWSER_SERVICE_URL") == "http://browser:8765"
    assert "BROWSER_WORKER_TOKEN" in worker_env

    # the browser service itself is configured with the token.
    assert "BROWSER_WORKER_TOKEN" in _env(services["browser"])


def test_compose_volumes_are_shared_and_profiles_persisted():
    compose = _load_compose()
    services = compose["services"]

    def has_data_volume(service: dict) -> bool:
        return any(str(v).startswith("./data:") for v in (service.get("volumes") or []))

    assert has_data_volume(services["api"])
    assert has_data_volume(services["worker"])
    assert has_data_volume(services["browser"])

    browser_volumes = [str(v) for v in (services["browser"].get("volumes") or [])]
    assert any("browser-profiles" in v for v in browser_volumes)
    assert "browser-profiles" in (compose.get("volumes") or {})


def test_compose_has_healthchecks_and_startup_ordering():
    services = _load_compose()["services"]

    assert "healthcheck" in services["api"]
    assert "healthcheck" in services["browser"]

    assert services["api"]["depends_on"]["browser"]["condition"] == "service_healthy"
    assert services["worker"]["depends_on"]["browser"]["condition"] == "service_healthy"
    assert services["web"]["depends_on"]["api"]["condition"] == "service_healthy"


def test_compose_exposes_vnc_for_manual_login_on_localhost():
    services = _load_compose()["services"]
    ports = [str(p) for p in (services["browser"].get("ports") or [])]
    # The headed browser display is reachable only on the host loopback.
    assert any("5900" in p and p.startswith("127.0.0.1:") for p in ports)


# ---------------------------------------------------------------------------
# 5. VNC is fail-closed: it must never auto-start unauthenticated
# ---------------------------------------------------------------------------


def test_browser_start_script_vnc_is_fail_closed_without_password():
    """No password => x11vnc must not start at all (never -nopw)."""
    script = (_WORKTREE_ROOT / "browser" / "start.sh").read_text(encoding="utf-8")

    # An unauthenticated x11vnc would expose the headed Chromium holding a
    # logged-in Boss session to anything on the compose network.
    assert "-nopw" not in script, "x11vnc must never run without a password"

    lines = script.splitlines()
    guard = '[ -n "${BROWSER_VNC_PASSWORD:-}" ]'
    assert guard in script, "x11vnc launch must require a non-empty BROWSER_VNC_PASSWORD"
    guard_indices = [i for i, line in enumerate(lines) if guard in line]
    launch_lines = [i for i, line in enumerate(lines) if "x11vnc -display" in line]
    assert launch_lines, "expected an x11vnc launch line"
    for index in launch_lines:
        assert "-passwd" in lines[index], "x11vnc must be started with -passwd"
        assert any(g < index for g in guard_indices), (
            "x11vnc must only launch inside the BROWSER_VNC_PASSWORD-guarded branch"
        )
    # An explicit warning documents the disabled (fail-closed) default.
    assert "DISABLED" in script and "BROWSER_VNC_PASSWORD" in script


def test_docs_document_vnc_password_requirement():
    readme = (_WORKTREE_ROOT / "README.md").read_text(encoding="utf-8")
    env_example = (_WORKTREE_ROOT / ".env.example").read_text(encoding="utf-8")

    assert "BROWSER_VNC_PASSWORD" in readme
    assert "fail-closed" in readme.lower()
    assert "required" in readme.lower()

    assert "BROWSER_VNC_PASSWORD" in env_example
    assert "required" in env_example.lower()


# ---------------------------------------------------------------------------
# 6. BROWSER_WORKER_TOKEN is required and fail-closed (deploy path)
# ---------------------------------------------------------------------------


def test_provider_from_env_fails_closed_without_worker_token(monkeypatch):
    from app.routers import crawler as crawler_module

    monkeypatch.setenv("BROWSER_SERVICE_URL", "http://browser:8765")
    monkeypatch.delenv("BROWSER_WORKER_TOKEN", raising=False)

    # A configured browser service with no token must fail closed, never fall
    # back to the local headed provider (which the API container cannot run).
    with pytest.raises(BrowserProviderError):
        crawler_module._provider_from_env()


def test_worker_build_engine_fails_fast_without_browser_worker_token(monkeypatch):
    from app.worker import build_engine

    monkeypatch.setenv("BROWSER_SERVICE_URL", "http://browser:8765")
    monkeypatch.delenv("BROWSER_WORKER_TOKEN", raising=False)

    with pytest.raises(RuntimeError) as excinfo:
        build_engine()
    message = str(excinfo.value)
    assert "BROWSER_WORKER_TOKEN" in message
    assert "\n" not in message


def test_worker_reads_crawl_lease_seconds_from_env(monkeypatch):
    from app.worker import _configured_lease_seconds

    monkeypatch.delenv("CRAWL_LEASE_SECONDS", raising=False)
    assert _configured_lease_seconds() == 300

    monkeypatch.setenv("CRAWL_LEASE_SECONDS", "45")
    assert _configured_lease_seconds() == 45

    monkeypatch.setenv("CRAWL_LEASE_SECONDS", "not-a-number")
    assert _configured_lease_seconds() == 300

    monkeypatch.setenv("CRAWL_LEASE_SECONDS", "0")
    assert _configured_lease_seconds() == 300


def test_docs_document_browser_worker_token_requirement():
    readme = (_WORKTREE_ROOT / "README.md").read_text(encoding="utf-8")
    env_example = (_WORKTREE_ROOT / ".env.example").read_text(encoding="utf-8")

    assert "BROWSER_WORKER_TOKEN" in readme
    assert "required" in readme.lower()
    assert "BROWSER_WORKER_TOKEN" in env_example
    assert "required" in env_example.lower()
