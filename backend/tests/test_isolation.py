"""Regression tests: each test function must start from a clean database.

Both tests below insert the SAME user email. If test isolation is broken (e.g. a
single shared engine keeping committed rows), the second test fails with
``sqlite3.IntegrityError: UNIQUE constraint failed: users.email``.
"""

from sqlmodel import select

from app.models import User


def _count_dup(session) -> int:
    return len(session.exec(select(User).where(User.email == "dup@x.com")).all())


def test_isolation_first_insert(session):
    session.add(User(email="dup@x.com", password_hash="x"))
    session.commit()
    assert _count_dup(session) == 1


def test_isolation_second_insert_same_email(session):
    # Fails unless the previous test's committed row was isolated away.
    session.add(User(email="dup@x.com", password_hash="x"))
    session.commit()
    assert _count_dup(session) == 1
