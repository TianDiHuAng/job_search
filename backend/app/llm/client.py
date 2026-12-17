"""Async connectivity probe for OpenAI-compatible LLM endpoints."""

from __future__ import annotations

import asyncio

import httpx


async def check_connectivity(
    base_url: str,
    api_key: str,
    model: str,
    timeout: float = 10.0,
) -> tuple[bool, str]:
    """Probe ``base_url`` and report whether the LLM endpoint is reachable.

    Tries ``GET {base_url}/models`` first; on a non-2xx response or any transport
    error it falls back to one minimal chat-completion request. The whole probe
    runs under ``asyncio.wait_for`` so an unreachable or hanging endpoint can
    never block longer than ``timeout`` seconds. Any failure is reported as
    ``(False, reason)`` and never raised.
    """
    try:
        return await asyncio.wait_for(
            _probe(base_url, api_key, model, timeout), timeout=timeout
        )
    except (asyncio.TimeoutError, TimeoutError):
        return False, "连接超时"


async def _probe(
    base_url: str,
    api_key: str,
    model: str,
    timeout: float,
) -> tuple[bool, str]:
    base = base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.get(f"{base}/models", headers=headers)
        except httpx.TimeoutException:
            return False, "连接超时"
        except Exception as exc:  # noqa: BLE001 - any transport error must not escape
            fallback_reason = f"GET /models 失败：{type(exc).__name__}"
        else:
            if response.is_success:
                return True, "连接成功"
            fallback_reason = f"GET /models 返回 HTTP {response.status_code}"

        try:
            response = await client.post(
                f"{base}/chat/completions",
                headers={**headers, "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 1,
                },
            )
        except httpx.TimeoutException:
            return False, "连接超时"
        except Exception as exc:  # noqa: BLE001 - any transport error must not escape
            return False, f"{fallback_reason}；chat/completions 失败：{type(exc).__name__}"

        if response.is_success:
            return True, "连接成功"
        return False, f"{fallback_reason}；chat/completions 返回 HTTP {response.status_code}"
