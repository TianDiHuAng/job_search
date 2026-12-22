"""Tests for the shared plain-text JD/company detail extractors."""

from __future__ import annotations

import pytest

from app.crawler.adapters.detail_text import (
    STRUCTURED_FIELD_STOP_LABELS,
    clean_detail,
    collect_detail,
    extract_company_info_from_body,
    extract_benefits_from_body,
    extract_labeled_field,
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


def test_extract_labeled_company_fields_stops_at_next_field_label():
    body = (
        "行业：互联网服务规模：500-999人"
        "融资阶段：B轮公司介绍：专注企业服务。"
    )
    stop_labels = ("规模", "融资阶段", "公司介绍")

    assert extract_labeled_field(body, ("行业",), stop_labels) == "互联网服务"
    assert (
        extract_labeled_field(body, ("规模",), ("融资阶段", "公司介绍"))
        == "500-999人"
    )
    assert (
        extract_labeled_field(body, ("融资阶段",), ("公司介绍",))
        == "B轮"
    )


def test_extract_labeled_field_returns_none_when_label_is_missing():
    assert extract_labeled_field("公司介绍：示例公司", ("行业",), ("规模",)) is None


def test_extract_labeled_field_does_not_stop_on_label_text_in_field_value():
    body = "行业：互联网行业服务；公司业务包含公司规模测算工具。规模：100-499人"

    assert (
        extract_labeled_field(body, ("行业",), ("规模",))
        == "互联网行业服务；公司业务包含公司规模测算工具。"
    )


def test_extract_benefits_splits_chinese_comma_pipe_and_newlines():
    body = "福利：五险一金、带薪年假，弹性工作|餐补\n年度体检"

    assert extract_benefits_from_body(body) == [
        "五险一金",
        "带薪年假",
        "弹性工作",
        "餐补",
        "年度体检",
    ]


def test_extract_benefits_splits_ascii_and_chinese_semicolons_and_commas():
    body = "福利：五险一金,带薪年假;弹性工作；餐补"

    assert extract_benefits_from_body(body) == [
        "五险一金",
        "带薪年假",
        "弹性工作",
        "餐补",
    ]


def test_extract_benefits_drops_empty_entries_and_deduplicates():
    body = "福利：五险一金、、弹性工作|五险一金\n |带薪年假"

    assert extract_benefits_from_body(body) == ["五险一金", "弹性工作", "带薪年假"]


def test_extract_benefits_is_limited_to_twenty_items():
    body = "福利：" + "、".join(f"福利{i}" for i in range(25))

    assert extract_benefits_from_body(body) == [f"福利{i}" for i in range(20)]


def test_extract_benefits_limits_each_item_length():
    body = "福利：" + "x" * 2100 + "、弹性工作"

    benefits = extract_benefits_from_body(body)

    assert benefits == ["x" * 2000, "弹性工作"]


def test_extract_benefits_stops_before_application_section():
    assert extract_benefits_from_body("福利：五险一金\n投递：邮箱") == ["五险一金"]


def test_extract_labeled_field_stops_before_requirements_section():
    body = "行业：互联网服务\n任职要求：熟悉 Python"

    assert (
        extract_labeled_field(body, ("行业",), STRUCTURED_FIELD_STOP_LABELS)
        == "互联网服务"
    )


@pytest.mark.asyncio
async def test_collect_detail_preserves_only_benefit_lines_with_one_selector_read():
    class Context:
        def __init__(self):
            self.reads = []

        async def text(self, selector):
            self.reads.append(selector)
            return "  first\t item \r\n second   item  "

    ctx = Context()
    detail = await collect_detail(
        ctx, {"benefits": [".benefits"], "address": [".address"]}, max_chars=25
    )

    assert detail == {
        "benefits": "first item\nsecond item",
        "address": "first item second item",
    }
    assert sorted(ctx.reads) == [".address", ".benefits"]
