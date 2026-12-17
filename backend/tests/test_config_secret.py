"""Persistence contract for the auto-generated development SERVER_SECRET.

A throwaway per-process secret would silently make every stored (Fernet
encrypted) LLM key undecryptable after a restart. These tests pin the fix: the
generated secret is written once under the data directory and reused.
"""

from __future__ import annotations

import os

import pytest

from app.config import Settings, get_settings


def _isolate(tmp_path, monkeypatch):
    """Drop any configured secret and point the data dir at ``tmp_path``."""
    monkeypatch.delenv("SERVER_SECRET", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    get_settings.cache_clear()


def test_auto_generated_secret_is_persisted_and_reused(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    secret_path = tmp_path / ".server_secret"

    # First boot (empty data dir) generates + persists the secret and warns once.
    with pytest.warns(RuntimeWarning):
        first = Settings(_env_file=None)
    assert not _is_placeholder(first.server_secret)
    assert secret_path.exists()
    assert secret_path.read_text(encoding="utf-8").strip() == first.server_secret
    if os.name == "posix":  # the 0600 mode is only meaningful on POSIX
        assert (secret_path.stat().st_mode & 0o777) == 0o600

    # A later start (simulated by clearing the lru_cache and re-reading the
    # persisted file) must return exactly the same secret, not a fresh one.
    get_settings.cache_clear()
    second = Settings(_env_file=None)
    assert second.server_secret == first.server_secret


def test_auto_generated_secret_fails_fast_when_data_dir_unwritable(
    tmp_path, monkeypatch
):
    _isolate(tmp_path, monkeypatch)
    # A regular file where the data directory should be makes persisting the
    # secret impossible; the app must refuse to boot rather than run ephemeral.
    blocker = tmp_path / "not_a_directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("DATA_DIR", str(blocker))

    with pytest.raises(RuntimeError):
        Settings(_env_file=None)


def _is_placeholder(value: str) -> bool:
    from app.config import _is_placeholder_secret

    return _is_placeholder_secret(value)
