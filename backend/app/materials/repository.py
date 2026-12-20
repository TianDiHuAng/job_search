"""User-scoped persistence for generated materials.

The rules/LLM engine produces a plain :class:`~app.materials.engine.MaterialData`
dict of column values; this repository owns the single transaction that turns it
into a :class:`app.models.Material` row. Regenerating the same
``(user, job, resume, kind)`` quadruple must update the existing row in place
(there is a DB-level unique constraint) rather than accumulate duplicates. Every
read/delete is scoped by ``user_id`` so a caller can never observe or mutate
another user's material.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.models import Material

# Columns refreshed when an existing material is regenerated. ``created_at`` is
# intentionally excluded so the first-generation time is preserved.
_MUTABLE_FIELDS: tuple[str, ...] = ("content", "text", "engine", "model")


class MaterialRepository:
    """Persistence boundary for :class:`app.models.Material` rows."""

    def __init__(self, session: Session) -> None:
        self.session = session

    # -- writes ------------------------------------------------------------

    def upsert_material(self, material: dict[str, Any]) -> Material:
        """Insert or update the material for one user/job/resume/kind.

        ``material`` carries every column value (``user_id``, ``job_id``,
        ``resume_id``, ``kind``, ``content``, ``text``, ``engine``, ``model``).
        Idempotent: the second write for the same quadruple updates the existing
        row (bumping ``updated_at``) instead of inserting a duplicate. The whole
        operation is a single transaction.
        """
        user_id = material["user_id"]
        job_id = material["job_id"]
        resume_id = material["resume_id"]
        kind = material["kind"]
        now = datetime.now(timezone.utc)

        row = self._find(user_id, job_id, resume_id, kind)
        if row is None:
            row = Material(**material)
            self.session.add(row)
            try:
                self.session.commit()
            except IntegrityError:
                # A concurrent writer inserted the same quadruple first; fall back
                # to updating that row instead of surfacing the unique violation.
                self.session.rollback()
                row = self._find(user_id, job_id, resume_id, kind)
                if row is None:  # pragma: no cover - defensive
                    raise
                _apply(row, material)
                row.updated_at = now
                self.session.commit()
        else:
            _apply(row, material)
            row.updated_at = now
            self.session.commit()

        self.session.refresh(row)
        return row

    def _find(
        self, user_id: int, job_id: int, resume_id: int, kind: str
    ) -> Material | None:
        return self.session.exec(
            select(Material).where(
                Material.user_id == user_id,
                Material.job_id == job_id,
                Material.resume_id == resume_id,
                Material.kind == kind,
            )
        ).first()

    # -- reads / deletes ---------------------------------------------------

    def get_material(self, user_id: int, material_id: int) -> Material | None:
        """Return the caller's material by id, or ``None`` if absent/cross-user."""
        return self.session.exec(
            select(Material).where(
                Material.id == material_id, Material.user_id == user_id
            )
        ).first()

    def list_materials(
        self,
        user_id: int,
        *,
        job_id: int | None = None,
        kind: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[Material], int]:
        """Return ``(items, total)`` for the caller's materials, newest first.

        ``total`` is the count matching the filters, independent of pagination.
        """
        conditions: list[Any] = [Material.user_id == user_id]
        if job_id is not None:
            conditions.append(Material.job_id == job_id)
        if kind:
            conditions.append(Material.kind == kind)

        total = self.session.exec(
            select(func.count(Material.id)).where(*conditions)
        ).one()
        rows = self.session.exec(
            select(Material)
            .where(*conditions)
            .order_by(Material.updated_at.desc(), Material.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return list(rows), int(total or 0)

    def delete_material(self, user_id: int, material_id: int) -> bool:
        """Delete the caller's material; return ``True`` if a row was removed."""
        row = self.get_material(user_id, material_id)
        if row is None:
            return False
        self.session.delete(row)
        self.session.commit()
        return True


def _apply(row: Material, material: dict[str, Any]) -> None:
    """Copy the engine-produced mutable fields onto an existing row."""
    for field in _MUTABLE_FIELDS:
        setattr(row, field, material[field])
