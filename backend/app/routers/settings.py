"""Per-user LLM settings: encrypted storage, masking and connectivity self-check."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.deps import get_current_user
from app.llm.client import check_connectivity
from app.models import Setting, User
from app.security import decrypt_str, encrypt_str

router = APIRouter(prefix="/api/settings", tags=["settings"])


class LlmConfigIn(BaseModel):
    """Payload for ``PUT /api/settings/llm``; ``api_key`` may be omitted to keep it."""

    base_url: str
    model: str
    api_key: str | None = None


class LlmConfigOut(BaseModel):
    """Public LLM config; the API key is only ever returned masked."""

    base_url: str
    model: str
    api_key_masked: str
    has_key: bool


class LlmCheckIn(BaseModel):
    """Optional overrides for the connectivity probe (fall back to stored values)."""

    base_url: str | None = None
    model: str | None = None
    api_key: str | None = None


class LlmCheckOut(BaseModel):
    """Result of a connectivity probe."""

    ok: bool
    message: str


def _mask_key(key: str) -> str:
    """Return a display-safe mask (e.g. ``sk-***abcd``) without the raw secret."""
    if not key:
        return ""
    if len(key) <= 8:
        return "***"
    return f"{key[:3]}***{key[-4:]}"


def _load_config(row: Setting | None) -> dict[str, Any]:
    """Decrypt a stored row into a config dict (empty on missing/corrupt data)."""
    if row is None:
        return {}
    try:
        data = json.loads(decrypt_str(row.llm_config_enc))
    except Exception:  # noqa: BLE001 - corrupt/rotated ciphertext must not 500
        return {}
    return data if isinstance(data, dict) else {}


def _get_row(session: Session, user: User) -> Setting | None:
    return session.exec(select(Setting).where(Setting.user_id == user.id)).first()


@router.get("/llm", response_model=LlmConfigOut)
def get_llm_config(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> LlmConfigOut:
    """Return the caller's LLM config with the API key masked."""
    row = _get_row(session, current_user)
    settings = get_settings()
    if row is None:
        base_url = settings.llm_base_url
        model = settings.llm_model
        api_key = settings.llm_api_key
    else:
        config = _load_config(row)
        base_url = config.get("base_url") or settings.llm_base_url
        model = config.get("model") or settings.llm_model
        api_key = config.get("api_key", "")
    return LlmConfigOut(
        base_url=base_url,
        model=model,
        api_key_masked=_mask_key(api_key),
        has_key=bool(api_key),
    )


@router.put("/llm", response_model=LlmConfigOut)
def put_llm_config(
    payload: LlmConfigIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> LlmConfigOut:
    """Upsert the caller's LLM config, storing the key Fernet-encrypted."""
    row = _get_row(session, current_user)
    existing = _load_config(row)
    # Omitted (None) keeps the stored key; an explicit "" clears it.
    api_key = existing.get("api_key", "") if payload.api_key is None else payload.api_key

    config = {"base_url": payload.base_url, "model": payload.model, "api_key": api_key}
    encrypted = encrypt_str(json.dumps(config, ensure_ascii=False))
    if row is None:
        row = Setting(user_id=current_user.id, llm_config_enc=encrypted)
    else:
        row.llm_config_enc = encrypted
    session.add(row)
    session.commit()

    return LlmConfigOut(
        base_url=payload.base_url,
        model=payload.model,
        api_key_masked=_mask_key(api_key),
        has_key=bool(api_key),
    )


@router.post("/llm/check", response_model=LlmCheckOut)
async def check_llm(
    payload: LlmCheckIn,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> LlmCheckOut:
    """Probe the given (or stored) LLM endpoint, bounded to ~10 seconds."""
    row = _get_row(session, current_user)
    config = _load_config(row)
    settings = get_settings()

    base_url = payload.base_url or config.get("base_url") or settings.llm_base_url
    model = payload.model or config.get("model") or settings.llm_model
    if payload.api_key is None:
        api_key = config.get("api_key") or settings.llm_api_key
    else:
        api_key = payload.api_key

    ok, message = await check_connectivity(base_url, api_key, model)
    return LlmCheckOut(ok=ok, message=message)
