# M6 Task 5 Report — Documentation and integrated acceptance

## Delivered

- Added `backend/tests/test_applications_contract.py`, a deterministic, no-network,
  HTTP-level contract suite pinning the M6 acceptance criteria (9 tests, all green):
  - (a) **prepare assist** creates the missing `tailored_resume` + `greeting`
    materials, moves the application to `preparing` with exactly one contiguous
    timeline event, returns `{application, job_url, materials}`, and makes **no
    external site call** — `httpx.AsyncClient` is patched to raise, and the
    prepare service/router are asserted not to import the crawler/browser stack.
    A second prepare reuses the same materials/application (idempotent).
  - (b) **status moves** append exactly one contiguous event per move and stamp
    `applied_at` **only on the first** entry into `applied` (never overwritten on
    re-entry); an unknown status and the blocked `archived → applied` move are
    fixed **422**s.
  - (c) **one application per `(user, job)`**: re-creating returns the same id and
    leaves exactly one DB row; preparing the same job also adds no row.
  - (d) **cross-user create/get/update/delete** is always a fixed 404 with the
    documented detail string; the owner's row is untouched.
  - (e) `ApplicationOut` is an explicit **allow-list**: exact key set, compact job
    summary, optional match score, event shape; no raw/`jd`/salary data, LLM keys,
    or credentials appear.
  - (f) `DELETE` returns **204** (empty body) then **404** on repeat and removes
    the timeline events.
  - (g) **no auto-submit endpoint exists** (every OpenAPI path is checked against
    `submit|auto-apply|autofill|captcha|bypass`; the application surface is exactly
    the record/prepare/CRUD routes) and `job_url` is returned for explicit user
    action. No `submitted_at` field/state is exposed.
- Updated `README.md` with a new **M6 Applications and kanban** section: statuses
  and workflow, semi-automatic prepare (generates materials + returns the job link;
  the user submits themself), an explicit **NO automatic submission / NO
  anti-bot/CAPTCHA bypass** statement, user-scoped idempotent applications,
  cross-user 404, the kanban board + open link, and the endpoint list. Also added an
  M6 milestone line to the intro.

## TDD

- Wrote the contract test first and ran it against the existing M6 implementation:
  initially 8 passed / 1 failed, where the failure was only the route-enumeration
  approach (this FastAPI version wraps included routers in `_IncludedRouter`, so
  `app.routes` does not flatten paths). Switched to `client.app.openapi()["paths"]`
  for route discovery; the suite then passed **9/9**. No backend/frontend logic was
  changed — only the new test and README (as instructed).

## Verification

- Backend venv: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe`.
- Focused: `python -m pytest tests/test_applications_contract.py -q` — **9 passed**.
- Full backend: `python -m pytest -q` — **429 passed**.
- Frontend (npm, Node v24.13.0, existing `node_modules`): `npm run test` —
  **50 passed (9 files)**; `npm run build` (`tsc --noEmit && vite build`) —
  **built successfully** (`dist/assets/index-BdC09qqa.js`, 307.70 kB).
- `docker compose config -q` — **exit 0** with a temporary local `.env` copied from
  `.env.example`; the temporary file was removed afterward.
- `git diff --check` — **clean** (exit 0).

## Commit

`docs(applications): document M6 apply workflow and safety`

## Concerns

- `docker compose config -q` requires a `.env` because `docker-compose.yml` uses
  `env_file: .env`; validation therefore uses a temporary `.env` copied from
  `.env.example` and removed immediately. This is a pre-existing repo requirement,
  not a Task 5 change.
- No `pnpm` is installed in this environment; frontend tests/build were run with the
  repo's npm and existing `node_modules` (equivalent scripts to the pnpm ones).
- The prepare assist can still make one *optional* outbound call — the per-user LLM
  request when `use_llm=true` and a usable config exists. That is the M5 LLM path,
  not a recruitment-site/browser call, and it is mocked/avoided in these tests
  (`use_llm` defaults to false and `httpx.AsyncClient` is patched to raise).
