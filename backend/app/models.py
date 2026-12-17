"""SQLModel table definitions."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlmodel import Field

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base, table=True):
    """A JobPilot user account."""

    __tablename__ = "users"

    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(index=True, unique=True)
    password_hash: str
    role: str = Field(default="user")
    created_at: datetime = Field(default_factory=_utcnow)
