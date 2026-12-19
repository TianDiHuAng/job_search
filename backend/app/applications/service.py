"""Semi-automatic application preparation service (M6 Task 3).

:func:`prepare_application` is the backend half of the "prepare application"
assist. It guarantees the tailored-resume and greeting materials exist for one
``(user, job, resume)``, records the application, and moves it to ``preparing``
with one timeline event. The caller receives the job URL plus both materials so
the user can open the posting and submit it themself.

Safety: this module deliberately does **not** import the crawler/browser stack and
never contacts a recruitment site. The only possible outbound request is the
optional per-user LLM call already governed by
:func:`app.materials.engine.build_material`; it is attempted only when ``use_llm``
is true *and* the user has a usable LLM config (otherwise the engine stays fully
deterministic). Nothing here submits a form or bypasses anti-bot.
"""

from __future__ import annotations

from typing import TypedDict

from sqlmodel import Session, select

from app.applications.repository import ApplicationRepository
from app.llm.user_config import resolve_user_llm_config
from app.materials.engine import build_material
from app.materials.repository import MaterialRepository
from app.models import Application, Job, MatchReport, Material, Resume, User

#: Materials the assist guarantees exist for one ``(user, job, resume)``.
_REQUIRED_KINDS: tuple[str, ...] = ("tailored_resume", "greeting")

#: Board status the assist moves a fresh/saved application into.
_PREPARING_STATUS = "preparing"

#: Statuses at or beyond ``preparing`` where re-preparing must not regress the
#: row (a second prepare is a safe no-op for the status/timeline in that case).
_ADVANCED_STATUSES = frozenset({"preparing", "applied", "interviewing", "offer"})

#: Bounded, non-sensitive note recorded on the ``preparing`` timeline event.
_PREPARE_EVENT_NOTE = "准备投递材料"


class PrepareResult(TypedDict):
    """Return value of :func:`prepare_application` (ORM rows, not response models)."""

    application: Application
    job_url: str
    materials: dict[str, Material]


def _existing_material(
    session: Session, user_id: int, job_id: int, resume_id: int, kind: str
) -> Material | None:
    """Return the caller's material for this exact quadruple, or ``None``."""
    return session.exec(
        select(Material).where(
            Material.user_id == user_id,
            Material.job_id == job_id,
            Material.resume_id == resume_id,
            Material.kind == kind,
        )
    ).first()


def _match_report(
    session: Session, user_id: int, job_id: int, resume_id: int
) -> MatchReport | None:
    """Best-effort match report for this triplet (matched skills / score)."""
    return session.exec(
        select(MatchReport).where(
            MatchReport.user_id == user_id,
            MatchReport.job_id == job_id,
            MatchReport.resume_id == resume_id,
        )
    ).first()


def _ensure_materials(
    session: Session,
    user: User,
    job: Job,
    resume: Resume,
    *,
    use_llm: bool,
) -> dict[str, Material]:
    """Ensure both required materials exist, generating only the missing ones.

    Existing rows are reused untouched, so a second prepare never regenerates (or
    duplicates) a material. Generation reuses the M5 engine with the plain
    JSON-Resume ``dict`` (``resume.data``) and the best-effort ``MatchReport`` so a
    greeting can use the candidate name and matched skills.
    """
    match = _match_report(session, user.id, job.id, resume.id)
    # Only resolve the encrypted per-user config when the LLM is actually asked
    # for; the deterministic path needs no config and no network.
    llm_config = resolve_user_llm_config(session, user) if use_llm else None
    materials: dict[str, Material] = {}
    repository = MaterialRepository(session)

    for kind in _REQUIRED_KINDS:
        existing = _existing_material(session, user.id, job.id, resume.id, kind)
        if existing is not None:
            materials[kind] = existing
            continue
        data = build_material(
            kind,
            resume.data,
            job,
            match,
            use_llm=use_llm,
            llm_config=llm_config,
        )
        materials[kind] = repository.upsert_material(
            {
                "user_id": user.id,
                "job_id": job.id,
                "resume_id": resume.id,
                **data,
            }
        )

    return materials


def prepare_application(
    session: Session,
    user: User,
    job: Job,
    resume: Resume,
    *,
    use_llm: bool,
) -> PrepareResult:
    """Prepare materials and record an application for one owned job/resume.

    Idempotent and safe to re-run: materials are generated only when missing, the
    application is create-or-get per ``(user, job)``, and the status is moved to
    ``preparing`` (appending one timeline event) only when the application is not
    already at/beyond ``preparing`` -- so an already ``applied`` application is
    never regressed. Performs no network call to any recruitment site.
    """
    materials = _ensure_materials(session, user, job, resume, use_llm=use_llm)

    repository = ApplicationRepository(session)
    application = repository.create_or_get(user.id, job.id, resume.id)

    if application.status not in _ADVANCED_STATUSES:
        updated = repository.update_status(
            user.id, application.id, _PREPARING_STATUS, note=_PREPARE_EVENT_NOTE
        )
        if updated is not None:  # pragma: no branch - row exists at this point
            application = updated

    return {
        "application": application,
        "job_url": job.url,
        "materials": materials,
    }
