"""PDF export and the public print-data endpoint that feeds the print page.

Flow:

1. ``GET /api/export/resume/{id}.pdf`` (Bearer auth) checks ownership, mints a
   one-time print token and asks Playwright to print
   ``{web_base_url}/print/resume/{id}?token=...`` to PDF bytes.
2. The browser page loads the public ``GET /api/print/resume/{id}?token=``
   endpoint (no Bearer header) which verifies the token and returns the resume
   ``data`` so the page can render the template.

The PDF endpoint is a plain ``def`` (not ``async def``): FastAPI runs sync
endpoints in a worker thread, which keeps synchronous Playwright off the event
loop.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel
from sqlmodel import Session

from app.config import get_settings
from app.db import get_session
from app.deps import get_current_user
from app.export.docx_export import build_docx
from app.export.markdown_export import to_markdown
from app.export.pdf_export import render_pdf
from app.models import Resume, User
from app.security_print import PrintTokenError, create_print_token, verify_print_token

router = APIRouter(prefix="/api", tags=["export"])

_NOT_FOUND = "Resume not found"
_DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)


def _get_owned_resume(session: Session, resume_id: int, user: User) -> Resume:
    """Load ``resume_id`` for ``user`` or raise the shared 404 (no ownership leak)."""
    resume = session.get(Resume, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        )
    return resume


def _attachment(filename: str) -> dict[str, str]:
    """A Content-Disposition header that forces a file download."""
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


class PrintResumeOut(BaseModel):
    """The minimal document the public print page needs to render a template."""

    id: int
    template_id: str
    data: dict[str, Any]


@router.get("/export/resume/{resume_id}.pdf")
def export_resume_pdf(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Render one of the caller's resumes to PDF (404 for unowned ids)."""
    _get_owned_resume(session, resume_id, current_user)

    settings = get_settings()
    token = create_print_token(resume_id)
    url = f"{settings.web_base_url}/print/resume/{resume_id}?token={token}"
    pdf_bytes = render_pdf(url)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/export/resume/{resume_id}.docx")
def export_resume_docx(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download one of the caller's resumes as a plain, editable DOCX."""
    resume = _get_owned_resume(session, resume_id, current_user)
    return Response(
        content=build_docx(resume.data or {}),
        media_type=_DOCX_MEDIA_TYPE,
        headers=_attachment(f"resume-{resume_id}.docx"),
    )


@router.get("/export/resume/{resume_id}.md")
def export_resume_markdown(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download one of the caller's resumes as Markdown."""
    resume = _get_owned_resume(session, resume_id, current_user)
    return Response(
        content=to_markdown(resume.data or {}),
        media_type="text/markdown",
        headers=_attachment(f"resume-{resume_id}.md"),
    )


@router.get("/export/resume/{resume_id}.json")
def export_resume_json(
    resume_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> Response:
    """Download a resume's JSON Resume ``data`` verbatim."""
    resume = _get_owned_resume(session, resume_id, current_user)
    payload = json.dumps(resume.data or {}, ensure_ascii=False)
    return Response(
        content=payload,
        media_type="application/json",
        headers=_attachment(f"resume-{resume_id}.json"),
    )


@router.get("/print/resume/{resume_id}", response_model=PrintResumeOut)
def get_print_resume(
    resume_id: int,
    response: Response,
    token: str = Query(...),
    session: Session = Depends(get_session),
) -> PrintResumeOut:
    """Return a resume's render data for the public print page (token-only auth)."""
    # The payload is private document data loaded for a one-shot render; never
    # let a browser or intermediary cache it.
    response.headers["Cache-Control"] = "no-store"
    try:
        token_resume_id = verify_print_token(token)
    except PrintTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired print token",
        ) from None

    if token_resume_id != resume_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Print token does not match this resume",
        )

    resume = session.get(Resume, resume_id)
    if resume is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=_NOT_FOUND
        )

    return PrintResumeOut(
        id=resume.id,
        template_id=resume.template_id,
        data=resume.data or {},
    )
