"""Print-token and print-endpoint contract tests.

These tests never launch a browser: the export endpoint is exercised only on
paths that stop at authentication/ownership, and the public print-data endpoint
only verifies a token and returns JSON. Real PDF bytes are covered by the Task 11
integration smoke test (which needs Playwright's Chromium installed).
"""

from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.config import get_settings
from app.security import ALGORITHM
from app.security_print import create_print_token, verify_print_token


def test_print_token_roundtrip():
    tok = create_print_token(42, ttl_seconds=1)
    assert verify_print_token(tok) == 42


def test_print_token_expired_raises():
    tok = create_print_token(42, ttl_seconds=-1)
    with pytest.raises(Exception):
        verify_print_token(tok)


def test_print_token_wrong_scope_raises():
    now = datetime.now(timezone.utc)
    forged_scope = jwt.encode(
        {"rid": 42, "scope": "access", "exp": now + timedelta(seconds=60)},
        get_settings().server_secret,
        algorithm=ALGORITHM,
    )
    with pytest.raises(Exception):
        verify_print_token(forged_scope)


def test_print_token_tampered_raises():
    tok = create_print_token(42)
    with pytest.raises(Exception):
        verify_print_token(f"{tok}x")


def test_export_requires_auth_and_ownership(client, auth_headers, other_auth_headers):
    rid = client.post("/api/resumes", json={"name": "p"}, headers=auth_headers).json()["id"]
    assert client.get(f"/api/export/resume/{rid}.pdf").status_code in (401, 403)
    assert (
        client.get(
            f"/api/export/resume/{rid}.pdf", headers=other_auth_headers
        ).status_code
        == 404
    )


def test_print_data_endpoint_returns_resume(client, auth_headers):
    rid = client.post(
        "/api/resumes",
        json={"name": "打印", "data": {"summary": "hi"}},
        headers=auth_headers,
    ).json()["id"]
    tok = create_print_token(rid)
    r = client.get(f"/api/print/resume/{rid}", params={"token": tok})
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == rid
    assert body["template_id"] == "ats-single"
    assert body["data"]["summary"] == "hi"


def test_print_data_endpoint_rejects_bad_and_mismatched_tokens(client, auth_headers):
    first = client.post("/api/resumes", json={"name": "A"}, headers=auth_headers).json()["id"]
    second = client.post("/api/resumes", json={"name": "B"}, headers=auth_headers).json()["id"]

    # A token minted for a different resume must not read this one.
    mismatch = client.get(
        f"/api/print/resume/{first}", params={"token": create_print_token(second)}
    )
    assert mismatch.status_code in (401, 403)

    assert (
        client.get(f"/api/print/resume/{first}", params={"token": "nope"}).status_code
        == 401
    )
