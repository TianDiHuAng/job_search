# Release Checklist — JobPilot 0.9.0

Release verification for the 0.9.0 UX release. Run every command below
from the repository root unless a step says otherwise. A release is only ready when
every required row is **PASS**; the image-build row is advisory and may be
**ENVIRONMENT-BLOCKED** on restricted networks (see limitations).

- Version: `0.9.0` (see `VERSION`)
- Verified: 2026-12-22
- Platform: Windows (Docker Desktop), Python 3.11.7, Node 24.13.0 / npm 11.16.0,
  Docker 29.9.2, Docker Compose v5.6.1

## Verification matrix

| # | Check | Command | Expected | Result (2026-12-22) |
| - | ----- | ------- | -------- | ------------------- |
| 1 | Backend tests (full) | `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest backend/tests -q` | all pass | **PASS** — `544 passed in 115.80s` |
| 2 | Frontend tests (full) | `cd frontend && npm ci && npm test` | all pass | **PASS** — 17 files / 111 tests passed (`vitest run`) |
| 3 | Frontend production build | `cd frontend && npm run build` | tsc + vite build succeed | **PASS** — `tsc --noEmit && vite build`, `dist/` emitted (2354 modules) |
| 4 | Compose file validity | `cp .env.example .env && docker compose config -q; rm -f .env` | exit 0 | **PASS** — exit 0, temp `.env` removed |
| 5 | Whitespace / conflict markers | `git diff --check` | exit 0, no output | **PASS** — exit 0 |
| 6 | Image build (advisory) | `cp .env.example .env && docker compose build api worker browser; rm -f .env` | images build | **ENVIRONMENT-BLOCKED** — see below |

### Notes on each run

1. **Backend**: 544 tests pass. Equivalent invocation from the `backend/`
   directory is `pytest tests -q` (config in `backend/pytest.ini` sets
   `pythonpath = .` and `testpaths = tests`). The suite is fully offline; the
   M8 acceptance test `tests/test_e2e_offline.py` runs the whole
   register→resume→match→materials→application pipeline in-process with a fake LLM.

2. **Frontend tests**: `npm ci` installs from `frontend/package-lock.json`
   (repo uses **npm**, not pnpm — do **not** add a `pnpm-lock.yaml`). 111 tests
   across 17 files pass. `npm ci` may print an allow-scripts warning about
   `esbuild`; the platform binary is still present and the build works.

3. **Frontend build**: Produces `frontend/dist/index.html`,
   `assets/index-*.css` (~89.6 kB) and `assets/index-*.js` (~379 kB), plus the
   locally bundled `@fontsource` woff/woff2 files.

4. **Compose config**: `docker compose config -q` validates
   `docker-compose.yml`. It needs a `.env` because services declare
   `env_file: .env`; copy `.env.example` to a temporary `.env`, run the check,
   then delete it. Do not commit `.env`.

5. **Whitespace**: `git diff --check` reports no trailing whitespace or
   leftover conflict markers.

6. **Image build (environment-blocked)**: `docker compose build api worker browser`
   successfully resolved/pulled the base image (`python:3.11-slim`) and upgraded
   `pip`, then failed at the dependency-install layer:

   ```
   [api 4/8] RUN pip install --upgrade pip && pip install -r /app/requirements.txt
   ERROR: Could not find a version that satisfies the requirement fastapi (from versions: none)
   ERROR: No matching distribution found for fastapi
   target api: failed to solve: process "...pip install -r /app/requirements.txt" did not complete successfully: exit code: 1
   ```

   The `browser` build was cancelled once `api`/`worker` failed. This is a
   **network/CDN limitation of the verification environment**, not a defect in the
   repo: the base image resolved, but the PyPI package index was unreachable for
   dependency resolution. Re-run the build in a network-open CI/host (PyPI +
   Playwright/Chromium CDN + Debian apt reachable) before publishing images.

## Known environment limitations

- **Image build requires reachable base images and CDNs.** The API/worker images
  `pip install -r backend/requirements.txt`; the browser image additionally runs
  `apt-get install` (Xvfb, x11vnc, fonts) and
  `python -m playwright install --with-deps chromium`. In a restricted network the
  build fails at `pip install` (e.g. `Could not find a version that satisfies the
  requirement fastapi (from versions: none)`). Build in an environment with
  network/CDN access, or pre-pull base images and use a package mirror.
- **Playwright browser install.** Local PDF export and the browser service need
  Chromium. Install once in local dev with
  `python -m playwright install chromium`; the images install it with
  `--with-deps`. This requires the Playwright/Chromium CDN.
- **SQLite default / Postgres optional.** SQLite needs no extra service. The
  Postgres profile is not started by default and requires adding
  `psycopg[binary]` to `backend/requirements.txt` plus a `DATABASE_URL` change
  (`postgresql+psycopg://...`).
- **Live-site selectors are approximate.** Boss / Liepin / Shixiseng adapters are
  fixture-tested offline; real DOM changes may require selector tuning. Missing
  fields degrade safely to `null`; a broken selector surfaces a fixed adapter
  error rather than guessing.
- **VNC needs `BROWSER_VNC_PASSWORD`.** Without it the browser service starts no
  x11vnc (fail-closed) and manual site login is unavailable.
- **`BROWSER_WORKER_TOKEN` is required for the crawler.** It is shared by
  api / worker / browser for authenticated internal RPC; when
  `BROWSER_SERVICE_URL` is set, the worker and login fail fast if it is empty.
- **No CAPTCHA/anti-bot bypass, no auto-submit.** These guarantees are by design
  and unchanged in this release; login and submission remain human-in-the-loop.

## Repository hygiene reviewed

- `.dockerignore` excludes secrets and scratch so images do not ship them:
  `.git`, `.gitignore`, `.superpowers`, all `.env` variants except
  `.env.example`, `data`, `*.db`/`*.sqlite3`, Python caches/venvs
  (`**/__pycache__`, `**/*.pyc`, `**/.pytest_cache`, `**/.venv`), **all**
  `**/node_modules`, and `frontend/dist` / `frontend/.vite`. `backend/app` and
  `backend/tests` are intentionally **not** excluded (the API image copies
  `backend/` wholesale; excluding them would over-restrict the build context).
- `.gitignore` excludes `.env`, `data/`, `node_modules/`, `dist/`, `.vite/`,
  `.superpowers/`, and root scratch reports (`/*-report.md`, `/task-*.md`).
- `backend/requirements.txt` pins are coherent and no imported top-level package
  is missing: `bcrypt`, `cryptography`, `python-docx`, `fastapi`, `httpx`,
  `PyJWT`, `pdfplumber`, `playwright`, `pydantic-settings`, `sqlmodel`,
  `alembic`, `uvicorn` are all declared; `lxml` is declared (M7). No pin change
  was required for this task.

## Sign-off

- [x] Backend tests (544 passed)
- [x] Frontend tests (111 passed)
- [x] Frontend build
- [x] `docker compose config -q`
- [x] `git diff --check`
- [ ] Image build — **environment-blocked here**; block release until it is run
      successfully in a network-open environment.
