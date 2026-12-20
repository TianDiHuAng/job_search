"""Offline fallback-selector and variant-markup tests for the site adapters.

These tests prove the *additive* multi-selector fallbacks:

- An alternate-markup fixture per site (class names different from the primary)
  still parses correctly through the fallback selectors.
- Search degrades to a safe empty ``SearchPage`` when no candidate card
  container matches, and detail degrades to an all-empty ``JobDetail`` when no
  candidate detail selector matches (no crash, no raw HTML leaked).
- The registry's ``auth_markers`` stay in sync with each adapter's marker list,
  and READY is only ever reached from a positive marker (never URL-only).

Everything is local: the fake ``BrowserContext`` parses fixtures with lxml and
answers the adapter facade through a tiny CSS-to-XPath subset. No network and no
real site is touched.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from lxml import html as lxml_html

from app.crawler.adapters import boss, leipin, shixiseng
from app.crawler.adapters.boss import BossZhipinAdapter
from app.crawler.adapters.leipin import LeipinAdapter
from app.crawler.adapters.shixiseng import ShixisengAdapter
from app.crawler.sites import SITE_REGISTRY
from app.crawler.types import (
    Checkpoint,
    CrawlParams,
    JobCard,
    LoginState,
)

_FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> str:
    return (_FIXTURES / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Minimal HTML-backed BrowserContext fake (mirrors the per-adapter fakes)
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


def _parse(html_text: str | None):
    if not html_text:
        return lxml_html.fromstring("<html><body></body></html>")
    return lxml_html.fromstring(html_text)


class HtmlContext:
    """A BrowserContext over local HTML with per-site detail-URL routing."""

    def __init__(
        self,
        *,
        search_html: str | None = None,
        detail_html: str | None = None,
        detail_markers: tuple[str, ...] = (),
        url: str = "about:blank",
    ):
        self.search_html = search_html
        self.detail_html = detail_html
        self.detail_markers = detail_markers
        self.current_url = url
        self.visited: list[str] = []
        self._doc = _parse(search_html)

    async def goto(self, url: str) -> None:
        self.visited.append(url)
        self.current_url = url
        if self.detail_html is not None and any(
            marker in url for marker in self.detail_markers
        ):
            self._doc = _parse(self.detail_html)
        elif self.search_html is not None:
            self._doc = _parse(self.search_html)

    async def query_all(self, selector: str) -> list:
        return self._doc.xpath(_selector_to_xpath(selector))

    async def text(self, selector: str, within=None) -> str | None:
        root = within if within is not None else self._doc
        nodes = root.xpath(_selector_to_xpath(selector))
        texts = [" ".join(node.text_content().split()) for node in nodes]
        texts = [text for text in texts if text]
        if texts:
            return " ".join(texts)
        return None

    async def attribute(self, selector: str, name: str, within=None) -> str | None:
        root = within if within is not None else self._doc
        for node in root.xpath(_selector_to_xpath(selector)):
            value = node.get(name)
            if value is not None:
                return value
        return None


def _variant_context(site_id: str) -> HtmlContext:
    # Fixture files follow the adapter module naming (``leipin``) while the
    # registry/adapter site id is ``liepin``; map accordingly.
    prefix = {"boss": "boss", "liepin": "leipin", "shixiseng": "shixiseng"}[site_id]
    return HtmlContext(
        search_html=_fixture(f"{prefix}_search_variant.html"),
        detail_html=_fixture(f"{prefix}_detail_variant.html"),
        detail_markers={
            "boss": ("/job_detail/",),
            "liepin": ("/job/",),
            "shixiseng": ("/intern/",),
        }[site_id],
    )


# ---------------------------------------------------------------------------
# Variant markup parses through the fallback selectors
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_boss_variant_markup_parses_via_fallback():
    ctx = _variant_context("boss")
    adapter = BossZhipinAdapter()

    page = await adapter.search(
        ctx, CrawlParams(keywords=["数据"], cities=["北京"], max_pages=2), Checkpoint(page=1)
    )

    assert [card.external_id for card in page.jobs] == ["VAR-100001", "VAR-100002"]
    first = page.jobs[0]
    assert first.url == "https://www.zhipin.com/job_detail/VAR-100001.html"
    assert first.title == "Python 数据工程师"
    assert first.company == "变体示例科技"
    assert first.city == "北京·海淀区"
    assert first.salary_text == "30-50K·14薪"
    # Primary container class is genuinely absent in the variant fixture.
    assert await ctx.query_all(".job-card-box") == []

    detail = await adapter.fetch_detail(ctx, first)
    assert detail.experience_text == "3-5年"
    assert detail.degree_text == "本科"
    assert detail.jd and "数据平台建设" in detail.jd
    assert detail.tags == ["Python", "SQL", "数据仓库"]

    record = adapter.normalize(first, detail)
    assert record.raw["company_info"] == "变体示例科技是一家数据服务公司。"
    assert (record.salary_min, record.salary_max, record.salary_unit) == (
        30000,
        50000,
        "month",
    )


@pytest.mark.asyncio
async def test_leipin_variant_markup_parses_via_fallback():
    ctx = _variant_context("liepin")
    adapter = LeipinAdapter()

    page = await adapter.search(
        ctx, CrawlParams(keywords=["数据"], cities=["北京"], max_pages=2), Checkpoint(page=1)
    )

    assert [card.external_id for card in page.jobs] == ["VAR-200001", "VAR-200002"]
    first = page.jobs[0]
    assert first.url == "https://www.liepin.com/job/VAR-200001.shtml"
    assert first.title == "Python 数据工程师"
    assert first.company == "变体猎聘科技"
    assert first.city == "北京·海淀区"
    assert first.salary_text == "30-50k·14薪"
    # Primary container class is genuinely absent in the variant fixture.
    assert await ctx.query_all(".job-card") == []

    detail = await adapter.fetch_detail(ctx, first)
    assert detail.experience_text == "3-5年"
    assert detail.degree_text == "本科"
    assert detail.jd and "数据平台建设" in detail.jd
    assert detail.tags == ["Python", "SQL", "数据仓库"]

    record = adapter.normalize(first, detail)
    assert record.raw["company_info"] == "变体猎聘科技是一家数据服务公司。"


@pytest.mark.asyncio
async def test_shixiseng_variant_markup_parses_via_fallback():
    ctx = _variant_context("shixiseng")
    adapter = ShixisengAdapter()

    page = await adapter.search(
        ctx, CrawlParams(keywords=["数据"], cities=["北京"], max_pages=2), Checkpoint(page=1)
    )

    assert [card.external_id for card in page.jobs] == ["VAR-300001", "VAR-300002"]
    first = page.jobs[0]
    assert first.url == "https://www.shixiseng.com/intern/VAR-300001"
    assert first.title == "Python 数据实习生"
    assert first.company == "变体实习科技"
    assert first.city == "北京·海淀区"
    assert first.salary_text == "4-6k"
    # Primary container class is genuinely absent in the variant fixture.
    assert await ctx.query_all(".intern-card") == []

    detail = await adapter.fetch_detail(ctx, first)
    assert detail.experience_text == "3-5年"
    assert detail.degree_text == "本科"
    assert detail.jd and "数据平台建设" in detail.jd
    assert detail.tags == ["Python", "SQL", "数据仓库"]

    record = adapter.normalize(first, detail)
    assert record.raw["company_info"] == "变体实习科技是一家数据服务公司。"


# ---------------------------------------------------------------------------
# All selectors absent -> safe empty/None (never crash)
# ---------------------------------------------------------------------------

_EMPTY_HTML = "<html><body><div class='unrelated'>nothing to parse</div></body></html>"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter", "site_id", "marker"),
    [
        (BossZhipinAdapter(), "boss", "/job_detail/"),
        (LeipinAdapter(), "liepin", "/job/"),
        (ShixisengAdapter(), "shixiseng", "/intern/"),
    ],
)
async def test_search_with_no_recognized_cards_returns_safe_empty(adapter, site_id, marker):
    ctx = HtmlContext(search_html=_EMPTY_HTML, detail_markers=(marker,))

    page = await adapter.search(ctx, CrawlParams(max_pages=3), Checkpoint(page=2))

    assert page.jobs == []
    assert page.has_more is False
    # No cards means the checkpoint does not advance.
    assert page.checkpoint == Checkpoint(page=2)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter", "site_id", "card_url", "marker"),
    [
        (BossZhipinAdapter(), "boss", "https://www.zhipin.com/job_detail/NONE-1.html", "/job_detail/"),
        (LeipinAdapter(), "liepin", "https://www.liepin.com/job/NONE-1.shtml", "/job/"),
        (ShixisengAdapter(), "shixiseng", "https://www.shixiseng.com/intern/NONE-1", "/intern/"),
    ],
)
async def test_detail_with_no_recognized_selectors_returns_safe_empty(
    adapter, site_id, card_url, marker
):
    ctx = HtmlContext(detail_html=_EMPTY_HTML, detail_markers=(marker,))
    card = JobCard(url=card_url, title="t", company="c")

    detail = await adapter.fetch_detail(ctx, card)

    assert detail.experience_text is None
    assert detail.degree_text is None
    assert detail.jd is None
    assert detail.tags == []
    assert detail.raw == {}


# ---------------------------------------------------------------------------
# Registry auth markers stay in sync with each adapter, READY only on a marker
# ---------------------------------------------------------------------------


def test_registry_auth_markers_match_adapter_modules():
    modules = {"boss": boss, "liepin": leipin, "shixiseng": shixiseng}
    for site_id, module in modules.items():
        assert SITE_REGISTRY[site_id].auth_markers == tuple(module._AUTH_MARKERS), site_id
        # The broadened list still starts with the original primary marker.
        assert SITE_REGISTRY[site_id].auth_markers, site_id


class _LoginFake:
    def __init__(self, url: str, texts: dict[str, str] | None = None):
        self.current_url = url
        self._texts = texts or {}
        self.visited: list[str] = []

    async def goto(self, url: str) -> None:
        self.visited.append(url)
        self.current_url = url

    async def query_all(self, selector: str) -> list:
        return []

    async def text(self, selector: str, within=None) -> str | None:
        return self._texts.get(selector)

    async def attribute(self, selector: str, name: str, within=None) -> str | None:
        return None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("adapter", "home", "broadened_marker"),
    [
        (BossZhipinAdapter(), "https://www.zhipin.com/web/geek/job", ".user-nav .user-name"),
        (LeipinAdapter(), "https://www.liepin.com/", ".header-user .user-name"),
        (ShixisengAdapter(), "https://www.shixiseng.com/", ".user-bar .user-name"),
    ],
)
async def test_broadened_marker_yields_ready_but_url_alone_does_not(
    adapter, home, broadened_marker
):
    # A broadened, positive marker still produces READY.
    assert (
        await adapter.check_login(_LoginFake(url=home, texts={broadened_marker: "me"}))
        is LoginState.READY
    )
    # The same known page with no marker stays logged out: never URL-only READY.
    assert await adapter.check_login(_LoginFake(url=home)) is LoginState.NEEDS_LOGIN
