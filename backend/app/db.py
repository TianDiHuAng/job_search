"""Database engine, declarative base and session dependency."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlmodel import Session, SQLModel, create_engine

from app.config import get_settings


class Base(SQLModel):
    """Declarative base for all SQLModel tables."""


def _ensure_sqlite_directory(database_url: str) -> None:
    """Create the parent directory for file-backed SQLite URLs if missing."""
    url = make_url(database_url)
    if not url.drivername.startswith("sqlite"):
        return
    if not url.database or url.database == ":memory:":
        return
    Path(url.database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)


settings = get_settings()

_ensure_sqlite_directory(settings.database_url)

_is_sqlite = make_url(settings.database_url).drivername.startswith("sqlite")

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if _is_sqlite else {},
)

SessionLocal = sessionmaker(
    bind=engine,
    class_=Session,
    autoflush=False,
    expire_on_commit=False,
)


def get_session() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session bound to ``engine``."""
    with SessionLocal() as session:
        yield session
