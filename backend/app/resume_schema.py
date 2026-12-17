"""JSON Resume baseline schema and helpers.

The resume payload follows the JSON Resume baseline so it stays compatible with
the wider ecosystem (import/export, templates and the future editor):

``basics`` (name/headline/email/phone/location), ``summary``, ``work``,
``education``, ``projects``, ``skills``, ``awards`` and ``languages``.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def default_resume_data() -> dict[str, Any]:
    """Return a fresh, all-empty JSON Resume document.

    A new dict (with fresh nested containers) is built on every call so callers
    can mutate the result without leaking state across requests or tests.
    """
    return {
        "basics": {
            "name": "",
            "headline": "",
            "email": "",
            "phone": "",
            "location": "",
        },
        "summary": "",
        "work": [],
        "education": [],
        "projects": [],
        "skills": [],
        "awards": [],
        "languages": [],
    }


class Basics(BaseModel):
    """The ``basics`` block of a JSON Resume document.

    ``extra="allow"`` keeps unknown ``basics`` keys (e.g. ``url``, ``profiles``,
    custom fields from an import) instead of silently dropping them.
    """

    model_config = ConfigDict(extra="allow")

    name: str = ""
    headline: str = ""
    email: str = ""
    phone: str = ""
    location: str = ""


class ResumeData(BaseModel):
    """Pydantic mirror of the JSON Resume baseline.

    Extra keys are allowed so hand-crafted or imported documents keep any
    additional JSON Resume sections (e.g. ``meta``) instead of being rejected.
    """

    model_config = ConfigDict(extra="allow")

    basics: Basics = Field(default_factory=Basics)
    summary: str = ""
    work: list[dict[str, Any]] = Field(default_factory=list)
    education: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[dict[str, Any]] = Field(default_factory=list)
    awards: list[dict[str, Any]] = Field(default_factory=list)
    languages: list[dict[str, Any]] = Field(default_factory=list)
