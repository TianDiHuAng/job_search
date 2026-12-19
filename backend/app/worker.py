"""Executable DB-backed crawler worker process."""

from __future__ import annotations

import asyncio
from typing import Any


def build_engine():
    """Build the production engine using the shared database and browser profile."""
    from app.crawler.adapters.boss import BossZhipinAdapter
    from app.crawler.browser_remote import BrowserServiceSessionProvider
    from app.crawler.engine import CrawlEngine
    from app.crawler.repository import CrawlRepository
    from app.db import SessionLocal

    return CrawlEngine(
        CrawlRepository(SessionLocal),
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
