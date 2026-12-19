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
