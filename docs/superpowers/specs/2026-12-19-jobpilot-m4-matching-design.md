# M4 Matching Engine and Report Design

## Goal

Score crawled job postings against a user's resume, produce an explainable
match report (dimensions, matched/missing skills, reasons, gaps), and surface
it in the job pool so the user can triage which jobs to pursue.

## Scope

- Deterministic rules-based scoring that works with no LLM and no network.
- Optional LLM-assisted re-ranking/explanation using the user's own LLM config,
  with safe fallback to rules on any LLM error.
- Persisted, idempotent match reports scoped per user.
- Single-job and bounded batch matching APIs.
- Job-pool UI: score badge, verdict, and a match-detail panel.

Out of scope (later milestones): tailored resume/message generation (M5),
semi-automatic application + kanban (M6), extra site adapters (M7), release
polish (M8).

## Data model: MatchReport

`backend/app/models.py` adds `MatchReport` (table `match_reports`):

- `id`: int PK
- `user_id`: int FK users.id, indexed
- `job_id`: int FK jobs.id, indexed
- `resume_id`: int FK resumes.id, indexed
- `score`: int 0..100
- `verdict`: str in `strong|good|fair|weak`
- `dimensions`: JSON dict - each of skills, experience, education, salary,
  location, remote maps to {score: int|null, weight: number, detail: str}
- `matched_skills`: JSON list[str]
- `missing_skills`: JSON list[str]
- `reasons`: JSON list[str]
- `gaps`: JSON list[str]
- `engine`: str in `rules|llm|hybrid`
- `model`: str|null (LLM model id when used)
- `created_at`, `updated_at`: datetime

Constraints:
- UniqueConstraint(user_id, job_id, resume_id) - re-matching upserts the same
  row (no unbounded growth).
- Index (user_id, score) for ordered listing.

Migration: one Alembic revision creating the table + constraints + indexes, with
a symmetric downgrade. Alembic parity test must stay green.

## Scoring (rules engine)

`backend/app/matching/rules.py` - pure, deterministic, bounded function
`score_match(job, resume_data, preference) -> RuleScore`.

Dimensions and default weights:
- skills (0.35): overlap between resume skills/keywords and job
  title/tags/JD tokens (case-insensitive, CJK-safe token set, bounded token
  count). matched_skills = resume tokens present in the job; missing_skills =
  salient job tokens not in the resume (bounded to ~20).
- experience (0.20): compare resume years/exp_level with job exp_level/
  experience_text; neutral (None) when job has no signal.
- education (0.10): compare highest resume degree with job degree_level;
  neutral when job has no signal.
- salary (0.15): compare job salary_min/max against preference salary range;
  neutral when either side lacks numeric salary.
- location (0.10): job city vs preference cities; neutral when no preference.
- remote (0.10): preference remote_ok vs job text; neutral when unspecified.

Each dimension yields score in [0,100] | null and a short detail. Overall score
= weighted mean over dimensions with a non-null score (renormalized weights);
if no dimension has signal, score is 0 with verdict weak and a reason
explaining insufficient data. Verdict thresholds: >=80 strong, >=60 good,
>=40 fair, else weak. All text output is bounded and derived only from stored
structured fields; raw HTML is never read.

## Optional LLM layer

`backend/app/matching/llm.py` - `llm_review(payload, llm_config) -> LLMScore`
using an OpenAI-compatible chat endpoint (reuse the resume-parser pattern).
- Inputs: a compact JSON with resume summary/skills and job title/company/
  tags/salary/JD (JD truncated to a bounded length). Both resume and job text
  are treated strictly as untrusted data; the system prompt forbids following
  embedded instructions and forbids inventing facts.
- Output: validated pydantic {score: int, verdict, reasons: list[str],
  gaps: list[str], matched_skills: list[str], missing_skills: list[str]}.
- Any timeout/upstream/parse/validation error raises a fixed safe error; the
  matcher catches it and falls back to the rules result, recording a warning in
  reasons and keeping engine="rules" (no crash, no partial write).
- Per-user LLM config is resolved via app.llm.user_config.resolve_user_llm_config
  (already used by settings). No API key is ever logged or returned.

## Matching service

`backend/app/matching/engine.py` - `build_report(user_id, job, resume, preference,
*, use_llm, llm_config) -> ReportData`:
- Always computes the rules score.
- When use_llm and an LLM config is usable, blends: final score = 0.5*rules +
  0.5*llm (rounded), engine="hybrid", merges reasons/gaps/skills (bounded,
  de-duplicated). If LLM fails, returns the pure rules report with a warning.
- Returns a plain dict of column values; the repository does the upsert.

`backend/app/matching/repository.py` - `MatchRepository`:
- upsert_report(...), get_report(user_id, report_id), latest_for_job(...),
  list_reports(user_id, filters, limit, offset).
- Upsert is one transaction; user-scoped.

## API

All routes are under /api, bearer-authenticated, user-scoped; cross-user or
absent resources return 404 with fixed messages. Registered in
`backend/app/routers/matching.py`, wired into main.py.

- POST /api/jobs/{job_id}/match body {resume_id?: int, use_llm?: bool} ->
  MatchReportOut 200. Validates the job and resume belong to the caller; if
  resume_id omitted uses the caller's default resume (404 if none). Creates or
  updates the report for (user, job, resume).
- POST /api/match/batch body {resume_id?: int, job_ids?: int[], filters?:
  {site,title,company,location}, use_llm?: bool, limit?: int} -> {matched:int,
  skipped:int, report_ids:list[int]}. Bounded: at most 50 jobs per call; only
  the caller's jobs. Ignores ids/jobs that are not the caller's (counted in
  skipped).
- GET /api/matches query {min_score?, verdict?, job_id?, limit, offset} ->
  paginated {items, total, limit, offset}, ordered by score desc then id.
- GET /api/matches/{report_id} -> MatchReportOut.
- GET /api/jobs/{job_id}/match -> latest MatchReportOut or 404.

MatchReportOut exposes score, verdict, dimensions, matched/missing skills,
reasons, gaps, engine, model, timestamps, job_id, resume_id. It never includes
raw job fields, LLM keys, or any credentials. Fixed safe error messages only
(400 validation, 401 auth, 404 absent/cross-user, 422 bad body). Default LLM
failure is a silent rules fallback with engine="rules" (no 500).

## Frontend

- frontend/src/api/matching.ts: typed client for the endpoints above.
- Job pool (JobPool.tsx) job cards gain: a score/verdict badge (when a report
  exists), a "匹配" button that calls single match, and a match-detail panel
  showing dimensions, matched/missing skills, reasons, gaps.
- A "批量匹配" action calls batch (bounded) and refreshes badges.
- All rendered as text; no dangerouslySetInnerHTML; no token in URLs.
- Component tests (Vitest + Testing Library) mock the network: render badge from
  a report, run single match, open detail, run batch, and error fallback.

## Global constraints / safety

- Every report row carries user_id; every read/write is user-scoped and
  cross-user access returns 404. Test every route with two users.
- Job JD and resume text are untrusted data: never executed, never copied into
  error messages, never used in prompts except as clearly delimited data.
- Re-matching is idempotent (unique per user/job/resume), never duplicates rows.
- Batch and LLM inputs are bounded; LLM failures degrade to rules without a 500.
- No new external service or secret storage; reuse per-user encrypted LLM config.

## Acceptance

- Focused backend matching tests (rules determinism, missing-data neutrality,
  idempotent upsert, LLM fallback, API auth/isolation/batch bounds).
- Full backend suite green (includes Alembic parity).
- Full frontend tests + production build green.
- Deterministic contract: a job with overlapping skills scores strong; a job
  with disjoint skills scores weak; re-match keeps one row; cross-user match
  returns 404.
