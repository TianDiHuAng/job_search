# Task 1: Site registry, SiteId extension, host allowlist, engine wiring

## Delivered

- `backend/app/crawler/types.py`
  - `SiteId` now has `BOSS="boss"`, `LEIPIN="liepin"`, `SHIXISENG="shixiseng"`.
- `backend/app/crawler/sites.py` (new)
  - `SiteMeta` frozen dataclass: `display_name`, `login_url`, `allowed_hosts`.
  - `SITE_REGISTRY: dict[str, SiteMeta]` — single source of truth keyed by every
    `SiteId` value (`boss`, `liepin`, `shixiseng`).
    - boss: `https://www.zhipin.com/web/user/?ka=header-login`,
      hosts `{www.zhipin.com, zhipin.com}`
    - liepin: `https://www.liepin.com/`, hosts `{www.liepin.com, liepin.com}`
    - shixiseng: `https://www.shixiseng.com/`,
      hosts `{www.shixiseng.com, shixiseng.com}`
  - `allowed_hosts() -> frozenset[str]` — union of all entry hosts.
  - `adapter_keys() -> tuple[str, ...]` — registry keys for the worker adapter map.
  - Imports only `app.crawler.types`; **no adapter imports**, so no import cycle.
- `backend/app/worker.py`
  - `adapter_classes()` — site-id -> adapter-class, owns the class mapping so the
    registry stays adapter-free. Lazily imports each adapter module; a module
    that has not landed yet (`ModuleNotFoundError` for that exact module) is
    skipped, while real import errors inside an existing module propagate.
    Boss is wired now; `leipin`/`shixiseng` join automatically when their Task
    2/3 modules land — no registry or engine change needed.
  - `build_adapter_map(factories)` — strict helper: instantiates one adapter per
    registry key and raises a clear `RuntimeError` if any supported site is
    missing, so a gap fails at wiring time.
  - `build_adapters()` — production map for every registry site whose adapter
    module exists.
  - `build_engine()` now passes `build_adapters()` instead of the hard-coded
    `{"boss": BossZhipinAdapter()}`.
- `backend/app/crawler/browser_api.py`
  - `goto` allowlist now uses `allowed_hosts()` from `sites.py` (https only,
    hostname in the union) instead of the hard-coded `{www.zhipin.com, zhipin.com}`.
- `backend/tests/test_sites_registry.py` (new) — 10 tests covering every item
  below.

## TDD evidence

- Red: new `tests/test_sites_registry.py` failed at collection with
  `ModuleNotFoundError: No module named 'app.crawler.sites'` before
  implementation.
- Green after implementing the four source files.

## Test coverage added

- `SiteId` exposes boss/liepin/shixiseng.
- `set(SITE_REGISTRY) == {site.value for site in SiteId}`; `adapter_keys()` mirrors
  registry keys.
- Each registry entry has a display name, https login URL, and hosts.
- `allowed_hosts()` equals the union across entries and includes
  `zhipin.com`/`liepin.com`/`shixiseng.com`.
- Worker adapter map keys equal registry keys when every adapter is available
  (injected fake classes); `build_adapter_map({})` raises; production
  `build_adapters()` contains `boss` and stays within registry keys.
- Browser `goto` accepts https URLs on registry hosts (zhipin/liepin/shixiseng)
  and rejects http, unknown hosts, and suffix tricks (`zhipin.com.evil.example`)
  with 400 — all via fakes, no network.
- `routers.crawler._SUPPORTED_SITES == {site.value for site in SiteId}`;
  `_require_site` accepts liepin/shixiseng and rejects unknown with 400.

## Verification

- Focused: `python -m pytest tests/test_sites_registry.py -q` — **10 passed**.
- Crawler-related suite (sites registry, browser rpc, engine, crawler api/models,
  smoke contract, boss adapter, browser provider) — **121 passed**.
- Full backend: `python -m pytest -q` — **439 passed** in 120.67s.
- Tests run with `E:\ai_project\something\jobpilot\backend\.venv\Scripts\python.exe`.

## Concerns

- Worker adapter map currently covers `boss` only; it will equal the full
  registry key set once the Task 2 (Leipin) and Task 3 (Shixiseng) adapters
  land. The equality guarantee is enforced and tested via `build_adapter_map`
  with a complete factory map, so a later missing registration fails loudly
  rather than silently dropping a site.
- `browser.BrowserSessionProvider._LOGIN_URLS` still only knows `boss`; that is
  the login-flow provider (not the `goto` allowlist) and is out of Task 1 scope —
  Tasks 2/3 will add per-site login URLs.
- No adapters/UI added here, per the task scope.

## Commit

`feat(crawler): add site registry for multiple sites`
