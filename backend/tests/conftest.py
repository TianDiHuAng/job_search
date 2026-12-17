"""Pytest fixtures for JobPilot backend tests.

Tests must never touch the real runtime database under ``./data``. We point
``DATABASE_URL`` at an in-memory SQLite database *before* any application module
is imported, and provide an explicit in-memory engine shared by every test via
``StaticPool`` so the ``session`` and ``client`` fixtures observe the same data.
"""

import os

# Must be set before importing anything that reads ``app.config.Settings`` so the
# real ``sqlite:///./data/app.db`` is never opened (or even its directory made).
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SERVER_SECRET", "test-secret-not-for-production")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session  # noqa: E402


@pytest.fixture(scope="session")
def engine():
    """One in-memory SQLite engine shared by all tests in the session."""
    from app import models  # noqa: F401  (import registers tables on the metadata)
    from app.db import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(name="session")
def session_fixture(engine):
    """A SQLModel ``Session`` bound to the shared in-memory test engine."""
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(engine):
    """A ``TestClient`` whose DB dependency uses the in-memory test engine."""
    from app.db import get_session
    from app.main import create_app

    app = create_app()

    def override_get_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_get_session
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.clear()
