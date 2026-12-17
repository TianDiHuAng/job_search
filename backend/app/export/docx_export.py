"""Build a single-column, content-correct DOCX from JSON Resume data.

Design fidelity is the PDF export's job (controller ruling): this DOCX is
deliberately plain — ordinary Word styles, one column, no template mimicry — so
the content stays editable and readable in Word. Empty/``None`` fields are
skipped rather than emitted as blank paragraphs, and CJK/emoji are written as
ordinary text so they survive a round-trip unchanged.
"""

from __future__ import annotations

import io
from typing import Any

from docx import Document
from docx.document import Document as DocumentType


def _s(value: Any) -> str:
    """Coerce an optional scalar to a stripped string (``""`` for blank/None)."""
    if value is None:
        return ""
    return str(value).strip()


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _nonempty(*values: Any) -> list[str]:
    """Keep the non-blank values, stripped, in order."""
    return [text for text in (_s(value) for value in values) if text]


def _date_range(item: dict[str, Any]) -> str:
    """Render an optional ``startDate``/``endDate`` pair as ``a – b``."""
    start = _s(item.get("startDate"))
    end = _s(item.get("endDate"))
    if start and end:
        return f"{start} – {end}"
    return start or end


def _add_title(document: DocumentType, text: str) -> None:
    """Add a bold paragraph used for an entry's headline line."""
    if text:
        document.add_paragraph().add_run(text).bold = True


def _add_bullets(document: DocumentType, items: list[Any]) -> None:
    for value in items:
        text = _s(value)
        if text:
            document.add_paragraph(text, style="List Bullet")


def _add_work(document: DocumentType, items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        _add_title(
            document,
            " · ".join(
                _nonempty(item.get("position"), item.get("name"), item.get("company"))
            ),
        )
        dates = _date_range(item)
        if dates:
            document.add_paragraph(dates)
        summary = _s(item.get("summary"))
        if summary:
            document.add_paragraph(summary)
        _add_bullets(document, _as_list(item.get("highlights")))


def _add_education(document: DocumentType, items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        _add_title(document, _s(item.get("institution")))
        line = " · ".join(
            _nonempty(item.get("studyType"), item.get("area"), item.get("score"))
        )
        if line:
            document.add_paragraph(line)
        dates = _date_range(item)
        if dates:
            document.add_paragraph(dates)


def _add_projects(document: DocumentType, items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        _add_title(document, _s(item.get("name")))
        dates = _date_range(item)
        if dates:
            document.add_paragraph(dates)
        description = _s(item.get("description"))
        if description:
            document.add_paragraph(description)
        url = _s(item.get("url"))
        if url:
            document.add_paragraph(url)
        _add_bullets(document, _as_list(item.get("highlights")))


def _add_skills(document: DocumentType, items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        name = _s(item.get("name"))
        level = _s(item.get("level"))
        keywords = _nonempty(*_as_list(item.get("keywords")))
        line = " — ".join(part for part in (name, level) if part)
        if keywords:
            joined = "、".join(keywords)
            line = f"{line}: {joined}" if line else joined
        if line:
            document.add_paragraph(line, style="List Bullet")


def _add_awards(document: DocumentType, items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        _add_title(
            document,
            " · ".join(_nonempty(item.get("title"), item.get("awarder"))),
        )
        date = _s(item.get("date"))
        if date:
            document.add_paragraph(date)
        summary = _s(item.get("summary"))
        if summary:
            document.add_paragraph(summary)


def _add_languages(document: DocumentType, items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        line = " — ".join(_nonempty(item.get("language"), item.get("fluency")))
        if line:
            document.add_paragraph(line, style="List Bullet")


# Section heading -> renderer. Order follows the JSON Resume baseline.
_SECTIONS: tuple[tuple[str, str, Any], ...] = (
    ("work", "工作经历", _add_work),
    ("education", "教育背景", _add_education),
    ("projects", "项目经历", _add_projects),
    ("skills", "技能", _add_skills),
    ("awards", "荣誉奖项", _add_awards),
    ("languages", "语言", _add_languages),
)


def build_docx(data: dict[str, Any]) -> bytes:
    """Render JSON Resume ``data`` to a single-column DOCX and return its bytes."""
    document = Document()
    resume = _as_dict(data)
    basics = _as_dict(resume.get("basics"))

    name = _s(basics.get("name"))
    if name:
        document.add_heading(name, level=0)
    headline = _s(basics.get("headline"))
    if headline:
        document.add_paragraph(headline)
    contact = " · ".join(
        _nonempty(basics.get("email"), basics.get("phone"), basics.get("location"))
    )
    if contact:
        document.add_paragraph(contact)

    summary = _s(resume.get("summary"))
    if summary:
        document.add_heading("摘要", level=1)
        document.add_paragraph(summary)

    for key, heading, render in _SECTIONS:
        items = _as_list(resume.get(key))
        if not items:
            continue
        document.add_heading(heading, level=1)
        render(document, items)

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
