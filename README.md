# JobPilot

Self-hostable job-seeking workbench: crawl job posts, match them against your
resume, tailor materials, and track applications.

This repository is built milestone by milestone. **P1 — Foundation + Resume
Studio** ships: register/login, per-user LLM config, a structured resume editor
with live preview, two templates, and PDF/DOCX/MD/JSON export.

## Quickstart (Docker Compose)

```bash
# 1. Create your environment file and set a real SERVER_SECRET.
cp .env.example .env
#    e.g. python -c "import secrets; print(secrets.token_urlsafe(48))"

# 2. Build and start the web + api services.
docker compose up -d --build

# 3. Open the app, then register the first account (it becomes the admin).
#    → http://localhost:8080
```

After registering, open **Settings → LLM**, enter your `LLM_BASE_URL` /
`LLM_API_KEY` / `LLM_MODEL` and save. The key is stored masked and a self-check
verifies the endpoint.

To follow startup / health status:

```bash
docker compose ps
docker compose logs -f api
```

### What runs

| Service | Image | Host port | Purpose |
| -------- | ----- | --------- | ------- |
| `web`    | `Dockerfile.web` (nginx) | `8080` | Serves the built SPA and reverse-proxies `/api` → `api:8000` |
| `api`    | `Dockerfile.api` (uvicorn) | `8000` | FastAPI app with headless Chromium for PDF export |

Runtime data (the SQLite database and, when `SERVER_SECRET` is unset, the
auto-generated `.server_secret`) is persisted to `./data` on the host via the
`./data:/app/data` bind mount, so rebuilding the containers never loses data.

The `api` container runs as a non-root user (`uid 10001`) and `web` as the
unprivileged nginx user. On a Linux host, make the bind-mounted data directory
writable by that uid once (`sudo chown -R 10001:10001 data`) so SQLite can
create its database.

The `api` container reports healthy once `GET /api/health` returns `ok`; `web`
starts only after that.

### Optional: Postgres

A Postgres 16 service is defined in `docker-compose.yml` behind the `postgres`
profile, but it is **not** started by default (the backend defaults to SQLite):

```bash
docker compose --profile postgres up -d
```

Using it requires adding a Postgres driver to `backend/requirements.txt`
(`psycopg[binary]`) and setting `DATABASE_URL` accordingly — see the comments in
`docker-compose.yml` and `.env.example`.

## Smoke test

`scripts/smoke.sh` drives the running stack end-to-end: it registers a fresh
user, creates a resume (with a known Chinese name, `朱文宇`), checks
`/api/health`, and downloads the JSON, DOCX, Markdown and PDF exports, asserting
each response `Content-Type`. The PDF is additionally text-extracted (via
`pdftotext` in the api container or a `pypdf` fallback) to assert the Chinese
name is really present — catching missing CJK fonts. It needs only `bash`,
`curl` and `sed` (no `jq`).

```bash
bash scripts/smoke.sh                          # against http://localhost:8080
BASE_URL=http://localhost:8000 bash scripts/smoke.sh   # against the api directly
```

## Local development (without Docker)

Backend (Python 3.11):

```bash
cd backend
.venv/Scripts/python -m uvicorn app.main:app --reload --port 8000
```

Frontend (Node 20+):

```bash
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api to :8000
```

Set `SERVER_SECRET` (and optionally `DATABASE_URL`) in your shell or a `backend/.env`.
For PDF export locally, install Chromium once: `python -m playwright install chromium`.

## Project layout

```
backend/            FastAPI app, migrations, tests (app/, migrations/, tests/)
frontend/           React + Vite SPA (src/)
scripts/smoke.sh    End-to-end smoke test
Dockerfile.api      API image (uvicorn + Playwright Chromium)
Dockerfile.web      Web image (Vite build → nginx)
docker-compose.yml  web + api (+ optional postgres profile)
.env.example        Environment template (copy to .env)
```
