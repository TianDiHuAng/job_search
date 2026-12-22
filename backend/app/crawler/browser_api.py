"""Browser readiness and authenticated, data-minimal worker RPC."""

from __future__ import annotations

import hmac
import os
import re
import secrets
from contextlib import asynccontextmanager
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session, select

from app.models import SiteSession

from .browser import BrowserSessionProvider
from .browser_remote import _safe_url
from .sites import SITE_REGISTRY, allowed_hosts
from .types import LoginFlow, LoginState

_SITE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_MAX_ELEMENTS = 100
_MAX_TEXT = 12000


class _OpenRequest(BaseModel):
    user_id: int = Field(gt=0)
    site: str = Field(min_length=1, max_length=128)


class _SelectorRequest(BaseModel):
    selector: str = Field(min_length=1, max_length=500)


class _GotoRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


class _WaitForRequest(BaseModel):
    selector: str = Field(min_length=1, max_length=200)
    timeout_ms: int = Field(default=15000)

    @field_validator("timeout_ms")
    @classmethod
    def _clamp_timeout(cls, value: int) -> int:
        return max(1000, min(30000, value))


class _ReadRequest(_SelectorRequest):
    element_id: str | None = Field(default=None, max_length=64)


class _AttributeRequest(_ReadRequest):
    name: str = Field(min_length=1, max_length=80)


class _LoginBeginRequest(BaseModel):
    user_id: int = Field(gt=0)
    site: str = Field(min_length=1, max_length=128)


class _LoginPollRequest(BaseModel):
    user_id: int = Field(gt=0)
    flow_id: str = Field(min_length=1, max_length=128)


async def _default_login_checker(context: Any, site: str) -> bool:
    """Report READY only when the headed page shows the selected site's marker.

    The human completes the login manually over VNC; this never solves or
    bypasses a CAPTCHA. The checker is site-aware: it reads the per-site auth
    markers and login path from ``SITE_REGISTRY`` so Liepin/Shixiseng sessions
    can reach READY too. Missing or inconclusive markers stay ``NEEDS_LOGIN``;
    a read failure is propagated so the provider reports a fixed ERROR state
    rather than silently treating the session as logged out.
    """
    meta = SITE_REGISTRY.get(site)
    if meta is None:
        return False
    pages = getattr(context, "pages", [])
    page = pages[0] if pages else None
    if page is None:
        return False
    url = str(getattr(page, "url", "") or "")
    if meta.login_path and meta.login_path in url:
        return False
    for selector in meta.auth_markers:
        if await page.query_selector(selector) is not None:
            return True
    return False


class _RpcContext:
    def __init__(self, page: Any):
        self.page = page
        self.elements: dict[str, Any] = {}


def create_app(
    provider: BrowserSessionProvider | None = None,
    *,
    session_factory: Any | None = None,
    worker_token: str | None = None,
) -> FastAPI:
    browser_provider = (
        provider
        if provider is not None
        else BrowserSessionProvider(login_checker=_default_login_checker)
    )
    token = worker_token if worker_token is not None else os.getenv("BROWSER_WORKER_TOKEN", "")
    contexts: dict[str, _RpcContext] = {}

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        await browser_provider.close_readiness()

    service_app = FastAPI(
        title="JobPilot Browser Service",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    service_app.state.browser_provider = browser_provider
    service_app.state.rpc_contexts = contexts

    def authorize(request: Request) -> None:
        if not token:
            raise HTTPException(status_code=503, detail="Browser worker RPC is not configured.")
        header = request.headers.get("authorization", "")
        supplied = header[7:] if header.lower().startswith("bearer ") else ""
        if not supplied or not hmac.compare_digest(supplied, token):
            raise HTTPException(status_code=401, detail="Unauthorized.")

    def get_session_factory():
        if session_factory is not None:
            return session_factory
        from app.db import SessionLocal
        return SessionLocal

    def rpc_context(context_id: str, request: Request) -> _RpcContext:
        authorize(request)
        result = contexts.get(context_id)
        if result is None:
            raise HTTPException(status_code=404, detail="Browser context unavailable.")
        return result

    def require_known_site(site: str) -> str:
        """Validate a site against registry membership (not just the shape regex)."""
        if not _SITE.fullmatch(site) or site not in SITE_REGISTRY:
            raise HTTPException(status_code=400, detail="Invalid site.")
        return site

    @service_app.get("/live")
    async def liveness() -> dict[str, str]:
        return {"status": "alive"}

    @service_app.get("/health")
    async def readiness() -> dict[str, str]:
        if not await service_app.state.browser_provider.check_readiness():
            raise HTTPException(status_code=503, detail="Browser service is not ready.")
        return {"status": "ready"}

    @service_app.post("/internal/login/begin")
    async def begin_login(body: _LoginBeginRequest, request: Request) -> dict[str, Any]:
        """Start a human-in-the-loop login flow; return an opaque flow id + state.

        Cookies/storage never cross this boundary. Only the trusted API calls
        this authenticated server-to-server endpoint.
        """
        authorize(request)
        require_known_site(body.site)
        try:
            flow = await browser_provider.begin_login(str(body.user_id), body.site)
        except Exception:
            raise HTTPException(status_code=503, detail="Browser session unavailable.") from None
        return {"flow_id": flow.flow_id, "state": flow.state.value, "site": body.site}

    @service_app.post("/internal/login/poll")
    async def poll_login(body: _LoginPollRequest, request: Request) -> dict[str, Any]:
        """Poll a login flow's state; return the opaque storage ref only when ready.

        The storage ref is exposed solely over this authenticated server-to-server
        channel, never to an end user.
        """
        authorize(request)
        try:
            flow = await browser_provider.get_login_flow(str(body.user_id), body.flow_id)
        except Exception:
            raise HTTPException(status_code=404, detail="Login flow not found.") from None
        payload: dict[str, Any] = {
            "flow_id": flow.flow_id,
            "state": flow.state.value,
            "site": flow.site,
            "message": (
                "Browser session could not be checked safely."
                if flow.state is LoginState.ERROR
                else None
            ),
        }
        if flow.state is LoginState.READY:
            try:
                payload["storage_ref"] = browser_provider.storage_ref_for_flow(
                    str(body.user_id), body.flow_id
                )
            except Exception:
                raise HTTPException(
                    status_code=503, detail="Browser session unavailable."
                ) from None
        return payload

    @service_app.post("/internal/contexts")
    async def open_context(body: _OpenRequest, request: Request) -> dict[str, str]:
        authorize(request)
        require_known_site(body.site)
        factory = get_session_factory()
        try:
            with factory() as db:
                site_session = db.exec(
                    select(SiteSession).where(
                        SiteSession.user_id == body.user_id,
                        SiteSession.site == body.site,
                        SiteSession.status == "ready",
                    )
                ).first()
                if site_session is None or not site_session.storage_ref:
                    raise HTTPException(status_code=404, detail="Site session unavailable.")
                storage_ref = site_session.storage_ref
            browser_context = await browser_provider.get_context(
                str(body.user_id), body.site, storage_ref
            )
            pages = getattr(browser_context, "pages", [])
            page = pages[0] if pages else await browser_context.new_page()
            context_id = secrets.token_urlsafe(24)
            contexts[context_id] = _RpcContext(page)
            return {"context_id": context_id, "current_url": _safe_url(str(getattr(page, "url", "")))}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=503, detail="Browser session unavailable.") from None

    @service_app.post("/internal/contexts/{context_id}/goto")
    async def goto(context_id: str, body: _GotoRequest, request: Request) -> dict[str, str]:
        context = rpc_context(context_id, request)
        try:
            parsed = urlsplit(body.url)
            if parsed.scheme != "https" or parsed.hostname not in allowed_hosts():
                raise HTTPException(status_code=400, detail="Navigation target is not allowed.")
            await context.page.goto(body.url, wait_until="domcontentloaded", timeout=20000)
            return {"current_url": _safe_url(str(getattr(context.page, "url", "")))}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=502, detail="Browser navigation failed.") from None

    @service_app.post("/internal/contexts/{context_id}/query-all")
    async def query_all(context_id: str, body: _SelectorRequest, request: Request) -> dict[str, list[str]]:
        context = rpc_context(context_id, request)
        try:
            elements = await context.page.query_selector_all(body.selector)
            if len(elements) > _MAX_ELEMENTS:
                raise HTTPException(status_code=413, detail="Page result limit exceeded.")
            context.elements.clear()
            ids = []
            for element in elements:
                element_id = secrets.token_urlsafe(12)
                context.elements[element_id] = element
                ids.append(element_id)
            return {"elements": ids}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=502, detail="Page query failed.") from None

    @service_app.post("/internal/contexts/{context_id}/wait-for")
    async def wait_for(context_id: str, body: _WaitForRequest, request: Request) -> dict[str, bool]:
        context = rpc_context(context_id, request)
        try:
            await context.page.wait_for_selector(
                body.selector, timeout=body.timeout_ms, state="attached"
            )
            return {"found": True}
        except Exception:
            # A timeout (or any selector wait failure) is reported as "not found".
            # Never surface the raw page, selector or page error to the worker.
            return {"found": False}

    async def resolve_element(context: _RpcContext, selector: str, element_id: str | None):
        if element_id:
            parent = context.elements.get(element_id)
            if parent is None:
                raise HTTPException(status_code=400, detail="Invalid page element.")
            return await parent.query_selector(selector)
        return await context.page.query_selector(selector)

    @service_app.post("/internal/contexts/{context_id}/text")
    async def text(context_id: str, body: _ReadRequest, request: Request) -> dict[str, str | None]:
        context = rpc_context(context_id, request)
        try:
            element = await resolve_element(context, body.selector, body.element_id)
            value = await element.inner_text() if element is not None else None
            return {"text": str(value)[:_MAX_TEXT] if value is not None else None}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=502, detail="Page read failed.") from None

    @service_app.post("/internal/contexts/{context_id}/attribute")
    async def attribute(context_id: str, body: _AttributeRequest, request: Request) -> dict[str, str | None]:
        context = rpc_context(context_id, request)
        if body.name.lower() != "href":
            raise HTTPException(status_code=400, detail="Attribute is not allowed.")
        try:
            element = await resolve_element(context, body.selector, body.element_id)
            value = await element.get_attribute(body.name) if element is not None else None
            return {"value": str(value)[:2048] if value is not None else None}
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=502, detail="Page read failed.") from None

    @service_app.delete("/internal/contexts/{context_id}")
    async def close_context(context_id: str, request: Request) -> dict[str, str]:
        rpc_context(context_id, request)
        contexts.pop(context_id, None)
        return {"status": "closed"}

    return service_app


app = create_app()


def login_flow_payload(flow: LoginFlow) -> dict[str, Any]:
    """Select the only fields allowed to cross an HTTP-like response boundary."""
    return {
        "flow_id": flow.flow_id,
        "state": flow.state.value,
        "message": (
            "Browser session could not be checked safely."
            if flow.state is LoginState.ERROR
            else None
        ),
    }


def main() -> None:
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
