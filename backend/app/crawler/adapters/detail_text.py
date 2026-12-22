"""Shared plain-text extraction for crawler detail pages.

Site adapter selectors cover the happy path, but many job pages expose the full
job description (JD) and company introduction only as an unstructured block of
body text. The helpers here locate a JD/company label in that text and return a
bounded, whitespace-normalized slice between it and the next known section.

Everything is pure string processing: no HTML parsing, no network, and no
unbounded output. Callers decide which selectors to try; the text helpers only
give a safe fallback when the structured selectors are empty.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
import re
from typing import Any

JD_LABELS: tuple[str, ...] = (
    "职位描述",
    "岗位职责",
    "工作职责",
    "职位介绍",
    "工作内容",
    "职位详情",
)

COMPANY_LABELS: tuple[str, ...] = (
    "公司介绍",
    "公司简介",
    "企业介绍",
    "公司信息",
)

JD_STOP_LABELS: tuple[str, ...] = (
    "公司介绍",
    "公司简介",
    "企业介绍",
    "公司信息",
    "工商信息",
    "工作地址",
    "相似职位",
    "热门职位",
    "投递",
)

COMPANY_STOP_LABELS: tuple[str, ...] = (
    "工商信息",
    "工作地址",
    "相似职位",
    "热门职位",
    "职位描述",
    "岗位职责",
)

INDUSTRY_LABELS: tuple[str, ...] = ("行业", "所属行业")
SCALE_LABELS: tuple[str, ...] = ("规模", "公司规模", "人员规模")
STAGE_LABELS: tuple[str, ...] = ("融资阶段", "融资情况")
BENEFITS_LABELS: tuple[str, ...] = ("福利", "公司福利", "职位福利", "职位诱惑")

STRUCTURED_FIELD_STOP_LABELS: tuple[str, ...] = (
    *INDUSTRY_LABELS,
    *SCALE_LABELS,
    *STAGE_LABELS,
    *BENEFITS_LABELS,
    *COMPANY_LABELS,
    *COMPANY_STOP_LABELS,
    *JD_LABELS,
    *JD_STOP_LABELS,
    "任职要求",
)

# Detail fields shared by every adapter. Values are bounded plain strings or
# lists of bounded plain strings; anything else is dropped by ``clean_detail``.
DETAIL_FIELDS: tuple[str, ...] = (
    "contact_name",
    "contact_title",
    "address",
    "benefits",
    "company_industry",
    "company_scale",
    "company_stage",
)

DEFAULT_DETAIL_CHARS = 2000
_MAX_DETAIL_ITEMS = 20

# Punctuation that commonly follows a label (e.g. "职位描述：") and should not
# lead the extracted section.
_LEADING_PUNCTUATION = " \t\r\n:：;；,，.。、|/-—_·•…\"'“”‘’()（）[]【】<>《》"
_LABEL_BOUNDARY_PUNCTUATION = ":：;；,，.。、|/-—_·•…\"'“”‘’()（）[]【】<>《》"
_PLACEHOLDERS = {"-", "--", "---", "暂无", "无", "未知", "不详", "未提供", "n/a", "na"}
_BENEFITS_SOURCE_CHARS = 12000


def normalize_text(value: object) -> str:
    """Collapse all whitespace runs to single spaces and trim the result."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def _label_boundary(char: str) -> bool:
    return char.isspace() or char in _LABEL_BOUNDARY_PUNCTUATION


def _first_label_index(
    text: str, labels: Sequence[str]
) -> tuple[int, str]:
    """Return the earliest standalone label, preferring longer overlaps."""
    best_index = -1
    best_label = ""
    for label in labels:
        if not label:
            continue
        search_from = 0
        while (index := text.find(label, search_from)) != -1:
            before_ok = index == 0 or _label_boundary(text[index - 1])
            after = index + len(label)
            after_ok = after == len(text) or _label_boundary(text[after])
            if before_ok and after_ok and (
                best_index < 0 or index < best_index or
                (index == best_index and len(label) > len(best_label))
            ):
                best_index, best_label = index, label
            search_from = index + len(label)
    return best_index, best_label


def _first_stop_index(text: str, stops: Sequence[str]) -> int:
    """Return the earliest delimited stop or whole-line bare heading."""
    best = -1
    for stop in stops:
        if not stop:
            continue
        search_from = 0
        while (index := text.find(stop, search_from)) != -1:
            before_ok = index == 0 or _label_boundary(text[index - 1])
            after = index + len(stop)
            while after < len(text) and text[after].isspace() and text[after] not in "\r\n":
                after += 1
            has_colon = after < len(text) and text[after] in ":："
            line_start = max(text.rfind("\n", 0, index), text.rfind("\r", 0, index)) + 1
            line_end_candidates = [
                position
                for position in (text.find("\n", after), text.find("\r", after))
                if position >= 0
            ]
            line_end = min(line_end_candidates, default=len(text))
            whole_line = not text[line_start:index].strip() and not text[after:line_end].strip()
            if before_ok and (has_colon or whole_line) and (best < 0 or index < best):
                best = index
                break
            search_from = index + len(stop)
    return best


def _bound(value: str, max_chars: int) -> str | None:
    try:
        limit = int(max_chars)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return None
    return value[:limit] or None


def _extract_section(
    body: object,
    labels: Sequence[str],
    stops: Sequence[str],
    max_chars: int,
) -> str | None:
    text = str(body) if body is not None else ""
    if not text:
        return None
    start, label = _first_label_index(text, labels)
    if start < 0 or not label:
        return None
    tail = text[start + len(label) :]
    stop = _first_stop_index(tail, stops)
    if stop != -1:
        tail = tail[:stop]
    tail = normalize_text(tail.lstrip(_LEADING_PUNCTUATION))
    if not tail:
        return None
    return _bound(tail, max_chars)


def _find_actual_label(text: str, labels: Sequence[str]) -> tuple[int, str]:
    """Find the earliest label followed by a colon delimiter.

    API label names are often supplied without punctuation. Requiring the
    punctuation present in the source prevents words such as ``规模`` inside
    prose (for example ``公司规模测算工具``) from becoming section boundaries.
    """
    best_index = -1
    best_label = ""
    for label in labels:
        if not label:
            continue
        search_from = 0
        while True:
            index = text.find(label, search_from)
            if index < 0:
                break
            boundary = index + len(label)
            before_ok = index == 0 or _label_boundary(text[index - 1])
            while boundary < len(text) and text[boundary].isspace():
                boundary += 1
            if before_ok and boundary < len(text) and text[boundary] in ":：":
                if best_index < 0 or index < best_index or (index == best_index and len(label) > len(best_label)):
                    best_index, best_label = index, label
                break
            search_from = index + len(label)
    return best_index, best_label


def _extract_labeled_span(
    body: object, labels: Sequence[str], stop_labels: Sequence[str]
) -> str | None:
    """Extract an unnormalized field slice so callers can retain separators."""
    if body is None:
        return None
    text = str(body)
    start, label = _find_actual_label(text, labels)
    if start < 0:
        return None
    value_start = start + len(label)
    while value_start < len(text) and text[value_start].isspace():
        value_start += 1
    if value_start < len(text) and text[value_start] in ":：":
        value_start += 1
    end = len(text)
    for stop_label in stop_labels:
        stop, _ = _find_actual_label(text[value_start:], (stop_label,))
        if stop >= 0:
            end = min(end, value_start + stop)
        bare_stop = _first_stop_index(text[value_start:], (stop_label,))
        if bare_stop >= 0:
            end = min(end, value_start + bare_stop)
    return text[value_start:end]


def extract_labeled_field(
    body: object,
    labels: Sequence[str],
    stop_labels: Sequence[str] = (),
    max_chars: int = DEFAULT_DETAIL_CHARS,
) -> str | None:
    """Return the bounded plain-text value after the earliest actual label."""
    span = _extract_labeled_span(body, labels, stop_labels)
    if span is None:
        return None
    value = normalize_text(span.lstrip(_LEADING_PUNCTUATION))
    return _bound(value, max_chars)


def extract_benefits_from_body(body: object) -> list[str]:
    """Return up to twenty unique, bounded benefit items from a body block."""
    span = _extract_labeled_span(body, BENEFITS_LABELS, STRUCTURED_FIELD_STOP_LABELS)
    if span is None:
        return []
    return normalize_benefits(span)


def normalize_benefits(
    value: object, max_chars: int = DEFAULT_DETAIL_CHARS, max_items: int = _MAX_DETAIL_ITEMS
) -> list[str]:
    """Normalize selector-provided benefits to bounded, unique plain strings."""
    if value is None:
        return []
    if max_items <= 0:
        return []
    benefits: list[str] = []
    seen: set[str] = set()
    values = value if isinstance(value, (list, tuple)) else (value,)
    for source in values:
        for item in re.split(r"[、，,;；|\r\n]+", str(source)):
            normalized = normalize_text(item.lstrip(_LEADING_PUNCTUATION))
            if normalized.casefold() in _PLACEHOLDERS:
                continue
            bounded = _bound(normalized, max_chars)
            if bounded and bounded not in seen:
                seen.add(bounded)
                benefits.append(bounded)
                if len(benefits) >= max_items:
                    return benefits
    return benefits


def extract_jd_from_body(body: str, max_chars: int = 12000) -> str | None:
    """Return the JD text that follows the earliest JD label in ``body``.

    The slice ends at the first of :data:`JD_STOP_LABELS` or end of text, has
    leading punctuation removed, is whitespace-normalized, and is bounded to
    ``max_chars`` characters. Returns ``None`` when no JD label is present.
    """
    return _extract_section(body, JD_LABELS, JD_STOP_LABELS, max_chars)


def extract_company_info_from_body(
    body: str, max_chars: int = 4000
) -> str | None:
    """Return the company introduction that follows the earliest company label."""
    return _extract_section(body, COMPANY_LABELS, COMPANY_STOP_LABELS, max_chars)


def clean_detail(
    value: Any,
    max_chars: int = DEFAULT_DETAIL_CHARS,
    max_items: int = _MAX_DETAIL_ITEMS,
) -> dict[str, Any]:
    """Return a JSON-safe ``detail`` mapping with only bounded plain values.

    Accepts only the shared :data:`DETAIL_FIELDS` keys. String values are
    whitespace-normalized and bounded; list/tuple values keep bounded strings.
    Anything else (numbers, nested objects, empty strings/lists) is dropped.
    """
    if not isinstance(value, Mapping):
        return {}
    detail: dict[str, Any] = {}
    for field in DETAIL_FIELDS:
        if field not in value:
            continue
        item = value[field]
        if isinstance(item, str):
            text = normalize_text(item)[:max_chars]
            if text:
                detail[field] = text
        elif isinstance(item, (list, tuple)):
            items: list[str] = []
            for entry in list(item)[:max_items]:
                if not isinstance(entry, str):
                    continue
                text = normalize_text(entry)[:max_chars]
                if text:
                    items.append(text)
            if items:
                detail[field] = items
    return detail


async def first_text(
    ctx: Any,
    selectors: Iterable[str],
    max_chars: int = DEFAULT_DETAIL_CHARS,
    *,
    preserve_line_breaks: bool = False,
    field: str | None = None,
) -> str | None:
    """Return the first non-empty bounded text across candidate selectors."""
    for selector in selectors:
        source = await ctx.text(selector)
        is_benefits = field == "benefits"
        if is_benefits:
            preserve_line_breaks = True
        if preserve_line_breaks:
            text = "\n".join(
                normalized
                for line in str(source or "").splitlines()
                if (normalized := normalize_text(line))
            )
        else:
            text = normalize_text(source)
        sentinel = normalize_text(text).casefold()
        if not text or sentinel in _PLACEHOLDERS:
            continue
        if is_benefits and not normalize_benefits(text):
            continue
        return text[:_BENEFITS_SOURCE_CHARS if is_benefits else max_chars]
    return None


async def collect_detail(
    ctx: Any,
    selectors: Mapping[str, Sequence[str]],
    max_chars: int = DEFAULT_DETAIL_CHARS,
) -> dict[str, Any]:
    """Build a bounded ``detail`` mapping using per-site selector fallbacks."""
    detail: dict[str, Any] = {}
    for field in DETAIL_FIELDS:
        candidates = selectors.get(field)
        if not candidates:
            continue
        text = await first_text(ctx, candidates, max_chars, field=field)
        if text:
            detail[field] = normalize_benefits(text) if field == "benefits" else text
    return detail
