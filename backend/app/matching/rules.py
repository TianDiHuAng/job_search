"""Pure, deterministic, rules-based scoring for job/resume matching.

``score_match(job, resume_data, preference)`` scores a job against a resume and
optional job preference, returning a :class:`RuleScore` with an overall score,
verdict, per-dimension breakdown, matched/missing skills, reasons and gaps.

Design constraints (from the M4 design doc):

* No LLM, no network, no filesystem, no clock: identical inputs always produce
  identical output.
* Missing signals are neutral (``score is None``) rather than zero; the overall
  score is a weighted mean over dimensions that do have signal (renormalized).
* Text handling is case-insensitive and CJK-safe, with bounded token counts and
  bounded output lists so no single field can grow without limit.
* Only structured fields (title/tags/JD/city/salary/exp/degree/text) are read;
  raw HTML is never consulted.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# Dimension weights (sum == 1.0). The overall score is a re-normalized weighted
# mean over the dimensions that actually have signal (``score is not None``).
WEIGHTS: dict[str, float] = {
    "skills": 0.35,
    "experience": 0.20,
    "education": 0.10,
    "salary": 0.15,
    "location": 0.10,
    "remote": 0.10,
}

DIMENSION_LABELS: dict[str, str] = {
    "skills": "技能",
    "experience": "经验",
    "education": "学历",
    "salary": "薪资",
    "location": "地点",
    "remote": "远程",
}

# Bounds keep every output small and prompt-safe.
MAX_TOKENS = 400
MAX_MATCHED_SKILLS = 20
MAX_MISSING_SKILLS = 20
MAX_REASONS = 12
MAX_GAPS = 12
MAX_TEXT_CHARS = 200

_VERDICT_STRONG = 80
_VERDICT_GOOD = 60
_VERDICT_FAIR = 40

_CJK = "\u4e00-\u9fff"
# ASCII tech tokens (keep +, #, ., -) and contiguous CJK runs.
_TOKEN_RE = re.compile(rf"[a-z0-9][a-z0-9+#.\-]*|[{_CJK}]+")

# Common English words that carry no matching signal for a role.
_ASCII_STOPWORDS = frozenset(
    {
        "a", "an", "the", "and", "or", "of", "to", "in", "on", "for", "with",
        "at", "by", "as", "is", "are", "be", "been", "this", "that", "these",
        "those", "from", "we", "you", "they", "it", "our", "your", "their",
        "will", "can", "has", "have", "had", "using", "use", "used", "etc",
        "plus", "strong", "good", "great", "ability", "skills", "skill",
        "work", "working", "team", "role", "position", "job", "岗位", "职位",
        "engineer", "developer", "manager", "specialist", "analyst", "intern",
        "senior", "junior", "lead", "staff", "principal", "assistant",
        "coordinator", "consultant", "director",
    }
)

# Common Chinese bigrams/unigrams that are descriptive rather than skill-like.
_CJK_STOPWORDS = frozenset(
    {
        "工程", "程师", "负责", "要求", "熟悉", "熟练", "优先", "经验", "能力",
        "工作", "公司", "岗位", "职位", "我们", "团队", "以及", "相关", "以上",
        "具备", "良好", "进行", "能够", "任职", "责任", "职责", "描述",
        "的", "了", "和", "与", "及", "或", "等", "在", "为", "有", "是",
        "并", "对", "我", "你", "他", "她", "它", "中", "上", "下",
    }
)

_STOPWORDS = _ASCII_STOPWORDS | _CJK_STOPWORDS

_REMOTE_KEYWORDS = (
    "remote",
    "work from home",
    "wfh",
    "远程",
    "居家",
    "在家办公",
    "弹性工作",
    "异地",
)

# Experience level synonyms mapped to an ordinal rank.
_EXPERIENCE_LEVELS: tuple[tuple[str, int], ...] = (
    ("intern", 0),
    ("实习", 0),
    ("应届", 0),
    ("在校", 0),
    ("junior", 1),
    ("entry", 1),
    ("初级", 1),
    ("助理", 1),
    ("mid", 2),
    ("middle", 2),
    ("intermediate", 2),
    ("中级", 2),
    ("3-5", 2),
    ("senior", 3),
    ("高级", 3),
    ("资深", 3),
    ("lead", 4),
    ("principal", 4),
    ("staff", 4),
    ("专家", 4),
    ("架构", 4),
    ("负责人", 4),
)

# Highest-degree synonyms mapped to an ordinal rank.
_DEGREE_LEVELS: tuple[tuple[str, int], ...] = (
    ("phd", 4),
    ("doctor", 4),
    ("博士", 4),
    ("master", 3),
    ("硕士", 3),
    ("mba", 3),
    ("研究生", 3),
    ("bachelor", 2),
    ("本科", 2),
    ("学士", 2),
    ("associate", 1),
    ("大专", 1),
    ("专科", 1),
    ("high school", 0),
    ("高中", 0),
)


@dataclass
class RuleScore:
    """The bounded, explainable result of :func:`score_match`."""

    score: int
    verdict: str
    dimensions: dict[str, dict[str, Any]]
    matched_skills: list[str]
    missing_skills: list[str]
    reasons: list[str]
    gaps: list[str]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Read ``name`` from a mapping or an object, returning ``default`` if absent."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _as_mapping(value: Any) -> dict[str, Any]:
    """Coerce a resume payload (dict or pydantic model) into a plain dict."""
    if value is None:
        return {}
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        try:
            result = dump()
        except TypeError:
            result = dump(mode="python")
        if isinstance(result, dict):
            return result
    return {}


def _is_cjk_text(text: str) -> bool:
    return bool(text) and all("\u4e00" <= char <= "\u9fff" for char in text)


def _iter_terms(text: str):
    """Yield normalized tokens; CJK runs become bigrams so partial CJK overlap counts."""
    for match in _TOKEN_RE.finditer((text or "").lower()):
        raw = match.group(0).strip(".-")
        if not raw:
            continue
        if _is_cjk_text(raw):
            if len(raw) == 1:
                yield raw
            else:
                for index in range(len(raw) - 1):
                    yield raw[index : index + 2]
        else:
            yield raw


def _tokens(text: str, *, drop_stopwords: bool = True) -> list[str]:
    """Return an ordered, bounded list of tokens from ``text``."""
    result: list[str] = []
    for term in _iter_terms(text):
        if drop_stopwords and term in _STOPWORDS:
            continue
        result.append(term)
        if len(result) >= MAX_TOKENS:
            break
    return result


def _clip(text: str, limit: int = MAX_TEXT_CHARS) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def _clamp(value: int, low: int = 0, high: int = 100) -> int:
    return max(low, min(high, value))


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        digits = re.sub(r"[^0-9]", "", value)
        if digits:
            return int(digits)
    return None


def _verdict_for(score: int) -> str:
    if score >= _VERDICT_STRONG:
        return "strong"
    if score >= _VERDICT_GOOD:
        return "good"
    if score >= _VERDICT_FAIR:
        return "fair"
    return "weak"


def _dimension(name: str, score: int | None, detail: str) -> dict[str, Any]:
    return {
        "score": None if score is None else _clamp(score),
        "weight": WEIGHTS[name],
        "detail": _clip(detail),
    }


# ---------------------------------------------------------------------------
# Resume / job extraction
# ---------------------------------------------------------------------------


def _resume_skill_phrases(resume_data: dict[str, Any]) -> list[str]:
    """Discrete, human-readable resume skill phrases (names + keywords)."""
    phrases: list[str] = []
    for skill in resume_data.get("skills") or []:
        if isinstance(skill, dict):
            name = skill.get("name")
            if isinstance(name, str) and name.strip():
                phrases.append(name.strip())
            keywords = skill.get("keywords")
            if isinstance(keywords, list):
                phrases.extend(
                    str(keyword).strip()
                    for keyword in keywords
                    if isinstance(keyword, str) and keyword.strip()
                )
        elif isinstance(skill, str) and skill.strip():
            phrases.append(skill.strip())

    seen: set[str] = set()
    unique: list[str] = []
    for phrase in phrases:
        key = phrase.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(phrase)
    return unique


def _resume_text(resume_data: dict[str, Any]) -> str:
    """Concatenate the resume fields that carry skill/keyword signal."""
    parts: list[str] = []
    basics = resume_data.get("basics") or {}
    if isinstance(basics, dict):
        parts.append(str(basics.get("headline") or ""))
    parts.append(str(resume_data.get("summary") or ""))
    for skill in resume_data.get("skills") or []:
        if isinstance(skill, dict):
            parts.append(str(skill.get("name") or ""))
            keywords = skill.get("keywords")
            if isinstance(keywords, list):
                parts.extend(str(keyword) for keyword in keywords if keyword)
        elif isinstance(skill, str):
            parts.append(skill)
    return " ".join(part for part in parts if part)


def _job_text(job: Any) -> str:
    """Job title + tags + JD as one searchable string (company excluded)."""
    parts: list[str] = [str(_get(job, "title", "") or "")]
    tags = _get(job, "tags") or []
    if isinstance(tags, list):
        parts.extend(str(tag) for tag in tags if tag)
    parts.append(str(_get(job, "jd", "") or ""))
    return " ".join(part for part in parts if part)


def _parse_year(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"(?:19|20)\d{2}", value)
        if match:
            return float(match.group(0))
    return None


def _resume_years(resume_data: dict[str, Any]) -> float | None:
    total = 0.0
    found = False
    for work in resume_data.get("work") or []:
        if not isinstance(work, dict):
            continue
        start = _parse_year(work.get("startDate"))
        end = _parse_year(work.get("endDate"))
        if start is None or end is None:
            continue
        if end >= start:
            total += end - start
            found = True
    return total if found else None


def _parse_years_requirement(text: Any) -> float | None:
    if not isinstance(text, str):
        return None
    ranged = re.search(
        r"(\d+(?:\.\d+)?)\s*(?:-|~|至|到)\s*(\d+(?:\.\d+)?)", text
    )
    if ranged:
        return (float(ranged.group(1)) + float(ranged.group(2))) / 2
    single = re.search(r"(\d+(?:\.\d+)?)\s*(?:\+)?\s*(?:年|years?|yrs?)", text)
    if single:
        return float(single.group(1))
    return None


def _level_rank(text: Any) -> int | None:
    if not isinstance(text, str):
        return None
    lowered = text.strip().lower()
    if not lowered:
        return None
    for keyword, rank in _EXPERIENCE_LEVELS:
        if keyword in lowered:
            return rank
    return None


def _level_from_years(years: float | None) -> int | None:
    if years is None:
        return None
    if years < 3:
        return 1
    if years < 5:
        return 2
    if years < 8:
        return 3
    return 4


def _degree_rank(text: Any) -> int | None:
    if not isinstance(text, str):
        return None
    lowered = text.strip().lower()
    if not lowered:
        return None
    for keyword, rank in _DEGREE_LEVELS:
        if keyword in lowered:
            return rank
    return None


def _resume_degree_rank(resume_data: dict[str, Any]) -> int | None:
    best: int | None = None
    for education in resume_data.get("education") or []:
        if not isinstance(education, dict):
            continue
        for key in ("studyType", "degree"):
            rank = _degree_rank(education.get(key))
            if rank is not None and (best is None or rank > best):
                best = rank
    return best


def _normalize_city(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    city = value.strip().lower()
    for suffix in ("地区", "市", "区"):
        if city.endswith(suffix):
            city = city[: -len(suffix)]
    return city


def _is_cjk_char(char: str) -> bool:
    return "\u4e00" <= char <= "\u9fff"


def _missing_job_tokens(
    job_text: str, resume_tokens: set[str], resume_text: str
) -> list[str]:
    """Salient job tokens absent from the resume, bounded and de-duplicated.

    Naive CJK bigram tokenization produces boundary noise (e.g. ``发工`` from
    ``开发`` + ``工程师``). A CJK bigram is only a meaningful *missing* term when
    it is composed entirely of characters the resume never uses; if it touches a
    character that already appears in the resume it is a boundary artifact and
    is dropped. ASCII tokens are kept as-is when absent from the resume.
    """
    resume_cjk_chars = {char for char in resume_text if _is_cjk_char(char)}
    missing: list[str] = []
    seen: set[str] = set()
    for term in _tokens(job_text):
        if term in resume_tokens or term in seen:
            continue
        if any(_is_cjk_char(char) for char in term) and any(
            char in resume_cjk_chars for char in term
        ):
            # Mixed into a resume-known character -> CJK boundary noise.
            continue
        seen.add(term)
        missing.append(_clip(term, 60))
        if len(missing) >= MAX_MISSING_SKILLS:
            break
    return missing


# ---------------------------------------------------------------------------
# Dimension scorers. Each returns ``(score | None, detail, *extras)``.
# ---------------------------------------------------------------------------


def _score_skills(
    job: Any, resume_data: dict[str, Any]
) -> tuple[int | None, str, list[str], list[str]]:
    phrases = _resume_skill_phrases(resume_data)
    # The skills-coverage denominator is the resume's *skill/keyword* vocabulary
    # (the skills list), never the free-text summary. Including the summary would
    # let a verbose, unrelated summary dilute an otherwise strong match, and a
    # headline-only resume with no skills list would otherwise score a misleading
    # 100 from its headline tokens alone.
    skill_tokens = set(_tokens(" ".join(phrases)))
    # Full resume text is still used to decide which job tokens are genuinely
    # absent (missing-skills) and to suppress CJK boundary-noise bigrams.
    resume_text = _resume_text(resume_data)
    resume_tokens = set(_tokens(resume_text))
    job_text = _job_text(job)
    job_tokens = set(_tokens(job_text))

    # No resume skill/keyword signal -> neutral rather than a misleading zero.
    if not skill_tokens:
        return None, "简历缺少可用于技能匹配的技能/关键词信息", [], []
    if not job_tokens:
        return None, "岗位缺少可用于技能匹配的文本信息", [], []

    intersection = skill_tokens & job_tokens
    # Score by RESUME coverage: how much of the resume's skill vocabulary the
    # job actually asks for. The denominator is the skills list only, so a long
    # summary cannot dilute the score; dividing by the job token count would
    # systematically under-score (especially for CJK bigrams).
    coverage = len(intersection) / len(skill_tokens)
    score = _clamp(round(coverage * 100))

    job_text_lower = job_text.lower()
    matched: list[str] = []
    for phrase in phrases:
        phrase_tokens = set(_tokens(phrase))
        if not phrase_tokens:
            continue
        if phrase_tokens.issubset(job_tokens) or phrase.lower() in job_text_lower:
            matched.append(_clip(phrase, 60))
        if len(matched) >= MAX_MATCHED_SKILLS:
            break

    missing = _missing_job_tokens(job_text, resume_tokens, resume_text)

    detail = f"技能覆盖 {score}%（命中 {len(matched)} 项，缺失 {len(missing)} 项）"
    return score, detail, matched, missing


def _score_experience(
    job: Any, resume_data: dict[str, Any], preference: Any
) -> tuple[int | None, str]:
    job_rank = _level_rank(_get(job, "exp_level"))
    if job_rank is None:
        job_rank = _level_rank(_get(job, "experience_text"))
    if job_rank is None:
        job_rank = _level_from_years(
            _parse_years_requirement(_get(job, "experience_text"))
        )
    if job_rank is None:
        return None, "岗位未提供经验要求"

    resume_rank = _level_rank(_get(preference, "experience_level"))
    if resume_rank is None:
        resume_rank = _level_from_years(_resume_years(resume_data))
    if resume_rank is None:
        return None, "简历缺少经验信息"

    # Asymmetric like education: meeting or exceeding the requirement is a full
    # match; only being under-qualified is scaled down.
    difference = job_rank - resume_rank
    if difference <= 0:
        score = 100
    elif difference == 1:
        score = 70
    elif difference == 2:
        score = 45
    elif difference == 3:
        score = 25
    else:
        score = 10
    return score, f"岗位经验等级 {job_rank} / 简历经验等级 {resume_rank}"


def _score_education(job: Any, resume_data: dict[str, Any]) -> tuple[int | None, str]:
    job_rank = _degree_rank(_get(job, "degree_level"))
    if job_rank is None:
        job_rank = _degree_rank(_get(job, "degree_text"))
    if job_rank is None:
        return None, "岗位未提供学历要求"

    resume_rank = _resume_degree_rank(resume_data)
    if resume_rank is None:
        return None, "简历缺少学历信息"

    difference = job_rank - resume_rank
    if difference <= 0:
        score = 100
    elif difference == 1:
        score = 60
    elif difference == 2:
        score = 30
    else:
        score = 10
    return score, f"岗位学历等级 {job_rank} / 简历学历等级 {resume_rank}"


def _score_salary(job: Any, preference: Any) -> tuple[int | None, str]:
    job_min = _as_int(_get(job, "salary_min"))
    job_max = _as_int(_get(job, "salary_max"))
    if job_min is None and job_max is None:
        return None, "岗位未提供薪资区间"

    # Preference salary_min/salary_max are monthly figures. Only a monthly job
    # salary unit is directly comparable; a daily/hourly/yearly (or unknown)
    # posting cannot be compared without an implicit conversion, so stay neutral
    # instead of scoring its raw numbers as a near-zero monthly salary.
    salary_unit = _get(job, "salary_unit")
    if salary_unit != "month":
        unit_label = salary_unit if isinstance(salary_unit, str) and salary_unit else "未知"
        return None, f"岗位薪资单位为{unit_label}，非月薪不参与薪资比较"

    pref_min = _as_int(_get(preference, "salary_min"))
    pref_max = _as_int(_get(preference, "salary_max"))
    if pref_min is None and pref_max is None:
        return None, "未设置期望薪资"

    job_low = job_min if job_min is not None else job_max
    job_high = job_max if job_max is not None else job_min
    pref_low = pref_min if pref_min is not None else pref_max
    pref_high = pref_max if pref_max is not None else pref_min
    assert job_low is not None and job_high is not None
    assert pref_low is not None and pref_high is not None

    if job_high < pref_low:
        ratio = job_high / pref_low if pref_low > 0 else 0.0
        score = _clamp(round(ratio * 100))
        detail = f"岗位薪资上限 {job_high} 低于期望下限 {pref_low}"
    elif job_low > pref_high:
        score = 100
        detail = f"岗位薪资 {job_low}-{job_high} 高于期望区间"
    else:
        score = 100 if job_low >= pref_low else 80
        detail = f"岗位薪资 {job_low}-{job_high} 与期望 {pref_low}-{pref_high} 区间重叠"
    return score, detail


def _score_location(job: Any, preference: Any) -> tuple[int | None, str]:
    cities = _get(preference, "cities") or []
    pref_cities = [c for c in cities if isinstance(c, str) and c.strip()]
    if not pref_cities:
        return None, "未设置期望城市"

    job_city = _normalize_city(_get(job, "city"))
    if not job_city:
        return None, "岗位未提供城市信息"

    for pref_city in pref_cities:
        normalized = _normalize_city(pref_city)
        if normalized and (normalized in job_city or job_city in normalized):
            return 100, f"岗位城市 {job_city} 符合期望城市"
    return 0, f"岗位城市 {job_city} 不在期望城市内"


def _score_remote(job: Any, preference: Any) -> tuple[int | None, str]:
    if preference is None:
        return None, "未设置远程偏好"
    if not _get(preference, "remote_ok"):
        return None, "未要求远程"

    job_text = _job_text(job).lower()
    if any(keyword in job_text for keyword in _REMOTE_KEYWORDS):
        return 100, "岗位支持远程，符合远程偏好"
    return 20, "期望远程但岗位未体现远程信息"


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def score_match(job: Any, resume_data: Any, preference: Any = None) -> RuleScore:
    """Score ``job`` against ``resume_data`` (JSON Resume dict) and ``preference``.

    Pure and deterministic: the same inputs always yield the same result. Each
    dimension contributes only when it has signal; the overall score is the
    weighted mean of the available dimensions (weights re-normalized).
    """
    data = _as_mapping(resume_data)

    skill_score, skill_detail, matched_skills, missing_skills = _score_skills(
        job, data
    )
    experience_score, experience_detail = _score_experience(job, data, preference)
    education_score, education_detail = _score_education(job, data)
    salary_score, salary_detail = _score_salary(job, preference)
    location_score, location_detail = _score_location(job, preference)
    remote_score, remote_detail = _score_remote(job, preference)

    dimensions = {
        "skills": _dimension("skills", skill_score, skill_detail),
        "experience": _dimension("experience", experience_score, experience_detail),
        "education": _dimension("education", education_score, education_detail),
        "salary": _dimension("salary", salary_score, salary_detail),
        "location": _dimension("location", location_score, location_detail),
        "remote": _dimension("remote", remote_score, remote_detail),
    }

    weighted_sum = 0.0
    total_weight = 0.0
    for name, dimension in dimensions.items():
        if dimension["score"] is None:
            continue
        weighted_sum += dimension["score"] * WEIGHTS[name]
        total_weight += WEIGHTS[name]

    if total_weight > 0:
        overall = _clamp(round(weighted_sum / total_weight))
    else:
        overall = 0
    verdict = _verdict_for(overall)

    reasons: list[str] = []
    if total_weight > 0:
        reasons.append(f"综合匹配得分 {overall}")
    for name in ("skills", "experience", "education", "salary", "location", "remote"):
        dimension = dimensions[name]
        if dimension["score"] is not None:
            reasons.append(
                f"{DIMENSION_LABELS[name]}：{dimension['detail']}"
                f"（得分 {dimension['score']}）"
            )

    gaps: list[str] = []
    if missing_skills:
        gaps.append("缺少关键技能：" + "、".join(missing_skills[:10]))
    if dimensions["salary"]["score"] is not None and dimensions["salary"]["score"] < 60:
        gaps.append("薪资期望不匹配")
    if (
        dimensions["location"]["score"] is not None
        and dimensions["location"]["score"] < 60
    ):
        gaps.append("工作地点不符合期望")
    if (
        dimensions["experience"]["score"] is not None
        and dimensions["experience"]["score"] < 50
    ):
        gaps.append("经验要求存在差距")
    if (
        dimensions["education"]["score"] is not None
        and dimensions["education"]["score"] < 50
    ):
        gaps.append("学历要求存在差距")

    if total_weight == 0:
        reasons.append("数据不足，无法评估匹配度")

    return RuleScore(
        score=overall,
        verdict=verdict,
        dimensions=dimensions,
        matched_skills=matched_skills[:MAX_MATCHED_SKILLS],
        missing_skills=missing_skills[:MAX_MISSING_SKILLS],
        reasons=[_clip(reason) for reason in reasons[:MAX_REASONS]],
        gaps=[_clip(gap) for gap in gaps[:MAX_GAPS]],
    )
