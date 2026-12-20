"""Isolated, persistent browser sessions for human-in-the-loop login."""

from __future__ import annotations

import hmac
import inspect
import os
import re
import secrets
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from .sites import SITE_REGISTRY
from .types import LoginFlow, LoginState

_PROFILE_PART = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_STORAGE_REF_FILE = ".storage_ref"
# Derive the per-site login URL from the single source of truth so adding a
# registry site automatically makes ``begin_login`` navigate to its login page.
_LOGIN_URLS = {site_id: meta.login_url for site_id, meta in SITE_REGISTRY.items()}


class BrowserProviderError(Exception):
    """An error safe to pass through provider-facing API boundaries."""

    def __init__(self, message: str = "Browser session is unavailable.") -> None:
        super().__init__(message)


@dataclass
class _Flow:
    user_id: str
    site: str
    context: Any
    storage_ref: str
    state: LoginState = LoginState.NEEDS_LOGIN


class BrowserSessionProvider:
    """Manage persistent contexts under distinct user/site profile folders.

    ``launcher`` and ``login_checker`` are injectable so tests need neither a
    browser binary nor a display server. The login checker must verify a
    site-specific authenticated marker or session; absent or inconclusive
    checks remain ``NEEDS_LOGIN``. Production uses headed Playwright.
    """

    def __init__(
        self,
        profile_root: str | Path | None = None,
        *,
        launcher: Any | None = None,
        login_checker: Callable[[Any, str], bool | Any] | None = None,
    ) -> None:
        root = profile_root or os.getenv("BROWSER_PROFILE_ROOT", "./data/browser-profiles")
        self.profile_root = Path(root).expanduser().resolve()
        self.launcher = launcher
        self.login_checker = login_checker
        self._playwright = None
        self._contexts: dict[tuple[str, str], Any] = {}
        self._flows: dict[tuple[str, str], _Flow] = {}
        self._readiness_dir: tempfile.TemporaryDirectory[str] | None = None
        self._readiness_context: Any | None = None
        self._readiness_page: Any | None = None

    @staticmethod
    def _validate_part(value: str) -> str:
        if not isinstance(value, str) or not _PROFILE_PART.fullmatch(value):
            raise BrowserProviderError("Invalid browser profile identifier.")
        return value

    def _profile_path(self, user_id: str, site: str) -> Path:
        user = self._validate_part(user_id)
        site_name = self._validate_part(site)
        path = (self.profile_root / user / site_name).resolve()
        try:
            path.relative_to(self.profile_root)
        except ValueError:
            raise BrowserProviderError("Invalid browser profile identifier.") from None
        return path

    async def _get_launcher(self) -> Any:
        if self.launcher is None:
            try:
                from playwright.async_api import async_playwright

                self._playwright = await async_playwright().start()
                self.launcher = self._playwright.chromium
            except Exception:
                raise BrowserProviderError() from None
        return self.launcher

    async def _open_context(self, user_id: str, site: str) -> Any:
        key = (user_id, site)
        if key in self._contexts:
            return self._contexts[key]
        profile_path = self._profile_path(user_id, site)
        try:
            profile_path.mkdir(parents=True, exist_ok=True)
            try:
                profile_path.chmod(0o700)
            except OSError:
                pass
            launcher = await self._get_launcher()
            context = await launcher.launch_persistent_context(
                str(profile_path), headless=False
            )
        except BrowserProviderError:
            raise
        except Exception:
            raise BrowserProviderError() from None
        self._contexts[key] = context
        return context

    async def begin_login(self, user_id: str, site: str) -> LoginFlow:
        user = self._validate_part(user_id)
        site_name = self._validate_part(site)
        context = await self._open_context(user, site_name)
        storage_ref = secrets.token_urlsafe(32)
        ref_path = self._profile_path(user, site_name) / _STORAGE_REF_FILE
        try:
            ref_path.write_text(storage_ref, encoding="utf-8")
            try:
                ref_path.chmod(0o600)
            except OSError:
                pass
        except OSError:
            raise BrowserProviderError() from None
        flow_id = secrets.token_urlsafe(24)
        self._flows[(user, flow_id)] = _Flow(user, site_name, context, storage_ref)
        login_url = _LOGIN_URLS.get(site_name)
        if login_url:
            try:
                pages = getattr(context, "pages", [])
                page = pages[0] if pages else await context.new_page()
                await page.goto(login_url)
            except Exception:
                self._flows.pop((user, flow_id), None)
                raise BrowserProviderError() from None
        return LoginFlow(flow_id=flow_id, state=LoginState.NEEDS_LOGIN, site=site_name)

    async def get_login_flow(self, user_id: str, flow_id: str) -> LoginFlow:
        user = self._validate_part(user_id)
        flow = self._flows.get((user, flow_id))
        if flow is None:
            raise BrowserProviderError()
        try:
            result = (
                self.login_checker(flow.context, flow.site)
                if self.login_checker
                else False
            )
            if inspect.isawaitable(result):
                result = await result
            flow.state = LoginState.READY if result else LoginState.NEEDS_LOGIN
        except Exception:
            # A page/read failure is reported as a fixed ERROR state (the poll
            # endpoint returns a safe message); it is never treated as a
            # definitive logged-out result.
            flow.state = LoginState.ERROR
        return LoginFlow(flow_id=flow_id, state=flow.state, site=flow.site)

    async def check_readiness(self) -> bool:
        """Keep a private headed Chromium probe alive and verify it responds."""
        try:
            if self._readiness_page is None:
                self.profile_root.mkdir(parents=True, exist_ok=True)
                self._readiness_dir = tempfile.TemporaryDirectory(
                    prefix=".readiness-", dir=self.profile_root
                )
                launcher = await self._get_launcher()
                self._readiness_context = await launcher.launch_persistent_context(
                    self._readiness_dir.name, headless=False
                )
                pages = getattr(self._readiness_context, "pages", [])
                self._readiness_page = (
                    pages[0]
                    if pages
                    else await self._readiness_context.new_page()
                )
            await self._readiness_page.evaluate("() => 1")
            return True
        except Exception:
            await self.close_readiness()
            return False

    async def close_readiness(self) -> None:
        context, self._readiness_context = self._readiness_context, None
        self._readiness_page = None
        if context is not None:
            try:
                await context.close()
            except Exception:
                pass
        readiness_dir, self._readiness_dir = self._readiness_dir, None
        if readiness_dir is not None:
            readiness_dir.cleanup()

    async def get_context(self, user_id: str, site: str, storage_ref: str) -> Any:
        user = self._validate_part(user_id)
        site_name = self._validate_part(site)
        ref_path = self._profile_path(user, site_name) / _STORAGE_REF_FILE
        try:
            expected_ref = ref_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            raise BrowserProviderError() from None
        if not isinstance(storage_ref, str) or not hmac.compare_digest(
            expected_ref, storage_ref
        ):
            raise BrowserProviderError()
        return await self._open_context(user, site_name)

    def storage_ref_for_flow(self, user_id: str, flow_id: str) -> str:
        """Return the opaque reference to trusted internal persistence code only."""
        user = self._validate_part(user_id)
        flow = self._flows.get((user, flow_id))
        if flow is None or flow.state is not LoginState.READY:
            raise BrowserProviderError()
        return flow.storage_ref

    async def close(self, user_id: str, site: str) -> None:
        user = self._validate_part(user_id)
        site_name = self._validate_part(site)
        context = self._contexts.pop((user, site_name), None)
        for key, flow in tuple(self._flows.items()):
            if flow.user_id == user and flow.site == site_name:
                self._flows.pop(key, None)
        if context is not None:
            try:
                await context.close()
            except Exception:
                raise BrowserProviderError() from None
