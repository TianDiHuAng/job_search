# M5 Tailored Resume, Greeting, and Materials Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate, persist, and display per-job tailored resume content and greetings/cover notes from the user's base resume, deterministically with an optional LLM layer and safe fallback, exposed via user-scoped APIs and the job pool UI.

**Architecture:** `materials/builders.py` deterministically builds a tailored resume/greeting/cover note from stored structured fields. `materials/llm.py` optionally produces higher-quality text through the user's encrypted LLM config with strict validation. `materials/engine.py` combines them and `materials/repository.py` upserts one `Material` per (user, job, resume, kind). `routers/materials.py` exposes generation/list/get/delete. The React job pool renders generated text with copy.

**Tech Stack:** FastAPI, SQLModel/SQLAlchemy, SQLite, Python 3.11, React + TypeScript + Vite, Vitest, Alembic.

**Spec:** `docs/superpowers/specs/2026-12-19-jobpilot-m5-materials-design.md`

## Global Constraints

- Every Material row carries user_id; every route is user-scoped; cross-user returns 404. Test with two users.
- Base resume and job text are untrusted data; never executed, never copied to error messages, never placed in prompts except as delimited data. No fabrication of employers/schools/dates/skills.
- Regeneration is idempotent: unique (user_id, job_id, resume_id, kind); no duplicate rows.
- LLM inputs bounded; any LLM failure degrades to deterministic output with engine='rules', never a 500 or partial write.
- API responses never include raw job fields, LLM keys, or credentials; fixed safe errors only.
- Reuse the per-user encrypted LLM config; no new secret store; keys never logged.
- Match/generating endpoints that drive asyncio.run must be plain sync `def` routes.

## Review Focus

- Two users cannot generate/read/delete materials for each other's jobs/materials by guessed ids.
- Regenerating the same (user, job, resume, kind) updates one row; count stays 1.
- Deterministic greeting <= 300 chars and cover letter <= 1200 chars; no fabricated facts; tailored resume preserves base structure and only reorders/derives.
- LLM timeout/invalid response/bad base_url falls back to deterministic content (engine='rules') without 500 and without a half-written row.
- Frontend renders generated text as text (no XSS), with copy action and error fallback.

---

### Task 1: Material model, migration, and deterministic builders

**Files:**
- Modify: `backend/app/models.py`
- Create: `backend/migrations/versions/<rev>_add_materials.py` (new revision)
- Create: `backend/app/materials/__init__.py`
- Create: `backend/app/materials/builders.py`
- Test: `backend/tests/test_materials_builders.py`

**Interfaces:**
- Produces SQLModel `Material` (table `materials`) with spec columns/constraints.
- Produces `build_tailored_resume(base_data, job, match=None) -> dict`, `build_greeting(...) -> str`, `build_cover_letter(...) -> str`.

- [ ] **Step 1: Write failing tests** for model columns/unique constraint/JSON defaults; builder bounded lengths; tailored resume preserves base structure and reorders/derives only; no fabricated employers/schools/dates; greeting uses matched skills when present and neutral otherwise.
- [ ] **Step 2: Run `backend/.venv/Scripts/python -m pytest tests/test_materials_builders.py -q` and confirm failure.**
- [ ] **Step 3: Implement `Material` model + Alembic revision (with downgrade) + builders.**
- [ ] **Step 4: Run focused tests, the migration parity test, and the full backend suite.**
- [ ] **Step 5: Commit `feat(materials): add material model and deterministic builders`.**

### Task 2: Optional LLM generation with safe fallback

**Files:**
- Create: `backend/app/materials/llm.py`
- Create: `backend/app/materials/engine.py`
- Test: `backend/tests/test_materials_llm.py`

**Interfaces:**
- `llm_tailored_resume(...) -> dict`, `llm_text(kind, ...) -> str` (validated; fixed safe errors).
- `build_material(kind, base_resume, job, match, *, use_llm, llm_config) -> MaterialData` — deterministic always; LLM optional; fallback engine='rules' on failure; sync def contract.

- [ ] **Step 1: Write failing tests** (mocked httpx): valid LLM JSON -> engine='llm'; timeout/HTTPError/invalid schema/bad base_url -> deterministic content engine='rules', no exception, no network when disabled; bounded inputs; no key leak; live-loop raises documented error.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement `llm.py` + `engine.build_material`.**
- [ ] **Step 4: Run focused tests and full backend suite.**
- [ ] **Step 5: Commit `feat(materials): add optional LLM generation with fallback`.**

### Task 3: Materials repository and user-scoped APIs

**Files:**
- Create: `backend/app/materials/repository.py`
- Create: `backend/app/routers/materials.py`
- Modify: `backend/app/main.py`
- Test: `backend/tests/test_materials_api.py`

**Interfaces:**
- `MaterialRepository.upsert_material/get_material/list_materials/delete_material` (user-scoped, idempotent).
- Routes: `POST /api/jobs/{job_id}/materials`, `GET /api/materials`, `GET /api/materials/{id}`, `DELETE /api/materials/{id}`.

- [ ] **Step 1: Write failing API tests** for: generate creates then regenerate updates one row; default resume fallback + 404; cross-user job/resume/material 404; list filters/pagination; delete 204/404; auth 401; sync-route assertion.
- [ ] **Step 2: Run focused tests and confirm failure.**
- [ ] **Step 3: Implement repository + router + main wiring** (reuse get_current_user + resolve_user_llm_config; fixed errors; allow-list output).
- [ ] **Step 4: Run focused tests and full backend suite.**
- [ ] **Step 5: Commit `feat(materials): expose material APIs`.**

### Task 4: Job-pool materials UI

**Files:**
- Create: `frontend/src/api/materials.ts`
- Modify: `frontend/src/pages/JobPool.tsx`
- Test: `frontend/src/pages/JobPool.test.tsx` (extend) or new `MaterialsPanel.test.tsx`

**Interfaces:**
- Typed client for the materials endpoints.
- Generate greeting/tailored resume buttons (optional LLM toggle), greeting text with copy, tailored resume summary/skills preview.

- [ ] **Step 1: Write failing component tests** (network mocked) for generate greeting, tailored resume preview, copy action, error fallback.
- [ ] **Step 2: Run focused Vitest and confirm failure.**
- [ ] **Step 3: Implement client + JobPool materials UI**; text-only rendering.
- [ ] **Step 4: Run focused tests, all frontend tests, and production build.**
- [ ] **Step 5: Commit `feat(frontend): add job materials generation`.**

### Task 5: Documentation and integrated acceptance

**Files:**
- Modify: `README.md`
- Create: `backend/tests/test_materials_contract.py` if a deterministic contract is needed

**Interfaces:**
- README documents M5 materials (deterministic + optional LLM with fallback, bounds, privacy, idempotency, copy flow).
- Deterministic contract asserts acceptance end-to-end at API level.

- [ ] **Step 1: Write contract test(s) encoding acceptance.**
- [ ] **Step 2: Update README with an M5 section.**
- [ ] **Step 3: Run full backend, full frontend, build, `docker compose config -q`, `git diff --check`.**
- [ ] **Step 4: Commit `docs(materials): document M5 materials and safety`.**
