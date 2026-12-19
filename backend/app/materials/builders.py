"""Deterministic, offline builders for tailored resumes and application text.

These functions are pure: no LLM, no network, no filesystem, no clock. They read
only structured JSON-Resume and Job fields (never the raw HTML payload) and never
invent facts — employers, schools, dates and skills are copied only from the base
resume. All output is bounded so it stays prompt-safe and display-safe.

The skill/token helpers are reused from :mod:`app.matching.rules` so the same
normalization (CJK bigrams, stopwords) drives matching and generation.
"""

from __future__ import annotations

import copy
from typing import Any

from app.matching.rules import _as_mapping, _get, _resume_skill_phrases, _tokens

# Output bounds, in characters / entries.
MAX_SUMMARY_CHARS = 300
MAX_GREETING_CHARS = 300
MAX_COVER_LETTER_CHARS = 1200
MAX_SUMMARY_SKILLS = 5
MAX_GREETING_SKILLS = 3
MAX_COVER_SKILLS = 6
MAX_COVER_EXPERIENCE = 2


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _text(value: Any) -> str:
    """Return ``value`` as trimmed text, or an empty string for non-strings."""
    if not isinstance(value, str):
        return ""
    return value.strip()


def _clip(text: str, limit: int) -> str:
    """Hard-bound ``text`` to at most ``limit`` characters (ellipsis included)."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _job_skill_text(job: Any) -> str:
    """Job title + tags + JD as one normalized search string (company excluded)."""
    parts: list[str] = [str(_get(job, "title", "") or "")]
    tags = _get(job, "tags") or []
    if isinstance(tags, list):
        parts.extend(str(tag) for tag in tags if tag)
    parts.append(str(_get(job, "jd", "") or ""))
    return " ".join(part for part in parts if part)


def _role_company(job: Any) -> tuple[str, str]:
    """Target role and company, with neutral fallbacks when a field is absent."""
    title = _text(_get(job, "title")) or "目标岗位"
    company = _text(_get(job, "company")) or "目标公司"
    return title, company


def _entry_phrases(entry: Any) -> list[str]:
    """Every skill phrase carried by one ``skills`` entry (name + keywords)."""
    if isinstance(entry, dict):
        phrases: list[str] = []
        name = entry.get("name")
        if isinstance(name, str) and name.strip():
            phrases.append(name.strip())
        keywords = entry.get("keywords")
        if isinstance(keywords, list):
            phrases.extend(
                str(keyword).strip()
                for keyword in keywords
                if isinstance(keyword, str) and keyword.strip()
            )
        return phrases
    if isinstance(entry, str) and entry.strip():
        return [entry.strip()]
    return []


def _entry_relevant(
    entry: Any,
    job_tokens: set[str],
    job_text_lower: str,
    matched_lower: set[str],
) -> bool:
    for phrase in _entry_phrases(entry):
        lowered = phrase.lower()
        if lowered in matched_lower:
            return True
        phrase_tokens = set(_tokens(phrase))
        if phrase_tokens and (
            phrase_tokens.issubset(job_tokens) or lowered in job_text_lower
        ):
            return True
    return False


def _matched_skill_phrases(base_data: dict[str, Any], match: Any) -> list[str]:
    """Matched skills from ``match`` that actually exist in the base resume."""
    matched = _get(match, "matched_skills") or []
    if not isinstance(matched, list):
        return []
    by_lower = {phrase.lower(): phrase for phrase in _resume_skill_phrases(base_data)}
    result: list[str] = []
    seen: set[str] = set()
    for item in matched:
        if not isinstance(item, str):
            continue
        key = item.strip().lower()
        if key and key in by_lower and key not in seen:
            seen.add(key)
            result.append(by_lower[key])
    return result


def _relevant_skill_phrases(base_data: dict[str, Any], job: Any) -> list[str]:
    """Resume skill phrases that overlap the job's structured text."""
    job_text = _job_skill_text(job)
    job_text_lower = job_text.lower()
    job_tokens = set(_tokens(job_text))
    if not job_tokens:
        return []
    result: list[str] = []
    for phrase in _resume_skill_phrases(base_data):
        phrase_tokens = set(_tokens(phrase))
        if phrase_tokens and (
            phrase_tokens.issubset(job_tokens) or phrase.lower() in job_text_lower
        ):
            result.append(phrase)
    return result


def _summary_skills(
    base_data: dict[str, Any], job: Any, match: Any
) -> list[str]:
    matched = _matched_skill_phrases(base_data, match)
    candidates = matched or _relevant_skill_phrases(base_data, job)
    return candidates[:MAX_SUMMARY_SKILLS]


def _experience_bits(work: Any) -> list[str]:
    """Bounded, copied-only experience phrases derived from base ``work`` entries."""
    if not isinstance(work, list):
        return []
    bits: list[str] = []
    for entry in work[:MAX_COVER_EXPERIENCE]:
        if not isinstance(entry, dict):
            continue
        position = _text(entry.get("position")) or _text(entry.get("title"))
        org = _text(entry.get("company")) or _text(entry.get("name"))
        if position and org:
            bits.append(f"在{org}担任{position}")
        elif position:
            bits.append(f"担任{position}")
    return bits


# ---------------------------------------------------------------------------
# Public builders
# ---------------------------------------------------------------------------


def build_tailored_resume(
    base_data: dict[str, Any], job: Any, match: Any = None
) -> dict[str, Any]:
    """Return a tailored copy of the base JSON Resume for ``job``.

    The base document is deep-copied and every non-target section is preserved
    verbatim: only ``summary`` is rewritten from the target role/company plus
    existing matched skills, and ``skills`` is stably reordered so the entries
    most relevant to the job come first. No employer, school, date or skill is
    ever invented.
    """
    # Deep-copy so callers can mutate the result without touching the original.
    data = copy.deepcopy(_as_mapping(base_data))

    title, company = _role_company(job)
    skills = _summary_skills(data, job, match)
    if skills:
        summary = (
            f"面向{company}的{title}岗位，重点突出{'、'.join(skills)}等技能，"
            "结合过往经历整理。"
        )
    else:
        summary = f"面向{company}的{title}岗位，依据现有简历内容整理。"
    data["summary"] = _clip(summary, MAX_SUMMARY_CHARS)

    base_skills = data.get("skills")
    if isinstance(base_skills, list):
        job_text = _job_skill_text(job)
        job_text_lower = job_text.lower()
        job_tokens = set(_tokens(job_text))
        matched_lower = {phrase.lower() for phrase in _matched_skill_phrases(data, match)}
        relevant: list[Any] = []
        others: list[Any] = []
        for entry in base_skills:
            if _entry_relevant(entry, job_tokens, job_text_lower, matched_lower):
                relevant.append(entry)
            else:
                others.append(entry)
        data["skills"] = relevant + others

    return data


def build_greeting(
    base_data: dict[str, Any], job: Any, match: Any = None
) -> str:
    """Return a short Chinese greeting (<=300 chars) for the target job.

    Uses the candidate's name/headline plus target company/title and up to three
    matched skills. If no ``match`` is supplied (or it matched nothing present in
    the base resume) the phrasing stays neutral: no skill claim is made.
    """
    data = _as_mapping(base_data)
    basics = data.get("basics") if isinstance(data.get("basics"), dict) else {}
    name = _text(basics.get("name"))
    headline = _text(basics.get("headline"))
    title, company = _role_company(job)
    skills = _matched_skill_phrases(data, match)[:MAX_GREETING_SKILLS]

    intro = f"您好，我是{name}" if name else "您好"
    if headline:
        intro += f"，{headline}"
    intro += "。"

    body = f"看到贵公司{company}的{title}岗位"
    if skills:
        body += f"，我在{'、'.join(skills)}方面有相关经验"
    body += "，希望能有机会与您进一步沟通，谢谢！"

    return _clip(intro + body, MAX_GREETING_CHARS)


def build_cover_letter(
    base_data: dict[str, Any], job: Any, match: Any = None
) -> str:
    """Return a short Chinese cover note (<=1200 chars) using copied facts only."""
    data = _as_mapping(base_data)
    basics = data.get("basics") if isinstance(data.get("basics"), dict) else {}
    name = _text(basics.get("name"))
    headline = _text(basics.get("headline"))
    title, company = _role_company(job)

    skills = (
        _matched_skill_phrases(data, match)
        or _relevant_skill_phrases(data, job)
    )[:MAX_COVER_SKILLS]

    paragraphs: list[str] = [f"尊敬的{company}招聘团队："]

    intro = "您好！"
    if name:
        intro += f"我是{name}"
        if headline:
            intro += f"，{headline}"
        intro += "。"
    intro += f"了解到贵公司正在招聘{title}，希望能申请该岗位。"
    paragraphs.append(intro)

    summary = _text(data.get("summary"))
    if summary:
        paragraphs.append(_clip(summary, MAX_SUMMARY_CHARS))

    experience = _experience_bits(data.get("work"))
    if experience:
        paragraphs.append("我的经历包括" + "；".join(experience) + "。")

    if skills:
        paragraphs.append(f"我的技能包括{'、'.join(skills)}，与岗位需求较为契合。")

    paragraphs.append("期待有机会与您进一步沟通，谢谢！")
    if name:
        paragraphs.append(name)

    return _clip("\n\n".join(p for p in paragraphs if p), MAX_COVER_LETTER_CHARS)
