"""Auth contract tests: register / login / me with JWT + bcrypt.

Only the ``client`` fixture is used (per task-3 decisions); a token is always
obtained through the real ``/api/auth/login`` endpoint except where a test needs
to manufacture an invalid token deliberately.
"""

from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings


def test_register_login_me(client):
    r = client.post("/api/auth/register", json={"email": "u@x.com", "password": "pass123"})
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "u@x.com"
    assert body["role"] == "admin"  # first registered user is the admin
    assert isinstance(body["id"], int)
    assert "password" not in body and "password_hash" not in body

    r = client.post("/api/auth/login", json={"email": "u@x.com", "password": "pass123"})
    assert r.status_code == 200
    login_body = r.json()
    assert login_body["token_type"].lower() == "bearer"
    tok = login_body["access_token"]

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 200
    assert me.json() == {"id": body["id"], "email": "u@x.com", "role": "admin"}


def test_second_user_role_is_user(client):
    assert client.post("/api/auth/register", json={"email": "a@x.com", "password": "pass123"}).json()["role"] == "admin"
    r = client.post("/api/auth/register", json={"email": "b@x.com", "password": "pass123"})
    assert r.status_code == 201
    assert r.json()["role"] == "user"


def test_wrong_password_401(client):
    client.post("/api/auth/register", json={"email": "v@x.com", "password": "pass123"})
    assert client.post("/api/auth/login", json={"email": "v@x.com", "password": "bad"}).status_code == 401


def test_unknown_email_login_401(client):
    assert client.post("/api/auth/login", json={"email": "nobody@x.com", "password": "pass123"}).status_code == 401


def test_duplicate_email_409(client):
    client.post("/api/auth/register", json={"email": "d@x.com", "password": "pass123"})
    assert client.post("/api/auth/register", json={"email": "d@x.com", "password": "pass123"}).status_code == 409


def test_forged_and_missing_token_401(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not.a.jwt"}).status_code == 401


def test_token_signed_with_wrong_secret_401(client):
    client.post("/api/auth/register", json={"email": "w@x.com", "password": "pass123"})
    forged = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(days=1)},
        "wrong-secret-for-tests-only-0123456789abcdef",
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_expired_token_401(client):
    client.post("/api/auth/register", json={"email": "e@x.com", "password": "pass123"})
    expired = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
        get_settings().server_secret,
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_token_for_nonexistent_user_401(client):
    ghost = jwt.encode(
        {"sub": "99999", "exp": datetime.now(timezone.utc) + timedelta(days=1)},
        get_settings().server_secret,
        algorithm="HS256",
    )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {ghost}"}).status_code == 401


def test_register_rejects_password_over_bcrypt_byte_limit(client):
    # 40 CJK chars = 120 UTF-8 bytes > bcrypt's 72-byte limit; must be a clean
    # 422 validation error rather than a bcrypt ValueError / HTTP 500.
    r = client.post("/api/auth/register", json={"email": "long@x.com", "password": "密" * 40})
    assert r.status_code == 422
