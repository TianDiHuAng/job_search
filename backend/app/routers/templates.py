"""Static template catalogue for the resume studio."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api/templates", tags=["templates"])


class TemplateInfo(BaseModel):
    """Public description of a resume template."""

    id: str
    name: str
    kind: str


_TEMPLATES: list[TemplateInfo] = [
    TemplateInfo(id="ats-single", name="ATS 单栏", kind="single"),
    TemplateInfo(id="modern-two", name="现代双栏", kind="double"),
]


@router.get("", response_model=list[TemplateInfo])
def list_templates() -> list[TemplateInfo]:
    """Return the available resume templates (static, no user scoping)."""
    return _TEMPLATES
