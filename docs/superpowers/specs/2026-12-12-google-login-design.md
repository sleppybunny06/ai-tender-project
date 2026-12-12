# Sign in with Google (through Firebase Authentication): design

Date: 2026-12-12. Size: small feature. Approved in conversation as option (c); identity provider
changed from Supabase Auth to Firebase Authentication at the user's request the same day.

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
- Replacing the app's sessions with Firebase sessions. Firebase only answers "this person controls
  this Google account".
- Google sign-in for the Chrome extension (it keeps its own email and password sign-in).
- Restricting to one email domain (possible later as a setting).

## Anti-goals

- Anyone with any Google account getting in. The match against existing active users is the gate.
- The backend trusting a token it has not verified (signature, audience, issuer, expiry).
- A Firebase session lingering in the browser: it is signed out as soon as the app session exists.

## Approaches considered

1. **Firebase as the Google identity check, the app keeps its own sessions** (picked). The login page
   uses the Firebase JS SDK's Google popup, gets a Firebase ID token, and posts it once to the
   Worker, which forwards it to a new backend endpoint. The backend verifies the token against
   Google's public keys and issues the app's normal tokens. Turning on Google in Firebase creates the
   Google OAuth client automatically, and verification needs no secret.
2. Supabase Auth as the identity check (the first version of this design). Equivalent shape, but needs
   a Google Cloud OAuth client made by hand and a server-side PKCE flow. Dropped at the user's request.
3. Firebase sessions everywhere. Loses `token_version` revocation and the existing refresh logic.

## Design

1. Login page: **Sign in with Google** calls `signInWithPopup(auth, new GoogleAuthProvider())` with
   the project's public web config, takes `user.getIdToken()`, and posts `{id_token}` to the Worker's
   `POST /api/auth/google` (with the CSRF header, like password login). It then calls `signOut(auth)`.
2. The Worker forwards to the backend `POST /auth/google` with the client-IP headers, exactly like
   `/api/auth/login`, and on success sets the same session cookies. The proxy refuses `auth/google`
   from the browser, like `auth/login`.
3. The backend verifies the ID token: RS256 signature against Google's keys
   (`https://www.googleapis.com/service_accounts/v1/jwk/securetoken@system.gserviceaccount.com`,
   cached), `aud` = Firebase project id, `iss` = `https://securetoken.google.com/<project id>`,
   not expired, `email_verified` true, `firebase.sign_in_provider` = `google.com`. It looks up an
   active `User` by email and returns the usual `TokenPair`. Unknown email, inactive user, unverified
   email or another provider: 403 `not_invited`. A bad token: 401. Failed attempts count toward the
   existing per-email and per-IP login limits.
4. The login page shows a plain sentence for each failure (not invited, popup closed, server asleep,
   too many attempts) and otherwise goes to the page the user was heading for.

Settings:

- Backend: `FIREBASE_PROJECT_ID` (`tender-desk-7126`). Empty: `/auth/google` answers 503.
- Web: the Firebase web config (`apiKey`, `authDomain`, `projectId`, `appId`) as
  `NEXT_PUBLIC_FIREBASE_*` build variables. These are public by design. Empty: no Google button.
- Firebase: Google provider enabled; `tender-app.tender-desk.workers.dev` (and `localhost`) in
  Authentication → Settings → Authorized domains.

## Left to the builder

- Error wording within the table in the plan; tests for the backend endpoint (keys and tokens made
  in the test with a throwaway RSA key) and the Worker route; the docs section in `docs/deploy.md`.
