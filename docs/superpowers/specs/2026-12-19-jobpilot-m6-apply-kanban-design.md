# M6 Semi-automatic Application and Kanban Design

## Goal

Let the user turn matched jobs into tracked applications on a kanban board and
"semi-automatically" apply: generate/prepare the materials, record the
application, and open the job page for the user to submit themself. The system
never submits forms automatically and never bypasses anti-bot/CAPTCHA.

## Scope

- `Application` + `ApplicationEvent` models capturing a per-job application and
  its status timeline.
- Status workflow: `saved -> preparing -> applied -> interviewing -> offer`
  with `rejected`/`archived` terminal-ish branches.
- Per-user, idempotent application creation from a job; status change with
  timeline event; notes.
- "Prepare application" assist: ensure tailored resume + greeting materials
  exist, move the application to `preparing`, and return the job URL and the
  prepared materials. The user opens the URL and pastes/submits themself.
- Kanban board UI grouped by status with status moves, notes, and open link.

Out of scope (later): extra site adapters (M7), release polish (M8).
Explicitly out of scope: automatic form submission, anti-bot bypass, credential
or CAPTCHA circumvention.

## Data model

`backend/app/models.py`:

`Application` (table `applications`):
- id, user_id FK indexed, job_id FK indexed, resume_id FK indexed (nullable),
- status: str in `saved|preparing|applied|interviewing|offer|rejected|archived`
- notes: str (bounded, default "")
- applied_at: datetime|null (set when first entering applied)
- created_at, updated_at
- UniqueConstraint(user_id, job_id) - one application per user+job; recreating
  updates the existing row.
- Index(user_id, status) for board grouping.

`ApplicationEvent` (table `application_events`):
- id, application_id FK indexed, kind: str, note: str (bounded),
- sequence: int (per application, 1-based, contiguous), created_at
- UniqueConstraint(application_id, sequence)

Migration: one Alembic revision (both tables, constraints, indexes, symmetric
downgrade); parity test green.

## Status rules

`backend/app/applications/status.py`:
- `ALLOWED_STATUSES` set as above.
- `can_transition(old, new) -> bool`: allow any move among the board statuses
  except re-opening from `archived` back to `applied`/`offer` without going
  through `preparing` (keep it simple, documented); always allow moving to
  `archived`/`rejected`. Invalid status -> 422.
- Entering `applied` from a non-applied status sets `applied_at` if empty.

## Repository + engine

`backend/app/applications/repository.py`:
- `create_or_get(user_id, job_id, resume_id)` idempotent on (user,job);
- `get_application(user_id, id)`, `list_applications(user_id, status?,
  limit, offset)`, `update_status(user_id, id, new_status, note)`,
  `update_notes(user_id, id, notes)`, `delete_application(user_id, id)`;
- each status change appends an `ApplicationEvent` with the next contiguous
  sequence, atomically; user-scoped; fixed behavior under unique collisions.

`backend/app/applications/service.py`:
- `prepare_application(session, user, job, resume, *, use_llm)`:
  ensure tailored_resume and greeting `Material`s exist for (user, job, resume)
  (call materials engine deterministically/with LLM per flag if missing),
  create/get the Application, move it to `preparing` (event), return the job
  URL and prepared material payloads. Read-only with respect to the external
  site: it never navigates or submits.

## API

`backend/app/routers/applications.py` (prefix `/api`, bearer auth, user-scoped):
- `POST /api/applications` body `{job_id, resume_id?}` -> ApplicationOut 200
  (create or return existing for user+job; validates job/resume ownership, 404).
- `POST /api/applications/prepare` body `{job_id, resume_id?, use_llm?}` ->
  `{application, job_url, materials}` (semi-auto assist; sync `def`).
- `GET /api/applications` query `{status?, limit, offset}` -> paginated
  `{items,total,limit,offset}`; `GET /api/applications/{id}` -> ApplicationOut
  (includes events) ; `PATCH /api/applications/{id}` body
  `{status?, notes?}` -> ApplicationOut; `DELETE /api/applications/{id}` -> 204.
- ApplicationOut allow-list: id, job_id, resume_id, status, notes, applied_at,
  created_at, updated_at, and a compact job summary (id, title, company, city,
  url, site) plus optional score if a MatchReport exists. No raw job fields,
  LLM keys, or credentials. Fixed safe errors (400/401/404/422).
- Cross-user/absent -> 404. Invalid status -> 422.

## Frontend

- `frontend/src/api/applications.ts`: typed client.
- New page `frontend/src/pages/Applications.tsx`: kanban columns for the status
  set; cards show job title/company/score, a status selector/!move buttons, an
  editable notes field, "准备投递" (prepare) and an "打开岗位" link (target
  _blank, rel noopener). Route /applications + nav link.
- All rendered as text; no dangerouslySetInnerHTML; no token in URLs; no
  automatic submission or site navigation from the app besides an explicit
  user-clicked link.
- Component tests (Vitest) mock the network: render board from applications,
  move status (PATCH), edit notes, prepare action shows materials, open link.

## Global constraints / safety

- Every Application/ApplicationEvent row carries ownership via user_id; every
  route is user-scoped; cross-user returns 404. Test with two users.
- No automatic submission, no anti-bot/CAPTCHA bypass, no credential handling;
  the job URL is only returned/opened by explicit user action.
- Status changes append exactly one contiguous timeline event; idempotent
  creation never duplicates rows for the same user+job.
- Job/material text is untrusted data; never rendered as HTML; bounded fields.
- Reuse existing materials/matching services; no new secret store.

## Acceptance

- Prepare assist creates tailored materials if missing, sets status preparing,
  records an event, returns job URL + materials, and performs no network call to
  the site.
- Status moves append one contiguous event and update applied_at on first
  applied; invalid status -> 422.
- One application per (user, job); recreate is idempotent.
- Cross-user create/get/update/delete -> 404.
- Full backend + frontend tests and build green; Alembic parity green.
