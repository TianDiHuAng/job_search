"""Crawler worker process entrypoint; the engine is injected by Task 4."""

from __future__ import annotations

import asyncio
from typing import Any


async def run_worker(engine: Any | None = None) -> None:
    """Run an injected engine, or return cleanly before Task 4 supplies one."""
    if engine is None:
        return
    await engine.run_forever()


def main() -> None:
    asyncio.run(run_worker())


if __name__ == "__main__":
    main()
