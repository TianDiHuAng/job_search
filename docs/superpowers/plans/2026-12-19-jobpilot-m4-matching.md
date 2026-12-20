# M4 Matching Engine and Report Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Score crawled jobs against the user's resume with a deterministic rules engine plus an optional LLM review, persist explainable match reports, expose user-scoped match APIs, and show match badges/details in the job pool.

**Architecture:** A pure `matching/rules.py` computes per-dimension scores from stored Job + resume JSON + JobPreference. `matching/llm.py` optionally refines the result through the user's encrypted LLM config with strict validation and safe fallback. `matching/engine.py` combines them and `matching/repository.py` upserts one `MatchReport` per (user, job, resume). FastAPI routes in `routers/matching.py` expose single/batch/list/detail. The React job pool renders badges and a detail panel.

**Tech Stack:** FastAPI, SQLModel/SQLAlchemy, SQLite, Python 3.11, React + TypeScript + Vite, Vitest, Alembic.

**Spec:** `docs/superpowers/specs/2026-12-19-jobpilot-m4-matching-design.md`

## Global Constraints

- Every `MatchReport` row carries `user_id`; every read/write is user-scoped and cross-user access returns 404. Test every route with two users.
- Job JD and resume text are untrusted data: never executed, never copied into error messages, never placed in prompts except as clearly delimited data.
- Rules scoring is deterministic and needs no network; missing signals are neutral (null), not fabricated.
- Re-matching is idempotent: unique (user_id, job_id, resume_id); no duplicate rows.
- Batch and LLM inputs are bounded; any LLM failure degrades to rules with `engine="rules"`, never a 500 or partial write.
- API responses never include raw job fields, LLM keys, or credentials; fixed safe errors only.
- No new external service or secret store; reuse the per-user encrypted LLM config.

## Review Focus

- Two users cannot match/read each other's jobs or reports by guessed ids.
- Re-matching the same (user, job, resume) updates one row; count stays 1.
- Overlapping skills -> strong; disjoint skills -> weak; no-signal job -> weak with an insufficiency reason (deterministic).
- LLM timeout/invalid response falls back to rules without 500 and without a partial/half-written report.
- Batch is bounded (<=50) and skips non-owned ids.

---

### Task 1: MatchReport model, migration, and rules scoring engine

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/migrations/versions/<rev>_add_match_reports.py` (new revision)
- Create: `backend/app/matching/__init__.py`
- Create: `backend/app/matching/rules.py`
- Test: `backend/tests/test_matching_rules.py`

**Interfaces:**
- Produces SQLModel table `MatchReport` (table `match_reports`) with columns and constraints from the spec.
- Produces `score_match(job, resume_data, preference) -> RuleScore` where `RuleScore` exposes `score:int, verdict:str, dimensions:dict, matched_skills:list[str], missing_skills:list[str], reasons:list[str], gaps:list[str]`.

- [ ] **Step 1: Write failing tests** for: model columns/unique constraint; JSON independent defaults; `score_match` overlapping->strong, disjoint->weak, missing-signal neutrality, deterministic repeatability, bounded skills lists, CJK token handling.
- [ ] **Step 2: Run `backend/.venv/Scripts/python -m pytest tests/test_matching_rules.py -q` and confirm failure.**
- [ ] **Step 3: Implement `MatchReport` model + Alembic revision (with downgrade) + `rules.py` scorer** (weights and thresholds from the spec; bounded, deterministic).
- [ ] **Step 4: Run focused tests, the migration parity test, and the full backend suite.**
- [ ] **Step 5: Commit `feat(matching): add match report model and rules scorer`.**

### Task 2: LLM-assisted matcher with safe rules fallback

**Files:**
- Create: `backend/app/matching/llm.py`
- Modify: `backend/app/matching/engine.py` (create)
- Test: `backend/tests/test_matching_llm.py`

**Interfaces:**
- `llm_review(payload: dict, llm_config: LLMConfigLike, timeout: float=45.0) -> LLMScore` (validated; raises fixed safe errors on any failure).
- `build_report(user_id, job, resume, preference, *, use_llm: bool, llm_config) -> ReportData` — always computes rules; blends 0.5/0.5 when LLM succeeds (`engine="hybrid"`); on LLM failure returns rules result (`engine="rules"`) with a bounded warning reason.

- [ ] **Step 1: Write failing tests** using a mocked httpx transport: valid LLM JSON blends to hybrid; timeout/HTTPError/invalid-schema each fall back to rules with `engine="rules"` and no exception; prompt treats inputs as data and truncates JD; output lists bounded.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement `llm.py` and `engine.build_report`** reusing `app.llm.user_config.resolve_user_llm_config` shape; never log keys.
- [ ] **Step 4: Run focused tests and the full backend suite.**
- [ ] **Step 5: Commit `feat(matching): add optional LLM review with rules fallback`.**

### Task 3: Match repository and user-scoped APIs

**Files:**
- Create: `backend/app/matching/repository.py`
- Create: `backend/app/routers/matching.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_matching_api.py`

**Interfaces:**
- `MatchRepository.upsert_report / get_report / latest_for_job / list_reports` (user-scoped, idempotent upsert).
- Routes: `POST /api/jobs/{job_id}/match`, `POST /api/match/batch`, `GET /api/matches`, `GET /api/matches/{id}`, `GET /api/jobs/{job_id}/match`.

- [ ] **Step 1: Write failing API tests** for: single match creates then re-match updates one row; default resume fallback and 404 when none; cross-user job/resume 404; batch bounded (<=50) and skips non-owned ids; list filters (min_score/verdict/job_id) + pagination; detail 404 cross-user; auth 401.
- [ ] **Step 2: Run `pytest tests/test_matching_api.py -q` and confirm failure.**
- [ ] **Step 3: Implement repository + router + `main.py` wiring**; reuse `get_current_user`, existing Job/Resume models, and `resolve_user_llm_config`; fixed safe errors; no raw/keys in responses.
- [ ] **Step 4: Run focused tests and the full backend suite.**
- [ ] **Step 5: Commit `feat(matching): expose match APIs`.**

### Task 4: Job-pool matching UI

**Files:**
- Create: `frontend/src/api/matching.ts`
- Modify: `frontend/src/pages/JobPool.tsx`
- Create/Modify: `frontend/src/types` as needed
- Test: `frontend/src/pages/JobPool.test.tsx` (extend) or new `MatchPanel.test.tsx`

**Interfaces:**
- Typed client for the match endpoints.
- Job cards show score/verdict badge when a report exists; "匹配" runs single match; a detail panel shows dimensions, matched/missing skills, reasons, gaps; "批量匹配" runs bounded batch and refreshes badges.

- [ ] **Step 1: Write failing component tests** (network mocked) for badge render, single match, detail panel, batch action, and error fallback.
- [ ] **Step 2: Run focused Vitest and confirm failure.**
- [ ] **Step 3: Implement `matching.ts` client + JobPool badge/panel/batch**; text-only rendering, no dangerouslySetInnerHTML, bearer via existing axios.
- [ ] **Step 4: Run focused tests, all frontend tests, and production build.**
- [ ] **Step 5: Commit `feat(frontend): add job match badges and detail`.**

### Task 5: Documentation and integrated acceptance

**Files:**
- Modify: `README.md`
- Create: `backend/tests/test_matching_contract.py` if a deterministic contract is needed

**Interfaces:**
- README documents M4 matching (rules dimensions, optional LLM with fallback, batch bound, privacy of untrusted text).
- Deterministic contract test asserts the acceptance scenarios end-to-end at the service level (overlap strong / disjoint weak / idempotent re-match / cross-user 404).

- [ ] **Step 1: Write contract test(s) and confirm they encode the acceptance criteria.**
- [ ] **Step 2: Update README with an M4 section (no secrets, no CAPTCHA, LLM fallback).**
- [ ] **Step 3: Run full backend, full frontend, production build, `docker compose config -q`, `git diff --check`.**
- [ ] **Step 4: Commit `docs(matching): document M4 matching and reports`.**
