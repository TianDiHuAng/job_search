"""Executable DB-backed crawler worker process."""

from __future__ import annotations

import asyncio
import os
from importlib import import_module
from typing import Any

# A generously long default lease: a single page may perform up to
# ``MAX_CARDS_PER_PAGE`` sequential detail navigations, so a short lease would
# expire mid-page without the heartbeat. Override with ``CRAWL_LEASE_SECONDS``.
DEFAULT_LEASE_SECONDS = 300


def _configured_lease_seconds() -> int:
    """Return the lease duration from ``CRAWL_LEASE_SECONDS`` (default 300s)."""
    raw = (os.getenv("CRAWL_LEASE_SECONDS") or "").strip()
    if not raw:
        return DEFAULT_LEASE_SECONDS
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_LEASE_SECONDS
    return value if value >= 1 else DEFAULT_LEASE_SECONDS


def _require_browser_worker_token() -> None:
    """Fail fast when a configured browser service has no shared token.

    The worker reaches the browser service through an authenticated internal
    RPC; without a token it would crash-loop. Raise one clear, single-line error
    instead of silently starting a broken worker.
    """
    service_url = (os.getenv("BROWSER_SERVICE_URL") or "").strip()
    token = (os.getenv("BROWSER_WORKER_TOKEN") or "").strip()
    if service_url and not token:
        raise RuntimeError(
            "BROWSER_WORKER_TOKEN is required when BROWSER_SERVICE_URL is set; "
            "set the shared internal RPC token (e.g. "
            "python -c \"import secrets; print(secrets.token_urlsafe(48))\")."
        )


def adapter_classes() -> dict[str, type]:
    """Return the site-id -> adapter-class map for every registry site.

    ``sites.SITE_REGISTRY`` stays free of adapter imports (avoiding a cycle);
    the worker owns this mapping instead. Every supported site must resolve to a
    concrete adapter class: a missing/broken adapter module or a missing class
    fails loudly here instead of being silently skipped, so a wiring gap can
    never surface later as a confusing runtime dispatch error.
    """
    from app.crawler.sites import SITE_REGISTRY
    from app.crawler.types import SiteId

    module_specs: dict[str, tuple[str, str]] = {
        SiteId.BOSS.value: ("app.crawler.adapters.boss", "BossZhipinAdapter"),
        SiteId.LEIPIN.value: ("app.crawler.adapters.leipin", "LeipinAdapter"),
        SiteId.SHIXISENG.value: ("app.crawler.adapters.shixiseng", "ShixisengAdapter"),
    }
    factories: dict[str, type] = {}
    for site_id in SITE_REGISTRY:
        spec = module_specs.get(site_id)
        if spec is None:
            raise RuntimeError(
                "No crawler adapter module is registered for supported site: "
                + site_id
            )
        module_name, class_name = spec
        # Import without swallowing ModuleNotFoundError: an expected adapter
        # module that cannot be imported must fail loudly, not be skipped.
        module = import_module(module_name)
        factory = getattr(module, class_name, None)
        if factory is None:
            raise RuntimeError(
                f"Crawler adapter class {class_name} is missing for supported "
                f"site: {site_id}"
            )
        factories[site_id] = factory
    return factories


def build_adapter_map(factories: dict[str, type]) -> dict[str, Any]:
    """Instantiate one adapter per registry site, requiring full coverage.

    Raises a clear error when a supported site has no adapter, so a missing
    registration is caught at wiring time rather than surfacing as a runtime
    dispatch failure.
    """
    from app.crawler.sites import SITE_REGISTRY

    missing = [site_id for site_id in SITE_REGISTRY if site_id not in factories]
    if missing:
        raise RuntimeError(
            "No crawler adapter is registered for supported site(s): "
            + ", ".join(sorted(missing))
        )
    return {site_id: factories[site_id]() for site_id in SITE_REGISTRY}


def build_adapters() -> dict[str, Any]:
    """Build one adapter per registry site, failing loudly on any coverage gap."""
    return build_adapter_map(adapter_classes())


def build_engine():
    """Build the production engine using the shared database and browser profile."""
    from app.crawler.browser_remote import BrowserServiceSessionProvider
    from app.crawler.engine import CrawlEngine
    from app.crawler.repository import CrawlRepository
    from app.db import SessionLocal

    _require_browser_worker_token()
    return CrawlEngine(
        CrawlRepository(SessionLocal, lease_seconds=_configured_lease_seconds()),
        BrowserServiceSessionProvider(),
        build_adapters(),
    )


async def run_worker(engine: Any | None = None) -> None:
    """Run an injected engine, or return cleanly for import/test use."""
    if engine is not None:
        await engine.run_forever()


def main() -> None:
    asyncio.run(run_worker(build_engine()))


if __name__ == "__main__":
    main()
