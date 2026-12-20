"""Deterministic material builders for tailored resumes and application text.

This package holds the offline, rules-only generation used by M5. It never
touches the network, an LLM, or raw HTML: every value is derived from stored
structured fields so results are reproducible and explainable.
"""

from app.materials.builders import (
    build_cover_letter,
    build_greeting,
    build_tailored_resume,
)

__all__ = ["build_cover_letter", "build_greeting", "build_tailored_resume"]
