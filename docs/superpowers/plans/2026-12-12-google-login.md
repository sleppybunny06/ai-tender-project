# Sign in with Google (Firebase Authentication) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A "Sign in with Google" button that logs an existing, active Tender Desk user into the app's normal session, with password login unchanged.

**Architecture:** The login page signs in with Google through the Firebase JS SDK popup, gets a Firebase ID token and posts it once to the Worker (`POST /api/auth/google`), which forwards it to a new backend endpoint (`POST /auth/google`). The backend verifies the token against Google's public keys, matches the email to an active `User`, and returns the usual `TokenPair`; the Worker sets the same httpOnly cookies as password login. The page then signs out of Firebase.

**Tech Stack:** FastAPI + PyJWT (`PyJWKClient`) + SQLAlchemy (backend, pytest); Next.js on Cloudflare Workers via OpenNext, `firebase` JS SDK (web, vitest).

**Spec:** `docs/superpowers/specs/2026-12-12-google-login-design.md`

## Global Constraints

- Password login (`POST /auth/login`, the email and password form) keeps working unchanged for everyone.
- Nobody is created by a Google sign-in. Only an existing user with `is_active = true` whose email equals the token's email (case-insensitive) gets tokens.
- Token checks: RS256; `aud` = `FIREBASE_PROJECT_ID`; `iss` = `https://securetoken.google.com/<FIREBASE_PROJECT_ID>`; not expired; `email_verified` is true; `firebase.sign_in_provider` = `google.com`.
- Keys URL: `https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com`.
- The browser proxy must refuse `auth/google` exactly as it refuses `auth/login` and `auth/refresh`.
- Backend setting added: `FIREBASE_PROJECT_ID` (live value `tender-desk-7126`). Web build variables added: `NEXT_PUBLIC_FIREBASE_API_KEY`, `NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN`, `NEXT_PUBLIC_FIREBASE_PROJECT_ID`, `NEXT_PUBLIC_FIREBASE_APP_ID`. Any empty: no Google button.

## Review Focus

- A Google account whose email belongs to a deactivated user is refused like an unknown email (Task 1 `test_google_login_refuses_inactive_user`).
- A token from another Firebase project (wrong `aud`) or signed by another key is refused with 401 (Task 1 `test_wrong_audience_is_401`, `test_foreign_key_is_401`).
- A Google account with an unverified email, or a token from another sign-in method, is refused (Task 1 `test_unverified_or_other_provider_is_403`).
- The user closes the Google popup: a plain "cancelled" line, no error page, and no request to the Worker (Task 3 `popup closed`).
- `next` must not allow an open redirect; the page uses the existing `safeNext` (Task 3 `goes to safeNext(next) after sign-in`).

---

### Task 1: Backend `POST /auth/google`

**Files:**
- Create: `apps/api/app/auth/google.py`
- Modify: `apps/api/app/auth/routes.py`, `apps/api/app/config.py` (`firebase_project_id: str = ""`), `apps/api/requirements.txt` (`pyjwt[crypto]>=2.10` instead of `pyjwt>=2.10`)
- Test: `apps/api/tests/test_auth_google.py`

**Interfaces:**
- Produces: `POST /auth/google`, body `{"id_token": str}`, returns `TokenPair`.
  503 `{"detail": "google login is not set up"}` when `FIREBASE_PROJECT_ID` is empty;
  401 `{"detail": "invalid google session"}` for a token that fails signature/aud/iss/expiry;
  403 `{"detail": "not_invited"}` for unverified email, other provider, unknown email or inactive user;
  429 with `Retry-After` from `login_limiter` (email key `""` until the token is verified).
- Produces in `app/auth/google.py`:
  - `class GoogleTokenInvalid(Exception)`, `class GoogleNotAllowed(Exception)`
  - `def verify_firebase_token(token: str, project_id: str, *, jwks: PyJWKClient | None = None) -> str` returns the lower-cased, stripped email. Uses a module-level `PyJWKClient(KEYS_URL, cache_keys=True)` when `jwks` is None.
  - `def get_google_verifier() -> Callable[[str], str]` — FastAPI dependency returning `lambda t: verify_firebase_token(t, settings.firebase_project_id)`, raising HTTP 503 itself when the setting is empty; tests override it.

- [ ] **Step 1: Write the failing tests.** Make a throwaway RSA key with `cryptography`; a fake `jwks` object whose `get_signing_key_from_jwt(token)` returns an object with `.key` = the public key; tokens built with `jwt.encode(..., algorithm="RS256", headers={"kid": "k1"})` and claims `aud="proj"`, `iss="https://securetoken.google.com/proj"`, `exp` in 5 min, `email="Member@Example.com"`, `email_verified=True`, `firebase={"sign_in_provider": "google.com"}`.
  - `test_verify_returns_lowercased_email` → `"member@example.com"`
  - `test_wrong_audience_is_401` (unit: raises `GoogleTokenInvalid`), `test_expired_is_invalid`, `test_foreign_key_is_401` (signed with a second key)
  - `test_unverified_or_other_provider_is_403` (unit: `email_verified=False` and `sign_in_provider="password"` each raise `GoogleNotAllowed`)
  - Endpoint tests via the `client` fixture with `app.dependency_overrides[get_google_verifier]`: `test_google_login_returns_tokens_for_existing_user` (200, both tokens), `test_google_login_refuses_unknown_email` (403 `not_invited`), `test_google_login_refuses_inactive_user` (403), `test_google_login_bad_token_is_401`, `test_google_login_not_set_up_is_503` (no override, setting empty).
- [ ] **Step 2: Run them to see them fail.** From `apps/api`: `python -m pytest tests/test_auth_google.py -q` → `ModuleNotFoundError: No module named 'app.auth.google'`.
- [ ] **Step 3: Implement.** `jwt.decode(token, key, algorithms=["RS256"], audience=project_id, issuer=f"https://securetoken.google.com/{project_id}", options={"require": ["exp", "iat", "aud", "iss", "sub"]})`; any `jwt.PyJWTError` or key lookup error → `GoogleTokenInvalid`. Run the verifier with `run_in_threadpool` (key fetch is blocking). The route mirrors `login` for limits and `create_tokens(user.id, user.token_version)`.
- [ ] **Step 4: Run** `python -m pytest tests/test_auth_google.py tests/test_auth.py tests/test_auth_hardening.py -q` → all pass.
- [ ] **Step 5: Commit** `feat(auth): sign in an existing user with a Google account verified by Firebase`.

### Task 2: Worker route `POST /api/auth/google`

**Files:**
- Create: `apps/web/src/app/api/auth/google/route.ts`
- Modify: `apps/web/src/lib/backend.server.ts` (`"auth/google"` in `BLOCKED_PATHS`)
- Test: `apps/web/src/app/api/routes.test.ts`

**Interfaces:**
- Consumes: backend `POST /auth/google` (Task 1).
- Produces: `POST /api/auth/google` with JSON `{id_token}` and the CSRF header. Same behaviour as `POST /api/auth/login` (share the body of that handler through a helper `loginVia(req, backendPath)` in `backend.server.ts` rather than copying it): relays the backend's status, body and `Retry-After` on failure; on success `{ok: true}` and session cookies.

- [ ] **Step 1: Failing tests** in `routes.test.ts`: `google login forwards the token and sets cookies` (call URL `${BACKEND}/auth/google`, body `{"id_token":"t"}`, `ta_access` and `ta_refresh` set); `google login relays 403 not_invited` (status 403, body detail `not_invited`, no cookies); `google login needs the CSRF header` (403, no fetch); `the proxy refuses auth/google` (`POST /api/backend/auth/google` → 404, no fetch).
- [ ] **Step 2: Run** from `apps/web`: `npx vitest run src/app/api` → fails (module not found).
- [ ] **Step 3: Implement** `loginVia`, make `auth/login/route.ts` use it, add `auth/google/route.ts`, add the blocked path.
- [ ] **Step 4: Run** `npx vitest run src/app/api` → all pass (the existing login tests too).
- [ ] **Step 5: Commit** `feat(web): Worker route that exchanges a Google sign-in for the app's session`.

### Task 3: Login page button

**Files:**
- Create: `apps/web/src/features/auth/GoogleSignIn.tsx`, `apps/web/src/lib/firebase.ts`
- Modify: `apps/web/src/app/login/page.tsx`, `apps/web/package.json` (dependency `firebase`), `apps/web/.dev.vars.example`
- Test: `apps/web/src/features/auth/GoogleSignIn.test.tsx`

**Interfaces:**
- Produces in `lib/firebase.ts`: `export function firebaseWebConfig(): { apiKey: string; authDomain: string; projectId: string; appId: string } | null` (from the four `NEXT_PUBLIC_FIREBASE_*` variables; null if any is empty) and `export async function googleIdToken(): Promise<string>` (lazy `import("firebase/app")` and `import("firebase/auth")`, `signInWithPopup(getAuth(app), new GoogleAuthProvider())`, `getIdToken()`, then `signOut`). The popup-closed error is rethrown as `new Error("cancelled")`.
- Produces: `export function GoogleSignIn({ next, signIn = googleIdToken }: { next?: string; signIn?: () => Promise<string> })` — button **Sign in with Google** (Google "G" mark as inline SVG), then an "or" divider. On click: `signIn()`, POST `/api/auth/google` with `CSRF_HEADERS`, then `goTo(safeNext(next))`.
- Messages: 403 → "This Google account isn't set up for Tender Desk. Ask your admin to add your email under Users."; 429 → "Too many sign-in attempts. Try again in a minute."; `cancelled` → "Google sign-in was cancelled."; anything else → `UNREACHABLE_TEXT`.

- [ ] **Step 1: Failing tests** (msw, like `LoginForm.test.tsx`): `goes to safeNext(next) after sign-in` (fake `signIn` resolves "tok"; request body `{"id_token":"tok"}` with the CSRF header; `goTo` called with `/tenders`); `shows not invited on 403`; `popup closed` (fake `signIn` rejects `new Error("cancelled")` → cancelled text, no request made).
- [ ] **Step 2: Run** `npx vitest run src/features/auth` → fails.
- [ ] **Step 3: Implement**; `npm install firebase -w apps/web`; render `GoogleSignIn` above `LoginForm` only when `firebaseWebConfig()` is not null; subtitle "Use your Google account or the account your admin created for you." when shown.
- [ ] **Step 4: Run** `npx vitest run`, `npx tsc --noEmit`, `npm run lint` → all pass.
- [ ] **Step 5: Commit** `feat(web): Sign in with Google button on the login page`.

### Task 4: Docs, settings and going live

- [ ] **Step 1: Docs.** In `docs/deploy.md`, a section "Sign in with Google (Firebase)" after "First admin user": enable the Google provider (Firebase console → Authentication → Sign-in method); add `tender-app.tender-desk.workers.dev` to Authorized domains; set `FIREBASE_PROJECT_ID` on Render; put the four `NEXT_PUBLIC_FIREBASE_*` values in `apps/web/.env.production` (public values, committed) before `npm run deploy`; only users added under Users can sign in. Commit.
- [ ] **Step 2: Full test run.** `python -m pytest -q` (apps/api) and `npx vitest run` (apps/web) → all pass.
- [ ] **Step 3: Firebase.** Google provider on (user, console); authorized domain added through the Identity Toolkit admin API (`PATCH https://identitytoolkit.googleapis.com/admin/v2/projects/tender-desk-7126/config?updateMask=authorizedDomains`).
- [ ] **Step 4: Ship.** Push the branch, open the PR, merge after review; set `FIREBASE_PROJECT_ID=tender-desk-7126` on Render; Render deploys from `main`; `npm run deploy` in `apps/web`.
- [ ] **Step 5: Live check.** `/login` shows the button; signing in with a Google account whose email is an existing user lands on the dashboard; one that isn't lands back on the login page with the not-invited message; password login still works.
