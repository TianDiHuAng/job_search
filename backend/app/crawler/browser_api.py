"""Safe browser-service health and HTTP-shaped response helpers."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

from .types import LoginFlow, LoginState

app = FastAPI(title="JobPilot Browser Service", docs_url=None, redoc_url=None)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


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
