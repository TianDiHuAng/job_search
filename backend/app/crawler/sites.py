"""Single source of truth for the supported job sites.

The registry maps a site id (matching ``SiteId`` values) to the metadata the
worker/engine and the browser-service allowlist need. It deliberately does NOT
import any adapter, so ``worker`` can import this module and the adapter classes
without creating an import cycle.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.crawler.types import SiteId


@dataclass(frozen=True)
class SiteMeta:
    """Static, non-secret metadata for one supported site."""

    display_name: str
    login_url: str
    allowed_hosts: frozenset[str]
    # Positive, logged-in-only selectors, kept in sync with each adapter's
    # ``_AUTH_MARKERS``. The browser-service login checker uses these to decide
    # READY per site instead of a Boss-only selector.
    auth_markers: tuple[str, ...]
    # Path fragment of the site's human login page. While the page URL still
    # contains this fragment the session is never considered READY.
    login_path: str


# One entry per SiteId. Keys must stay in sync with ``SiteId`` values (pinned by
# ``tests/test_sites_registry.py``).
SITE_REGISTRY: dict[str, SiteMeta] = {
    SiteId.BOSS.value: SiteMeta(
        display_name="Boss直聘",
        login_url="https://www.zhipin.com/web/user/?ka=header-login",
        allowed_hosts=frozenset({"www.zhipin.com", "zhipin.com"}),
        auth_markers=(
            ".user-nav .nav-figure",
            ".user-nav .figure",
            ".user-info",
            ".user-nav .user-name",
            ".user-nav .dropdown-text",
        ),
        login_path="/web/user",
    ),
    SiteId.LEIPIN.value: SiteMeta(
        display_name="猎聘",
        # Actual human login page, kept in sync with the LiepinAdapter constant.
        login_url="https://www.liepin.com/login",
        allowed_hosts=frozenset({"www.liepin.com", "liepin.com"}),
        auth_markers=(
            ".user-info .user-name",
            ".user-name",
            ".header-user-info",
            ".user-info .name",
            ".header-user .user-name",
            ".nav-user .user-name",
        ),
        login_path="/login",
    ),
    SiteId.SHIXISENG.value: SiteMeta(
        display_name="实习僧",
        # Actual human login page, kept in sync with the ShixisengAdapter constant.
        login_url="https://www.shixiseng.com/user/login",
        allowed_hosts=frozenset({"www.shixiseng.com", "shixiseng.com"}),
        auth_markers=(
            ".user-info .user-name",
            ".user-name",
            ".header-user-info",
            ".user-info .nickname",
            ".intern-user .user-name",
            ".user-bar .user-name",
        ),
        login_path="/user/login",
    ),
}


def allowed_hosts() -> frozenset[str]:
    """Return the union of every supported site's allowed hostnames."""
    hosts: set[str] = set()
    for meta in SITE_REGISTRY.values():
        hosts.update(meta.allowed_hosts)
    return frozenset(hosts)


def adapter_keys() -> tuple[str, ...]:
    """Return the registry keys used to key the worker's adapter map."""
    return tuple(SITE_REGISTRY)
