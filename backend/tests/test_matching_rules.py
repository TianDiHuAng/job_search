"""Focused tests for the M4 rules-based scorer and the ``MatchReport`` model.

These tests are fully deterministic and need no LLM or network: they exercise
the SQLModel table shape (columns, defaults, unique constraint) and the pure
``score_match`` function (overlap/disjoint verdicts, missing-signal neutrality,
repeatability, bounded skill lists and CJK token handling).
"""

from __future__ import annotations

import pytest
from sqlalchemy.exc import IntegrityError

from app.matching.rules import RuleScore, _verdict_for, score_match
from app.models import Job, JobPreference, MatchReport, Resume, User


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
        title="Python Developer",
        company="Example",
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


def _overlapping_resume() -> dict:
    return {
        "basics": {"headline": "Python Developer"},
        "summary": "",
        "skills": [
            {"name": "Python", "keywords": ["SQL", "Django"]},
            {"name": "REST"},
        ],
    }


def _disjoint_resume() -> dict:
    return {"skills": [{"name": "Python"}, {"name": "SQL"}]}


def _plain_job(**overrides) -> Job:
    base = dict(
        user_id=1,
        site="boss",
        url="https://example.test/jobs/1",
        title="Python Developer",
        company="Example",
        tags=["Python", "SQL"],
        jd="Python SQL backend",
        city="Shanghai",
    )
    base.update(overrides)
    return Job(**base)


# ---------------------------------------------------------------------------
# Model columns / defaults / constraints
# ---------------------------------------------------------------------------


def test_match_report_table_columns_are_registered():
    assert MatchReport.__tablename__ == "match_reports"
    columns = set(MatchReport.__table__.columns.keys())
    assert {
        "id",
        "user_id",
        "job_id",
        "resume_id",
        "score",
        "verdict",
        "dimensions",
        "matched_skills",
        "missing_skills",
        "reasons",
        "gaps",
        "engine",
        "model",
        "created_at",
        "updated_at",
    } <= columns


def test_match_report_persists_with_defaults(session):
    user = _add_user(session, "match-model@example.com")
    job = _add_job(session, user.id)
    resume = _add_resume(session, user.id)

    report = MatchReport(
        user_id=user.id,
        job_id=job.id,
        resume_id=resume.id,
        score=72,
        verdict="good",
    )
    session.add(report)
    session.commit()
    session.refresh(report)

    assert report.id is not None
    assert report.dimensions == {}
    assert report.matched_skills == []
    assert report.missing_skills == []
    assert report.reasons == []
    assert report.gaps == []
    assert report.engine == "rules"
    assert report.model is None
    assert report.created_at is not None
    assert report.updated_at is not None


def test_match_report_json_fields_have_independent_defaults():
    first = MatchReport(user_id=1, job_id=1, resume_id=1, score=50, verdict="fair")
    second = MatchReport(user_id=2, job_id=1, resume_id=1, score=60, verdict="good")

    assert first.dimensions == {} and second.dimensions == {}
    assert first.dimensions is not second.dimensions
    assert first.matched_skills is not second.matched_skills
    assert first.missing_skills is not second.missing_skills
    assert first.reasons is not second.reasons
    assert first.gaps is not second.gaps


def test_match_report_is_unique_per_user_job_resume(session):
    user = _add_user(session, "match-unique@example.com")
    job = _add_job(session, user.id)
    resume = _add_resume(session, user.id)

    session.add(
        MatchReport(
            user_id=user.id, job_id=job.id, resume_id=resume.id, score=50, verdict="fair"
        )
    )
    session.commit()

    session.add(
        MatchReport(
            user_id=user.id, job_id=job.id, resume_id=resume.id, score=60, verdict="good"
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# ---------------------------------------------------------------------------
# Score contract: overlap -> strong, disjoint -> weak
# ---------------------------------------------------------------------------


def test_score_match_overlapping_scores_strong():
    job = _plain_job(
        title="Python Developer",
        tags=["Python", "SQL", "Django"],
        jd="Python SQL Django REST",
    )
    result = score_match(job, _overlapping_resume(), None)

    assert isinstance(result, RuleScore)
    assert result.score >= 80
    assert result.verdict == "strong"
    assert {"Python", "SQL", "Django", "REST"} & set(result.matched_skills)
    assert result.missing_skills == []
    assert 0 <= result.score <= 100


def test_score_match_disjoint_scores_weak():
    job = _plain_job(
        title="Registered Nurse",
        tags=["Nursing", "Patient Care"],
        jd="Provide patient care",
        city=None,
    )
    result = score_match(job, _disjoint_resume(), None)

    assert result.score < 40
    assert result.verdict == "weak"
    assert result.matched_skills == []
    assert result.missing_skills  # job tokens the resume does not cover


# ---------------------------------------------------------------------------
# Missing-signal neutrality and insufficient data
# ---------------------------------------------------------------------------


def test_score_match_missing_signals_are_neutral():
    job = _plain_job(
        title="Data Analyst",
        tags=["SQL"],
        jd="SQL analytics",
        city=None,
        salary_min=None,
        salary_max=None,
        exp_level=None,
        experience_text=None,
        degree_level=None,
        degree_text=None,
    )
    result = score_match(job, {"skills": [{"name": "Python"}]}, None)

    for name in ("experience", "education", "salary", "location", "remote"):
        assert result.dimensions[name]["score"] is None, name
    assert result.dimensions["skills"]["score"] is not None
    assert result.dimensions["skills"]["weight"] == 0.35


def test_score_match_with_no_signal_is_zero_weak_with_reason():
    job = _plain_job(title="", company="", tags=[], jd=None, city=None)
    result = score_match(job, {}, None)

    assert result.score == 0
    assert result.verdict == "weak"
    assert any("数据不足" in reason for reason in result.reasons)


# ---------------------------------------------------------------------------
# Determinism, bounds and CJK handling
# ---------------------------------------------------------------------------


def test_score_match_is_deterministic():
    job = _plain_job(tags=["Python", "SQL"], jd="Python SQL data")
    resume = _overlapping_resume()

    first = score_match(job, resume, None)
    second = score_match(job, resume, None)

    assert first == second
    assert first.score == second.score
    assert first.dimensions == second.dimensions


def test_score_match_skills_lists_are_bounded():
    job = _plain_job(
        title="Engineer",
        tags=[f"skill{i}" for i in range(60)] + [f"extra{i}" for i in range(60)],
        jd=" ".join(f"jdterm{i}" for i in range(60)),
        city=None,
    )
    resume = {"skills": [{"name": f"skill{i}"} for i in range(60)]}

    result = score_match(job, resume, None)

    assert len(result.matched_skills) <= 20
    assert len(result.missing_skills) <= 20
    assert 0 <= result.score <= 100


# ---------------------------------------------------------------------------
# Skills denominator: skills list only, never the free-text summary
# ---------------------------------------------------------------------------


def test_skills_score_is_not_diluted_by_a_long_summary():
    """Identical skills + an unrelated long summary must not change the score."""
    job = _plain_job(
        title="Python Developer",
        tags=["Python", "SQL", "Django"],
        jd="Python SQL Django REST backend",
    )
    skills = [
        {"name": "Python", "keywords": ["SQL", "Django"]},
        {"name": "REST"},
    ]
    without_summary = {
        "basics": {"headline": "Python Developer"},
        "summary": "",
        "skills": skills,
    }
    # A verbose, entirely unrelated summary padded well past any token bound.
    padded_summary = (
        " ".join(f"unrelated{i}" for i in range(400))
        + " 我热衷于各类与岗位无关的个人兴趣与生活描述，与本职位所需技能无关。"
    )
    with_summary = {
        "basics": {"headline": "Python Developer"},
        "summary": padded_summary,
        "skills": skills,
    }

    empty_result = score_match(job, without_summary, None)
    long_result = score_match(job, with_summary, None)

    # The summary must not enter the skills-coverage denominator, so the skills
    # dimension (and therefore the overall score) is identical.
    assert (
        long_result.dimensions["skills"]["score"]
        == empty_result.dimensions["skills"]["score"]
    )
    assert long_result.score == empty_result.score
    assert empty_result.dimensions["skills"]["score"] is not None


def test_headline_only_resume_without_skills_is_not_false_strong():
    """A resume with only a headline and no skills must not score a false 100."""
    job = _plain_job(
        title="Python Developer",
        tags=["Python", "SQL"],
        jd="Python SQL backend",
    )
    resume = {"basics": {"headline": "Python SQL Developer"}, "summary": ""}

    result = score_match(job, resume, None)

    # No skills/keyword list -> the skills dimension is neutral (documented),
    # never a misleading 100 derived solely from headline tokens.
    assert result.dimensions["skills"]["score"] is None
    assert result.verdict != "strong"
    assert result.score < 80


def test_score_match_handles_cjk_tokens():
    job = _plain_job(
        title="后端开发工程师",
        company="示例公司",
        tags=["Python", "数据库"],
        jd="负责后端开发与数据库设计",
        city=None,
    )
    resume = {"skills": [{"name": "后端开发", "keywords": ["Python", "数据库"]}]}

    result = score_match(job, resume, None)

    assert result.matched_skills
    assert any(
        "Python" in skill or "后端" in skill or "数据库" in skill
        for skill in result.matched_skills
    )
    # Resume coverage: the fixture job asks only for skills the resume has.
    assert result.score >= 80
    assert result.verdict == "strong"
    assert 0 <= result.score <= 100
    # CJK boundary-noise bigrams (e.g. 发工 from 开发+工程师) must not leak out.
    assert "发工" not in result.missing_skills


# ---------------------------------------------------------------------------
# Individual dimensions with signals
# ---------------------------------------------------------------------------


def test_salary_dimension_compares_to_preference():
    job = _plain_job(
        tags=["Python"],
        jd="Python",
        salary_min=20000,
        salary_max=30000,
        salary_unit="month",
    )
    preference = JobPreference(user_id=1, salary_min=20000, salary_max=40000)
    result = score_match(job, {"skills": [{"name": "Python"}]}, preference)

    assert result.dimensions["salary"]["score"] is not None


@pytest.mark.parametrize("unit", ["day", "hour", "year"])
def test_salary_dimension_is_neutral_for_non_monthly_units(unit):
    # Preference salary_min/max are monthly; a daily/hourly/yearly posting must
    # not be compared as if its numbers were monthly (which would read as ~0).
    job = _plain_job(
        tags=["Python"],
        jd="Python",
        salary_min=300,
        salary_max=500,
        salary_unit=unit,
    )
    preference = JobPreference(user_id=1, salary_min=20000, salary_max=40000)
    result = score_match(job, {"skills": [{"name": "Python"}]}, preference)

    assert result.dimensions["salary"]["score"] is None
    assert unit in result.dimensions["salary"]["detail"]


def test_salary_dimension_is_neutral_when_unit_is_unknown():
    job = _plain_job(
        tags=["Python"], jd="Python", salary_min=20000, salary_max=30000
    )
    preference = JobPreference(user_id=1, salary_min=20000, salary_max=40000)
    result = score_match(job, {"skills": [{"name": "Python"}]}, preference)

    assert result.dimensions["salary"]["score"] is None


def test_location_dimension_matches_city():
    job = _plain_job(tags=["Python"], jd="Python", city="上海")
    preference = JobPreference(user_id=1, cities=["上海"])
    result = score_match(job, {"skills": [{"name": "Python"}]}, preference)

    assert result.dimensions["location"]["score"] == 100


def test_remote_dimension_detects_remote_support():
    job = _plain_job(tags=["Python"], jd="Python, remote friendly role")
    preference = JobPreference(user_id=1, remote_ok=True)
    result = score_match(job, {"skills": [{"name": "Python"}]}, preference)

    assert result.dimensions["remote"]["score"] == 100


def test_experience_dimension_rewards_over_qualification():
    resume = {"skills": [{"name": "Python"}]}

    # Over-qualified (resume senior > job mid) => full score, not penalized.
    over_job = _plain_job(tags=["Python"], jd="Python", exp_level="mid")
    over_pref = JobPreference(user_id=1, experience_level="senior")
    over = score_match(over_job, resume, over_pref)
    assert over.dimensions["experience"]["score"] == 100

    # Under-qualified (resume junior < job senior) => scaled down.
    under_job = _plain_job(tags=["Python"], jd="Python", exp_level="senior")
    under_pref = JobPreference(user_id=1, experience_level="junior")
    under = score_match(under_job, resume, under_pref)
    assert under.dimensions["experience"]["score"] < 100


# ---------------------------------------------------------------------------
# Raw HTML / unread fields
# ---------------------------------------------------------------------------


def test_score_match_ignores_job_raw():
    resume = {"skills": [{"name": "Python"}, {"name": "SQL"}]}
    plain = _plain_job(title="Data Coordinator", tags=[], jd=None, city=None)
    with_raw = _plain_job(
        title="Data Coordinator",
        tags=[],
        jd=None,
        city=None,
        raw={
            "jd": "Python SQL Django",
            "tags": ["Python", "Django"],
            "description": "Python SQL",
        },
    )

    plain_result = score_match(plain, resume, None)
    raw_result = score_match(with_raw, resume, None)

    assert raw_result == plain_result
    # Skill-like content hidden in ``raw`` never matches.
    assert raw_result.matched_skills == []


# ---------------------------------------------------------------------------
# DB CHECK constraints
# ---------------------------------------------------------------------------


def _base_report_row(session):
    user = _add_user(session, "match-check@example.com")
    job = _add_job(session, user.id)
    resume = _add_resume(session, user.id)
    return user, job, resume


def test_match_report_rejects_score_out_of_range(session):
    user, job, resume = _base_report_row(session)
    session.add(
        MatchReport(
            user_id=user.id, job_id=job.id, resume_id=resume.id, score=101, verdict="good"
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_match_report_rejects_invalid_verdict(session):
    user, job, resume = _base_report_row(session)
    session.add(
        MatchReport(
            user_id=user.id,
            job_id=job.id,
            resume_id=resume.id,
            score=50,
            verdict="excellent",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


def test_match_report_rejects_invalid_engine(session):
    user, job, resume = _base_report_row(session)
    session.add(
        MatchReport(
            user_id=user.id,
            job_id=job.id,
            resume_id=resume.id,
            score=50,
            verdict="good",
            engine="magic",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()


# ---------------------------------------------------------------------------
# Verdict boundaries
# ---------------------------------------------------------------------------


def test_verdict_boundaries_exact():
    assert _verdict_for(100) == "strong"
    assert _verdict_for(80) == "strong"
    assert _verdict_for(79) == "good"
    assert _verdict_for(60) == "good"
    assert _verdict_for(59) == "fair"
    assert _verdict_for(40) == "fair"
    assert _verdict_for(39) == "weak"
    assert _verdict_for(0) == "weak"
