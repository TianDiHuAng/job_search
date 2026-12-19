"""Executable DB-backed crawler worker process."""

from __future__ import annotations

import asyncio
import os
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


def build_engine():
    """Build the production engine using the shared database and browser profile."""
    from app.crawler.adapters.boss import BossZhipinAdapter
    from app.crawler.browser_remote import BrowserServiceSessionProvider
    from app.crawler.engine import CrawlEngine
    from app.crawler.repository import CrawlRepository
    from app.db import SessionLocal

    _require_browser_worker_token()
    return CrawlEngine(
        CrawlRepository(SessionLocal, lease_seconds=_configured_lease_seconds()),
        BrowserServiceSessionProvider(),
        {"boss": BossZhipinAdapter()},
    )


async def run_worker(engine: Any | None = None) -> None:
    """Run an injected engine, or return cleanly for import/test use."""
    if engine is not None:
        await engine.run_forever()


def main() -> None:
    asyncio.run(run_worker(build_engine()))


if __name__ == "__main__":
    main()
