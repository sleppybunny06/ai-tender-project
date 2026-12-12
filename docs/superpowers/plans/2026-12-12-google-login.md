# Sign in with Google (Supabase Auth) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Sign in with Google" button that logs an existing, active Tender Desk user into the app's normal session, with password login unchanged.

**Architecture:** The web app's Worker runs Supabase's PKCE OAuth flow with plain redirects and `fetch` (no Supabase SDK in the browser). It hands the Supabase access token to a new backend endpoint, `POST /auth/google`, which asks Supabase who the token belongs to, matches the email to an active `User`, and returns the usual `TokenPair`. The Worker sets the same httpOnly cookies as password login.

**Tech Stack:** FastAPI + httpx + SQLAlchemy (backend, pytest); Next.js on Cloudflare Workers via OpenNext (web, vitest); Supabase Auth REST API.

**Spec:** `docs/superpowers/specs/2026-12-12-google-login-design.md`

## Global Constraints

- Password login (`POST /auth/login`, the email and password form) keeps working unchanged for everyone.
- Nobody is created by a Google sign-in. Only an existing user with `is_active = true` whose email equals the Google email (case-insensitive) gets tokens.
- The Google identity must be confirmed: Supabase user has `email_confirmed_at` set and `"google"` in `app_metadata.providers`.
- No Supabase or Google token reaches browser JavaScript: the code verifier and tokens live only in httpOnly cookies or server-side variables.
- The browser proxy must refuse `auth/google` exactly as it refuses `auth/login` and `auth/refresh`.
- Backend settings reused, none added: `SUPABASE_URL`, `SUPABASE_SECRET_KEY`. Worker settings added: `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`. Without either Worker setting, the Google button is hidden and the routes redirect to `/login?error=not_configured`.
- Redirect target registered in Supabase: `<site origin>/api/auth/google/callback`.

## Review Focus

- A Google account whose email belongs to a deactivated user must be refused, like an unknown email (Task 1 test `test_google_login_refuses_inactive_user`).
- A callback reached without the PKCE cookie (a bookmarked or reused callback URL, or one more than 10 minutes old) must end at `/login?error=expired` and never call Supabase (Task 2 test `callback without the pkce cookie`).
- The user cancelling on Google's consent screen comes back with `?error=access_denied` and no `code`: show "cancelled", not a crash (Task 2 test `callback with an error param`).
- `next` from the login URL must not allow an open redirect (`next=https://evil.test` goes to the default page). Reuse `safeNext` (Task 2 test `callback ignores an off-site next`).
- Supabase or the backend asleep or down during the callback: `/login?error=unavailable`, and no cookies set (Task 2 test `callback when the backend is unreachable`).

---

### Task 1: Backend `POST /auth/google`

**Files:**
- Create: `apps/api/app/auth/google.py`
- Modify: `apps/api/app/auth/routes.py` (new route next to `login`)
- Test: `apps/api/tests/test_auth_google.py`

**Interfaces:**
- Produces: `POST /auth/google`, body `{"access_token": str}`, returns `TokenPair` (same as `/auth/login`).
  Errors: 503 `{"detail": "google login is not set up"}` when `SUPABASE_URL` or `SUPABASE_SECRET_KEY` is empty;
  401 `{"detail": "invalid google session"}` when Supabase refuses the token;
  403 `{"detail": "not_invited"}` for an unknown email, inactive user, unconfirmed email or a non-Google identity;
  429 with `Retry-After` from `login_limiter` (key: the email from Supabase, or `""` before it is known).
- Produces in `app/auth/google.py`:
  - `@dataclass(frozen=True) class GoogleIdentity: email: str` (lower-cased, stripped)
  - `class GoogleTokenRefused(Exception)`, `class GoogleNotAllowed(Exception)`
  - `async def verify_google_token(access_token: str, *, supabase_url: str, secret_key: str, client: httpx.AsyncClient | None = None) -> GoogleIdentity`
    calls `GET {supabase_url}/auth/v1/user` with headers `apikey: secret_key`, `Authorization: Bearer access_token`, timeout 20 s.
    401/403 from Supabase → `GoogleTokenRefused`; other non-2xx or a network error → re-raise as `httpx.HTTPError` (route turns it into 503 `"google login unavailable"`);
    `email_confirmed_at` empty or `"google"` not in `app_metadata.providers` → `GoogleNotAllowed`.
  - `def get_google_verifier() -> Callable[[str], Awaitable[GoogleIdentity]]` — FastAPI dependency returning a closure over the settings; tests override it.

- [ ] **Step 1: Write the failing tests** in `apps/api/tests/test_auth_google.py`, using the existing `client`, `session`, `admin_user`, `member_user` fixtures and `app.dependency_overrides[get_google_verifier]` (reach the app via a small fixture that builds `create_app(start_jobs=False)` like `client` does, or add the override inside the test through `client._transport.app`):

```python
async def test_google_login_returns_tokens_for_existing_user(...):  # verifier -> GoogleIdentity("member@example.com")
    resp = await c.post("/auth/google", json={"access_token": "t"})
    assert resp.status_code == 200 and resp.json()["access_token"] and resp.json()["refresh_token"]

async def test_google_login_matches_email_case_insensitively(...):  # GoogleIdentity("Member@Example.com".lower()) -> 200

async def test_google_login_refuses_unknown_email(...):  # GoogleIdentity("stranger@gmail.com")
    assert resp.status_code == 403 and resp.json()["detail"] == "not_invited"

async def test_google_login_refuses_inactive_user(...):  # member_user.is_active = False; flush -> 403 "not_invited"

async def test_google_login_refused_token_is_401(...):  # verifier raises GoogleTokenRefused -> 401 "invalid google session"

async def test_google_login_not_set_up_is_503(...):  # no override, SUPABASE_URL empty -> 503 "google login is not set up"

async def test_verify_google_token_reads_supabase_user():
    # httpx.MockTransport asserting path "/auth/v1/user", headers apikey == "sk", authorization == "Bearer tok";
    # returns {"email": "A@B.com ", "email_confirmed_at": "2026-12-12T00:00:00Z", "app_metadata": {"providers": ["google"]}}
    assert (await verify_google_token("tok", supabase_url="https://x.supabase.co", secret_key="sk", client=c)).email == "a@b.com"

async def test_verify_google_token_requires_google_and_confirmed_email():
    # providers ["email"] -> GoogleNotAllowed ; email_confirmed_at None -> GoogleNotAllowed

async def test_verify_google_token_401_is_refused():  # Supabase 401 -> GoogleTokenRefused
```

- [ ] **Step 2: Run the tests to see them fail**

Run (from `apps/api`, test database up via `docker compose -f docker-compose.dev.yml up -d`): `python -m pytest tests/test_auth_google.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'app.auth.google'`.

- [ ] **Step 3: Implement `app/auth/google.py` and the route.** The route mirrors `login`: check `login_limiter.retry_after("", ip)` first, call the verifier, then `retry_after(identity.email, ip)`, look up `User` by email, refuse with 403 `"not_invited"` (and `login_limiter.record_failure(email, ip)`) when missing or inactive, else `return create_tokens(user.id, user.token_version)`. `GoogleNotAllowed` → 403 `"not_invited"`; `GoogleTokenRefused` → 401 plus `record_failure("", ip)`.

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_auth_google.py tests/test_auth.py tests/test_auth_hardening.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/auth/google.py apps/api/app/auth/routes.py apps/api/tests/test_auth_google.py
git commit -m "feat(auth): sign in an existing user with a Google session verified by Supabase"
```

### Task 2: Worker routes for the Google flow

**Files:**
- Create: `apps/web/src/lib/googleAuth.server.ts`
- Create: `apps/web/src/app/api/auth/google/route.ts` (GET: start)
- Create: `apps/web/src/app/api/auth/google/callback/route.ts` (GET: finish)
- Modify: `apps/web/src/lib/backend.server.ts` (add `"auth/google"` to `BLOCKED_PATHS`)
- Test: `apps/web/src/app/api/auth/google/google.test.ts` (same fetch-stub pattern as `src/app/api/routes.test.ts`)

**Interfaces:**
- Consumes: backend `POST /auth/google` (Task 1); `setSessionCookies`, `clientIpHeaders`, `backendUrl`, `logUnreachable` from `@/lib/backend.server`; `safeNext` from `@/lib/api`.
- Produces in `googleAuth.server.ts`:
  - `export const PKCE_COOKIE = "ta_pkce"` (httpOnly, `sameSite: "lax"`, path `/api/auth/google`, maxAge 600; value `${verifier}.${encodeURIComponent(next ?? "")}`)
  - `export function googleConfig(): { url: string; key: string } | null` — from `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY`, BOM-stripped and trimmed like `backendUrl`; null if either is empty.
  - `export async function makePkce(): Promise<{ verifier: string; challenge: string }>` — 32 random bytes base64url verifier; challenge = base64url(SHA-256(verifier)) via `crypto.subtle`.
  - `export function authorizeUrl(supabaseUrl: string, redirectTo: string, challenge: string): string` → `${supabaseUrl}/auth/v1/authorize?provider=google&redirect_to=<enc>&code_challenge=<challenge>&code_challenge_method=s256`
  - `export async function exchangeCode(cfg, code: string, verifier: string): Promise<string>` — `POST ${url}/auth/v1/token?grant_type=pkce`, headers `apikey: key`, JSON `{auth_code: code, code_verifier: verifier}`; returns `access_token`; throws on non-2xx.
  - Error codes used in `/login?error=`: `not_configured`, `cancelled`, `expired`, `not_invited`, `too_many`, `unavailable`, `failed`.
- Start route: `GET /api/auth/google?next=/tenders` → 307 to `authorizeUrl(cfg.url, `${req.nextUrl.origin}/api/auth/google/callback`, challenge)` with `Set-Cookie: ta_pkce=...`.
- Callback route: `GET /api/auth/google/callback?code=...` → on success 307 to `safeNext(next)` with session cookies set and `ta_pkce` cleared; on failure 307 to `/login?error=<code>` with `ta_pkce` cleared and no session cookies.
  Backend 403 → `not_invited`; 429 → `too_many`; 401 → `failed`; fetch throws or 5xx → `unavailable`.

- [ ] **Step 1: Write the failing tests** (`google.test.ts`, node environment, `process.env.SUPABASE_URL = "https://ref.supabase.co"`, `SUPABASE_PUBLISHABLE_KEY = "sb_publishable_x"`, `BACKEND_URL`):
  - `start redirects to Supabase with a S256 challenge and sets the pkce cookie`: location starts with `https://ref.supabase.co/auth/v1/authorize?provider=google`, contains `code_challenge_method=s256` and `redirect_to=http%3A%2F%2Fapp.test%2Fapi%2Fauth%2Fgoogle%2Fcallback`; a `ta_pkce=` cookie with `HttpOnly`.
  - `start without Supabase settings goes to not_configured`: location `/login?error=not_configured`, no fetch.
  - `callback exchanges the code, logs in and lands on next`: replies `[json(200,{access_token:"sb"}), json(200,{access_token:"a",refresh_token:"r",token_type:"bearer"})]`; first call body has `auth_code` and the cookie's verifier; second call URL `${BACKEND}/auth/google` with body `{"access_token":"sb"}`; location `/tenders`; cookies `ta_access=a`, `ta_refresh=r`, `ta_pkce=` cleared.
  - `callback without the pkce cookie`: location `/login?error=expired`, `calls.length === 0`.
  - `callback with an error param`: `?error=access_denied` → `/login?error=cancelled`, no fetch.
  - `callback for someone not invited`: backend 403 → `/login?error=not_invited`, no `ta_access` cookie.
  - `callback when the backend is unreachable`: second reply `new TypeError("fetch failed")` → `/login?error=unavailable`.
  - `callback ignores an off-site next`: cookie next `https://evil.test` → location is `safeNext(undefined)`.
  - In `routes.test.ts`: `the proxy refuses auth/google` → `POST /api/backend/auth/google` with CSRF and a session cookie returns 404 and makes no fetch.

- [ ] **Step 2: Run them to see them fail**

Run (from `apps/web`): `npx vitest run src/app/api`
Expected: FAIL, modules `./route` and `@/lib/googleAuth.server` not found; the proxy test fails with a forwarded call.

- [ ] **Step 3: Implement** `googleAuth.server.ts`, both routes (`export const dynamic = "force-dynamic"`, GET only, no CSRF check needed on GET), and the `BLOCKED_PATHS` entry.

- [ ] **Step 4: Run the web tests**

Run: `npx vitest run` and `npx tsc --noEmit`
Expected: all pass, no type errors.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/lib/googleAuth.server.ts apps/web/src/lib/backend.server.ts apps/web/src/app/api/auth/google apps/web/src/app/api/routes.test.ts
git commit -m "feat(web): Google sign-in through Supabase's PKCE flow, ending in the app's own session"
```

### Task 3: Login page button and error messages

**Files:**
- Create: `apps/web/src/features/auth/GoogleSignIn.tsx`
- Modify: `apps/web/src/app/login/page.tsx`
- Test: `apps/web/src/features/auth/GoogleSignIn.test.tsx`

**Interfaces:**
- Consumes: `googleConfig()` (Task 2) in the server page to decide whether to show the button.
- Produces: `export function GoogleSignIn({ next }: { next?: string })` — an `<a href="/api/auth/google?next=...">` styled like a large secondary button, text **Sign in with Google**, Google "G" mark as inline SVG, followed by an "or" divider. `export function googleErrorText(code: string | undefined): string | null`.

Exact copy (spec-fixed for this plan):

| code | text |
| --- | --- |
| `not_invited` | This Google account isn't set up for Tender Desk. Ask your admin to add your email under Users. |
| `cancelled` | Google sign-in was cancelled. |
| `expired` | The sign-in took too long. Try again. |
| `too_many` | Too many sign-in attempts. Try again in a minute. |
| `unavailable` | the existing `UNREACHABLE_TEXT` |
| `not_configured` | Google sign-in isn't set up yet. Use your email and password. |
| `failed`, anything else | Google sign-in didn't work. Try again, or use your email and password. |
| missing | `null` |

- [ ] **Step 1: Write the failing tests**: `renders a link to /api/auth/google carrying next` (`href` equals `/api/auth/google?next=%2Ftenders`); `googleErrorText` returns each row of the table above, and `null` for `undefined`.
- [ ] **Step 2: Run them to see them fail**: `npx vitest run src/features/auth` → FAIL (module not found).
- [ ] **Step 3: Implement** the component; in `login/page.tsx` read `error` from `searchParams`, render `GoogleSignIn` above `LoginForm` only when `googleConfig()` is not null, and show `googleErrorText(error)` in the same `role="alert"` style as the form's errors. Change the subtitle to "Use your Google account or the account your admin created for you." when the button shows.
- [ ] **Step 4: Run**: `npx vitest run` and `npx tsc --noEmit` → all pass.
- [ ] **Step 5: Commit**

```bash
git add apps/web/src/features/auth/GoogleSignIn.tsx apps/web/src/features/auth/GoogleSignIn.test.tsx apps/web/src/app/login/page.tsx
git commit -m "feat(web): Sign in with Google button and plain error messages on the login page"
```

### Task 4: Configuration, docs and going live

**Files:**
- Modify: `apps/web/.dev.vars.example` (add `SUPABASE_URL=` and `SUPABASE_PUBLISHABLE_KEY=`)
- Modify: `docs/deploy.md` (new section "Sign in with Google", after "First admin user")

- [ ] **Step 1: Docs.** The section lists, in order: create the Google OAuth client (Google Cloud Console → APIs & Services → Credentials → Create credentials → OAuth client ID → Web application; authorized redirect URI `https://<project-ref>.supabase.co/auth/v1/callback`; consent screen "External", app name Tender Desk); turn on the Google provider in Supabase with that client id and secret; add `https://tender-app.tender-desk.workers.dev/api/auth/google/callback` (and `http://localhost:3000/api/auth/google/callback`) to Supabase's redirect URLs and set the site URL; set the Worker secrets `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` with `wrangler secret bulk`; note that only users added under Users can sign in, matched by email.
- [ ] **Step 2: Full test run.** `python -m pytest -q` in `apps/api` and `npx vitest run` in `apps/web` → all pass. Commit docs and the example file.
- [ ] **Step 3: Supabase setup (needs the user's `supabase login` and the Google client id and secret, typed by the user in a hidden prompt).** Through the Management API: `PATCH https://api.supabase.com/v1/projects/qinoukqbssjtvkyxmzxb/config/auth` with `external_google_enabled: true`, `external_google_client_id`, `external_google_secret`, `site_url: "https://tender-app.tender-desk.workers.dev"`, and `uri_allow_list` containing both callback URLs. Read the publishable key with `supabase projects api-keys --project-ref qinoukqbssjtvkyxmzxb -o json`.
- [ ] **Step 4: Worker secrets and deploy.** `wrangler secret bulk` with `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` from a temporary file that is deleted afterwards; push the branch, open the PR, merge after review; Render deploys the backend from `main`; `npm run deploy` in `apps/web`.
- [ ] **Step 5: Live check.** `/login` shows the button; `/api/auth/google` answers 307 to `https://qinoukqbssjtvkyxmzxb.supabase.co/auth/v1/authorize?provider=google...`; the user signs in with a Google account whose email is an existing user and lands on the dashboard; a Google account that isn't a user lands on `/login?error=not_invited`; password login still works.
