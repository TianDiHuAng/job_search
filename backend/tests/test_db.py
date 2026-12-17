from app.models import User


def test_user_roundtrip(session):
    u = User(email="a@b.com", password_hash="x")
    session.add(u)
    session.commit()
    session.refresh(u)
    assert u.id is not None and u.role == "user"
