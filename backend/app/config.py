"""Application configuration loaded from the environment via pydantic-settings."""

from __future__ import annotations

import secrets
import warnings
from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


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
        # Development-only fallback: generate an ephemeral secret when unset.
        # This keeps local boots working while making the misconfiguration loud.
        if not self.server_secret:
            warnings.warn(
                "SERVER_SECRET is not set; generated an ephemeral development "
                "secret. Set SERVER_SECRET in production.",
                RuntimeWarning,
                stacklevel=2,
            )
            self.server_secret = secrets.token_urlsafe(32)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings (constructed once per process)."""
    return Settings()
