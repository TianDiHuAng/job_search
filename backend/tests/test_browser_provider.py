from __future__ import annotations

import asyncio
import json

import pytest

from app.crawler.browser import BrowserProviderError, BrowserSessionProvider
from app.crawler.browser_api import login_flow_payload
from app.crawler.types import LoginFlow, LoginState
from app.worker import run_worker


class FakePage:
    def __init__(self, ready: bool = False):
        self.ready = ready
        self.url = "about:blank"

    async def goto(self, url):
        self.url = url


class FakeContext:
    def __init__(self, ready: bool = False):
        self.pages = [FakePage(ready)]
        self.closed = False

    async def close(self):
        self.closed = True


class FakeLauncher:
    def __init__(self):
        self.contexts = {}
        self.options = []

    async def launch_persistent_context(self, user_data_dir, *, headless):
        self.options.append((user_data_dir, headless))
        context = self.contexts.setdefault(user_data_dir, FakeContext())
        return context


@pytest.mark.asyncio
async def test_profiles_are_isolated_by_user_and_site_and_use_headed_browser(tmp_path):
    launcher = FakeLauncher()
    provider = BrowserSessionProvider(tmp_path, launcher=launcher)

    first = await provider.begin_login("user-1", "boss")
    second = await provider.begin_login("user-2", "boss")
    third = await provider.begin_login("user-1", "other")

    paths = [item[0] for item in launcher.options]
    assert len(set(paths)) == 3
    assert all(path.startswith(str(tmp_path)) for path in paths)
    assert all(headless is False for _, headless in launcher.options)
    assert first.flow_id != second.flow_id != third.flow_id
    assert launcher.contexts[paths[0]].pages[0].url.startswith("https://www.zhipin.com/")


@pytest.mark.asyncio
async def test_login_flow_moves_from_needs_login_to_ready_without_exposing_storage(tmp_path):
    launcher = FakeLauncher()
    provider = BrowserSessionProvider(
        tmp_path, launcher=launcher, login_checker=lambda context: context.pages[0].ready
    )
    started = await provider.begin_login("user-1", "boss")
    launcher.contexts[launcher.options[0][0]].pages[0].ready = True

    status = await provider.get_login_flow("user-1", started.flow_id)
    response = login_flow_payload(status)

    assert status.state is LoginState.READY
    assert response == {"flow_id": started.flow_id, "state": "ready", "message": None}
    assert "storage_ref" not in json.dumps(response)
    assert "cookie" not in json.dumps(response).lower()


@pytest.mark.asyncio
async def test_default_boss_login_check_uses_current_page_url(tmp_path):
    launcher = FakeLauncher()
    provider = BrowserSessionProvider(tmp_path, launcher=launcher)
    started = await provider.begin_login("user-1", "boss")
    context = launcher.contexts[launcher.options[0][0]]

    assert (await provider.get_login_flow("user-1", started.flow_id)).state is LoginState.NEEDS_LOGIN
    context.pages[0].url = "https://www.zhipin.com/web/geek/job"
    assert (await provider.get_login_flow("user-1", started.flow_id)).state is LoginState.READY


@pytest.mark.asyncio
async def test_missing_or_cross_user_flow_returns_fixed_safe_error(tmp_path):
    provider = BrowserSessionProvider(tmp_path, launcher=FakeLauncher())
    started = await provider.begin_login("user-1", "boss")

    with pytest.raises(BrowserProviderError) as missing:
        await provider.get_context("user-1", "boss", "not-a-session")
    with pytest.raises(BrowserProviderError) as cross_user:
        await provider.get_login_flow("user-2", started.flow_id)

    assert str(missing.value) == "Browser session is unavailable."
    assert str(cross_user.value) == "Browser session is unavailable."


@pytest.mark.asyncio
async def test_context_requires_the_matching_opaque_ref_and_close_keeps_profile(tmp_path):
    launcher = FakeLauncher()
    provider = BrowserSessionProvider(
        tmp_path, launcher=launcher, login_checker=lambda _context: True
    )
    flow = await provider.begin_login("user-1", "boss")
    await provider.get_login_flow("user-1", flow.flow_id)
    storage_ref = provider.storage_ref_for_flow("user-1", flow.flow_id)

    context = await provider.get_context("user-1", "boss", storage_ref)
    await provider.close("user-1", "boss")

    assert context.closed is True
    assert (tmp_path / "user-1" / "boss" / ".storage_ref").read_text() == storage_ref
    with pytest.raises(BrowserProviderError) as caught:
        await provider.get_context("user-1", "boss", "another-user-reference")
    assert str(caught.value) == "Browser session is unavailable."


@pytest.mark.asyncio
async def test_browser_launch_failure_does_not_leak_exception_text(tmp_path):
    class FailingLauncher:
        async def launch_persistent_context(self, user_data_dir, *, headless):
            raise RuntimeError("cookie=private-value from /secret/profile")

    provider = BrowserSessionProvider(tmp_path, launcher=FailingLauncher())

    with pytest.raises(BrowserProviderError) as caught:
        await provider.begin_login("user-1", "boss")

    assert str(caught.value) == "Browser session is unavailable."
    assert "private-value" not in repr(caught.value)
    assert "/secret/profile" not in repr(caught.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("user_id,site", [("../other", "boss"), ("user-1", "../boss"), ("a/b", "boss")])
async def test_profile_path_components_reject_traversal(tmp_path, user_id, site):
    provider = BrowserSessionProvider(tmp_path, launcher=FakeLauncher())

    with pytest.raises(BrowserProviderError) as caught:
        await provider.begin_login(user_id, site)

    assert str(caught.value) == "Invalid browser profile identifier."


def test_worker_can_be_imported_and_run_without_browser_or_engine():
    assert asyncio.run(run_worker()) is None


def test_worker_runs_an_injected_engine():
    class FakeEngine:
        def __init__(self):
            self.ran = False

        async def run_forever(self):
            self.ran = True

    engine = FakeEngine()
    assert asyncio.run(run_worker(engine)) is None
    assert engine.ran is True


def test_http_like_login_payload_drops_url_and_untrusted_message():
    payload = login_flow_payload(LoginFlow(
        flow_id="opaque-flow",
        state=LoginState.ERROR,
        url="https://example.invalid/?cookie=private-value",
        message="storage_ref=private-value",
    ))

    assert payload == {
        "flow_id": "opaque-flow",
        "state": "error",
        "message": "Browser session could not be checked safely.",
    }
    assert "private-value" not in json.dumps(payload)
