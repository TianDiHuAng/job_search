"""Leased crawler engine with page-boundary pause and resume semantics."""

from __future__ import annotations

import asyncio
from typing import Any

from app.crawler.adapters.base import AdapterError, SiteAdapter
from app.crawler.adapters.boss import MAX_CARDS_PER_PAGE
from app.crawler.repository import CrawlRepository, LeaseLostError
from app.crawler.types import Checkpoint, CrawlParams, LoginState

_ERROR_MESSAGES = {
    "BOSS_PAGE_ERROR": "The site page could not be read safely.",
    "BOSS_SELECTOR_MISSING": "The site page is missing required job fields.",
    "BOSS_RESULT_LIMIT": "The site page contains too many job cards.",
    "LIEPIN_PAGE_ERROR": "The site page could not be read safely.",
    "LIEPIN_SELECTOR_MISSING": "The site page is missing required job fields.",
    "LIEPIN_RESULT_LIMIT": "The site page contains too many job cards.",
    "SHIXISENG_PAGE_ERROR": "The site page could not be read safely.",
    "SHIXISENG_SELECTOR_MISSING": "The site page is missing required job fields.",
    "SHIXISENG_RESULT_LIMIT": "The site page contains too many job cards.",
    "RESULT_LIMIT": "The site page contains too many job cards.",
    "SESSION_UNAVAILABLE": "The site session is unavailable.",
    "ADAPTER_ERROR": "The site adapter failed safely.",
    "LEASE_LOST": "The crawl page could not be committed because the worker lease was lost.",
}


class _HeartbeatState:
    """Mutable lease-heartbeat state shared with the per-page background task."""

    __slots__ = ("lost", "stop_event")

    def __init__(self) -> None:
        self.lost = False
        self.stop_event = asyncio.Event()


class CrawlEngine:
    def __init__(
        self,
        repository: CrawlRepository,
        browser_provider: Any,
        adapters: dict[str, SiteAdapter],
        *,
        poll_interval: float = 1.0,
        heartbeat_interval: float | None = None,
        max_page_attempts: int = 3,
    ) -> None:
        self.repository = repository
        self.browser_provider = browser_provider
        self.adapters = adapters
        self.poll_interval = max(0.05, poll_interval)
        if heartbeat_interval is None:
            lease_seconds = getattr(repository, "lease_seconds", 60) or 60
            heartbeat_interval = max(5.0, float(lease_seconds) / 3.0)
        self.heartbeat_interval = max(0.01, float(heartbeat_interval))
        self.max_page_attempts = max(1, int(max_page_attempts))

    def claim_next_task(self, worker_id: str):
        return self.repository.claim_next_task(worker_id)

    def pause_task(self, task_id: int) -> bool:
        return self.repository.pause_task(task_id)

    def resume_task(self, task_id: int) -> bool:
        return self.repository.resume_task(task_id)

    def cancel_task(self, task_id: int) -> bool:
        return self.repository.cancel_task(task_id)

    async def run_once(self, task_id: int, worker_id: str) -> None:
        task = self.repository.get_task(task_id)
        if task is None or task.status != "running" or task.worker_id != worker_id:
            return
        adapter = self.adapters.get(task.site)
        if adapter is None:
            self.repository.finish_task(
                task_id, worker_id, "failed", error_code="ADAPTER_ERROR",
                error_message=_ERROR_MESSAGES["ADAPTER_ERROR"],
            )
            return
        try:
            session = self._site_session(task.user_id, task.site)
            if session is None or session.status != "ready" or not session.storage_ref:
                raise AdapterError("SESSION_UNAVAILABLE", "session unavailable")
            context = await self.browser_provider.get_context(
                str(task.user_id), task.site, session.storage_ref
            )
        except Exception:
            self.repository.finish_task(
                task_id, worker_id, "failed", error_code="SESSION_UNAVAILABLE",
                error_message=_ERROR_MESSAGES["SESSION_UNAVAILABLE"],
            )
            return

        try:
            login_state = await adapter.check_login(context)
        except Exception:
            login_state = LoginState.ERROR
        if login_state is not LoginState.READY:
            if login_state in {LoginState.EXPIRED, LoginState.NEEDS_LOGIN}:
                self.repository.pause_for_session(task_id, worker_id)
            else:
                self.repository.finish_task(
                    task_id,
                    worker_id,
                    "failed",
                    error_code="SESSION_UNAVAILABLE",
                    error_message=_ERROR_MESSAGES["SESSION_UNAVAILABLE"],
                )
            await self._close_context(context)
            return

        params = _params(task.params)
        checkpoint = _checkpoint(task.checkpoint)
        page_number = checkpoint.page
        try:
            while True:
                boundary = self.repository.stop_at_boundary(task_id, worker_id)
                if boundary is not None:
                    return
                if not self.repository.renew_lease(task_id, worker_id):
                    return
                page_number = checkpoint.page
                # Keep the lease alive for the whole page (search + detail +
                # commit). Without this a slow page outlives the initial lease
                # and commit fails, causing an endless re-crawl loop.
                heartbeat_state = _HeartbeatState()
                heartbeat = asyncio.create_task(
                    self._lease_heartbeat(task_id, worker_id, heartbeat_state)
                )
                try:
                    search_page = await adapter.search(context, params, checkpoint)
                    cards = list(search_page.jobs)
                    if len(cards) > MAX_CARDS_PER_PAGE:
                        self.repository.finish_task(
                            task_id, worker_id, "failed", error_code="RESULT_LIMIT",
                            error_message=_ERROR_MESSAGES["RESULT_LIMIT"],
                        )
                        return
                    records = []
                    for card in cards:
                        if heartbeat_state.lost:
                            raise LeaseLostError("Crawler lease was lost.")
                        detail = await adapter.fetch_detail(context, card)
                        records.append(adapter.normalize(card, detail))
                    if heartbeat_state.lost:
                        raise LeaseLostError("Crawler lease was lost.")
                    next_checkpoint = search_page.checkpoint or Checkpoint(page=page_number + 1)
                    self.repository.commit_page(
                        task_id,
                        worker_id,
                        records,
                        _checkpoint_dict(next_checkpoint),
                        page_number=page_number,
                    )
                finally:
                    # The heartbeat must never outlive the page it protects.
                    heartbeat_state.stop_event.set()
                    if not heartbeat.done():
                        heartbeat.cancel()
                    try:
                        await heartbeat
                    except (asyncio.CancelledError, Exception):
                        pass
                boundary = self.repository.stop_at_boundary(task_id, worker_id)
                if boundary is not None:
                    return
                if not search_page.has_more or page_number >= params.max_pages:
                    self.repository.finish_task(task_id, worker_id, "completed")
                    return
                checkpoint = next_checkpoint
        except LeaseLostError:
            # A page that keeps losing its lease must not spin forever: after a
            # small number of attempts it is failed with a fixed, safe error.
            self._handle_page_failure(task_id, worker_id, page_number)
        except AdapterError as exc:
            code = exc.code if exc.code in _ERROR_MESSAGES else "ADAPTER_ERROR"
            self.repository.finish_task(
                task_id,
                worker_id,
                "failed",
                error_code=code,
                error_message=_ERROR_MESSAGES[code],
            )
        except Exception:
            self.repository.finish_task(
                task_id,
                worker_id,
                "failed",
                error_code="ADAPTER_ERROR",
                error_message=_ERROR_MESSAGES["ADAPTER_ERROR"],
            )
        finally:
            await self._close_context(context)

    async def _lease_heartbeat(
        self, task_id: int, worker_id: str, state: _HeartbeatState
    ) -> None:
        """Renew the task lease every ``heartbeat_interval`` seconds while a page runs."""
        while True:
            try:
                await asyncio.wait_for(state.stop_event.wait(), timeout=self.heartbeat_interval)
                return
            except asyncio.TimeoutError:
                pass
            if state.stop_event.is_set():
                return
            try:
                renewed = self.repository.renew_lease(task_id, worker_id)
            except Exception:
                renewed = False
            if renewed:
                continue
            # Renewal failed. Distinguish a graceful stop (pause/cancel) from a
            # true lease loss: a user pause must still stop at the page boundary,
            # not abort the page as if the lease had been stolen.
            task = self.repository.get_task(task_id)
            if task is not None and task.status in {"paused", "cancelled"}:
                return
            state.lost = True
            return

    def _handle_page_failure(self, task_id: int, worker_id: str, page_number: int) -> str:
        """Record a lease-loss page failure; terminal-fail after the retry cap."""
        try:
            return self.repository.record_page_failure(
                task_id,
                worker_id,
                page_number,
                max_attempts=self.max_page_attempts,
                error_code="LEASE_LOST",
                error_message=_ERROR_MESSAGES["LEASE_LOST"],
            )
        except Exception:
            return "ignored"

    async def _close_context(self, context: Any) -> None:
        close_context = getattr(self.browser_provider, "close_context", None)
        if close_context is not None:
            try:
                await close_context(context)
            except Exception:
                return

    async def run_forever(self, worker_id: str | None = None) -> None:
        import os
        import uuid

        worker_id = worker_id or f"{os.getenv('HOSTNAME', 'worker')}-{uuid.uuid4().hex[:12]}"
        while True:
            task = self.claim_next_task(worker_id)
            if task is None:
                await asyncio.sleep(self.poll_interval)
                continue
            await self.run_once(task.id, worker_id)

    def _site_session(self, user_id: int, site: str):
        from app.models import SiteSession
        from sqlmodel import select

        with self.repository._session() as session:
            return session.exec(
                select(SiteSession).where(
                    SiteSession.user_id == user_id,
                    SiteSession.site == site,
                )
            ).first()


def _params(value: dict[str, Any] | None) -> CrawlParams:
    value = value or {}
    try:
        max_pages = max(1, min(1000, int(value.get("max_pages", 1))))
    except (TypeError, ValueError):
        max_pages = 1
    keywords = value.get("keywords", [])
    cities = value.get("cities", [])
    return CrawlParams(
        keywords=[str(item)[:200] for item in keywords[:20] if isinstance(item, str)],
        cities=[str(item)[:200] for item in cities[:20] if isinstance(item, str)],
        max_pages=max_pages,
        filters=value.get("filters", {}) if isinstance(value.get("filters", {}), dict) else {},
    )


def _checkpoint(value: dict[str, Any] | None) -> Checkpoint:
    value = value or {}
    try:
        page = max(1, int(value.get("page", 1)))
    except (TypeError, ValueError):
        page = 1
    cursor = value.get("cursor")
    data = value.get("data", {})
    return Checkpoint(page=page, cursor=str(cursor)[:500] if cursor is not None else None, data=data if isinstance(data, dict) else {})


def _checkpoint_dict(checkpoint: Checkpoint) -> dict[str, Any]:
    result: dict[str, Any] = {"page": max(1, int(checkpoint.page or 1))}
    if checkpoint.cursor is not None:
        result["cursor"] = str(checkpoint.cursor)[:500]
    if checkpoint.data:
        result["data"] = checkpoint.data
    return result
