"""Tests for the shared plain-text JD/company detail extractors."""

from __future__ import annotations

from app.crawler.adapters.detail_text import (
    clean_detail,
    extract_company_info_from_body,
    extract_jd_from_body,
    normalize_text,
)


def test_extract_jd_stops_at_company_label():
    body = (
        "公司简介：示例公司\n"
        "职位描述：负责数据平台建设。\n"
        "任职要求：熟悉 Python。\n"
        "公司介绍：示例公司成立于 2010 年。"
    )

    assert extract_jd_from_body(body) == "负责数据平台建设。 任职要求：熟悉 Python。"


def test_extract_jd_uses_earliest_label():
    body = "工作内容：负责接口开发。 职位描述：这是更晚出现的标签"

    assert extract_jd_from_body(body) == "负责接口开发。 职位描述：这是更晚出现的标签"


def test_extract_jd_strips_leading_punctuation():
    body = "职位描述：：，、。 负责服务端开发；参与架构设计。"

    assert extract_jd_from_body(body) == "负责服务端开发；参与架构设计。"


def test_extract_jd_normalizes_whitespace():
    body = "职位描述：\n\t负责  平台\n\n开发。  公司介绍：略"

    assert extract_jd_from_body(body) == "负责 平台 开发。"


def test_extract_jd_bounds_output():
    body = "职位描述：" + "x" * 20000

    assert len(extract_jd_from_body(body)) == 12000
    assert extract_jd_from_body(body, max_chars=10) == "x" * 10


def test_extract_jd_missing_label_returns_none():
    assert extract_jd_from_body("这里没有任何岗位标签") is None
    assert extract_jd_from_body("") is None
    assert extract_jd_from_body(None) is None


def test_extract_company_info_stops_at_next_section():
    body = (
        "职位描述：负责后端开发。"
        "公司介绍：示例科技专注招聘服务。"
        "工商信息：注册资本 100 万。"
        "工作地址：北京。"
    )

    assert (
        extract_company_info_from_body(body)
        == "示例科技专注招聘服务。"
    )


def test_extract_company_info_missing_label_returns_none():
    assert extract_company_info_from_body("职位描述：只有 JD") is None
    assert extract_company_info_from_body("") is None


def test_normalize_text_collapses_whitespace():
    assert normalize_text(" a\n\tb   c ") == "a b c"
    assert normalize_text(None) == ""


def test_clean_detail_bounds_and_drops_unsafe_values():
    detail = clean_detail(
        {
            "contact_name": "  王女士 ",
            "address": "A" * 3000,
            "benefits": ["五险一金", " 弹性工作 ", 123],
            "company_industry": {"nested": "no"},
            "unknown": "drop me",
        }
    )

    assert detail["contact_name"] == "王女士"
    assert len(detail["address"]) == 2000
    assert detail["benefits"] == ["五险一金", "弹性工作"]
    assert "company_industry" not in detail
    assert "unknown" not in detail


def test_clean_detail_ignores_non_mapping():
    assert clean_detail(None) == {}
    assert clean_detail("not a dict") == {}
