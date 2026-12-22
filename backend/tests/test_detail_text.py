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
    first_text,
    normalize_benefits,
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
        "行业：互联网服务\n规模：500-999人"
        "\n融资阶段：B轮\n公司介绍：专注企业服务。"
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
        "benefits": ["first item", "second item"],
        "address": "first item second item",
    }
    assert sorted(ctx.reads) == [".address", ".benefits"]


def test_explicit_company_scale_wins_over_embedded_team_scale_suffix():
    body = "团队规模：10人\n公司规模：500-999人"

    assert extract_labeled_field(body, ("规模", "公司规模", "人员规模")) == "500-999人"


def test_explicit_company_industry_wins_over_embedded_customer_industry_suffix():
    body = "客户行业：金融\n所属行业：互联网\n公司规模：100人"

    assert extract_labeled_field(
        body, ("行业", "所属行业"), STRUCTURED_FIELD_STOP_LABELS
    ) == "互联网"


def test_no_colon_stop_heading_requires_whole_trimmed_line():
    assert extract_benefits_from_body("福利：五险一金\n职位描述\n负责开发\n工作地址\n北京") == [
        "五险一金"
    ]


def test_company_intro_prose_is_not_a_section_boundary():
    body = "职位描述：公司介绍页面需要负责开发，后续维护。\n公司介绍：另一段"

    assert extract_jd_from_body(body) == "公司介绍页面需要负责开发，后续维护。"


@pytest.mark.parametrize("body", ["公司介绍页面需要开发", "打开 公司介绍页面", "维护公司介绍页面"])
def test_company_intro_prose_does_not_start_a_section(body):
    assert extract_company_info_from_body(body) is None


@pytest.mark.parametrize("embedded", ["客户行业", "服务行业"])
def test_embedded_industry_suffix_does_not_start_or_stop_a_field(embedded):
    assert extract_labeled_field(f"{embedded}：金融", ("行业", "所属行业")) is None
    body = f"所属行业：互联网，{embedded}：金融\n公司规模：100人"
    assert extract_labeled_field(
        body, ("行业", "所属行业"), STRUCTURED_FIELD_STOP_LABELS
    ) == f"互联网，{embedded}：金融"


@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r"])
def test_bare_trimmed_company_heading_starts_and_stops_sections(newline):
    body = f"职位描述{newline}负责开发{newline}  公司介绍 \t{newline}企业简介"
    assert extract_jd_from_body(body) == "负责开发"
    assert extract_company_info_from_body(body) == "企业简介"


@pytest.mark.asyncio
@pytest.mark.parametrize("field", [None, "benefits"])
@pytest.mark.parametrize(
    "sentinel", ["-", "--", "---", "暂无", "无", "未知", "不详", "未提供", "N/A", "NA"]
)
async def test_first_text_skips_all_exact_normalized_sentinels_once(field, sentinel):
    class Context:
        def __init__(self):
            self.reads = []

        async def text(self, selector):
            self.reads.append(selector)
            return {".first": f" \t{sentinel}\n", ".second": "真实值", ".unused": "错误值"}[selector]

    ctx = Context()
    assert await first_text(ctx, [".first", ".second", ".unused"], field=field) == "真实值"
    assert ctx.reads == [".first", ".second"]


@pytest.mark.asyncio
async def test_collect_detail_omits_placeholder_only_benefits():
    class Context:
        async def text(self, selector):
            return " 暂无 "

    assert await collect_detail(Context(), {"benefits": [".benefits"]}) == {}


@pytest.mark.asyncio
async def test_benefits_try_later_candidate_when_all_split_items_are_unusable():
    class Context:
        async def text(self, selector):
            return {".first": "暂无\n--\n无", ".second": "真实福利"}[selector]

    assert await collect_detail(Context(), {"benefits": [".first", ".second"]}) == {
        "benefits": ["真实福利"]
    }


def test_benefits_keep_longer_phrases_and_drop_only_exact_placeholder_items():
    assert normalize_benefits("暂无\n暂无额外福利\n无责任底薪\n无\nn/a") == [
        "暂无额外福利", "无责任底薪"
    ]


def test_normalize_benefits_supports_custom_item_and_count_bounds():
    assert normalize_benefits("abcdef,abcdef,second,third", max_chars=3, max_items=2) == [
        "abc", "sec"
    ]


def test_normalize_benefits_empty_item_budget_returns_empty_list():
    assert normalize_benefits("五险一金", max_items=0) == []


@pytest.mark.asyncio
async def test_first_text_skips_exact_placeholder_and_tries_later_selector():
    class Context:
        async def text(self, selector):
            return {".first": "暂无", ".second": "真实福利"}[selector]

    assert await first_text(Context(), [".first", ".second"], field="benefits") == "真实福利"


@pytest.mark.asyncio
async def test_collect_detail_returns_benefit_list_and_omits_placeholder_only_values():
    class Context:
        async def text(self, selector):
            return {".benefits": "无", ".fallback": "真实福利", ".scale": "未知"}[selector]

    detail = await collect_detail(
        Context(), {"benefits": [".benefits", ".fallback"], "company_scale": [".scale"]}
    )

    assert detail == {"benefits": ["真实福利"]}


@pytest.mark.asyncio
async def test_collect_detail_splits_long_benefits_before_item_bounds():
    class Context:
        async def text(self, selector):
            return "\n".join(f"{index:02d}" + "x" * 298 for index in range(20))

    detail = await collect_detail(Context(), {"benefits": [".benefits"]})

    assert isinstance(detail["benefits"], list)
    assert len(detail["benefits"]) == 20
    assert all(len(item) == 300 for item in detail["benefits"])


@pytest.mark.asyncio
async def test_collect_detail_caps_benefit_source_at_twelve_thousand_characters():
    class Context:
        async def text(self, selector):
            return "\n".join(f"{index:02d}" + "x" * 598 for index in range(20))

    detail = await collect_detail(Context(), {"benefits": [".benefits"]})

    assert len(detail["benefits"]) == 20
    assert len(detail["benefits"][-1]) == 581
