"""Resolve the authenticated user's effective OpenAI-compatible LLM config."""

from __future__ import annotations

import json

from sqlmodel import Session, select

from app.config import get_settings
from app.models import Setting, User
from app.security import decrypt_str


def resolve_user_llm_config(session: Session, user: User) -> tuple[str, str, str]:
    """Return ``(base_url, api_key, model)`` with per-field instance fallback.

    Only the setting row belonging to ``user`` is queried. Missing, invalid, or
    undecryptable user data is treated as an empty override.
    """
    row = session.exec(select(Setting).where(Setting.user_id == user.id)).first()
    user_config: dict[str, object] = {}
    if row is not None:
        try:
            decoded = json.loads(decrypt_str(row.llm_config_enc))
            if isinstance(decoded, dict):
                user_config = decoded
        except Exception:  # noqa: BLE001 - corrupt/rotated ciphertext falls back safely
            user_config = {}

    defaults = get_settings()

    def choose(field: str, fallback: str) -> str:
        value = user_config.get(field)
        return value.strip() if isinstance(value, str) and value.strip() else fallback

    return (
        choose("base_url", defaults.llm_base_url),
        choose("api_key", defaults.llm_api_key),
        choose("model", defaults.llm_model),
    )
