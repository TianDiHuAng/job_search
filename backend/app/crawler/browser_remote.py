"""Worker client for the authenticated browser-service context RPC."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from .browser import BrowserProviderError
from .types import LoginFlow, LoginState


@dataclass
class _RemoteElement:
    element_id: str


@dataclass
class _RemoteContext:
    provider: "BrowserServiceSessionProvider"
    context_id: str
    current_url: str = ""
    _owned_elements: set[str] = field(default_factory=set)

    async def goto(self, url: str) -> None:
        result = await self.provider._request(
            "POST", f"/internal/contexts/{self.context_id}/goto", json={"url": url}
        )
        self.current_url = result.get("current_url", "")

    async def wait_for(self, selector: str, timeout_ms: int = 15000) -> bool:
        result = await self.provider._request(
            "POST",
            f"/internal/contexts/{self.context_id}/wait-for",
            json={"selector": selector, "timeout_ms": timeout_ms},
        )
        return bool(result.get("found"))

    async def query_all(self, selector: str) -> list[_RemoteElement]:
        result = await self.provider._request(
            "POST", f"/internal/contexts/{self.context_id}/query-all", json={"selector": selector}
        )
        self._owned_elements = set(result.get("elements", []))
        return [_RemoteElement(item) for item in result.get("elements", [])]

    async def text(self, selector: str, within: Any = None) -> str | None:
        result = await self.provider._request(
            "POST",
            f"/internal/contexts/{self.context_id}/text",
            json={"selector": selector, "element_id": _element_id(within)},
        )
        return result.get("text")

    async def attribute(self, selector: str, name: str, within: Any = None) -> str | None:
        result = await self.provider._request(
            "POST",
            f"/internal/contexts/{self.context_id}/attribute",
            json={"selector": selector, "name": name, "element_id": _element_id(within)},
        )
        return result.get("value")


def _element_id(value: Any) -> str | None:
    return value.element_id if isinstance(value, _RemoteElement) else None


class BrowserServiceSessionProvider:
    """Expose only browser actions; storage state remains inside browser service."""

    def __init__(
        self,
        base_url: str | None = None,
        worker_token: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("BROWSER_SERVICE_URL", "http://browser:8765")).rstrip("/")
        self.worker_token = worker_token or os.getenv("BROWSER_WORKER_TOKEN", "")
        if not self.worker_token:
            raise BrowserProviderError("Browser service is not configured.")
        self._client = client or httpx.AsyncClient(base_url=self.base_url, timeout=30.0)
        self._owns_client = client is None

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        headers = dict(kwargs.pop("headers", {}))
        headers["Authorization"] = f"Bearer {self.worker_token}"
        try:
            response = await self._client.request(method, path, headers=headers, **kwargs)
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict):
                raise BrowserProviderError()
            return data
        except BrowserProviderError:
            raise
        except Exception:
            raise BrowserProviderError() from None

    async def get_context(self, user_id: str, site: str, _storage_ref: str) -> _RemoteContext:
        data = await self._request(
            "POST", "/internal/contexts", json={"user_id": int(user_id), "site": site}
        )
        context_id = data.get("context_id")
        if not isinstance(context_id, str) or not context_id:
            raise BrowserProviderError()
        return _RemoteContext(self, context_id, data.get("current_url", ""))

    async def close_context(self, context: _RemoteContext) -> None:
        await self._request("DELETE", f"/internal/contexts/{context.context_id}")

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()


def _login_state(value: object) -> LoginState:
    try:
        return LoginState(value)
    except (TypeError, ValueError):
        # An unknown state is never "ready"; fail safe.
        return LoginState.ERROR


class BrowserServiceLoginProvider(BrowserServiceSessionProvider):
    """Browser-service-backed human-in-the-loop login provider for the API.

    Implements the exact interface the crawler router calls
    (``begin_login`` / ``get_login_flow`` / ``storage_ref_for_flow``) by
    delegating to the browser service's authenticated internal login RPCs. The
    API container has no headed display or browser profile, so the login flow is
    served by the browser service instead of a local ``BrowserSessionProvider``.

    The opaque ``storage_ref`` crosses only the authenticated server-to-server
    channel: the returned :class:`LoginFlow` never carries it, and it is surfaced
    solely via the dedicated :meth:`storage_ref_for_flow` accessor that the
    router calls when persisting a ready session.
    """

    def __init__(
        self,
        base_url: str | None = None,
        worker_token: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(base_url, worker_token, client=client)
        self._storage_refs: dict[tuple[str, str], str] = {}

    @staticmethod
    def _user_id(user_id: Any) -> int:
        try:
            return int(user_id)
        except (TypeError, ValueError):
            raise BrowserProviderError() from None

    async def begin_login(self, user_id: str, site: str) -> LoginFlow:
        data = await self._request(
            "POST",
            "/internal/login/begin",
            json={"user_id": self._user_id(user_id), "site": site},
        )
        flow_id = data.get("flow_id")
        if not isinstance(flow_id, str) or not flow_id:
            raise BrowserProviderError()
        return LoginFlow(flow_id=flow_id, state=_login_state(data.get("state")), site=site)

    async def get_login_flow(self, user_id: str, flow_id: str) -> LoginFlow:
        data = await self._request(
            "POST",
            "/internal/login/poll",
            json={"user_id": self._user_id(user_id), "flow_id": flow_id},
        )
        state = _login_state(data.get("state"))
        raw_site = data.get("site")
        site = raw_site if isinstance(raw_site, str) else None
        key = (str(user_id), flow_id)
        if state is LoginState.READY:
            storage_ref = data.get("storage_ref")
            if isinstance(storage_ref, str) and storage_ref:
                self._storage_refs[key] = storage_ref
        else:
            # Never keep a stale reference for a flow that is no longer ready.
            self._storage_refs.pop(key, None)
        return LoginFlow(flow_id=flow_id, state=state, site=site)

    def storage_ref_for_flow(self, user_id: str, flow_id: str) -> str:
        storage_ref = self._storage_refs.get((str(user_id), flow_id))
        if not storage_ref:
            raise BrowserProviderError()
        return storage_ref


def _safe_url(value: str) -> str:
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return ""
        host = parsed.hostname.lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        authority = host + (f":{parsed.port}" if parsed.port is not None else "")
        return urlunsplit((parsed.scheme.lower(), authority, parsed.path, "", ""))
    except (TypeError, ValueError):
        return ""
