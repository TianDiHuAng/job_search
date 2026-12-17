"""Render JSON Resume data to Markdown.

The Markdown follows the same section order as the DOCX export (basics header,
summary, then work/education/projects/skills/awards/languages). Empty/``None``
fields are skipped so an empty resume yields a minimal but valid document, and
CJK/emoji pass through untouched.
"""

from __future__ import annotations

from typing import Any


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
    return [text for text in (_s(value) for value in values) if text]


def _date_range(item: dict[str, Any]) -> str:
    start = _s(item.get("startDate"))
    end = _s(item.get("endDate"))
    if start and end:
        return f"{start} – {end}"
    return start or end


def _bullets(lines: list[str], items: list[Any], prefix: str = "- ") -> None:
    for value in items:
        text = _s(value)
        if text:
            lines.append(f"{prefix}{text}")


def _section_work(lines: list[str], items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        title = " · ".join(
            _nonempty(item.get("position"), item.get("name"), item.get("company"))
        )
        if title:
            lines.append(f"### {title}")
        dates = _date_range(item)
        if dates:
            lines.append(f"*{dates}*")
        summary = _s(item.get("summary"))
        if summary:
            lines.append(summary)
        _bullets(lines, _as_list(item.get("highlights")))
        lines.append("")


def _section_education(lines: list[str], items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        institution = _s(item.get("institution"))
        if institution:
            lines.append(f"### {institution}")
        detail = " · ".join(
            _nonempty(item.get("studyType"), item.get("area"), item.get("score"))
        )
        if detail:
            lines.append(detail)
        dates = _date_range(item)
        if dates:
            lines.append(f"*{dates}*")
        lines.append("")


def _section_projects(lines: list[str], items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        name = _s(item.get("name"))
        if name:
            lines.append(f"### {name}")
        dates = _date_range(item)
        if dates:
            lines.append(f"*{dates}*")
        description = _s(item.get("description"))
        if description:
            lines.append(description)
        url = _s(item.get("url"))
        if url:
            lines.append(url)
        _bullets(lines, _as_list(item.get("highlights")))
        lines.append("")


def _section_skills(lines: list[str], items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        name = _s(item.get("name"))
        level = _s(item.get("level"))
        keywords = "、".join(_nonempty(*_as_list(item.get("keywords"))))
        line = " — ".join(part for part in (name, level) if part)
        if keywords:
            line = f"{line}: {keywords}" if line else keywords
        if line:
            lines.append(f"- {line}")
    lines.append("")


def _section_awards(lines: list[str], items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        title = " · ".join(_nonempty(item.get("title"), item.get("awarder")))
        if title:
            lines.append(f"### {title}")
        date = _s(item.get("date"))
        if date:
            lines.append(f"*{date}*")
        summary = _s(item.get("summary"))
        if summary:
            lines.append(summary)
        lines.append("")


def _section_languages(lines: list[str], items: list[Any]) -> None:
    for raw in items:
        item = _as_dict(raw)
        if not item:
            continue
        line = " — ".join(_nonempty(item.get("language"), item.get("fluency")))
        if line:
            lines.append(f"- {line}")
    lines.append("")


_SECTIONS: tuple[tuple[str, str, Any], ...] = (
    ("work", "工作经历", _section_work),
    ("education", "教育背景", _section_education),
    ("projects", "项目经历", _section_projects),
    ("skills", "技能", _section_skills),
    ("awards", "荣誉奖项", _section_awards),
    ("languages", "语言", _section_languages),
)


def to_markdown(data: dict[str, Any]) -> str:
    """Render JSON Resume ``data`` to a Markdown string."""
    resume = _as_dict(data)
    basics = _as_dict(resume.get("basics"))
    lines: list[str] = []

    name = _s(basics.get("name"))
    if name:
        lines.append(f"# {name}")
    headline = _s(basics.get("headline"))
    if headline:
        lines.append(f"*{headline}*")
    contact = " · ".join(
        _nonempty(basics.get("email"), basics.get("phone"), basics.get("location"))
    )
    if contact:
        lines.append(contact)
    if lines:
        lines.append("")

    summary = _s(resume.get("summary"))
    if summary:
        lines.append("## 摘要")
        lines.append(summary)
        lines.append("")

    for key, heading, render in _SECTIONS:
        items = _as_list(resume.get(key))
        if not items:
            continue
        lines.append(f"## {heading}")
        lines.append("")
        render(lines, items)

    return "\n".join(lines).rstrip() + "\n"
