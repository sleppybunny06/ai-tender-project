# Plan 4 design: "Send to Tender App" Chrome extension

Date: 2026-11-27
Status: approved 2026-11-27
Parent spec: `2026-11-24-tender-phase1-design.md`, section 5.3 (a)

## Intent

Portal documents sit behind a captcha that a person must solve. Today someone downloads them
and then uploads them to the app by hand. With the extension, they click **Get documents** on a
shortlisted tender, solve the captcha on the portal, and download as usual. Each finished
download from a portal then lands on that tender by itself.

## Goals

- One click in the web app marks a tender as the user's **active tender** (30 minutes) and
  opens the portal.
- Every completed download from a known portal domain is uploaded to the active tender, with
  no further clicks.
- The popup shows the active tender, what is still expected from the portal, each file sent
  (or why it failed), and a **Stop** button.

## Non-goals

- Chrome Web Store listing (spec: unpacked or .zip).
- Plan 3's files panel on the tender page. Files the extension sends are attached on the
  server, but the web app lists them only once plan 3 task 7 lands.
- Starting analysis automatically (plan 5).

## Anti-goals (from the parent spec)

- The extension never makes a request to a portal, never touches captchas and never reads
  page content. It only reads the file the user has already saved.
- No file goes to the wrong tender. If the active tender changed or expired between the
  download and the upload, the upload is refused and the popup says why.

## Approaches

| | How the extension gets the bytes | Trade-off |
| --- | --- | --- |
| **A (chosen)** | Read the saved file from disk (`file://`) | Each user turns on "Allow access to file URLs" once. Never touches the portal. |
| B | Download the link again with the user's cookies | No setup, but it is a second portal request (ruled out by the spec), and NIC links are tied to the captcha and session, so it often fails. |
| C | User drops the file into the popup | Works everywhere, but it is the manual upload the extension exists to remove. |

**Spike result (2026-11-27, Playwright Chromium 1.62):** with `"host_permissions": ["file:///*"]`
in the manifest and file access allowed, the MV3 service worker can `fetch()` the path that
`chrome.downloads` reports, and gets the right bytes. No offscreen document is needed. Without
the host permission the read fails even with the toggle on.

## Design

**Backend**

- Two nullable columns on `users`: `active_tender_id` (FK tenders) and
  `active_tender_expires_at`. Migration `0003`.
- `PUT /active-tender {tender_id}` sets it for 30 minutes and returns it. `GET /active-tender`
  returns it, or `null` when unset or expired. `DELETE /active-tender` clears it (Stop).
- `POST /active-tender/files` (multipart `file`, form `tender_id`) attaches to the active
  tender, with the same checks and de-duplication as `POST /tenders/{id}/files`. If
  `tender_id` is no longer the active tender, it returns 409 and stores nothing. Each accepted
  file pushes the expiry to 30 minutes from then, so a long session does not time out halfway.
  The activity log records `via: extension`.
- CORS: the extension has a fixed ID (a `key` in its manifest). Its origin
  `chrome-extension://<id>` goes into `CORS_ORIGINS`, as the parent spec says.

**Web app**

- **Get documents** on a tender's page when its status is shortlisted, documents received or
  analysed. It sets the active tender, then opens the portal link in a new tab.
- While the tender is active, the button area says so and offers **Stop**.

**Extension** (Manifest V3, plain JavaScript modules, no build step)

- Sign in inside the popup with the app login and the server address (pre-filled from
  `config.js`). Tokens are kept in `chrome.storage.local`. An expired access token is refreshed
  once, and if the refresh fails the user is asked to sign in again.
- On a completed download, the extension checks whether its URL, final URL or referrer belongs
  to a portal domain. The defaults are `gem.gov.in`, `eprocure.gov.in` and
  `jharkhandtenders.gov.in`, including subdomains, and the list is editable in the popup.
  Then it asks the server for the active tender, reads the file and uploads it. Chrome's
  " (1)" de-duplication suffix is removed from the name so expected-document matching still
  works.
- If file access is off, the popup says so and opens Chrome's settings page for the extension.
- The toolbar badge shows how many files have been sent for the current tender.

**Tests**

- Backend pytest for the endpoints, expiry, the 409 guard, company scoping and CORS.
- Frontend Vitest for the button and the active state.
- `node --test` for the extension's logic (portal matching, file names, the download
  handler with fakes).
- One end-to-end run in Playwright Chromium: the real extension, backend and a fake portal.

## Builder's calls

- Active tender stored on `users` rather than in a new table: one row per user is all it is.
- Expiry extended on each file: the parent spec gives 30 minutes, and a slow captcha session
  should not drop files halfway.
- The popup shows the expected-documents checklist, so the user can see on the portal what is
  left to download.
- The server address is typed once, with a pre-filled default from `config.js` that is set
  before zipping.
