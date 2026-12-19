"""Safe browser-service health and HTTP-shaped response helpers."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException

from .browser import BrowserSessionProvider
from .types import LoginFlow, LoginState



def create_app(provider: BrowserSessionProvider | None = None) -> FastAPI:
    browser_provider = provider if provider is not None else BrowserSessionProvider()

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

    @service_app.get("/live")
    async def liveness() -> dict[str, str]:
        return {"status": "alive"}

    @service_app.get("/health")
    async def readiness() -> dict[str, str]:
        if not await service_app.state.browser_provider.check_readiness():
            raise HTTPException(status_code=503, detail="Browser service is not ready.")
        return {"status": "ready"}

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
