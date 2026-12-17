"""Pytest fixtures for JobPilot backend tests.

Tests must never touch the real runtime database under ``./data``. We hard-set
``DATABASE_URL`` to an in-memory SQLite database *before* any application module
is imported, so the real ``sqlite:///./data/app.db`` is never opened (or even its
directory made).

Each test gets a brand-new in-memory engine (``StaticPool``) with freshly created
tables, so committed rows from one test can never leak into another. Both the
``session`` and ``client`` fixtures resolve to the same per-test engine.
"""

import os

# Hard assignments (not setdefault): a developer-exported DATABASE_URL must never
# be able to point the test suite at the real ``./data`` database.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["SERVER_SECRET"] = "test-secret-not-for-production-use-only-in-tests-0123456789"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sqlmodel import Session  # noqa: E402


@pytest.fixture
def engine():
    """A fresh in-memory SQLite engine, isolated to a single test function."""
    from app import models  # noqa: F401  (import registers tables on the metadata)
    from app.db import Base

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    try:
        yield test_engine
    finally:
        test_engine.dispose()


@pytest.fixture(name="session")
def session_fixture(engine):
    """A SQLModel ``Session`` bound to this test's isolated engine."""
    with Session(engine) as session:
        yield session


@pytest.fixture
def auth_headers(client):
    """Register and log in a fixture user; return a ready ``Bearer`` header.

    The DB is fresh per test, so the fixed email cannot collide across tests.
    """
    email = "fixture@x.com"
    password = "pass123"
    client.post("/api/auth/register", json={"email": email, "password": password})
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def other_auth_headers(client):
    """Register and log in a SECOND, distinct user; return ``Bearer`` headers.

    Used to prove per-user isolation: a resource owned by the ``auth_headers``
    user must be invisible (404) to this one.
    """
    email = "other@x.com"
    password = "pass456"
    client.post("/api/auth/register", json={"email": email, "password": password})
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(name="client")
def client_fixture(engine):
    """A ``TestClient`` whose DB dependency uses this test's isolated engine."""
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
