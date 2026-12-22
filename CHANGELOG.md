# Changelog

All notable changes to JobPilot are recorded here. JobPilot is developed
milestone by milestone; each milestone ships as working product.

## [0.9.0] — UX release

- Add **6 switchable themes** — Aurora glass (极光玻璃) / Editorial (纸感编辑) /
  Brutal (粗野排版) / Neon (霓虹终端) / Liquid Chrome (液态铬) / Amber CRT
  (琥珀终端) — each with its own **real product screenshots**; the selected theme
  persists across reloads.
- Add **WebGL liquid backdrops** that follow the active theme's palette, with a
  static fallback for `prefers-reduced-motion` and coarse-pointer devices.
- Add a **command palette (⌘K)** with actions: 新建简历 / 开始爬取 / 批量匹配 /
  跳转 / 主题 / 快捷键.
- Add **global keyboard shortcuts** (`g h` / `g j` / `g a` / `g s` to jump, `?` for
  the help sheet).
- Add a **notification center** for sessions, tasks, and follow-ups, with unread
  state persisted across reloads.
- Add a **workspace overview** with a suggested next step.
- Add **follow-up reminder dates** on applications and surface them from the
  overview.
- Add **saved job filter views**.
- **Sync job filters and pagination with the URL**, so the current view is
  shareable and survives navigation/refresh.
- Add **kanban drag-and-drop** with optimistic updates.
- Add a **session onboarding stepper** and **site memory** so a returning site is
  picked up where it left off.
- Improve mobile: **bottom tabs**, larger touch targets, loading **skeletons**, and
  **toasts**.
- Accessibility: **skip link**, **focus traps / focus restore**, and **form error
  association** for assistive tech.
- Ship **local bundled fonts** (no external font CDN) and a unified **lucide icon
  system**.

## [0.8.0] — M8 Polish / release

- Add `GET /api/version` returning `{name, version}`, sourced from a single
  `backend/app/version.py` constant (`0.8.0`). `/api/health` is unchanged.
- Add an offline end-to-end acceptance test that drives
  register → resume CRUD → seeded jobs → match → materials → application →
  prepare → status entirely in-process, with a fake LLM and no recruitment-site
  network.
- Rewrite `README.md` as a product overview: milestone table (M1–M8),
  architecture, quickstart (`SERVER_SECRET` required, `BROWSER_WORKER_TOKEN`
  required for the crawler, optional VNC), feature walkthrough, security &
  privacy, data & backup, troubleshooting, and known limitations.
- Add `CHANGELOG.md` and a `VERSION` file (`0.8.0`).
- Repository hygiene: remove stray repo-root task/fix reports (durable copies
  live under the git-ignored `.superpowers/`), and extend `.gitignore` to ignore
  root-level scratch `*-report.md` and `task-*.md` files.

## [0.7.0] — M7 Additional job sites (Liepin + Shixiseng)

- Extend the crawler and job pool beyond Boss直聘 to 猎聘 (Liepin) and 实习僧
  (Shixiseng) behind the same adapter protocol, headed-browser session boundary,
  and worker/engine.
- Add a single site registry (`backend/app/crawler/sites.py`) mapping each site id
  to its display name, real human login page, and navigation host allowlist.
- Per-site human-in-the-loop login and a multi-site job-pool selector; a crawl
  task requires a `ready` session for the same site.
- Same safety guarantees for every site: no CAPTCHA bypass, no headless site
  crawling, no credential handling.
- Fixture-only adapter and contract tests (no network calls).

## [0.6.0] — M6 Applications and kanban

- Turn a pooled job into a tracked application on a kanban board with statuses
  `saved → preparing → applied → interviewing → offer` (plus `rejected` /
  `archived`), one contiguous timeline event per accepted move, and `applied_at`
  stamped only on first entry.
- Add a semi-automatic **prepare** assist (`POST /api/applications/prepare`) that
  ensures tailored materials exist, records the application in `preparing`, and
  returns `{application, job_url, materials}` — never submitting anything.
- User-scoped, idempotent applications (one per `(user, job)`) with an explicit
  `ApplicationOut` allow-list and fixed `404`s across users.
- Explicit non-goals reaffirmed: no automatic submission, no anti-bot bypass.

## [0.5.0] — M5 Tailored materials

- Generate a tailored resume, an application greeting (招呼语), and a cover note
  from a job + resume.
- Deterministic, offline builders by default (no network, no LLM key) with a
  non-fabrication rule; optional LLM generation with a safe fallback.
- Bounded, display-safe output; materials unique per `(user, job, resume, kind)`.
- Endpoints: `POST /api/jobs/{id}/materials`, `GET /api/materials`,
  `GET /api/materials/{id}`, `DELETE /api/materials/{id}`.

## [0.4.0] — M4 Matching and reports

- Score each pooled job against a resume with a deterministic rules engine
  (skills / experience / salary / education / location / remote), producing an
  explainable, user-scoped match report.
- Optional LLM second opinion blended 50/50 with the rules score, with a safe
  fallback to the pure rules report on failure.
- Batch scoring capped at 50 jobs per call; every read/write is user-scoped.
- Endpoints: `POST /api/jobs/{id}/match`, `POST /api/match/batch`,
  `GET /api/matches`, `GET /api/matches/{id}`, `GET /api/jobs/{id}/match`.

## [0.3.0] — M3 Crawler + Boss job pool

- Add saved site sessions with human-in-the-loop login over VNC (headed Chromium
  under Xvfb), a separate DB-backed crawl worker, and a headed browser service.
- Per-user, per-site job pool for Boss直聘 with pause/resume/cancel and page
  checkpoints; one active crawl task per `(user, site)`.
- Per-user/site browser profiles; opaque `storage_ref` never crosses to end users
  and no cookies/storage/raw page data are stored or returned.
- Explicit non-goals: no CAPTCHA bypass, no headless site crawling, no credential
  handling.

## [0.2.0] — M2 Resume parsing

- Import an existing resume (PDF, DOCX, Markdown, plain text; ≤ 10 MiB, ≤ 80,000
  extracted characters) and convert it to JSON-Resume data via the user's own
  OpenAI-compatible LLM.
- Upload → parse → preview → confirm flow; nothing is created until confirmed.
- Uploaded files and extracted text are never persisted or returned; scanned PDFs
  are not OCR'd. Explicit HTTP error codes for unsupported/oversized/unextractable
  input and upstream failures.

## [0.1.0] — M1 Foundation + Resume studio

- Register/login with a per-user account model (first account is admin).
- Per-user LLM configuration stored masked, with a self-check.
- Structured resume editor with live preview and two templates.
- PDF / DOCX / Markdown / JSON export (PDF rendered over headless Chromium with
  embedded CJK fonts).
