# JobPilot

**JobPilot** is a self-hostable job-seeking workbench. It brings the whole
job-hunt loop into one private app: build and parse a resume, crawl job boards,
match postings against your resume, generate tailored materials, and track every
application on a kanban board — all on infrastructure you control.

It is a **human-in-the-loop, personal-scale tool**, not a bulk scraper or an
auto-apply bot:

- You log in to recruitment sites **yourself** in a headed browser.
- JobPilot never solves or bypasses CAPTCHAs / anti-bot controls.
- JobPilot never submits an application for you — it prepares materials and hands
  you the link.

Current release: **0.9.0** — a UX release that layers themes, a command palette,
keyboard shortcuts, a notification center, and mobile/accessibility polish on top
of the functional M1–M8 product.

## Milestones

JobPilot was built milestone by milestone. Every milestone ships as working
product: M8 turned the stack into a documented, releasable product, and the
**0.9.0 UX release** adds the interface and experience layer described below.

| Milestone | Name | What it adds |
| --------- | ---- | ------------ |
| **M1** | Foundation + Resume studio | Register/login, per-user LLM config, structured resume editor with live preview, two templates, PDF/DOCX/MD/JSON export. |
| **M2** | Resume parsing | Import an existing resume (PDF/DOCX/MD/TXT) and turn it into JSON-Resume data via your own LLM, with a preview-before-create flow. |
| **M3** | Crawler + Boss job pool | Saved site sessions with human-in-the-loop login over VNC, a separate DB-backed worker, a headed browser service, and a per-user Boss直聘 job pool. |
| **M4** | Matching | Deterministic rules scoring of each pooled job against a resume, with an explainable, user-scoped report and an optional LLM second opinion. |
| **M5** | Tailored materials | Deterministic tailored-resume, greeting (招呼语), and cover-note builders from a job + resume, with optional LLM generation and a safe fallback. |
| **M6** | Applications / kanban | Turn a pooled job into a tracked application on a kanban board, plus a semi-automatic *prepare* assist that prepares materials and returns the job link for you to submit. |
| **M7** | Liepin + Shixiseng | Extend the crawler and job pool beyond Boss直聘 to 猎聘 (Liepin) and 实习僧 (Shixiseng) behind the same adapter protocol and safety guarantees. |
| **M8** | Polish / release | `GET /api/version`, an offline end-to-end acceptance test, product documentation, and repository hygiene. |
| **0.9** | UX release | Themeable interface (6 themes), command palette + shortcuts, notification center, workspace overview, saved views, mobile tabs, and accessibility polish — see **界面与体验（0.9）** below. |

## Architecture

JobPilot runs as four services. Long-running browser work is deliberately **not**
done inside the API process.

```
                           ┌──────────────────────────────┐
   user browser (8080) ──▶ │  web      nginx + built SPA   │  reverse-proxies /api
                           └──────────────┬───────────────┘
                                          │
                           ┌──────────────▼───────────────┐
                           │  api      FastAPI (uvicorn)   │  auth, resumes, matching,
                           │           headless Chromium    │  materials, applications,
                           │           for PDF export       │  crawl orchestration
                           └───────┬───────────────┬───────┘
                                   │ shared DB     │ authenticated internal RPC
                         ┌─────────▼──────┐  ┌─────▼──────────────────────────┐
                         │ worker         │  │ browser (headed Chromium        │
                         │ DB-backed crawl│  │ under Xvfb; per-user/site       │
                         │ task loop      │  │ profiles; VNC for manual login) │
                         └────────────────┘  └────────────────────────────────┘
```

| Service | Image | Host port | Purpose |
| ------- | ----- | --------- | ------- |
| `web` | `Dockerfile.web` (nginx) | `8080` | Serves the built SPA and reverse-proxies `/api` → `api:8000`. |
| `api` | `Dockerfile.api` (uvicorn) | `8000` | FastAPI app; uses headless Chromium for PDF export and calls the `browser` service to drive crawler login. |
| `worker` | `Dockerfile.api` (`python -m app.worker`) | — | Claims crawl tasks from the DB and drives the browser service; no host port. |
| `browser` | `browser/Dockerfile` | `5900` (VNC, loopback only) | Headed Chromium under Xvfb with per-user/site profiles; authenticated internal RPC on `8765` (internal only). |

The worker and browser are separate because the API must stay responsive: browser
automation is slow, stateful, and must reuse the exact Chromium profile the user
logged in with.

## Quickstart (Docker Compose)

```bash
# 1. Create your environment file.
cp .env.example .env

# 2. Set SERVER_SECRET (REQUIRED for a real deployment) — signs JWTs and
#    one-off print tokens. Generate a strong random value:
#    python -c "import secrets; print(secrets.token_urlsafe(48))"
#
#    If you leave it empty, JobPilot generates a dev key at ./data/.server_secret
#    (mode 0600) and reuses it, printing a warning. Set it explicitly in prod.

# 3. REQUIRED when you use the crawler / browser: also set BROWSER_WORKER_TOKEN
#    to another random value. It is shared by api / worker / browser for
#    authenticated internal RPC; the worker and login fail fast when
#    BROWSER_SERVICE_URL is set but this token is empty.
#    python -c "import secrets; print(secrets.token_urlsafe(48))"

# 4. Optional but required for manual site login: set BROWSER_VNC_PASSWORD to
#    enable the VNC bridge (headed Chromium over Xvfb). Without it, no VNC is
#    started at all (fail-closed) and manual login is unavailable.

# 5. Build and start web, api, worker, and browser.
docker compose up -d --build

# 6. Open the app and register the first account (it becomes the admin).
#    → http://localhost:8080
```

After registering, open **Settings → LLM** and enter `LLM_BASE_URL` /
`LLM_API_KEY` / `LLM_MODEL`. The key is stored masked, and a self-check verifies
the endpoint. Per-user settings take precedence field-by-field over the instance
`LLM_*` environment defaults.

Follow startup / health:

```bash
docker compose ps
docker compose logs -f api
```

The `api` container is healthy once `GET /api/health` returns `ok`. The `browser`
service is healthy only after it can actually launch a headed Chromium probe under
Xvfb; `api` and `worker` wait for it, and `web` starts once `api` is healthy.

### Optional: Postgres

SQLite is the default and needs no extra service. A Postgres 16 service is defined
behind the `postgres` profile but is **not** started by default:

```bash
docker compose --profile postgres up -d
```

Using it requires adding a Postgres driver (`psycopg[binary]`) to
`backend/requirements.txt` and pointing `DATABASE_URL` at it — see the comments in
`docker-compose.yml` and `.env.example`.

## Feature walkthrough

### 界面与体验（0.9）

The 0.9.0 UX release adds an interface layer on top of the functional product;
none of it changes the safety guarantees above.

- **主题（6 套可切换主题）:** Aurora glass / Editorial / Brutal / Neon /
  Liquid Chrome / Amber CRT, each with per-theme real product screenshots. The
  choice persists across reloads. WebGL liquid backdrops follow the active theme's
  palette and fall back to a static backdrop under `prefers-reduced-motion` or on
  coarse-pointer devices.
- **命令面板与快捷键:** a ⌘K command palette (新建简历 / 开始爬取 / 批量匹配 /
  跳转 / 主题 / 快捷键) plus global shortcuts (`g h` / `g j` / `g a` / `g s` to
  jump, `?` for the help sheet).
- **通知中心:** sessions, crawl tasks, and follow-up reminders in one inbox, with
  unread state persisted across reloads.
- **工作台概览与保存视图:** a workspace overview with a suggested next step, saved
  job filter views, and URL-synced filters/pagination so the current view is
  shareable and survives refresh.
- **移动端:** bottom tabs, larger touch targets, loading skeletons, and toasts.
- **无障碍:** skip link, focus traps with focus restore, and form-error
  association for assistive technology. Fonts are bundled locally and icons use a
  single lucide system.

### Resume import, parse, edit, and export

- **Import & parse (M2):** *简历列表 → 上传简历解析* accepts PDF, DOCX, Markdown,
  and plain text (≤ 10 MiB, ≤ 80,000 extracted characters). The server extracts
  text locally, then sends only that text to *your* OpenAI-compatible LLM to
  produce JSON-Resume data. The flow is **upload → parse → preview → confirm**:
  nothing is created until you confirm. Uploaded files and extracted text are
  never written to the DB, disk, or logs, and are not returned in the response.
  Scanned/image PDFs are not OCR'd.
- **Resume studio (M1):** a structured editor with live preview, two templates,
  and export to **PDF / DOCX / Markdown / JSON**. PDF export renders over headless
  Chromium with embedded CJK fonts.
- Common parser errors are explicit and never echo upstream bodies or your resume
  text: `401` not logged in, `415` unsupported type, `413` too large, `422`
  unextractable/scanned or no LLM key, `502` upstream/format error, `504` timeout.

### Crawl sessions with human-in-the-loop login (M3, M7)

Sites: **Boss直聘 (boss)**, **猎聘 (liepin)**, **实习僧 (shixiseng)** — all behind
the same adapter protocol, headed-browser boundary, and safety guarantees.

1. In the app, start login for a chosen site. The API calls the browser service,
   which opens that site's sign-in page on the Xvfb display.
2. Connect a VNC viewer to `127.0.0.1:5900` (or `BROWSER_VNC_PORT`) and sign in
   — **yourself**, completing any challenge manually. The port is published on the
   host loopback only; x11vnc runs only when `BROWSER_VNC_PASSWORD` is set.
3. JobPilot polls the login state; once a logged-in marker is detected the session
   becomes `ready` and its opaque `storage_ref` is stored server-side. You never
   see or handle cookies/storage.
4. Each `(user, site)` pair gets its own persistent Chromium profile under the
   `browser-profiles` volume — never shared across users or sites.

### Job pool (M3, M7)

Start a crawl with keywords/cities/page bounds, watch live progress
(SSE), then pause/resume/cancel and browse the de-duplicated jobs saved per user.
A site selector mirrors the site registry and scopes the pool to the current site.

- At most **one active crawl task per `(user, site)`**, requiring a `ready`
  session for that same site.
- The worker processes pages **sequentially** (no parallel hammering), bounded to
  `MAX_CARDS_PER_PAGE = 100` cards/page; the API caps `max_pages` at 100.
- Progress and per-page job upserts commit in one transaction at each page
  boundary, so a paused/interrupted task resumes from the last committed page.
- Saved jobs keep only structured fields and the source URL — page HTML, raw text,
  and credentials are never stored.

### Matching (M4)

Score a pooled job against one of your resumes. Matching is **deterministic and
offline by default** — the rules engine needs no network and no LLM key. Each
dimension (skills 0.35, experience 0.20, salary 0.15, education 0.10,
location 0.10, remote 0.10) contributes `0..100`; the overall score is a
weighted mean over dimensions that actually have signal. Verdicts: **strong**
≥ 80, **good** ≥ 60, **fair** ≥ 40, else **weak**. Optionally enable LLM review to
blend a second opinion 50/50 with the rules score, with a safe fallback to the
pure rules report on failure. Reports are stored per `(user, job, resume)` and are
fully user-scoped.

### Tailored materials (M5)

From a job + resume, generate a **tailored resume**, an application **greeting**,
and a short **cover note**. The deterministic builders are offline and
**never invent facts** — employers, schools, dates, and skills are copied only from
your base resume, and optional LLM output is folded back onto it so fabrications
cannot survive. Output is bounded and display-safe. Materials are unique per
`(user, job, resume, kind)`, so regenerating updates one row.

### Applications board (M6)

Turn a matched job into a tracked application on a kanban board:
`saved → preparing → applied → interviewing → offer`, with `rejected` / `archived`
branches. Every status move appends one timeline event, and `applied_at` is stamped
only the first time. **准备投递 / Prepare** is a *semi-automatic* assist: it ensures
the tailored materials exist, records the application in `preparing`, and returns
`{application, job_url, materials}` so **you** open the posting and submit it. The
prepare route is read-only toward the recruitment site — it never navigates, fills
a form, or submits anything.

## Security & privacy

- **Per-user isolation:** every resume, job, match report, material, application,
  and site session is scoped to its owner. Another user's resource returns a fixed
  `404` (never a different status that leaks existence).
- **No cookies / storage / raw page data to end users:** the opaque `storage_ref`
  lives only in server-side `SiteSession` and crosses only the authenticated
  `api ↔ browser` internal RPC channel. Cookies, storage, page HTML, and raw text
  are never serialized to an API response or SSE event.
- **Headed browser only:** live site work runs in the separate `browser` service
  under Xvfb. There is no headless site crawling.
- **Domestic sites, direct network only:** Boss/Liepin/Shixiseng are Chinese sites.
  The browser service clears proxy environment variables and connects directly.
  Do not route crawl traffic through a VPN; a flagged VPN exit makes Boss force a
  security check. If the host runs a system-wide/TUN VPN, exclude Docker or disable
  it while crawling. Use the VPN only for dependency installs and GitHub.
- **Explicitly NO CAPTCHA / anti-bot bypass:** JobPilot does not solve, bypass, or
  defeat CAPTCHAs, and does not forge fingerprints, user agents, or other anti-bot
  signals. Login and any verification are done manually by a human in the loop
  through VNC; automation only reuses the session you authorized.
- **Explicitly NO automatic submission:** there is no auto-apply, auto-fill, or
  crawler-driven application endpoint. JobPilot records the statuses and notes you
  report; you submit applications yourself.
- **No credential handling:** JobPilot never asks for, types, or stores your site
  passwords. LLM API keys are stored masked, sent only in request `Authorization`
  headers, and never logged or echoed in errors.

Treat this as a **personal job-search tool**. Keep page counts modest and respect
each site's terms of service.

## Data & backup

Runtime data lives on the host and survives image rebuilds:

- `./data` (bind mount) holds the **SQLite database** (`data/app.db`) and, when
  `SERVER_SECRET` is unset, the auto-generated `data/.server_secret` (mode 0600).
- The `browser-profiles` named volume holds per-user/site Chromium profiles
  (already-authorized site sessions).

To back up, copy `./data` and the `browser-profiles` volume while the stack is
stopped (or use a consistent SQLite snapshot). To restore, place them back and
start the stack; sessions and the database return as they were.

On a Linux host, make the bind-mounted data directory writable by the api
container's uid once: `sudo chown -R 10001:10001 data` (the api runs as uid
10001; web runs as the unprivileged nginx user).

## Troubleshooting

| Symptom | Cause / fix |
| ------- | ----------- |
| Worker/login fails fast with a token error | `BROWSER_WORKER_TOKEN` is empty while `BROWSER_SERVICE_URL` is set. Set a long random `BROWSER_WORKER_TOKEN` shared by api/worker/browser. |
| VNC is unreachable / manual login unavailable | `BROWSER_VNC_PASSWORD` is unset, so x11vnc is not started (fail-closed). Set it and restart the `browser` service. |
| `docker compose up --build` fails pulling base images or fonts | Image builds need reachable base images and CDNs (e.g. Playwright/Chromium and font packages). Build in an environment with network/CDN access, or pre-pull the bases. |
| Crawl finds few/no jobs or pauses with an adapter error | Live-site selectors are approximate and can drift when a site changes its DOM. See *Known limitations*. |
| PDF export missing CJK glyphs | The api image installs CJK fonts; run the `smoke.sh` PDF check to confirm the fonts and Chromium are present. |

## Known limitations

- **SQLite by default; Postgres optional.** SQLite is perfect for a single-user
  self-hosted instance. Postgres is provided behind a profile but needs a driver
  added to `backend/requirements.txt` and a `DATABASE_URL` change.
- **Live-site selectors are approximate and need tuning.** Boss/Liepin/Shixiseng
  adapters are fixture-tested offline; real DOM changes on those sites may require
  selector updates. Missing fields degrade safely to `null`, and a broken selector
  surfaces a fixed adapter error rather than guessing.
- **Live-site status (2026-12-22 probe).** Liepin's current DOM was calibrated
  (`.jobCardPcContainer` / `.jobTitleBox` / `.companyName`) and parsed 40/40 cards.
  Shixiseng cards/company/city parsed, and its glyph-obfuscated titles are decoded
  from the page's WOFF font. Boss was verified through a direct (non-VPN) Edge
  session: a real Python search returned 15 cards, and salary digits hidden behind
  its `kanzhun-mix` font are decoded. Through the test VPN exit Boss forces a
  security check and returns no job DOM, so run the browser service on a direct or
  residential network rather than that flagged VPN exit.
- **OCR is optional.** Image and scanned-PDF imports work only when the runtime has
  `tesseract` plus the Chinese language pack (`Dockerfile.api` installs them). When
  unavailable, extraction fails with a clear message instead of guessing; text-based
  PDF/DOCX/MD/TXT always work.
- **Single active crawl per `(user, site)`.** Crawls are intentionally sequential
  and rate-limited; this is a personal tool, not a bulk scraper.
- **No auto-apply / no CAPTCHA bypass**, by design — see *Security & privacy*.

## Smoke test

`scripts/smoke.sh` drives the running stack end-to-end: it registers a fresh user,
creates a resume with a known Chinese name (`朱文宇`), checks `/api/health`, and
downloads the JSON, DOCX, Markdown, and PDF exports, asserting each response
`Content-Type`. The PDF is text-extracted to assert the Chinese name is really
present (catching missing CJK fonts). It needs only `bash`, `curl`, and `sed`.

```bash
bash scripts/smoke.sh                                   # against http://localhost:8080
BASE_URL=http://localhost:8000 bash scripts/smoke.sh    # against the api directly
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

Set `SERVER_SECRET` (and optionally `DATABASE_URL`) in your shell or a
`backend/.env`. For local PDF export, install Chromium once:
`python -m playwright install chromium`.

## Project layout

```
backend/            FastAPI app, migrations, tests (app/, migrations/, tests/)
frontend/           React + Vite SPA (src/)
browser/            Headed Chromium/Xvfb browser service (Dockerfile + start.sh)
scripts/smoke.sh    End-to-end smoke test
Dockerfile.api      API image (uvicorn + Playwright Chromium; also runs the worker)
Dockerfile.web      Web image (Vite build → nginx)
docker-compose.yml  web + api + worker + browser (+ optional postgres profile)
.env.example        Environment template (copy to .env)
VERSION             Release version (0.9.0)
CHANGELOG.md        Milestone-by-milestone changes
```
