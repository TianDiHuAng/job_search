"""Focused tests for M5 ``Material`` and the deterministic builders.

Everything here is offline and deterministic: no LLM, no network, no clock. The
tests cover the SQLModel table shape (columns, defaults, unique constraint,
lookup index) and the pure builder contract:

* tailored resume preserves the base JSON Resume structure and never invents
  employers/schools/dates/skills;
* greeting/cover letter are bounded, use matched skills only when provided and
  only when they already exist in the base resume;
* every builder reads structured fields only, never the raw HTML payload.
"""

from __future__ import annotations

import copy

import pytest
from sqlalchemy.exc import IntegrityError

from app.materials.builders import (
    MAX_COVER_LETTER_CHARS,
    MAX_GREETING_CHARS,
    MAX_SUMMARY_CHARS,
    build_cover_letter,
    build_greeting,
    build_tailored_resume,
)
from app.models import Job, Material, Resume, User


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _add_user(session, email: str) -> User:
    user = User(email=email, password_hash="test")
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def _add_job(session, user_id: int, **overrides) -> Job:
    base = dict(
        user_id=user_id,
        site="boss",
        external_id="ext-1",
        url="https://example.test/jobs/1",
        title="Backend Engineer",
        company="Acme",
        tags=["Python", "SQL"],
        jd="Python SQL backend",
        city="Shanghai",
    )
    base.update(overrides)
    job = Job(**base)
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def _add_resume(session, user_id: int, data: dict | None = None) -> Resume:
    resume = Resume(user_id=user_id, data=data or {})
    session.add(resume)
    session.commit()
    session.refresh(resume)
    return resume


def _plain_job(**overrides) -> Job:
    base = dict(
        user_id=1,
        site="boss",
        url="https://example.test/jobs/1",
        title="Backend Engineer",
        company="Acme",
        tags=["Python", "SQL"],
        jd="Python SQL backend",
    )
    base.update(overrides)
    return Job(**base)


def _base_resume() -> dict:
    return {
        "basics": {
            "name": "张三",
            "headline": "后端工程师",
            "email": "zhangsan@example.test",
            "phone": "",
            "location": "上海",
        },
        "summary": "五年后端开发经验，熟悉分布式系统。",
        "work": [
            {
                "company": "OldCo",
                "position": "后端工程师",
                "startDate": "2019-01",
                "endDate": "2024-01",
                "summary": "负责订单服务。",
            }
        ],
        "education": [
            {
                "school": "示例大学",
                "studyType": "本科",
                "area": "计算机科学",
                "startDate": "2015-09",
                "endDate": "2019-06",
            }
        ],
        "projects": [],
        "skills": [
            {"name": "Cooking", "keywords": ["烘焙"]},
            {"name": "Python", "keywords": ["SQL", "Django"]},
            {"name": "SQL", "keywords": ["PostgreSQL"]},
        ],
        "awards": [],
        "languages": [],
    }


# ---------------------------------------------------------------------------
# Material model: columns / defaults / constraints
# ---------------------------------------------------------------------------


def test_material_table_columns_are_registered():
    assert Material.__tablename__ == "materials"
    columns = set(Material.__table__.columns.keys())
    assert {
        "id",
        "user_id",
        "job_id",
        "resume_id",
        "kind",
        "content",
        "text",
        "engine",
        "model",
        "created_at",
        "updated_at",
    } <= columns


def test_material_persists_with_defaults(session):
    user = _add_user(session, "material-model@example.com")
    job = _add_job(session, user.id)
    resume = _add_resume(session, user.id)

    material = Material(
        user_id=user.id,
        job_id=job.id,
        resume_id=resume.id,
        kind="greeting",
        content={"text": "您好"},
        text="您好",
    )
    session.add(material)
    session.commit()
    session.refresh(material)

    assert material.id is not None
    assert material.engine == "rules"
    assert material.model is None
    assert material.created_at is not None
    assert material.updated_at is not None


def test_material_json_defaults_are_independent():
    first = Material(user_id=1, job_id=1, resume_id=1, kind="greeting")
    second = Material(user_id=2, job_id=1, resume_id=1, kind="greeting")

    assert first.content == {} and second.content == {}
    assert first.content is not second.content
    assert first.text == ""
    assert first.engine == "rules"


def test_material_is_unique_per_user_job_resume_kind(session):
    user = _add_user(session, "material-unique@example.com")
    job = _add_job(session, user.id)
    resume = _add_resume(session, user.id)

    session.add(
        Material(
            user_id=user.id,
            job_id=job.id,
            resume_id=resume.id,
            kind="tailored_resume",
            content={"summary": "a"},
        )
    )
    session.commit()

    session.add(
        Material(
            user_id=user.id,
            job_id=job.id,
            resume_id=resume.id,
            kind="tailored_resume",
            content={"summary": "b"},
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_material_has_lookup_index_and_kind_engine_checks():
    table = Material.__table__
    index_names = {index.name for index in table.indexes}
    assert "ix_materials_user_job_kind" in index_names

    lookup = next(
        index for index in table.indexes if index.name == "ix_materials_user_job_kind"
    )
    assert [column.name for column in lookup.columns] == ["user_id", "job_id", "kind"]

    constraint_names = {constraint.name for constraint in table.constraints}
    assert "ck_material_kind" in constraint_names
    assert "ck_material_engine" in constraint_names
    assert "uq_material_user_job_resume_kind" in constraint_names


def test_material_rejects_invalid_kind(session):
    user = _add_user(session, "material-kind@example.com")
    job = _add_job(session, user.id)
    resume = _add_resume(session, user.id)

    session.add(
        Material(
            user_id=user.id,
            job_id=job.id,
            resume_id=resume.id,
            kind="not_a_kind",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# ---------------------------------------------------------------------------
# build_tailored_resume
# ---------------------------------------------------------------------------


def test_tailored_resume_preserves_base_structure_and_facts():
    base = _base_resume()
    before = copy.deepcopy(base)
    job = _plain_job(title="Backend Engineer", company="Acme", tags=["Python", "SQL"])

    tailored = build_tailored_resume(base, job)

    assert set(base).issubset(set(tailored))
    # Work/education/summary-of-facts are copied verbatim: no fabricated
    # employers, schools or dates.
    assert tailored["work"] == before["work"]
    assert tailored["education"] == before["education"]
    assert tailored["basics"] == before["basics"]
    # The base document is never mutated.
    assert base == before


def test_tailored_resume_summary_references_role_company_and_skills():
    base = _base_resume()
    job = _plain_job(title="Backend Engineer", company="Acme", tags=["Python", "SQL"])

    tailored = build_tailored_resume(base, job)
    summary = tailored["summary"]

    assert isinstance(summary, str) and summary
    assert "Backend Engineer" in summary
    assert "Acme" in summary
    assert "Python" in summary
    assert len(summary) <= MAX_SUMMARY_CHARS


def test_tailored_resume_reorders_skills_but_does_not_fabricate():
    base = _base_resume()
    job = _plain_job(title="Backend Engineer", tags=["Python", "SQL"], jd="Python SQL")

    tailored = build_tailored_resume(base, job)
    names = [entry["name"] for entry in tailored["skills"]]

    assert set(names) == {"Cooking", "Python", "SQL"}
    assert names.index("Python") < names.index("Cooking")
    assert names.index("SQL") < names.index("Cooking")
    # Only existing skill entries are reordered, never invented.
    assert tailored["skills"] == sorted(
        tailored["skills"],
        key=lambda entry: 0 if entry["name"] in {"Python", "SQL"} else 1,
    )


def test_tailored_resume_without_skills_is_neutral():
    base = {"basics": {"name": "李四"}, "summary": "", "work": [], "education": []}
    job = _plain_job(title="Backend Engineer", company="Acme", tags=["Python"])

    tailored = build_tailored_resume(base, job)

    assert "Backend Engineer" in tailored["summary"]
    assert "Acme" in tailored["summary"]
    # No skills to draw from -> must not invent any.
    assert tailored.get("skills", []) == []
    assert "Python" not in tailored["summary"]


def test_tailored_resume_is_deterministic():
    base = _base_resume()
    job = _plain_job()
    assert build_tailored_resume(base, job) == build_tailored_resume(base, job)


# ---------------------------------------------------------------------------
# build_greeting
# ---------------------------------------------------------------------------


def test_greeting_uses_matched_skills_when_present():
    base = _base_resume()
    job = _plain_job(title="后端开发工程师", company="字节跳动")
    match = {"matched_skills": ["Python", "SQL"]}

    greeting = build_greeting(base, job, match)

    assert "张三" in greeting
    assert "字节跳动" in greeting
    assert "后端开发工程师" in greeting
    assert "Python" in greeting and "SQL" in greeting
    assert len(greeting) <= MAX_GREETING_CHARS


def test_greeting_is_neutral_without_match():
    base = _base_resume()
    job = _plain_job(title="后端开发工程师", company="字节跳动")

    greeting = build_greeting(base, job, None)

    assert "字节跳动" in greeting and "后端开发工程师" in greeting
    assert "相关经验" not in greeting
    assert "Python" not in greeting
    assert len(greeting) <= MAX_GREETING_CHARS


def test_greeting_ignores_matched_skills_absent_from_resume():
    base = _base_resume()
    job = _plain_job(title="后端开发工程师", company="字节跳动")
    match = {"matched_skills": ["Rust", "Python"]}

    greeting = build_greeting(base, job, match)

    assert "Python" in greeting
    assert "Rust" not in greeting  # not a real skill in the base resume


def test_greeting_is_bounded_for_long_inputs():
    base = _base_resume()
    base["basics"]["headline"] = "很长的头衔" * 100
    job = _plain_job(title="岗位" * 200, company="公司" * 200)
    match = {"matched_skills": ["Python", "SQL"]}

    greeting = build_greeting(base, job, match)
    assert len(greeting) <= MAX_GREETING_CHARS


# ---------------------------------------------------------------------------
# build_cover_letter
# ---------------------------------------------------------------------------


def test_cover_letter_mentions_role_company_and_stays_bounded():
    base = _base_resume()
    job = _plain_job(title="Backend Engineer", company="Acme")
    match = {"matched_skills": ["Python", "SQL"]}

    letter = build_cover_letter(base, job, match)

    assert "张三" in letter
    assert "Acme" in letter
    assert "Backend Engineer" in letter
    assert "Python" in letter
    # Facts are copied only from the base resume; no invented employer.
    assert "OldCo" in letter
    assert "Google" not in letter
    assert len(letter) <= MAX_COVER_LETTER_CHARS


def test_cover_letter_is_bounded_for_long_inputs():
    base = _base_resume()
    base["summary"] = "经历" * 4000
    job = _plain_job(title="岗位" * 300, company="公司" * 300)
    match = {"matched_skills": ["Python", "SQL"]}

    letter = build_cover_letter(base, job, match)
    assert len(letter) <= MAX_COVER_LETTER_CHARS


def test_cover_letter_does_not_read_raw_html():
    base = _base_resume()
    job = _plain_job(
        title="Backend Engineer",
        company="Acme",
        jd="Python SQL",
        raw={"description": "<script>alert('x')</script><b>SECRET_HTML</b>"},
    )

    letter = build_cover_letter(base, job, None)
    tailored = build_tailored_resume(base, job)

    for text in (letter, str(tailored)):
        assert "SECRET_HTML" not in text
        assert "<script>" not in text
