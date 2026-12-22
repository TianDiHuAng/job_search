"""Adapters wait for the first job card instead of using a fixed delay.

Everything is local: a recording fake ``BrowserContext`` captures the order of
``goto`` / ``wait_for`` / ``query_all`` calls. The tests prove the search flow is
event-driven (wait for the primary card selector) and that legacy fake contexts
without ``wait_for`` keep working unchanged.
"""

from __future__ import annotations

import pytest

from app.crawler.adapters import boss, leipin, shixiseng
from app.crawler.adapters.boss import BossZhipinAdapter
from app.crawler.adapters.leipin import LeipinAdapter
from app.crawler.adapters.shixiseng import ShixisengAdapter
from app.crawler.types import Checkpoint, CrawlParams


class RecordingContext:
    """A BrowserContext that records the ordered search calls it receives."""

    def __init__(self):
        self.current_url = ""
        self.events: list[tuple] = []

    async def goto(self, url: str) -> None:
        self.events.append(("goto", url))
        self.current_url = url

    async def wait_for(self, selector: str, timeout_ms: int = 15000) -> bool:
        self.events.append(("wait_for", selector, timeout_ms))
        return True

    async def query_all(self, selector: str) -> list:
        self.events.append(("query_all", selector))
        return []

    async def text(self, selector: str, within=None) -> str | None:
        return None

    async def attribute(self, selector: str, name: str, within=None) -> str | None:
        return None


class NoWaitContext:
    """A legacy fake context without ``wait_for`` (must still work)."""

    def __init__(self):
        self.current_url = ""

    async def goto(self, url: str) -> None:
        self.current_url = url

    async def query_all(self, selector: str) -> list:
        return []

    async def text(self, selector: str, within=None) -> str | None:
        return None

    async def attribute(self, selector: str, name: str, within=None) -> str | None:
        return None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter", "module"),
    [
        (BossZhipinAdapter(), boss),
        (LeipinAdapter(), leipin),
        (ShixisengAdapter(), shixiseng),
    ],
    ids=["boss", "liepin", "shixiseng"],
)
async def test_search_waits_for_first_card_before_querying(adapter, module):
    ctx = RecordingContext()

    await adapter.search(
        ctx, CrawlParams(keywords=["数据"], cities=["北京"], max_pages=1), Checkpoint(page=1)
    )

    names = [event[0] for event in ctx.events]
    assert "wait_for" in names
    assert "query_all" in names
    # The selector wait happens after navigation and before the card query.
    assert names.index("goto") < names.index("wait_for") < names.index("query_all")

    wait_event = ctx.events[names.index("wait_for")]
    assert wait_event[1] == module._CARD_SELECTORS[0]
    assert wait_event[2] == 15000


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "adapter",
    [BossZhipinAdapter(), LeipinAdapter(), ShixisengAdapter()],
    ids=["boss", "liepin", "shixiseng"],
)
async def test_search_works_without_wait_for(adapter):
    ctx = NoWaitContext()

    page = await adapter.search(
        ctx, CrawlParams(keywords=["数据"], cities=["北京"], max_pages=1), Checkpoint(page=1)
    )

    assert page.jobs == []
    assert page.has_more is False
