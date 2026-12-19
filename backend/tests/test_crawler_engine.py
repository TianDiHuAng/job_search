from __future__ import annotations

from datetime import timedelta
import pytest
from sqlmodel import Session, select

from app.crawler.adapters.base import AdapterError
from app.crawler.engine import CrawlEngine
from app.crawler.repository import CrawlRepository
from app.crawler.types import Checkpoint, CrawlParams, JobCard, JobDetail, JobRecord, SearchPage
from app.models import CrawlTask, CrawlTaskEvent, Job, SiteSession, User
from app.worker import run_worker


class FakeContext:
    current_url = "https://example.test/search"


class FakeBrowser:
    async def get_context(self, user_id: str, site: str, storage_ref: str) -> FakeContext:
        assert (user_id, site, storage_ref) == ("1", "fake", "opaque")
        return FakeContext()


class FakeAdapter:
    site_id = "fake"
    display_name = "Fake"

    def __init__(self, *, pages: int = 3, boundary_action=None, failure: Exception | None = None):
        self.pages = pages
        self.read_pages: list[int] = []
        self.boundary_action = boundary_action
        self.failure = failure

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
            raw={"page": page, "html": "<script>secret</script>", "cookie": "cookie-secret"},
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
            raw={"page": page, "html": "<html>should not persist</html>", "cookie": "nope"},
            dedupe_hash=f"hash-{page}",
        )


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
