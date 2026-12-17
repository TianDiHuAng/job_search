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


class Setting(Base, table=True):
    """Per-user settings; the whole LLM config JSON is stored Fernet-encrypted."""

    __tablename__ = "settings"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", unique=True, index=True)
    llm_config_enc: str
