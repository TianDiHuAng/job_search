"""Local-data parser for Shixiseng (实习僧) job pages.

Everything here is fixture/inline-HTML driven and never touches the network or a
database. The adapter mirrors the Boss/Liepin adapter contract: a small, safe
``BrowserContext`` facade in, canonical ``JobCard``/``JobDetail``/``JobRecord``
out, bounded text, and fixed ``AdapterError`` codes that never leak page content.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit
from uuid import uuid4

from app.crawler.adapters.base import AdapterError, BrowserContext
from app.crawler.types import (
    Checkpoint,
    CrawlParams,
    JobCard,
    JobDetail,
    JobRecord,
    LoginFlow,
    LoginState,
    SearchPage,
)

_ORIGIN = "https://www.shixiseng.com"
_SEARCH_PATH = "/interns"
_LOGIN_URL = f"{_ORIGIN}/user/login"
_NEUTRAL_URL = f"{_ORIGIN}/"
# Positive, logged-in-only markers. A blank/new context is first moved to a
# neutral Shixiseng page and only reports READY when one of these is present;
# the URL alone is never sufficient evidence of a session.
_AUTH_MARKERS = (".user-info .user-name", ".user-name", ".header-user-info")
_ALLOWED_HOSTS = frozenset({"www.shixiseng.com", "shixiseng.com"})
_MAX_TEXT = 200
_MAX_JD = 12000
_MAX_TAGS = 30
_MAX_TAG = 80
_MAX_RAW_TEXT = 2000
MAX_CARDS_PER_PAGE = 100
_JOB_ID = re.compile(r"/intern/([^/?#]+)", re.IGNORECASE)
_SALARY = re.compile(
    r"(?P<low>\d+(?:\.\d+)?)\s*(?P<low_unit>[kKwW千万]?)\s*[-~—至到]\s*"
    r"(?P<high>\d+(?:\.\d+)?)\s*(?P<high_unit>[kKwW千万]?)"
)


class ShixisengAdapter:
    site_id = "shixiseng"
    display_name = "实习僧"

    async def check_login(self, ctx: BrowserContext) -> LoginState:
        try:
            url = str(getattr(ctx, "current_url", "") or "")
            if self._is_login_url(url):
                return LoginState.NEEDS_LOGIN
            if not self._is_known_page(url):
                # A freshly opened persistent context usually sits on about:blank.
                # Load a neutral Shixiseng page so login is judged from real page
                # markers instead of the blank address, which always looked
                # logged out and caused every production task to pause.
                await ctx.goto(_NEUTRAL_URL)
                url = str(getattr(ctx, "current_url", "") or "")
                if self._is_login_url(url) or not self._is_known_page(url):
                    return LoginState.NEEDS_LOGIN
            if await self._has_authenticated_marker(ctx):
                return LoginState.READY
            return LoginState.NEEDS_LOGIN
        except AdapterError:
            raise
        except Exception:
            raise AdapterError(
                "SHIXISENG_PAGE_ERROR", "Shixiseng page could not be read safely."
            ) from None

    @staticmethod
    def _is_login_url(url: str) -> bool:
        return "/login" in url or "/signin" in url

    @staticmethod
    def _is_known_page(url: str) -> bool:
        if not url:
            return False
        try:
            hostname = urlsplit(url).hostname or ""
        except ValueError:
            return False
        return hostname in _ALLOWED_HOSTS

    @staticmethod
    async def _has_authenticated_marker(ctx: BrowserContext) -> bool:
        for selector in _AUTH_MARKERS:
            if await ctx.text(selector):
                return True
        return False

    async def begin_login(self, ctx: BrowserContext) -> LoginFlow:
        try:
            await ctx.goto(_LOGIN_URL)
            return LoginFlow(
                flow_id=uuid4().hex, state=LoginState.NEEDS_LOGIN, url=_LOGIN_URL
            )
        except Exception:
            raise AdapterError(
                "SHIXISENG_PAGE_ERROR", "Shixiseng page could not be read safely."
            ) from None

    async def search(
        self, ctx: BrowserContext, params: CrawlParams, checkpoint: Checkpoint
    ) -> SearchPage:
        page_num = max(1, int(checkpoint.page or 1))
        try:
            await ctx.goto(self._search_url(params, page_num))
            elements = await ctx.query_all(".intern-card")
            if len(elements) > MAX_CARDS_PER_PAGE:
                raise AdapterError(
                    "SHIXISENG_RESULT_LIMIT",
                    "Shixiseng page contains too many job cards.",
                )
            jobs: list[JobCard] = []
            for element in elements:
                title = _clean(await ctx.text(".intern-title", element), _MAX_TEXT)
                company = _clean(await ctx.text(".intern-company", element), _MAX_TEXT)
                url_value = await ctx.attribute(".intern-link", "href", element)
                if not url_value:
                    url_value = await ctx.attribute("a", "href", element)
                if not title or not company or not url_value:
                    raise AdapterError(
                        "SHIXISENG_SELECTOR_MISSING",
                        "Shixiseng page is missing required job fields.",
                    )
                url = _canonical_url(urljoin(_ORIGIN, str(url_value)))
                if not url:
                    raise AdapterError(
                        "SHIXISENG_SELECTOR_MISSING",
                        "Shixiseng page is missing required job fields.",
                    )
                jobs.append(
                    JobCard(
                        external_id=_external_id(url),
                        url=url,
                        title=title,
                        company=company,
                        city=_clean(await ctx.text(".intern-city", element), _MAX_TEXT)
                        or None,
                        salary_text=_clean(
                            await ctx.text(".intern-salary", element), _MAX_TEXT
                        )
                        or None,
                        raw={"site": self.site_id, "page": page_num},
                    )
                )
            max_pages = max(1, int(params.max_pages or 1))
            has_more = page_num < max_pages and bool(elements)
            next_checkpoint = (
                Checkpoint(page=page_num + 1) if has_more else Checkpoint(page=page_num)
            )
            return SearchPage(jobs=jobs, checkpoint=next_checkpoint, has_more=has_more)
        except AdapterError:
            raise
        except Exception:
            raise AdapterError(
                "SHIXISENG_PAGE_ERROR", "Shixiseng page could not be read safely."
            ) from None

    async def fetch_detail(self, ctx: BrowserContext, card: JobCard) -> JobDetail:
        try:
            url = _canonical_url(card.url)
            if not url:
                raise AdapterError(
                    "SHIXISENG_SELECTOR_MISSING",
                    "Shixiseng page is missing required job fields.",
                )
            await ctx.goto(url)
            qualifications = _clean(
                await ctx.text(".intern-qualifications"), _MAX_TEXT
            )
            jd = _clean(await ctx.text(".intern-description"), _MAX_JD) or None
            tag_text = _clean(await ctx.text(".intern-tags"), _MAX_TEXT)
            tags = _split_tags(tag_text)
            company_info = _clean(await ctx.text(".company-info"), _MAX_RAW_TEXT)
            return JobDetail(
                url=url,
                experience_text=_experience_text(qualifications),
                degree_text=_degree_text(qualifications),
                jd=jd,
                tags=tags,
                raw={"company_info": company_info} if company_info else {},
            )
        except AdapterError:
            raise
        except Exception:
            raise AdapterError(
                "SHIXISENG_PAGE_ERROR", "Shixiseng page could not be read safely."
            ) from None

    def normalize(self, card: JobCard, detail: JobDetail) -> JobRecord:
        url = _canonical_url(card.url or detail.url)
        external_id = _clean(card.external_id, _MAX_TEXT) or _external_id(url)
        salary_min, salary_max, salary_unit = _salary(card.salary_text)
        experience = _clean(detail.experience_text, _MAX_TEXT) or None
        degree = _clean(detail.degree_text, _MAX_TEXT) or None
        company_info = _clean(detail.raw.get("company_info"), _MAX_RAW_TEXT) or None
        raw: dict[str, str | int] = {"site": self.site_id}
        page = card.raw.get("page")
        if isinstance(page, int) and not isinstance(page, bool):
            raw["page"] = page
        if company_info:
            raw["company_info"] = company_info
        return JobRecord(
            external_id=external_id,
            url=url,
            title=_clean(card.title, _MAX_TEXT),
            company=_clean(card.company, _MAX_TEXT),
            company_info=company_info,
            city=_clean(card.city, _MAX_TEXT) or None,
            salary_text=_clean(card.salary_text, _MAX_TEXT) or None,
            salary_min=salary_min,
            salary_max=salary_max,
            salary_unit=salary_unit,
            experience_text=experience,
            exp_level=_experience_level(experience),
            degree_text=degree,
            degree_level=_degree_level(degree),
            tags=[
                tag
                for tag in (_clean(item, _MAX_TAG) for item in detail.tags[:_MAX_TAGS])
                if tag
            ],
            jd=_clean(detail.jd, _MAX_JD) or None,
            raw=raw,
            source=self.site_id,
            # dedupe_hash is intentionally omitted; the repository derives it.
            dedupe_hash=None,
        )

    @staticmethod
    def _search_url(params: CrawlParams, page: int) -> str:
        query: list[tuple[str, str]] = []
        keywords = " ".join(
            clean for item in params.keywords if (clean := _clean(item, _MAX_TEXT))
        )
        city = _clean(params.cities[0], _MAX_TEXT) if params.cities else ""
        if keywords:
            query.append(("keyword", keywords))
        if city:
            query.append(("city", city))
        query.append(("page", str(page)))
        return f"{_ORIGIN}{_SEARCH_PATH}?{urlencode(query)}"


def _clean(value: object, limit: int) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())[:limit]


def _canonical_url(value: str) -> str:
    if not value:
        return ""
    absolute = urljoin(_ORIGIN, value)
    parsed = urlsplit(absolute)
    if parsed.hostname not in _ALLOWED_HOSTS:
        return ""
    path = parsed.path.rstrip("/") or "/"
    return urlunsplit(("https", "www.shixiseng.com", path, "", ""))


def _external_id(url: str) -> str | None:
    match = _JOB_ID.search(urlsplit(url).path)
    if match:
        return match.group(1).removesuffix(".html")[:_MAX_TEXT]
    if url:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
    return None


def _salary(value: str | None) -> tuple[int | None, int | None, str | None]:
    text = _clean(value, _MAX_TEXT)
    if not text or any(token in text for token in ("面议", "薪资不限", "保密")):
        return None, None, None
    match = _SALARY.search(text)
    if not match:
        return None, None, None
    scales = {"k": 1000, "w": 10000, "千": 1000, "万": 10000, "": 1}
    low_unit = match.group("low_unit").lower()
    high_unit = match.group("high_unit").lower()
    inferred_scale = scales[high_unit or low_unit]
    low_scale = scales[low_unit] if low_unit else inferred_scale
    high_scale = scales[high_unit] if high_unit else inferred_scale
    # Detect the pay *period* the numbers are quoted in. Numbers are reported as
    # parsed (with only the K/万 currency multiplier applied); posting periods are
    # never silently converted (e.g. a daily rate is not multiplied into a month).
    if "/天" in text or "/日" in text:
        unit = "day"
    elif "/时" in text:
        unit = "hour"
    elif any(token in text for token in ("/年", "每年", "年薪")):
        unit = "year"
    else:
        unit = "month"
    return (
        int(float(match.group("low")) * low_scale),
        int(float(match.group("high")) * high_scale),
        unit,
    )


def _experience_text(value: str) -> str | None:
    match = re.search(
        r"(?:经验不限|不限经验|应届生?|在校生|\d+\s*[-~至到]\s*\d+\s*年|\d+\s*年以上|\d+\s*年以下)",
        value,
    )
    return _clean(match.group(0), _MAX_TEXT) if match else None


def _degree_text(value: str) -> str | None:
    match = re.search(
        r"(?:博士|硕士|研究生|本科|大专|专科|高中|中专|学历不限|不限学历)",
        value,
    )
    return _clean(match.group(0), _MAX_TEXT) if match else None


def _experience_level(value: str | None) -> str | None:
    text = (value or "").lower()
    if not text:
        return None
    if "不限" in text:
        return "any"
    if "应届" in text or "在校" in text or "1年" in text or "1 年" in text:
        return "entry"
    years = [int(year) for year in re.findall(r"\d+", text)]
    if years and max(years) <= 3:
        return "junior"
    if years and max(years) <= 5:
        return "mid"
    if years:
        return "senior"
    return None


def _degree_level(value: str | None) -> str | None:
    text = value or ""
    if not text:
        return None
    if "不限" in text:
        return "any"
    if "博士" in text:
        return "doctorate"
    if "硕士" in text or "研究生" in text:
        return "master"
    if "本科" in text:
        return "bachelor"
    if "大专" in text or "专科" in text:
        return "associate"
    if "高中" in text or "中专" in text:
        return "high_school"
    return None


def _split_tags(value: str) -> list[str]:
    return [
        part
        for part in (_clean(item, _MAX_TAG) for item in re.split(r"[、,，|\s]+", value))
        if part
    ][:_MAX_TAGS]
