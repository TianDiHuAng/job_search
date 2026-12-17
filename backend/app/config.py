"""Application configuration loaded from the environment via pydantic-settings."""

from __future__ import annotations

import secrets
import warnings
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _is_placeholder_secret(value: str) -> bool:
    """Return ``True`` when ``value`` is empty or an obvious template value.

    ``.env.example`` ships ``SERVER_SECRET`` blank, but users also sometimes
    copy a documented placeholder verbatim. Treating those as "unset" makes the
    app generate an ephemeral secret and warn, instead of silently signing JWTs
    and print tokens with a publicly known value.
    """
    candidate = value.strip()
    if not candidate:
        return True
    lowered = candidate.lower()
    if lowered in {"change-me", "changeme", "your-secret-here", "secret"}:
        return True
    if lowered.startswith("change-me") or lowered.startswith("changeme"):
        return True
    return False


class Settings(BaseSettings):
    """Runtime configuration for the JobPilot backend.

    Values are read from environment variables (case-insensitive) and, when
    present, a local ``.env`` file. Never log ``server_secret`` or API keys.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str = "sqlite:///./data/app.db"
    server_secret: str = ""
    web_base_url: str = "http://localhost:5173"
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"

    @model_validator(mode="after")
    def _apply_dev_server_secret(self) -> "Settings":
        # Development-only fallback: generate an ephemeral secret when the value
        # is missing *or* still a known placeholder, keeping local boots working
        # while making the misconfiguration loud.
        if _is_placeholder_secret(self.server_secret):
            warnings.warn(
                "SERVER_SECRET is missing or still a placeholder; generated an "
                "ephemeral development secret. Set SERVER_SECRET to a long "
                "random value in production.",
                RuntimeWarning,
                stacklevel=2,
            )
            self.server_secret = secrets.token_urlsafe(32)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings (constructed once per process)."""
    return Settings()
