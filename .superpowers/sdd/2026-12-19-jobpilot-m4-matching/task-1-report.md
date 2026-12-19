# Task 1 Report: MatchReport model, migration, and rules scoring engine

Implemented the M4 Task 1 scope only: the SQLModel `MatchReport` table, one
Alembic revision creating it, and the pure deterministic rules scorer. No LLM,
API, service, or frontend work is included.

## Changes

- `backend/app/models.py`: added `MatchReport` (table `match_reports`) with
  `user_id`/`job_id`/`resume_id` foreign keys (each indexed), `score` (0..100
  check), `verdict` (strong|good|fair|weak check), JSON `dimensions`,
  `matched_skills`, `missing_skills`, `reasons`, `gaps`, `engine`
  (rules|llm|hybrid check), nullable `model`, and `created_at`/`updated_at`.
  Constraints: `uq_match_report_user_job_resume` unique on
  `(user_id, job_id, resume_id)` and `ix_match_reports_user_score` on
  `(user_id, score)` for ordered listing. JSON fields use `default_factory` so
  every instance gets independent containers.
- `backend/app/matching/__init__.py` and `backend/app/matching/rules.py`: a pure
  `score_match(job, resume_data, preference) -> RuleScore` scorer. It only reads
  stored structured fields (title/tags/JD/city/salary/exp/degree/text), never raw
  HTML, never touches the network, and is deterministic.
  - Dimensions/weights: skills 0.35, experience 0.20, education 0.10,
    salary 0.15, location 0.10, remote 0.10. Each yields `{score: int|null,
    weight, detail}` and the overall score is the re-normalized weighted mean
    over dimensions that have signal; no signal → score 0, verdict `weak`, and a
    "数据不足" reason. Verdict thresholds: >=80 strong, >=60 good, >=40 fair,
    else weak.
  - Missing signals are neutral (`null`) rather than zero: experience/education
    when the job lacks the requirement, salary when either side lacks numeric
    salary, location when no preference cities, remote when no remote
    requirement.
  - Skills: case-insensitive, CJK-safe tokenization (CJK runs become bigrams so
    partial CJK overlap counts), bounded token count, bounded matched/missing
    lists (≤20 each). `matched_skills` are resume skill phrases found in the job;
    `missing_skills` are salient job tokens absent from the resume.
  - Also emits bounded `reasons` and `gaps` derived only from those dimensions.
- `backend/migrations/versions/bc9ef3b0f75b_add_match_reports.py`: new revision
  (`down_revision = d4e97a1c2b60`) creating the table with FKs, PK,
  check/unique constraints and the four indexes, plus a symmetric downgrade that
  drops the indexes then the table.
- `backend/tests/test_matching_rules.py`: focused tests for columns/table name,
  JSON independent defaults, unique constraint, overlap→strong, disjoint→weak,
  missing-signal neutrality, insufficient-data handling, deterministic
  repeatability, bounded skill lists, CJK token handling, and the
  salary/location/remote dimensions.

`backend/app/main.py` already does `from app import models`, which now registers
`MatchReport` on the metadata (also `alembic/env.py`).

## Verification

- Initial focused run failed at collection: `ModuleNotFoundError: No module named
  'app.matching'` (red before implementation).
- Focused matching tests: `14 passed`.
- Focused matching + Alembic parity/migration tests: `15 passed`.
- Full backend suite: `236 passed` (includes `alembic upgrade head` +
  `alembic check` parity).

No known concerns.

## Review fix round 1

- **Skills scoring now uses resume coverage.** Previously the score divided the
  intersection by `|job_tokens|` (job recall), which systematically under-scored
  and was especially wrong for CJK bigram tokenization. It now divides by
  `|resume_tokens|` (resume coverage): `score = clamp(round(100 * |intersection|
  / |resume_tokens|))`. If the resume has no skill/keyword tokens the skills
  dimension is neutral (`None`) rather than 0. The CJK fixture now scores 100
  (strong) instead of ~50 (fair); disjoint skills still score 0 (weak) and
  overlapping skills still score strong.
- **CJK-boundary noise removed from `missing_skills`.** A CJK bigram is only
  reported as missing when it is composed entirely of characters the resume
  never uses; bigrams that touch a resume character (e.g. `发工` from `开发` +
  `工程师`) are dropped as boundary artifacts. ASCII missing tokens are
  unchanged. Lists stay bounded and de-duplicated.
- **Experience dimension is now asymmetric** like education: meeting/exceeding
  the requirement (`diff <= 0`) scores 100; only under-qualification is scaled
  down (70/45/25/10). Previously over-qualified was penalized the same as
  under-qualified.
- **Tests added:** asymmetric experience (over-qualified → 100, under-qualified
  < 100); DB CHECK constraints reject `score=101`, invalid `verdict`, invalid
  `engine` (`IntegrityError`); `job.raw` is ignored (identical result whether
  skill-like content exists only in `raw`); exact verdict boundaries at
  80/60/40 (`_verdict_for`); strengthened CJK test (score ≥ 80, strong, no
  boundary-noise bigram).

Review-fix verification:

- Focused `tests/test_matching_rules.py`: `20 passed`.
- Alembic parity (`tests/test_migrations.py`): `1 passed`.
- Full backend suite: `242 passed`.

