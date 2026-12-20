# M3 Crawler Framework and Boss Adapter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a per-user, resumable crawler subsystem with a Boss adapter, browser-session boundary, job/task APIs, and a minimal job-pool UI.

**Architecture:** FastAPI routes create and control DB-backed crawl tasks. A separate worker process claims tasks with a lease and commits each page's jobs, checkpoint, counters, and event atomically. A browser provider owns per-user headed Chromium contexts; site adapters normalize page data without touching the database. The frontend consumes bearer-authenticated fetch-SSE with polling fallback.

**Tech Stack:** FastAPI, SQLModel/SQLAlchemy, SQLite, Playwright, Python 3.11, React + TypeScript + Vite, Vitest, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-19-jobpilot-m3-crawler-design.md`

## Global Constraints

- All `SiteSession`, `CrawlTask`, `Job`, and `JobPreference` rows carry `user_id` and are isolated by it.
- Browser sessions use headed Chromium under Xvfb; no headless site crawling, UA spoofing, CAPTCHA bypass, cookie responses, or cross-user profiles.
- API and worker cooperate through the database task table; no Redis is introduced.
- The worker commits page upserts, checkpoint, counters, and event in one transaction and uses a claim/lease to prevent duplicate active work.
- External page text is untrusted data and is never interpreted as instructions or copied into error messages.
- SSE uses bearer-authenticated fetch streaming or an opaque one-time stream token; JWTs never appear in URLs.
- Raw HTML and cookie values are never persisted, logged, or returned.

## Review Focus

- A user must never read or mutate another user's session, task, event, or job, including by guessed IDs — test each route with two users.
- A crash between pages must not leave a checkpoint ahead of committed jobs — test the page transaction and lease recovery.
- A huge or malformed external page must not create unbounded stored/logged data — test bounded fields, safe errors, and raw HTML exclusion.
- Pause/cancel must stop at a page boundary and resume from the last committed checkpoint — test state transitions and no fourth page read.
- SSE reconnect must replay only events after `Last-Event-ID` and must reject unauthenticated access — test sequence filtering and bearer fetch path.

---

### Task 1: Crawler domain types and database models

**Files:**
- Create: `backend/app/crawler/__init__.py`
- Create: `backend/app/crawler/types.py`
- Modify: `backend/app/models.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_crawler_models.py`

**Interfaces:**
- Produces dataclasses/enums for `SiteId`, `CrawlParams`, `JobCard`, `JobDetail`, `JobRecord`, `SearchPage`, `Checkpoint`, `LoginState`, and `LoginFlow`.
- Produces SQLModel tables `SiteSession`, `JobPreference`, `Job`, `CrawlTask`, and `CrawlTaskEvent`, including user scoped uniqueness and JSON columns.

- [ ] **Step 1: Write failing model/type tests** for JSON defaults, user scoped uniqueness, task statuses, and canonical Job fields (`external_id`, `salary_text`, numeric salary, normalized experience/degree, tags, `dedupe_hash`).
- [ ] **Step 2: Run `backend/.venv/Scripts/python -m pytest tests/test_crawler_models.py -q` and confirm failure.**
- [ ] **Step 3: Implement the dataclasses/enums and SQLModel tables** with safe defaults, indexes, and constraints; import models from `main.py` so startup creates the tables.
- [ ] **Step 4: Run the focused tests and the existing backend suite.**
- [ ] **Step 5: Commit `feat(crawler): add crawler domain models`.**

### Task 2: Adapter protocol and Boss page normalization

**Files:**
- Create: `backend/app/crawler/adapters/__init__.py`
- Create: `backend/app/crawler/adapters/base.py`
- Create: `backend/app/crawler/adapters/boss.py`
- Create: `backend/tests/test_boss_adapter.py`

**Interfaces:**
- `SiteAdapter` exposes `site_id`, `display_name`, `check_login(ctx)`, `begin_login(ctx)`, `search(ctx, params, checkpoint)`, `fetch_detail(ctx, card)`, and `normalize(card, detail)`.
- `BossZhipinAdapter` parses deterministic local HTML through an injected page/context facade; it never writes the database.

- [ ] **Step 1: Write failing tests** for list cards, detail fields, URL/external ID extraction, salary/experience/degree normalization, missing selectors, untrusted text, and next-page checkpoint.
- [ ] **Step 2: Run the focused adapter tests and confirm failure.**
- [ ] **Step 3: Implement the protocol and Boss parser** with bounded field lengths, fixed safe adapter errors, and no HTML in exceptions.
- [ ] **Step 4: Run focused adapter tests and backend regression tests.**
- [ ] **Step 5: Commit `feat(crawler): add site adapter protocol and boss parser`.**

### Task 3: Headed browser session provider and compose services

**Files:**
- Create: `backend/app/crawler/browser.py`
- Create: `backend/app/crawler/browser_api.py`
- Create: `backend/app/worker.py`
- Create: `browser/Dockerfile`
- Create: `browser/start.sh`
- Modify: `docker-compose.yml`
- Modify: `Dockerfile.api`
- Modify: `backend/requirements.txt`
- Test: `backend/tests/test_browser_provider.py`

**Interfaces:**
- `BrowserSessionProvider.begin_login(user_id, site)`, `get_login_flow(user_id, flow_id)`, `get_context(user_id, site, storage_ref)`, and `close(user_id, site)`.
- Browser state is stored under a user/site profile path or encrypted opaque reference, never returned as cookie text.
- Worker entry point is `python -m app.worker`; it can run without a real browser in tests.

- [ ] **Step 1: Write failing provider tests** for per-user profile isolation, login flow states, missing session, and safe error output.
- [ ] **Step 2: Run focused browser tests and confirm failure.**
- [ ] **Step 3: Implement the provider boundary and a compose browser image** using headed Chromium + Xvfb; keep production browser access behind the provider interface.
- [ ] **Step 4: Run focused tests, `docker compose config -q`, and an API image build.**
- [ ] **Step 5: Commit `feat(crawler): add headed browser session service`.**

### Task 4: DB-backed worker, leases, checkpoints, and deduplication

**Files:**
- Create: `backend/app/crawler/engine.py`
- Create: `backend/app/crawler/repository.py`
- Modify: `backend/app/worker.py`
- Test: `backend/tests/test_crawler_engine.py`

**Interfaces:**
- `CrawlEngine.run_once(task_id, worker_id)`, `claim_next_task(worker_id)`, `pause_task`, `resume_task`, and `cancel_task`.
- Repository functions atomically upsert normalized Jobs, advance checkpoints, append sequenced events, and release/renew leases.

- [ ] **Step 1: Write failing tests** for claim exclusivity, active task uniqueness, page transaction, duplicate upsert, pause/cancel page boundary, resume checkpoint, stale lease recovery, and adapter failure safety.
- [ ] **Step 2: Run focused engine tests and confirm failure.**
- [ ] **Step 3: Implement repository transactions and engine loop** with bounded detail work, fixed error codes, and no raw page persistence.
- [ ] **Step 4: Run focused engine tests and full backend tests.**
- [ ] **Step 5: Commit `feat(crawler): add resumable crawl worker`.**

### Task 5: Authenticated crawler/session/job APIs and SSE

**Files:**
- Create: `backend/app/routers/crawler.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_crawler_api.py`

**Interfaces:**
- Routes: `/api/site-sessions`, `/api/preferences`, `/api/crawl-tasks`, `/api/crawl-tasks/{id}/pause|resume|cancel`, `/api/crawl-tasks/{id}/events`, `/api/jobs`, and `/api/jobs/{id}`.
- Every route uses existing bearer auth and returns safe fixed errors; SSE uses `Last-Event-ID` and event IDs.

- [ ] **Step 1: Write failing API tests** for auth, two-user isolation, ready-session validation, preference round-trip, task lifecycle, job filters, SSE replay, and absent resources.
- [ ] **Step 2: Run focused API tests and confirm failure.**
- [ ] **Step 3: Implement route schemas and handlers** that call repository/engine/provider services and never expose credentials or raw HTML.
- [ ] **Step 4: Run focused API tests and full backend tests.**
- [ ] **Step 5: Commit `feat(crawler): expose task and job APIs`.**

### Task 6: Minimal job-pool frontend

**Files:**
- Create: `frontend/src/api/crawler.ts`
- Create: `frontend/src/pages/JobPool.tsx`
- Create: `frontend/src/pages/JobPool.test.tsx`
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/types/*` as needed

**Interfaces:**
- API client methods for sessions, preferences, task creation/control, event streaming, and paginated jobs.
- `JobPool` renders session status, search form, task progress, pause/resume/cancel actions, safe errors, and job cards without raw HTML or credentials.

- [ ] **Step 1: Write failing component tests** for job list, create task, pause/resume, completion event, and polling fallback.
- [ ] **Step 2: Run focused Vitest tests and confirm failure.**
- [ ] **Step 3: Implement the page and route navigation** using existing auth/API patterns and bearer fetch-SSE.
- [ ] **Step 4: Run focused tests, all frontend tests, and production build.**
- [ ] **Step 5: Commit `feat(frontend): add crawler job pool`.**

### Task 7: Deployment wiring, documentation, and integrated acceptance

**Files:**
- Modify: `docker-compose.yml`
- Modify: `README.md`
- Create: `backend/tests/test_crawler_smoke_contract.py` if a deterministic contract is needed
- Create: `.superpowers/sdd/.../progress.md`

**Interfaces:**
- Compose starts `web`, `api`, `worker`, and headed `browser` services with shared data/profile volumes and health checks.
- README documents login-in-the-loop, session privacy, rate limits, pause/resume, supported Boss fields, and no CAPTCHA bypass.

- [ ] **Step 1: Write or update deterministic deployment contract checks.**
- [ ] **Step 2: Run `docker compose config -q` and build the affected images.**
- [ ] **Step 3: Run full backend tests, full frontend tests, frontend build, and the existing credential-free smoke.**
- [ ] **Step 4: Review `git diff --check`, verify no `.env`/runtime data is tracked, and commit `docs(crawler): document M3 deployment and safety`.**

## Final verification

Run from the M3 worktree:

```powershell
backend\.venv\Scripts\python -m pytest backend/tests -q
cd frontend; npm exec vitest run; npm run build
cd ..; docker compose config -q; docker compose build api worker browser
```

Run the existing smoke against temporary alternate ports and clean all temporary `.env`, `data`, containers, and networks afterward. Do not contact a real recruitment site during automated verification.
