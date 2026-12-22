from __future__ import annotations

import asyncio
import httpx
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.crawler.browser_api import create_app
from app.crawler.browser_remote import BrowserServiceSessionProvider
from app.models import SiteSession, User
from app.worker import build_engine


class FakeElement:
    async def inner_text(self):
        return "Backend Engineer"

    async def get_attribute(self, name):
        return "https://www.zhipin.com/job_detail/123.html" if name == "href" else None

    async def query_selector(self, _selector):
        return self


class FakePage:
    def __init__(self):
        self.url = "about:blank"

    async def goto(self, url, **_options):
        self.url = url

    async def query_selector_all(self, _selector):
        return [FakeElement()]

    async def query_selector(self, _selector):
        return FakeElement()


class FakeContext:
    def __init__(self):
        self.pages = []
        self.created_pages = []

    async def new_page(self):
        page = FakePage()
        self.pages.append(page)
        self.created_pages.append(page)
        return page


class FakeBrowserProvider:
    def __init__(self):
        self.context = FakeContext()
        self.opened = []

    async def get_context(self, user_id, site, storage_ref):
        self.opened.append((user_id, site, storage_ref))
        return self.context

    async def close_readiness(self):
        return None

    async def check_readiness(self):
        return True


def test_browser_rpc_requires_internal_auth_and_uses_database_session_ref(engine):
    provider = FakeBrowserProvider()
    with Session(engine) as session:
        user = User(email="browser-rpc@example.test", password_hash="test")
        session.add(user)
        session.commit()
        session.add(SiteSession(user_id=user.id, site="boss", status="ready", storage_ref="test-storage-ref-one"))
        session.commit()
        user_id = user.id

    rpc_token = "rpc-test-token"
    app = create_app(provider, session_factory=lambda: Session(engine), worker_token=rpc_token)
    with TestClient(app) as client:
        denied = client.post("/internal/contexts", json={"user_id": user_id, "site": "boss"})
        assert denied.status_code == 401
        opened = client.post(
            "/internal/contexts",
            headers={"Authorization": f"Bearer {rpc_token}"},
            json={"user_id": user_id, "site": "boss"},
        )
        assert opened.status_code == 200
        context_id = opened.json()["context_id"]
        assert "storage_ref" not in opened.text
        assert "cookie" not in opened.text.lower()
        assert provider.opened == [(str(user_id), "boss", "test-storage-ref-one")]

        found = client.post(
            f"/internal/contexts/{context_id}/query-all",
            headers={"Authorization": f"Bearer {rpc_token}"},
            json={"selector": ".job-card"},
        )
        assert found.status_code == 200
        element_id = found.json()["elements"][0]
        text = client.post(
            f"/internal/contexts/{context_id}/text",
            headers={"Authorization": f"Bearer {rpc_token}"},
            json={"selector": ".job-name", "element_id": element_id},
        )
        assert text.json() == {"text": "Backend Engineer"}
        blocked_attribute = client.post(
            f"/internal/contexts/{context_id}/attribute",
            headers={"Authorization": f"Bearer {rpc_token}"},
            json={"selector": "input", "name": "value"},
        )
        assert blocked_attribute.status_code == 400
        assert client.delete(
            f"/internal/contexts/{context_id}",
            headers={"Authorization": f"Bearer {rpc_token}"},
        ).status_code == 200


def test_remote_provider_sends_no_cookie_or_storage_reference_over_rpc(engine):
    provider = FakeBrowserProvider()
    with Session(engine) as session:
        user = User(email="remote-provider@example.test", password_hash="test")
        session.add(user)
        session.commit()
        session.add(SiteSession(user_id=user.id, site="boss", status="ready", storage_ref="test-storage-ref-two"))
        session.commit()
        user_id = user.id
    app = create_app(provider, session_factory=lambda: Session(engine), worker_token="rpc-key")
    observed = []

    async def capture(request):
        observed.append((request.url.path, request.content))

    transport = httpx.ASGITransport(app=app)

    async def exercise():
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://browser",
            headers={"Authorization": "Bearer rpc-key"},
            event_hooks={"request": [capture]},
        ) as client:
            remote = BrowserServiceSessionProvider("http://browser", "rpc-key", client=client)
            context = await remote.get_context(str(user_id), "boss", "test-storage-ref-two")
            await context.goto("https://www.zhipin.com/web/geek/job")
            cards = await context.query_all(".job-card")
            assert await context.text(".job-name", cards[0]) == "Backend Engineer"
            assert await context.attribute("a", "href", cards[0]) == "https://www.zhipin.com/job_detail/123.html"
            await remote.close_context(context)

    asyncio.run(exercise())

    wire = b" ".join(body for _, body in observed).lower()
    assert b"storage_ref" not in wire
    assert b"test-storage-ref-two" not in wire
    assert b"cookie" not in wire
    assert provider.opened == [(str(user_id), "boss", "test-storage-ref-two")]


def test_production_worker_uses_configured_browser_service(monkeypatch):
    monkeypatch.setenv("BROWSER_SERVICE_URL", "http://browser-service:8765")
    monkeypatch.setenv("BROWSER_WORKER_TOKEN", "rpc-test-token")

    crawler = build_engine()

    assert isinstance(crawler.browser_provider, BrowserServiceSessionProvider)
    assert crawler.browser_provider.base_url == "http://browser-service:8765"
    assert crawler.browser_provider.worker_token == "rpc-test-token"


class WaitForPage(FakePage):
    def __init__(self, *, found: bool):
        super().__init__()
        self.found = found
        self.wait_calls: list[tuple[str, int | None, str | None]] = []

    async def wait_for_selector(self, selector, timeout=None, state=None):
        self.wait_calls.append((selector, timeout, state))
        if not self.found:
            raise RuntimeError("SECRET page detail: selector never attached")
        return FakeElement()


class WaitForProvider(FakeBrowserProvider):
    def __init__(self, page: WaitForPage):
        super().__init__()
        self.context.pages = [page]


def test_browser_rpc_wait_for_success_and_timeout(engine):
    page = WaitForPage(found=True)
    provider = WaitForProvider(page)
    with Session(engine) as session:
        user = User(email="wait-for@example.test", password_hash="test")
        session.add(user)
        session.commit()
        session.add(
            SiteSession(user_id=user.id, site="boss", status="ready", storage_ref="wait-for-ref")
        )
        session.commit()
        user_id = user.id

    rpc_token = "wait-for-token"
    app = create_app(provider, session_factory=lambda: Session(engine), worker_token=rpc_token)
    headers = {"Authorization": f"Bearer {rpc_token}"}
    with TestClient(app) as client:
        opened = client.post(
            "/internal/contexts", headers=headers, json={"user_id": user_id, "site": "boss"}
        )
        assert opened.status_code == 200
        context_id = opened.json()["context_id"]

        found = client.post(
            f"/internal/contexts/{context_id}/wait-for",
            headers=headers,
            json={"selector": ".job-card-box", "timeout_ms": 5000},
        )
        assert found.status_code == 200
        assert found.json() == {"found": True}
        assert page.wait_calls[-1] == (".job-card-box", 5000, "attached")

        # An out-of-range timeout is clamped into 1000..30000, not rejected.
        clamped = client.post(
            f"/internal/contexts/{context_id}/wait-for",
            headers=headers,
            json={"selector": ".job-card-box", "timeout_ms": 10},
        )
        assert clamped.status_code == 200
        assert page.wait_calls[-1][1] == 1000

        # A selector longer than 200 characters is rejected by the input model.
        too_long = client.post(
            f"/internal/contexts/{context_id}/wait-for",
            headers=headers,
            json={"selector": "a" * 201, "timeout_ms": 5000},
        )
        assert too_long.status_code == 422

        # Timeout path: {"found": False} and no raw page/error detail leaks.
        page.found = False
        timed_out = client.post(
            f"/internal/contexts/{context_id}/wait-for",
            headers=headers,
            json={"selector": ".job-card-box", "timeout_ms": 5000},
        )
        assert timed_out.status_code == 200
        assert timed_out.json() == {"found": False}
        assert "SECRET" not in timed_out.text
        assert "Traceback" not in timed_out.text
