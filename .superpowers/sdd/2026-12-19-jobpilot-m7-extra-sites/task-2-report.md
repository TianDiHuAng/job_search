# Task 2 Report: Liepin adapter with fixtures

Implemented `backend/app/crawler/adapters/leipin.py` (`LeipinAdapter`, `site_id="liepin"`,
`display_name="猎聘"`) mirroring the Boss adapter contract:
`check_login` / `begin_login` / `search` / `fetch_detail` / `normalize`.

- `search` navigates a `CrawlParams`-derived Liepin search URL (`key`/`city`/`page`),
  parses `.job-card` elements into `JobCard` (external_id/url/title/company/city/
  salary_text/raw allowlist), canonicalizes URLs (userinfo/query/fragment stripped,
  host pinned to `www.liepin.com`), respects `MAX_CARDS_PER_PAGE = 100` with a fixed
  `LIEPIN_RESULT_LIMIT` overflow error, and advances a page checkpoint with `has_more`.
- `fetch_detail` parses qualifications (experience + degree), JD, tags and company
  info into `JobDetail`.
- `normalize` maps card+detail to canonical `JobRecord`: `salary_min/max/unit`,
  `exp_level`, `degree_level`, bounded `tags`, canonical `url`, and no `dedupe_hash`
  (repository derives it). All text is bounded; raw output is a structured allowlist.
- `check_login` never returns READY from URL alone: blank/unrecognized contexts are
  navigated to the neutral Liepin page and READY requires a positive authenticated
  marker; logged-out states return NEEDS_LOGIN. Failures raise fixed safe
  `AdapterError` codes (`LIEPIN_PAGE_ERROR` / `LIEPIN_SELECTOR_MISSING`) with no page
  content.

Fixtures: `backend/tests/fixtures/leipin_search.html` and `leipin_detail.html`
(approximated Liepin DOM). `backend/tests/test_leipin_adapter.py` parses those (and
inline overflow HTML) through a `lxml`-backed fake `BrowserContext`; no network.

## Verification

- Focused run failed at collection first (`ModuleNotFoundError: app.crawler.adapters.leipin`).
- Focused adapter suite: `17 passed` (`tests/test_leipin_adapter.py`).
- Full backend suite: `456 passed` (~120s).

Covers: protocol `isinstance`, card + detail parsing, canonical normalization
(salary/exp/degree/tags), canonical URL (userinfo/query/fragment stripped), bounded
text, `MAX_CARDS_PER_PAGE` overflow error, safe fixed errors, and
`check_login` never READY from URL alone + blank→navigate→marker READY vs
logged-out NEEDS_LOGIN.

## Scope

Only the adapter, fixtures, tests, and the adapters package export. No DB/API/frontend
changes; worker/browser wiring intentionally left for Task 3.

## Concerns

None. Task 3 must wire `LeipinAdapter` into the worker adapter map / strict dispatch
(brief explicitly defers this).
