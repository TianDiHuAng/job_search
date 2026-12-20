"""add crawler domain tables

Revision ID: d4e97a1c2b60
Revises: ba98204ba703
Create Date: 2026-12-19

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "d4e97a1c2b60"
down_revision: Union[str, Sequence[str], None] = "ba98204ba703"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "site_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("site", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "status",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
        ),
        sa.Column("storage_ref", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("last_error", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "site", name="uq_site_session_user_site"),
    )
    op.create_index("ix_site_sessions_user_id", "site_sessions", ["user_id"])
    op.create_index("ix_site_sessions_site", "site_sessions", ["site"])
    op.create_index("ix_site_sessions_status", "site_sessions", ["status"])

    op.create_table(
        "job_preferences",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("target_roles", sa.JSON(), nullable=False),
        sa.Column("cities", sa.JSON(), nullable=False),
        sa.Column("salary_min", sa.Integer(), nullable=True),
        sa.Column("salary_max", sa.Integer(), nullable=True),
        sa.Column("job_type", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "experience_level", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("degree", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("remote_ok", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_job_preferences_user_id", "job_preferences", ["user_id"], unique=True
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("site", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("external_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("url", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("company", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("company_info", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("city", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("salary_text", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("salary_min", sa.Integer(), nullable=True),
        sa.Column("salary_max", sa.Integer(), nullable=True),
        sa.Column("salary_unit", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "experience_text", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("exp_level", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("degree_text", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("degree_level", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("tags", sa.JSON(), nullable=False),
        sa.Column("jd", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("raw", sa.JSON(), nullable=False),
        sa.Column("source", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("dedupe_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("crawled_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "site", "external_id", name="uq_job_user_site_external"
        ),
    )
    for column in (
        "user_id",
        "site",
        "external_id",
        "title",
        "company",
        "city",
        "exp_level",
        "degree_level",
        "dedupe_hash",
    ):
        op.create_index(f"ix_jobs_{column}", "jobs", [column])
    op.create_index(
        "ix_jobs_user_dedupe_hash", "jobs", ["user_id", "dedupe_hash"]
    )

    op.create_table(
        "crawl_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("site", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "status",
            sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
        ),
        sa.Column("params", sa.JSON(), nullable=False),
        sa.Column("checkpoint", sa.JSON(), nullable=False),
        sa.Column("progress", sa.JSON(), nullable=False),
        sa.Column("stats", sa.JSON(), nullable=False),
        sa.Column("worker_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("lease_until", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("error_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "error_message", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("started_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("finished_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("updated_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'paused', 'completed', 'failed', 'cancelled')",
            name="ck_crawl_task_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crawl_tasks_user_id", "crawl_tasks", ["user_id"])
    op.create_index("ix_crawl_tasks_site", "crawl_tasks", ["site"])
    op.create_index("ix_crawl_tasks_status", "crawl_tasks", ["status"])
    op.create_index(
        "uq_crawl_task_active_user_site",
        "crawl_tasks",
        ["user_id", "site"],
        unique=True,
        sqlite_where=sa.text("status IN ('queued', 'running')"),
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )

    op.create_table(
        "crawl_task_events",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("kind", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("message", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["task_id"], ["crawl_tasks.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", "sequence", name="uq_crawl_event_task_sequence"),
    )
    op.create_index(
        "ix_crawl_task_events_task_id", "crawl_task_events", ["task_id"]
    )
    op.create_index(
        "ix_crawl_task_events_sequence", "crawl_task_events", ["sequence"]
    )
    op.create_index("ix_crawl_task_events_kind", "crawl_task_events", ["kind"])


def downgrade() -> None:
    op.drop_index("ix_crawl_task_events_kind", table_name="crawl_task_events")
    op.drop_index("ix_crawl_task_events_sequence", table_name="crawl_task_events")
    op.drop_index("ix_crawl_task_events_task_id", table_name="crawl_task_events")
    op.drop_table("crawl_task_events")

    op.drop_index("uq_crawl_task_active_user_site", table_name="crawl_tasks")
    op.drop_index("ix_crawl_tasks_status", table_name="crawl_tasks")
    op.drop_index("ix_crawl_tasks_site", table_name="crawl_tasks")
    op.drop_index("ix_crawl_tasks_user_id", table_name="crawl_tasks")
    op.drop_table("crawl_tasks")

    op.drop_index("ix_jobs_user_dedupe_hash", table_name="jobs")
    for column in (
        "user_id",
        "site",
        "external_id",
        "title",
        "company",
        "city",
        "exp_level",
        "degree_level",
        "dedupe_hash",
    ):
        op.drop_index(f"ix_jobs_{column}", table_name="jobs")
    op.drop_table("jobs")

    op.drop_index("ix_job_preferences_user_id", table_name="job_preferences")
    op.drop_table("job_preferences")

    op.drop_index("ix_site_sessions_status", table_name="site_sessions")
    op.drop_index("ix_site_sessions_site", table_name="site_sessions")
    op.drop_index("ix_site_sessions_user_id", table_name="site_sessions")
    op.drop_table("site_sessions")
