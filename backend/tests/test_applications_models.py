"""Model and status-rule tests for M6 application tracking (Task 1).

These exercise the SQLModel tables added in Task 1 -- column shapes, scalar
defaults, per-user/per-application uniqueness and the pure status-transition
helpers. They intentionally avoid the repository/API/service layers that arrive
in later tasks, so they stay fast and database-only.
"""

from __future__ import annotations

import pytest
from sqlalchemy import JSON
from sqlalchemy.exc import IntegrityError

from app.applications.status import (
    ALLOWED_STATUSES,
    StatusEffects,
    can_transition,
    next_status_effects,
)
from app.models import Application, ApplicationEvent, Job, User


def _user(session, email: str) -> User:
    user = User(email=email, password_hash="test")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _job(session, user: User, external_id: str) -> Job:
    job = Job(
        user_id=user.id,
        site="boss",
        external_id=external_id,
        url=f"https://example.test/jobs/{external_id}",
        title="Backend Engineer",
        company="Example Co",
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def _application(session, user: User, job: Job) -> Application:
    application = Application(user_id=user.id, job_id=job.id)
    session.add(application)
    session.commit()
    session.refresh(application)
    return application


# --------------------------------------------------------------------------- #
# Model columns / defaults
# --------------------------------------------------------------------------- #
def test_application_defaults_and_columns(session):
    user = _user(session, "app-defaults@example.com")
    job = _job(session, user, "job-defaults")

    application = _application(session, user, job)

    assert application.status == "saved"
    assert application.notes == ""
    assert application.resume_id is None
    assert application.applied_at is None
    assert application.created_at is not None
    assert application.updated_at is not None


def test_applications_and_events_are_json_free(session):
    for model in (Application, ApplicationEvent):
        json_columns = [
            column.name
            for column in model.__table__.columns
            if isinstance(column.type, JSON)
        ]
        assert json_columns == [], (
            f"{model.__name__} should not use JSON columns: {json_columns}"
        )


def test_application_event_defaults(session):
    user = _user(session, "app-event-defaults@example.com")
    job = _job(session, user, "job-event-defaults")
    application = _application(session, user, job)

    event = ApplicationEvent(application_id=application.id, sequence=1, kind="created")
    session.add(event)
    session.commit()
    session.refresh(event)

    assert event.note == ""
    assert event.created_at is not None


def test_application_rejects_unknown_status(session):
    user = _user(session, "app-bad-status@example.com")
    job = _job(session, user, "job-bad-status")

    session.add(Application(user_id=user.id, job_id=job.id, status="teleported"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# --------------------------------------------------------------------------- #
# Uniqueness / scoping
# --------------------------------------------------------------------------- #
def test_application_unique_per_user_and_job(session):
    first = _user(session, "app-unique-a@example.com")
    second = _user(session, "app-unique-b@example.com")
    first_job = _job(session, first, "job-shared")
    second_job = _job(session, second, "job-shared")

    # The same (external) job may be tracked by two distinct users ...
    session.add_all(
        [
            Application(user_id=first.id, job_id=first_job.id),
            Application(user_id=second.id, job_id=second_job.id),
        ]
    )
    session.commit()

    # ... but one user cannot track the same job row twice.
    session.add(Application(user_id=first.id, job_id=first_job.id))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_application_event_unique_sequence_per_application(session):
    user = _user(session, "app-event-unique@example.com")
    job = _job(session, user, "job-event-unique")
    application = _application(session, user, job)

    session.add_all(
        [
            ApplicationEvent(application_id=application.id, sequence=1, kind="created"),
            ApplicationEvent(application_id=application.id, sequence=2, kind="status"),
        ]
    )
    session.commit()

    session.add(
        ApplicationEvent(application_id=application.id, sequence=2, kind="status")
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_application_event_sequence_is_per_application(session):
    user = _user(session, "app-event-scope@example.com")
    first_job = _job(session, user, "job-event-scope-a")
    second_job = _job(session, user, "job-event-scope-b")
    first_app = _application(session, user, first_job)
    second_app = _application(session, user, second_job)

    # sequence 1 may exist for each application independently.
    session.add_all(
        [
            ApplicationEvent(application_id=first_app.id, sequence=1, kind="created"),
            ApplicationEvent(application_id=second_app.id, sequence=1, kind="created"),
        ]
    )
    session.commit()

    assert first_app.id != second_app.id


# --------------------------------------------------------------------------- #
# Status rules (pure helpers)
# --------------------------------------------------------------------------- #
def test_allowed_statuses_cover_the_workflow():
    assert ALLOWED_STATUSES == {
        "saved",
        "preparing",
        "applied",
        "interviewing",
        "offer",
        "rejected",
        "archived",
    }


def test_can_transition_accepts_valid_board_moves():
    assert can_transition("saved", "preparing") is True
    assert can_transition("saved", "applied") is True
    assert can_transition("preparing", "applied") is True
    assert can_transition("applied", "interviewing") is True
    assert can_transition("interviewing", "offer") is True
    assert can_transition("offer", "rejected") is True
    assert can_transition("saved", "archived") is True
    assert can_transition("applied", "rejected") is True


def test_can_transition_rejects_unknown_statuses():
    assert can_transition("saved", "teleported") is False
    assert can_transition("teleported", "saved") is False
    assert can_transition("", "saved") is False
    assert can_transition("saved", "") is False


def test_can_transition_blocks_direct_archived_reopen_to_applied_or_offer():
    assert can_transition("archived", "applied") is False
    assert can_transition("archived", "offer") is False
    # Re-opening must go through preparing (or an earlier board status).
    assert can_transition("archived", "preparing") is True
    assert can_transition("archived", "saved") is True
    # Moving into the terminal branches is always allowed.
    assert can_transition("archived", "archived") is True
    assert can_transition("saved", "rejected") is True


def test_next_status_effects_stamps_applied_at_only_on_entry():
    assert next_status_effects("preparing", "applied") == StatusEffects(
        set_applied_at=True
    )
    assert next_status_effects(None, "applied") == StatusEffects(set_applied_at=True)
    assert next_status_effects("applied", "applied").set_applied_at is False
    assert next_status_effects("applied", "interviewing").set_applied_at is False
    assert next_status_effects("saved", "preparing").set_applied_at is False
    assert next_status_effects("saved", "rejected").set_applied_at is False
