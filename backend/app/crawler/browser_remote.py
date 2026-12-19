"""Worker client for the authenticated browser-service context RPC."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx

from .browser import BrowserProviderError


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
