# M7 Final-Review Fix Wave Report (C1 / I1 / MINOR)

Worktree: `E:\ai_project\something\.worktrees\jobpilot-m7` · Branch: `m7-extra-sites`
Base HEAD before fixes: `6be6614`.

## Status: COMPLETE — all findings fixed with TDD

## C1 (CRITICAL) — site-aware browser-service login readiness

Root cause: `browser_api._default_login_checker` only looked for Boss markers and
treated any URL containing `/web/user` or `/login` as logged out, so Liepin
(`.user-info .user-name` / `.user-name` / `.header-user-info`) and Shixiseng
(same markers) sessions could never reach READY (create-task 409) and could be
misjudged.

Fix:
- `crawler/sites.py`: `SiteMeta` now carries `auth_markers: tuple[str, ...]` and
  `login_path: str`, populated per site and kept in sync with each adapter's
  `_AUTH_MARKERS`:
  - boss: `(".user-nav .nav-figure", ".user-nav .figure", ".user-info")`,
    `login_path="/web/user"`
  - liepin: `(".user-info .user-name", ".user-name", ".header-user-info")`,
    `login_path="/login"`
  - shixiseng: same markers, `login_path="/user/login"`
- `crawler/browser_api.py`: `_default_login_checker(context, site)` now reads the
  registry metadata for the selected site, returns NEEDS_LOGIN while the URL is
  still on that site's `login_path`, returns READY only on a positive per-site
  marker, and lets a read failure propagate (fixed ERROR state via the provider)
  instead of silently reporting logged-out. The Boss-only `_AUTH_MARKERS` was
  removed.
- `crawler/browser.py`: the provider's `login_checker` signature is now
  `(context, site)`; `get_login_flow` passes `flow.site`, and a checker exception
  now yields `LoginState.ERROR` ("fixed error") rather than NEEDS_LOGIN.
- `browser_api` `begin_login` and `open_context` now validate `site` against
  `SITE_REGISTRY` membership (not just the `_SITE` shape regex) and return a
  fixed `400 {"detail": "Invalid site."}` for unknown sites.

Tests (no network; fake launcher/pages):
- `backend/tests/test_browser_login_sites.py` (new): boss/liepin/shixiseng each
  poll to READY on *their own* marker; logged-out-after-load stays NEEDS_LOGIN
  for every site; a Boss-only marker on a Liepin flow stays NEEDS_LOGIN; a read
  failure reports `LoginState.ERROR`.
- `backend/tests/test_sites_registry.py`: registry exposes `auth_markers` +
  `login_path`; markers match each adapter's `_AUTH_MARKERS`; login endpoints
  reject unknown sites with a fixed 400.
- `backend/tests/test_browser_provider.py`: updated injected checkers to the
  `(context, site)` signature.

## I1 (IMPORTANT) — selected crawl site flows to the job list query (+ task panel)

- `frontend/src/pages/JobPool.tsx`:
  - `handleSelectSite` now, on site change, sets the manual `岗位站点` filter to
    the chosen site and reloads `/jobs` scoped to it
    (`loadJobs(0, { site: nextSite })`, with `loadJobs` gaining an override so the
    reload never reads a stale filter). The manual filter remains usable.
  - Switching site aborts any live stream, clears the current task, and (on
    initial load) the task panel only adopts a task belonging to the selected
    (default `DEFAULT_SITE`) site, so pause/cancel can no longer act on another
    site's task.
- `frontend/src/pages/JobPool.test.tsx`: new tests assert (a) the initial `/jobs`
  load is unscoped (default behavior, empty filter), switching to 猎聘 re-queries
  `/jobs` with `site=liepin` and mirrors the filter select, and (b) switching
  site clears a previous site's task panel.

## MINOR (promoted) — daily/hourly salary units

- `backend/app/crawler/adapters/leipin.py` and `.../shixiseng.py` `_salary`: detect
  the pay period — `/天`/`/日` -> `day`, `/时` -> `hour`, `/年`/`每年`/`年薪` ->
  `year`, otherwise `month`. Numbers are reported as parsed (only the K/万
  currency multiplier is applied); no cross-period scaling. Tests in both adapter
  suites cover day/day/hour/year/month and `15薪`.
- `backend/app/matching/rules.py` `_score_salary`: only compares when
  `job.salary_unit == "month"` (preference salary is monthly); any other/unknown
  unit returns a neutral (`score=None`) dimension with a short detail, so daily/
  hourly/yearly postings are not scored as near-zero. Tests: non-monthly units ->
  neutral; monthly -> compared; unknown unit -> neutral.

## Additional coverage

- Per-site host coverage test: each `SiteMeta.login_url` host is in its
  `allowed_hosts`, and both `www.` + bare variants are present for every site.

## Verification

Backend venv: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe`
(run from the worktree `backend/` directory; the repo-root venv is shared).

- Focused backend
  (`sites_registry, sites_contract, boss/leipin/shixiseng adapters,
  browser_provider, browser_rpc, crawler_api, crawler_engine, matching_rules`):
  **191 passed**.
- Full backend: `python -m pytest tests -q` — **520 passed** (123s).
- Frontend focused: `npm run test -- src/pages/JobPool.test.tsx` — **25 passed**.
- Frontend full: `npm run test` — **59 passed (9 files)**.
- Frontend build: `npm run build` (`tsc --noEmit && vite build`) — **built
  successfully** (`dist/assets/index-DDWFfsw4.js`, 309.39 kB; CSS 16.78 kB).
- `git diff --check` — **clean** (exit 0).

## Concerns / notes

- No `pnpm` binary is installed in this environment; frontend tests/build were run
  with the repo's Node v24.13.0 + npm 11.16.0 against the existing `node_modules`
  (equivalent scripts to the pnpm ones; `pnpm-lock.yaml` absent by design).
- The backend venv lives at the repo root (`E:\ai_project\something\jobpilot\
  backend\.venv`), not inside the worktree; it was used from the worktree backend
  directory so the worktree `app/` and `tests/` are exercised.
- `_default_login_checker` now propagates unexpected page-read exceptions; the
  provider converts these to `LoginState.ERROR` so the poll endpoint returns the
  fixed "Browser session could not be checked safely." message (never logged-out
  and never leaking page content).
