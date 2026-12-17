"""Pydantic request/response models for the public API."""

from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterIn(BaseModel):
    """Payload for ``POST /api/auth/register``."""

    email: EmailStr = Field(max_length=320)
    # bcrypt caps usable input at 72 bytes; reject longer values up front.
    password: str = Field(min_length=1, max_length=72)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        """Trim surrounding whitespace and lower-case before validation."""
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("password")
    @classmethod
    def _within_bcrypt_byte_limit(cls, value: str) -> str:
        # ``max_length`` counts characters; bcrypt's limit is bytes, so a
        # multibyte password could still overflow and make bcrypt raise.
        if len(value.encode("utf-8")) > 72:
            raise ValueError("password must be at most 72 bytes when UTF-8 encoded")
        return value


class LoginIn(BaseModel):
    """Payload for ``POST /api/auth/login``."""

    email: EmailStr
    password: str

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        """Trim surrounding whitespace and lower-case before validation."""
        if isinstance(value, str):
            return value.strip().lower()
        return value


class TokenOut(BaseModel):
    """Response for a successful login."""

    access_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    """Public representation of a user (never exposes the password hash)."""

    id: int
    email: str
    role: str
