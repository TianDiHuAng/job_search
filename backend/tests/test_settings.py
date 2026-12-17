"""LLM settings contract tests: encrypted key storage, masking, connectivity check."""

import time


def test_llm_config_masks_key(client, auth_headers):
    put = client.put(
        "/api/settings/llm",
        json={
            "base_url": "https://api.deepseek.com",
            "model": "deepseek-chat",
            "api_key": "sk-abcdefgh",
        },
        headers=auth_headers,
    )
    assert put.status_code == 200
    put_body = put.json()
    assert put_body["has_key"] is True
    assert "abcdefgh" not in put_body["api_key_masked"]

    r = client.get("/api/settings/llm", headers=auth_headers).json()
    assert r["has_key"] is True
    assert "abcdefgh" not in r["api_key_masked"]
    assert r["base_url"] == "https://api.deepseek.com"
    assert r["model"] == "deepseek-chat"


def test_llm_check_unreachable_is_fast_failure(client, auth_headers):
    started = time.monotonic()
    r = client.post(
        "/api/settings/llm/check",
        json={"base_url": "http://127.0.0.1:9/v1", "api_key": "x", "model": "m"},
        headers=auth_headers,
    )
    elapsed = time.monotonic() - started
    assert r.status_code == 200
    assert r.json()["ok"] is False
    assert elapsed < 10.0
