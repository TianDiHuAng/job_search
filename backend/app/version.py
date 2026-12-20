"""Single source of truth for the JobPilot product name and version.

The API version surface (``GET /api/version``), packaging metadata and the
release notes all read these two constants so they cannot drift apart. Never put
secrets or build-environment details here: the endpoint must stay safe to expose.
"""

from __future__ import annotations

APP_NAME = "JobPilot"
APP_VERSION = "0.8.0"
