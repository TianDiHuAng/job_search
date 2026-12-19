from __future__ import annotations

from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from sqlmodel import Session, SQLModel, select
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.crawler.adapters.base import AdapterError
from app.crawler.adapters.boss import BossZhipinAdapter
from app.crawler.engine import CrawlEngine
from app.crawler.repository import CrawlRepository
from app.crawler.types import Checkpoint, CrawlParams, JobCard, JobDetail, JobRecord, LoginState, SearchPage
from app.models import CrawlTask, CrawlTaskEvent, Job, SiteSession, User
from app.worker import run_worker


class FakeContext:
    current_url = "https://example.test/search"


class FakeBrowser:
    async def get_context(self, user_id: str, site: str, storage_ref: str) -> FakeContext:
        assert (user_id, site, storage_ref) == ("1", "fake", "opaque")
        return FakeContext()


class FreshLoginContext:
    """Blank context that only reveals a login marker after neutral navigation."""

    def __init__(self, *, authenticated: bool):
        self.current_url = ""
        self.authenticated = authenticated
        self.visited: list[str] = []
        self.detail: dict[str, str] = {}

    async def goto(self, url: str) -> None:
        self.visited.append(url)
        self.current_url = url
        if self.authenticated:
            self.detail[".user-nav .nav-figure"] = "me"

    async def query_all(self, selector: str):
        return []

    async def text(self, selector: str, within=None):
        return self.detail.get(selector)

    async def attribute(self, selector: str, name: str, within=None):
        return None


class LoginBrowser:
    def __init__(self, context: FreshLoginContext):
        self.context = context

    async def get_context(self, user_id: str, site: str, storage_ref: str) -> FreshLoginContext:
        return self.context


class FakeAdapter:
    site_id = "fake"
    display_name = "Fake"

    def __init__(self, *, pages: int = 3, boundary_action=None, failure: Exception | None = None):
        self.pages = pages
        self.read_pages: list[int] = []
        self.boundary_action = boundary_action
        self.failure = failure
        self.login_state = LoginState.READY

    async def check_login(self, ctx):
        return self.login_state

    async def search(self, ctx, params, checkpoint):
        page = checkpoint.page
        self.read_pages.append(page)
        if self.failure:
            raise self.failure
        if self.boundary_action and page == 2:
            self.boundary_action()
        cards = [JobCard(
            external_id=None,
            url=f"https://example.test/jobs/{page}?tracking=secret",
            title=f"Engineer {page}",
            company="Example",
            city="Hong Kong",
            raw={
                "page": page,
                "html": "<script>secret</script>",
                "cookie": "private-cookie=value",
                "description": "<div>html-like value</div>",
                "note": "Bearer abcdefghijklmnopqrstuvwxyz1234567890",
            },
        )]
        has_more = page < self.pages
        return SearchPage(jobs=cards, checkpoint=Checkpoint(page=page + 1), has_more=has_more)

    async def fetch_detail(self, ctx, card):
        return JobDetail(url=card.url, jd="Role details", raw={"description": "safe"})

    def normalize(self, card, detail):
        page = int(card.raw["page"])
        return JobRecord(
            external_id=None,
            url=f"https://example.test/jobs/{page}",
            title=card.title,
            company=card.company,
            city=card.city,
            jd=detail.jd,
            raw={
                "page": page,
                "html": "<html>should not persist</html>",
                "cookie": "nope",
                "description": "<section>drop me</section>",
                "note": "Bearer abcdefghijklmnopqrstuvwxyz1234567890",
            },
            dedupe_hash=f"hash-{page}",
        )


class LoginCheckAdapter(FakeAdapter):
    """Use the real Boss login check while keeping fake search/detail behavior."""

    async def check_login(self, ctx):
        return await BossZhipinAdapter().check_login(ctx)


def _seed(session_factory, *, status="queued", pages=3, site="fake"):
    with Session(session_factory) as session:
        user = User(email=f"{site}-{id(session)}@example.test", password_hash="test")
        session.add(user)
        session.commit()
        session.refresh(user)
        session.add(SiteSession(user_id=user.id, site=site, status="ready", storage_ref="opaque"))
        task = CrawlTask(
            user_id=user.id,
            site=site,
            status=status,
            params={"keywords": ["engineer"], "cities": ["Hong Kong"], "max_pages": pages},
            checkpoint={"page": 1},
        )
        session.add(task)
        session.commit()
        session.refresh(task)
        return task.id, user.id


def _engine(session_factory, adapter, *, lease_seconds=30):
    repo = CrawlRepository(session_factory, lease_seconds=lease_seconds)
    return CrawlEngine(repo, FakeBrowser(), {adapter.site_id: adapter})


def _task(session_factory, task_id):
    with Session(session_factory) as session:
        return session.get(CrawlTask, task_id)


def test_claim_next_task_grants_one_active_lease(session, engine):
    user = User(email="claim-exclusive@example.test", password_hash="test")
    session.add(user)
    session.commit()
    first = CrawlTask(user_id=user.id, site="fake")
    session.add(first)
    session.commit()
    repository = CrawlRepository(lambda: Session(session.get_bind()))

    claimed = repository.claim_next_task("worker-a")
    second_claim = repository.claim_next_task("worker-b")

    assert claimed.id == first.id
    assert claimed.status == "running"
    assert claimed.worker_id == "worker-a"
    assert second_claim is None


def test_repository_rejects_duplicate_active_user_site_task(session):
    user = User(email="active-unique@example.test", password_hash="test")
    session.add(user)
    session.commit()
    session.add(CrawlTask(user_id=user.id, site="fake", status="queued"))
    session.commit()

    session.add(CrawlTask(user_id=user.id, site="fake", status="queued"))
    with pytest.raises(Exception):
        session.commit()


def test_page_commit_upserts_jobs_checkpoint_progress_and_sequenced_event(engine):
    task_id, user_id = _seed(engine, pages=1)
    adapter = FakeAdapter(pages=1)
    crawler = _engine(engine, adapter)
    assert crawler.claim_next_task("worker-a").id == task_id

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        events = session.exec(select(CrawlTaskEvent).where(CrawlTaskEvent.task_id == task_id)).all()
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert task.status == "completed"
    assert task.checkpoint == {"page": 2}
    assert task.progress["pages_completed"] == 1
    assert task.stats["jobs_saved"] == 1
    assert [event.sequence for event in events] == sorted(event.sequence for event in events)
    assert len(jobs) == 1
    assert jobs[0].url == "https://example.test/jobs/1"
    assert "html" not in jobs[0].raw and "cookie" not in jobs[0].raw
    assert "script" not in str(jobs[0].raw)
    assert "description" not in jobs[0].raw
    assert "note" not in jobs[0].raw
    assert "reference" not in jobs[0].raw


def test_missing_external_id_dedupes_by_hash_per_user_and_site(engine):
    task_id, user_id = _seed(engine, pages=2)
    adapter = FakeAdapter(pages=2)
    # Both pages normalize to the same identity to exercise the no-external-ID path.
    adapter.normalize = lambda card, detail: JobRecord(
        external_id=None, url="https://example.test/jobs/latest", title="Engineer",
        company="Example", dedupe_hash="same-hash", raw={"safe": True}
    )
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    with Session(engine) as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert len(jobs) == 1
    assert jobs[0].url == "https://example.test/jobs/latest"


def test_missing_external_id_and_dedupe_hash_falls_back_to_content_hash(engine):
    task_id, user_id = _seed(engine, pages=2)
    adapter = FakeAdapter(pages=2)
    # Neither identity field is present: the repository must derive a stable
    # content hash so repeated pages collapse into one user/site job.
    adapter.normalize = lambda card, detail: JobRecord(
        external_id=None, url="https://example.test/jobs/latest", title="Engineer",
        company="Example", city="Hong Kong", dedupe_hash=None, raw={"safe": True}
    )
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    with Session(engine) as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert len(jobs) == 1
    assert jobs[0].external_id is None
    assert jobs[0].dedupe_hash


def test_external_id_upsert_updates_existing_user_site_job(engine):
    task_id, user_id = _seed(engine, pages=2)
    adapter = FakeAdapter(pages=2)
    adapter.normalize = lambda card, detail: JobRecord(
        external_id="stable-job-id", url=f"https://example.test/jobs/{card.raw['page']}",
        title=f"Engineer {card.raw['page']}", company="Example", dedupe_hash="different-hash",
    )
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    with Session(engine) as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert len(jobs) == 1
    assert jobs[0].external_id == "stable-job-id"
    assert jobs[0].title == "Engineer 2"
    assert jobs[0].url == "https://example.test/jobs/2"


def test_task_controls_only_apply_legal_transitions(engine):
    task_id, _ = _seed(engine)
    crawler = _engine(engine, FakeAdapter())

    assert not crawler.resume_task(task_id)
    assert crawler.pause_task(task_id)
    assert crawler.resume_task(task_id)
    assert crawler.cancel_task(task_id)
    assert not crawler.resume_task(task_id)
    assert _task(engine, task_id).status == "cancelled"


def test_pause_at_page_boundary_commits_current_page_and_never_reads_fourth_page(engine):
    task_id, _ = _seed(engine, pages=5)
    adapter = FakeAdapter(pages=5)
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    adapter.boundary_action = lambda: crawler.pause_task(task_id)

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    assert adapter.read_pages == [1, 2]
    assert _task(engine, task_id).status == "paused"


def test_cancel_at_page_boundary_commits_current_page_and_never_reads_fourth_page(engine):
    task_id, _ = _seed(engine, pages=5)
    adapter = FakeAdapter(pages=5)
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    adapter.boundary_action = lambda: crawler.cancel_task(task_id)

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    assert adapter.read_pages == [1, 2]
    task = _task(engine, task_id)
    assert task.status == "cancelled"
    assert task.progress["pages_completed"] == 2


def test_resume_during_inflight_page_keeps_existing_worker_lease(engine):
    task_id, _ = _seed(engine, pages=3)
    adapter = FakeAdapter(pages=3)
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    claims = []

    def pause_then_resume():
        assert crawler.pause_task(task_id)
        assert crawler.resume_task(task_id)
        claims.append(crawler.claim_next_task("worker-b"))

    adapter.boundary_action = pause_then_resume
    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    assert adapter.read_pages == [1, 2, 3]
    assert claims == [None]
    assert _task(engine, task_id).status == "completed"


def test_resume_uses_last_committed_checkpoint(engine):
    task_id, _ = _seed(engine, status="paused", pages=4)
    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        task.checkpoint = {"page": 3, "cursor": "committed"}
        session.commit()
    adapter = FakeAdapter(pages=4)
    crawler = _engine(engine, adapter)

    assert crawler.resume_task(task_id)
    crawler.claim_next_task("worker-a")
    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    assert adapter.read_pages == [3, 4]
    assert _task(engine, task_id).status == "completed"


def test_expired_running_lease_is_reclaimed(engine):
    task_id, _ = _seed(engine)
    repository = CrawlRepository(engine, lease_seconds=10)
    claimed = repository.claim_next_task("worker-old")
    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        task.lease_until = task.updated_at - timedelta(seconds=1)
        session.commit()

    recovered = repository.claim_next_task("worker-new")

    assert claimed.worker_id == "worker-old"
    assert recovered.id == task_id
    assert recovered.worker_id == "worker-new"
    assert recovered.status == "running"


def test_expired_worker_cannot_commit_page(engine):
    task_id, _ = _seed(engine)
    repository = CrawlRepository(engine, lease_seconds=10)
    repository.claim_next_task("worker-a")
    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        task.lease_until = task.updated_at - timedelta(seconds=1)
        session.commit()

    with pytest.raises(RuntimeError, match="lease was lost"):
        repository.commit_page(task_id, "worker-a", [], {"page": 2}, page_number=1)


def test_expired_lease_blocks_renew_stop_and_finish(engine):
    task_id, _ = _seed(engine)
    repository = CrawlRepository(engine, lease_seconds=10)
    repository.claim_next_task("worker-a")
    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        task.lease_until = task.updated_at - timedelta(seconds=1)
        session.commit()

    assert repository.renew_lease(task_id, "worker-a") is False
    assert repository.stop_at_boundary(task_id, "worker-a") == "lost"
    assert repository.finish_task(task_id, "worker-a", "completed") is False
    assert _task(engine, task_id).status == "running"


def test_release_lease_requeues_running_task(engine):
    task_id, _ = _seed(engine)
    repository = CrawlRepository(engine)
    repository.claim_next_task("worker-old")

    assert repository.release_lease(task_id, "worker-old")
    reclaimed = repository.claim_next_task("worker-new")

    assert reclaimed.id == task_id
    assert reclaimed.worker_id == "worker-new"


def test_repository_operations_persist_with_autoflush_disabled(tmp_path):
    """Production uses autoflush=False; every state change must still persist."""
    from app import models  # noqa: F401
    from app.db import Base

    db_engine = create_engine(
        f"sqlite:///{tmp_path / 'prod-like.db'}",
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    Base.metadata.create_all(db_engine)
    task_id, user_id = _seed(db_engine, pages=2)
    factory = sessionmaker(
        bind=db_engine, class_=Session, autoflush=False, expire_on_commit=False
    )
    repository = CrawlRepository(factory, lease_seconds=60)

    def snapshot():
        with factory() as session:
            task = session.get(CrawlTask, task_id)
            return (
                task.status,
                task.worker_id,
                task.lease_until,
                dict(task.checkpoint),
                dict(task.progress),
                dict(task.stats),
            )

    assert repository.claim_next_task("worker-a").id == task_id
    status, worker, lease, *_ = snapshot()
    assert status == "running" and worker == "worker-a" and lease is not None

    assert repository.pause_task(task_id) is True
    assert snapshot()[0] == "paused"

    assert repository.resume_task(task_id) is True
    assert snapshot()[0] == "running"

    assert repository.release_lease(task_id, "worker-a") is True
    status, worker, lease, *_ = snapshot()
    assert status == "queued" and worker is None and lease is None

    assert repository.claim_next_task("worker-b").worker_id == "worker-b"
    lease_before = snapshot()[2]
    record = JobRecord(
        external_id="prod-1",
        url="https://example.test/jobs/1",
        title="Engineer",
        company="Example",
    )
    assert repository.commit_page(task_id, "worker-b", [record], {"page": 2}, page_number=1) == 1
    status, worker, lease, checkpoint, progress, stats = snapshot()
    assert checkpoint == {"page": 2}
    assert progress.get("pages_completed") == 1
    assert stats.get("jobs_saved") == 1
    assert lease is not None and lease_before is not None and lease > lease_before

    assert repository.finish_task(task_id, "worker-b", "completed") is True
    status, worker, lease, checkpoint, progress, stats = snapshot()
    assert status == "completed" and worker is None and lease is None

    with factory() as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert len(jobs) == 1
    db_engine.dispose()


def test_concurrent_task_controls_keep_state_and_event_sequences_consistent(tmp_path):
    db_engine = create_engine(f"sqlite:///{tmp_path / 'concurrent.db'}", connect_args={"check_same_thread": False, "timeout": 10})
    from app import models  # noqa: F401
    from app.db import Base
    Base.metadata.create_all(db_engine)
    factory = sessionmaker(bind=db_engine, class_=Session, expire_on_commit=False)
    with factory() as session:
        user = User(email="concurrent-controls@example.test", password_hash="test")
        session.add(user)
        session.commit()
        task = CrawlTask(user_id=user.id, site="fake")
        session.add(task)
        session.commit()
        task_id = task.id
    first = CrawlRepository(factory)
    second = CrawlRepository(factory)
    barrier = Barrier(2)

    def pause():
        barrier.wait()
        return first.pause_task(task_id)

    def cancel():
        barrier.wait()
        return second.cancel_task(task_id)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda fn: fn(), (pause, cancel)))

    with factory() as session:
        task = session.get(CrawlTask, task_id)
        events = session.exec(select(CrawlTaskEvent).where(CrawlTaskEvent.task_id == task_id).order_by(CrawlTaskEvent.sequence)).all()
    assert task.status in {"paused", "cancelled"}
    assert [event.sequence for event in events] == list(range(1, len(events) + 1))
    db_engine.dispose()


def test_repository_canonical_url_drops_userinfo_query_and_fragment(engine):
    task_id, user_id = _seed(engine, pages=1)
    repository = CrawlRepository(engine)
    repository.claim_next_task("worker-a")
    record = JobRecord(external_id="safe-id", url="https://person:password@example.test/jobs/1?token=private#top", title="Engineer", company="Example")

    repository.commit_page(task_id, "worker-a", [record], {"page": 2}, page_number=1)

    with Session(engine) as session:
        job = session.exec(select(Job).where(Job.user_id == user_id)).one()
    assert job.url == "https://example.test/jobs/1"
    assert "password" not in job.url and "private" not in job.url


def test_expired_session_is_paused_safely_before_search(engine):
    task_id, _ = _seed(engine, pages=2)
    adapter = FakeAdapter(pages=2)
    adapter.login_state = LoginState.EXPIRED
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    assert task.status == "paused"
    assert task.error_code == "SESSION_EXPIRED"
    assert task.error_message == "The site session expired. Please sign in again."
    assert adapter.read_pages == []


def test_needs_login_session_pauses_safely_before_search(engine):
    task_id, _ = _seed(engine, pages=2)
    adapter = FakeAdapter(pages=2)
    adapter.login_state = LoginState.NEEDS_LOGIN
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    assert task.status == "paused"
    assert task.error_code == "SESSION_EXPIRED"
    assert adapter.read_pages == []


def test_check_login_fresh_context_authenticated_then_crawls(engine):
    task_id, _ = _seed(engine, pages=2)
    adapter = LoginCheckAdapter(pages=2)
    context = FreshLoginContext(authenticated=True)
    crawler = CrawlEngine(
        CrawlRepository(engine, lease_seconds=30),
        LoginBrowser(context),
        {adapter.site_id: adapter},
    )
    crawler.claim_next_task("worker-a")

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    assert task.status == "completed"
    assert adapter.read_pages == [1, 2]
    assert context.visited[:1] == ["https://www.zhipin.com/web/geek/job"]


def test_check_login_fresh_context_logged_out_pauses_before_search(engine):
    task_id, _ = _seed(engine, pages=2)
    adapter = LoginCheckAdapter(pages=2)
    context = FreshLoginContext(authenticated=False)
    crawler = CrawlEngine(
        CrawlRepository(engine, lease_seconds=30),
        LoginBrowser(context),
        {adapter.site_id: adapter},
    )
    crawler.claim_next_task("worker-a")

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    assert task.status == "paused"
    assert task.error_code == "SESSION_EXPIRED"
    assert adapter.read_pages == []
    assert context.visited[:1] == ["https://www.zhipin.com/web/geek/job"]


def test_adapter_failure_persists_only_fixed_safe_error(engine):
    task_id, _ = _seed(engine, pages=4)
    adapter = FakeAdapter(failure=AdapterError("BOSS_PAGE_ERROR", "safe adapter message"))
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    assert task.status == "failed"
    assert task.error_code == "BOSS_PAGE_ERROR"
    assert task.error_message == "The site page could not be read safely."
    assert "secret" not in str(task.error_message)
    assert adapter.read_pages == [1]


def test_overflow_page_fails_before_next_page_is_read(engine):
    task_id, _ = _seed(engine, pages=5)
    adapter = FakeAdapter(pages=5)
    async def overflow(ctx, params, checkpoint):
        adapter.read_pages.append(checkpoint.page)
        return SearchPage(
            jobs=[JobCard(url=f"https://example.test/{i}", title="x", company="y") for i in range(101)],
            checkpoint=Checkpoint(page=checkpoint.page + 1), has_more=True,
        )
    adapter.search = overflow
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")

    import asyncio
    asyncio.run(crawler.run_once(task_id, "worker-a"))

    assert adapter.read_pages == [1]
    task = _task(engine, task_id)
    assert task.status == "failed"
    assert task.error_code == "RESULT_LIMIT"


def test_page_write_rolls_back_jobs_checkpoint_and_event_if_event_append_fails(engine, monkeypatch):
    task_id, user_id = _seed(engine, pages=1)
    adapter = FakeAdapter(pages=1)
    crawler = _engine(engine, adapter)
    crawler.claim_next_task("worker-a")
    monkeypatch.setattr(crawler.repository, "_append_event", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("db")))

    import asyncio
    with pytest.raises(RuntimeError):
        asyncio.run(crawler.run_once(task_id, "worker-a"))

    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
        events = session.exec(select(CrawlTaskEvent).where(CrawlTaskEvent.task_id == task_id)).all()
    assert task.checkpoint == {"page": 1}
    assert task.progress == {}
    assert jobs == []
    assert [event.kind for event in events] == ["started"]


def test_worker_entrypoint_delegates_to_injected_engine():
    class StubEngine:
        called = False

        async def run_forever(self):
            self.called = True

    stub = StubEngine()

    import asyncio
    asyncio.run(run_worker(stub))

    assert stub.called


# ---------------------------------------------------------------------------
# C1: lease heartbeat + bounded page-failure safeguard
# ---------------------------------------------------------------------------


class SlowDetailAdapter:
    """A page whose per-card detail work is slower than a tiny lease."""

    site_id = "fake"
    display_name = "Slow"

    def __init__(self, cards, delay: float):
        self.cards = cards
        self.delay = delay

    async def check_login(self, ctx):
        return LoginState.READY

    async def search(self, ctx, params, checkpoint):
        return SearchPage(jobs=self.cards, checkpoint=Checkpoint(page=2), has_more=False)

    async def fetch_detail(self, ctx, card):
        import asyncio

        await asyncio.sleep(self.delay)
        return JobDetail(url=card.url, jd="Role details")

    def normalize(self, card, detail):
        return JobRecord(
            external_id=card.external_id,
            url=card.url,
            title=card.title,
            company=card.company,
            dedupe_hash=card.external_id,
        )


def test_lease_heartbeat_keeps_lease_alive_through_slow_detail_work(engine):
    """A page that outlives the initial lease still commits thanks to the heartbeat."""
    import asyncio

    task_id, user_id = _seed(engine, pages=1)
    cards = [
        JobCard(
            external_id=f"slow-{i}",
            url=f"https://example.test/slow/{i}",
            title=f"Role {i}",
            company="Example",
        )
        for i in range(10)
    ]
    # lease=1s; total detail work ~1.2s. The heartbeat renews every 50ms.
    crawler = CrawlEngine(
        CrawlRepository(engine, lease_seconds=1),
        FakeBrowser(),
        {"fake": SlowDetailAdapter(cards, delay=0.12)},
        heartbeat_interval=0.05,
    )
    assert crawler.claim_next_task("worker-a").id == task_id

    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    with Session(engine) as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert task.status == "completed"
    assert len(jobs) == 10


def test_slow_page_without_heartbeat_cannot_commit(engine):
    """Control: with no renewal, detail work outlives the lease and commit fails."""
    import asyncio

    task_id, user_id = _seed(engine, pages=1)
    cards = [
        JobCard(
            external_id=f"slow-{i}",
            url=f"https://example.test/slow/{i}",
            title=f"Role {i}",
            company="Example",
        )
        for i in range(10)
    ]
    crawler = CrawlEngine(
        CrawlRepository(engine, lease_seconds=1),
        FakeBrowser(),
        {"fake": SlowDetailAdapter(cards, delay=0.12)},
        heartbeat_interval=100.0,
    )
    crawler.claim_next_task("worker-a")

    asyncio.run(crawler.run_once(task_id, "worker-a"))

    task = _task(engine, task_id)
    with Session(engine) as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert task.status != "completed"
    assert jobs == []
    # The bounded retry kept the task alive for a later attempt rather than spinning.
    assert task.progress.get("page_attempts", {}).get("1") == 1


def test_page_commit_failure_repeatedly_past_cap_ends_failed_and_not_reclaimed(engine, monkeypatch):
    """A page that never commits must reach a terminal failed state, not spin forever."""
    import asyncio

    from app.crawler.repository import LeaseLostError

    task_id, _ = _seed(engine, pages=1)
    adapter = FakeAdapter(pages=1)
    crawler = _engine(engine, adapter)

    def always_lose_lease(*args, **kwargs):
        raise LeaseLostError("Crawler lease was lost.")

    monkeypatch.setattr(crawler.repository, "commit_page", always_lose_lease)

    for _ in range(6):
        claimed = crawler.repository.claim_next_task("worker-a")
        if claimed is None:
            break
        asyncio.run(crawler.run_once(claimed.id, "worker-a"))

    task = _task(engine, task_id)
    assert task.status == "failed"
    assert task.error_code == "LEASE_LOST"
    assert task.error_message == "The crawl page could not be committed because the worker lease was lost."
    # A terminal task is never re-claimed.
    assert crawler.repository.claim_next_task("worker-b") is None


# ---------------------------------------------------------------------------
# C1: heartbeat distinguishes a graceful pause from a true lease loss
# ---------------------------------------------------------------------------


def test_heartbeat_stops_without_losing_lease_when_task_paused(engine):
    import asyncio

    from app.crawler.engine import _HeartbeatState

    task_id, _ = _seed(engine, pages=1)
    repository = CrawlRepository(engine, lease_seconds=30)
    repository.claim_next_task("worker-a")
    crawler = CrawlEngine(repository, FakeBrowser(), {})
    crawler.heartbeat_interval = 0.02
    assert crawler.pause_task(task_id)

    state = _HeartbeatState()
    asyncio.run(
        asyncio.wait_for(
            crawler._lease_heartbeat(task_id, "worker-a", state), timeout=2
        )
    )
    # A user pause is not a lease loss; the page should stop at its boundary.
    assert state.lost is False


def test_heartbeat_marks_lost_when_lease_expired(engine):
    import asyncio

    from app.crawler.engine import _HeartbeatState

    task_id, _ = _seed(engine, pages=1)
    repository = CrawlRepository(engine, lease_seconds=30)
    repository.claim_next_task("worker-a")
    crawler = CrawlEngine(repository, FakeBrowser(), {})
    crawler.heartbeat_interval = 0.02
    with Session(engine) as session:
        task = session.get(CrawlTask, task_id)
        task.lease_until = task.updated_at - timedelta(seconds=1)
        session.commit()

    state = _HeartbeatState()
    asyncio.run(
        asyncio.wait_for(
            crawler._lease_heartbeat(task_id, "worker-a", state), timeout=2
        )
    )
    assert state.lost is True


# ---------------------------------------------------------------------------
# I3: same-page duplicate identity must not fail the whole page transaction
# ---------------------------------------------------------------------------


def _autoflush_off_repository(tmp_path, name: str):
    from app import models  # noqa: F401
    from app.db import Base

    db_engine = create_engine(
        f"sqlite:///{tmp_path / name}", connect_args={"check_same_thread": False, "timeout": 10}
    )
    Base.metadata.create_all(db_engine)
    factory = sessionmaker(bind=db_engine, class_=Session, autoflush=False, expire_on_commit=False)
    return db_engine, factory


def test_commit_page_dedupes_same_external_id_within_one_batch(tmp_path):
    db_engine, factory = _autoflush_off_repository(tmp_path, "dedupe-eid.db")
    task_id, user_id = _seed(db_engine, pages=1)
    repository = CrawlRepository(factory)
    repository.claim_next_task("worker-a")

    records = [
        JobRecord(external_id="dup-1", url="https://example.test/a", title="First", company="Example"),
        JobRecord(external_id="dup-1", url="https://example.test/b", title="Second", company="Example"),
    ]
    saved = repository.commit_page(task_id, "worker-a", records, {"page": 2}, page_number=1)

    with factory() as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert saved == 1
    assert len(jobs) == 1
    assert jobs[0].title == "Second"
    db_engine.dispose()


def test_commit_page_dedupes_same_content_without_external_id(tmp_path):
    db_engine, factory = _autoflush_off_repository(tmp_path, "dedupe-hash.db")
    task_id, user_id = _seed(db_engine, pages=1)
    repository = CrawlRepository(factory)
    repository.claim_next_task("worker-a")

    records = [
        JobRecord(external_id=None, url="https://example.test/a", title="Same", company="Co", city="HK"),
        JobRecord(external_id=None, url="https://example.test/b", title="Same", company="Co", city="HK"),
    ]
    saved = repository.commit_page(task_id, "worker-a", records, {"page": 2}, page_number=1)

    with factory() as session:
        jobs = session.exec(select(Job).where(Job.user_id == user_id)).all()
    assert saved == 1
    assert len(jobs) == 1
    assert jobs[0].external_id is None
    assert jobs[0].dedupe_hash
    db_engine.dispose()


# ---------------------------------------------------------------------------
# Per-site fixed adapter error codes map to friendly fixed messages
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "message"),
    [
        ("LIEPIN_PAGE_ERROR", "The site page could not be read safely."),
        ("LIEPIN_SELECTOR_MISSING", "The site page is missing required job fields."),
        ("LIEPIN_RESULT_LIMIT", "The site page contains too many job cards."),
        ("SHIXISENG_PAGE_ERROR", "The site page could not be read safely."),
        (
            "SHIXISENG_SELECTOR_MISSING",
            "The site page is missing required job fields.",
        ),
        ("SHIXISENG_RESULT_LIMIT", "The site page contains too many job cards."),
    ],
)
def test_engine_maps_new_site_error_codes_to_fixed_safe_messages(code, message):
    from app.crawler.engine import _ERROR_MESSAGES

    assert _ERROR_MESSAGES[code] == message
    assert _ERROR_MESSAGES[code] != _ERROR_MESSAGES["ADAPTER_ERROR"]
