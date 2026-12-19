# Task 4 Report: DB-backed worker, leases, checkpoints, and deduplication

## Implemented

- Added `CrawlRepository` with atomic claim/lease operations, stale lease recovery, legal pause/resume/cancel transitions, lease renewal/release, sequenced events, and transactional page persistence.
- Each committed page upserts normalized Jobs and writes its checkpoint, progress, stats, and event in one database transaction. Job identity is scoped by user and site, using `external_id` when present and `dedupe_hash` otherwise.
- Added `CrawlEngine` for injected adapters/browser contexts, bounded sequential detail work, checkpoint resume, lease heartbeats, fixed safe adapter/session errors, and page-boundary pause/cancel behavior. It retains `MAX_CARDS_PER_PAGE`, strips URL queries/fragments, and bounds/sanitizes structured raw values so HTML/cookie fields are not persisted.
- Completed the worker executable path: `main()` builds the production repository/provider/Boss adapter engine and delegates to `run_forever`; an injected engine remains supported for tests, and direct `run_worker()` with no engine returns cleanly for the existing Task 3 test contract.
- Added fake-adapter/browser tests for lease exclusivity and recovery, legal transitions, page transaction rollback, event sequence, external-ID/hash upserts, pause/cancel boundaries, in-flight resume ownership, checkpoint resume, overflow, safe errors, raw-data handling, and worker delegation.

## Verification

- TDD RED: focused test collection failed because `app.crawler.engine` did not yet exist.
- TDD RED regression: the in-flight pause/resume test failed before the lease-preserving resume transition was implemented (`[1, 2]` pages read instead of `[1, 2, 3]`).
- Focused: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests/test_crawler_engine.py -q` — **15 passed**.
- Full backend: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests -q` — **159 passed**.

## Concerns

- The browser service currently exposes readiness/login flow helpers but no remote context endpoint. The production worker therefore uses `BrowserSessionProvider` directly and requires the browser profile directory to be shared/configured consistently with the browser service.
- No real recruitment site, browser, or live database was used in tests; all crawler tests use fake adapters and contexts as required.

## Review fix round 1

Verified the eight review findings against the working tree at `bd39f10` and added three coverage tests for gaps (no production behavior changed; all eight were already implemented correctly in the prior uncommitted round).

| # | Finding | How addressed | Covering test(s) |
|---|---|---|---|
| a | Lease expiry enforced in renew/commit/stop/finish | `renew_lease` requires `lease_until > now`; `commit_page` raises `RuntimeError("Crawler lease was lost.")` when the lease is null/expired; `stop_at_boundary` returns `"lost"`; `finish_task` returns `False`. | `test_expired_worker_cannot_commit_page` (commit), `test_expired_lease_blocks_renew_stop_and_finish` (renew/stop/finish, added) |
| b | Atomic event sequence + CAS-ish task transitions under concurrency | `_lock_task` issues a no-op `UPDATE` (SQLite write lock) plus `SELECT ... FOR UPDATE`; `_append_event` computes `max(sequence)+1` in the same transaction under that lock; `_transition` re-checks status after locking; `claim_next_task` uses a conditional `UPDATE` with a `rowcount` check. | `test_concurrent_task_controls_keep_state_and_event_sequences_consistent` |
| c | `release_lease` requeues so the task is reclaimable | A `running` task becomes `queued`, `worker_id`/`lease_until` are cleared, and a `queued` event is appended, so another worker can claim it. | `test_release_lease_requeues_running_task` |
| d | Canonical URL strips userinfo/query/fragment | `_canonical_url` rebuilds the authority from `hostname[:port]` (dropping userinfo) and emits empty query and fragment. | `test_repository_canonical_url_drops_userinfo_query_and_fragment` |
| e | Raw sanitizer rejects HTML and token/cookie-like values, including innocuous keys | `_safe_value` drops any string value matched by `_HTML_VALUE` or `_SENSITIVE_VALUE` (`Bearer`/`Basic`, JWT, `sid=`/`session=`/`auth=`/`token=`/`cookie=`), regardless of the key name, in addition to the sensitive-key filter. | `test_page_commit_upserts_jobs_checkpoint_progress_and_sequenced_event` (HTML `description` and `Bearer` `note` values dropped) |
| f | `adapter.check_login` invoked after context open; expired/needs-login pauses safely | `CrawlEngine.run_once` calls `adapter.check_login(context)` immediately after `get_context`; `EXPIRED`/`NEEDS_LOGIN` route to `pause_for_session` (status `paused`, `SESSION_EXPIRED`), `ERROR` finishes as `failed`/`SESSION_UNAVAILABLE`, then the context is closed. | `test_expired_session_is_paused_safely_before_search`, `test_needs_login_session_pauses_safely_before_search` (added) |
| g | Production `build_engine` uses `BrowserServiceSessionProvider` via `BROWSER_SERVICE_URL`; compose wires browser token + shared db | `app.worker.build_engine` constructs `BrowserServiceSessionProvider()`; `browser_remote` reads `BROWSER_SERVICE_URL`/`BROWSER_WORKER_TOKEN`; `.env.example` adds `BROWSER_WORKER_TOKEN`; compose gives `browser`/`worker` `env_file: .env` and shares `./data` (browser also mounts `browser-profiles`), with `BROWSER_SERVICE_URL` set on api/worker. | `test_production_worker_uses_configured_browser_service`, `test_browser_rpc_requires_internal_auth_and_uses_database_session_ref`, `test_remote_provider_sends_no_cookie_or_storage_reference_over_rpc` |
| h | NULL `external_id` + NULL `dedupe_hash` falls back to a hashed dedupe | `commit_page` derives `sha256(title|company|city)` when both identity fields are absent and dedupes on `(user_id, site, external_id IS NULL, dedupe_hash)`. | `test_missing_external_id_and_dedupe_hash_falls_back_to_content_hash` (added), `test_missing_external_id_dedupes_by_hash_per_user_and_site` (provided-hash path) |

### Commands run (from `backend/`)

- `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests/test_crawler_engine.py tests/test_browser_rpc.py -q` → `26 passed in 1.62s`
- `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests -q` → `170 passed in 37.50s`
- `docker compose config -q` (worktree root, temporary empty `.env`, removed afterward) → `compose_exit=0`

### Residual concerns

- The real in-process `BrowserSessionProvider` has no `close_context`, so `CrawlEngine._close_context` is a best-effort no-op for it; only `BrowserServiceSessionProvider` implements it. This is harmless but means the local provider never releases a context per run.
- `BossZhipinAdapter.check_login` keys off `ctx.current_url`. A freshly opened persistent context may sit at `about:blank`, yielding `NEEDS_LOGIN` and pausing as `SESSION_EXPIRED` until the page is on a Boss URL. This behavior is inherited from the Task 3 adapter; this round only wires the invocation and the safe pause path.
- `BROWSER_WORKER_TOKEN` is empty in `.env.example`, so a compose stack copied verbatim starts the worker only after the operator sets a real token (intentional/secure, but affected the smoke setup).
- Concurrency guarantees rely on SQLite write-lock behavior via the no-op `UPDATE`; Postgres uses `SELECT ... FOR UPDATE`, but the combined strategy is only exercised against SQLite in the test suite.

## Review fix round 2 (bd39f10..bbba8db re-review)

Two production-only defects introduced by round 1 were fixed with TDD. Both were masked by the test harness: repository tests used `Session(engine)` (`autoflush=True`) and the engine login tests used a `FakeAdapter` that always returned `READY`.

### NEW-1 — pending ORM changes dropped under `autoflush=False`

- Root cause: `_append_event` re-invoked `_lock_task`, which runs `select(...).populate_existing=True`. Under production `SessionLocal(autoflush=False)`, callers' pending attribute mutations were never flushed before that refresh, so `populate_existing` overwrote them from the database and `commit()` persisted the stale values. Affected `pause`/`cancel`/`resume`/`release_lease` status+worker+lease, `commit_page` checkpoint/progress/stats/lease, and `finish_task` terminal status (inserted jobs still landed).
- Fix: removed the redundant `_lock_task` re-lock inside `_append_event`. Every caller already holds the row lock via an initial `_lock_task`, so the sequence computation still runs under the write lock, but the refresh can no longer discard pending state.
- Test: `test_repository_operations_persist_with_autoflush_disabled` builds a `sessionmaker(..., autoflush=False, expire_on_commit=False)` on a file SQLite engine and, reloading through fresh sessions, asserts `claim_next_task`, `pause_task`, `resume_task`, `release_lease`, `commit_page` (checkpoint `{"page": 2}`, `progress.pages_completed==1`, `stats.jobs_saved==1`, advanced lease) and `finish_task` (`completed`, worker/lease cleared) all persist.
- TDD evidence: against the pre-fix production files the test fails; with the fix it passes.

### NEW-2 — production always paused before search (blank context)

- Root cause: `engine.run_once` calls `adapter.check_login(context)` before any navigation. `BossZhipinAdapter.check_login` keyed off `ctx.current_url`; a fresh persistent context (and the remote `open_context`, which returns `current_url=""`) sits at `about:blank`, so it always returned `NEEDS_LOGIN` and every task paused as `SESSION_EXPIRED` before reading a page.
- Fix: when `current_url` is empty/unrecognized, `check_login` now navigates to a neutral Boss page (`https://www.zhipin.com/web/geek/job`) and only returns `READY` on a positive authenticated marker (`.user-nav .nav-figure`, `.user-nav .figure`, `.user-info`). A successful load that stays logged out → `NEEDS_LOGIN`; a login URL or a navigation/read failure raises the fixed `AdapterError` (engine maps it to `ERROR` → `failed`). No false `READY` is possible from a blank URL.
- Tests: `test_check_login_navigates_blank_context_and_detects_authenticated_marker` (blank → navigates → `READY`), `test_check_login_blank_context_stays_logged_out_after_navigation` (blank → navigates → `NEEDS_LOGIN`), `test_check_login_navigation_failure_raises_fixed_safe_error` (nav failure → safe `AdapterError`); engine-level `test_check_login_fresh_context_authenticated_then_crawls` (crawl proceeds, pages `[1, 2]`, `completed`) and `test_check_login_fresh_context_logged_out_pauses_before_search` (pauses `SESSION_EXPIRED`, reads no pages). Updated `test_login_hooks_use_injected_context_and_return_domain_states` to supply a positive marker for the `READY` case.
- TDD evidence: against the pre-fix `boss.py` these tests fail (no navigation, no marker check, no `AdapterError`); with the fix they pass.

### Commands run (from `backend/`)

- RED confirmation (production files temporarily stashed to `bbba8db`): `... -m pytest tests/test_crawler_engine.py tests/test_boss_adapter.py -q -k "autoflush or check_login_fresh or check_login_navigates or check_login_blank or check_login_navigation"` → `6 failed, 34 deselected in 1.09s`
- Focused: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests/test_crawler_engine.py tests/test_boss_adapter.py tests/test_browser_rpc.py -q` → `43 passed in 1.95s`
- Full: `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe -m pytest tests -q` → `176 passed in 35.41s`
- `docker compose config -q` (worktree root, temporary empty `.env`, removed afterward) → `compose_exit=0`

### Residual concerns (round 2)

- The authenticated markers are heuristics over Boss selectors; a site markup change would flip `check_login` to `NEEDS_LOGIN` (safe pause) rather than a wrong `READY`, but would require a selector update.
- `check_login` now performs one navigation on a fresh context, adding a small per-task startup cost and a network dependency before search begins (a navigation failure correctly fails the task instead of pausing it).
- No live site/browser was exercised; the login logic is validated against fake contexts only.
