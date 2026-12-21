"""SQLModel table definitions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import CheckConstraint, JSON, Column, Index, UniqueConstraint, text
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


class SiteSession(Base, table=True):
    """Opaque per-user browser session reference for a crawler site."""

    __tablename__ = "site_sessions"
    __table_args__ = (UniqueConstraint("user_id", "site", name="uq_site_session_user_site"),)

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    site: str = Field(index=True)
    status: str = Field(default="needs_login", index=True)
    storage_ref: str | None = Field(default=None)
    last_error: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class JobPreference(Base, table=True):
    """A user's reusable job search preferences."""

    __tablename__ = "job_preferences"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", unique=True, index=True)
    target_roles: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    cities: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    salary_min: int | None = Field(default=None)
    salary_max: int | None = Field(default=None)
    job_type: str | None = Field(default=None)
    experience_level: str | None = Field(default=None)
    degree: str | None = Field(default=None)
    remote_ok: bool = Field(default=False)
    updated_at: datetime = Field(default_factory=_utcnow)


class Job(Base, table=True):
    """A normalized job posting isolated to its owning user."""

    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("user_id", "site", "external_id", name="uq_job_user_site_external"),
        Index("ix_jobs_user_dedupe_hash", "user_id", "dedupe_hash"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    site: str = Field(index=True)
    external_id: str | None = Field(default=None, index=True)
    url: str
    title: str = Field(index=True)
    company: str = Field(index=True)
    company_info: str | None = Field(default=None)
    city: str | None = Field(default=None, index=True)
    salary_text: str | None = Field(default=None)
    salary_min: int | None = Field(default=None)
    salary_max: int | None = Field(default=None)
    salary_unit: str | None = Field(default=None)
    experience_text: str | None = Field(default=None)
    exp_level: str | None = Field(default=None, index=True)
    degree_text: str | None = Field(default=None)
    degree_level: str | None = Field(default=None, index=True)
    tags: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    jd: str | None = Field(default=None)
    raw: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    source: str | None = Field(default=None)
    dedupe_hash: str | None = Field(default=None, index=True)
    crawled_at: datetime = Field(default_factory=_utcnow)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class CrawlTask(Base, table=True):
    """A persisted crawl request and its resumable worker state."""

    __tablename__ = "crawl_tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'paused', 'completed', 'failed', 'cancelled')",
            name="ck_crawl_task_status",
        ),
        Index(
            "uq_crawl_task_active_user_site",
            "user_id",
            "site",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    site: str = Field(index=True)
    status: str = Field(default="queued", index=True)
    params: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    checkpoint: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    progress: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    stats: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    worker_id: str | None = Field(default=None)
    lease_until: datetime | None = Field(default=None)
    error_code: str | None = Field(default=None)
    error_message: str | None = Field(default=None)
    started_at: datetime | None = Field(default=None)
    finished_at: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class CrawlTaskEvent(Base, table=True):
    """An ordered event associated with a crawl task."""

    __tablename__ = "crawl_task_events"
    __table_args__ = (
        UniqueConstraint("task_id", "sequence", name="uq_crawl_event_task_sequence"),
    )

    id: int | None = Field(default=None, primary_key=True)
    task_id: int = Field(foreign_key="crawl_tasks.id", index=True)
    sequence: int = Field(index=True)
    kind: str = Field(index=True)
    message: str
    payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=_utcnow)


class MatchReport(Base, table=True):
    """A deterministic, explainable match report for one job and resume.

    A report belongs to a user and is keyed by (user, job, resume) so
    re-matching the same triplet upserts a single row instead of accumulating
    duplicates. ``dimensions`` stores per-dimension ``{score, weight, detail}``
    values; the skill/reason/gap JSON columns hold bounded, human-readable text.
    """

    __tablename__ = "match_reports"
    __table_args__ = (
        CheckConstraint(
            "score >= 0 AND score <= 100", name="ck_match_report_score_range"
        ),
        CheckConstraint(
            "verdict IN ('strong', 'good', 'fair', 'weak')",
            name="ck_match_report_verdict",
        ),
        CheckConstraint(
            "engine IN ('rules', 'llm', 'hybrid')", name="ck_match_report_engine"
        ),
        UniqueConstraint(
            "user_id", "job_id", "resume_id", name="uq_match_report_user_job_resume"
        ),
        Index("ix_match_reports_user_score", "user_id", "score"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    resume_id: int = Field(foreign_key="resumes.id", index=True)
    score: int
    verdict: str = Field(default="weak")
    dimensions: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    matched_skills: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    missing_skills: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    reasons: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    gaps: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    engine: str = Field(default="rules")
    model: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class Material(Base, table=True):
    """A persisted, user-scoped generated material for one job/resume.

    ``content`` holds the structured payload (a JSON-Resume-shaped dict for a
    tailored resume, ``{"text": ...}`` for greeting/cover letter) while ``text``
    holds the flattened human-readable text (empty for tailored resumes). A row
    is unique per ``(user, job, resume, kind)`` so regeneration upserts a single
    row instead of accumulating duplicates.
    """

    __tablename__ = "materials"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('tailored_resume', 'greeting', 'cover_letter')",
            name="ck_material_kind",
        ),
        CheckConstraint("engine IN ('rules', 'llm')", name="ck_material_engine"),
        UniqueConstraint(
            "user_id",
            "job_id",
            "resume_id",
            "kind",
            name="uq_material_user_job_resume_kind",
        ),
        Index("ix_materials_user_job_kind", "user_id", "job_id", "kind"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    resume_id: int = Field(foreign_key="resumes.id", index=True)
    kind: str
    content: dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON, nullable=False)
    )
    text: str = Field(default="", max_length=2000)
    engine: str = Field(default="rules")
    model: str | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class Application(Base, table=True):
    """A user-tracked job application with a linear status workflow.

    One row per ``(user, job)``: recreating an application updates the existing
    row instead of accumulating duplicates. ``status`` is constrained to the
    board statuses; ``applied_at`` is stamped the first time the application
    enters ``applied`` (see :mod:`app.applications.status`). ``notes`` is bounded
    free text and never rendered as HTML. There are no JSON columns here.
    """

    __tablename__ = "applications"
    __table_args__ = (
        CheckConstraint(
            "status IN ('saved', 'preparing', 'applied', 'interviewing', "
            "'offer', 'rejected', 'archived')",
            name="ck_application_status",
        ),
        UniqueConstraint("user_id", "job_id", name="uq_application_user_job"),
        Index("ix_applications_user_status", "user_id", "status"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    resume_id: int | None = Field(default=None, foreign_key="resumes.id", index=True)
    status: str = Field(default="saved")
    notes: str = Field(default="", max_length=2000)
    applied_at: datetime | None = Field(default=None)
    next_follow_up_at: datetime | None = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class ApplicationEvent(Base, table=True):
    """An ordered, per-application status/timeline event.

    ``sequence`` is 1-based and contiguous within one application, enforced by
    :class:`UniqueConstraint` on ``(application_id, sequence)``. Like
    :class:`Application`, this table has no JSON columns; ``note`` is bounded
    free text.
    """

    __tablename__ = "application_events"
    __table_args__ = (
        UniqueConstraint(
            "application_id",
            "sequence",
            name="uq_application_event_application_sequence",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    application_id: int = Field(foreign_key="applications.id", index=True)
    kind: str = Field(index=True)
    note: str = Field(default="", max_length=2000)
    sequence: int
    created_at: datetime = Field(default_factory=_utcnow)
