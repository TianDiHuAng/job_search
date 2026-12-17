"""Hardening regressions required by the final P1 fix wave.

* #5 malformed *inner* resume data (e.g. ``{"basics": "oops"}``) returns 422,
  not an unhandled 500; unknown ``basics`` keys survive a round-trip.
* #6 register/login emails are validated with ``EmailStr`` and normalized.
* #8 PDF and print-data responses are marked ``Cache-Control: no-store``.
"""

from __future__ import annotations

from app.security_print import create_print_token


def _new_resume(client, headers) -> int:
    return client.post("/api/resumes", json={"name": "测试"}, headers=headers).json()["id"]


# --------------------------------------------------------------------------- #5
def test_create_resume_with_malformed_inner_data_is_422(client, auth_headers):
    r = client.post(
        "/api/resumes", json={"data": {"basics": "oops"}}, headers=auth_headers
    )
    assert r.status_code == 422


def test_patch_resume_with_malformed_inner_data_is_422(client, auth_headers):
    rid = _new_resume(client, auth_headers)
    r = client.patch(
        f"/api/resumes/{rid}",
        json={"data": {"work": "not-a-list"}},
        headers=auth_headers,
    )
    assert r.status_code == 422


def test_patch_preserves_unknown_basics_keys(client, auth_headers):
    rid = _new_resume(client, auth_headers)
    r = client.patch(
        f"/api/resumes/{rid}",
        json={
            "data": {
                "basics": {
                    "name": "朱文宇",
                    "url": "https://example.com",
                    "profiles": [{"network": "GitHub"}],
                }
            }
        },
        headers=auth_headers,
    )
    assert r.status_code == 200
    basics = r.json()["data"]["basics"]
    assert basics["name"] == "朱文宇"
    assert basics["url"] == "https://example.com"
    assert basics["profiles"] == [{"network": "GitHub"}]


# --------------------------------------------------------------------------- #6
def test_email_is_trimmed_and_lowercased(client):
    r = client.post(
        "/api/auth/register",
        json={"email": "  User@Example.COM  ", "password": "pass123"},
    )
    assert r.status_code == 201
    assert r.json()["email"] == "user@example.com"

    login = client.post(
        "/api/auth/login",
        json={"email": "USER@example.com", "password": "pass123"},
    )
    assert login.status_code == 200


def test_invalid_email_is_422(client):
    r = client.post(
        "/api/auth/register", json={"email": "not-an-email", "password": "pass123"}
    )
    assert r.status_code == 422


# --------------------------------------------------------------------------- #8
def test_pdf_export_is_not_cacheable(client, auth_headers, monkeypatch):
    rid = _new_resume(client, auth_headers)
    monkeypatch.setattr(
        "app.routers.export.render_pdf", lambda url: b"%PDF-1.4\n%fake\n"
    )
    r = client.get(f"/api/export/resume/{rid}.pdf", headers=auth_headers)
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"


def test_print_data_is_not_cacheable(client, auth_headers):
    rid = _new_resume(client, auth_headers)
    token = create_print_token(rid)
    r = client.get(f"/api/print/resume/{rid}", params={"token": token})
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"
