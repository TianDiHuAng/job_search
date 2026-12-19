# JobPilot

Self-hostable job-seeking workbench: crawl job posts, match them against your
resume, tailor materials, and track applications.

This repository is built milestone by milestone. **P1 — Foundation + Resume
Studio** ships: register/login, per-user LLM config, a structured resume editor
with live preview, two templates, and PDF/DOCX/MD/JSON export.

**M3 — Crawl + job pool** adds saved site sessions with human-in-the-loop login,
a separate DB-backed crawl worker, a headed browser service, and a per-user job
pool for Boss直聘 (see [Crawl + job pool (M3)](#crawl--job-pool-m3)).

**M4 — Matching and reports** scores each pooled job against one of your resumes
with a deterministic rules engine (optional LLM review with a safe rules
fallback) and stores an explainable, user-scoped match report (see
[Matching and reports (M4)](#matching-and-reports-m4)).

**M5 — Tailored materials** turns a pooled job plus one of your resumes into a
tailored resume variant and a short application greeting/cover note, with
deterministic offline builders and optional LLM generation that safely falls back
to the deterministic output (see [M5 Tailored materials](#m5-tailored-materials)).

**M6 — Applications and kanban** turns a pooled job into a tracked application on
a kanban board and adds a semi-automatic "prepare" assist that generates the
tailored materials and returns the job link for you to submit yourself. It
**never** submits an application automatically and **never** bypasses
anti-bot/CAPTCHA controls (see [M6 Applications and kanban](#m6-applications-and-kanban)).

**M7 — Additional job sites** extends the crawler and job pool beyond Boss直聘 to
猎聘 (Liepin) and 实习僧 (Shixiseng) behind the same adapter protocol, headed-browser
session boundary, and no-bypass safety guarantees, with per-site
human-in-the-loop login and a multi-site job-pool selector (see
[M7 Additional job sites](#m7-additional-job-sites)).

## Quickstart (Docker Compose)

```bash
# 1. Create your environment file and set a real SERVER_SECRET.
cp .env.example .env
#    Generate secrets, e.g.:
#    python -c "import secrets; print(secrets.token_urlsafe(48))"
#    REQUIRED for the crawler: also set BROWSER_WORKER_TOKEN to another random
#    value. It is shared by api/worker/browser; the worker and login fail fast
#    when BROWSER_SERVICE_URL is set but this token is empty.

# 2. Build and start web, api, worker, and browser services.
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

### Resume import and parsing (M2)

在 **简历列表 → 上传简历解析** 中可以导入已有简历。服务端支持以下文件类型（扩展名不区分大小写）：

- PDF
- DOCX
- Markdown (`.md`)
- plain text (`.txt`)

单个文件最大为 **10 MiB**，提取后的文本最多 80,000 个字符。解析在请求期间完成：服务端先在本地提取文本，再将提取出的文本发送到当前用户配置的 OpenAI-compatible LLM，转换为 JSON Resume 数据。上传源文件和提取出的全文不会写入数据库、运行目录或日志，也不会在解析响应中返回。

在使用上传解析前，请在 **Settings → LLM** 配置可用的 `LLM_BASE_URL`、`LLM_API_KEY` 和 `LLM_MODEL`。用户设置中的非空字段优先；未填写的字段会逐项回退到实例环境变量（`.env` 中的 `LLM_*`）。最终没有 API key 时，解析会提示配置错误。

解析流程是 **上传 → 解析 → 预览 → 确认创建**：

1. 选择文件并开始解析。
2. 检查只读的识别结果预览和模型提示；建议简历名可以编辑。
3. 点击“确认创建”后，才会调用现有简历创建接口并进入编辑器继续校对。
4. 点击“取消”会清除预览，不会创建简历。

扫描版或图片型 PDF **不支持 OCR**。如果 PDF 没有可复制的文本，解析会提示可能是扫描件；请改用可复制文本的 PDF、DOCX、Markdown 或 TXT。文件损坏、空文件或无法提取文本也会在调用 LLM 前拒绝。

常见错误会返回明确的 HTTP 状态，且不会包含上游响应正文或简历原文：

| 状态 | 情况 |
| ----- | ----- |
| `401` | 未登录 |
| `415` | 文件类型不受支持 |
| `413` | 文件超过 10 MiB，或提取文本超过上限 |
| `422` | 文件无法提取文本、扫描 PDF（无 OCR），或未配置可用的 LLM key |
| `502` | LLM 上游错误、返回格式错误或不是有效 JSON Resume |
| `504` | LLM 请求超时 |

API 镜像直接从 `backend/requirements.txt` 安装 `pdfplumber` 和 `python-multipart`；`pdfplumber` 不需要额外的 OCR 系统包。

## Crawl + job pool (M3)

M3 turns JobPilot into a job pool: save a site session, start a crawl with
keywords/cities/page bounds, watch live progress, pause/resume/cancel, and browse
the de-duplicated jobs saved per user. The first site is Boss直聘 (Boss Zhipin);
additional sites implement the same adapter protocol.

Compose runs four services: `web`, `api`, `worker`, and a headed `browser`.
Long-running browser work is **not** done in the API process: a separate
`worker` claims tasks from the database, and a separate `browser` service owns
the headed Chromium profiles (see [What runs](#what-runs)).

### Login in the loop (VNC)

The API container has no display or browser profile, so the login flow is served
by the `browser` service. A human completes the site login manually against the
headed Chromium; JobPilot never asks for, types, or stores your site password.

1. Configure `.env` (copy from `.env.example`) and set **both** `BROWSER_WORKER_TOKEN`
   (a long random value shared by `api`/`worker`/`browser`) and `SERVER_SECRET`.
   Set `BROWSER_VNC_PASSWORD` to enable the manual-login VNC — this is
   **required**: if it is unset the VNC bridge is not started at all (fail-closed)
   and manual login is unavailable. Optionally set `BROWSER_VNC_PORT` (default
   `5900`). For any shared-host / VPS deployment you MUST set a strong
   `BROWSER_VNC_PASSWORD` before enabling VNC.
2. `docker compose up -d --build` and wait for `docker compose ps` to show
   `api` and `browser` healthy.
3. Connect a VNC viewer to `127.0.0.1:5900` (or your `BROWSER_VNC_PORT`). The
   port is published on the host loopback only, and x11vnc only runs when
   `BROWSER_VNC_PASSWORD` is set (fail-closed: no password means no VNC).
4. In the app, start the Boss login. The API calls the browser service, which
   opens the Boss sign-in page on the Xvfb display. In the VNC window, sign in
   (and complete any challenge) **yourself**.
5. The app polls the login state; once a logged-in marker is detected the session
   becomes `ready` and its opaque `storage_ref` is stored server-side. You never
   see or handle cookies/storage.

### Session privacy and isolation

- Each `(user, site)` pair gets its own persistent browser profile under the
  `browser-profiles` volume; profiles are never shared across users or sites.
- The opaque `storage_ref` lives only in `SiteSession` on the server. It is
  returned **only** over the authenticated `api ↔ browser` internal RPC channel,
  never in `LoginFlowOut`, other API payloads, or SSE events. No cookie or
  storage value is ever serialized to an end user.
- Saved jobs keep only structured fields and their source URL; page HTML, raw
  page text, and credentials are never stored. SSE events carry fixed, safe
  messages and bounded structured payloads.

### Polite crawling, limits, and lifecycle

- At most **one active crawl task per `(user, site)`**; task creation also
  requires a `ready` site session.
- The worker processes pages **sequentially** (no parallel hammering), bounded to
  `MAX_CARDS_PER_PAGE = 100` job cards per page. The API caps `max_pages` at 100
  and bounds the keyword/city/filter payload sizes.
- Progress, checkpoints, and per-page job upserts are committed in a single
  transaction at each page boundary, so a paused or interrupted task resumes
  from the last committed page instead of re-crawling everything.
- **Pause** stops at the next page boundary (never mid-detail); **resume**
  continues from the checkpoint; **cancel** is terminal. Lease recovery re-queues
  a task whose worker died. Keep page counts modest and respect the target site's
  terms; this is a personal job-search tool, not a bulk scraper.

### Supported Boss fields

The Boss adapter extracts and normalizes: title, company, `company_info`, city,
`salary_text` plus parsed `salary_min`/`salary_max`/`salary_unit`, experience
text and `exp_level`, degree text and `degree_level`, tags, the job description
(`jd`), source URL and site id (`external_id`/`source`) for de-duplication.
Missing fields degrade safely to `null`; a broken selector surfaces a fixed
adapter error and pauses/fails the task rather than guessing.

### No CAPTCHA bypass / no anti-bot circumvention

JobPilot **does not** solve, bypass, or defeat CAPTCHAs, and does not forge
fingerprints, user agents, or other anti-bot signals to evade a site's controls.
Login and any verification steps are completed manually by a human in the loop
through the VNC window. Automation only reuses the session that the user
authorized. This is an explicit non-goal.

### What runs

| Service | Image | Host port | Purpose |
| -------- | ----- | --------- | ------- |
| `web`    | `Dockerfile.web` (nginx) | `8080` | Serves the built SPA and reverse-proxies `/api` → `api:8000` |
| `api`    | `Dockerfile.api` (uvicorn) | `8000` | FastAPI app; uses headless Chromium for PDF export and calls the `browser` service for crawler login |
| `worker` | `Dockerfile.api` (`python -m app.worker`) | — | Claims crawl tasks from the DB and drives the browser service; no host port |
| `browser` | `browser/Dockerfile` | `5900` (VNC, loopback) | Headed Chromium under Xvfb with per-user/site profiles and authenticated internal RPC on `8765` (internal only) |

Runtime data (the SQLite database and, when `SERVER_SECRET` is unset, the
auto-generated `.server_secret`) is persisted to `./data` on the host via the
`./data:/app/data` bind mount, so rebuilding the containers never loses data.

The `api` container runs as a non-root user (`uid 10001`) and `web` as the
unprivileged nginx user. On a Linux host, make the bind-mounted data directory
writable by that uid once (`sudo chown -R 10001:10001 data`) so SQLite can
create its database.

The `api` container reports healthy once `GET /api/health` returns `ok`. The
`browser` service reports healthy only after it can actually launch a headed
Chromium probe under Xvfb; `api` and `worker` wait for it, and `web` starts once
`api` is healthy.

### Optional: Postgres

A Postgres 16 service is defined in `docker-compose.yml` behind the `postgres`
profile, but it is **not** started by default (the backend defaults to SQLite):

```bash
docker compose --profile postgres up -d
```

Using it requires adding a Postgres driver to `backend/requirements.txt`
(`psycopg[binary]`) and setting `DATABASE_URL` accordingly — see the comments in
`docker-compose.yml` and `.env.example`.

## Matching and reports (M4)

M4 scores each pooled job against one of your resumes and stores an explainable
match report you can revisit. Matching is **deterministic and offline by
default**: the rules engine needs no network and no LLM key.

### Rules scoring

Each dimension produces a score in `0..100`, a short detail, and has a fixed
weight. The overall score is the weighted mean over the dimensions that actually
have signal (weights are re-normalized); a dimension with no usable data is
**neutral** (`score = null`), never a misleading zero.

| Dimension  | Weight | Compares |
| ---------- | ------ | -------- |
| `skills`   | 0.35 | resume skills/keywords vs job title + tags + JD tokens (case-insensitive, CJK-safe, bounded) |
| `experience` | 0.20 | resume years/level vs job `exp_level`/experience text |
| `education` | 0.10 | highest resume degree vs job `degree_level` |
| `salary`   | 0.15 | job `salary_min`/`salary_max` vs your preferred range |
| `location` | 0.10 | job city vs your preferred cities |
| `remote`   | 0.10 | your remote preference vs job text |

Verdict thresholds: **strong** ≥ 80, **good** ≥ 60, **fair** ≥ 40, otherwise
**weak**. When no dimension has any signal the score is `0`/`weak` with a reason
explaining the insufficient data. All output text is bounded and derived only
from stored structured fields; raw page HTML is never read.

### Optional LLM review (hybrid, with safe fallback)

If you enable LLM review (the `使用 LLM 增强` checkbox in the job pool, or
`use_llm: true`), JobPilot asks **your own** OpenAI-compatible endpoint — the same
per-user LLM config used elsewhere — for a second opinion and blends it 50/50
with the rules score: `final = round(0.5*rules + 0.5*llm)`, `engine = "hybrid"`.
If LLM review is requested but **no usable LLM config** is available (an absent
or empty `base_url`/`api_key`/`model`), the LLM is skipped entirely: you get the
pure rules report (`engine = "rules"`) with **no warning reason**. Only when a
usable config is **attempted but fails** — timeout, upstream error, a malformed
`base_url`, or invalid output — does JobPilot fall back to the pure rules report
(`engine = "rules"`) and add **one bounded warning reason**: **no crash, no 500,
no partial write**. The API key is only ever sent in the request's
`Authorization` header; it is never logged, echoed in an error, or returned in a
report.

### Batch bound

`POST /api/match/batch` scores **at most 50 jobs per call** (a larger request is
capped and the surplus counted as `skipped`), and only your own jobs. Jobs owned
by another user, or that don't exist, are skipped and never leaked.

### Untrusted job and resume text

Job descriptions and resume text are treated strictly as **untrusted data**. They
are bounded/truncated before use, never executed, never copied into error
messages, and passed to the LLM only as clearly delimited data, with a system
prompt that forbids following embedded instructions or inventing facts.

### User-scoped reports

Every match report belongs to a user and is keyed by `(user, job, resume)`, so
re-matching the same triplet **updates one row** instead of accumulating
duplicates. Every read and write is user-scoped: another user's job, resume, or
report returns a fixed **404**, and `MatchReportOut` exposes only derived fields
(score, verdict, dimensions, matched/missing skills, reasons, gaps, engine,
model, timestamps) — never raw job fields or credentials.

Endpoints: `POST /api/jobs/{id}/match`, `POST /api/match/batch`,
`GET /api/matches`, `GET /api/matches/{id}`, `GET /api/jobs/{id}/match`.

## M5 Tailored materials

M5 turns a pooled job plus one of your resumes into reusable **materials**: a
tailored resume variant, a short application greeting (招呼语), and a short cover
note. Materials are **deterministic and offline by default** — the rules/template
builders need no network and no LLM key — and can optionally use your own LLM for
higher-quality output, with a safe fallback.

### Deterministic builders (no LLM, no network)

The builders read only structured, stored fields (the JSON-Resume `data` dict and
the job's title/tags/JD) and never the raw page HTML. The tailored resume keeps
the base JSON Resume structure verbatim, rewrites only `summary` to reference the
target role/company plus your real matched skills, and stably reorders `skills` so
job-relevant entries come first. Output is display-safe and bounded:
`summary` ≤ 300 characters, greeting ≤ 300 characters, cover note ≤ 1200
characters. If the base resume has no skills, the summary stays neutral.

### Non-fabrication rule

Materials **never invent facts**. Employers, schools, dates, and skills are copied
only from your base resume; the deterministic builders and the LLM path both
enforce this — the LLM's structured sections are folded back onto the base resume,
so a fabricated employer/school/date/skill cannot survive. Base resume and job
text are treated as **untrusted data**: they are never executed and are passed to
the LLM only as clearly delimited data with a system prompt forbidding embedded
instructions or invented facts.

### Optional LLM (safe fallback, no key exposure)

Tick **使用 LLM** (or send `use_llm: true`) to generate with **your own**
OpenAI-compatible endpoint — the same per-user LLM config used elsewhere. When no
usable config exists (an absent/empty `base_url`/`api_key`/`model`), the LLM is
skipped entirely and you get the deterministic output (`engine = "rules"`) with no
warning. When a usable config is **attempted but fails** — timeout, upstream
error, malformed `base_url`, or invalid output — JobPilot falls back to the
deterministic content (`engine = "rules"`) with **one bounded warning**: no
crash, no 500, no partial write. The API key is only ever sent in the request's
`Authorization` header; it is never logged, echoed in an error, or returned in a
material.

### Idempotent, user-scoped materials

Each material is unique per `(user, job, resume, kind)`, so regenerating the same
combination **updates that one row** instead of accumulating duplicates. Every
route is user-scoped: generating for, reading, or deleting another user's job or
material returns a fixed **404**, and `MaterialOut` exposes only its allow-listed
fields (id, job_id, resume_id, kind, content, text, engine, model, timestamps) —
never raw job fields, LLM keys, or credentials.

Endpoints: `POST /api/jobs/{id}/materials` (body `{kind, resume_id?, use_llm?}`),
`GET /api/materials`, `GET /api/materials/{id}`, `DELETE /api/materials/{id}`.

### Job-pool generate / copy flow

In the job pool's match/detail area, use **生成招呼语** or **生成定制简历** for a
chosen job (optionally with the **使用 LLM** toggle). The generated greeting is
shown as plain text with a **copy** button, and the tailored resume shows a
summary + skills preview; regenerating refreshes the view. All content is
rendered as text — no `dangerouslySetInnerHTML`, no token in URLs.

## M6 Applications and kanban

M6 turns a matched job into a tracked application you manage on a kanban board and
adds a **semi-automatic prepare** assist. It is deliberately *semi*-automatic: the
app prepares your materials and hands you the job link, and **you** open the site
and submit the application yourself.

### Statuses and workflow

Each application has one status on the board. The main flow is:

`saved → preparing → applied → interviewing → offer`

with `rejected` and `archived` as terminal-ish branches (you can move to either
from any status). Re-opening an `archived` application straight into `applied` or
`offer` is blocked — go back through an earlier state first. Every accepted status
move appends exactly **one contiguous timeline event** (`sequence` 1, 2, 3, …), and
`applied_at` is stamped **only the first time** the application enters `applied`;
re-entering `applied` never overwrites the original timestamp. An unknown or
blocked status is rejected with a fixed **422**.

### Semi-automatic prepare (you submit)

**准备投递 / Prepare** (`POST /api/applications/prepare`) is the "semi-automatic
apply" assist. For one owned job (optionally with a chosen resume) it:

1. ensures the tailored-resume and greeting **materials** exist, generating only
   the missing ones through the M5 engine (deterministic by default, optional LLM
   with the usual safe fallback);
2. records the application and moves it to **preparing** with one timeline event;
3. returns `{application, job_url, materials}` — the **job link** plus the prepared
   materials, so you can open the posting and paste/submit them yourself.

The prepare route is read-only with respect to the recruitment site: it never
navigates, fills a form, or submits anything. The `job_url` is only returned for an
explicit, user-clicked **打开岗位 / Open job** link (`target="_blank"`,
`rel="noopener"`).

### No automatic submission / no anti-bot bypass

JobPilot **does not** submit applications automatically, and **does not** solve,
bypass, or defeat CAPTCHAs or other anti-bot controls. There is no auto-submit,
auto-fill, or crawler-driven application endpoint: the API only *records* the
statuses and notes you report, and the only outbound browser work in the product is
the human-in-the-loop crawl/login described in [M3](#no-captcha-bypass--no-anti-bot-circumvention).
Credentials and CAPTCHAs are never handled for you. This is an explicit non-goal.

### User-scoped, idempotent applications

One application per `(user, job)`: re-creating it returns the existing row instead
of inserting a duplicate. Every read, write, and delete is scoped to the caller, and
another user's job, resume, or application always returns a fixed **404** (never a
different status that would leak existence). `ApplicationOut` is an explicit
allow-list: the application's own fields, a compact job summary (`id`, `title`,
`company`, `city`, `url`, `site`), an optional match score and the event timeline —
never raw job fields (`raw`, `jd`, salary data), LLM keys, or credentials. Deleting
an application returns **204** and removes its timeline events; a repeat delete is
**404**.

### Kanban board + open link

The `/applications` page renders a kanban board grouped by status. Cards show the
job title/company and optional match score, let you move status and edit notes, run
**准备投递** (prepare), and click **打开岗位** to open the original job posting. All
content is rendered as plain text — no `dangerouslySetInnerHTML`, no token in URLs,
no site navigation except the explicit user-clicked link.

Endpoints: `POST /api/applications`, `POST /api/applications/prepare`,
`GET /api/applications` (query `status?`, `limit`, `offset`),
`GET /api/applications/{id}`, `PATCH /api/applications/{id}` (body `{status?,
notes?}`), `DELETE /api/applications/{id}`.

## M7 Additional job sites

M7 extends the crawler and job pool beyond Boss直聘 to two more sites through the
same adapter protocol, headed-browser session boundary, and worker/engine — with
the exact same safety guarantees. The supported sites are:

| Site | Id | Notes |
| ---- | -- | ----- |
| Boss直聘 | `boss` | The original M3 adapter |
| 猎聘 (Liepin) | `liepin` | Same protocol, fixture-tested |
| 实习僧 (Shixiseng) | `shixiseng` | Same protocol, fixture-tested |

A single source of truth (`backend/app/crawler/sites.py`) maps each site id to its
display name, real human login page, and navigation host allowlist. The worker
builds one adapter per registry site (failing loudly on a wiring gap), and the
browser service only ever navigates to registry hosts over `https`.

### Per-site login in the loop

Login stays human-in-the-loop **per site**: start the login for a chosen site,
sign in yourself in the VNC window, and JobPilot polls that site's session until a
logged-in marker is detected. Each `(user, site)` pair keeps its own browser
profile and opaque `storage_ref`; no cookie/storage value ever crosses the API
boundary. A crawl task requires a `ready` session for **the same** site.

### Same safety guarantees

The extra sites are **not** special-cased for anti-bot bypass. For every site:

- **No CAPTCHA solving/bypass** and **no anti-bot circumvention** — you complete
  any challenge manually in the VNC window; automation only reuses the session you
  authorized.
- **No headless site crawling** — crawling runs in the separate headed browser
  service, never in the API process.
- **No credential handling** — JobPilot never asks for, types, or stores your site
  passwords; only the structured job fields and source URL are saved (page HTML,
  raw text, cookies, and credentials are never stored or returned).

### Fixture-only tests

All adapter and contract tests are **fixture-only** and make **no network calls**:
each adapter parses bundled/inline HTML through a local fake `BrowserContext`, and
the contract tests assert SiteId/registry alignment, per-site adapter presence,
the browser host allowlist, unknown-site `400`, and canonical `JobRecord`
normalization (salary/experience/degree/tags/canonical URL).

### Multi-site selection in the job pool

The job pool has a site selector listing every supported site (mirroring the
registry). Switching sites shows that site's session status, scopes the job list
to the chosen site, and creates/labels crawl tasks per site. `GET
/api/site-sessions?site=<id>` returns just that site's status (an unknown site is
a fixed `400`), while omitting `site` lists them all.

Endpoints are unchanged: `POST /api/crawl-tasks`, `GET /api/crawl-tasks`,
`GET /api/site-sessions`, `POST /api/site-sessions/{site}/login`, and the job pool
`GET /api/jobs` (with a `site` filter).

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
browser/            Headed Chromium/Xvfb browser service (Dockerfile + start.sh)
scripts/smoke.sh    End-to-end smoke test
Dockerfile.api      API image (uvicorn + Playwright Chromium; also runs the worker)
Dockerfile.web      Web image (Vite build → nginx)
docker-compose.yml  web + api + worker + browser (+ optional postgres profile)
.env.example        Environment template (copy to .env)
```
