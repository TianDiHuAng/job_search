"""Shared FastAPI dependencies."""

from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.db import get_session
from app.models import User
from app.security import decode_token

# auto_error=False so a missing/!Bearer header is turned into our own 401
# (instead of FastAPI's default 403) for a uniform auth contract.
_bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: Session = Depends(get_session),
) -> User:
    """Resolve the caller from a ``Authorization: Bearer <jwt>`` header.

    Any failure (missing header, wrong scheme, malformed/forged/expired token,
    non-integer ``sub``, or unknown user) yields HTTP 401.
    """
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized() from None

    try:
        payload = decode_token(credentials.credentials)
    except jwt.PyJWTError:
        raise _unauthorized() from None

    sub = payload.get("sub")
    try:
        user_id = int(sub)
    except (TypeError, ValueError):
        raise _unauthorized() from None

    user = session.get(User, user_id)
    if user is None:
        raise _unauthorized() from None
    return user
