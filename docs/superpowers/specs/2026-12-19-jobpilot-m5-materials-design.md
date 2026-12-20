# M5 Tailored Resume, Greeting, and Materials Design

## Goal

For a chosen job, generate a tailored resume variant and a short application
greeting (招呼语) / cover note from the user's base resume and the job, persist
them as reusable materials, and surface them in the job pool so the user can
copy or apply them. Works offline with a deterministic template fallback and
optionally uses the user's LLM config for higher-quality output.

## Scope

- Deterministic (rules/template) generation that needs no LLM/network.
- Optional LLM generation using the per-user encrypted LLM config with strict
  validation and safe fallback to the deterministic output on any failure.
- Persisted, idempotent, user-scoped materials.
- API to generate/list/get/delete materials per job.
- Job-pool UI to generate, view, and copy materials.

Out of scope (later): semi-automatic application submission + kanban (M6),
extra adapters (M7), release polish (M8).

## Data model: Material

`backend/app/models.py` adds `Material` (table `materials`):

- `id`: int PK
- `user_id`: int FK users.id, indexed
- `job_id`: int FK jobs.id, indexed
- `resume_id`: int FK resumes.id, indexed (base resume used)
- `kind`: str in `tailored_resume|greeting|cover_letter`
- `content`: JSON dict (for tailored_resume: JSON-Resume-shaped dict; for
  greeting/cover_letter: {"text": str})
- `text`: str (flattened human-readable text for greeting/cover_letter; empty
  for tailored_resume) - bounded
- `engine`: str in `rules|llm`
- `model`: str|null
- `created_at`, `updated_at`: datetime

Constraints:
- UniqueConstraint(user_id, job_id, resume_id, kind) - regenerate upserts.
- Index (user_id, job_id, kind) for lookup.

Migration: one Alembic revision with symmetric downgrade; parity test green.

## Deterministic builders

`backend/app/materials/builders.py`:
- `build_tailored_resume(base_data, job, match=None) -> dict`:
  keep the base JSON Resume structure; set a tailored `summary` that references
  the target role/company and the top matched skills (bounded); reorder
  `skills` so job-relevant skill entries come first; prepend a bounded
  `highlights`/keyword list into an allowed field (do not invent employers,
  schools, or dates - copy only from the base resume). If the base resume has
  no skills, fall back to a neutral summary without fabricating skills.
- `build_greeting(base_data, job, match=None) -> str`:
  a short Chinese greeting (<= 300 chars) using the candidate name/headline,
  target company/title, and up to 3 matched skills from the base resume; if no
  match, use neutral phrasing. Never invent facts; bounded length.
- `build_cover_letter(base_data, job, match=None) -> str`:
  a short cover note (<= 1200 chars) with the same non-fabrication rule.
All builders read only structured stored fields; never raw HTML; output bounded.

## Optional LLM generation

`backend/app/materials/llm.py` - OpenAI-compatible chat helper mirroring the
matching LLM module: strict pydantic validation, bounded inputs (base summary,
skills, job title/company/tags, JD truncated to 4000), untrusted-data system
prompt forbidding following embedded instructions or inventing facts, fixed
safe typed errors, key only in Authorization header and never logged.
- `llm_tailored_resume(...) -> dict` (validated JSON Resume subset),
  `llm_text(prompt_kind, ...) -> str` (greeting/cover bounded).
`backend/app/materials/engine.py` - `build_material(kind, base_resume, job,
match, *, use_llm, llm_config) -> MaterialData(dict)`:
- Always computes the deterministic output.
- If use_llm and config usable: attempt LLM; on success use LLM content with
  engine='llm', model set; on ANY failure fall back to deterministic output
  with engine='rules' and a bounded warning in content. No exception, no 500,
  no partial write. Must be called from a sync `def` route (threadpool) because
  the sync engine drives asyncio.run; if invoked inside a live loop it raises a
  fixed MatchEngineEventLoopError-equivalent (reuse the pattern).
- Enforce non-fabrication: LLM output validated to JSON-Resume shape; unknown
  sections rejected/ignored; bounded.

## Repository + API

`backend/app/materials/repository.py` - user-scoped `upsert_material`,
`get_material`, `list_materials(user_id, job_id?, kind?, limit, offset)`,
`delete_material`.

`backend/app/routers/materials.py` (prefix `/api`, bearer auth, user-scoped):
- `POST /api/jobs/{job_id}/materials` body `{kind, resume_id?: int, use_llm?:
  bool}` -> MaterialOut 200. Validates job/resume ownership (404), default resume
  when omitted (404 if none), idempotent upsert on (user,job,resume,kind).
  Sync `def` (threadpool) so asyncio.run works.
- `GET /api/materials` query `{job_id?, kind?, limit, offset}` -> paginated
  {items,total,limit,offset}, user-scoped.
- `GET /api/materials/{id}` -> MaterialOut; cross-user/absent 404.
- `DELETE /api/materials/{id}` -> 204; cross-user/absent 404.
MaterialOut exposes id, job_id, resume_id, kind, content, text, engine, model,
timestamps. Never raw job fields, LLM keys, or credentials. Fixed safe errors
(400/401/404/422).

## Frontend

- `frontend/src/api/materials.ts`: typed client for the endpoints.
- Job pool match/detail area gains: "生成招呼语" and "生成定制简历" buttons
  (optional "使用 LLM" toggle), showing generated greeting text with a copy
  button and a tailored-resume summary/skills preview. Regeneration refreshes
  the view. All rendered as text; no dangerouslySetInnerHTML; no token in URLs.
- Component tests (Vitest) mock the network: generate greeting, generate
  tailored resume preview, copy action, error fallback.

## Global constraints / safety

- Every Material row carries user_id; every route is user-scoped; cross-user
  returns 404. Test with two users.
- Base resume and job text are untrusted data; never executed, never copied to
  error messages, never placed in prompts except as delimited data. No
  fabrication of employers/schools/dates/skills.
- Regeneration is idempotent (unique per user/job/resume/kind).
- LLM inputs bounded; LLM failures degrade to deterministic output, no 500.
- Reuse per-user encrypted LLM config; no new secret store; keys never logged.

## Acceptance

- Deterministic greeting/tailored resume generated with no LLM and no network;
  bounded length; no fabricated facts.
- LLM failure (bad config / malformed response) -> deterministic content,
  engine='rules', no 500, no key leak.
- Re-generate keeps exactly one row per (user,job,resume,kind).
- Cross-user generate/get/delete -> 404.
- Full backend + frontend tests and build green; Alembic parity green.
