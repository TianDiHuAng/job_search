"""Tests for Shixiseng's subset-font obfuscation decoder."""

from __future__ import annotations

from pathlib import Path

from app.crawler.adapters.font_decode import build_mapping, decode_text, resolve_font_url

_FIXTURES = Path(__file__).parent / "fixtures"


def _mapping() -> dict[str, str]:
    return build_mapping((_FIXTURES / "shixiseng-font.woff").read_bytes())


def test_build_mapping_reads_unicode_from_glyph_names():
    mapping = _mapping()
    assert mapping["\ue939"] == "P"
    assert mapping["\ue514"] == "y"
    assert mapping["\uf353"] == "程"
    assert mapping["\ue005"] == "四"


def test_decode_restores_obfuscated_title():
    mapping = _mapping()
    raw = "\ue939\ue514\uee9b\ued61\uf140\ue29d编\uf353"
    assert decode_text(raw, mapping) == "Python编程"


def test_decode_is_noop_for_plain_text_and_missing_values():
    mapping = _mapping()
    assert decode_text("普通岗位", mapping) == "普通岗位"
    assert decode_text(None, mapping) is None


def test_resolve_font_url_only_allows_same_host_iconfonts():
    css = "@font-face { font-family: myFont; src: url(/interns/iconfonts/file?rand=0.1); }"
    assert resolve_font_url(css, "https://www.shixiseng.com/interns") == (
        "https://www.shixiseng.com/interns/iconfonts/file?rand=0.1"
    )
    assert resolve_font_url(
        "@font-face { src: url(https://evil.example.com/interns/iconfonts/file); }",
        "https://www.shixiseng.com/interns",
    ) is None
    assert resolve_font_url("body {}", "https://www.shixiseng.com/interns") is None
