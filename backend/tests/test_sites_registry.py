"""Contract tests for the multi-site registry and its wiring.

These tests pin the cross-cutting guarantees for M7 extra sites:

- ``SiteId`` exposes boss/liepin/shixiseng.
- ``SITE_REGISTRY`` is the single source of truth and its keys match ``SiteId``.
- ``allowed_hosts()`` is the union of every registry entry's hosts.
- The worker engine adapter map is keyed by registry ids (and covers all keys
  once each adapter module has landed).
- The browser-service ``goto`` allowlist is derived from the registry, not a
  hard-coded zhipin set.
- ``routers.crawler._SUPPORTED_SITES`` extends automatically from ``SiteId``.

No network is touched: browser contexts are fakes.
"""

from __future__ import annotations

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import worker
from app.crawler.browser_api import create_app
from app.crawler.sites import SITE_REGISTRY, SiteMeta, adapter_keys, allowed_hosts
from app.crawler.types import SiteId
from app.models import SiteSession, User
from app.routers import crawler as crawler_module


# ---------------------------------------------------------------------------
# SiteId + registry shape
# ---------------------------------------------------------------------------


def test_site_id_exposes_boss_liepin_and_shixiseng():
    assert SiteId.BOSS.value == "boss"
    assert SiteId.LEIPIN.value == "liepin"
    assert SiteId.SHIXISENG.value == "shixiseng"


def test_registry_keys_match_site_id_values():
    assert set(SITE_REGISTRY) == {site.value for site in SiteId}
    # The adapter-map key helper mirrors the registry keys exactly.
    assert adapter_keys() == tuple(SITE_REGISTRY)


def test_registry_entries_expose_display_login_and_allowed_hosts():
    for site_id, meta in SITE_REGISTRY.items():
        assert isinstance(site_id, str)
        assert isinstance(meta, SiteMeta)
        assert meta.display_name
        assert meta.login_url.startswith("https://")
        assert meta.allowed_hosts
        assert all("." in host for host in meta.allowed_hosts)


def test_allowed_hosts_is_union_of_registry_hosts():
    expected: set[str] = set()
    for meta in SITE_REGISTRY.values():
        expected.update(meta.allowed_hosts)

    union = allowed_hosts()
    assert isinstance(union, frozenset)
    assert set(union) == expected
    assert {"zhipin.com", "liepin.com", "shixiseng.com"} <= set(union)


# ---------------------------------------------------------------------------
# Worker adapter map derived from the registry
# ---------------------------------------------------------------------------


def test_worker_adapter_map_covers_every_registry_key_when_all_adapters_exist():
    class FakeAdapter:
        def __init__(self, site_id: str):
            self.site_id = site_id

    factories = {
        site_id: (lambda sid=site_id: FakeAdapter(sid)) for site_id in SITE_REGISTRY
    }

    adapters = worker.build_adapter_map(factories)

    assert set(adapters) == set(SITE_REGISTRY)
    assert all(adapters[site].site_id == site for site in SITE_REGISTRY)


def test_worker_build_adapter_map_rejects_missing_sites():
    with pytest.raises(RuntimeError):
        worker.build_adapter_map({})


def test_worker_production_adapters_include_boss_and_stay_within_registry():
    adapters = worker.build_adapters()

    # Boss is the only adapter that exists today; it must be wired.
    assert "boss" in adapters
    # No adapter may be keyed by a site the registry does not know about.
    assert set(adapters) <= set(SITE_REGISTRY)


# ---------------------------------------------------------------------------
# Browser goto allowlist derived from the registry
# ---------------------------------------------------------------------------


class _FakePage:
    def __init__(self) -> None:
        self.url = "about:blank"

    async def goto(self, url: str, **_options) -> None:
        self.url = url


class _FakeContext:
    def __init__(self) -> None:
        self.pages: list[_FakePage] = []

    async def new_page(self) -> _FakePage:
        page = _FakePage()
        self.pages.append(page)
        return page


class _FakeProvider:
    def __init__(self) -> None:
        self.context = _FakeContext()

    async def get_context(self, user_id: str, site: str, storage_ref: str) -> _FakeContext:
        return self.context

    async def close_readiness(self) -> None:
        return None

    async def check_readiness(self) -> bool:
        return True


def _open_boss_context(client: TestClient, token: str, user_id: int) -> str:
    opened = client.post(
        "/internal/contexts",
        headers={"Authorization": f"Bearer {token}"},
        json={"user_id": user_id, "site": "boss"},
    )
    assert opened.status_code == 200
    return opened.json()["context_id"]


def test_browser_goto_allows_only_registry_hosts(engine):
    provider = _FakeProvider()
    with Session(engine) as session:
        user = User(email="goto-registry@example.test", password_hash="test")
        session.add(user)
        session.commit()
        session.refresh(user)
        session.add(
            SiteSession(user_id=user.id, site="boss", status="ready", storage_ref="ref")
        )
        session.commit()
        user_id = user.id

    token = "goto-token"
    app = create_app(provider, session_factory=lambda: Session(engine), worker_token=token)
    headers = {"Authorization": f"Bearer {token}"}

    allowed = (
        "https://www.zhipin.com/web/geek/job",
        "https://liepin.com/",
        "https://www.shixiseng.com/",
    )
    rejected = (
        "http://www.zhipin.com/web/geek/job",  # https only
        "https://evil.example.com/",  # unknown host
        "https://zhipin.com.evil.example/",  # suffix trick
        "https://example.com/",
    )

    with TestClient(app) as client:
        context_id = _open_boss_context(client, token, user_id)
        for url in allowed:
            response = client.post(
                f"/internal/contexts/{context_id}/goto",
                headers=headers,
                json={"url": url},
            )
            assert response.status_code == 200, url
        for url in rejected:
            response = client.post(
                f"/internal/contexts/{context_id}/goto",
                headers=headers,
                json={"url": url},
            )
            assert response.status_code == 400, url


# ---------------------------------------------------------------------------
# API supported-site set derives from SiteId
# ---------------------------------------------------------------------------


def test_supported_sites_extends_with_new_site_ids():
    assert crawler_module._SUPPORTED_SITES == {site.value for site in SiteId}
    assert {"boss", "liepin", "shixiseng"} <= crawler_module._SUPPORTED_SITES


def test_require_site_accepts_new_sites_and_rejects_unknown():
    assert crawler_module._require_site("liepin") == "liepin"
    assert crawler_module._require_site("shixiseng") == "shixiseng"
    with pytest.raises(HTTPException) as excinfo:
        crawler_module._require_site("unknown")
    assert excinfo.value.status_code == 400


# ---------------------------------------------------------------------------
# Strict worker wiring: full coverage, no silent skip
# ---------------------------------------------------------------------------


def test_worker_production_adapter_map_keys_match_registry():
    adapters = worker.build_adapters()

    # Every supported registry site has a live adapter, keyed by its site id.
    assert set(adapters) == set(SITE_REGISTRY)
    assert all(adapters[site].site_id == site for site in SITE_REGISTRY)


def test_worker_build_adapters_raises_when_an_adapter_class_is_missing(monkeypatch):
    class FakeAdapter:
        def __init__(self, site_id: str):
            self.site_id = site_id

    partial = {
        site_id: (lambda sid=site_id: FakeAdapter(sid)) for site_id in SITE_REGISTRY
    }
    missing = next(iter(partial))
    partial.pop(missing)
    monkeypatch.setattr(worker, "adapter_classes", lambda: partial)

    with pytest.raises(RuntimeError, match=missing):
        worker.build_adapters()


def test_worker_adapter_classes_fails_loudly_on_missing_module(monkeypatch):
    real_import = worker.import_module
    missing_module = "app.crawler.adapters.shixiseng"

    def fake_import(name: str):
        if name == missing_module:
            raise ModuleNotFoundError(f"No module named '{name}'", name=name)
        return real_import(name)

    monkeypatch.setattr(worker, "import_module", fake_import)

    with pytest.raises(ModuleNotFoundError):
        worker.adapter_classes()


# ---------------------------------------------------------------------------
# Browser login URL mapping derived from the registry
# ---------------------------------------------------------------------------


def test_browser_login_urls_mirror_registry():
    from app.crawler import browser

    # browser.begin_login must navigate to the registry's real login pages.
    assert browser._LOGIN_URLS == {
        site_id: meta.login_url for site_id, meta in SITE_REGISTRY.items()
    }


def test_registry_login_urls_are_real_login_pages():
    from urllib.parse import urlsplit

    for site_id, meta in SITE_REGISTRY.items():
        url = meta.login_url
        assert url.startswith("https://"), site_id
        parsed = urlsplit(url)
        assert parsed.hostname, site_id
        # Not merely the bare homepage: there must be a path or a query.
        assert not (parsed.path in {"", "/"} and not parsed.query), site_id
        # It names a login page (path or query), not a generic landing page.
        assert "login" in url.lower(), site_id


def test_registry_login_urls_match_adapter_login_constants():
    from app.crawler.adapters import boss, leipin, shixiseng

    expected = {
        "boss": boss._LOGIN_URL,
        "liepin": leipin._LOGIN_URL,
        "shixiseng": shixiseng._LOGIN_URL,
    }
    assert {site: meta.login_url for site, meta in SITE_REGISTRY.items()} == expected


# ---------------------------------------------------------------------------
# C1: per-site auth markers + login path metadata
# ---------------------------------------------------------------------------


def test_registry_entries_expose_site_auth_markers_and_login_path():
    from urllib.parse import urlsplit

    for site_id, meta in SITE_REGISTRY.items():
        assert isinstance(meta.auth_markers, tuple), site_id
        assert meta.auth_markers, site_id
        assert all(
            isinstance(selector, str) and selector for selector in meta.auth_markers
        ), site_id
        assert isinstance(meta.login_path, str), site_id
        assert meta.login_path.startswith("/"), site_id
        # login_path must be a real fragment of the site's login page so the
        # browser-service checker detects "still on the login page" correctly.
        assert meta.login_path in urlsplit(meta.login_url).path, site_id


def test_registry_auth_markers_match_each_adapter():
    from app.crawler.adapters import boss, leipin, shixiseng

    modules = {"boss": boss, "liepin": leipin, "shixiseng": shixiseng}
    for site_id, module in modules.items():
        assert SITE_REGISTRY[site_id].auth_markers == module._AUTH_MARKERS, site_id


def test_registry_login_host_is_allowed_with_www_and_bare_variants():
    from urllib.parse import urlsplit

    for site_id, meta in SITE_REGISTRY.items():
        host = urlsplit(meta.login_url).hostname
        assert host, site_id
        assert host in meta.allowed_hosts, site_id
        bare = host[4:] if host.startswith("www.") else host
        assert bare in meta.allowed_hosts, site_id
        assert f"www.{bare}" in meta.allowed_hosts, site_id


def test_browser_login_and_context_endpoints_reject_unknown_site():
    class _Provider:
        async def begin_login(self, user_id: str, site: str) -> None:
            raise AssertionError("unknown site must be rejected before the provider")

        async def close_readiness(self) -> None:
            return None

        async def check_readiness(self) -> bool:
            return True

    token = "site-validation-token"
    app = create_app(_Provider(), worker_token=token)
    headers = {"Authorization": f"Bearer {token}"}
    with TestClient(app) as client:
        begin = client.post(
            "/internal/login/begin",
            headers=headers,
            json={"user_id": 1, "site": "unknown"},
        )
        assert begin.status_code == 400
        assert begin.json() == {"detail": "Invalid site."}

        opened = client.post(
            "/internal/contexts",
            headers=headers,
            json={"user_id": 1, "site": "unknown"},
        )
        assert opened.status_code == 400
        assert opened.json() == {"detail": "Invalid site."}
