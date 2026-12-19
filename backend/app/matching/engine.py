"""Matching engine: deterministic rules always, optional LLM blend with fallback.

``build_report`` is the single entry point used by the matching service. It:

* **always** computes the deterministic rules score via
  :func:`app.matching.rules.score_match`;
* when ``use_llm`` is set and the user's LLM config is usable, asks the LLM for
  an assessment and blends it 50/50 with the rules score (``engine="hybrid"``);
* when ``use_llm`` is set but **no usable config** exists, skips the LLM entirely
  and returns the pure rules report (``engine="rules"``) with **no** warning;
* when a usable config is **attempted but fails** (timeout, upstream error,
  malformed/invalid output), returns the pure rules report (``engine="rules"``)
  with one bounded warning reason — never raising and never writing partial
  state.

The return value is a plain ``dict`` of :class:`app.models.MatchReport` column
values; the repository layer performs the upsert.
"""

from __future__ import annotations

import asyncio
from typing import Any, TypedDict

from app.matching.llm import (
    MAX_JD_CHARS,
    MAX_RESUME_SUMMARY_CHARS,
    LLMConfig,
    LLMReviewError,
    LLMScore,
    llm_review,
)
from app.matching.rules import (
    MAX_GAPS,
    MAX_MATCHED_SKILLS,
    MAX_MISSING_SKILLS,
    MAX_REASONS,
    RuleScore,
    _clip,
    _get,
    _resume_skill_phrases,
    _verdict_for,
    score_match,
)

# Any LLM call is bounded so a slow/hanging endpoint cannot block matching.
LLM_TIMEOUT_SECONDS = 45.0
# Warning reason kept short; the whole reasons list is bounded separately.
_FALLBACK_WARNING = "LLM 评审不可用，已回退至规则评分"


class MatchEngineEventLoopError(RuntimeError):
    """Raised when ``build_report`` is asked to do LLM work inside a live loop.

    ``build_report`` is a synchronous function that drives the async
    ``llm_review`` through ``asyncio.run``. That is illegal while an event loop
    is already running (e.g. an ``async def`` route); rather than silently
    disabling the LLM we surface a clear, fixed error. Callers that need the LLM
    from an async context must run ``build_report`` in a worker thread (Task 3's
    sync router does exactly this).
    """

    def __init__(self) -> None:
        super().__init__(
            "匹配引擎不能在事件循环内同步调用 LLM 评审，请在线程池中运行 build_report"
        )


class ReportData(TypedDict):
    """Plain column values for one :class:`app.models.MatchReport` row."""

    user_id: int
    job_id: int
    resume_id: int
    score: int
    verdict: str
    dimensions: dict[str, dict[str, Any]]
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
    gaps: list[str]
    engine: str
    model: str | None


def _resume_data(resume: Any) -> dict[str, Any]:
    """Extract a JSON-Resume dict from a ``Resume`` row, dict, or model."""
    if isinstance(resume, dict):
        return resume
    data = getattr(resume, "data", None)
    if isinstance(data, dict):
        return data
    dump = getattr(resume, "model_dump", None)
    if callable(dump):
        try:
            dumped = dump()
        except TypeError:
            dumped = dump(mode="python")
        if isinstance(dumped, dict) and isinstance(dumped.get("data"), dict):
            return dumped["data"]
    return {}


def _id_of(obj: Any) -> int | None:
    value = obj.get("id") if isinstance(obj, dict) else getattr(obj, "id", None)
    return value if isinstance(value, int) else None


def _text(value: Any, limit: int = 200) -> str:
    if value is None:
        return ""
    return _clip(value if isinstance(value, str) else str(value), limit)


def _string_list(value: Any, limit: int) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    out: list[str] = []
    for item in value:
        if isinstance(item, str) and item.strip():
            out.append(_clip(item.strip(), 80))
        if len(out) >= limit:
            break
    return out


def _salary_text(job: Any) -> str:
    salary_text = _get(job, "salary_text")
    if isinstance(salary_text, str) and salary_text.strip():
        return _clip(salary_text.strip(), 120)
    low = _get(job, "salary_min")
    high = _get(job, "salary_max")
    if low is None and high is None:
        return ""
    unit = _get(job, "salary_unit") or ""
    if low is not None and high is not None:
        return f"{low}-{high}{unit}"
    return f"{low if low is not None else high}{unit}"


def _build_payload(job: Any, resume_data: dict[str, Any]) -> dict[str, Any]:
    """Build the bounded, structured payload handed to the LLM (never raw HTML)."""
    basics = resume_data.get("basics")
    headline = basics.get("headline") if isinstance(basics, dict) else ""
    return {
        "resume": {
            "headline": _text(headline or resume_data.get("headline")),
            "summary": _text(
                resume_data.get("summary"), MAX_RESUME_SUMMARY_CHARS
            ),
            "skills": _resume_skill_phrases(resume_data)[:40],
        },
        "job": {
            "title": _text(_get(job, "title", "")),
            "company": _text(_get(job, "company", "")),
            "tags": _string_list(_get(job, "tags"), 30),
            "city": _text(_get(job, "city", "")),
            "salary": _salary_text(job),
            "jd": _text(_get(job, "jd", ""), MAX_JD_CHARS),
        },
    }


def _coerce_llm_config(llm_config: Any) -> LLMConfig | None:
    """Return a usable :class:`LLMConfig`, or ``None`` when insufficiently configured."""
    if llm_config is None:
        return None
    if isinstance(llm_config, LLMConfig):
        config = llm_config
    else:
        def read(name: str, index: int) -> str:
            if isinstance(llm_config, dict):
                value = llm_config.get(name, "")
            elif isinstance(llm_config, (tuple, list)):
                value = llm_config[index] if len(llm_config) > index else ""
            else:
                value = getattr(llm_config, name, "")
            return value.strip() if isinstance(value, str) else ""

        config = LLMConfig(
            base_url=read("base_url", 0),
            api_key=read("api_key", 1),
            model=read("model", 2),
        )
    if not config.usable:
        return None
    return LLMConfig(
        base_url=config.base_url.strip(),
        api_key=config.api_key,
        model=config.model.strip(),
    )


def _merge(
    primary: list[str] | None,
    secondary: list[str] | None,
    limit: int,
    prefix: str = "",
) -> list[str]:
    """De-duplicate and bound a merged list of short strings."""
    seen: set[str] = set()
    merged: list[str] = []
    for item in [*(primary or []), *(secondary or [])]:
        text = str(item).strip()
        if not text:
            continue
        key = text.casefold()
        if key in seen:
            continue
        seen.add(key)
        merged.append(_clip(f"{prefix}{text}"))
        if len(merged) >= limit:
            break
    return merged


def _base_report(
    user_id: int,
    job: Any,
    resume: Any,
    rules: RuleScore,
) -> ReportData:
    return ReportData(
        user_id=user_id,
        job_id=_id_of(job),
        resume_id=_id_of(resume),
        score=rules.score,
        verdict=rules.verdict,
        dimensions=rules.dimensions,
        matched_skills=list(rules.matched_skills),
        missing_skills=list(rules.missing_skills),
        reasons=list(rules.reasons),
        gaps=list(rules.gaps),
        engine="rules",
        model=None,
    )


def _rules_fallback(report: ReportData, reason: str) -> ReportData:
    """Return ``report`` unchanged but with one bounded fallback warning reason."""
    report["reasons"] = _merge([_clip(reason)], report["reasons"], MAX_REASONS)
    return report


def build_report(
    user_id: int,
    job: Any,
    resume: Any,
    preference: Any = None,
    *,
    use_llm: bool = False,
    llm_config: Any = None,
) -> ReportData:
    """Build one match report as a dict of ``MatchReport`` column values.

    Deterministic and side-effect free. The LLM is only consulted when
    ``use_llm`` is true *and* the config is usable; any failure degrades to the
    pure rules report instead of raising.
    """
    resume_data = _resume_data(resume)
    rules = score_match(job, resume_data, preference)
    base = _base_report(user_id, job, resume, rules)

    if not use_llm:
        return base

    config = _coerce_llm_config(llm_config)
    if config is None:
        return base

    # ``build_report`` is sync but ``llm_review`` is async; ``asyncio.run`` would
    # raise an opaque RuntimeError inside a live loop. Fail loudly with a fixed,
    # documented error instead of silently skipping the LLM.
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        pass
    else:
        raise MatchEngineEventLoopError()

    payload = _build_payload(job, resume_data)
    try:
        review: LLMScore = asyncio.run(
            llm_review(payload, config, timeout=LLM_TIMEOUT_SECONDS)
        )
    except LLMReviewError as exc:
        return _rules_fallback(base, f"{_FALLBACK_WARNING}：{exc}")

    blended = max(0, min(100, round(0.5 * rules.score + 0.5 * review.score)))
    # The rules report's headline (``综合匹配得分 {rules.score}``) describes only
    # the rules score, so reusing it verbatim would contradict the blended
    # ``score``/``verdict``. Drop it and lead with a headline that states the
    # blended score and its 0.5/0.5 composition. The dimension breakdown stays
    # rules-derived (per the design), so label that honestly in hybrid mode.
    rules_reasons = [
        reason
        for reason in rules.reasons
        if not reason.startswith("综合匹配得分")
    ]
    headline = (
        f"综合评分 {blended}"
        f"（0.5×规则 {rules.score} + 0.5×AI {review.score}）"
    )
    dimension_note = "各维度分为规则评分，仅综合分与建议经 AI 复核"
    return ReportData(
        user_id=base["user_id"],
        job_id=base["job_id"],
        resume_id=base["resume_id"],
        score=blended,
        verdict=_verdict_for(blended),
        dimensions=rules.dimensions,
        matched_skills=_merge(
            rules.matched_skills, review.matched_skills, MAX_MATCHED_SKILLS
        ),
        missing_skills=_merge(
            rules.missing_skills, review.missing_skills, MAX_MISSING_SKILLS
        ),
        reasons=_merge(
            [headline, dimension_note],
            rules_reasons + [f"AI评审：{reason}" for reason in review.reasons],
            MAX_REASONS,
        ),
        gaps=_merge(rules.gaps, review.gaps, MAX_GAPS),
        engine="hybrid",
        model=config.model,
    )
