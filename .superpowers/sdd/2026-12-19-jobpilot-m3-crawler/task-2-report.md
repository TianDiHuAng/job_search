# Task 2 Report: Adapter protocol and Boss parser

Implemented the `SiteAdapter` and injected `BrowserContext` protocols, safe fixed-message adapter errors, and a local-data Boss Zhipin adapter in `backend/app/crawler/adapters/`. The adapter parses search cards and details into the existing crawler domain types, canonicalizes Boss URLs and external IDs, normalizes salary/experience/degree fields, bounds text fields, filters raw output to structured allowlisted fields, and provides login hooks plus page/checkpoint handling. No database writes or real Boss requests are used.

Tests are in `backend/tests/test_boss_adapter.py` and use only an in-memory fake context.

Verification:

- Initial focused test run failed at collection because the adapter package was not implemented yet.
- Focused adapter suite: `9 passed`.
- Full backend suite: `128 passed`.

No known concerns.
