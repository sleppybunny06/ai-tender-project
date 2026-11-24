# Plan 1: Backend Foundation and Tender Ingestion

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deployed FastAPI backend that logs users in, stores tenders, and
fills itself twice a day from GeM, CPPP eProcure and Jharkhand e-tender, with a
local-runner fallback if the hosted backend cannot reach the portals.

**Architecture:** One FastAPI service (Docker) on Render or Railway, using
PostgreSQL (Supabase free tier) through SQLAlchemy 2 and Alembic. Jobs run
in-process from a Postgres-backed queue, started by a GitHub Actions cron that
calls a protected endpoint. Portal fetchers are a self-contained package with
pure HTML/JSON parsers, usable from the backend or from a command-line local
runner that posts to an ingest API.

**Tech Stack:** Python 3.11, FastAPI, Uvicorn, SQLAlchemy 2 (async, psycopg 3),
Alembic, pydantic-settings, httpx, BeautifulSoup4 + lxml, PyJWT, pwdlib
(argon2), pytest, pytest-asyncio, respx, Docker.

**Spec:** `docs/superpowers/specs/2026-11-24-tender-phase1-design.md`
(sections 3, 5.1, 5.2, 5.9).

## Roadmap (later plans, written when this one is done)

1. **Backend foundation and tender ingestion** (this plan)
2. Frontend shell on Cloudflare: login, tender list, tender detail (facts only),
   settings/watch list, fetcher status
3. Files: R2 file store with hash de-duplication, upload API, company profile,
   document library, per-tender files, storage meter (+ screens)
4. Chrome extension "Send to Tender App" and active-tender API
5. Document reading pipeline (conversion, rules, Gemini extraction with
   citations, corrections) and the document checklist (+ screens)
6. Annexures: template library, docxtpl filling, draft-from-tender (+ screens)
7. Archive tier (Google Drive or OneDrive, once the client answers)

## Global Constraints

- Python 3.11. Backend code under `backend/`.
- Render free instance is about 512 MB RAM: no ML/OCR libraries in the backend.
- Every core table has `company_id` (FK to `companies`). One company is seeded.
- Secrets only from environment variables, never committed: `DATABASE_URL`,
  `JWT_SECRET`, `CRON_TOKEN`, `RUNNER_TOKEN`, `DIAG_TOKEN`, `PUBLIC_BASE_URL`.
- No public sign-up. Users are created by an admin.
- Crawling: at most twice a day per portal, `CRAWL_DELAY_SECONDS` default `3`
  between requests to the same portal, only tenders still open.
- Never bypass captchas, never decrypt or replay protected portal APIs, never
  scrape paid aggregators. If a portal answers with a captcha page, the
  fetcher stops and reports it.
- All datetimes stored timezone-aware. Portal times are Indian Standard Time
  (`Asia/Kolkata`).
- Money stored as `Numeric(14, 2)` in rupees.
- Tender statuses: `new`, `shortlisted`, `documents_received`, `analysed`,
  `dropped`.
- Portals: `gem`, `cppp`, `jharkhand`, `manual`.
- Access token lifetime 15 minutes, refresh token 7 days.

## Review Focus

1. **Messy amounts and dates** ("NA", blank, "₹ 97,54,441.00", "0.00") must
   parse to a value or `None`, never crash a crawl. *Test in Task 6.*
2. **Portal returns a captcha or error page instead of data.** The run is
   marked failed with a clear message, and no stored tender is changed.
   *Tests in Tasks 6 and 7.*
3. **A re-crawl sees a changed closing date or new documents (corrigendum).**
   The existing tender is updated, never duplicated, and a shortlisted tender
   gets `documents_changed = true`. *Test in Task 4.*
4. **The process restarts mid-job.** A job locked for more than 15 minutes is
   picked up again, and re-running a crawl creates no duplicates. *Test in
   Task 8.*
5. **GeM timestamps end in `Z` but are Indian wall-clock times** (the GeM page
   displays them with `getUTC*`). `2026-11-26T18:00:00Z` means 26 Nov 2026,
   18:00 IST. *Test in Task 6.*

---

## File Structure

```
backend/
  pyproject.toml            dependencies, pytest config
  Dockerfile                production image (uvicorn)
  docker-compose.dev.yml    local Postgres for dev and tests
  alembic.ini
  alembic/                  migrations
  app/
    main.py                 FastAPI app, lifespan (starts job runner)
    config.py               Settings (pydantic-settings)
    db.py                   async engine, session dependency, Base
    cli.py                  `python -m app.cli create-admin ...`
    models.py               all ORM models (small enough for one file)
    auth/
      security.py           hash/verify password, issue/verify JWT
      deps.py               current_user, require_admin, token-header guards
      routes.py             /auth/*, /users
    activity.py             log_activity()
    tenders/
      schemas.py            TenderIn, TenderOut, TenderFilters, ...
      service.py            upsert_tenders(), list/get/create/status
      routes.py             /tenders, /ingest/tenders
    watchlist/routes.py     /watchlist
    jobs/
      queue.py              enqueue(), claim_next(), finish(), fail()
      runner.py             background loop + keep-awake
      crawl.py              run_crawl(source) using sources + upsert
      routes.py             /jobs/crawl (cron), /crawl-runs
    diag/routes.py          /diag/portals
  sources/                  portal fetchers, no app imports
    base.py                 TenderRecord dataclass, SourceError, CaptchaError
    parsing.py              parse_inr(), parse_nic_datetime(), parse_gem_datetime()
    gem.py                  parse_gem_response(), GemFetcher
    nic.py                  parse_org_list(), parse_org_tenders(),
                            parse_detail(), parse_home_latest(), NicFetcher
    runner_cli.py           local runner: fetch and POST to /ingest/tenders
  tests/
    conftest.py             test DB, app client, auth helpers
    fixtures/               saved real portal responses (public data)
    ...one test file per module
.github/workflows/
  backend-ci.yml            run tests on push
  crawl.yml                 cron twice daily -> POST /jobs/crawl
docs/deploy.md              Render/Railway/Supabase setup, local runner setup
```

---

### Task 1: Backend skeleton and portal reachability check

The first deliverable answers the riskiest question in the spec: can the hosted
backend reach the portals at all?

**Files:**
- Create: `backend/pyproject.toml`, `backend/Dockerfile`, `backend/app/main.py`,
  `backend/app/config.py`, `backend/app/diag/routes.py`, `backend/tests/test_diag.py`,
  `docs/deploy.md`

**Interfaces:**
- Produces: `Settings` in `app/config.py` with fields `database_url: str`,
  `jwt_secret: str`, `cron_token: str`, `runner_token: str`, `diag_token: str`,
  `public_base_url: str = ""`, `crawl_delay_seconds: float = 3.0`,
  `crawl_user_agent: str = "Mozilla/5.0 (compatible; TenderApp/0.1)"`,
  `cors_origins: list[str] = []`; `get_settings() -> Settings` (cached).
- Produces: `GET /health` → `{"status": "ok"}`.
- Produces: `GET /diag/portals` (header `X-Diag-Token`) → JSON list of
  `{"portal": str, "url": str, "ok": bool, "status": int | None,
  "bytes": int, "elapsed_ms": int, "marker_found": bool, "error": str | None}`.

- [ ] **Step 1: Write failing tests** in `tests/test_diag.py`:
  `test_health_ok` (200, `{"status":"ok"}`); `test_diag_requires_token`
  (no header → 401); `test_diag_reports_each_portal` using respx to mock
  `https://bidplus.gem.gov.in/all-bids` (body containing `all-bids-data`),
  `https://eprocure.gov.in/eprocure/app?page=FrontEndTendersByOrganisation&service=page`
  and the same path on `https://jharkhandtenders.gov.in/nicgep/app` (bodies
  containing `FrontEndTendersByOrganisation`); assert three entries,
  portals `gem`, `cppp`, `jharkhand`, all `ok` and `marker_found` true;
  `test_diag_reports_timeout` (respx raises `httpx.ConnectTimeout` for GeM →
  `ok` false, `error` non-empty, other portals still reported).
- [ ] **Step 2: Run** `cd backend && .venv/Scripts/python -m pytest tests/test_diag.py -v`
  Expected: FAIL (module not found).
- [ ] **Step 3: Implement** settings, app with `/health`, and
  `diag/routes.py`: one `httpx.AsyncClient` (timeout 20 s, the configured user
  agent), plain GET of each URL, marker check, and a GeM data check: extract
  the CSRF token with regex `'csrf_bd_gem_nk':\s*'([0-9a-f]+)'` and POST
  `/all-bids-data` with the payload shape used in Task 6, recording whether
  `response.response.numFound` is present. The token is compared with
  `secrets.compare_digest`.
- [ ] **Step 4: Run tests.** Expected: PASS.
- [ ] **Step 5: Dockerfile** (python:3.11-slim, non-root user, `uvicorn
  app.main:app --host 0.0.0.0 --port ${PORT:-8000}`). Verify:
  `docker build -t tender-api backend && docker run --rm -p 8000:8000 -e DATABASE_URL=x -e JWT_SECRET=x -e CRON_TOKEN=x -e RUNNER_TOKEN=x -e DIAG_TOKEN=t tender-api`,
  then `curl localhost:8000/health` → `{"status":"ok"}`.
- [ ] **Step 6: Write `docs/deploy.md`** section "Deploy the backend" (Render:
  new Web Service from repo, root `backend`, Docker, region Singapore, env vars
  listed above; Railway equivalent).
- [ ] **Step 7: Commit** `feat(backend): skeleton, health and portal diagnostics`.
- [ ] **Step 8: Decision gate (the freelancer).** Deploy to Render, call
  `GET /diag/portals` with the token, and record the result in
  `docs/deploy.md` under "Portal reachability (date)". If any portal fails
  from the host, Task 9's local runner becomes the production crawl path for
  that portal (set `CRAWL_MODE_<PORTAL>=runner`, see Task 8).

### Task 2: Database, models and migrations

**Files:**
- Create: `backend/app/db.py`, `backend/app/models.py`, `backend/alembic.ini`,
  `backend/alembic/env.py`, `backend/alembic/versions/0001_initial.py`,
  `backend/docker-compose.dev.yml`, `backend/tests/conftest.py`,
  `backend/tests/test_models.py`

**Interfaces:**
- Produces: `Base`, `engine`, `get_session()` (async generator dependency) in
  `app/db.py`.
- Produces in `app/models.py` (all with `id: UUID` primary key,
  `created_at`/`updated_at` timestamps):
  - `Company(name: str)`
  - `User(company_id, email: str unique, password_hash: str, name: str,
    role: str = "member" ["admin"|"member"], is_active: bool = True)`
  - `Tender(company_id, portal: str, portal_ref: str, title: str,
    reference_no: str | None, authority: str | None, organisation_chain: str | None,
    ministry: str | None, department: str | None, location: str | None,
    pincode: str | None, category: str | None, contract_type: str | None,
    covers: int | None, value_inr: Decimal | None, emd_inr: Decimal | None,
    emd_exempt: bool | None, tender_fee_inr: Decimal | None,
    published_at, closing_at, opening_at: datetime | None,
    bid_validity_days: int | None, work_period_days: int | None,
    portal_url: str | None, expected_documents: list[str] (JSONB, default []),
    raw: dict (JSONB), status: str = "new", documents_changed: bool = False)`
    with unique constraint `(company_id, portal, portal_ref)` and indexes on
    `closing_at`, `status`.
  - `WatchItem(company_id, kind: str ["keyword"|"gem_category"|"nic_org"],
    portal: str | None, value: str)`, unique `(company_id, kind, portal, value)`
  - `CrawlRun(company_id, source: str, mode: str ["hosted"|"runner"],
    started_at, finished_at: datetime | None, status: str
    ["running"|"succeeded"|"failed"], found: int, created: int, updated: int,
    error: str | None, warnings: list[str] (JSONB, default []))`
  - `Job(kind: str, payload: dict, status: str ["queued"|"running"|"done"|"failed"],
    attempts: int = 0, run_after: datetime, locked_at: datetime | None,
    error: str | None)`
  - `ActivityLog(company_id, user_id: UUID | None, action: str,
    entity_type: str, entity_id: UUID | None, details: dict)`
- Produces in `tests/conftest.py`: fixtures `session` (fresh schema per test
  run, transaction rolled back per test), `company`, `client` (httpx
  `AsyncClient` on the app with `get_session` overridden), `admin_user`,
  `member_user`, `auth_headers(user) -> dict`.
- Migration `0001_initial` also inserts the one company named from env
  `COMPANY_NAME` (default `"Company"`).

- [ ] **Step 1: Dev database.** `docker-compose.dev.yml` with `postgres:16`,
  port `5433:5432`, db `tender`, plus a `tender_test` database. Start:
  `docker compose -f backend/docker-compose.dev.yml up -d`.
- [ ] **Step 2: Write failing tests** `tests/test_models.py`:
  `test_tender_unique_per_portal_ref` (inserting the same
  `(company_id, portal, portal_ref)` twice raises `IntegrityError`);
  `test_expected_documents_defaults_empty_list`;
  `test_watch_item_unique`.
- [ ] **Step 3: Run** `.venv/Scripts/python -m pytest tests/test_models.py -v`. Expected: FAIL.
- [ ] **Step 4: Implement** `db.py`, `models.py`, Alembic (async env) and
  `0001_initial`. Tests create the schema with `alembic upgrade head` against
  `tender_test` (env `TEST_DATABASE_URL`, default
  `postgresql+psycopg://postgres:postgres@localhost:5433/tender_test`).
- [ ] **Step 5: Run tests.** Expected: PASS. Also run
  `.venv/Scripts/alembic upgrade head` against the dev DB: succeeds.
- [ ] **Step 6: Commit** `feat(backend): database models and initial migration`.

### Task 3: Auth, users and activity log

**Files:**
- Create: `backend/app/auth/security.py`, `backend/app/auth/deps.py`,
  `backend/app/auth/routes.py`, `backend/app/activity.py`, `backend/app/cli.py`,
  `backend/tests/test_auth.py`

**Interfaces:**
- Produces: `hash_password(p: str) -> str`, `verify_password(p: str, h: str) -> bool`,
  `create_tokens(user_id: UUID) -> TokenPair(access_token, refresh_token, token_type="bearer")`,
  `decode_token(token: str, expected_type: Literal["access","refresh"]) -> UUID`.
- Produces dependencies: `current_user -> User` (401 if missing/invalid/inactive),
  `require_admin -> User` (403 if not admin),
  `require_header_token(header: str, setting: str)` factory used for
  `X-Cron-Token`, `X-Runner-Token`, `X-Diag-Token` (constant-time compare).
- Produces routes: `POST /auth/login {email, password} -> TokenPair`,
  `POST /auth/refresh {refresh_token} -> TokenPair`, `GET /auth/me -> UserOut`,
  `POST /users` (admin) `{email, name, password, role} -> UserOut`,
  `GET /users` (admin) `-> list[UserOut]`,
  `PATCH /users/{id}` (admin) `{name?, role?, is_active?, password?}`.
- Produces: `log_activity(session, *, company_id, user_id, action, entity_type, entity_id=None, details=None) -> None`.
- Produces CLI: `python -m app.cli create-admin --email E --name N --password P`.

- [ ] **Step 1: Write failing tests** `tests/test_auth.py`:
  `test_login_returns_tokens`; `test_login_wrong_password_401` (same error
  message for unknown email and wrong password); `test_inactive_user_cannot_login`;
  `test_me_requires_token`; `test_refresh_issues_new_pair`;
  `test_access_token_rejected_as_refresh`; `test_member_cannot_create_user_403`;
  `test_admin_creates_user_and_activity_logged` (an `ActivityLog` row with
  `action="user.created"`); `test_duplicate_email_409`;
  `test_no_public_signup_route` (`POST /auth/register` → 404).
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the modules above. Emails stored lower-cased.
  `UserOut` never includes `password_hash`.
- [ ] **Step 4: Run tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(backend): login, tokens, admin user management, activity log`.

### Task 4: Tender storage, API and upsert

**Files:**
- Create: `backend/sources/base.py`, `backend/app/tenders/schemas.py`,
  `backend/app/tenders/service.py`, `backend/app/tenders/routes.py`,
  `backend/tests/test_tenders.py`

**Interfaces:**
- Produces in `sources/base.py` (no app imports, so the local runner can ship
  alone): `@dataclass TenderRecord` with exactly the `Tender` content fields
  from Task 2 (`portal`, `portal_ref`, `title` required; the rest optional;
  `expected_documents: list[str]`; `raw: dict`), plus
  `class SourceError(Exception)` and `class CaptchaError(SourceError)`, and
  the common source contract every fetcher (and the future Tenderbook
  connector) implements:
  `@dataclass WatchSpec(keywords: list[str], gem_categories: list[str], nic_orgs: dict[str, list[str]])`,
  `@dataclass FetchResult(records: list[TenderRecord], warnings: list[str])`,
  `class TenderSource(Protocol): name: str; async def fetch(self, watch: WatchSpec, known: dict[str, datetime | None]) -> FetchResult`
  where `known` maps the portal refs already stored to their closing dates.
- Produces in `tenders/schemas.py`: `TenderIn` (pydantic mirror of
  `TenderRecord`), `TenderOut` (adds `id`, `status`, `documents_changed`,
  timestamps), `TenderFilters(portal?, status?, q?, authority?, closing_from?,
  closing_to?, value_min?, value_max?, page=1, page_size=50 (max 200))`,
  `TenderPage(items: list[TenderOut], total: int, page: int, page_size: int)`,
  `ManualTenderIn` (title, reference_no, authority, closing_at, value_inr,
  emd_inr, portal_url; portal forced to `manual`, `portal_ref` generated),
  `StatusChange(status)`.
- Produces in `tenders/service.py`:
  `upsert_tenders(session, company_id: UUID, records: list[TenderIn]) -> UpsertResult(created: int, updated: int)`
  — insert new; for existing rows overwrite content fields with non-`None`
  incoming values (never blank out a value with `None`), merge `raw`, and if
  `expected_documents` gains names not seen before and status is not `new` or
  `dropped`, set `documents_changed = True`. Never changes `status`.
  Also `list_tenders(session, company_id, filters) -> TenderPage` (default
  order: `closing_at` ascending, nulls last; `q` matches title, reference_no,
  authority case-insensitively), `get_tender(...) -> Tender | None`,
  `create_manual_tender(...) -> Tender`, `change_status(...) -> Tender`.
- Produces routes (all need `current_user`): `GET /tenders` (query =
  `TenderFilters`) `-> TenderPage`, `GET /tenders/{id}`, `POST /tenders`
  (`ManualTenderIn`), `PATCH /tenders/{id}/status` (`StatusChange`; logs
  activity `tender.status_changed`). `POST /ingest/tenders`
  (`X-Runner-Token`; body `{"source": str, "records": list[TenderIn]}`)
  `-> UpsertResult`, and it writes a `CrawlRun` with `mode="runner"`.

- [ ] **Step 1: Write failing tests** `tests/test_tenders.py`:
  `test_upsert_creates_then_updates_not_duplicates` (same portal_ref twice,
  closing date changed → one row, new closing date, result `created=1` then
  `updated=1`); `test_upsert_does_not_blank_existing_value` (second record has
  `value_inr=None` → value kept); `test_new_documents_flag_shortlisted_only`
  (shortlisted tender + new expected doc → `documents_changed` true; a `new`
  tender with the same change → false); `test_list_filters_and_pagination`
  (portal, status, q, value range, closing range, `total` correct);
  `test_manual_tender_created_with_portal_manual`;
  `test_status_change_logged`; `test_invalid_status_422`;
  `test_ingest_requires_runner_token`; `test_ingest_upserts_and_records_run`.
- [ ] **Step 2: Run** them. Expected: FAIL.
- [ ] **Step 3: Implement** the modules. Upsert uses
  `INSERT ... ON CONFLICT (company_id, portal, portal_ref) DO UPDATE` for
  speed, or select-then-update, whichever keeps the "never blank out" and
  `documents_changed` rules readable.
- [ ] **Step 4: Run tests.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(backend): tender storage, listing API and upsert`.

### Task 5: Watch list API

**Files:**
- Create: `backend/app/watchlist/routes.py`, `backend/tests/test_watchlist.py`

**Interfaces:**
- Produces: `GET /watchlist -> list[WatchItemOut]`, `POST /watchlist
  {kind, portal?, value} -> WatchItemOut` (value trimmed; 409 on duplicate;
  `portal` required and in `cppp|jharkhand` when `kind="nic_org"`),
  `DELETE /watchlist/{id}` → 204. Activity logged for add/remove.
- Produces: `load_watchlist(session, company_id) -> WatchSpec` (from
  `sources/base.py`, Task 4) used by Tasks 8 and 9.

- [ ] **Step 1: Write failing tests**: add/list/delete round trip;
  duplicate → 409; `nic_org` without portal → 422; `load_watchlist` groups
  NIC orgs by portal.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(backend): watch list`.

### Task 6: GeM source

**Files:**
- Create: `backend/sources/parsing.py`, `backend/sources/gem.py`,
  `backend/tests/fixtures/gem_ongoing.json`, `backend/tests/fixtures/gem_page.html`,
  `backend/tests/test_parsing.py`, `backend/tests/test_gem.py`

Fixtures: copy the real responses saved during the 2026-11-24 spike
(`gem_ongoing_bids.json` → `gem_ongoing.json`; `gem.html` → `gem_page.html`).
They are public bid listings.

**Interfaces:**
- Produces in `sources/parsing.py`:
  `parse_inr(text: str | None) -> Decimal | None` (strips `₹`, `Rs.`,
  commas, spaces; `"NA"`, `""`, `"-"`, `None` → `None`; `"0"`/`"0.00"` →
  `Decimal("0.00")`),
  `parse_nic_datetime(text: str | None) -> datetime | None`
  (`"01-Dec-2026 11:00 AM"` → aware IST datetime; `"NA"`/blank → `None`),
  `parse_gem_datetime(text: str | None) -> datetime | None` (treats the
  value's wall-clock as IST, ignoring the `Z`).
- Produces in `sources/gem.py`:
  `parse_gem_response(data: dict) -> list[TenderRecord]` (portal `gem`;
  `portal_ref` = `b_bid_number[0]`; `title` = `b_category_name[0]`;
  `ministry`, `department` from `ba_official_details_minName[0]` /
  `ba_official_details_deptName[0]`; `published_at`/`closing_at` from
  `final_start_date_sort`/`final_end_date_sort`; `covers` = 1 if
  `ba_is_single_packet[0] == 1` else 2; `portal_url` =
  `https://bidplus.gem.gov.in/showbidDocument/{b_id[0]}`; quantity, b_id,
  high-value flag kept in `raw`; any field may be missing),
  `class GemFetcher(client: httpx.AsyncClient, delay: float, max_pages: int = 20)`
  implementing `TenderSource` (`name = "gem"`): `async fetch(watch, known) -> FetchResult`
  using `watch.keywords` and `watch.gem_categories`; "known" below means a
  key of `known`. No keywords → empty result with the warning
  "no GeM keywords in watch list".
  Request: GET `/all-bids` for the CSRF token (regex as in Task 1; missing
  token → `SourceError`), then for each keyword POST `/all-bids-data` with
  form fields `payload` = JSON
  `{"page": n, "param": {"searchBid": keyword, "searchType": "fullText"},
  "filter": {"bidStatusType": "ongoing_bids", "byType": "all",
  "highBidValue": "", "byEndDate": {"from": "", "to": ""},
  "sort": "Bid-Start-Date-Latest"}}` and `csrf_bd_gem_nk` = token.
  Stop a keyword when a page is empty, every ref on it is known, or
  `max_pages` is reached. If `gem_categories` is non-empty, keep only records
  whose title contains one of them (case-insensitive). De-duplicate across
  keywords. Sleep `delay` between requests. A non-JSON response, or
  `code != 200` → `SourceError`; a body containing "captcha" →
  `CaptchaError`.

- [ ] **Step 1: Write failing tests** `tests/test_parsing.py`:
  `parse_inr("97,54,441") == Decimal("9754441")`,
  `parse_inr("₹ 1,95,100.00") == Decimal("195100.00")`, `parse_inr("NA") is None`,
  `parse_inr("") is None`, `parse_inr("0.00") == Decimal("0.00")`;
  `parse_nic_datetime("01-Dec-2026 11:00 AM")` equals
  `datetime(2026,12,1,11,0,tzinfo=ZoneInfo("Asia/Kolkata"))`,
  `parse_nic_datetime("NA") is None`;
  `parse_gem_datetime("2026-11-26T18:00:00Z")` equals
  `datetime(2026,11,26,18,0,tzinfo=ZoneInfo("Asia/Kolkata"))`.
- [ ] **Step 2: Write failing tests** `tests/test_gem.py`:
  `test_parse_fixture` (10 records; first has `portal_ref == "GEM/2026/R/776140"`,
  `title == "M5 CHIP BASED LAPTOP,A19 PRO CHIP SMARTPHONE"`,
  `ministry == "Ministry of Defence"`, `department == "Department of Military Affairs"`,
  `closing_at` 26 Nov 2026 18:00 IST, `portal_url` ending `/showbidDocument/10209429`);
  `test_parse_tolerates_missing_fields`; with respx:
  `test_fetch_stops_at_known_refs` (page 1 new, page 2 all known → exactly 2
  POSTs for that keyword); `test_fetch_dedupes_across_keywords`;
  `test_category_filter`; `test_missing_csrf_raises_source_error`;
  `test_captcha_page_raises_captcha_error`.
- [ ] **Step 3: Run** both files. Expected: FAIL.
- [ ] **Step 4: Implement** `parsing.py` and `gem.py`. The tests pass
  `delay=0`.
- [ ] **Step 5: Run.** Expected: PASS.
- [ ] **Step 6: Commit** `feat(sources): GeM bid list fetcher and parsers`.

### Task 7: NIC (GePNIC) source for CPPP and Jharkhand

**Files:**
- Create: `backend/sources/nic.py`, `backend/tests/test_nic.py`,
  fixtures `backend/tests/fixtures/nic_home.html`, `nic_org_list.html`,
  `nic_org_tenders.html`, `nic_detail.html`

Fixtures: copy from the spike (`jharkhandtenders.gov.in.home.html`,
`jh_org2.html`, `jh_orglist.html`, `jh_detail.html`).

**Interfaces:**
- Produces in `sources/nic.py`:
  - `NIC_PORTALS = {"cppp": "https://eprocure.gov.in/eprocure/app",
    "jharkhand": "https://jharkhandtenders.gov.in/nicgep/app"}`
  - `@dataclass OrgRow(name: str, count: int, href: str)`;
    `parse_org_list(html: str) -> list[OrgRow]`
  - `@dataclass ListRow(published_at, closing_at, opening_at, title: str,
    reference_no: str | None, tender_id: str | None, organisation_chain: str,
    detail_href: str | None)`;
    `parse_org_tenders(html: str) -> list[ListRow]` (the title cell is
    `[title] [reference][tender_id]`)
  - `parse_home_latest(html: str) -> list[ListRow]` (home "latest tenders"
    rows: title link, reference, closing, opening)
  - `parse_detail(html: str) -> dict` with keys `tender_id`, `reference_no`,
    `title`, `work_description`, `organisation_chain`, `value_inr`, `emd_inr`,
    `emd_exempt`, `tender_fee_inr`, `category`, `contract_type`, `covers`,
    `bid_validity_days`, `work_period_days`, `location`, `pincode`,
    `authority`, `published_at`, `closing_at`, `opening_at`,
    `expected_documents` (list of file names from the NIT and work-item
    document tables)
  - `class NicFetcher(portal: str, client: httpx.AsyncClient, delay: float)`
    implementing `TenderSource` (`name` = the portal key):
    `async fetch(watch, known) -> FetchResult` using `watch.nic_orgs[portal]`.
    One cookie session; GET the home page (latest table) and the
    Tenders-by-Organisation page; for each watched org (case-insensitive exact
    match on name; unmatched names go into `FetchResult.warnings`, not
    errors) open its list; for each row open the detail page only if its
    `tender_id` is not in `known` **or** its closing date differs from
    `known[tender_id]`;
    build `TenderRecord(portal=portal, portal_ref=tender_id, ...)` with
    `portal_url` = the portal's Tenders-by-Organisation page URL. Home-page
    rows are followed to their detail page under the same rule. Sleep
    `delay` between requests. A page containing the captcha form where data
    was expected → `CaptchaError`; HTTP errors → `SourceError`.

- [ ] **Step 1: Write failing tests** `tests/test_nic.py` against fixtures:
  `test_parse_org_list` (43 rows; first `OrgRow(name="BCD EinC", count=17, ...)`);
  `test_parse_org_tenders` (17 rows; first has `tender_id == "2026_BCD_121399_1"`,
  `reference_no == "BCD/Div.No.-1, Ranchi/51/ 2026-27"`, title starting
  `"Renovation of Boundary Wall"`, `closing_at` 1 Dec 2026 11:00 IST,
  organisation chain `"BCD EinC||BCD CE||BCD SE CHOTANAGPUR||BCD EE, RANCHI-1"`);
  `test_parse_detail` (`value_inr == Decimal("9754441")`,
  `emd_inr == Decimal("195100")`, `tender_fee_inr == Decimal("10000")`,
  `emd_exempt is False`, `covers == 2`, `bid_validity_days == 30`,
  `work_period_days == 30`, `location == "Ranchi"`, `pincode == "834001"`,
  `category == "Civil Works - Buildings"`, `expected_documents` contains
  `"Tendernotice_1.pdf"`, `"F-2-51.pdf"`, `"BOQ_164278.xls"`);
  `test_parse_home_latest` (rows with titles and closing dates);
  respx-based: `test_fetch_only_opens_new_or_changed_details`;
  `test_captcha_page_raises`; `test_unmatched_org_is_warning_not_error`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** with BeautifulSoup + lxml. Field extraction on the
  detail page works by label → next cell (e.g. the cell after
  "EMD Amount in ₹"), not by position, so a missing row doesn't shift others.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(sources): NIC GePNIC fetcher for CPPP and Jharkhand`.

### Task 8: Job queue, crawl jobs and cron trigger

**Files:**
- Create: `backend/app/jobs/queue.py`, `backend/app/jobs/runner.py`,
  `backend/app/jobs/crawl.py`, `backend/app/jobs/routes.py`,
  `backend/tests/test_jobs.py`; Modify: `backend/app/main.py` (lifespan starts
  and stops the runner), `backend/app/config.py` (add
  `crawl_mode_gem|cppp|jharkhand: Literal["hosted","runner"] = "hosted"`,
  `job_poll_seconds: float = 5`, `job_stale_minutes: int = 15`,
  `job_max_attempts: int = 3`).

**Interfaces:**
- Produces in `queue.py`: `enqueue(session, kind: str, payload: dict, run_after: datetime | None = None) -> Job`,
  `claim_next(session) -> Job | None` (`SELECT ... WHERE status='queued' AND
  run_after <= now() OR (status='running' AND locked_at < now() - stale)
  ORDER BY run_after FOR UPDATE SKIP LOCKED LIMIT 1`; sets `running`,
  `locked_at`, `attempts += 1`), `finish(session, job)`,
  `fail(session, job, error: str)` (back to `queued` with `run_after` = now +
  `2^attempts` minutes until `job_max_attempts`, then `failed`).
- Produces in `crawl.py`: `JOB_KIND_CRAWL = "crawl"`;
  `async run_crawl(session, company_id: UUID, source: Literal["gem","cppp","jharkhand"]) -> CrawlRun`
  — loads the `WatchSpec` and the `known` map for that portal, runs the
  matching `TenderSource`, upserts, writes a `CrawlRun` (`succeeded` with
  counts and the fetcher's warnings, or `failed` with the error text;
  a `CaptchaError` message says the portal showed a captcha). Sources whose
  crawl mode is `runner` are skipped with a `CrawlRun` noting "handled by
  local runner".
- Produces in `runner.py`: `JobRunner` with `start()` / `stop()`; a loop that
  claims and runs jobs, sleeping `job_poll_seconds` when idle. While a job is
  running and `public_base_url` is set, it GETs `{public_base_url}/health`
  every 5 minutes so the free host does not put the service to sleep.
- Produces routes: `POST /jobs/crawl` (`X-Cron-Token`; body optional
  `{"sources": [...]}`, default all three) → enqueues one crawl job per
  source, returns the job ids; `POST /crawl-runs` (any logged-in user, "run
  now") → same; `GET /crawl-runs?limit=50` (logged in) →
  newest first.
- Produces: `.github/workflows/crawl.yml`, schedule `30 1,10 * * *` (07:00 and
  16:00 IST), `curl -fsS -X POST "$API_URL/jobs/crawl" -H "X-Cron-Token: $CRON_TOKEN"`
  with `API_URL` and `CRON_TOKEN` from repository secrets, plus
  `workflow_dispatch`.

- [ ] **Step 1: Write failing tests** `tests/test_jobs.py`:
  `test_claim_next_skips_future_jobs`; `test_stale_running_job_is_reclaimed`
  (job `running` with `locked_at` 20 minutes ago is claimed again);
  `test_fail_backs_off_then_marks_failed`;
  `test_run_crawl_success_records_counts` (fetcher monkeypatched to return 2
  records → `CrawlRun.created == 2`); `test_rerun_creates_no_duplicates`;
  `test_captcha_marks_run_failed_and_leaves_tenders` (existing tender
  unchanged); `test_runner_mode_source_skipped`;
  `test_cron_endpoint_requires_token`; `test_cron_enqueues_three_jobs`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Each job runs in its own session; exceptions call
  `fail()`; the runner never crashes the app.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(backend): job queue, crawl jobs and cron trigger`.

### Task 9: Local runner

The fallback for portals that refuse the hosted backend (Task 1, step 8).

**Files:**
- Create: `backend/sources/runner_cli.py`, `backend/tests/test_runner_cli.py`;
  Modify: `backend/app/tenders/routes.py` (add `GET /ingest/known-refs?portal=`
  with `X-Runner-Token` → `{portal_ref: closing_at}` and
  `GET /ingest/watchlist` → the `WatchSpec` from Task 5; `/ingest/tenders`
  also accepts `warnings: list[str]` and stores them on the `CrawlRun`),
  `docs/deploy.md`.

**Interfaces:**
- Consumes: `GemFetcher`, `NicFetcher`, `/ingest/tenders`.
- Produces: `python -m sources.runner_cli --api https://... --token T --sources cppp jharkhand`
  (token also from env `RUNNER_TOKEN`): fetch the watch list and known refs
  from the API, run the fetchers locally, POST the records in batches of 100
  to `/ingest/tenders`, print a one-line summary per source, exit code 0 on
  success and 1 if any source failed.

- [ ] **Step 1: Write failing tests** with respx mocking both the API and the
  portals: `test_runner_posts_batches_of_100`; `test_runner_exit_code_on_failure`;
  `test_known_refs_endpoint_requires_token`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** The CLI only imports from `sources/`, `httpx` and
  the standard library, so it can be copied to the client's PC with a small
  `requirements-runner.txt` (`httpx`, `beautifulsoup4`, `lxml`).
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Docs.** In `docs/deploy.md`, "Local runner on Windows":
  install Python, `pip install -r requirements-runner.txt`, and a Task
  Scheduler entry running the CLI at 07:00 and 16:00.
- [ ] **Step 6: Commit** `feat(sources): local runner fallback`.

### Task 10: CI, CORS and deployment

**Files:**
- Create: `.github/workflows/backend-ci.yml`; Modify: `backend/app/main.py`
  (CORS from `cors_origins`), `docs/deploy.md`.

- [ ] **Step 1: Write failing test** `test_cors_allows_configured_origin_only`
  (allowed origin gets `access-control-allow-origin`; another origin doesn't).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: CI workflow:** on push and PR, a Postgres 16 service, install,
  `alembic upgrade head`, `pytest -q`. Verify by pushing a branch: the
  workflow passes.
- [ ] **Step 6: Deploy docs complete:** Supabase project and `DATABASE_URL`
  (use the session pooler URL), Render env vars, `alembic upgrade head` as the
  pre-deploy command, `python -m app.cli create-admin`, GitHub secrets
  `API_URL` and `CRON_TOKEN` for `crawl.yml`.
- [ ] **Step 7: End-to-end check (the freelancer):** deploy, create the admin,
  add one keyword and one Jharkhand organisation to the watch list via
  `POST /watchlist`, trigger `crawl.yml` by hand, then `GET /crawl-runs` shows
  succeeded runs and `GET /tenders` returns real tenders.
- [ ] **Step 8: Commit** `chore: CI, CORS and deployment docs`.
