# Task 5 Report: Authenticated crawler/session/job APIs and SSE

## Implemented

- Added `backend/app/routers/crawler.py` with bearer-authenticated, per-user routes:
  - `GET /api/site-sessions`, `POST /api/site-sessions/{site}/login`, `GET /api/site-sessions/{site}/login/{flow_id}`.
  - `GET /api/preferences`, `PUT /api/preferences`.
  - `POST /api/crawl-tasks`, `GET /api/crawl-tasks`, `GET /api/crawl-tasks/{id}`.
  - `POST /api/crawl-tasks/{id}/pause|resume|cancel`.
  - `GET /api/crawl-tasks/{id}/events` (SSE).
  - `GET /api/jobs`, `GET /api/jobs/{id}`.
- Every handler resolves the caller via the existing `get_current_user` dependency and scopes all reads/writes by `user_id`; another user's task/session/preference/job is uniformly `404` (no status probing).
- Session login uses the injectable browser provider (`begin_login`/`get_login_flow`/`storage_ref_for_flow`). On `ready`, the opaque storage reference is persisted only in `SiteSession.storage_ref`; login responses and session listings never include `storage_ref`, cookies, or raw browser state. `GET /api/site-sessions` synthesizes a `needs_login` entry for supported sites without a row.
- Task control delegates to `CrawlRepository.pause_task/resume_task/cancel_task` — no state machine was re-implemented. Task creation validates a `ready` session, rejects a duplicate active (`queued`/`running`) task per user/site, and maps concurrent `IntegrityError` to a fixed `409`.
- SSE: authorized by the existing `Authorization: Bearer` header (fetched by the browser; no JWT in URL/query), authorized against the specific task owner, emits `id:`/`event:`/`data:` frames, honors `Last-Event-ID` (with a non-secret `last_event_id` query fallback), replays only later sequences, polls for live events, and closes on terminal status.
- Job list supports `site`, `title`, `company`, `location` (case-insensitive substring) with `limit`/`offset` and a `total`. `raw` is never returned; responses carry only normalized fields.
- Fixed, safe error messages for unsupported site, session-not-ready, active-task conflict, invalid transition, absent login flow, absent task/job, and browser unavailability.
- Wired `crawler.router` into `backend/app/main.py`.

## Status codes chosen

- `201` task created; `200` for reads/transitions/login.
- `400` unsupported site; `401` missing/invalid bearer; `404` absent or other-user resources/login flow; `409` session not ready, duplicate active task, or illegal transition; `503` browser provider unavailable.

## Verification

- TDD RED: `tests/test_crawler_api.py` failed at collection (`ModuleNotFoundError: app.routers.crawler`).
- Focused: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests/test_crawler_api.py -q` — **13 passed**.
- Full backend: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests -q` — **189 passed**.
- `docker compose config -q` (worktree root, temporary `.env` copied from `.env.example`, removed afterward) — **exit 0**.
- OpenAPI build smoke check: all crawler paths registered; `create_app().openapi()` succeeds.

## Concerns

- The default `get_browser_provider()` constructs the real `BrowserSessionProvider`; a production login call therefore needs a headed Chromium/Playwright runtime, as designed. Tests override the dependency with a fake provider.
- The SSE loop holds the request-scoped DB session and polls every 0.5s until terminal; this is simple and correct for M3 but keeps one connection per open stream. A short-lived per-poll session could be substituted later if stream concurrency grows.
- `GET /api/site-sessions` returns only the single supported site (`boss`); extending `SiteId` automatically extends the listing.
- No real recruitment site, browser, or live DB was used; provider behavior is exercised via a fake.

## Review fix round 1 (new commit, not amended into 8b94528)

### I1 — bounded SSE lifetime, heartbeats, per-poll sessions

- Added module-level `SseLimits` dataclass and `sse_limits` default (`poll_interval=0.5`, `heartbeat_interval=15`, `idle_timeout=30`, `max_lifetime=300`). Tests override `crawler_module.sse_limits` with tiny values, so limits are injectable without patching logic.
- The stream no longer holds the request-scoped `Session`. Authorization/owner check uses a short-lived session, and each poll opens and closes its own session via the new `get_session_factory` dependency (`SessionLocal` by default; overridden in tests). DB reads run through `asyncio.to_thread` so the event loop is not blocked.
- The generator now closes on: terminal task status (after a final drain so events committed with the terminal transition are still delivered), an idle timeout when no new events arrive and the task is not terminal (`event: idle`), or a max total lifetime (`event: timeout`). It emits `: keep-alive` comment frames on a `heartbeat_interval` cadence while waiting. `Last-Event-ID` replay, terminal close, polling for live events, and per-task owner authorization are unchanged; no cross-user leak (the owner check still runs before the stream starts).

### M1 — login flow bound to its issued site

- Added an optional `site` field to the `LoginFlow` dataclass (backward compatible) and populated it in `BrowserSessionProvider.begin_login`/`get_login_flow`.
- `read_site_login` now rejects a flow id whose `flow.site` differs from the path `{site}` with the fixed `404` `Login flow not found.`, before any session row is read or marked ready.

### M2 — bounded filters and salary range

- `CrawlParamsIn.filters` is validated by a `field_validator`: JSON-serialized size ≤ `_FILTERS_MAX_BYTES` (8192), nesting depth ≤ `_FILTERS_MAX_DEPTH` (5), ≤100 keys/items per container, and ≤2000-char string values. Oversized/deep blobs return `422`.
- `PreferenceIn` has a `model_validator` rejecting inverted ranges (`salary_min > salary_max`) with `422`.

### Tests added

- `test_login_flow_is_bound_to_its_issued_site` (M1 mismatch → 404, same flow OK under its own site).
- `test_create_task_rejects_oversized_or_deep_filters` (deep + oversized → 422, small blob → 201).
- `test_preference_rejects_inverted_salary_range` (inverted → 422, valid → 200).
- `test_sse_non_terminal_stream_ends_after_idle_timeout` (non-terminal stream ends without hanging; `event: idle`).
- `test_sse_emits_keepalive_heartbeats_and_bounded_lifetime` (`: keep-alive` frames and `event: timeout` close).
- Existing `test_sse_replays_only_events_after_last_event_id` and `test_sse_without_last_event_id_replays_all_and_hides_other_users` still pass (replay + terminal close + isolation).

### Deferred minors (recorded, not fixed this round)

- **M3** — provider singleton concurrency: `get_browser_provider()` lazily constructs one process-wide provider without a lock; concurrent first calls could race. Deferred.
- **M4** — error_message truncation: stored `error_message` is not length-clamped at the API/model boundary (repository events clamp messages; error fields rely on fixed constants). Deferred.
- **M5** — events replay LIMIT: SSE replay queries all events after `Last-Event-ID` without a `LIMIT`; a very large event history is read at once. Deferred.
- **M6** — extra test coverage: auth on pause/resume/cancel/login-GET/job-detail, `raw`-absent on job detail, `site` filter, and concurrent `IntegrityError` path. Deferred.

### Commands run (from `backend/`)

- Focused: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests/test_crawler_api.py -q` → **18 passed in 11.35s**.
- Full backend: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests -q` → **194 passed in 46.82s**.
- `docker compose config -q` (worktree root, temporary `.env`, removed afterward) → **exit 0**; `git diff --check` → exit 0.

### Residual concerns (round 1)

- `asyncio.to_thread` runs each poll's synchronous DB work off the event loop; under high stream counts this consumes the default thread-pool, which is preferable to blocking the loop but still a shared resource.
- The idle timeout intentionally closes long-quiet but running streams; the client is expected to reconnect with `Last-Event-ID` or fall back to polling (per design).

## Review fix round 2 (new commit, not amended)

### F1 — SSE request-scoped session held for the whole stream

- Root cause: `stream_crawl_task_events` depended on `Depends(get_current_user)`, which transitively depends on `Depends(get_session)`. FastAPI keeps a `yield` dependency's session open until the `StreamingResponse` finishes, so one pooled DB connection was held for the entire stream (up to `max_lifetime`).
- Fix: added a lightweight `get_stream_user_id` dependency. It uses `HTTPBearer(auto_error=False)`, decodes the bearer token with `app.security.decode_token`, applies the same `sub` parsing/`WWW-Authenticate` 401 rules as `get_current_user`, and verifies the user exists with a session opened and closed immediately (`with session_factory() as session: ...`) before returning the integer id. It depends only on `get_session_factory` (a session-free callable), never on `get_session`.
- `stream_crawl_task_events` no longer declares `Depends(get_session)` or `Depends(get_current_user)`; it takes `user_id: int = Depends(get_stream_user_id)` plus `session_factory` and uses only short-lived sessions for the owner check and each poll. The per-task owner `404` check is unchanged. All existing SSE replay/terminal/isolation/idle tests remain green, and the route-specific 401 behavior is unchanged.

### Tests added

- `test_sse_route_dependency_graph_has_no_request_scoped_session` — inspects the endpoint's `Depends` defaults and asserts `get_session`/`get_current_user` are absent, `get_stream_user_id`/`get_session_factory` are present, and that `get_stream_user_id` itself does not depend on `get_session`.
- `test_sse_auth_rejects_bad_token_and_unknown_user` — a malformed Authorization header and a structurally valid token whose `sub` has no user both return `401` via the short-lived existence check.

### Commands run (from `backend/`)

- Focused: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests/test_crawler_api.py -q` → **20 passed in 12.03s**.
- Full backend: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests -q` → **196 passed in 53.25s**.
- `docker compose config -q` (worktree root, temporary `.env`, removed afterward) → **exit 0**; `git diff --check` → exit 0.

### Residual concerns (round 2)

- The 401 contract is duplicated in `get_stream_user_id` (rather than importing the private helper in `app.deps`) to avoid a circular/private dependency; it mirrors the same status/detail/headers exactly.
- The deferred minors M3–M6 from round 1 remain deferred and unfixed.
