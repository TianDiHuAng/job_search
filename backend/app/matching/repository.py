"""User-scoped persistence for match reports.

The rules/LLM engine produces a plain :class:`~app.matching.engine.ReportData`
dict of column values; this repository owns the one transaction that turns it
into a row. Re-matching the same ``(user, job, resume)`` triplet must update the
existing row in place (there is a DB-level unique constraint) rather than
accumulate duplicates. Every read is scoped by ``user_id`` so a caller can never
observe another user's report.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.matching.engine import ReportData
from app.models import MatchReport

# Columns refreshed when an existing report is re-matched. ``created_at`` is
# intentionally excluded so the first-match time is preserved.
_MUTABLE_FIELDS: tuple[str, ...] = (
    "score",
    "verdict",
    "dimensions",
    "matched_skills",
    "missing_skills",
    "reasons",
    "gaps",
    "engine",
    "model",
)


class MatchRepository:
    """Persistence boundary for :class:`app.models.MatchReport` rows."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # -- writes ------------------------------------------------------------

    def upsert_report(self, report: ReportData) -> MatchReport:
        """Insert or update the report for one ``(user, job, resume)`` triplet.

        Idempotent: the second write for the same triplet updates the existing
        row (bumping ``updated_at``) instead of inserting a duplicate. The whole
        operation is a single transaction.
        """
        user_id = report["user_id"]
        job_id = report["job_id"]
        resume_id = report["resume_id"]
        now = datetime.now(timezone.utc)

        row = self._find(user_id, job_id, resume_id)
        if row is None:
            row = MatchReport(**report)
            self.session.add(row)
            try:
                self.session.commit()
            except IntegrityError:
                # A concurrent writer inserted the same triplet first; fall back
                # to updating that row instead of surfacing the unique violation.
                self.session.rollback()
                row = self._find(user_id, job_id, resume_id)
                if row is None:  # pragma: no cover - defensive
                    raise
                _apply(row, report)
                row.updated_at = now
                self.session.commit()
        else:
            _apply(row, report)
            row.updated_at = now
            self.session.commit()

        self.session.refresh(row)
        return row

    def _find(
        self, user_id: int, job_id: int, resume_id: int
    ) -> MatchReport | None:
        return self.session.exec(
            select(MatchReport).where(
                MatchReport.user_id == user_id,
                MatchReport.job_id == job_id,
                MatchReport.resume_id == resume_id,
            )
        ).first()

    # -- reads -------------------------------------------------------------

    def get_report(self, user_id: int, report_id: int) -> MatchReport | None:
        """Return the caller's report by id, or ``None`` if absent/cross-user."""
        return self.session.exec(
            select(MatchReport).where(
                MatchReport.id == report_id, MatchReport.user_id == user_id
            )
        ).first()

    def latest_for_job(self, user_id: int, job_id: int) -> MatchReport | None:
        """Return the caller's most recent report for ``job_id`` (or ``None``)."""
        return self.session.exec(
            select(MatchReport)
            .where(MatchReport.user_id == user_id, MatchReport.job_id == job_id)
            .order_by(MatchReport.updated_at.desc(), MatchReport.id.desc())
        ).first()

    def list_reports(
        self,
        user_id: int,
        *,
        min_score: int | None = None,
        verdict: str | None = None,
        job_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[MatchReport], int]:
        """Return ``(items, total)`` for the caller's reports, score desc then id.

        ``total`` is the count matching the filters, independent of pagination.
        """
        conditions: list[Any] = [MatchReport.user_id == user_id]
        if min_score is not None:
            conditions.append(MatchReport.score >= min_score)
        if verdict:
            conditions.append(MatchReport.verdict == verdict)
        if job_id is not None:
            conditions.append(MatchReport.job_id == job_id)

        total = self.session.exec(
            select(func.count(MatchReport.id)).where(*conditions)
        ).one()
        rows = self.session.exec(
            select(MatchReport)
            .where(*conditions)
            .order_by(MatchReport.score.desc(), MatchReport.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return list(rows), int(total or 0)


def _apply(row: MatchReport, report: ReportData) -> None:
    """Copy the engine-produced mutable fields onto an existing row."""
    for field in _MUTABLE_FIELDS:
        setattr(row, field, report[field])
