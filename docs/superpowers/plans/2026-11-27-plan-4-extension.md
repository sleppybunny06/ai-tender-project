# Plan 4: "Send to Tender App" Chrome extension

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A user clicks **Get documents** on a shortlisted tender, downloads files from the portal
as usual, and each finished download from a portal lands on that tender in the app by itself.

**Architecture:** The backend keeps one **active tender** per user (two columns on `users`, 30
minutes, extended on each file). A Manifest V3 extension watches `chrome.downloads`, and for each
completed download from a portal domain it reads the saved file through `file://` and posts it to
`POST /active-tender/files`. The web app's tender page sets and clears the active tender.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic (backend). Next.js 16, SWR, Vitest and MSW
(frontend). Plain ES-module JavaScript with `node --test` (extension). Playwright Chromium for the
end-to-end run.

**Spec:** `docs/superpowers/specs/2026-11-27-plan-4-extension-design.md` (this plan's design),
and its parent `docs/superpowers/specs/2026-11-24-tender-phase1-design.md` section 5.3 (a).
Builds on plans 1–3 (branch `feat/plan-3-documents`).

## Global Constraints

- The extension makes **no request to any portal**, does not inject scripts and has no
  `tabs`/`scripting`/`webRequest` permission. Permissions are exactly `downloads`, `storage`,
  host `file:///*`.
- The active tender lasts **30 minutes** (`ACTIVE_TENDER_MINUTES = 30`), and each accepted file
  resets it to 30 minutes from then.
- Only statuses `shortlisted`, `documents_received` and `analysed` can be made active. Others get
  409 `"Shortlist this tender before collecting its documents"`.
- Default portal domains are `gem.gov.in`, `eprocure.gov.in` and `jharkhandtenders.gov.in`. A
  host matches when it equals a domain or ends with `"." + domain`.
- The fixed extension ID is `bmlbapohahioobdobbmaeaokffhnkfgo`, from the `key` in
  `extension/manifest.json`. Its origin `chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo` goes
  in `CORS_ORIGINS`.
- Upload limits, allowed types and de-duplication are the existing plan 3 rules: the extension
  path reuses the same code, and no limit is duplicated in the extension.
- Every endpoint scopes by the caller's company. A tender from another company gives 404.
- Copy: the button reads **Get documents**. The stop control reads **Stop**. The extension's name
  is **Send to Tender App**.

## Review Focus

1. **A non-portal download while a tender is active** (a personal PDF from webmail): never
   uploaded, never logged. *Test in Task 4.*
2. **The active tender expired or was stopped before the download finished:** nothing is stored.
   The popup lists the file as not sent, with the reason and a **Retry** button. *Tests in Tasks 2
   and 4.*
3. **The backend is asleep or unreachable** (Render cold start): one automatic retry after
   5 seconds, then the entry fails with "The server is waking up or unreachable" and can be
   retried. *Test in Task 4.*
4. **File access is off in Chrome:** the read fails with a message that says to turn on "Allow
   access to file URLs". The popup shows the same warning with a button to Chrome's settings
   page. *Test in Task 4.*
5. **The same file downloaded twice:** Chrome saves `Tendernotice_1 (1).pdf`. It uploads as
   `Tendernotice_1.pdf`, still matches the expected name, and stays one attachment. *Tests in
   Tasks 2 and 4.*

---

## File Structure

```
backend/
  app/active_tender/__init__.py
  app/active_tender/routes.py     PUT/GET/DELETE /active-tender, POST /active-tender/files
  app/active_tender/schemas.py    ActiveTenderIn, ActiveTenderOut
  app/files/attach.py             attach_uploads(): the shared attach loop (moved out of files/routes.py)
  app/files/routes.py             upload_files() now calls attach_uploads()
  app/models.py                   User + active_tender_id, active_tender_expires_at
  app/config.py                   + active_tender_minutes
  alembic/versions/0003_active_tender.py
  tests/test_active_tender.py
frontend/src/
  lib/api.ts                      apiSend accepts "PUT"
  lib/types.ts                    + ActiveTender
  features/tenders/GetDocuments.tsx (+ .test.tsx)
  features/tenders/TenderDetail.tsx renders <GetDocuments>
extension/
  manifest.json  package.json  README.md
  icons/icon16.png icon32.png icon48.png icon128.png
  src/config.js     DEFAULT_BACKEND_URL, DEFAULT_PORTAL_DOMAINS
  src/portals.js    hostOf, isPortalDownload, normaliseDomain
  src/files.js      toFileUrl, uploadName, readSavedFile
  src/api.js        ApiError, createClient
  src/store.js      chrome.storage wrappers: session, domains, log
  src/handler.js    handleDownload, retryEntry
  src/background.js service worker wiring + badge
  popup/popup.html popup.css popup.js
  test/*.test.js
  e2e/e2e.mjs       manual end-to-end run (Playwright Chromium)
.github/workflows/extension-ci.yml
docs/deploy.md     + "Chrome extension" section, CORS_ORIGINS line
```

---

### Task 1: Active tender (backend)

**Files:** Create `backend/app/active_tender/{__init__,routes,schemas}.py`,
`backend/alembic/versions/0003_active_tender.py`, `backend/tests/test_active_tender.py`. Modify
`backend/app/models.py`, `backend/app/config.py`, `backend/app/main.py`.

**Interfaces:**
- `User.active_tender_id: Mapped[uuid.UUID | None]` (FK `tenders.id`, `ondelete="SET NULL"`),
  `User.active_tender_expires_at: Mapped[datetime | None]` (timestamptz). Migration `0003`
  (revises `0002`) adds both.
- `Settings.active_tender_minutes: int = 30`.
- `ActiveTenderIn(tender_id: UUID)`.
- `ActiveTenderOut(tender_id, title, portal, portal_ref, reference_no: str | None,
  portal_url: str | None, expected_documents: list[str], expires_at: datetime)`.
- `async def current_active_tender(session, user) -> Tender | None`: returns `None` when unset,
  expired, or the tender is not in the user's company.
- `PUT /active-tender` → `ActiveTenderOut`. `GET /active-tender` → `ActiveTenderOut | None`.
  `DELETE /active-tender` → 204. Activity actions are `tender.collect_started` and
  `tender.collect_stopped`.

- [ ] **Step 1: Write failing tests** in `test_active_tender.py` (reuse `make_tender` from
  `test_tender_files.py`; status `shortlisted` unless stated):
  - `test_put_sets_and_get_returns_it`: PUT → 200 with `tender_id`, `title`, and `expires_at`
    about 30 minutes ahead (±1 min). GET returns the same `tender_id`.
  - `test_get_is_null_when_unset`: `r.json() is None`.
  - `test_get_is_null_after_expiry`: set `active_tender_expires_at` to 1 minute ago in the DB,
    then GET returns `None`.
  - `test_put_new_or_dropped_tender_409`: statuses `new` and `dropped` → 409 with the exact copy
    from Global Constraints.
  - `test_put_other_company_tender_404`: a tender of `outsider`'s company → 404.
  - `test_delete_clears`: PUT, DELETE → 204, GET → `None`.
  - `test_active_tender_is_per_user`: admin sets, member GETs `None`.
  - `test_put_logs_activity`: one `ActivityLog` with action `tender.collect_started`.
- [ ] **Step 2: Run** `cd backend && ../../../../backend/.venv/Scripts/python -m pytest tests/test_active_tender.py -q`
  with `TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/tender_test_ext`.
  Expected: FAIL (404s, no module).
- [ ] **Step 3: Implement** the columns, migration, settings, schemas and routes, and include the
  router in `create_app`.
- [ ] **Step 4: Run** the file, then the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(active-tender): per-user active tender with 30-minute expiry`.

### Task 2: Upload to the active tender (backend)

**Files:** Create `backend/app/files/attach.py`. Modify `backend/app/files/routes.py`,
`backend/app/active_tender/routes.py`, `backend/tests/test_active_tender.py`,
`backend/tests/test_cors.py`, `docs/deploy.md`.

**Interfaces:**
- `async def attach_uploads(session, store, user, tender, uploads: list[UploadFile], kind: TenderFileKind, via: str | None = None) -> UploadOut`:
  the body of today's `upload_files`, moved unchanged, with the following addition. When `via`
  is set, the `tender.files_uploaded` activity details gain `"via": via`. `upload_files`
  becomes a thin call to it.
- `POST /active-tender/files`: multipart `file: UploadFile` (one per request) and form
  `tender_id: UUID`.
  - No current active tender → 409 `"No tender is collecting documents. Click Get documents in the app first."`.
  - `tender_id` differs from the active tender → 409
    `"The tender collecting documents has changed. Nothing was saved."`.
  - Otherwise `attach_uploads(..., kind="tender_document", via="extension")`. If anything was
    attached, `active_tender_expires_at` = now + `active_tender_minutes`. Returns `UploadOut`.

- [ ] **Step 1: Write failing tests:**
  - `test_upload_to_active_attaches_and_extends`: PUT, push the expiry down to now + 5 min in the
    DB, then POST `NIT.pdf`. Expect `attached[0].filename == "NIT.pdf"`, the file listed under
    `GET /tenders/{id}/files`, the expiry back at about 30 minutes, and activity details
    `via == "extension"`.
  - `test_upload_without_active_409_nothing_stored`: no PUT → 409. `StoredFile` count unchanged.
  - `test_upload_after_expiry_409`: expiry 1 minute ago → 409, nothing stored.
  - `test_upload_for_switched_tender_409`: PUT tender A, PUT tender B, then POST with
    `tender_id=A` → 409 with the "changed" copy. A has no files.
  - `test_upload_rejected_type_does_not_extend`: `setup.exe` → 200 with `rejected[0].status == 415`,
    and the expiry unchanged.
  - `test_same_bytes_twice_one_attachment`: POST the same bytes as `Tendernotice_1.pdf` twice.
    The tender has one file, and `expected[0].received` is true when the expected name is
    `tendernotice_1.PDF`.
  - In `test_cors.py`, `test_extension_preflight_for_upload`: OPTIONS `/active-tender/files`
    from the extension origin with request headers `authorization` → the allow-origin header
    is the extension origin.
- [ ] **Step 2: Run** the tests. Expected: the new ones FAIL. The existing
  `test_tender_files.py` still passes.
- [ ] **Step 3: Implement** `attach.py`, refactor `upload_files`, add the endpoint.
- [ ] **Step 4: Run** the full backend suite. Expected: PASS.
- [ ] **Step 5: Docs.** In `docs/deploy.md`, the `CORS_ORIGINS` row gains the extension origin,
  and the CORS note at line ~198 says the extension calls the backend directly.
- [ ] **Step 6: Commit** `feat(active-tender): extension upload endpoint with tender guard`.

### Task 3: Get documents button (frontend)

**Files:** Create `frontend/src/features/tenders/GetDocuments.tsx`, `GetDocuments.test.tsx`.
Modify `frontend/src/lib/api.ts`, `frontend/src/lib/types.ts`,
`frontend/src/features/tenders/TenderDetail.tsx`, `TenderDetail.test.tsx`.

**Interfaces:**
- `apiSend` method type becomes `"POST" | "PUT" | "PATCH" | "DELETE"`.
- `interface ActiveTender { tender_id: string; title: string; portal: Portal; portal_ref: string; reference_no: string | null; portal_url: string | null; expected_documents: string[]; expires_at: string }`.
- `export function GetDocuments({ tender }: { tender: Tender })`: SWR key `"active-tender"`.
  It renders nothing for statuses other than `shortlisted`, `documents_received` and
  `analysed`.
  - Not active: a **Get documents** button. On click: `apiSend("PUT", "active-tender", { tender_id })`,
    update the SWR cache, then `window.open(tender.portal_url, "_blank", "noopener,noreferrer")`
    when there is a portal URL.
  - Active for this tender: "Collecting documents until HH:MM IST. Downloads from the portal are
    sent here by the Send to Tender App extension." plus a **Stop** button (DELETE, cache set to
    `null`).
  - Active for another tender: below the button, "Collecting for another tender: <title>.
    Get documents here switches to this one."
  - A failed request shows the server's `detail` under the button.
- `TenderDetail` renders `<GetDocuments tender={t} />` in the header's action row, before
  "Open on portal".

- [ ] **Step 1: Write failing tests** in `GetDocuments.test.tsx` (MSW, `renderWithSWR`,
  fixtures):
  - `hidden for new and dropped tenders`: no button with name "Get documents".
  - `get documents sets the active tender and opens the portal`: the PUT body equals
    `{ tender_id: "t1" }`, and `window.open` (spied) was called with the fixture's `portal_url`,
    `"_blank"` and `"noopener,noreferrer"`. Then the "Collecting documents" text shows.
  - `stop clears the active tender`: GET returns active for `t1`. Clicking Stop sends a DELETE,
    and the **Get documents** button is back.
  - `notes another tender collecting`: GET returns active for `t9` titled "Road repair". The
    text includes "Collecting for another tender: Road repair".
  - `shows the server error`: PUT → 409 `{detail: "Shortlist this tender before collecting its documents"}`.
    That text shows.
  - In `TenderDetail.test.tsx`, the `serve` helper also answers `GET active-tender` with `null`.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/features/tenders`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `npm test`, `npx tsc --noEmit`, `npm run lint`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(frontend): Get documents button sets the active tender`.

### Task 4: Extension core logic

**Files:** Create `extension/package.json` (`{"name": "send-to-tender-app", "private": true,
"type": "module", "scripts": {"test": "node --test test/"}}`), `extension/src/{config,portals,files,api,handler}.js`,
`extension/test/{portals,files,api,handler}.test.js`.

**Interfaces:**
- `config.js`: `export const DEFAULT_BACKEND_URL = ""`,
  `export const DEFAULT_PORTAL_DOMAINS = ["gem.gov.in", "eprocure.gov.in", "jharkhandtenders.gov.in"]`,
  `export const RETRY_DELAY_MS = 5000`.
- `portals.js`:
  - `hostOf(url: string): string | null`: `blob:https://x/...` gives `x`. Lower-cased.
    Unparseable, `data:` or `file:` gives `null`.
  - `isPortalDownload(item: {url?, finalUrl?, referrer?}, domains: string[]): boolean`: any of
    the three hosts matches.
  - `normaliseDomain(input: string): string | null`: trims, lower-cases, and drops the scheme,
    path, port and a leading `*.`. Returns `null` unless the result is a hostname with a dot, or
    `localhost`.
- `files.js`:
  - `toFileUrl(path: string): string`: Windows `C:\a b\c#1.pdf` gives
    `file:///C:/a%20b/c%231.pdf`. POSIX `/home/u/x.pdf` gives `file:///home/u/x.pdf`.
  - `uploadName(path: string): string`: the basename with one trailing ` (N)` before the
    extension removed.
  - `readSavedFile(path, fetchFn = fetch): Promise<Blob>`: failure throws
    `Error(FILE_ACCESS_HELP)`, where `FILE_ACCESS_HELP` =
    `"Chrome blocked reading the file. Turn on \"Allow access to file URLs\" for Send to Tender App, then retry."`.
- `api.js`:
  - `class ApiError extends Error { status: number }`. Status 0 means unreachable, with the
    message `"The server is waking up or unreachable."`.
  - `createClient({ storage, fetchFn })`, where `storage` is
    `{ getSession(): Promise<Session|null>, setSession(s), clearSession() }` and `Session` is
    `{ baseUrl, email, accessToken, refreshToken }`. The client returns:
    - `login(baseUrl, email, password)`: POST `/auth/login`. It strips trailing slashes from
      `baseUrl` and saves the session.
    - `signOut()`
    - `getActiveTender(): Promise<ActiveTender|null>`
    - `clearActiveTender()`
    - `tenderFiles(tenderId)`: GET `/tenders/{id}/files`.
    - `uploadToActive(tenderId, filename, blob): Promise<UploadOut>`: multipart with `file` and
      `tender_id`.
  - Each authed call sends `Authorization: Bearer`. A 401 triggers one POST `/auth/refresh`. If
    that works, the client saves the new tokens and retries. If it fails, it clears the session
    and throws `ApiError(401, "Signed out. Sign in again from the extension.")`. A non-2xx
    response throws `ApiError(status, body.detail || "Request failed (N)")`.
- `handler.js`:
  - `handleDownload(item, deps): Promise<LogEntry|null>`, where `deps` is
    `{ client, readFile(path): Promise<Blob>, getDomains(): Promise<string[]>, log: { add(e), update(id, patch) }, sleep(ms), now(): number }`.
  - `LogEntry` is `{ id, downloadId, path, filename, tenderId: string|null, tenderTitle: string|null, status: "sending"|"sent"|"failed"|"skipped", message: string|null, at: number }`.
  - The order of checks: not `complete` or not a portal download → `null` (nothing logged). No
    session → `failed` "Not signed in to Send to Tender App." No active tender → `skipped`
    "No tender is collecting documents. Click Get documents in the app, then retry." The read
    fails → `failed` with `FILE_ACCESS_HELP`. Upload: status 0, 502, 503 or 504 → `sleep(RETRY_DELAY_MS)`
    and one retry. `attached` non-empty → `sent`. `rejected[0]` → `failed` with its message. An
    `ApiError` → `failed` with its message.
  - `retryEntry(entry, deps)` re-runs from the active-tender check, using `entry.path`, and
    updates the same entry.

- [ ] **Step 1: Write failing tests** (`node:test` and `node:assert/strict`, with fakes for
  `fetchFn`, `storage` and `deps`):
  - portals: GeM `https://bidplus.gem.gov.in/showbidDocument/123` matches. `https://evilgem.gov.in.example.com/x`
    does not. A referrer-only match on `https://jharkhandtenders.gov.in/nicgep/app` matches.
    `blob:https://bidplus.gem.gov.in/uuid` matches. `normaliseDomain("https://Tenders.Example.gov.in/path")`
    gives `"tenders.example.gov.in"`, and `normaliseDomain("not a domain")` gives `null`.
  - files: the two `toFileUrl` cases above. `uploadName("C:\\D\\Tendernotice_1 (1).pdf")` gives
    `"Tendernotice_1.pdf"`. `uploadName("/d/BOQ (12).xls")` gives `"BOQ.xls"`.
    `uploadName("/d/Annexure.pdf")` is unchanged. `readSavedFile` with a rejecting fetch throws
    `FILE_ACCESS_HELP`.
  - api: `login` posts JSON to `${base}/auth/login`, strips the trailing slash, and saves tokens.
    `401 → refresh → retry succeeds` (two tokens saved, three fetch calls). `refresh fails →
    session cleared, ApiError 401`. A network error gives `ApiError` status 0. `uploadToActive`
    sends `FormData` with `tender_id` and `file` named with the given filename.
  - handler: `ignores non-portal download` (`log.add` never called, returns `null`).
    `ignores incomplete download`. `skipped when no active tender`. `failed when not signed in`.
    `sent on success`: the uploaded filename is the `uploadName` of the path, and the entry has
    the tender title. `file read failure shows file access help`. `retries once when server
    unreachable` (sleep called with 5000, then `sent`). `fails after second unreachable`.
    `rejected file shows server message`. `retryEntry resends a failed entry`.
- [ ] **Step 2: Run** `cd extension && npm test`. Expected: FAIL (modules missing).
- [ ] **Step 3: Implement** the modules.
- [ ] **Step 4: Run** `npm test`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(extension): portal matching, file reading, API client and download handler`.

### Task 5: Extension shell (manifest, worker, popup, packaging)

**Files:** Create `extension/manifest.json`, `extension/src/store.js`, `extension/src/background.js`,
`extension/popup/{popup.html,popup.css,popup.js}`, `extension/icons/*.png`, `extension/README.md`,
`.github/workflows/extension-ci.yml`. Modify `docs/deploy.md`.

**Interfaces:**
- `manifest.json`: MV3, `name` "Send to Tender App", `version` "0.1.0", `key` (the fixed public
  key that gives the ID in Global Constraints), `permissions: ["downloads", "storage"]`,
  `host_permissions: ["file:///*"]`, `background: { service_worker: "src/background.js", type: "module" }`,
  `action.default_popup: "popup/popup.html"`, `icons`, and
  `minimum_chrome_version: "116"`.
- `store.js` wraps `chrome.storage.local`:
  - `sessionStore` (`getSession`/`setSession`/`clearSession` under key `session`).
  - `getDomains()`/`setDomains(list)` (key `domains`, default `DEFAULT_PORTAL_DOMAINS`).
  - `log` (`add`/`update`/`list`/`clear`, key `log`, newest first, capped at 50).
- `background.js`: `chrome.downloads.onChanged` → when `state.current === "complete"`,
  `chrome.downloads.search({id})` → `handleDownload`. It handles popup messages
  `{type: "retry", id}` and `{type: "stopped"}`. The badge shows the count of `sent` entries for
  the current active tender, green `#15803d`, and is cleared when there is no active tender.
- Popup states, in order:
  1. Signed out: the server address (pre-filled from storage or `DEFAULT_BACKEND_URL`), email,
     password, and **Sign in**.
  2. File access off (`chrome.extension.isAllowedFileSchemeAccess()` false): a warning with an
     **Open extension settings** button (`chrome.tabs.create({url: "chrome://extensions/?id=" + chrome.runtime.id})`).
  3. No active tender: "No tender is collecting documents. Open a shortlisted tender in the app
     and click Get documents."
  4. Active: title, reference, "until HH:MM", the expected documents with ✓ or ○ (from
     `tenderFiles`), and **Stop**.
  - Below the state comes the recent log: filename, tender title, and status (sent ✓ / failed
    with message and **Retry** / skipped with message and **Retry**). The footer holds the portal
    domains editor (add/remove, validated by `normaliseDomain`) and **Sign out**.
- `README.md`: install unpacked or from the .zip, turn on "Allow access to file URLs", sign in,
  set `DEFAULT_BACKEND_URL` in `src/config.js` before zipping, and the
  `Compress-Archive` one-liner that zips `manifest.json`, `src`, `popup` and `icons`.
- `extension-ci.yml`: on changes under `extension/**`, Node 24, `npm test` in `extension/`.

- [ ] **Step 1: Write** the manifest, `store.js`, `background.js`, the popup and the icons
  (16/32/48/128 px PNG: a blue square with a white down arrow, generated once by a throwaway
  script).
- [ ] **Step 2: Check** it loads. Run a headless Playwright Chromium with
  `--load-extension=extension` and confirm the service worker URL starts with
  `chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo/`. The popup page opens with no console
  errors.
- [ ] **Step 3: Run** `cd extension && npm test`. Expected: PASS.
- [ ] **Step 4: Docs:** add a "Chrome extension" section to `docs/deploy.md` (zip, share, ID,
  CORS) that links `extension/README.md`.
- [ ] **Step 5: Commit** `feat(extension): manifest, service worker, popup and packaging`.

### Task 6: End-to-end run in real Chromium

**Files:** Create `extension/e2e/e2e.mjs`. Modify `extension/README.md` (how to run it).

**Interfaces:**
- Env: `E2E_BACKEND_URL` (default `http://127.0.0.1:8000`), `E2E_EMAIL`, `E2E_PASSWORD`. It
  resolves `playwright` from `PLAYWRIGHT_MODULE` or the normal resolution.
- The script:
  1. Through the API, it logs in, creates a manual tender with expected documents
     `["NIT_E2E.pdf"]`, and shortlists it.
  2. It starts a fake portal on `localhost:8765` (a download link with
     `Content-Disposition: attachment; filename="NIT_E2E.pdf"`) and a non-portal site on
     `127.0.0.1:8766`.
  3. It launches Chromium with the extension, opens the popup page, signs in through the form,
     and adds `localhost` in the domains editor.
  4. Through the API it PUTs the active tender, then downloads from both sites.
  5. It asserts that `GET /tenders/{id}/files` lists `NIT_E2E.pdf` with `expected[0].received`,
     that the non-portal file is absent, and that the popup log shows NIT_E2E.pdf as sent.
  6. It clicks Stop in the popup. `GET /active-tender` is null.

- [ ] **Step 1: Start** the backend on `tender_test_ext` with `FILE_STORE=local` and
  `CORS_ORIGINS='["chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo"]'`, and create an admin
  with `python -m app.cli`.
- [ ] **Step 2: Run** `node extension/e2e/e2e.mjs`. Expected: `E2E PASS`, with each check
  printed.
- [ ] **Step 3: Commit** `test(extension): end-to-end run in Chromium`.
