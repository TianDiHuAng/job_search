"""Short-lived, single-purpose tokens that authorise one PDF print render.

Exporting a PDF works by having the server open a browser page at
``{web_base_url}/print/resume/{id}?token=...``. That page is **public** (the
browser has no user session), so the URL must carry its own authorisation: a
signed JWT that says "this resume may be rendered once, for the next minute".

The token is deliberately *not* an access token. It is signed with the shared
``server_secret`` (HS256), carries ``scope="print"`` so it can never be replayed
as a Bearer credential, and expires quickly (default 60 s). ``verify_print_token``
returns the resume id embedded as ``rid`` and raises on any problem.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings

ALGORITHM = "HS256"
PRINT_SCOPE = "print"
DEFAULT_TTL_SECONDS = 60


class PrintTokenError(Exception):
    """Raised when a print token is missing, malformed, expired or wrong-scope."""


def create_print_token(resume_id: int, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> str:
    """Return a signed, short-lived token authorising ``resume_id`` for printing."""
    now = datetime.now(timezone.utc)
    payload = {
        "rid": resume_id,
        "scope": PRINT_SCOPE,
        "exp": now + timedelta(seconds=ttl_seconds),
    }
    return jwt.encode(payload, get_settings().server_secret, algorithm=ALGORITHM)


def verify_print_token(token: str) -> int:
    """Verify ``token`` and return its resume id.

    Raises :class:`PrintTokenError` when the token is malformed, unsigned,
    tampered with, expired, or carries a scope other than ``print``.
    """
    try:
        payload = jwt.decode(
            token, get_settings().server_secret, algorithms=[ALGORITHM]
        )
    except jwt.PyJWTError as exc:
        raise PrintTokenError("Invalid or expired print token") from exc

    if payload.get("scope") != PRINT_SCOPE:
        raise PrintTokenError("Wrong token scope")

    resume_id = payload.get("rid")
    # ``bool`` is a subclass of ``int``; reject it so ``True`` never means id 1.
    if not isinstance(resume_id, int) or isinstance(resume_id, bool):
        raise PrintTokenError("Invalid print token subject")
    return resume_id
