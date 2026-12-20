"""Deterministic M7 multi-site contract tests (Task 5 integrated acceptance).

These pin the end-to-end acceptance criteria for the extra job sites
(猎聘 / Liepin and 实习僧 / Shixiseng) without ever touching the network, a real
recruitment site, a browser, or the real runtime database:

(a) ``SiteId`` exposes boss/liepin/shixiseng and ``SITE_REGISTRY`` keys match it;
(b) the production adapter map (``worker.build_adapters``) is keyed exactly by the
    registry keys and every adapter carries the matching ``site_id``/class;
(c) the browser-service ``goto`` allowlist permits each registry host over https
    and rejects a non-registry host plus a plain-http target with a fixed 400;
(d) ``GET /api/site-sessions?site=liepin`` returns only Liepin's status row and an
    unknown ``site`` is a fixed 400 (omitted still lists every supported site);
(e) each adapter normalizes a small inline fixture card/detail into the canonical
    ``JobRecord`` (salary/experience/degree/tags + canonical URL), with no network.

Everything here is fixture/inline-data driven; ``normalize`` is pure and the page
facades are local fakes.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app import worker
from app.crawler.adapters.boss import BossZhipinAdapter
from app.crawler.adapters.leipin import LeipinAdapter
from app.crawler.adapters.shixiseng import ShixisengAdapter
from app.crawler.browser_api import create_app as create_browser_app
from app.crawler.sites import SITE_REGISTRY, allowed_hosts
from app.crawler.types import JobCard, JobDetail, JobRecord, SiteId
from app.models import SiteSession, User


def _me(client, headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _seed_session(engine, user_id: int, *, site: str, status: str = "ready") -> None:
    with Session(engine) as session:
        session.add(
            SiteSession(
                user_id=user_id,
                site=site,
                status=status,
                storage_ref="seed-ref",
            )
        )
        session.commit()


# ---------------------------------------------------------------------------
# (a) SiteId members and registry keys line up
# ---------------------------------------------------------------------------


def test_site_id_and_registry_keys_align():
    assert {SiteId.BOSS.value, SiteId.LEIPIN.value, SiteId.SHIXISENG.value} == {
        "boss",
        "liepin",
        "shixiseng",
    }
    assert set(SITE_REGISTRY) == {site.value for site in SiteId}


# ---------------------------------------------------------------------------
# (b) Production adapter map matches the registry, with the right classes
# ---------------------------------------------------------------------------


def test_production_adapter_map_matches_registry_and_classes():
    adapters = worker.build_adapters()

    assert set(adapters) == set(SITE_REGISTRY)
    expected_classes = {
        "boss": BossZhipinAdapter,
        "liepin": LeipinAdapter,
        "shixiseng": ShixisengAdapter,
    }
    for site_id, adapter in adapters.items():
        assert adapter.site_id == site_id
        assert isinstance(adapter, expected_classes[site_id])


# ---------------------------------------------------------------------------
# (c) Browser goto allowlist permits registry hosts and rejects others with 400
# ---------------------------------------------------------------------------


class _FakePage:
    def __init__(self) -> None:
        self.url = "about:blank"

    async def goto(self, url: str, **_options) -> None:
        self.url = url


class _FakeContext:
    def __init__(self) -> None:
        self.pages: list[_FakePage] = []

    async def new_page(self) -> _FakePage:
        page = _FakePage()
        self.pages.append(page)
        return page


class _FakeProvider:
    def __init__(self) -> None:
        self.context = _FakeContext()

    async def get_context(self, user_id: str, site: str, storage_ref: str) -> _FakeContext:
        return self.context

    async def close_readiness(self) -> None:
        return None

    async def check_readiness(self) -> bool:
        return True


def test_browser_goto_allows_registry_hosts_and_rejects_others(engine):
    provider = _FakeProvider()
    with Session(engine) as session:
        user = User(email="goto-contract@example.test", password_hash="test")
        session.add(user)
        session.commit()
        session.refresh(user)
        session.add(
            SiteSession(user_id=user.id, site="boss", status="ready", storage_ref="ref")
        )
        session.commit()
        user_id = user.id

    token = "goto-contract-token"
    app = create_browser_app(
        provider, session_factory=lambda: Session(engine), worker_token=token
    )
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as client:
        opened = client.post(
            "/internal/contexts",
            headers=headers,
            json={"user_id": user_id, "site": "boss"},
        )
        assert opened.status_code == 200
        context_id = opened.json()["context_id"]

        # Every registry host (https) is allowed.
        for host in sorted(allowed_hosts()):
            response = client.post(
                f"/internal/contexts/{context_id}/goto",
                headers=headers,
                json={"url": f"https://{host}/"},
            )
            assert response.status_code == 200, host

        # A non-registry host, a suffix-trick host, and plain http are rejected.
        rejected = (
            "https://evil.example.com/",
            "https://zhipin.com.evil.example/",
            "http://www.zhipin.com/web/geek/job",
        )
        for url in rejected:
            response = client.post(
                f"/internal/contexts/{context_id}/goto",
                headers=headers,
                json={"url": url},
            )
            assert response.status_code == 400, url


# ---------------------------------------------------------------------------
# (d) GET /api/site-sessions honors the optional site query param
# ---------------------------------------------------------------------------


def test_site_sessions_honors_optional_site_filter(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    _seed_session(engine, user_id, site="liepin", status="ready")

    # Provided + valid: only that site's status row.
    liepin = client.get(
        "/api/site-sessions", headers=auth_headers, params={"site": "liepin"}
    )
    assert liepin.status_code == 200, liepin.text
    body = liepin.json()
    assert [row["site"] for row in body] == ["liepin"]
    assert body[0]["status"] == "ready"

    # Provided + valid but no saved row: still only that site, default status.
    boss = client.get(
        "/api/site-sessions", headers=auth_headers, params={"site": "boss"}
    )
    assert boss.status_code == 200, boss.text
    assert [row["site"] for row in boss.json()] == ["boss"]
    assert boss.json()[0]["status"] == "needs_login"

    # Provided but unsupported: a fixed 400.
    unknown = client.get(
        "/api/site-sessions", headers=auth_headers, params={"site": "unknown"}
    )
    assert unknown.status_code == 400

    # Omitted: every supported site (unchanged behaviour).
    all_rows = client.get("/api/site-sessions", headers=auth_headers)
    assert all_rows.status_code == 200
    assert {row["site"] for row in all_rows.json()} == {
        site.value for site in SiteId
    }


# ---------------------------------------------------------------------------
# (e) Adapters normalize inline fixture cards/details into canonical JobRecords
# ---------------------------------------------------------------------------

_CANONICAL_CASES = [
    pytest.param(
        LeipinAdapter(),
        JobCard(
            external_id=None,
            url="https://user:pw@www.liepin.com/job/100001.shtml?token=secret#frag",
            title="Python 高级工程师",
            company="猎聘示例科技",
            city="北京",
            salary_text="25-40k·15薪",
        ),
        JobDetail(
            experience_text="3-5年",
            degree_text="本科",
            jd="负责后端服务的设计与开发",
            tags=["Python", "SQL", "分布式"],
        ),
        dict(
            external_id="100001",
            url="https://www.liepin.com/job/100001.shtml",
            salary_min=25000,
            salary_max=40000,
            salary_unit="month",
            exp_level="mid",
            degree_level="bachelor",
            tags=["Python", "SQL", "分布式"],
        ),
        id="liepin",
    ),
    pytest.param(
        ShixisengAdapter(),
        JobCard(
            external_id=None,
            url="https://user:pw@www.shixiseng.com/intern/inn_100001?ref=x#frag",
            title="Python 开发实习生",
            company="实习僧示例科技",
            city="北京",
            salary_text="3-5k",
        ),
        JobDetail(
            experience_text="3-5年",
            degree_text="本科",
            jd="负责后端服务的设计与开发",
            tags=["Python", "SQL", "分布式"],
        ),
        dict(
            external_id="inn_100001",
            url="https://www.shixiseng.com/intern/inn_100001",
            salary_min=3000,
            salary_max=5000,
            salary_unit="month",
            exp_level="mid",
            degree_level="bachelor",
            tags=["Python", "SQL", "分布式"],
        ),
        id="shixiseng",
    ),
]


@pytest.mark.parametrize("adapter, card, detail, expected", _CANONICAL_CASES)
def test_adapter_normalizes_inline_fixture_to_canonical_record(
    adapter, card, detail, expected
):
    record = adapter.normalize(card, detail)

    assert isinstance(record, JobRecord)
    assert record.source == adapter.site_id
    assert record.dedupe_hash is None
    assert record.external_id == expected["external_id"]
    assert record.url == expected["url"]
    # Canonical URL strips userinfo/query/fragment.
    assert "@" not in record.url
    assert "?" not in record.url
    assert "#" not in record.url
    assert (record.salary_min, record.salary_max, record.salary_unit) == (
        expected["salary_min"],
        expected["salary_max"],
        expected["salary_unit"],
    )
    assert record.exp_level == expected["exp_level"]
    assert record.degree_level == expected["degree_level"]
    assert record.tags == expected["tags"]
