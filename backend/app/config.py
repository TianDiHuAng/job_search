"""Application configuration loaded from the environment via pydantic-settings."""

from __future__ import annotations

import os
import secrets
import warnings
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Name of the persisted development-secret file inside the data directory.
_SECRET_FILENAME = ".server_secret"


def _is_placeholder_secret(value: str) -> bool:
    """Return ``True`` when ``value`` is empty or an obvious template value.

    ``.env.example`` ships ``SERVER_SECRET`` blank, but users also sometimes
    copy a documented placeholder verbatim. Treating those as "unset" makes the
    app generate (and persist) a real secret and warn, instead of silently
    signing JWTs and print tokens with a publicly known value.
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


def _secret_path(data_dir: str) -> Path:
    """Return the path of the persisted secret file under ``data_dir``."""
    return Path(data_dir).expanduser() / _SECRET_FILENAME


def _read_persisted_secret(path: Path) -> str | None:
    """Read an existing secret, or ``None`` when the file is absent/empty.

    Any other read error (e.g. permission denied, or the path's parent is not a
    directory) is re-raised as a clear :class:`RuntimeError` so startup fails
    fast instead of silently falling back to an ephemeral key.
    """
    try:
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise RuntimeError(
            f"Could not read the persisted SERVER_SECRET from {path}: {exc}. "
            "Set SERVER_SECRET explicitly or make the data directory readable."
        ) from exc
    return text or None


def _persist_secret(path: Path) -> str:
    """Generate a secret, persist it with ``0600`` permissions, and return it.

    Raises :class:`RuntimeError` when the location is not writable so the app
    never runs with a throwaway secret that would invalidate stored ciphertexts
    on the next restart.
    """
    secret = secrets.token_urlsafe(32)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Create the file with 0600 from the first byte: the secret is never
        # world-readable, even between creation and a later chmod.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, secret.encode("utf-8"))
        finally:
            os.close(fd)
        try:
            os.chmod(path, 0o600)
        except OSError:
            # Best effort: on platforms/filesystems that do not model POSIX
            # modes this is a no-op, not a reason to refuse to boot.
            pass
    except OSError as exc:
        raise RuntimeError(
            f"Could not persist an auto-generated SERVER_SECRET to {path}: {exc}. "
            "Set the SERVER_SECRET environment variable explicitly, or make the "
            "data directory writable, then restart."
        ) from exc
    return secret


def _load_or_create_secret(data_dir: str) -> str:
    """Return the persisted development secret, creating it once if missing."""
    path = _secret_path(data_dir)
    existing = _read_persisted_secret(path)
    if existing is not None:
        # Reused across restarts: no warning, the secret is stable.
        return existing

    secret = _persist_secret(path)
    warnings.warn(
        "SERVER_SECRET is missing or still a placeholder; generated a "
        f"development secret and persisted it to {path} (mode 0600). It will be "
        "reused on future starts. Set SERVER_SECRET to a long random value in "
        "production.",
        RuntimeWarning,
        stacklevel=3,
    )
    return secret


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
    # Directory for runtime state that must survive restarts (SQLite DB,
    # the auto-generated development secret, ...).
    data_dir: str = "./data"
    server_secret: str = ""
    web_base_url: str = "http://localhost:5173"
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"

    @model_validator(mode="after")
    def _apply_dev_server_secret(self) -> "Settings":
        # Development-only fallback: when the value is missing *or* still a known
        # placeholder, load a secret persisted under the data directory (or
        # generate one on first run), keeping local boots working while making
        # the misconfiguration loud. This must NOT be ephemeral: a fresh secret
        # every process would make previously encrypted LLM keys undecryptable.
        if _is_placeholder_secret(self.server_secret):
            self.server_secret = _load_or_create_secret(self.data_dir)
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the cached application settings (constructed once per process)."""
    return Settings()
