# M8 Polish and Release Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the milestone stack a releasable, documented, self-hosted product: versioned API, an offline end-to-end acceptance harness, product-grade docs/CHANGELOG, a clean repository, and a verified release.

**Architecture:** A `version.py` constant feeds `/api/version`. A single offline end-to-end pytest drives register→resume→jobs→match→materials→application without external network. README/CHANGELOG/VERSION document the product. Repo-root stray reports are removed and ignore rules verified.

**Tech Stack:** FastAPI, SQLModel/SQLAlchemy, Python 3.11, React + TypeScript + Vite, Vitest, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-19-jobpilot-m8-release-design.md`

## Global Constraints

- No CAPTCHA/anti-bot bypass, no automatic submission, no headless site crawl; documented and unchanged.
- No secrets committed; version endpoint exposes nothing sensitive.
- Acceptance tests deterministic, in-process, no external network.
- Keep `/api/health` contract for existing healthchecks.

## Review Focus

- `/api/version` returns name+version; `/api/health` unchanged.
- Offline e2e test truly spans milestones (register→…→application prepare/status) with a fake LLM and no recruitment-site network.
- README/CHANGELOG/VERSION accurate; repo root free of stray task reports; ignore rules exclude secrets/data.
- Full suites + build + compose config + diff check green.

---

### Task 1: Version endpoint and offline end-to-end acceptance

**Files:**
- Create: `backend/app/version.py`
- Modify: `backend/app/main.py` (add `/api/version`)
- Create: `backend/tests/test_e2e_offline.py`
- Test: `backend/tests/test_version.py` (or cover in e2e)

**Interfaces:**
- `APP_NAME`, `APP_VERSION`; `GET /api/version -> {name, version}`.

- [ ] **Step 1: Write failing tests** for `/api/version` (name+version, no secrets; `/api/health` still ok) and the offline e2e pipeline.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement `version.py`, `/api/version`, and the offline e2e test** (fake LLM patch; seed jobs; no network).
- [ ] **Step 4: Run focused + full backend.**
- [ ] **Step 5: Commit `feat(release): add version endpoint and offline e2e acceptance`.**

### Task 2: Product documentation, CHANGELOG, VERSION, repo hygiene

**Files:**
- Modify: `README.md`
- Create: `CHANGELOG.md`, `VERSION`
- Delete repo-root stray reports: `task-1-report.md`, `task-1-fix-report.md`, `task-2-report.md`, `task-3-report.md`, `task-5-report.md`, `final-fix-m4-report.md`, `final-fix-m7-report.md`
- Modify: `.gitignore` (ignore root-level `*-report.md` scratch)

**Interfaces:**
- Product README covering milestones M1-M8, quickstart (BROWSER_WORKER_TOKEN required, optional VNC), security/privacy/legal, data/backup, troubleshooting, known limitations.
- CHANGELOG M1-M8; VERSION 0.8.0.

- [ ] **Step 1: Rewrite README** as a product overview + milestone table + architecture + quickstart + security + troubleshooting.
- [ ] **Step 2: Add CHANGELOG.md and VERSION (0.8.0); delete stray root reports; extend .gitignore.**
- [ ] **Step 3: Verify no secrets/data tracked (`git ls-files` scan), ignore rules cover .env/data/.superpowers/node_modules/dist.**
- [ ] **Step 4: Commit `docs(release): product README, changelog, and repo hygiene`.**

### Task 3: Release verification and hardening

**Files:**
- Modify: `.dockerignore` if needed
- Modify: `backend/requirements.txt` only if a pin is clearly wrong
- Create: `docs/superpowers/RELEASE-CHECKLIST.md`

**Interfaces:**
- Release checklist documenting verification commands and known environment blockers (image build needs CDN).

- [ ] **Step 1: Review `.dockerignore`/`.gitignore` and dependency pins; fix only clear gaps.**
- [ ] **Step 2: Run full backend, full frontend tests + build, `docker compose config -q`, `git diff --check`; attempt image build and record environment result.**
- [ ] **Step 3: Write RELEASE-CHECKLIST.md with commands, results, and known limitations.**
- [ ] **Step 4: Commit `chore(release): verification and release checklist`.**
