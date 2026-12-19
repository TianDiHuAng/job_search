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


# One entry per SiteId. Keys must stay in sync with ``SiteId`` values (pinned by
# ``tests/test_sites_registry.py``).
SITE_REGISTRY: dict[str, SiteMeta] = {
    SiteId.BOSS.value: SiteMeta(
        display_name="Boss直聘",
        login_url="https://www.zhipin.com/web/user/?ka=header-login",
        allowed_hosts=frozenset({"www.zhipin.com", "zhipin.com"}),
    ),
    SiteId.LEIPIN.value: SiteMeta(
        display_name="猎聘",
        # Actual human login page, kept in sync with the LiepinAdapter constant.
        login_url="https://www.liepin.com/login",
        allowed_hosts=frozenset({"www.liepin.com", "liepin.com"}),
    ),
    SiteId.SHIXISENG.value: SiteMeta(
        display_name="实习僧",
        # Actual human login page, kept in sync with the ShixisengAdapter constant.
        login_url="https://www.shixiseng.com/user/login",
        allowed_hosts=frozenset({"www.shixiseng.com", "shixiseng.com"}),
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
