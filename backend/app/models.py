"""SQLModel table definitions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Column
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


class Resume(Base, table=True):
    """A user's resume document (JSON Resume baseline) plus presentation config."""

    __tablename__ = "resumes"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    name: str = Field(default="未命名简历")
    data: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    template_id: str = Field(default="ats-single")
    theme: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    is_default: bool = Field(default=False)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class ResumeVersion(Base, table=True):
    """An immutable snapshot of a resume's data (used for history/rollback)."""

    __tablename__ = "resume_versions"

    id: int | None = Field(default=None, primary_key=True)
    resume_id: int = Field(foreign_key="resumes.id", index=True)
    data: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    label: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
