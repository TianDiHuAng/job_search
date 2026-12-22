"""Release surface: ``GET /api/version`` exposes name+version, no secrets.

``/api/health`` must keep its existing ``{"status": "ok"}`` contract for the
container healthcheck. The version values are sourced from a single module
(``app.version``) so the API and any packaging metadata cannot drift apart.
"""

from __future__ import annotations

EXPECTED_NAME = "JobPilot"
EXPECTED_VERSION = "0.9.0"


def test_version_endpoint_returns_name_and_version(client):
    response = client.get("/api/version")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body == {"name": EXPECTED_NAME, "version": EXPECTED_VERSION}
    assert set(body.keys()) == {"name", "version"}


def test_version_is_sourced_from_the_single_constant(client):
    # Local import keeps the rest of the module importable before the feature
    # exists (the endpoint tests fail cleanly with a 404 in the RED phase).
    from app import version

    body = client.get("/api/version").json()
    assert body["name"] == version.APP_NAME == EXPECTED_NAME
    assert body["version"] == version.APP_VERSION == EXPECTED_VERSION


def test_version_endpoint_exposes_no_secrets(client):
    text = client.get("/api/version").text.lower()
    for needle in (
        "secret",
        "token",
        "password",
        "api_key",
        "authorization",
        "key",
    ):
        assert needle not in text


def test_health_is_unchanged(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
