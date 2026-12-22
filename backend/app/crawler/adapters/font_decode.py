"""Decode Shixiseng's subset-font obfuscation.

The site serves a per-request WOFF whose private-use code points map to glyph
names like ``uni56DB``. The name already carries the real Unicode code point,
so text can be restored without OCR. Only same-host font URLs are accepted.
"""

from __future__ import annotations

import re
from io import BytesIO
from urllib.parse import urljoin, urlsplit

_FONT_URL = re.compile(r"url\(\s*['\"]?([^'\")]*iconfonts/file[^'\")]*)['\"]?\s*\)")
_GLYPH_NAME = re.compile(r"^uni([0-9A-Fa-f]{2,6})$")
_ALLOWED_HOSTS = frozenset({"www.shixiseng.com", "shixiseng.com"})
_ALLOWED_PATH = "/interns/iconfonts/"


def extract_font_url(css: str) -> str | None:
    match = _FONT_URL.search(css or "")
    return match.group(1).strip() if match else None


def resolve_font_url(css: str, base: str) -> str | None:
    raw = extract_font_url(css)
    if not raw:
        return None
    absolute = urljoin(base, raw)
    parts = urlsplit(absolute)
    if parts.hostname not in _ALLOWED_HOSTS or not parts.path.startswith(_ALLOWED_PATH):
        return None
    return absolute


def build_mapping(font_bytes: bytes) -> dict[str, str]:
    from fontTools.ttLib import TTFont

    font = TTFont(BytesIO(font_bytes))
    mapping: dict[str, str] = {}
    for code_point, glyph_name in font.getBestCmap().items():
        match = _GLYPH_NAME.match(glyph_name or "")
        if not match:
            continue
        try:
            mapping[chr(code_point)] = chr(int(match.group(1), 16))
        except ValueError:
            continue
    return mapping


def decode_text(text: str | None, mapping: dict[str, str]) -> str | None:
    if not text:
        return text
    return "".join(mapping.get(character, character) for character in text)
