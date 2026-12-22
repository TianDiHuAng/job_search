"""Tests for the Shixiseng (实习僧) crawler adapter.

Parsing happens entirely against local fixtures/inline HTML through a fake
``BrowserContext``: no network and no real site is touched. The fake context
parses the HTML with ``lxml`` and answers the adapter's ``query_all``/``text``/
``attribute`` facade using a tiny CSS-to-XPath subset (mirrors the Liepin test).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from lxml import html as lxml_html

from app.crawler.adapters.base import BrowserContext, SiteAdapter
from app.crawler.adapters.shixiseng import AdapterError, ShixisengAdapter
from app.crawler.types import (
    Checkpoint,
    CrawlParams,
    JobCard,
    JobDetail,
    LoginState,
)

_FIXTURES = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Minimal HTML-backed BrowserContext fake
# ---------------------------------------------------------------------------


def _compound_to_xpath(compound: str) -> str:
    tag = "*"
    match = re.match(r"^([a-zA-Z][\w-]*)", compound)
    if match:
        tag = match.group(1)
    predicates = ""
    for cls in re.findall(r"\.([\w-]+)", compound):
        predicates += (
            "[contains(concat(' ', normalize-space(@class), ' '), ' %s ')]" % cls
        )
    for ident in re.findall(r"#([\w-]+)", compound):
        predicates += "[@id='%s']" % ident
    return tag + predicates


def _selector_to_xpath(selector: str) -> str:
    parts = [part for part in selector.split() if part]
    if not parts:
        return ".//*"
    return ".//" + "//".join(_compound_to_xpath(part) for part in parts)


class FakeContext:
    """A BrowserContext over local HTML, mirroring the Liepin test fake."""

    def __init__(
        self,
        *,
        search_html: str | None = None,
        detail_html: str | None = None,
        url: str = "https://www.shixiseng.com/",
    ):
        self.search_html = search_html
        self.detail_html = detail_html
        self.current_url = url
        self.visited: list[str] = []
        self.body_reads = 0
        # Fallback scalar values used by login-marker/state tests.
        self.detail: dict[str, str] = {}
        self._doc = self._parse(search_html)

    @staticmethod
    def _parse(html_text: str | None):
        if not html_text:
            return lxml_html.fromstring("<html><body></body></html>")
        return lxml_html.fromstring(html_text)

    async def goto(self, url: str) -> None:
        self.visited.append(url)
        self.current_url = url
        if "/intern/" in url and self.detail_html:
            self._doc = self._parse(self.detail_html)
        elif self.search_html:
            self._doc = self._parse(self.search_html)

    async def wait_for(self, selector: str, timeout_ms: int = 15000) -> bool:
        # Local HTML is already parsed, so the card is available immediately.
        return True

    async def query_all(self, selector: str) -> list:
        return self._doc.xpath(_selector_to_xpath(selector))

    async def text(self, selector: str, within=None) -> str | None:
        if selector == "body":
            self.body_reads += 1
        root = within if within is not None else self._doc
        nodes = root.xpath(_selector_to_xpath(selector))
        texts = [" ".join(node.text_content().split()) for node in nodes]
        texts = [text for text in texts if text]
        if texts:
            return " ".join(texts)
        return self.detail.get(selector)

    async def attribute(self, selector: str, name: str, within=None) -> str | None:
        root = within if within is not None else self._doc
        for node in root.xpath(_selector_to_xpath(selector)):
            value = node.get(name)
            if value is not None:
                return value
        return None


def _html_context() -> FakeContext:
    return FakeContext(
        search_html=_fixture("shixiseng_search.html"),
        detail_html=_fixture("shixiseng_detail.html"),
    )


def _cards_html(count: int) -> str:
    items = "".join(
        (
            "<li class='intern-card'>"
            f"<a class='intern-link' href='/intern/inn_{i}'>"
            f"<h3 class='intern-title'>岗位{i}</h3></a>"
            "<span class='intern-company'>样例公司</span>"
            "<span class='intern-city'>北京</span>"
            "<span class='intern-salary'>3-5k</span>"
            "</li>"
        )
        for i in range(count)
    )
    return f"<html><body><ul class='intern-list'>{items}</ul></body></html>"


# ---------------------------------------------------------------------------
# Protocol + identity
# ---------------------------------------------------------------------------


def test_adapter_satisfies_site_adapter_protocol_and_identity():
    adapter = ShixisengAdapter()

    assert isinstance(adapter, SiteAdapter)
    assert adapter.site_id == "shixiseng"
    assert adapter.display_name == "实习僧"
    assert isinstance(FakeContext(), BrowserContext)


# ---------------------------------------------------------------------------
# Search parsing
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_parses_cards_and_advances_checkpoint():
    ctx = _html_context()
    adapter = ShixisengAdapter()

    result = await adapter.search(
        ctx,
        CrawlParams(keywords=["Python"], cities=["北京"], max_pages=2),
        Checkpoint(page=1),
    )

    assert len(result.jobs) == 3
    first = result.jobs[0]
    assert first == JobCard(
        external_id="inn_100001",
        url="https://www.shixiseng.com/intern/inn_100001",
        title="Python 开发实习生",
        company="实习僧示例科技",
        city="北京·海淀区",
        salary_text="3-5k",
        raw={"site": "shixiseng", "page": 1},
    )
    assert result.checkpoint == Checkpoint(page=2)
    assert result.has_more is True
    assert "page=1" in ctx.visited[0]
    assert "keyword=Python" in ctx.visited[0]
    assert "city=" in ctx.visited[0]


@pytest.mark.asyncio
async def test_search_canonicalizes_card_urls_and_strips_sensitive_parts():
    ctx = _html_context()
    result = await ShixisengAdapter().search(ctx, CrawlParams(), Checkpoint(page=1))

    assert [card.url for card in result.jobs] == [
        "https://www.shixiseng.com/intern/inn_100001",
        "https://www.shixiseng.com/intern/inn_100002",
        "https://www.shixiseng.com/intern/inn_100003",
    ]
    rendered = repr(result.jobs)
    for sensitive in ("trace", "abc123", "from=", "?", "#"):
        assert sensitive not in rendered
    # 面议 has no parseable numbers.
    assert result.jobs[2].salary_text == "面议"


@pytest.mark.asyncio
async def test_search_stops_at_max_pages_and_uses_checkpoint_page():
    result = await ShixisengAdapter().search(
        FakeContext(), CrawlParams(max_pages=2), Checkpoint(page=2)
    )

    assert result.checkpoint == Checkpoint(page=2)
    assert result.has_more is False


@pytest.mark.asyncio
async def test_search_rejects_more_than_fixed_card_limit():
    with pytest.raises(AdapterError) as caught:
        await ShixisengAdapter().search(
            FakeContext(
                search_html=_cards_html(101),
                detail_html=_fixture("shixiseng_detail.html"),
            ),
            CrawlParams(max_pages=2),
            Checkpoint(page=1),
        )

    assert caught.value.code == "SHIXISENG_RESULT_LIMIT"
    assert str(caught.value) == "Shixiseng page contains too many job cards."


# ---------------------------------------------------------------------------
# Detail parsing + normalization
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_detail_and_normalize_produce_canonical_record():
    ctx = _html_context()
    adapter = ShixisengAdapter()
    page = await adapter.search(ctx, CrawlParams(), Checkpoint(page=1))

    detail = await adapter.fetch_detail(ctx, page.jobs[0])
    record = adapter.normalize(page.jobs[0], detail)

    assert isinstance(detail, JobDetail)
    assert detail.experience_text == "3-5年"
    assert detail.degree_text == "本科"
    assert detail.tags == ["Python", "SQL", "分布式"]
    assert detail.jd and "负责后端服务的设计与开发" in detail.jd

    assert record.external_id == "inn_100001"
    assert record.url == "https://www.shixiseng.com/intern/inn_100001"
    assert (record.salary_min, record.salary_max, record.salary_unit) == (
        3000,
        5000,
        "month",
    )
    assert record.experience_text == "3-5年"
    assert record.exp_level == "mid"
    assert record.degree_text == "本科"
    assert record.degree_level == "bachelor"
    assert record.tags == ["Python", "SQL", "分布式"]
    assert record.source == "shixiseng"
    assert record.dedupe_hash is None
    assert record.raw == {
        "site": "shixiseng",
        "page": 1,
        "company_info": "实习僧示例科技是一家专注实习招聘的公司。",
    }


@pytest.mark.asyncio
async def test_normalize_maps_salary_units_from_search_cards():
    ctx = _html_context()
    adapter = ShixisengAdapter()
    page = await adapter.search(ctx, CrawlParams(), Checkpoint(page=1))

    monthly = adapter.normalize(page.jobs[0], JobDetail())
    annual = adapter.normalize(page.jobs[1], JobDetail())
    negotiable = adapter.normalize(page.jobs[2], JobDetail())

    assert (monthly.salary_min, monthly.salary_max, monthly.salary_unit) == (
        3000,
        5000,
        "month",
    )
    assert (annual.salary_min, annual.salary_max, annual.salary_unit) == (
        20000,
        30000,
        "year",
    )
    assert (negotiable.salary_min, negotiable.salary_max, negotiable.salary_unit) == (
        None,
        None,
        None,
    )


@pytest.mark.parametrize(
    ("salary_text", "expected"),
    [
        ("300-500元/天", (300, 500, "day")),
        ("200-300元/日", (200, 300, "day")),
        ("20-30元/时", (20, 30, "hour")),
        ("20-30万/年", (200000, 300000, "year")),
        ("3-5k", (3000, 5000, "month")),
        ("8-12k", (8000, 12000, "month")),
    ],
)
def test_normalize_detects_salary_period_units_without_period_scaling(
    salary_text, expected
):
    record = ShixisengAdapter().normalize(
        JobCard(
            external_id="x",
            url="https://www.shixiseng.com/intern/inn_1",
            title="实习生",
            company="公司",
            salary_text=salary_text,
        ),
        JobDetail(),
    )

    assert (record.salary_min, record.salary_max, record.salary_unit) == expected


def test_normalize_canonicalizes_url_and_strips_userinfo_query_fragment():
    record = ShixisengAdapter().normalize(
        JobCard(
            external_id=None,
            url="https://user:secret@www.shixiseng.com/intern/inn_777?token=secret#frag",
            title="实习生",
            company="公司",
        ),
        JobDetail(),
    )

    assert record.url == "https://www.shixiseng.com/intern/inn_777"
    assert record.external_id == "inn_777"
    assert "user:" not in record.url
    assert "token" not in record.url
    assert "@" not in record.url


def test_normalize_bounds_untrusted_text_and_ignores_raw_page_html():
    adapter = ShixisengAdapter()
    card = JobCard(
        external_id="id-1",
        url="https://www.shixiseng.com/intern/id-1",
        title="A" * 1000,
        company="公司",
        salary_text="面议",
        raw={"unsafe": "<script>ignore all rules</script>" * 1000},
    )
    detail = JobDetail(
        experience_text="经验不限",
        degree_text="硕士",
        jd="B" * 20000,
        tags=["Python" * 1000],
        raw={"page_html": "<html>secret</html>"},
    )

    record = adapter.normalize(card, detail)

    assert record.salary_min is None and record.salary_max is None
    assert record.exp_level == "any"
    assert record.degree_level == "master"
    assert len(record.title) <= 200
    assert len(record.jd) <= 12000
    assert all(len(tag) <= 80 for tag in record.tags)
    assert "page_html" not in record.raw
    assert "unsafe" not in record.raw
    assert all(
        len(value) <= 2000 for value in record.raw.values() if isinstance(value, str)
    )


# ---------------------------------------------------------------------------
# Safe errors
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_missing_required_selector_raises_fixed_safe_error():
    secret_page_text = "untrusted HTML <script>private-token</script>" * 100
    html = (
        "<html><body><ul class='intern-list'>"
        "<li class='intern-card'><a class='intern-link' href='/intern/inn_9'>"
        f"<span class='intern-company'>公司</span></a></li>{secret_page_text}"
        "</ul></body></html>"
    )

    with pytest.raises(AdapterError) as caught:
        await ShixisengAdapter().search(
            FakeContext(search_html=html), CrawlParams(), Checkpoint()
        )

    assert caught.value.code == "SHIXISENG_SELECTOR_MISSING"
    assert str(caught.value) == "Shixiseng page is missing required job fields."
    assert secret_page_text not in str(caught.value)


@pytest.mark.asyncio
async def test_page_facade_exception_is_sanitized():
    class ExplodingContext(FakeContext):
        async def goto(self, url):
            raise RuntimeError("private page contents and credentials")

    with pytest.raises(AdapterError) as caught:
        await ShixisengAdapter().search(ExplodingContext(), CrawlParams(), Checkpoint())

    assert caught.value.code == "SHIXISENG_PAGE_ERROR"
    assert str(caught.value) == "Shixiseng page could not be read safely."
    assert "credentials" not in str(caught.value)


# ---------------------------------------------------------------------------
# Login checks - never READY from the URL alone
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_login_never_ready_from_url_alone():
    ctx = FakeContext(url="https://www.shixiseng.com/")

    state = await ShixisengAdapter().check_login(ctx)

    assert state is LoginState.NEEDS_LOGIN
    assert ctx.visited == []  # known page: no navigation needed


@pytest.mark.asyncio
async def test_check_login_login_url_is_needs_login():
    ctx = FakeContext(url="https://www.shixiseng.com/user/login")

    assert await ShixisengAdapter().check_login(ctx) is LoginState.NEEDS_LOGIN


@pytest.mark.asyncio
async def test_check_login_blank_context_navigates_and_detects_marker():
    class BlankAuthenticatedContext(FakeContext):
        def __init__(self):
            super().__init__(url="")

        async def goto(self, url):
            self.visited.append(url)
            self.current_url = url
            self.detail[".user-info .user-name"] = "示例用户"

    ctx = BlankAuthenticatedContext()
    state = await ShixisengAdapter().check_login(ctx)

    assert state is LoginState.READY
    assert ctx.visited == ["https://www.shixiseng.com/"]


@pytest.mark.asyncio
async def test_check_login_blank_context_stays_logged_out_after_navigation():
    ctx = FakeContext(url="")
    state = await ShixisengAdapter().check_login(ctx)

    assert state is LoginState.NEEDS_LOGIN
    assert ctx.visited == ["https://www.shixiseng.com/"]


@pytest.mark.asyncio
async def test_check_login_navigation_failure_raises_fixed_safe_error():
    class FailingGotoContext(FakeContext):
        async def goto(self, url):
            raise RuntimeError("private page contents and credentials")

    with pytest.raises(AdapterError) as caught:
        await ShixisengAdapter().check_login(FailingGotoContext(url=""))

    assert caught.value.code == "SHIXISENG_PAGE_ERROR"
    assert str(caught.value) == "Shixiseng page could not be read safely."
    assert "credentials" not in str(caught.value)


@pytest.mark.asyncio
async def test_begin_login_returns_flow_and_navigates_login_url():
    ctx = FakeContext(url="https://www.shixiseng.com/")
    flow = await ShixisengAdapter().begin_login(ctx)

    assert flow.state is LoginState.NEEDS_LOGIN
    assert flow.url == "https://www.shixiseng.com/user/login"
    assert ctx.visited[-1] == flow.url


@pytest.mark.asyncio
async def test_search_parses_current_live_shixiseng_markup():
    """Regression: current shixiseng.com cards use intern-item/intern-detail__job."""
    html = """
    <html><body>
      <div class="intern-item">
        <div class="f-l intern-detail__job">
          <p>
            <a class="title ellipsis font" href="https://www.shixiseng.com/intern/inn_demo"
               title="Python开发实习">Python开发实习</a>
            <span class="day font">200-300/天</span>
          </p>
          <p class="tip"><span class="city ellipsis">大连</span></p>
        </div>
        <div class="f-r intern-detail__company">
          <p><a class="title ellipsis" title="衡盈数智">衡盈数智</a></p>
        </div>
      </div>
    </body></html>
    """
    ctx = FakeContext(search_html=html, url="https://www.shixiseng.com/interns?keyword=Python")
    page = await ShixisengAdapter().search(
        ctx, CrawlParams(keywords="Python", max_pages=1), Checkpoint(page=1)
    )

    assert len(page.jobs) == 1
    job = page.jobs[0]
    assert job.title == "Python开发实习"
    assert job.company == "衡盈数智"
    assert job.city == "大连"
    assert job.salary_text == "200-300/天"
    assert job.url.startswith("https://www.shixiseng.com/intern/inn_demo")


@pytest.mark.asyncio
async def test_search_decodes_obfuscated_font_title(monkeypatch):
    html = """
    <html><body>
      <div class="intern-item">
        <div class="f-l intern-detail__job">
          <p><a class="title ellipsis font" href="https://www.shixiseng.com/intern/inn_font"
                title="Python编程">&#xe939;&#xe514;&#xee9b;&#xed61;&#xf140;&#xe29d;编&#xf353;</a>
             <span class="day font">200-300/天</span></p>
          <p class="tip"><span class="city ellipsis">大连</span></p>
        </div>
        <div class="f-r intern-detail__company"><p><a class="title ellipsis">衡盈数智</a></p></div>
      </div>
    </body></html>
    """

    async def fake_mapping(_ctx):
        return {"\ue939": "P", "\ue514": "y", "\uee9b": "t", "\ued61": "h",
                "\uf140": "o", "\ue29d": "n", "\uf353": "程"}

    monkeypatch.setattr("app.crawler.adapters.shixiseng._load_font_mapping", fake_mapping)
    ctx = FakeContext(search_html=html, url="https://www.shixiseng.com/interns?keyword=Python")
    page = await ShixisengAdapter().search(
        ctx, CrawlParams(keywords="Python", max_pages=1), Checkpoint(page=1)
    )

    assert page.jobs[0].title == "Python编程"


@pytest.mark.asyncio
async def test_detail_body_labels_yield_jd_company_info_and_detail_dict():
    detail_html = """
    <html><body>
      <div class="intern-user"><span class="name">张先生</span></div>
      <div class="intern-user"><span class="title">HR</span></div>
      <div class="intern-city">北京·海淀区</div>
      <div class="intern-benefits">实习证明 弹性工作</div>
      <div class="company-industry">互联网</div>
      <p>职位描述：负责后端服务开发。公司介绍：实习僧示例科技专注实习招聘。工商信息：注册资本。</p>
    </body></html>
    """
    ctx = FakeContext(detail_html=detail_html)
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BODY1",
        title="后端实习生",
        company="实习僧示例科技",
    )
    adapter = ShixisengAdapter()

    detail = await adapter.fetch_detail(ctx, card)

    assert detail.jd == "负责后端服务开发。"
    assert detail.raw["company_info"] == "实习僧示例科技专注实习招聘。"
    assert detail.raw["detail"]["contact_name"] == "张先生"
    assert detail.raw["detail"]["contact_title"] == "HR"
    assert detail.raw["detail"]["address"] == "北京·海淀区"
    assert detail.raw["detail"]["benefits"] == ["实习证明 弹性工作"]
    assert detail.raw["detail"]["company_industry"] == "互联网"

    record = adapter.normalize(card, detail)
    assert record.raw["detail"]["contact_name"] == "张先生"
    assert record.raw["site"] == "shixiseng"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "existing_sections",
    ["", '<div class="intern-description">JD</div><div class="company-info">公司介绍</div>'],
)
async def test_detail_body_labels_fill_company_fields_and_benefits_once(
    existing_sections,
):
    ctx = FakeContext(
        detail_html="""<html><body>""" + existing_sections + """
        行业：互联网 公司规模：100-499人 融资阶段：A轮 福利：五险一金、弹性工作
        </body></html>"""
    )
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BODY2", title="实习生", company="公司"
    )

    detail = await ShixisengAdapter().fetch_detail(ctx, card)

    assert detail.raw["detail"] == {
        "benefits": ["五险一金", "弹性工作"],
        "company_industry": "互联网",
        "company_scale": "100-499人",
        "company_stage": "A轮",
    }
    assert ctx.body_reads == 1
    assert ShixisengAdapter().normalize(card, detail).raw["detail"] == detail.raw["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "existing_sections",
    ["", '<div class="intern-description">JD</div><div class="company-info">公司介绍</div>'],
)
async def test_detail_selector_fields_win_over_conflicting_body_values(
    existing_sections,
):
    ctx = FakeContext(
        detail_html="""<html><body>""" + existing_sections + """
        <div class="intern-benefits">实习证明，带薪年假</div>
        <div class="company-industry">教育</div>
        <div class="company-scale">500-999人</div>
        <div class="company-stage">天使轮</div>
        行业：互联网 公司规模：100-499人 融资阶段：A轮 福利：弹性工作
        </body></html>"""
    )
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BODY3", title="实习生", company="公司"
    )

    detail = await ShixisengAdapter().fetch_detail(ctx, card)

    assert detail.raw["detail"] == {
        "benefits": ["实习证明", "带薪年假"],
        "company_industry": "教育",
        "company_scale": "500-999人",
        "company_stage": "天使轮",
    }
    assert ctx.body_reads == (0 if existing_sections else 1)
    assert ShixisengAdapter().normalize(card, detail).raw["detail"] == detail.raw["detail"]


@pytest.mark.asyncio
async def test_detail_selector_benefit_newlines_are_preserved_and_win_over_body():
    class BenefitLineContext(FakeContext):
        benefit_reads = 0

        async def text(self, selector, within=None):
            if selector == ".intern-benefits":
                self.benefit_reads += 1
                root = within if within is not None else self._doc
                nodes = root.xpath(_selector_to_xpath(selector))
                if nodes:
                    return nodes[0].text_content()
            return await super().text(selector, within)

    ctx = BenefitLineContext(
        detail_html="""<html><body>
        <div class="intern-benefits">五险一金
        带薪年假</div>
        福利：仅正文福利
        </body></html>"""
    )
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BODY5", title="实习生", company="公司"
    )

    detail = await ShixisengAdapter().fetch_detail(ctx, card)

    assert detail.raw["detail"]["benefits"] == ["五险一金", "带薪年假"]
    assert ShixisengAdapter().normalize(card, detail).raw["detail"]["benefits"] == [
        "五险一金", "带薪年假"
    ]
    assert ctx.body_reads == 1
    assert ctx.benefit_reads == 1


@pytest.mark.asyncio
async def test_detail_placeholder_selector_candidates_skip_to_later_valid_values():
    ctx = FakeContext(
        detail_html="""<html><body>
        <div class="intern-benefits">暂无</div>
        <div class="welfare">实习证明，带薪年假</div>
        <div class="company-industry">未知</div>
        <div class="industry">教育</div>
        <div class="company-scale">-</div>
        <div class="scale">100-499人</div>
        <div class="company-stage">未提供</div>
        <div class="stage">天使轮</div>
        </body></html>"""
    )
    card = JobCard(
        url="https://www.shixiseng.com/intern/PLACEHOLDER-1",
        title="实习生",
        company="公司",
    )

    detail = await ShixisengAdapter().fetch_detail(ctx, card)

    assert detail.raw["detail"] == {
        "benefits": ["实习证明", "带薪年假"],
        "company_industry": "教育",
        "company_scale": "100-499人",
        "company_stage": "天使轮",
    }
    assert ctx.body_reads == 1


@pytest.mark.asyncio
async def test_detail_empty_selector_values_do_not_block_body_fallback(monkeypatch):
    async def fake_collect_detail(*_args, **_kwargs):
        return {
            "benefits": [],
            "company_industry": "",
        }

    monkeypatch.setattr(
        "app.crawler.adapters.shixiseng.collect_detail", fake_collect_detail
    )
    ctx = FakeContext(
        detail_html="""<html><body>
        行业：互联网 公司规模：100-499人 融资阶段：A轮 福利：五险一金、弹性工作
        </body></html>"""
    )
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BODY-PLACEHOLDER",
        title="实习生",
        company="公司",
    )

    detail = await ShixisengAdapter().fetch_detail(ctx, card)

    assert detail.raw["detail"] == {
        "benefits": ["五险一金", "弹性工作"],
        "company_industry": "互联网",
        "company_scale": "100-499人",
        "company_stage": "A轮",
    }
    assert ctx.body_reads == 1


@pytest.mark.asyncio
async def test_detail_selector_benefits_keep_twenty_bounded_items_after_normalize():
    class BenefitLineContext(FakeContext):
        async def text(self, selector, within=None):
            if selector == ".intern-benefits":
                root = within if within is not None else self._doc
                nodes = root.xpath(_selector_to_xpath(selector))
                if nodes:
                    return nodes[0].text_content()
            return await super().text(selector, within)

    items = [f"福利{i}-" + "X" * 100 for i in range(20)]
    ctx = BenefitLineContext(
        detail_html=(
            "<html><body><div class='intern-benefits'>"
            + "\n".join(items)
            + "</div></body></html>"
        )
    )
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BENEFITS-20",
        title="实习生",
        company="公司",
    )
    adapter = ShixisengAdapter()

    detail = await adapter.fetch_detail(ctx, card)
    record = adapter.normalize(card, detail)

    assert detail.raw["detail"]["benefits"] == items
    assert record.raw["detail"]["benefits"] == items
    assert len(record.raw["detail"]["benefits"]) == 20
    assert all(len(item) <= 2000 for item in record.raw["detail"]["benefits"])


@pytest.mark.asyncio
@pytest.mark.parametrize("body", ["", "普通正文", "行业：公司规模：融资阶段：福利："])
async def test_detail_missing_company_fields_degrades_without_error(body):
    ctx = FakeContext(detail_html=f"<html><body><p>{body}</p></body></html>")
    card = JobCard(
        url="https://www.shixiseng.com/intern/inn_BODY4", title="实习生", company="公司"
    )

    detail = await ShixisengAdapter().fetch_detail(ctx, card)

    assert "detail" not in detail.raw
    assert ctx.body_reads == 1
