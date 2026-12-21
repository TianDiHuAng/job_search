"""User-scoped persistence for application tracking and its status timeline.

The API layer resolves ownership (job/resume/user) and then hands the work to this
repository, which owns exactly one transaction per operation. Two invariants are
central to the M6 kanban:

* **One application per (user, job).** :meth:`ApplicationRepository.create_or_get`
  is idempotent: re-creating an application for the same job returns the existing
  row (there is a DB-level unique constraint) instead of inserting a duplicate.
  A concurrent insert that loses the unique race is turned into a lookup so the
  caller still sees a single row.
* **One contiguous event per status change.** Every accepted status move appends
  exactly one :class:`~app.models.ApplicationEvent` whose ``sequence`` is the next
  value after the current maximum for that application, in the same transaction
  as the row update. A unique-constraint collision on ``(application_id,
  sequence)`` (two concurrent movers) is retried so the timeline stays contiguous.

Status rules live in :mod:`app.applications.status` and stay pure; this module only
persists their outcome. An invalid or blocked move raises
:class:`InvalidStatusTransition`, which the router maps to a fixed ``422``. Every
read, write and delete is scoped by ``user_id`` so a caller can never see or
mutate another user's application.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete as sa_delete
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.applications.status import can_transition, next_status_effects
from app.models import Application, ApplicationEvent

#: ``kind`` recorded on the timeline event appended by a status change.
_STATUS_EVENT_KIND = "status"

#: How many times to retry a status change whose event insert loses a sequence race.
_MAX_SEQUENCE_RETRIES = 5

#: Defensive upper bound for notes/event text (mirrors the column max_length).
_MAX_TEXT = 2000


class InvalidStatusTransition(Exception):
    """Raised when a requested status move is not allowed by the board rules.

    Carries no user data; the API layer maps it to a fixed ``422`` so a caller
    cannot probe internals through the error.
    """

    def __init__(self, new_status: str | None = None) -> None:
        self.new_status = new_status
        super().__init__("invalid application status transition")


class ApplicationRepository:
    """Persistence boundary for :class:`app.models.Application` rows and events."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # -- writes ------------------------------------------------------------

    def create_or_get(
        self, user_id: int, job_id: int, resume_id: int | None = None
    ) -> Application:
        """Return the caller's application for ``job_id``, creating it if absent.

        Idempotent on ``(user_id, job_id)``: a second call returns the same row.
        If the caller now supplies a different ``resume_id`` the existing row is
        re-pointed at it (still one row); omitting ``resume_id`` never clears one.
        """
        now = datetime.now(timezone.utc)
        row = self._find(user_id, job_id)
        if row is not None:
            if resume_id is not None and row.resume_id != resume_id:
                row.resume_id = resume_id
                row.updated_at = now
                self.session.commit()
                self.session.refresh(row)
            return row

        row = Application(user_id=user_id, job_id=job_id, resume_id=resume_id)
        self.session.add(row)
        try:
            self.session.commit()
        except IntegrityError:
            # A concurrent creator inserted this (user, job) first; fall back to
            # the existing row instead of surfacing the unique violation.
            self.session.rollback()
            existing = self._find(user_id, job_id)
            if existing is None:  # pragma: no cover - defensive
                raise
            self.session.refresh(existing)
            return existing

        self.session.refresh(row)
        return row

    def _find(self, user_id: int, job_id: int) -> Application | None:
        return self.session.exec(
            select(Application).where(
                Application.user_id == user_id, Application.job_id == job_id
            )
        ).first()

    def update_status(
        self,
        user_id: int,
        application_id: int,
        new_status: str,
        note: str = "",
    ) -> Application | None:
        """Validate and apply a status move, appending exactly one event.

        Returns the updated application, or ``None`` when the application is
        absent/owned by another user. Raises :class:`InvalidStatusTransition`
        when the move is not permitted by :func:`can_transition`. On entering
        ``applied`` the first time, ``applied_at`` is stamped (never overwritten
        on later re-entry). The row update and event insert commit together; a
        sequence race is retried so the timeline stays contiguous.
        """
        for attempt in range(_MAX_SEQUENCE_RETRIES):
            row = self.get(user_id, application_id)
            if row is None:
                return None

            old_status = row.status
            if not can_transition(old_status, new_status):
                raise InvalidStatusTransition(new_status)

            now = datetime.now(timezone.utc)
            effects = next_status_effects(old_status, new_status)
            row.status = new_status
            if effects.set_applied_at and row.applied_at is None:
                row.applied_at = now
            row.updated_at = now

            self.session.add(
                ApplicationEvent(
                    application_id=row.id,
                    kind=_STATUS_EVENT_KIND,
                    note=(note or "")[:_MAX_TEXT],
                    sequence=self._next_sequence(row.id),
                    created_at=now,
                )
            )

            try:
                self.session.commit()
            except IntegrityError:
                # Lost the race for this sequence number; roll back and retry with
                # a freshly computed next sequence.
                self.session.rollback()
                if attempt == _MAX_SEQUENCE_RETRIES - 1:
                    raise
                continue

            self.session.refresh(row)
            return row

        return None  # pragma: no cover - defensive (loop always returns/raises)

    def _next_sequence(self, application_id: int) -> int:
        current = self.session.exec(
            select(func.max(ApplicationEvent.sequence)).where(
                ApplicationEvent.application_id == application_id
            )
        ).one()
        return int(current or 0) + 1

    def update_notes(
        self, user_id: int, application_id: int, notes: str
    ) -> Application | None:
        """Replace the bounded free-text notes (``None`` -> ``""``).

        Returns the updated application, or ``None`` if it is absent/cross-user.
        A notes edit never appends a timeline event.
        """
        row = self.get(user_id, application_id)
        if row is None:
            return None
        row.notes = (notes or "")[:_MAX_TEXT]
        row.updated_at = datetime.now(timezone.utc)
        self.session.commit()
        self.session.refresh(row)
        return row

    def update_follow_up(
        self, user_id: int, application_id: int, when: datetime | None
    ) -> Application | None:
        """Set or clear the follow-up reminder date.

        Returns the updated application, or ``None`` if it is absent/cross-user.
        ``when=None`` clears the reminder. The change is committed in a single
        transaction and never appends a timeline event, keeping reminders separate
        from status events.
        """
        row = self.get(user_id, application_id)
        if row is None:
            return None
        row.next_follow_up_at = when
        row.updated_at = datetime.now(timezone.utc)
        self.session.commit()
        self.session.refresh(row)
        return row

    def delete(self, user_id: int, application_id: int) -> bool:
        """Delete the caller's application and its events; ``True`` if removed."""
        row = self.get(user_id, application_id)
        if row is None:
            return False
        # Application owns its timeline; remove events in the same transaction so
        # no orphaned rows survive the delete.
        self.session.exec(
            sa_delete(ApplicationEvent).where(
                ApplicationEvent.application_id == application_id
            )
        )
        self.session.delete(row)
        self.session.commit()
        return True

    # -- reads -------------------------------------------------------------

    def get(self, user_id: int, application_id: int) -> Application | None:
        """Return the caller's application by id, or ``None`` if absent/cross-user."""
        return self.session.exec(
            select(Application).where(
                Application.id == application_id,
                Application.user_id == user_id,
            )
        ).first()

    def list(
        self,
        user_id: int,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Application], int]:
        """Return ``(items, total)`` for the caller's applications, newest first.

        ``total`` counts every row matching the optional ``status`` filter,
        independent of pagination.
        """
        conditions: list[Any] = [Application.user_id == user_id]
        if status:
            conditions.append(Application.status == status)

        total = self.session.exec(
            select(func.count(Application.id)).where(*conditions)
        ).one()
        rows = self.session.exec(
            select(Application)
            .where(*conditions)
            .order_by(Application.updated_at.desc(), Application.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return list(rows), int(total or 0)

    def list_events(
        self, user_id: int, application_id: int
    ) -> list[ApplicationEvent]:
        """Return the caller's application timeline ordered by ascending sequence.

        Returns ``[]`` when the application is absent or owned by another user so
        another user's event history can never leak.
        """
        if self.get(user_id, application_id) is None:
            return []
        rows = self.session.exec(
            select(ApplicationEvent)
            .where(ApplicationEvent.application_id == application_id)
            .order_by(ApplicationEvent.sequence.asc())
        ).all()
        return list(rows)
