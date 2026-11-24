# Plan 2: Frontend Shell

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Next.js web app, deployable to Cloudflare, where the company's staff log in,
browse and filter tenders, shortlist or drop them, add tenders by hand, manage the watch
list and users, and see crawl status. All of it runs against the plan 1 backend.

**Architecture:** Next.js App Router in `frontend/`, built for Cloudflare Workers with the
OpenNext adapter. The browser never holds tokens. Next.js route handlers act as a thin
backend-for-frontend: login stores the backend's access and refresh tokens in httpOnly
cookies, and `/api/backend/*` forwards requests to the FastAPI backend with the access token,
refreshing it once on 401. Pages are client components that fetch through that proxy with SWR.

**Tech Stack:** Next.js 16.4, React 19, TypeScript 5.9, Tailwind CSS 4, SWR,
@opennextjs/cloudflare 1.20 + wrangler 4, Vitest + React Testing Library + jsdom, MSW 2+.

**Spec:** `docs/superpowers/specs/2026-11-24-tender-phase1-design.md` (sections 5.8, 5.9).
**Backend contract:** plan 1 (`docs/superpowers/plans/2026-11-24-plan-1-backend-and-tender-ingestion.md`),
branch `feat/plan-1-backend` (PR #1). Plan 2 branches from it as `feat/plan-2-frontend`.

## Global Constraints

- Frontend code under `frontend/`. Node 24, npm. On this machine run npm from **PowerShell**,
  not Git Bash.
- Pin: `next@16.4.6`, `react@19`, `typescript@5.9.3`, `@opennextjs/cloudflare@1.20.18`,
  `wrangler@4`.
- Tokens never reach browser JavaScript: cookies `ta_access` (max-age 900 s) and `ta_refresh`
  (max-age 604800 s), both `httpOnly`, `sameSite=lax`, `path=/`, and `secure` unless
  `NODE_ENV=development`.
- One server-only environment variable, `BACKEND_URL` (e.g. `https://tender-api.onrender.com`),
  set in `.dev.vars` locally and as a Worker variable in Cloudflare. It is never exposed with
  a `NEXT_PUBLIC_` prefix.
- The proxy forwards only `content-type` and `accept` headers from the browser, and adds
  `Authorization: Bearer <ta_access>`. It refuses backend paths beginning with `ingest/`,
  `jobs/` or `diag/` (404).
- Mutating requests (`POST`, `PATCH`, `PUT`, `DELETE`) to `/api/*` must carry the header
  `X-Requested-With: tender-app`, or they get 403 (CSRF guard). The client helper always
  sends it.
- Times are shown in Indian Standard Time (`Asia/Kolkata`), money in rupees with Indian
  grouping (₹97,54,441), and any missing value as `—`.
- Tender statuses and their labels: `new` "New", `shortlisted` "Shortlisted",
  `documents_received` "Documents received", `analysed` "Analysed", `dropped` "Dropped".
- Portals and their labels: `gem` "GeM", `cppp` "CPPP", `jharkhand` "Jharkhand",
  `manual` "Manual".
- No middleware or `proxy.ts`. Page protection lives in the `(app)` server layout.

## Review Focus

1. **The access token expires mid-session** (15 minutes). The next request refreshes it
   silently and succeeds. If the refresh token has expired too, the user lands on `/login`.
   No raw 401 is shown. *Tests in Tasks 2 and 3.*
2. **The backend is asleep or down** (Render free tier cold start, deploy). The proxy answers
   with a JSON 502, "The server is waking up or unreachable. Try again in a minute.", and
   the page shows it with a Retry button instead of crashing. *Tests in Tasks 2 and 4.*
3. **A tender has no value, EMD or closing date** (common on GeM and NIC). Each shows `—`,
   never `₹NaN` or "Invalid Date". *Tests in Tasks 1 and 4.*
4. **Login is rate-limited** (backend 429 with `Retry-After`). The form says "Too many
   attempts. Try again in N seconds." *Test in Task 3.*
5. **A member opens an admin-only page by URL** (`/settings/users`). They see "Only admins
   can manage users." rather than an error or a blank page. *Test in Task 7.*

---

## File Structure

```
frontend/
  package.json  tsconfig.json  next.config.ts  postcss.config.mjs
  open-next.config.ts  wrangler.jsonc  .dev.vars.example
  vitest.config.ts  vitest.setup.ts
  src/
    app/
      layout.tsx  globals.css              root html, fonts, Tailwind
      login/page.tsx                       login screen
      (app)/layout.tsx                     auth guard + shell (nav, user menu)
      (app)/page.tsx                       redirect to /tenders
      (app)/tenders/page.tsx               list
      (app)/tenders/new/page.tsx           manual entry
      (app)/tenders/[id]/page.tsx          detail
      (app)/settings/watchlist/page.tsx
      (app)/settings/users/page.tsx
      (app)/status/page.tsx                crawl runs
      api/auth/login/route.ts
      api/auth/logout/route.ts
      api/backend/[...path]/route.ts       proxy
    lib/
      backend.server.ts                    cookie names, token exchange, forward + refresh
      api.ts                               client fetch helpers, ApiError, SWR fetcher
      types.ts                             backend shapes
      format.ts                            money, IST dates, closing label
      labels.ts                            status/portal labels
    components/                            Button, Input, Select, Badge, Card, Field,
                                           ErrorPanel, Nav, StatusBadge, ClosingBadge
    features/
      auth/LoginForm.tsx
      tenders/TenderList.tsx  TenderFilters.tsx  TenderDetail.tsx  ManualTenderForm.tsx
      watchlist/WatchlistEditor.tsx
      users/UsersAdmin.tsx
      status/CrawlRuns.tsx
    test/msw.ts                            MSW server + default handlers
  (tests live next to the code as *.test.ts / *.test.tsx)
docs/deploy.md                             + "Deploy the frontend (Cloudflare)"
```

---

### Task 1: Scaffold, tooling and formatting helpers

**Files:**
- Create: everything under `frontend/` from `create-next-app`, plus `vitest.config.ts`,
  `vitest.setup.ts`, `open-next.config.ts`, `wrangler.jsonc`, `.dev.vars.example`,
  `src/lib/format.ts`, `src/lib/labels.ts`, `src/lib/format.test.ts`
- Modify: root `.gitignore` (`frontend/.next`, `frontend/.open-next`, `frontend/.dev.vars`,
  `frontend/.wrangler`)

**Interfaces:**
- Produces in `src/lib/format.ts`:
  - `formatInr(value: string | number | null | undefined): string`. The backend sends
    decimals as strings (`"9754441.00"`), so it accepts both. Output: `"₹97,54,441"`
    (no paise; rounded). `null`, `undefined`, `""` and non-numeric input give `"—"`.
  - `formatIst(iso: string | null | undefined): string`, e.g. `"1 Dec 2026, 11:00 am"`
    (`Intl.DateTimeFormat("en-IN", {timeZone: "Asia/Kolkata", dateStyle: "medium",
    timeStyle: "short"})`). Missing or invalid input gives `"—"`.
  - `closingLabel(iso: string | null | undefined, now?: Date): {text: string; tone: "closed" | "urgent" | "soon" | "open" | "unknown"}`.
    Missing date → `{text: "No closing date", tone: "unknown"}`. Past → `"Closed"`/`closed`.
    Under 24 h → `"Closes today"`/`urgent`. Under 3 days → `"Closes in N days"`/`soon`.
    Otherwise `"Closes in N days"`/`open`. N is whole days, rounded down, at least 1.
- Produces in `src/lib/labels.ts`: `STATUS_LABELS: Record<TenderStatus, string>`,
  `PORTAL_LABELS: Record<Portal, string>`, values from Global Constraints; `TenderStatus`
  and `Portal` are exported from `types.ts` (Task 3 fills in the rest of that file).

- [ ] **Step 1: Scaffold.** In PowerShell from the repo root:
  `npx create-next-app@16.4.6 frontend --ts --tailwind --eslint --app --src-dir --import-alias "@/*" --use-npm --no-turbopack`,
  then in `frontend/`:
  `npm i swr` and
  `npm i -D typescript@5.9.3 vitest @vitejs/plugin-react jsdom @testing-library/react @testing-library/user-event @testing-library/jest-dom msw @opennextjs/cloudflare@1.20.18 wrangler@4`.
  Add scripts: `"test": "vitest run"`, `"preview": "opennextjs-cloudflare build && opennextjs-cloudflare preview"`,
  `"deploy": "opennextjs-cloudflare build && opennextjs-cloudflare deploy"`.
- [ ] **Step 2: Cloudflare config.** `open-next.config.ts` exports
  `defineCloudflareConfig()`. `wrangler.jsonc` has name `tender-app`, `main`
  `.open-next/worker.js`, `compatibility_flags: ["nodejs_compat"]`, a recent
  `compatibility_date`, and assets `.open-next/assets`. `.dev.vars.example` holds
  `BACKEND_URL=http://localhost:8000`. In `next.config.ts`, call
  `initOpenNextCloudflareForDev()` (OpenNext's documented dev hook).
- [ ] **Step 3: Vitest config.** jsdom environment, `@` alias to `src`, setup file
  importing `@testing-library/jest-dom/vitest` and starting/resetting/closing the MSW
  server from `src/test/msw.ts` (an empty handler list for now, `onUnhandledRequest: "error"`).
- [ ] **Step 4: Write failing tests** `src/lib/format.test.ts`:
  `formatInr("9754441.00") === "₹97,54,441"`, `formatInr(195100) === "₹1,95,100"`,
  `formatInr(null) === "—"`, `formatInr("abc") === "—"`;
  `formatIst("2026-12-01T05:30:00Z") === "1 Dec 2026, 11:00 am"` (normalise the
  narrow no-break space Intl may put before "am" in the assertion);
  `formatIst(null) === "—"`, `formatIst("nope") === "—"`;
  `closingLabel` with a fixed `now`: 3 h ahead → urgent "Closes today", 2.5 days →
  soon "Closes in 2 days", 10 days → open "Closes in 10 days", past → closed "Closed",
  null → unknown "No closing date".
- [ ] **Step 5: Run** `npm test`. Expected: FAIL (module not found).
- [ ] **Step 6: Implement** `format.ts` and `labels.ts`.
- [ ] **Step 7: Run** `npm test`. Expected: PASS. Also `npm run build`, which succeeds.
- [ ] **Step 8: Commit** `feat(frontend): scaffold Next.js app for Cloudflare, formatting helpers`.

### Task 2: Backend-for-frontend: login, logout and proxy

**Files:**
- Create: `src/lib/backend.server.ts`, `src/app/api/auth/login/route.ts`,
  `src/app/api/auth/logout/route.ts`, `src/app/api/backend/[...path]/route.ts`,
  `src/lib/backend.server.test.ts`, `src/app/api/routes.test.ts`

**Interfaces:**
- Produces in `backend.server.ts` (server-only, `import "server-only"`):
  `ACCESS_COOKIE = "ta_access"`, `REFRESH_COOKIE = "ta_refresh"`,
  `backendUrl(path: string): string` (joins `process.env.BACKEND_URL` and the path; throws
  if unset),
  `setSessionCookies(res: NextResponse, tokens: {access_token: string; refresh_token: string}): void`,
  `clearSessionCookies(res: NextResponse): void`,
  `forward(req: NextRequest, path: string[]): Promise<NextResponse>`, which implements the
  proxy rules below,
  `UNREACHABLE = "The server is waking up or unreachable. Try again in a minute."`.
- Produces routes:
  - `POST /api/auth/login {email, password}` → calls the backend `/auth/login`. On 200 it
    sets cookies and returns `{ok: true}`. On 401 or 429 it passes the backend status and
    `detail` through, keeping `Retry-After`. Backend unreachable → 502 `{detail: UNREACHABLE}`.
  - `POST /api/auth/logout` → clears both cookies → `{ok: true}`.
  - `GET|POST|PATCH|DELETE /api/backend/[...path]` → `forward()`.
- `forward()` rules, in this order:
  1. Mutating method without `X-Requested-With: tender-app` → 403 `{detail: "missing X-Requested-With"}`.
  2. `path[0]` in `ingest`, `jobs` or `diag` → 404.
  3. No access cookie and no refresh cookie → 401 `{detail: "not logged in"}`.
  4. Send to `backendUrl(path.join("/") + search)` with the method, the body (as
     `arrayBuffer`), `content-type` and `accept` from the request, and the bearer token.
     Use a 60 s `AbortSignal.timeout`.
  5. Backend 401 and a refresh cookie exists → POST the backend `/auth/refresh`. On
     success, retry the original request once with the new token and set the new
     cookies on the response. If refresh fails → 401 `{detail: "session expired"}` with
     both cookies cleared.
  6. Network error or timeout → 502 `{detail: UNREACHABLE}`.
  7. Otherwise return the backend's status, body and `content-type` unchanged (`204`
     passes through with no body).

- [ ] **Step 1: Write failing tests.** Mock `globalThis.fetch` with `vi.fn` and build
  `NextRequest` objects. Tests:
  `login_sets_httponly_cookies` (both cookies, `HttpOnly`, `SameSite=lax`, `Path=/`);
  `login_passes_401_detail`; `login_passes_429_and_retry_after`;
  `login_backend_down_returns_502`; `logout_clears_cookies`;
  `proxy_rejects_mutation_without_csrf_header` (403, fetch not called);
  `proxy_blocks_internal_paths` (`/api/backend/ingest/tenders` → 404, not called);
  `proxy_requires_session` (401);
  `proxy_forwards_query_body_and_bearer` (GET `tenders?portal=gem&q=laptop` reaches
  `${BACKEND_URL}/tenders?portal=gem&q=laptop` with `Authorization: Bearer A1`; POST body
  forwarded; an incoming `X-Runner-Token` header is **not** forwarded);
  `proxy_refreshes_once_on_401` (first call 401, refresh 200 with new tokens, retry 200 →
  client gets 200 and the new `ta_access` cookie; exactly 3 fetch calls);
  `proxy_expired_refresh_clears_cookies` (401, refresh 401 → 401 "session expired",
  cookies cleared); `proxy_backend_down_returns_502_with_message`;
  `proxy_passes_204`.
- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement** the module and the three route files. Routes export
  `export const dynamic = "force-dynamic"`.
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): cookie-based login and backend proxy`.

### Task 3: Client API, login page and app shell

**Files:**
- Create: `src/lib/types.ts`, `src/lib/api.ts`, `src/test/msw.ts` (handlers),
  `src/components/*` (Button, Input, Select, Badge, Card, Field, ErrorPanel, Nav,
  StatusBadge, ClosingBadge), `src/features/auth/LoginForm.tsx`, `src/app/login/page.tsx`,
  `src/app/(app)/layout.tsx`, `src/app/(app)/page.tsx`, tests `src/lib/api.test.ts`,
  `src/features/auth/LoginForm.test.tsx`, `src/components/Nav.test.tsx`

**Interfaces:**
- Produces in `types.ts`, matching the plan 1 schemas: `Portal`, `TenderStatus`,
  `Tender` (every `TenderOut` field; money fields are `string | null`, datetimes
  `string | null`), `TenderPage {items: Tender[]; total: number; page: number; page_size: number}`,
  `WatchItem {id; kind: "keyword" | "gem_category" | "nic_org"; portal: string | null; value: string; created_at}`,
  `User {id; email; name; role: "admin" | "member"; is_active: boolean; created_at}`,
  `CrawlRun {id; source; mode; status: "running" | "succeeded" | "failed" | "skipped"; started_at; finished_at; found; created; updated; error: string | null; warnings: string[]}`,
  `Enqueued {job_ids: string[]; skipped: string[]}`.
- Produces in `api.ts`:
  `class ApiError extends Error {status: number; detail: string; retryAfter?: number}`;
  `apiGet<T>(path: string): Promise<T>` (GET `/api/backend/${path}`);
  `apiSend<T>(method: "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T>`
  (sends JSON and `X-Requested-With: tender-app`; a 204 resolves `undefined`);
  `fetcher = (path: string) => apiGet(path)` for SWR.
  Any 401 calls `window.location.assign("/login?next=" + encodeURIComponent(location.pathname))`
  before throwing. A non-2xx response throws `ApiError` with the backend's `detail`
  (FastAPI 422 lists are joined into one readable string).
- Produces `useMe()` in `api.ts`: `useSWR<User>("auth/me", fetcher)`.
- `LoginForm`: email and password fields and a "Sign in" button. It POSTs to
  `/api/auth/login` with the CSRF header and goes to `next` or `/tenders` on success. On 401
  it shows "Incorrect email or password." On 429 it shows "Too many attempts. Try again in
  N seconds." (N from `Retry-After`). On 502 it shows the UNREACHABLE text.
- `(app)/layout.tsx` (server): with no `ta_access` and no `ta_refresh` cookie, it redirects
  to `/login`. Otherwise it renders `Nav` plus children.
- `Nav` (client): links Tenders `/tenders`, Add tender `/tenders/new`, Watch list
  `/settings/watchlist`, Crawl status `/status`, and **Users `/settings/users` only for
  admins**. It shows the user's name and a Sign out button that POSTs `/api/auth/logout`
  and goes to `/login`.

- [ ] **Step 1: Write failing tests:**
  `api_get_redirects_to_login_on_401`; `api_send_sets_csrf_header_and_json`;
  `api_error_joins_422_details`; `login_success_navigates_to_next`;
  `login_wrong_password_message`; `login_rate_limited_message_shows_seconds` (429 with
  `Retry-After: 42` → "Try again in 42 seconds"); `login_backend_down_message`;
  `nav_hides_users_for_member`; `nav_shows_users_for_admin`;
  `sign_out_posts_logout_and_goes_to_login`.
- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.** The components are small Tailwind wrappers. `StatusBadge`
  colours: new slate, shortlisted blue, documents_received amber, analysed green, dropped
  grey. `ClosingBadge` uses `closingLabel` tones: urgent red, soon amber, open green,
  closed and unknown grey.
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): API client, login page and app shell`.

### Task 4: Tender list

**Files:**
- Create: `src/features/tenders/TenderList.tsx`, `TenderFilters.tsx`,
  `src/app/(app)/tenders/page.tsx`, `src/features/tenders/TenderList.test.tsx`

**Interfaces:**
- Consumes: `apiGet`, `apiSend`, `TenderPage`, `formatInr`, `ClosingBadge`, `StatusBadge`,
  `PORTAL_LABELS`, `ErrorPanel`.
- Produces `TenderList`, with filter state kept in the URL query string so links and Back
  work: `q`, `portal`, `status`, `authority`, `closing_to` (a "closing before" date input,
  sent as that day 23:59 IST), `value_min`, `value_max`, `include_closed` (`1` or absent)
  and `page`.
  - Request: `tenders?<filters>&page_size=50`, plus `closing_from=<now ISO>` unless
    `include_closed=1` (open tenders by default, so the list doesn't start with
    long-closed tenders).
  - Status tabs: All, New, Shortlisted, Documents received, Analysed, Dropped.
  - Table columns: Title (link to `/tenders/{id}`, with reference number and authority
    below it in small text), Portal, Closing (`ClosingBadge` plus `formatIst`), Value, EMD,
    Status, Actions.
  - Actions: **Shortlist** (shown when status is `new`) and **Drop** (any status except
    `dropped`) call `PATCH tenders/{id}/status` and refresh the list.
  - Footer: "Showing a–b of N", with Previous and Next.
  - Empty state: "No tenders match these filters." Error: `ErrorPanel` with the error
    `detail` and a Retry button.

- [ ] **Step 1: Write failing tests** (MSW handlers on `/api/backend/tenders` and its
  status route):
  `renders_rows_with_formatted_money_and_dashes` (a GeM tender with `value_inr: null`
  shows `—`; a NIC tender with `"9754441.00"` shows `₹97,54,441`);
  `requests_open_tenders_by_default` (the request URL has `closing_from`);
  `include_closed_drops_closing_from`;
  `search_and_portal_filter_update_request_and_url`;
  `authority_and_closing_before_filters` (`closing_to=2026-12-05T23:59:00+05:30` sent);
  `status_tab_filters`; `shortlist_calls_patch_then_refreshes`;
  `pagination_next_requests_page_2`; `empty_state_message`;
  `backend_down_shows_message_and_retry` (502 with the UNREACHABLE detail; Retry refetches).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): tender list with filters, tabs and actions`.

### Task 5: Tender detail and manual entry

**Files:**
- Create: `src/features/tenders/TenderDetail.tsx`, `ManualTenderForm.tsx`,
  `src/app/(app)/tenders/[id]/page.tsx`, `src/app/(app)/tenders/new/page.tsx`, tests
  `TenderDetail.test.tsx`, `ManualTenderForm.test.tsx`

**Interfaces:**
- `TenderDetail({id})`: GETs `tenders/{id}` and shows:
  - a header with the title, portal, `StatusBadge` and `ClosingBadge`;
  - a facts grid: reference no., tender ID (`portal_ref`), authority, organisation chain,
    ministry, department, location and pincode, category, contract type, covers, value,
    EMD (with "exempt" when `emd_exempt`), tender fee, published, closing, opening, bid
    validity in days, period of work in days;
  - "Open on portal" (`portal_url`, new tab, `rel="noopener noreferrer"`), hidden when
    there is none;
  - an expected documents list, or "No documents listed yet";
  - a yellow notice "New documents were published for this tender (corrigendum)." when
    `documents_changed`;
  - a status selector that PATCHes the status.
  A 404 shows "Tender not found." with a link back to the list.
- `ManualTenderForm`: fields title (required), reference no., authority, closing date and
  time (`datetime-local`; the backend reads offset-less times as IST), value, EMD and portal
  link. It POSTs `tenders` and goes to the new tender's page. Backend validation errors show
  beside the form.

- [ ] **Step 1: Write failing tests:** `detail_shows_facts_and_dashes`;
  `detail_corrigendum_notice`; `detail_portal_link_safe` (new tab, noopener);
  `detail_status_change_patches`; `detail_404_message`;
  `manual_form_requires_title`;
  `manual_form_posts_and_navigates` (body has `closing_at: "2026-12-01T11:00"`, unchanged);
  `manual_form_shows_backend_error`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): tender detail and manual tender entry`.

### Task 6: Watch list editor

**Files:**
- Create: `src/features/watchlist/WatchlistEditor.tsx`,
  `src/app/(app)/settings/watchlist/page.tsx`, `WatchlistEditor.test.tsx`

**Interfaces:**
- Three sections, each with a list of chips (with a remove ✕) and an add box:
  - **Keywords**: help text "Tenders whose title contains any keyword are picked up from
    GeM, CPPP and Jharkhand."
  - **GeM categories**: help text "Optional: only keep GeM bids in these categories."
  - **Organisations (CPPP / Jharkhand)**: a portal select plus the organisation name. Help
    text "Every tender from these organisations is picked up, whatever the keywords."
- Add → `POST watchlist`; 409 shows "Already on the watch list."; remove → `DELETE watchlist/{id}`.
- A short note at the top when the keyword list is empty: "No keywords yet. The CPPP and
  Jharkhand crawls only follow the organisations listed below."

- [ ] **Step 1: Write failing tests:** `groups_items_by_kind`; `add_keyword_posts_trimmed`;
  `duplicate_shows_409_message`; `remove_calls_delete`;
  `org_add_sends_portal`; `empty_keywords_note`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): watch list editor`.

### Task 7: Users (admins only)

**Files:**
- Create: `src/features/users/UsersAdmin.tsx`, `src/app/(app)/settings/users/page.tsx`,
  `UsersAdmin.test.tsx`

**Interfaces:**
- Uses `useMe()`. A non-admin sees "Only admins can manage users." and no admin requests
  are made.
- Admin view:
  - A users table: name, email, role, active, created.
  - An "Add user" form (name, email, role, temporary password of at least 10 characters)
    that POSTs `users`.
  - Per row: "Make admin" or "Make member", "Deactivate" or "Reactivate", and "Reset
    password" (prompt for a new one, at least 10 characters). Each PATCHes `users/{id}`.
  - Copy under the table: "Changing a password, role or active status signs that person
    out everywhere."
- An admin can't deactivate or demote their own row; those buttons are disabled with the
  tooltip "You can't change your own access."

- [ ] **Step 1: Write failing tests:** `member_sees_admin_only_message_and_no_users_request`;
  `admin_lists_users`; `add_user_posts`; `add_user_short_password_blocked_client_side`;
  `deactivate_patches_is_active_false`; `own_row_actions_disabled`;
  `duplicate_email_shows_message` (409).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): user management for admins`.

### Task 8: Crawl status

**Files:**
- Create: `src/features/status/CrawlRuns.tsx`, `src/app/(app)/status/page.tsx`,
  `CrawlRuns.test.tsx`

**Interfaces:**
- GETs `crawl-runs?limit=50`, re-polling every 15 s while any run is `running`.
- A table of runs: Portal, Started (`formatIst`), Duration, Mode (Hosted or Local runner),
  Status badge (running blue, succeeded green, failed red, skipped grey), Found, New,
  Updated, and a details toggle that shows `error` and `warnings`.
- A "Run now" button POSTs `crawl-runs`. Its result message:
  "Started: GeM, CPPP." and/or "Already running: Jharkhand." from `job_ids` / `skipped`.
- A "Last successful crawl" summary per portal at the top (newest succeeded run per
  source), with a warning badge when the latest run for that portal failed.

- [ ] **Step 1: Write failing tests:** `lists_runs_with_badges`;
  `failed_run_shows_error_in_details`; `warnings_listed`;
  `run_now_reports_started_and_skipped`; `summary_flags_portal_whose_latest_run_failed`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): crawl status page`.

### Task 9: Cloudflare build, deploy docs and end-to-end check

**Files:**
- Modify: `docs/deploy.md` (add "Deploy the frontend (Cloudflare)"), `frontend/README.md`
  (replace the scaffold README with run, test and deploy commands).

- [ ] **Step 1: Cloudflare build.** `npm run preview` (OpenNext build and wrangler local
  preview) with `.dev.vars` pointing at a local backend. Expected: the build succeeds and
  `http://localhost:8787/login` renders.
- [ ] **Step 2: End-to-end in the browser pane** against the local backend (dev Postgres,
  `uvicorn app.main:app --port 8000`, an admin made with `app.cli create-admin`, keywords
  added with `app.cli seed-keywords`):
  1. log in;
  2. trigger "Run now" for GeM on the status page and watch it succeed;
  3. see the tenders in the list, filter by "laptop", shortlist one;
  4. open its detail;
  5. add a manual tender with a closing time and check it shows that same IST time;
  6. add and remove a keyword;
  7. as admin, create a member;
  8. sign in as the member and confirm Users is hidden and its URL shows the admins-only
     message;
  9. sign out.
  Record the result in the PR description.
- [ ] **Step 3: Docs.** In `docs/deploy.md`, add "Deploy the frontend (Cloudflare)":
  - create a Cloudflare account and run `npx wrangler login`;
  - set `BACKEND_URL` (`npx wrangler secret put BACKEND_URL`, or a `vars` entry);
  - run `npm run deploy`;
  - add the Worker's URL (or custom domain) to the backend's `CORS_ORIGINS` only if a
    browser calls the backend directly. The proxy doesn't need it; the Chrome extension
    (plan 4) will.
  Also cover connecting the GitHub repo in the Cloudflare dashboard (Workers Builds) for
  automatic deploys, with root directory `frontend`, build command
  `npx opennextjs-cloudflare build` and deploy command `npx opennextjs-cloudflare deploy`.
- [ ] **Step 4: CI.** Add `.github/workflows/frontend-ci.yml`: on changes under `frontend/`,
  Node 24, `npm ci`, `npm test`, `npm run build`.
- [ ] **Step 5: Commit** `chore(frontend): Cloudflare build, deploy docs, CI`.
