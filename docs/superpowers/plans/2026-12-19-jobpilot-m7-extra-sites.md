# M7 Liepin and Shixiseng Adapters Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 猎聘 (Liepin) and 实习僧 (Shixiseng) as first-class crawl sites by extending the site enum/registry, implementing two `SiteAdapter`s with fixture-based tests, registering them in the worker, extending the browser host allowlist, and letting the job pool choose a site.

**Architecture:** A `crawler/sites.py` registry is the single source of truth for site ids, display names, login URLs, and allowed hosts. Each adapter parses local page HTML into canonical records and never touches the DB. The worker builds the adapter map from the registry; the browser service derives its navigation allowlist from the same registry. The job-pool UI lists supported sites generically.

**Tech Stack:** FastAPI, SQLModel/SQLAlchemy, Python 3.11, Playwright facade (faked in tests), React + TypeScript + Vite, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-19-jobpilot-m7-extra-sites-design.md`

## Global Constraints

- No CAPTCHA bypass, no anti-bot circumvention, no headless site crawling, no cookie/storage/raw HTML in responses or logs.
- Adapter tests use bundled local fixtures only; no real recruitment-site network.
- Canonical URL strips userinfo/query/fragment; raw is structured allowlisted; text bounded.
- User isolation unchanged (Jobs/SiteSessions scoped by user_id).
- Reuse the existing `BrowserContext`/`SiteAdapter` protocol; no DB access inside adapters.

## Review Focus

- Adding liepin/shixiseng to SiteId makes create-task/session/login accept them; unknown site -> fixed 400.
- Registry keys == SiteId values; registry is the single source for adapter map and browser allowlist.
- Each adapter normalizes fixture pages into canonical JobRecord (salary/exp/degree/tags/canonical url) and passes protocol checks; check_login never READY from URL alone.
- Browser goto allows only registry hosts and rejects others with 400; no raw/cookie leak.
- Job-pool site switch sends the chosen site and shows per-site session status.

---

### Task 1: Site registry, SiteId extension, host allowlist, engine wiring

**Files:**
- Modify: `backend/app/crawler/types.py` (add LEIPIN/SHIXISENG to SiteId)
- Create: `backend/app/crawler/sites.py`
- Modify: `backend/app/worker.py` (adapter map from registry)
- Modify: `backend/app/crawler/browser_api.py` (goto allowlist from registry)
- Test: `backend/tests/test_sites_registry.py`

**Interfaces:**
- `SITE_REGISTRY: dict[str, SiteMeta]` with display_name/login_url/allowed_hosts.
- `allowed_hosts()` helper returning the union.
- SiteId has three members; registry keys match SiteId values.

- [ ] **Step 1: Write failing tests** for SiteId members, registry keys==SiteId values, allowed_hosts union, worker adapter map keys==registry keys, and browser goto allow/reject via registry hosts (use fakes; no network).
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement SiteId extension, sites.py, worker wiring, browser allowlist.**
- [ ] **Step 4: Run focused + full backend.**
- [ ] **Step 5: Commit `feat(crawler): add site registry for multiple sites`.**

### Task 2: Liepin adapter with fixtures

**Files:**
- Create: `backend/app/crawler/adapters/leipin.py`
- Create: `backend/tests/fixtures/leipin_search.html`, `leipin_detail.html` (local fixtures)
- Test: `backend/tests/test_leipin_adapter.py`

**Interfaces:**
- `LeipinAdapter` implementing SiteAdapter; `site_id="liepin"`.

- [ ] **Step 1: Write failing tests** using a fake BrowserContext over the fixtures (or inline HTML): search parses cards (external_id/url/title/company/city/salary), detail parses exp/degree/jd/tags, normalize yields canonical JobRecord (salary_min/max/unit, exp_level, degree_level, tags, canonical url no query/userinfo), bounded text; MAX_CARDS_PER_PAGE respected; check_login never READY from URL alone; safe fixed errors; protocol isinstance.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement `LeipinAdapter`.**
- [ ] **Step 4: Run focused + full backend.**
- [ ] **Step 5: Commit `feat(crawler): add Liepin adapter`.**

### Task 3: Shixiseng adapter with fixtures

**Files:**
- Create: `backend/app/crawler/adapters/shixiseng.py`
- Create: `backend/tests/fixtures/shixiseng_search.html`, `shixiseng_detail.html`
- Test: `backend/tests/test_shixiseng_adapter.py`

**Interfaces:**
- `ShixisengAdapter` implementing SiteAdapter; `site_id="shixiseng"`.

- [ ] **Step 1: Write failing tests** analogous to Task 2 (fixtures, canonical normalization, bounds, check_login, safe errors, protocol).
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement `ShixisengAdapter`.**
- [ ] **Step 4: Run focused + full backend.**
- [ ] **Step 5: Commit `feat(crawler): add Shixiseng adapter`.**

### Task 4: Job-pool multi-site selection UI

**Files:**
- Modify: `frontend/src/pages/JobPool.tsx`
- Modify: `frontend/src/pages/JobPool.test.tsx`
- Maybe modify: `frontend/src/api/crawler.ts` (site list helper)

**Interfaces:**
- Site selector lists boss/liepin/shixiseng; switching updates session status query and task creation site; generic fields only.

- [ ] **Step 1: Write failing component tests** (network mocked): default site boss; switching to liepin/shixiseng sends site in session + create-task calls and shows that site's status; error fallback safe.
- [ ] **Step 2: Run focused Vitest and confirm failure.**
- [ ] **Step 3: Implement multi-site selection.**
- [ ] **Step 4: Run focused, all frontend, production build.**
- [ ] **Step 5: Commit `feat(frontend): add multi-site crawl selection`.**

### Task 5: Documentation and integrated acceptance

**Files:**
- Modify: `README.md`
- Create: `backend/tests/test_sites_contract.py` if a deterministic contract is needed

**Interfaces:**
- README documents M7 supported sites, per-site login-in-the-loop, and the same no-bypass/no-headless guarantees.
- Contract asserts SiteId/registry alignment, per-site adapter presence, browser allowlist, unknown-site 400.

- [ ] **Step 1: Write contract test(s) encoding acceptance.**
- [ ] **Step 2: Update README M7 section.**
- [ ] **Step 3: Run full backend, full frontend, build, `docker compose config -q`, `git diff --check`.**
- [ ] **Step 4: Commit `docs(crawler): document M7 additional sites`.**
