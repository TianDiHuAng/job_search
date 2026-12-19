# Task 6 Report — Minimal job-pool frontend

**Status:** COMPLETE
**Date:** 2026-12-19
**Branch/worktree:** `jobpilot-m3`

## Summary

Implemented the M3 minimal job-pool frontend against the existing backend
crawler APIs (Tasks 1–5, unmodified).

New files:
- `frontend/src/api/crawler.ts` — typed client for site sessions / login,
  preferences, crawl-task create/list/detail/pause/resume/cancel, the SSE event
  stream (authenticated `fetch` reader with `Last-Event-ID` replay and a polling
  fallback), and paginated job queries. Types mirror the backend payloads; no
  `raw` field is modeled or rendered.
- `frontend/src/pages/JobPool.tsx` — session status (Boss), search/preference
  form (target roles, cities, salary, job type, experience, degree, remote,
  max pages), crawl-task creation, live progress (pages/jobs) with pause /
  resume / cancel limited to legal states, safe fixed error messages, and a
  paginated/filterable job list rendered as React text nodes only.
- `frontend/src/pages/JobPool.test.tsx` — 5 Vitest + Testing Library component
  tests: job list rendering (incl. XSS-as-text), create task, pause/resume,
  completion event handling, polling fallback. Network is fully mocked.

Modified files:
- `frontend/src/App.tsx` — added protected route `/jobs` → `JobPool`.
- `frontend/src/pages/ResumeList.tsx` — added "岗位池" navigation link.

## Security / correctness notes

- SSE auth uses `getStoredToken()` and sets `Authorization: Bearer <token>` on a
  `fetch` streaming reader. The JWT is never placed in a URL / `EventSource`.
- No raw HTML (`dangerouslySetInnerHTML`) and no credentials/storage refs are
  rendered; all external text is emitted as escaped React text.
- Terminal detection covers `completed` / `failed` / `cancelled`; a stream that
  errors or closes before terminal falls back to polling `GET /api/crawl-tasks/{id}`.
- Pause/resume/cancel only render for legal states; server 409/404 details are
  surfaced as safe messages with fixed fallbacks.

## Verification (exact commands + results)

Run from `E:\ai_project\something\.worktrees\jobpilot-m3\frontend` with the
bundled Node/pnpm (`node …\node.exe`, `pnpm.mjs`).

1. Focused — `pnpm test -- JobPool`
   ```
   Test Files  8 passed (8)
        Tests  30 passed (30)
   ```
   The 5 `src/pages/JobPool.test.tsx` tests pass. (TDD: first run failed with
   `Failed to resolve import "./JobPool"`, confirming the RED state.)

2. Full suite — `pnpm test`
   ```
   Test Files  8 passed (8)
        Tests  30 passed (30)
   TEST_EXIT=0
   ```

3. Production build — `pnpm run build` (runs `tsc --noEmit && vite build`)
   ```
   ✓ 106 modules transformed.
   dist/assets/index-Cubytpdq.js   291.50 kB │ gzip: 93.32 kB
   ✓ built in 1.28s
   BUILD_EXIT=0
   ```

## Concerns

- pnpm emits a benign warning that pre-run install scripts (esbuild) were
  skipped and it generated a stray `frontend/pnpm-lock.yaml`; that artifact was
  deleted (the repo tracks `package-lock.json`). `node_modules` was already
  present and all commands succeeded.
- The page intentionally does not auto-subscribe to a pre-existing active task
  on mount (avoids surprise connections); creating/resuming starts the stream.
  A real worker is required for live event emission, but the client/fallback
  logic is fully covered by mocked tests.
- Backend was not modified.
