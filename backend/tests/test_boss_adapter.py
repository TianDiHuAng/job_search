from __future__ import annotations

import pytest

from app.crawler.adapters.boss import AdapterError, BossZhipinAdapter
from app.crawler.types import Checkpoint, CrawlParams, JobCard, JobDetail, LoginState


class FakeContext:
    def __init__(self, *, listings=None, detail=None, url="https://www.zhipin.com/"):
        self.listings = listings or []
        self.detail = detail or {}
        self.current_url = url
        self.visited = []

    async def goto(self, url):
        self.visited.append(url)
        self.current_url = url

    async def query_all(self, selector):
        return self.listings if selector == ".job-card-box" else []

    async def text(self, selector, within=None):
        if within is None:
            return self.detail.get(selector)
        return within.get(selector)

    async def attribute(self, selector, name, within=None):
        if name != "href" or within is None:
            return None
        return within.get("href")


@pytest.mark.asyncio
async def test_search_normalizes_cards_and_advances_checkpoint_with_page_limit():
    ctx = FakeContext(listings=[{
        ".job-name": " Python 工程师 ",
        ".boss-name": " 示例科技 ",
        ".job-area": "北京·海淀区",
        ".salary": "20-30K·14薪",
        "href": "/job_detail/JOB-123.html?ka=search",
    }])
    adapter = BossZhipinAdapter()

    result = await adapter.search(
        ctx,
        CrawlParams(keywords=["Python"], cities=["北京"], max_pages=2),
        Checkpoint(page=1),
    )

    assert result.jobs == [JobCard(
        external_id="JOB-123",
        url="https://www.zhipin.com/job_detail/JOB-123.html",
        title="Python 工程师",
        company="示例科技",
        city="北京·海淀区",
        salary_text="20-30K·14薪",
        raw={"site": "boss", "page": 1},
    )]
    assert result.checkpoint == Checkpoint(page=2)
    assert result.has_more is True
    assert "page=1" in ctx.visited[0]
    assert "query=Python" in ctx.visited[0]


@pytest.mark.asyncio
async def test_unrecognized_sensitive_query_is_removed_from_job_urls():
    ctx = FakeContext(
        listings=[{
            ".job-name": "工程师",
            ".boss-name": "样例公司",
            "href": "/job_detail/SAFE-1.html?auth_ticket=secret&trace_nonce=private",
        }],
        detail={".job-sec-text": "岗位描述"},
    )
    adapter = BossZhipinAdapter()

    page = await adapter.search(ctx, CrawlParams(), Checkpoint())
    detail = await adapter.fetch_detail(ctx, page.jobs[0])
    record = adapter.normalize(page.jobs[0], detail)

    expected = "https://www.zhipin.com/job_detail/SAFE-1.html"
    assert page.jobs[0].url == expected
    assert detail.url == expected
    assert record.url == expected
    assert "secret" not in repr((page.jobs[0], detail, record))
    assert "private" not in repr((page.jobs[0], detail, record))


@pytest.mark.asyncio
async def test_search_stops_at_max_pages_and_uses_checkpoint_page():
    ctx = FakeContext()
    result = await BossZhipinAdapter().search(
        ctx, CrawlParams(max_pages=2), Checkpoint(page=2)
    )

    assert ctx.visited[0].endswith("page=2")
    assert result.checkpoint == Checkpoint(page=2)
    assert result.has_more is False


@pytest.mark.asyncio
async def test_search_rejects_more_than_fixed_card_limit_without_advancing():
    cards = [
        {
            ".job-name": f"岗位{i}",
            ".boss-name": "样例公司",
            "href": f"/job_detail/{i}.html",
        }
        for i in range(101)
    ]

    with pytest.raises(AdapterError) as caught:
        await BossZhipinAdapter().search(
            FakeContext(listings=cards), CrawlParams(max_pages=2), Checkpoint(page=1)
        )

    assert caught.value.code == "BOSS_RESULT_LIMIT"
    assert str(caught.value) == "Boss page contains too many job cards."


@pytest.mark.asyncio
async def test_detail_and_normalize_produce_bounded_canonical_record():
    ctx = FakeContext(detail={
        ".job-detail-header h1": "数据工程师",
        ".job-sec-text": "负责数据平台" * 1000,
        ".job-primary .text-desc": "3-5年·本科",
        ".job-tag-list": "Python、SQL",
        ".company-info": "公司介绍",
    })
    card = JobCard(
        external_id=None,
        url="https://www.zhipin.com/job_detail/ABC-9.html?ka=tracking",
        title="数据工程师",
        company="样例公司",
        city="上海",
        salary_text="20-30K·13薪",
        raw={"site": "boss", "page": 1},
    )

    detail = await BossZhipinAdapter().fetch_detail(ctx, card)
    record = BossZhipinAdapter().normalize(card, detail)

    assert isinstance(detail, JobDetail)
    assert record.external_id == "ABC-9"
    assert record.url == "https://www.zhipin.com/job_detail/ABC-9.html"
    assert (record.salary_min, record.salary_max, record.salary_unit) == (20000, 30000, "month")
    assert record.experience_text == "3-5年"
    assert record.exp_level == "mid"
    assert record.degree_text == "本科"
    assert record.degree_level == "bachelor"
    assert record.jd == "负责数据平台" * 1000
    assert len(record.jd) <= 12000
    assert record.source == "boss"
    assert record.raw == {"site": "boss", "page": 1, "company_info": "公司介绍"}


@pytest.mark.asyncio
async def test_detail_selector_benefits_are_split_lists_and_preserve_priority():
    ctx = FakeContext(
        detail={
            ".job-benefits": "暂无",
            ".job-benefit": "五险一金\n带薪年假",
        }
    )
    card = JobCard(
        url="https://www.zhipin.com/job_detail/BENEFITS-1.html",
        title="工程师",
        company="公司",
    )
    adapter = BossZhipinAdapter()

    detail = await adapter.fetch_detail(ctx, card)
    record = adapter.normalize(card, detail)

    assert detail.raw["detail"]["benefits"] == ["五险一金", "带薪年假"]
    assert record.raw["detail"]["benefits"] == ["五险一金", "带薪年假"]


@pytest.mark.asyncio
async def test_search_missing_required_selector_raises_fixed_safe_error():
    secret_page_text = "untrusted HTML <script>private-token</script>" * 100
    ctx = FakeContext(listings=[{"html": secret_page_text}])

    with pytest.raises(AdapterError) as caught:
        await BossZhipinAdapter().search(ctx, CrawlParams(), Checkpoint())

    assert str(caught.value) == "Boss page is missing required job fields."
    assert secret_page_text not in str(caught.value)
    assert caught.value.code == "BOSS_SELECTOR_MISSING"


@pytest.mark.asyncio
async def test_page_facade_exception_is_sanitized():
    class ExplodingContext(FakeContext):
        async def goto(self, url):
            raise RuntimeError("private page contents and credentials")

    with pytest.raises(AdapterError) as caught:
        await BossZhipinAdapter().search(ExplodingContext(), CrawlParams(), Checkpoint())

    assert str(caught.value) == "Boss page could not be read safely."
    assert "credentials" not in str(caught.value)


@pytest.mark.asyncio
async def test_login_hooks_use_injected_context_and_return_domain_states():
    adapter = BossZhipinAdapter()
    ready = FakeContext(
        url="https://www.zhipin.com/web/geek/job",
        detail={".user-nav .nav-figure": "me"},
    )
    login = FakeContext(url="https://www.zhipin.com/web/user/?ka=header-login")

    assert await adapter.check_login(ready) is LoginState.READY
    assert await adapter.check_login(login) is LoginState.NEEDS_LOGIN
    flow = await adapter.begin_login(login)

    assert flow.state is LoginState.NEEDS_LOGIN
    assert flow.url == "https://www.zhipin.com/web/user/?ka=header-login"
    assert login.visited[-1] == flow.url


@pytest.mark.asyncio
async def test_check_login_navigates_blank_context_and_detects_authenticated_marker():
    class BlankAuthenticatedContext(FakeContext):
        def __init__(self):
            super().__init__(url="")

        async def goto(self, url):
            self.visited.append(url)
            self.current_url = url
            self.detail[".user-nav .nav-figure"] = "me"

    ctx = BlankAuthenticatedContext()
    state = await BossZhipinAdapter().check_login(ctx)

    assert state is LoginState.READY
    assert ctx.visited == ["https://www.zhipin.com/web/geek/job"]


@pytest.mark.asyncio
async def test_check_login_blank_context_stays_logged_out_after_navigation():
    ctx = FakeContext(url="")
    state = await BossZhipinAdapter().check_login(ctx)

    assert state is LoginState.NEEDS_LOGIN
    assert ctx.visited == ["https://www.zhipin.com/web/geek/job"]


@pytest.mark.asyncio
async def test_check_login_navigation_failure_raises_fixed_safe_error():
    class FailingGotoContext(FakeContext):
        async def goto(self, url):
            raise RuntimeError("private page contents and credentials")

    with pytest.raises(AdapterError) as caught:
        await BossZhipinAdapter().check_login(FailingGotoContext(url=""))

    assert str(caught.value) == "Boss page could not be read safely."
    assert "credentials" not in str(caught.value)


def test_normalize_salary_experience_degree_and_untrusted_text_are_safe():
    adapter = BossZhipinAdapter()
    card = JobCard(
        external_id="id-1",
        url="https://www.zhipin.com/job_detail/id-1.html",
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
    assert all(len(value) <= 2000 for value in record.raw.values() if isinstance(value, str))


@pytest.mark.parametrize(
    ("salary", "minimum", "maximum", "unit"),
    [
        ("20-30K", 20000, 30000, "month"),
        ("2-3万/年", 20000, 30000, "year"),
    ],
)
def test_normalize_salary_units(salary, minimum, maximum, unit):
    record = BossZhipinAdapter().normalize(
        JobCard(title="工程师", company="公司", salary_text=salary), JobDetail()
    )

    assert (record.salary_min, record.salary_max, record.salary_unit) == (minimum, maximum, unit)


@pytest.mark.asyncio
async def test_search_parses_current_live_boss_markup():
    """Regression: current boss cards use job-card-box/company-location and a digit font."""
    ctx = FakeContext(
        listings=[{
            ".job-name": "电商客服",
            ".boss-name": "以撒医学科技有限公司",
            ".company-location": "南京·建邺区·集庆门",
            ".salary": chr(0xE038) + "-" + chr(0xE03A) + "K",
            "href": "/job_detail/7b7313d23146ff5903J_3ti4GVdY.html",
        }],
        url="https://www.zhipin.com/web/geek/jobs",
    )
    page = await BossZhipinAdapter().search(
        ctx, CrawlParams(keywords="Python", max_pages=1), Checkpoint(page=1)
    )

    assert len(page.jobs) == 1
    job = page.jobs[0]
    assert job.title == "电商客服"
    assert job.company == "以撒医学科技有限公司"
    assert job.city == "南京·建邺区·集庆门"
    assert job.salary_text == "7-9K"
    assert "7b7313d23146ff5903J_3ti4GVdY" in job.url


@pytest.mark.asyncio
async def test_card_tag_strip_populates_experience_degree_and_tags():
    ctx = FakeContext(
        listings=[{
            ".job-name": "电商客服",
            ".boss-name": "以撒医学科技有限公司",
            ".company-location": "南京·建邺区",
            ".salary": "7-9K",
            ".tag-list": "1年以内 大专 不接受居家办公 办公室坐班",
            "href": "/job_detail/tag-demo.html",
        }],
        url="https://www.zhipin.com/web/geek/jobs",
    )
    page = await BossZhipinAdapter().search(
        ctx, CrawlParams(keywords="Python", max_pages=1), Checkpoint(page=1)
    )
    record = BossZhipinAdapter().normalize(page.jobs[0], JobDetail())

    assert record.experience_text == "1年以内"
    assert record.degree_text == "大专"
    assert record.tags[:2] == ["不接受居家办公", "办公室坐班"]


@pytest.mark.asyncio
async def test_detail_body_labels_yield_jd_company_info_and_detail_dict():
    body = (
        "职位描述：负责数据平台建设。 公司介绍：示例公司专注数据服务。 "
        "工作地址：北京海淀"
    )
    ctx = FakeContext(detail={
        "body": body,
        ".boss-info .name": "王女士",
        ".boss-info .position": "招聘经理",
        ".job-address": "北京·海淀区",
        ".company-info .industry": "互联网",
        ".company-info .scale": "500-999人",
    })
    card = JobCard(
        url="https://www.zhipin.com/job_detail/BODY-1.html",
        title="数据工程师",
        company="示例公司",
    )
    adapter = BossZhipinAdapter()

    detail = await adapter.fetch_detail(ctx, card)

    assert detail.jd == "负责数据平台建设。"
    assert detail.raw["company_info"] == "示例公司专注数据服务。"
    assert detail.raw["detail"] == {
        "contact_name": "王女士",
        "contact_title": "招聘经理",
        "address": "北京·海淀区",
        "company_industry": "互联网",
        "company_scale": "500-999人",
    }

    record = adapter.normalize(card, detail)
    assert record.jd == "负责数据平台建设。"
    assert record.company_info == "示例公司专注数据服务。"
    assert record.raw["detail"]["contact_name"] == "王女士"
    assert "site" in record.raw
