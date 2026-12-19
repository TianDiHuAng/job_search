# M5 Task 5 Report — Documentation and integrated acceptance

## Delivered

- Added `backend/tests/test_materials_contract.py`, a deterministic, no-network,
  HTTP-level contract suite pinning the M5 acceptance criteria:
  - (a) generating a greeting + tailored resume with `use_llm=false` returns 200
    with `engine="rules"`, bounded lengths (greeting/text present, tailored
    `content` a dict with `summary` + `skills`), and `work`/`education`/skills
    copied verbatim from the base resume — no fabricated employer/school/skill.
    Also asserts the cover note stays within its bound.
  - (b) regenerating the same `(user, job, resume, kind)` keeps exactly one
    `Material` row (DB count) and reuses the same id; a different kind is a
    separate row.
  - (c) cross-user generate/get/delete returns the fixed 404 and never mutates the
    owner's row.
  - (d) an LLM failure (bad `base_url` / unusable config) degrades to
    `engine="rules"` with 200, no network call, no 500, and no key leak (warning
    only when a usable config was attempted and failed).
  - (e) `MaterialOut` key set equals the exact allow-list; no raw job data,
    `user_id`, or credentials appear.
  - (f) `DELETE` returns 204 (empty body) then 404 on a repeat delete.
- Updated `README.md` with a new **M5 Tailored materials** section documenting the
  deterministic offline builders, the optional LLM with safe fallback and no key
  exposure, the bounded greeting/cover/summary lengths, the non-fabrication rule,
  idempotent user-scoped materials (unique `user/job/resume/kind`), cross-user 404,
  and the job-pool generate/copy flow; also added an M5 milestone line to the
  intro.

### TDD

- Wrote the contract test first and ran it: `9 passed`. The new tests encode the
  acceptance end-to-end and the existing M5 implementation satisfies them, so no
  backend/frontend logic changes were needed (as instructed).

## Verification

- Backend venv: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe`.
- Focused: `python -m pytest tests/test_materials_contract.py -q` — 9 passed.
- Full backend: `python -m pytest -q` — 381 passed.
- Frontend (npm, Node v24.13.0): `npm run test` — 41 passed (8 files);
  `npm run build` (`tsc --noEmit && vite build`) — built successfully
  (`dist/assets/index-ZzESBMW2.js`, 300.15 kB).
- `docker compose config -q` — exit 0 with a temporary local `.env` copied from
  `.env.example`; the temporary file was removed afterward.
- `git diff --check` — clean.

## Commit

`docs(materials): document M5 materials and safety`

## Concerns

- `docker compose config -q` fails without a `.env` because `docker-compose.yml`
  uses `env_file: .env`; validation therefore uses a temporary `.env` copied from
  `.env.example` (removed immediately). This is a pre-existing repo
  requirement, not a Task 5 change.
- No pnpm is installed in this environment; frontend tests/build were run with the
  repo's npm and existing `node_modules` (equivalent scripts).
