# Sign in with Google (through Supabase Auth): design

Date: 2026-12-12. Size: small feature. Approved in conversation as option (c).

## Intent

Staff sign in with their Google account, so sign-in rests on an account they already protect
(Google's own 2-step verification) instead of only on a password the app stores. Password login
stays for everyone (option c), so nobody is locked out while the team moves over.

## Goals

- A **Sign in with Google** button on the login page, above the existing email and password form.
- Google sign-in lands in the same session as a password login: the app's own httpOnly cookies,
  15-minute access token, 7-day refresh, `token_version` revocation, `is_active` lock-out.
- Only people an admin already added under Users get in. The Google account's email must match an
  active user (case-insensitive) and must be verified by Google.

## Non-goals

- Public sign-up, or creating users from a Google sign-in.
- Replacing the app's sessions with Supabase sessions. Supabase only answers "this person controls
  this Google account".
- Google sign-in for the Chrome extension (it keeps its own email and password sign-in).
- Restricting to one email domain (possible later as a setting).

## Anti-goals

- Anyone with any Google account getting in. The match against existing active users is the gate.
- Supabase or Google tokens reaching browser JavaScript, or the backend trusting a token it has not
  verified with Supabase.

## Approaches considered

1. **Supabase as the Google identity check, the app keeps its own sessions** (picked). The Worker runs
   Supabase's PKCE flow server-side, then hands the Supabase access token to a new backend endpoint
   that asks Supabase who it belongs to and issues the app's normal tokens. Smallest change; every
   existing session rule keeps working.
2. Supabase sessions everywhere (backend verifies Supabase JWTs on every request). Bigger change,
   loses `token_version` revocation and the existing refresh logic, and needs a second user table sync.
3. Google OAuth directly, without Supabase. Works, but the user asked for Supabase, and Supabase
   already holds the project's database and files.

## Design

Flow (all redirects, no JavaScript SDK in the browser):

1. Login page: **Sign in with Google** links to `GET /api/auth/google` on the Worker.
2. `/api/auth/google` makes a PKCE code verifier, stores it in a short-lived httpOnly cookie
   (`ta_pkce`, 10 minutes, path `/api/auth/google`), and redirects to
   `{SUPABASE_URL}/auth/v1/authorize?provider=google&redirect_to=<site>/api/auth/google/callback&code_challenge=<S256>&code_challenge_method=s256`.
3. Google, then Supabase, redirect to `/api/auth/google/callback?code=...`.
4. The callback exchanges the code: `POST {SUPABASE_URL}/auth/v1/token?grant_type=pkce` with
   `{auth_code, code_verifier}` and the project's publishable key. It clears `ta_pkce`.
5. The callback calls the backend `POST /auth/google` with `{access_token}` (plus the client-IP
   headers, like password login). The proxy refuses `auth/google` from the browser, like `auth/login`.
6. The backend verifies the token by calling Supabase `GET {SUPABASE_URL}/auth/v1/user` (Supabase
   checks the signature and expiry; works with either JWT signing-key type). It requires the user's
   Google identity and a confirmed email, looks up an active `User` by that email, and returns the
   usual `TokenPair`. Unknown email, inactive user or unverified email: 403 with a plain message.
   Failed attempts count toward the existing per-email and per-IP login limits.
7. The callback sets the session cookies and redirects to `/dashboard`; on any failure it redirects
   to `/login?error=<code>` and the login page shows a plain sentence (not invited, cancelled,
   server asleep, Google login not set up).

Settings:

- Backend: uses the existing `SUPABASE_URL` and `SUPABASE_SECRET_KEY` (already set on Render).
  `GOOGLE_LOGIN_ENABLED` is implied by `SUPABASE_URL` being set.
- Worker: `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` (Worker secrets). Without them the Google
  button is hidden.
- Supabase: Google provider on, with the Google client id and secret; redirect allow-list includes
  `https://tender-app.tender-desk.workers.dev/api/auth/google/callback` and the local dev URL.
- Google Cloud: an OAuth client (Web application) whose redirect URI is
  `https://<project-ref>.supabase.co/auth/v1/callback`. Created by the user in their Google account.

## Left to the builder

- Error code names and wording; tests for the backend endpoint (Supabase mocked with httpx's mock
  transport) and the Worker routes; the docs section in `docs/deploy.md`.
