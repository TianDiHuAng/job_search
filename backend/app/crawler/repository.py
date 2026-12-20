"""Database operations for leased, resumable crawler tasks."""

from __future__ import annotations

import hashlib
import json
import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from sqlalchemy import func, update
from sqlmodel import Session, select

from app.models import CrawlTask, CrawlTaskEvent, Job
from app.crawler.types import JobRecord

_TERMINAL = {"completed", "failed", "cancelled"}
_RAW_MAX_BYTES = 8192
_RAW_MAX_DEPTH = 5
_RAW_MAX_ITEMS = 100
_SENSITIVE_KEY = re.compile(r"html|cookie|token|secret|storage|credential|authorization|csrf", re.I)
_SENSITIVE_VALUE = re.compile(
    r"(?:\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}|"
    r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|"
    r"(?:^|;\s*)(?:sid|session(?:id)?|auth|token|cookie)\s*=[^;\s]{8,})",
    re.I,
)
_HTML_VALUE = re.compile(r"(?:<\s*/?\s*[a-zA-Z][^>]*>|&lt;\s*/?\s*[a-zA-Z])", re.I)


class LeaseLostError(RuntimeError):
    """Raised when a page operation cannot proceed because the lease was lost."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CrawlRepository:
    """Transactional persistence operations; accepts a session factory or Engine."""

    def __init__(self, session_factory: Any, *, lease_seconds: int = 300):
        self.session_factory = session_factory
        self.lease_seconds = max(1, int(lease_seconds))

    @contextmanager
    def _session(self) -> Iterator[Session]:
        if isinstance(self.session_factory, Session):
            yield self.session_factory
            return
        if callable(self.session_factory):
            session = self.session_factory()
        else:
            session = Session(self.session_factory)
        try:
            yield session
        finally:
            session.close()

    def claim_next_task(self, worker_id: str) -> CrawlTask | None:
        now = _now()
        with self._session() as session:
            # Recover an expired lease to the queue without changing its checkpoint.
            session.exec(
                update(CrawlTask)
                .where(CrawlTask.status == "running", CrawlTask.lease_until <= now)
                .values(status="queued", worker_id=None, lease_until=None, updated_at=now)
            )
            session.commit()
            task_id = session.exec(
                select(CrawlTask.id)
                .where(CrawlTask.status == "queued")
                .order_by(CrawlTask.created_at, CrawlTask.id)
                .limit(1)
            ).first()
            if task_id is None:
                return None
            result = session.exec(
                update(CrawlTask)
                .where(CrawlTask.id == task_id, CrawlTask.status == "queued")
                .values(
                    status="running",
                    worker_id=worker_id,
                    lease_until=now + timedelta(seconds=self.lease_seconds),
                    started_at=func.coalesce(CrawlTask.started_at, now),
                    updated_at=now,
                )
            )
            if result.rowcount != 1:
                session.rollback()
                return None
            self._append_event(session, task_id, "started", "Crawl started.")
            session.commit()
            return session.get(CrawlTask, task_id)

    def get_task(self, task_id: int) -> CrawlTask | None:
        with self._session() as session:
            return session.get(CrawlTask, task_id)

    def renew_lease(self, task_id: int, worker_id: str) -> bool:
        now = _now()
        with self._session() as session:
            result = session.exec(
                update(CrawlTask)
                .where(
                    CrawlTask.id == task_id,
                    CrawlTask.status == "running",
                    CrawlTask.worker_id == worker_id,
                    CrawlTask.lease_until > now,
                )
                .values(lease_until=now + timedelta(seconds=self.lease_seconds), updated_at=now)
            )
            session.commit()
            return result.rowcount == 1

    def release_lease(self, task_id: int, worker_id: str) -> bool:
        now = _now()
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if task is None or task.worker_id != worker_id:
                return False
            event_kind = "lease_released"
            if task.status == "running":
                task.status = "queued"
                event_kind = "queued"
            task.worker_id = None
            task.lease_until = None
            task.updated_at = now
            self._append_event(session, task_id, event_kind, "Worker lease released.")
            session.commit()
            return True

    def pause_task(self, task_id: int) -> bool:
        return self._transition(task_id, {"queued", "running"}, "paused")

    def resume_task(self, task_id: int) -> bool:
        now = _now()
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if task is None or task.status != "paused":
                return False
            if task.worker_id and task.lease_until and task.lease_until > now:
                task.status = "running"
            else:
                task.status = "queued"
                task.worker_id = None
                task.lease_until = None
            task.updated_at = now
            self._append_event(session, task_id, "resumed", "Crawl resumed.")
            session.commit()
            return True

    def cancel_task(self, task_id: int) -> bool:
        return self._transition(task_id, {"queued", "running", "paused"}, "cancelled", terminal=True)

    def _transition(self, task_id: int, allowed: set[str], target: str, *, terminal: bool = False) -> bool:
        now = _now()
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if task is None or task.status not in allowed:
                return False
            task.status = target
            task.updated_at = now
            if terminal:
                task.finished_at = now
                if not (task.worker_id and task.lease_until and task.lease_until > now):
                    task.worker_id = None
                    task.lease_until = None
            self._append_event(session, task_id, target, f"Crawl {target}.")
            session.commit()
            return True

    def commit_page(
        self,
        task_id: int,
        worker_id: str,
        jobs: list[JobRecord],
        checkpoint: dict[str, Any],
        *,
        page_number: int,
    ) -> int:
        """Atomically upsert a page and commit its checkpoint and progress event.

        Records are de-duplicated *within* the batch: two cards that resolve to
        the same identity update one pending row instead of inserting duplicate
        rows. This matters because the session uses ``autoflush=False`` in
        production, so a duplicate INSERT would violate the unique constraint and
        fail the whole page.
        """
        now = _now()
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if (
                task is None
                or task.worker_id != worker_id
                or task.status not in {"running", "paused", "cancelled"}
                or task.lease_until is None
                or task.lease_until <= now
            ):
                raise LeaseLostError("Crawler lease was lost.")
            pending: dict[tuple[str, str], Job] = {}
            for record in jobs:
                external_id = _bounded_text(record.external_id, 200) or None
                url = _canonical_url(record.url)
                dedupe_hash = _bounded_text(record.dedupe_hash, 128) or None
                if not external_id and not dedupe_hash:
                    material = "|".join((record.title.casefold(), record.company.casefold(), (record.city or "").casefold()))
                    dedupe_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
                identity = (
                    ("external_id", external_id)
                    if external_id
                    else ("dedupe_hash", dedupe_hash or "")
                )
                values = _job_values(record, url, external_id, dedupe_hash)
                row = pending.get(identity)
                if row is not None:
                    # Same identity already staged in this page: update it in place.
                    for key, value in values.items():
                        setattr(row, key, value)
                    row.crawled_at = now
                    row.updated_at = now
                    continue
                query = select(Job).where(Job.user_id == task.user_id, Job.site == task.site)
                if external_id:
                    query = query.where(Job.external_id == external_id)
                else:
                    query = query.where(Job.external_id.is_(None), Job.dedupe_hash == dedupe_hash)
                existing = session.exec(query.limit(1)).first()
                if existing is None:
                    row = Job(user_id=task.user_id, site=task.site, **values, crawled_at=now)
                    session.add(row)
                else:
                    for key, value in values.items():
                        setattr(existing, key, value)
                    existing.crawled_at = now
                    existing.updated_at = now
                    row = existing
                pending[identity] = row
            inserted_or_updated = len(pending)
            task.checkpoint = _bounded_json(checkpoint)
            progress = dict(task.progress or {})
            progress["pages_completed"] = int(progress.get("pages_completed", 0)) + 1
            progress["current_page"] = page_number
            task.progress = progress
            stats = dict(task.stats or {})
            stats["jobs_saved"] = int(stats.get("jobs_saved", 0)) + inserted_or_updated
            task.stats = stats
            task.updated_at = now
            task.lease_until = now + timedelta(seconds=self.lease_seconds)
            self._append_event(
                session,
                task_id,
                "progress",
                "Crawl page committed.",
                {"page": page_number, "jobs": inserted_or_updated, "progress": _bounded_json(progress), "stats": _bounded_json(stats)},
            )
            session.commit()
            return inserted_or_updated

    def record_page_failure(
        self,
        task_id: int,
        worker_id: str,
        page_number: int,
        *,
        max_attempts: int = 3,
        error_code: str = "LEASE_LOST",
        error_message: str = "The crawl page could not be committed because the worker lease was lost.",
    ) -> str:
        """Record a failed page attempt and fail the task once past the cap.

        This is the bounded-retry backstop for a page whose commit keeps failing
        because it lost its lease. It is safe to call even when the lease is no
        longer valid: it never raises, and it moves the task to a fixed, terminal
        ``failed`` state once ``max_attempts`` is exceeded. Return value is one of
        ``"failed"``, ``"retry"`` or ``"ignored"``.
        """
        now = _now()
        session: Session | None = None
        try:
            with self._session() as session:
                task = self._lock_task(session, task_id)
                if task is None or task.status in _TERMINAL:
                    return "ignored"
                if task.status == "paused":
                    # A user pause is not a failure; leave the task paused and do
                    # not count it toward the retry cap.
                    return "ignored"
                progress = dict(task.progress or {})
                attempts = dict(progress.get("page_attempts") or {})
                key = str(int(page_number))
                count = int(attempts.get(key, 0)) + 1
                if len(attempts) > 100 and key not in attempts:
                    attempts = {}
                attempts[key] = count
                progress["page_attempts"] = attempts
                task.progress = progress
                task.updated_at = now
                if count >= max(1, int(max_attempts)):
                    task.status = "failed"
                    task.error_code = error_code
                    task.error_message = error_message
                    task.finished_at = now
                    task.worker_id = None
                    task.lease_until = None
                    self._append_event(session, task_id, "failed", error_message)
                    session.commit()
                    return "failed"
                if task.status == "running" and task.worker_id == worker_id:
                    task.status = "queued"
                    task.worker_id = None
                    task.lease_until = None
                    self._append_event(session, task_id, "retry", "Crawl page will be retried.")
                session.commit()
                return "retry"
        except Exception:
            if session is not None:
                try:
                    session.rollback()
                except Exception:
                    pass
            return "ignored"

    def finish_task(self, task_id: int, worker_id: str, status: str, *, error_code: str | None = None, error_message: str | None = None) -> bool:
        if status not in _TERMINAL:
            raise ValueError("Invalid terminal status.")
        now = _now()
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if task is None or task.worker_id != worker_id:
                return False
            if task.lease_until is None or task.lease_until <= now:
                return False
            if task.status in {"paused", "cancelled"}:
                task.worker_id = None
                task.lease_until = None
                task.updated_at = now
                session.commit()
                return False
            if task.status != "running":
                return False
            task.status = status
            task.error_code = error_code
            task.error_message = error_message
            task.finished_at = now
            task.updated_at = now
            task.worker_id = None
            task.lease_until = None
            self._append_event(session, task_id, status, error_message or f"Crawl {status}.")
            session.commit()
            return True

    def stop_at_boundary(self, task_id: int, worker_id: str) -> str | None:
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if task is None or task.worker_id != worker_id:
                return "lost"
            if task.lease_until is None or task.lease_until <= _now():
                return "lost"
            if task.status in {"paused", "cancelled"}:
                task.worker_id = None
                task.lease_until = None
                task.updated_at = _now()
                session.commit()
                return task.status
            if task.status != "running":
                return "lost"
            return None

    def _append_event(self, session: Session, task_id: int, kind: str, message: str, payload: dict[str, Any] | None = None) -> CrawlTaskEvent:
        # Callers already hold the task row lock via ``_lock_task``. Re-locking
        # here would run a ``populate_existing`` refresh that, when the session
        # has autoflush disabled (production ``SessionLocal``), overwrites the
        # caller's still-pending attribute changes from the database before the
        # commit can flush them. The task existence is guaranteed by the caller.
        current = session.exec(
            select(func.max(CrawlTaskEvent.sequence)).where(CrawlTaskEvent.task_id == task_id)
        ).one()
        event = CrawlTaskEvent(
            task_id=task_id,
            sequence=(current or 0) + 1,
            kind=kind,
            message=message[:240],
            payload=_bounded_json(payload or {}),
        )
        session.add(event)
        return event

    @staticmethod
    def _lock_task(session: Session, task_id: int) -> CrawlTask | None:
        # SQLite does not implement SELECT FOR UPDATE. The no-op write obtains
        # its database write lock; other databases also get an explicit row lock.
        session.exec(
            update(CrawlTask)
            .where(CrawlTask.id == task_id)
            .values(updated_at=CrawlTask.updated_at)
        )
        statement = (
            select(CrawlTask)
            .where(CrawlTask.id == task_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return session.exec(statement).first()

    def pause_for_session(self, task_id: int, worker_id: str) -> bool:
        now = _now()
        with self._session() as session:
            task = self._lock_task(session, task_id)
            if (
                task is None
                or task.status != "running"
                or task.worker_id != worker_id
                or task.lease_until is None
                or task.lease_until <= now
            ):
                return False
            task.status = "paused"
            task.error_code = "SESSION_EXPIRED"
            task.error_message = "The site session expired. Please sign in again."
            task.worker_id = None
            task.lease_until = None
            task.updated_at = now
            task.finished_at = None
            self._append_event(session, task_id, "session_expired", task.error_message)
            session.commit()
            return True


def _bounded_text(value: Any, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _canonical_url(value: Any) -> str:
    from urllib.parse import urlsplit, urlunsplit

    try:
        parsed = urlsplit(str(value))
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return ""
        hostname = parsed.hostname.lower()
        if ":" in hostname and not hostname.startswith("["):
            hostname = f"[{hostname}]"
        authority = hostname + (f":{parsed.port}" if parsed.port is not None else "")
        return urlunsplit((parsed.scheme.lower(), authority, parsed.path.rstrip("/") or "/", "", ""))
    except (TypeError, ValueError):
        return ""


def _safe_value(value: Any, depth: int = 0) -> Any:
    if depth > _RAW_MAX_DEPTH:
        return None
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = _bounded_text(value, 2000)
        if _HTML_VALUE.search(text) or _SENSITIVE_VALUE.search(text):
            return None
        return text
    if isinstance(value, dict):
        clean: dict[str, Any] = {}
        for key, item in list(value.items())[:_RAW_MAX_ITEMS]:
            key_text = _bounded_text(key, 80)
            if not key_text or _SENSITIVE_KEY.search(key_text):
                continue
            safe_item = _safe_value(item, depth + 1)
            if safe_item is not None:
                clean[key_text] = safe_item
        return clean
    if isinstance(value, (list, tuple)):
        return [_safe_value(item, depth + 1) for item in list(value)[:_RAW_MAX_ITEMS]]
    return _safe_value(_bounded_text(value, 200), depth)


def _bounded_json(value: Any) -> Any:
    safe = _safe_value(value)
    try:
        serialized = json.dumps(safe, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return {}
    if len(serialized.encode("utf-8")) <= _RAW_MAX_BYTES:
        return safe
    return {"truncated": True}


def _job_values(record: JobRecord, url: str, external_id: str | None, dedupe_hash: str | None) -> dict[str, Any]:
    return {
        "external_id": external_id,
        "url": url,
        "title": _bounded_text(record.title, 200),
        "company": _bounded_text(record.company, 200),
        "company_info": _bounded_text(record.company_info, 2000) or None,
        "city": _bounded_text(record.city, 120) or None,
        "salary_text": _bounded_text(record.salary_text, 200) or None,
        "salary_min": record.salary_min,
        "salary_max": record.salary_max,
        "salary_unit": _bounded_text(record.salary_unit, 40) or None,
        "experience_text": _bounded_text(record.experience_text, 200) or None,
        "exp_level": _bounded_text(record.exp_level, 40) or None,
        "degree_text": _bounded_text(record.degree_text, 200) or None,
        "degree_level": _bounded_text(record.degree_level, 40) or None,
        "tags": [_bounded_text(tag, 80) for tag in record.tags[:30]],
        "jd": _bounded_text(record.jd, 12000) or None,
        "raw": _bounded_json(record.raw),
        "source": _bounded_text(record.source, 80) or None,
        "dedupe_hash": dedupe_hash,
        "updated_at": _now(),
    }
