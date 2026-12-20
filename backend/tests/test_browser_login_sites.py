"""Site-aware browser-service login readiness (C1).

The browser-service login checker must judge readiness by the *selected site's*
authenticated marker, not a Boss-only selector. These tests drive the real
``BrowserSessionProvider`` with the production ``_default_login_checker`` and
local fake launcher/pages only: no browser binary and no network.
"""

from __future__ import annotations

import pytest

from app.crawler.browser import BrowserSessionProvider
from app.crawler.browser_api import _default_login_checker
from app.crawler.sites import SITE_REGISTRY
from app.crawler.types import LoginState


class MarkerPage:
    def __init__(self) -> None:
        self.url = "about:blank"
        self.markers: set[str] = set()

    async def goto(self, url: str) -> None:
        self.url = url

    async def query_selector(self, selector: str):
        return object() if selector in self.markers else None


class MarkerContext:
    def __init__(self) -> None:
        self.pages = [MarkerPage()]


class MarkerLauncher:
    def __init__(self) -> None:
        self.contexts: dict[str, MarkerContext] = {}
        self.options: list[tuple[str, bool]] = []

    async def launch_persistent_context(self, user_data_dir, *, headless):
        self.options.append((user_data_dir, headless))
        return self.contexts.setdefault(user_data_dir, MarkerContext())


def _provider(tmp_path):
    launcher = MarkerLauncher()
    provider = BrowserSessionProvider(
        tmp_path, launcher=launcher, login_checker=_default_login_checker
    )
    return provider, launcher


def _context(launcher: MarkerLauncher) -> MarkerContext:
    return launcher.contexts[launcher.options[-1][0]]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("site", "marker", "home"),
    [
        ("boss", ".user-nav .nav-figure", "https://www.zhipin.com/web/geek/job"),
        ("liepin", ".user-info .user-name", "https://www.liepin.com/"),
        ("shixiseng", ".user-name", "https://www.shixiseng.com/"),
    ],
)
async def test_each_site_becomes_ready_on_its_own_marker(
    tmp_path, site, marker, home
):
    provider, launcher = _provider(tmp_path)
    flow = await provider.begin_login("user-1", site)
    assert flow.site == site
    page = _context(launcher).pages[0]

    # Still sitting on the login page -> never READY from URL alone.
    assert (
        await provider.get_login_flow("user-1", flow.flow_id)
    ).state is LoginState.NEEDS_LOGIN

    # Human completed the login: the page left the login URL and shows that
    # site's own authenticated marker.
    page.url = home
    page.markers.add(marker)
    status = await provider.get_login_flow("user-1", flow.flow_id)
    assert status.state is LoginState.READY


@pytest.mark.asyncio
@pytest.mark.parametrize("site", sorted(SITE_REGISTRY))
async def test_logged_out_after_load_stays_needs_login(tmp_path, site):
    provider, launcher = _provider(tmp_path)
    flow = await provider.begin_login("user-1", site)
    page = _context(launcher).pages[0]
    # Neutral, non-login page with no authenticated marker.
    page.url = "https://www.example-neutral.test/"
    assert (
        await provider.get_login_flow("user-1", flow.flow_id)
    ).state is LoginState.NEEDS_LOGIN


@pytest.mark.asyncio
async def test_marker_for_another_site_does_not_mark_ready(tmp_path):
    provider, launcher = _provider(tmp_path)
    flow = await provider.begin_login("user-1", "liepin")
    page = _context(launcher).pages[0]
    page.url = "https://www.liepin.com/"
    # A Boss-only marker present on a Liepin flow must not count.
    page.markers.add(".user-nav .nav-figure")
    assert (
        await provider.get_login_flow("user-1", flow.flow_id)
    ).state is LoginState.NEEDS_LOGIN


@pytest.mark.asyncio
async def test_checker_failure_reports_fixed_error(tmp_path):
    class ExplodingPage(MarkerPage):
        async def query_selector(self, selector: str):
            raise RuntimeError("private page contents and credentials")

    class ExplodingContext(MarkerContext):
        def __init__(self) -> None:
            self.pages = [ExplodingPage()]

    class ExplodingLauncher(MarkerLauncher):
        async def launch_persistent_context(self, user_data_dir, *, headless):
            self.options.append((user_data_dir, headless))
            return self.contexts.setdefault(user_data_dir, ExplodingContext())

    launcher = ExplodingLauncher()
    provider = BrowserSessionProvider(
        tmp_path, launcher=launcher, login_checker=_default_login_checker
    )
    flow = await provider.begin_login("user-1", "boss")
    page = _context(launcher).pages[0]
    page.url = "https://www.zhipin.com/web/geek/job"

    status = await provider.get_login_flow("user-1", flow.flow_id)
    assert status.state is LoginState.ERROR
