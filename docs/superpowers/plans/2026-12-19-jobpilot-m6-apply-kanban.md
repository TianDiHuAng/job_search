# M6 Semi-automatic Application and Kanban Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn matched jobs into tracked applications with a status timeline and a kanban board, and provide a semi-automatic "prepare application" assist that generates materials and opens the job page for the user to submit themself — never auto-submitting or bypassing anti-bot.

**Architecture:** `Application`/`ApplicationEvent` models store per-job applications and a contiguous status timeline. `applications/repository.py` owns user-scoped idempotent persistence and atomic status+event updates; `applications/service.py` prepares materials via the M5 engine and records the application. `routers/applications.py` exposes create/prepare/list/get/patch/delete. A React kanban page groups applications by status.

**Tech Stack:** FastAPI, SQLModel/SQLAlchemy, SQLite, Python 3.11, React + TypeScript + Vite, Vitest, Alembic.

**Spec:** `docs/superpowers/specs/2026-12-19-jobpilot-m6-apply-kanban-design.md`

## Global Constraints

- Every Application/ApplicationEvent row carries ownership via user_id; every route is user-scoped; cross-user returns 404. Test with two users.
- No automatic form submission, no anti-bot/CAPTCHA bypass, no credential handling; the job URL is only returned/opened by explicit user action.
- Status changes append exactly one contiguous timeline event; creation is idempotent per (user, job).
- Job/material text is untrusted; never rendered as HTML; bounded fields.
- Reuse M5 materials and M4 matching services; no new secret store.

## Review Focus

- Two users cannot create/read/update/delete each other's applications by guessed ids.
- One application per (user, job); recreate is idempotent (no duplicate rows).
- Status moves append one contiguous (1..N) event and set applied_at only on first applied; invalid status -> 422.
- Prepare assist creates missing tailored materials, sets preparing, returns job_url + materials, and makes NO network call to the recruitment site.
- Frontend renders board/cards as text (no XSS), moves status via PATCH, edits notes, opens link in new tab with rel=noopener, no auto-submit.

---

### Task 1: Application models, migration, and status rules

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/migrations/versions/<rev>_add_applications.py`
- Create: `backend/app/applications/__init__.py`
- Create: `backend/app/applications/status.py`
- Test: `backend/tests/test_applications_models.py`

**Interfaces:**
- Produces `Application` and `ApplicationEvent` SQLModel tables with spec columns/constraints.
- Produces `ALLOWED_STATUSES` and `can_transition(old,new)` and `next_status_effects(old,new)` helpers.

- [ ] **Step 1: Write failing tests** for model columns/unique(user,job)/event unique(application,sequence)/JSON-free defaults; can_transition valid/invalid; applied_at effect; user-scoped uniqueness.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement models + Alembic revision (symmetric downgrade) + status rules.**
- [ ] **Step 4: Run focused, migration parity, and full backend.**
- [ ] **Step 5: Commit `feat(applications): add application models and status rules`.**

### Task 2: Application repository and user-scoped APIs

**Files:**
- Create: `backend/app/applications/repository.py`
- Create: `backend/app/routers/applications.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_applications_api.py`

**Interfaces:**
- `ApplicationRepository` idempotent create_or_get, get/list/update_status/update_notes/delete (user-scoped; status change appends contiguous event atomically).
- Routes: `POST /api/applications`, `GET /api/applications`, `GET /api/applications/{id}`, `PATCH /api/applications/{id}`, `DELETE /api/applications/{id}`.

- [ ] **Step 1: Write failing API tests** for idempotent create (one row), status move + contiguous event + applied_at, invalid status 422, notes patch, list filter/pagination, cross-user 404, delete 204/404, auth 401, compact job summary + optional score, no raw/keys.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement repository + router + main wiring** (reuse get_current_user, MatchRepository for score, fixed errors, allow-list output).
- [ ] **Step 4: Run focused and full backend.**
- [ ] **Step 5: Commit `feat(applications): expose application APIs`.**

### Task 3: Semi-automatic prepare assist

**Files:**
- Create: `backend/app/applications/service.py`
- Modify: `backend/app/routers/applications.py`
- Test: `backend/tests/test_applications_prepare.py`

**Interfaces:**
- `prepare_application(session, user, job, resume, *, use_llm)` ensures greeting + tailored_resume materials exist, create/get Application, move to preparing with event, returns `{application, job_url, materials}`; performs no external network.

- [ ] **Step 1: Write failing tests** (materials LLM/network mocked) for: creates missing materials; sets preparing + event; returns job_url + both materials; no site network; idempotent re-prepare; cross-user 404; sync-route assertion.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement service + `POST /api/applications/prepare` (sync def), reusing materials engine with resume.data plain dict.**
- [ ] **Step 4: Run focused and full backend.**
- [ ] **Step 5: Commit `feat(applications): add semi-automatic prepare assist`.**

### Task 4: Kanban board UI

**Files:**
- Create: `frontend/src/api/applications.ts`
- Create: `frontend/src/pages/Applications.tsx`
- Create: `frontend/src/pages/Applications.test.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: an existing page for a nav link

**Interfaces:**
- Typed client for the endpoints; kanban columns per status; cards with job title/company/score, status move (PATCH), notes edit, "准备投递", "打开岗位" link (target _blank rel noopener).

- [ ] **Step 1: Write failing component tests** (network mocked) for board render, status move, notes edit, prepare action, open link, error fallback, XSS-as-text.
- [ ] **Step 2: Run focused Vitest and confirm failure.**
- [ ] **Step 3: Implement client + Applications page + route/nav.**
- [ ] **Step 4: Run focused, all frontend tests, production build.**
- [ ] **Step 5: Commit `feat(frontend): add applications kanban board`.**

### Task 5: Documentation and integrated acceptance

**Files:**
- Modify: `README.md`
- Create: `backend/tests/test_applications_contract.py` if a deterministic contract is needed

**Interfaces:**
- README documents M6 (kanban, statuses, semi-auto prepare, explicit no-submit/no-bypass).
- Deterministic contract asserts acceptance at API level.

- [ ] **Step 1: Write contract test(s) encoding acceptance (prepare no-network, status timeline, idempotent create, cross-user 404).**
- [ ] **Step 2: Update README with an M6 section (no auto-submit / no anti-bot bypass).**
- [ ] **Step 3: Run full backend, full frontend, build, `docker compose config -q`, `git diff --check`.**
- [ ] **Step 4: Commit `docs(applications): document M6 apply workflow and safety`.**
