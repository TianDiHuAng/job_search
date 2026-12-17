"""Password hashing (bcrypt) and JWT access-token helpers.

Passwords are hashed with **bcrypt** and stored as ``str`` (decoded UTF-8) so the
hash can live in a plain text column. JWTs are signed with **PyJWT** using HS256,
the shared ``server_secret``, and a 7-day expiry with ``sub=str(user.id)``.
"""

from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.fernet import Fernet

from app.config import get_settings

ALGORITHM = "HS256"
TOKEN_TTL = timedelta(days=7)

# bcrypt only consumes the first 72 bytes of a password and raises on longer
# input in newer releases; callers should reject anything longer.
BCRYPT_MAX_BYTES = 72


def hash_password(pw: str) -> str:
    """Return a salted bcrypt hash of ``pw`` as a UTF-8 string."""
    digest = bcrypt.hashpw(pw.encode("utf-8"), bcrypt.gensalt())
    return digest.decode("utf-8")


def verify_password(pw: str, hashed: str) -> bool:
    """Return ``True`` only when ``pw`` matches ``hashed``; never raises."""
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(pw.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(sub: str) -> str:
    """Create a signed HS256 access token for subject ``sub`` (the user id)."""
    now = datetime.now(timezone.utc)
    payload = {"sub": sub, "iat": now, "exp": now + TOKEN_TTL}
    return jwt.encode(payload, get_settings().server_secret, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """Decode/verify ``token``; raises ``jwt.PyJWTError`` on any failure."""
    return jwt.decode(token, get_settings().server_secret, algorithms=[ALGORITHM])


def _fernet() -> Fernet:
    """Return a Fernet instance keyed deterministically from ``server_secret``."""
    digest = hashlib.sha256(get_settings().server_secret.encode("utf-8")).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_str(s: str) -> str:
    """Encrypt ``s`` with Fernet and return the URL-safe token as text."""
    return _fernet().encrypt(s.encode("utf-8")).decode("utf-8")


def decrypt_str(t: str) -> str:
    """Decrypt a token produced by :func:`encrypt_str` back to plaintext."""
    return _fernet().decrypt(t.encode("utf-8")).decode("utf-8")
