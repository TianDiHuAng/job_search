"""Focused API + repository tests for the M6 application tracking endpoints (Task 2).

These prove the Task 2 contract end to end against the isolated in-memory database
used by the rest of the suite (no network, no LLM key configured):

* every application route requires bearer auth (401);
* creating an application is idempotent per ``(user, job)`` -- a re-create returns
  the same row instead of inserting a duplicate;
* creating validates job/resume ownership (fixed 404) and never accepts another
  user's job or resume;
* a status move appends exactly one contiguous ``ApplicationEvent`` and stamps
  ``applied_at`` the first time an application enters ``applied`` (never
  overwritten on re-entry);
* an unknown or blocked status move is a fixed 422;
* notes can be patched without disturbing the status timeline;
* list supports a status filter and pagination and never leaks across users;
* cross-user get/patch/delete is always a fixed 404; a successful delete is 204
  and removes the timeline events too;
* ``ApplicationOut`` is an allow-list: compact job summary + optional score +
  events, with no raw job fields, keys, or credentials;
* the repository exposes the same behaviour directly (contiguous sequence,
  typed invalid-transition error).
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.applications.repository import ApplicationRepository, InvalidStatusTransition
from app.applications.status import ALLOWED_STATUSES
from app.models import Application, ApplicationEvent, Job, MatchReport, Resume
from app.routers import applications as applications_module


# ---------------------------------------------------------------------------
# Seeding helpers (direct DB writes against the per-test engine)
# ---------------------------------------------------------------------------


def _me(client: TestClient, headers: dict[str, str]) -> int:
    return client.get("/api/auth/me", headers=headers).json()["id"]


def _seed_job(
    engine,
    user_id: int,
    *,
    title: str = "Backend Engineer",
    company: str = "Example Co",
    city: str = "Shanghai",
    site: str = "boss",
    jd: str = "Python SQL backend role",
) -> int:
    with Session(engine) as session:
        job = Job(
            user_id=user_id,
            site=site,
            external_id=str(uuid.uuid4()),
            url="https://example.test/jobs/1",
            title=title,
            company=company,
            city=city,
            jd=jd,
            salary_text="20-30K",
            raw={"secret_cookie": "should-not-leak"},
        )
        session.add(job)
        session.commit()
        session.refresh(job)
        return job.id


def _seed_resume(engine, user_id: int, *, name: str = "Resume") -> int:
    with Session(engine) as session:
        resume = Resume(user_id=user_id, name=name, data={})
        session.add(resume)
        session.commit()
        session.refresh(resume)
        return resume.id


def _seed_report(engine, user_id: int, job_id: int, resume_id: int, *, score: int) -> int:
    with Session(engine) as session:
        report = MatchReport(
            user_id=user_id,
            job_id=job_id,
            resume_id=resume_id,
            score=score,
            verdict="strong" if score >= 80 else "fair",
            dimensions={},
            matched_skills=[],
            missing_skills=[],
            reasons=[],
            gaps=[],
            engine="rules",
            model=None,
        )
        session.add(report)
        session.commit()
        session.refresh(report)
        return report.id


def _count_applications(engine, user_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(Application).where(Application.user_id == user_id)
            ).all()
        )


def _count_events(engine, application_id: int) -> int:
    with Session(engine) as session:
        return len(
            session.exec(
                select(ApplicationEvent).where(
                    ApplicationEvent.application_id == application_id
                )
            ).all()
        )


def _create(client: TestClient, headers: dict[str, str], job_id: int, resume_id=None):
    body: dict = {"job_id": job_id}
    if resume_id is not None:
        body["resume_id"] = resume_id
    return client.post("/api/applications", headers=headers, json=body)


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------


def test_all_application_routes_require_bearer_auth(client):
    assert client.post("/api/applications", json={"job_id": 1}).status_code == 401
    assert client.get("/api/applications").status_code == 401
    assert client.get("/api/applications/1").status_code == 401
    assert client.patch("/api/applications/1", json={"status": "applied"}).status_code == 401
    assert client.delete("/api/applications/1").status_code == 401


def test_application_routes_are_registered():
    paths = {route.path for route in applications_module.router.routes}
    assert "/api/applications" in paths
    assert "/api/applications/{application_id}" in paths


# ---------------------------------------------------------------------------
# Idempotent creation
# ---------------------------------------------------------------------------


def test_create_is_idempotent_per_user_and_job(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)

    first = _create(client, auth_headers, job_id, resume_id)
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["job_id"] == job_id
    assert body["resume_id"] == resume_id
    assert body["status"] == "saved"
    assert body["applied_at"] is None
    assert body["events"] == []
    first_id = body["id"]

    second = _create(client, auth_headers, job_id, resume_id)
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first_id
    assert _count_applications(engine, user_id) == 1


def test_create_without_resume_is_allowed(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)

    response = _create(client, auth_headers, job_id)
    assert response.status_code == 200, response.text
    assert response.json()["resume_id"] is None


def test_create_validates_job_and_resume_ownership(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_id = _seed_job(engine, user_id)
    other_job = _seed_job(engine, other_id)
    other_resume = _seed_resume(engine, other_id)

    missing = _create(client, auth_headers, 999999)
    assert missing.status_code == 404
    assert missing.json()["detail"] == applications_module._ERR_JOB_NOT_FOUND

    cross_job = _create(client, auth_headers, other_job)
    assert cross_job.status_code == 404
    assert cross_job.json()["detail"] == applications_module._ERR_JOB_NOT_FOUND

    cross_resume = _create(client, auth_headers, job_id, other_resume)
    assert cross_resume.status_code == 404
    assert cross_resume.json()["detail"] == applications_module._ERR_RESUME_NOT_FOUND


# ---------------------------------------------------------------------------
# Status moves + contiguous timeline + applied_at
# ---------------------------------------------------------------------------


def test_status_move_appends_contiguous_event_and_sets_applied_at(
    client, engine, auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    preparing = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "preparing"},
    )
    assert preparing.status_code == 200, preparing.text
    body = preparing.json()
    assert body["status"] == "preparing"
    assert body["applied_at"] is None
    assert [e["sequence"] for e in body["events"]] == [1]

    applied = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "applied"},
    )
    assert applied.status_code == 200, applied.text
    body = applied.json()
    assert body["status"] == "applied"
    assert body["applied_at"] is not None
    first_applied_at = body["applied_at"]
    assert [e["sequence"] for e in body["events"]] == [1, 2]

    interviewing = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "interviewing"},
    )
    assert interviewing.status_code == 200, interviewing.text
    assert [e["sequence"] for e in interviewing.json()["events"]] == [1, 2, 3]
    assert interviewing.json()["applied_at"] == first_applied_at

    # Re-entering ``applied`` must not overwrite the original applied_at, but it
    # still appends one contiguous event.
    reentered = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "applied"},
    )
    assert reentered.status_code == 200, reentered.text
    assert reentered.json()["applied_at"] == first_applied_at
    assert [e["sequence"] for e in reentered.json()["events"]] == [1, 2, 3, 4]
    assert _count_events(engine, application_id) == 4


def test_invalid_and_blocked_status_moves_are_422(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    unknown = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "teleported"},
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"] == applications_module._ERR_INVALID_STATUS

    # archived -> applied is blocked by the status rules; still a fixed 422.
    archived = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "archived"},
    )
    assert archived.status_code == 200
    blocked = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "applied"},
    )
    assert blocked.status_code == 422
    assert blocked.json()["detail"] == applications_module._ERR_INVALID_STATUS


def test_list_rejects_unknown_status_filter(client, auth_headers):
    response = client.get("/api/applications?status=teleported", headers=auth_headers)
    assert response.status_code == 422
    assert response.json()["detail"] == applications_module._ERR_INVALID_STATUS


# ---------------------------------------------------------------------------
# Notes
# ---------------------------------------------------------------------------


def test_notes_patch_does_not_disturb_timeline(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    patched = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"notes": "  follow up on Friday  "},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["notes"] == "  follow up on Friday  "
    assert patched.json()["events"] == []

    both = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "preparing", "notes": "prep done"},
    )
    assert both.status_code == 200, both.text
    assert both.json()["status"] == "preparing"
    assert both.json()["notes"] == "prep done"
    assert [e["sequence"] for e in both.json()["events"]] == [1]


# ---------------------------------------------------------------------------
# Follow-up reminder date
# ---------------------------------------------------------------------------


def test_follow_up_set_and_clear_via_patch(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    when = "2027-01-15T09:00:00+00:00"
    set_response = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"next_follow_up_at": when},
    )
    assert set_response.status_code == 200, set_response.text
    body = set_response.json()
    assert body["next_follow_up_at"] is not None
    assert datetime.fromisoformat(body["next_follow_up_at"]).year == 2027
    # Setting a reminder is not a status change: no timeline event, status intact.
    assert body["status"] == "saved"
    assert body["events"] == []
    assert _count_events(engine, application_id) == 0

    # An explicit null clears the reminder.
    cleared = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"next_follow_up_at": None},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["next_follow_up_at"] is None
    assert cleared.json()["events"] == []


def test_follow_up_combined_with_status_and_notes(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    when = "2027-02-01T08:30:00+00:00"
    combined = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={
            "status": "preparing",
            "notes": "prep done",
            "next_follow_up_at": when,
        },
    )
    assert combined.status_code == 200, combined.text
    body = combined.json()
    assert body["status"] == "preparing"
    assert body["notes"] == "prep done"
    assert body["next_follow_up_at"] is not None
    # Only the status move appends an event; the reminder does not.
    assert [e["sequence"] for e in body["events"]] == [1]
    assert _count_events(engine, application_id) == 1


def test_follow_up_cross_user_is_404(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    response = client.patch(
        f"/api/applications/{application_id}",
        headers=other_auth_headers,
        json={"next_follow_up_at": "2027-01-15T09:00:00+00:00"},
    )
    assert response.status_code == 404
    assert response.json()["detail"] == applications_module._ERR_APPLICATION_NOT_FOUND


def test_follow_up_invalid_datetime_is_422(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    response = client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"next_follow_up_at": "not-a-date"},
    )
    assert response.status_code == 422
    # The reminder was not persisted by the rejected request.
    got = client.get(f"/api/applications/{application_id}", headers=auth_headers)
    assert got.json()["next_follow_up_at"] is None


# ---------------------------------------------------------------------------
# Listing: filters + pagination + isolation
# ---------------------------------------------------------------------------


def test_list_filter_and_pagination(client, engine, auth_headers, other_auth_headers):
    user_id = _me(client, auth_headers)
    other_id = _me(client, other_auth_headers)
    job_a = _seed_job(engine, user_id, title="Job A")
    job_b = _seed_job(engine, user_id, title="Job B")
    job_c = _seed_job(engine, user_id, title="Job C")
    app_a = _create(client, auth_headers, job_a).json()["id"]
    _create(client, auth_headers, job_b)
    _create(client, auth_headers, job_c)
    # Move two of the three to applied.
    job_d = _seed_job(engine, user_id, title="Job D")
    _create(client, auth_headers, job_d)
    client.patch(
        f"/api/applications/{app_a}", headers=auth_headers, json={"status": "applied"}
    )
    for job in (job_b,):
        app_ids = client.get("/api/applications", headers=auth_headers).json()["items"]
        target = next(i["id"] for i in app_ids if i["job_id"] == job)
        client.patch(
            f"/api/applications/{target}",
            headers=auth_headers,
            json={"status": "applied"},
        )

    everything = client.get("/api/applications", headers=auth_headers).json()
    assert everything["total"] == 4
    assert len(everything["items"]) == 4

    filtered = client.get("/api/applications?status=applied", headers=auth_headers).json()
    assert filtered["total"] == 2
    assert all(item["status"] == "applied" for item in filtered["items"])

    page = client.get("/api/applications?limit=2&offset=1", headers=auth_headers).json()
    assert page["total"] == 4
    assert page["limit"] == 2
    assert page["offset"] == 1
    assert len(page["items"]) == 2

    # Another user sees none of the first user's applications.
    assert client.get("/api/applications", headers=other_auth_headers).json()["total"] == 0


# ---------------------------------------------------------------------------
# Get one / cross-user / delete
# ---------------------------------------------------------------------------


def test_get_one_includes_events_and_job_summary(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id, title="Staff Backend", company="Initech")
    application_id = _create(client, auth_headers, job_id).json()["id"]
    client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "preparing"},
    )

    got = client.get(f"/api/applications/{application_id}", headers=auth_headers)
    assert got.status_code == 200, got.text
    body = got.json()
    assert body["job"] == {
        "id": job_id,
        "title": "Staff Backend",
        "company": "Initech",
        "city": "Shanghai",
        "url": "https://example.test/jobs/1",
        "site": "boss",
    }
    assert len(body["events"]) == 1
    assert body["events"][0]["kind"] == "status"


def test_cross_user_get_patch_delete_are_404(
    client, engine, auth_headers, other_auth_headers
):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]

    assert (
        client.get(f"/api/applications/{application_id}", headers=other_auth_headers).status_code
        == 404
    )
    patch = client.patch(
        f"/api/applications/{application_id}",
        headers=other_auth_headers,
        json={"status": "applied"},
    )
    assert patch.status_code == 404
    assert patch.json()["detail"] == applications_module._ERR_APPLICATION_NOT_FOUND
    delete = client.delete(
        f"/api/applications/{application_id}", headers=other_auth_headers
    )
    assert delete.status_code == 404

    # The owner's application is untouched.
    assert (
        client.get(f"/api/applications/{application_id}", headers=auth_headers).status_code
        == 200
    )


def test_delete_returns_204_then_404_and_removes_events(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    application_id = _create(client, auth_headers, job_id).json()["id"]
    client.patch(
        f"/api/applications/{application_id}",
        headers=auth_headers,
        json={"status": "applied"},
    )
    assert _count_events(engine, application_id) == 1

    deleted = client.delete(
        f"/api/applications/{application_id}", headers=auth_headers
    )
    assert deleted.status_code == 204
    assert deleted.text == ""
    assert _count_events(engine, application_id) == 0
    assert (
        client.get(f"/api/applications/{application_id}", headers=auth_headers).status_code
        == 404
    )
    again = client.delete(f"/api/applications/{application_id}", headers=auth_headers)
    assert again.status_code == 404


# ---------------------------------------------------------------------------
# Output allow-list / compact summary / optional score / no raw data
# ---------------------------------------------------------------------------


def test_optional_score_from_match_report(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    resume_id = _seed_resume(engine, user_id)
    _seed_report(engine, user_id, job_id, resume_id, score=87)

    with_score = _create(client, auth_headers, job_id, resume_id).json()
    assert with_score["score"] == 87

    job_no_report = _seed_job(engine, user_id, title="No Report")
    without_score = _create(client, auth_headers, job_no_report).json()
    assert without_score["score"] is None


def test_output_allow_list_and_no_raw_fields(client, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)
    response = _create(client, auth_headers, job_id)
    body = response.json()

    assert set(body.keys()) == {
        "id",
        "job_id",
        "resume_id",
        "status",
        "notes",
        "applied_at",
        "next_follow_up_at",
        "created_at",
        "updated_at",
        "job",
        "score",
        "events",
    }
    assert set(body["job"].keys()) == {"id", "title", "company", "city", "url", "site"}

    text = response.text.lower()
    assert "raw" not in body
    assert "raw" not in body["job"]
    assert "secret_cookie" not in text
    assert "should-not-leak" not in text
    assert "salary_text" not in text
    assert "jd" not in body["job"]
    assert "api_key" not in text
    assert "authorization" not in text

    # The allow-listed status set is what the board understands.
    assert body["status"] in ALLOWED_STATUSES


# ---------------------------------------------------------------------------
# Repository unit coverage
# ---------------------------------------------------------------------------


def test_repository_create_status_notes_list_delete(client, session, engine, auth_headers):
    user_id = _me(client, auth_headers)
    job_id = _seed_job(engine, user_id)

    repo = ApplicationRepository(session)
    first = repo.create_or_get(user_id, job_id, None)
    assert first.id is not None
    assert first.status == "saved"

    again = repo.create_or_get(user_id, job_id, None)
    assert again.id == first.id

    preparing = repo.update_status(user_id, first.id, "preparing", "prep")
    assert preparing.status == "preparing"
    applied = repo.update_status(user_id, first.id, "applied", "sent")
    assert applied.status == "applied"
    assert applied.applied_at is not None

    events = repo.list_events(user_id, first.id)
    assert [event.sequence for event in events] == [1, 2]
    assert events[0].note == "prep"

    with pytest.raises(InvalidStatusTransition):
        repo.update_status(user_id, first.id, "teleported")

    notes = repo.update_notes(user_id, first.id, "called back")
    assert notes.notes == "called back"

    items, total = repo.list(user_id, status="applied", limit=10, offset=0)
    assert total == 1
    assert items[0].id == first.id

    assert repo.get(user_id, first.id).id == first.id
    assert repo.get(user_id, 999999) is None

    assert repo.delete(user_id, first.id) is True
    assert repo.get(user_id, first.id) is None
    assert repo.delete(user_id, first.id) is False
