# M8 Polish and Release Design

## Goal

Turn the milestone stack (M1 foundation + resume studio, M2 resume parsing, M3
crawler/job pool, M4 matching, M5 tailored materials, M6 applications/kanban,
M7 extra sites) into a coherent, documented, releasable self-hosted product:
a versioned API, one offline end-to-end acceptance harness, product-grade
documentation, and a clean repository ready to hand to a self-hoster.

## Scope

- Version/health surface: `GET /api/version` returning name/version, and
  `/api/health` unchanged. Version sourced from a single constant.
- Offline full-pipeline acceptance test: drive register → resume CRUD → seeded
  jobs → match → materials → application → prepare → status, entirely in-process
  with a fake LLM and no real recruitment-site network, proving cross-milestone
  integration.
- Product documentation: rewrite README as a product overview covering all
  milestones, quickstart (including required `BROWSER_WORKER_TOKEN` and optional
  VNC login), deployment topology, security/privacy/legal (no CAPTCHA/bypass, no
  auto-submit), data & backup, and troubleshooting. Add CHANGELOG and VERSION.
- Repository hygiene: remove stray ad-hoc `*.md` task/fix reports from the repo
  root (they belong under the git-ignored `.superpowers/` workspace), ensure
  `.dockerignore`/`.gitignore` exclude secrets/data, and review dependency pins.
- Release verification: full backend + frontend tests + build + `docker compose
  config -q` + `git diff --check`; document that image build requires reachable
  base images/CDNs (environment-blocked where not).

Out of scope: new product features, live-site verification.

## Version surface

`backend/app/version.py`: `APP_NAME = "JobPilot"`, `APP_VERSION = "0.8.0"`.
`main.py` adds `GET /api/version` -> `{"name": APP_NAME, "version": APP_VERSION}`.
Keep `/api/health` -> `{"status":"ok"}` for existing healthchecks.

## Offline end-to-end acceptance

`backend/tests/test_e2e_offline.py`: one test that, with the standard test
client and a fake LLM (patched), performs:
1. register + login (bearer).
2. create a resume with a known skill set; PATCH it.
3. seed `Job` rows directly via the session (representing crawled jobs) for two
   sites with salaries/tags.
4. `POST /api/jobs/{id}/match` (rules only) for a strong and a weak job; assert
   strong >=80/strong, weak <40/weak.
5. `POST /api/jobs/{id}/materials` (use_llm=false) greeting + tailored_resume;
   assert bounded text and engine="rules".
6. `POST /api/applications/prepare` for the strong job; assert status preparing,
   preparation event, job_url returned, materials present, no site network.
7. move status to applied; assert applied_at set and contiguous events.
8. assert cross-user 404 on a couple of endpoints.
All in-process; no sockets/network to recruitment sites; LLM patched.

## Documentation

- README.md: product overview + milestone table (M1-M8), architecture diagram
  (web/api/worker/browser), quickstart (SERVER_SECRET, BROWSER_WORKER_TOKEN
  required, optional VNC), the crawler/job-pool/match/materials/applications
  walkthrough, security & privacy (per-user isolation, no cookies/raw to user,
  no CAPTCHA bypass, no auto-submit), data/backup, troubleshooting, and a
  "known limitations / environment" note (image build needs CDN; SQLite default,
  Postgres optional; Boss/Liepin/Shixiseng selectors approximate).
- CHANGELOG.md: entries for M1..M8.
- VERSION: `0.8.0`.

## Hygiene

- Delete repo-root stray files: `task-*-report.md`, `task-1-fix-report.md`,
  `final-fix-*-report.md` (they are ephemeral SDD notes; the durable copies live
  under `.superpowers/` which is git-ignored). Add a `*.report.md`/root-report
  guard to `.gitignore` if appropriate.
- Verify `.dockerignore` excludes `.env`, `data/`, `**/__pycache__`, tests as
  intended; verify `.gitignore` excludes `.env`, `data/`, `node_modules`,
  `dist`, `.superpowers`.
- Dependency review: ensure `backend/requirements.txt` pins are coherent and
  `lxml` is declared (done in M7); note Playwright browser install requirement.

## Global constraints / safety

- No CAPTCHA/anti-bot bypass, no automatic submission, no headless site crawl;
  these guarantees are documented and unchanged.
- No secrets committed; version endpoint exposes no sensitive info.
- Acceptance tests are deterministic, in-process, no external network.

## Acceptance

- `GET /api/version` returns name+version; `/api/health` still ok.
- Offline end-to-end test passes and exercises register→…→application prepare/
  status across milestones without external network.
- README/CHANGELOG/VERSION present and accurate; repo root free of stray task
  reports; `.dockerignore`/`.gitignore` correct.
- Full backend + frontend tests + build green; `docker compose config -q` and
  `git diff --check` clean.
