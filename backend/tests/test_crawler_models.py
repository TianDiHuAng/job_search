from dataclasses import is_dataclass

import pytest
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from app.crawler.types import (
    Checkpoint,
    CrawlParams,
    JobCard,
    JobDetail,
    JobRecord,
    LoginFlow,
    LoginState,
    SearchPage,
    SiteId,
)
from app.models import CrawlTask, CrawlTaskEvent, Job, JobPreference, SiteSession, User


def _user(session, email: str) -> User:
    user = User(email=email, password_hash="test")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def test_crawler_domain_types_are_dataclasses_and_site_id_is_enum():
    assert all(
        is_dataclass(kind)
        for kind in (CrawlParams, JobCard, JobDetail, JobRecord, SearchPage, Checkpoint, LoginFlow)
    )
    assert issubclass(SiteId, str)
    assert issubclass(LoginState, str)


def test_json_fields_have_independent_empty_defaults(session):
    user = _user(session, "crawler-json@example.com")
    other_user = _user(session, "crawler-json-other@example.com")
    task_one = CrawlTask(user_id=user.id, site="boss")
    task_two = CrawlTask(user_id=other_user.id, site="boss")
    preference = JobPreference(user_id=user.id)
    session.add_all([task_one, task_two, preference])
    session.commit()

    assert task_one.params == {}
    assert task_one.checkpoint == {}
    assert task_one.progress == {}
    assert task_one.stats == {}
    assert task_two.params is not task_one.params
    assert preference.target_roles == []
    assert preference.cities == []


def test_site_session_and_preference_are_unique_per_user(session):
    first = _user(session, "crawler-unique-a@example.com")
    second = _user(session, "crawler-unique-b@example.com")
    session.add_all([
        SiteSession(user_id=first.id, site="boss"),
        SiteSession(user_id=second.id, site="boss"),
        JobPreference(user_id=first.id),
        JobPreference(user_id=second.id),
    ])
    session.commit()

    session.add(SiteSession(user_id=first.id, site="boss"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    session.add(JobPreference(user_id=first.id))
    with pytest.raises(IntegrityError):
        session.commit()


def test_job_identity_is_user_scoped_and_has_canonical_fields(session):
    first = _user(session, "crawler-job-a@example.com")
    second = _user(session, "crawler-job-b@example.com")
    kwargs = dict(
        site="boss",
        external_id="job-123",
        url="https://example.test/jobs/123",
        title="Backend Engineer",
        company="Example",
        salary_text="20-30K",
        salary_min=20000,
        salary_max=30000,
        salary_unit="month",
        experience_text="3-5 years",
        exp_level="mid",
        degree_text="Bachelor",
        degree_level="bachelor",
        tags=["Python", "SQL"],
        dedupe_hash="same-content",
    )
    session.add_all([Job(user_id=first.id, **kwargs), Job(user_id=second.id, **kwargs)])
    session.commit()

    first_job = session.exec(select(Job).where(Job.user_id == first.id)).one()
    assert (first_job.salary_min, first_job.salary_max) == (20000, 30000)
    assert (first_job.exp_level, first_job.degree_level) == ("mid", "bachelor")
    assert first_job.tags == ["Python", "SQL"]

    session.add(Job(user_id=first.id, **kwargs))
    with pytest.raises(IntegrityError):
        session.commit()


def test_crawl_task_statuses_are_supported(session):
    user = _user(session, "crawler-status@example.com")
    task = CrawlTask(user_id=user.id, site="boss")
    session.add(task)
    session.commit()
    assert task.status == "queued"
    assert {"queued", "running", "paused", "completed", "failed", "cancelled"} >= {
        task.status
    }


def test_crawl_task_rejects_unsupported_status(session):
    user = _user(session, "crawler-invalid-status@example.com")
    session.add(CrawlTask(user_id=user.id, site="boss", status="working"))

    with pytest.raises(IntegrityError):
        session.commit()


def test_only_one_active_task_per_user_and_site(session):
    user = _user(session, "crawler-active@example.com")
    session.add(CrawlTask(user_id=user.id, site="boss", status="queued"))
    session.commit()

    session.add(CrawlTask(user_id=user.id, site="boss", status="running"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    session.add(CrawlTask(user_id=user.id, site="boss", status="completed"))
    session.commit()


def test_crawl_task_event_has_json_payload(session):
    user = _user(session, "crawler-event@example.com")
    task = CrawlTask(user_id=user.id, site="boss")
    session.add(task)
    session.commit()
    event = CrawlTaskEvent(task_id=task.id, sequence=1, kind="queued", message="Queued")
    session.add(event)
    session.commit()
    assert event.payload == {}
