"""Alembic coverage: ``upgrade head`` on an empty DB builds every table.

The rest of the app also relies on ``Base.metadata.create_all`` for dev, but the
migration chain must be complete on its own: deploying with alembic must create
``users`` (pre-existing revision) plus ``settings``, ``resumes`` and
``resume_versions`` (added here), and leave no drift versus the SQLModel models.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_alembic(args: list[str], database_url: str) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["DATABASE_URL"] = database_url
    # Keep the subprocess from inventing/persisting a development secret.
    env["SERVER_SECRET"] = "migration-test-secret-0123456789abcdef"
    env.pop("DATA_DIR", None)
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
    )


def test_upgrade_head_creates_all_tables_and_matches_models(tmp_path):
    db_file = tmp_path / "migrate.db"
    database_url = f"sqlite:///{db_file.as_posix()}"

    upgrade = _run_alembic(["upgrade", "head"], database_url)
    assert upgrade.returncode == 0, upgrade.stdout + upgrade.stderr

    with sqlite3.connect(db_file) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert {
        "users",
        "settings",
        "resumes",
        "resume_versions",
        "materials",
        "applications",
        "application_events",
    }.issubset(tables)

    # ``alembic check`` diffs the models against the migrated schema; a clean
    # result proves the hand-off between autogenerate and the models is exact.
    check = _run_alembic(["check"], database_url)
    assert check.returncode == 0, check.stdout + check.stderr
