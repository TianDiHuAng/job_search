"""Shared site adapter protocol and safe adapter errors."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from app.crawler.types import (
    Checkpoint,
    CrawlParams,
    JobCard,
    JobDetail,
    JobRecord,
    LoginFlow,
    LoginState,
    SearchPage,
)


class AdapterError(Exception):
    """An adapter failure with a fixed, safe message and machine code."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@runtime_checkable
class BrowserContext(Protocol):
    """Minimal async page facade used by adapters and local fake contexts."""

    current_url: str

    async def goto(self, url: str) -> Any: ...

    async def wait_for(self, selector: str, timeout_ms: int = 15000) -> bool: ...

    async def query_all(self, selector: str) -> list[Any]: ...

    async def text(self, selector: str, within: Any = None) -> str | None: ...

    async def attribute(
        self, selector: str, name: str, within: Any = None
    ) -> str | None: ...


@runtime_checkable
class SiteAdapter(Protocol):
    """Site-independent contract consumed by the crawler worker."""

    site_id: str
    display_name: str

    async def check_login(self, ctx: BrowserContext) -> LoginState: ...

    async def begin_login(self, ctx: BrowserContext) -> LoginFlow: ...

    async def search(
        self, ctx: BrowserContext, params: CrawlParams, checkpoint: Checkpoint
    ) -> SearchPage: ...

    async def fetch_detail(self, ctx: BrowserContext, card: JobCard) -> JobDetail: ...

    def normalize(self, card: JobCard, detail: JobDetail) -> JobRecord: ...
