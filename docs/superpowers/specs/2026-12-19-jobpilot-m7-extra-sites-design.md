# M7 Liepin and Shixiseng Adapters Design

## Goal

Extend the crawler to two more job sites - 猎聘 (Liepin) and 实习僧
(Shixiseng) - reusing the existing `SiteAdapter` protocol, headed-browser
session boundary, worker/engine, and job APIs. Each new adapter parses local
page HTML into the canonical `JobCard`/`JobDetail`/`JobRecord` shapes; tests use
fixtures and never contact the real sites.

## Scope

- Add `SiteId.LEIPIN = "liepin"` and `SiteId.SHIXISENG = "shixiseng"` so
  supported-site validation, session listing, and task creation accept them.
- Implement `LeipinAdapter` and `ShixisengAdapter` implementing
  `check_login/begin_login/search/fetch_detail/normalize` like the Boss adapter.
- Register both adapters in the worker engine adapter map.
- Extend the browser-service navigation host allowlist to the new sites.
- Job-pool UI: choose a site, show per-site session status, and create/label
  tasks per site.
- Tests parse bundled fixtures (no network), assert canonical normalization,
  protocol compliance, per-site engine dispatch, and host-allowlist behavior.

Out of scope: live-site verification, anti-bot/CAPTCHA bypass (never), release
polish (M8).

## Adapter protocol (unchanged)

From `backend/app/crawler/adapters/base.py`: `site_id`, `display_name`,
`check_login(ctx)`, `begin_login(ctx)`, `search(ctx, params, checkpoint)`,
`fetch_detail(ctx, card)`, `normalize(card, detail)`. Adapters receive a
`BrowserContext` facade (`current_url/goto/query_all/text/attribute`) and never
touch the database.

## Site registry

`backend/app/crawler/sites.py` (new): a single source of truth
`SITE_REGISTRY: dict[str, SiteMeta]` mapping site id -> `{display_name,
login_url, allowed_hosts}` for `boss`, `liepin`, `shixiseng`.
- `worker.build_engine` builds the adapter map from this registry (or an
  explicit map consistent with it).
- `browser_api` navigation allowlist derives from `allowed_hosts` across the
  registry instead of a hard-coded zhipin set.
- `routers/crawler._SUPPORTED_SITES` already derives from `SiteId`; adding the
  enum members is sufficient, and a test pins registry keys == SiteId values.

## Adapters

`backend/app/crawler/adapters/leipin.py` and `.../shixiseng.py`:
- `site_id`/`display_name` constants.
- `check_login`: if `ctx.current_url` is empty/unrecognized, navigate to the
  site's neutral authenticated page from the registry and evaluate a bounded,
  read-only authenticated marker; return READY only on a positive marker,
  NEEDS_LOGIN when logged out after load, fixed safe error on navigation/read
  failure. No URL-only READY.
- `search`: navigate the search URL built from `CrawlParams` (keywords/cities/
  page), parse card elements into `JobCard` (external_id/url/title/company/city/
  salary_text/raw allowlist), respect `MAX_CARDS_PER_PAGE`, return `SearchPage`
  with page checkpoint and `has_more`.
- `fetch_detail`: parse experience/degree/jd/tags into `JobDetail`.
- `normalize`: map card+detail to canonical `JobRecord`
  (salary_min/max/unit, exp_level, degree_level, tags, url canonicalized with
  query/fragment/userinfo stripped, dedupe_hash omitted -> repository derives).
- All text bounded; raw page HTML/cookies never stored or returned; fixed safe
  `AdapterError` codes (per-site prefix) with no page content.

## Browser navigation allowlist

`browser_api` `goto` must allow only `https` and hostnames in the union of
`allowed_hosts` from `SITE_REGISTRY` (boss: zhipin.com; liepin: liepin.com;
shixiseng: shixiseng.com, incl. `www.` variants). Everything else -> 400 fixed.

## API / session behavior

- `create_crawl_task`, `GET /api/site-sessions`, and login routes accept the new
  site ids via `_SUPPORTED_SITES` (derived from `SiteId`); invalid site -> fixed
  400.
- No schema change: `Job.site` / `SiteSession.site` remain strings; canonical
  fields reused.

## Frontend

- JobPool site selector lists all supported sites (from a constant mirroring the
  registry); switching site shows that site's session status and creates tasks
  for the chosen site. Adapter-specific nothing in UI (generic fields).
- Component tests: switching site sends `site` in session/task calls; labels
  update; error fallback safe.

## Global constraints / safety

- No CAPTCHA bypass, no anti-bot circumvention, no headless site crawling, no
  cookie/storage/raw HTML in responses or logs.
- Fixtures only in tests; no real recruitment-site network calls.
- Canonical URL strips userinfo/query/fragment; raw is structured allowlisted.
- User isolation unchanged (Jobs/SiteSessions scoped by user_id).

## Acceptance

- `SiteId` has boss/liepin/shixiseng; registry keys match; unknown site -> 400.
- Each adapter normalizes fixture cards/details into canonical `JobRecord`
  (salary/exp/degree/tags, canonical URL, bounded text) and passes protocol
  checks; `check_login` never returns READY from URL alone.
- Engine dispatches the correct adapter per task site (fake contexts).
- Browser `goto` allows only registry hosts (rejects others with 400).
- Full backend + frontend tests and build green.
