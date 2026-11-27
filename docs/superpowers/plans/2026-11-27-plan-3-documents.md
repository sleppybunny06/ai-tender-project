# Plan 3: Documents

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tender documents and company documents can be uploaded, stored privately, de-duplicated,
listed and downloaded. Each tender shows which expected documents have arrived. The company profile
holds the details annexures will need. This is the base the AI reader (plan 5) works from.

**Architecture:** A `FileStore` interface with two implementations: local disk (tests and dev) and
Supabase Storage via its REST API with the project's server-side secret key (production). Plain
**upload** is the way in (spec 5.3 b); the Chrome extension (plan 4) comes after plan 5. Blobs are
keyed by SHA-256, so the same file is stored once however often it is attached. Nothing is ever
hard-deleted: removing an attachment hides it, and the blob stays as a record. Downloads go through
an auth-checked endpoint that returns a short-lived signed URL.

**Tech Stack:** FastAPI + `python-multipart`, SQLAlchemy 2, Alembic, httpx (Supabase Storage REST),
Next.js 16 frontend (existing proxy), Vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-11-24-tender-phase1-design.md`: 5.1 (file storage and
records), 5.3 (b) plain upload and the expected-documents checklist, 5.5 company profile and
document library, 5.9 (files private, signed URLs). Builds on plans 1–2 (branch `feat/plan-2-frontend`).

**Deviation from spec, decided 2026-11-27:** the active tier starts on **Supabase Storage**
(1 GB free, no payment method) instead of Cloudflare R2, because enabling R2 requires a payment
method on file. `FILE_STORE` selects the implementation, so an R2/S3 store can be added later
without touching callers.

## Global Constraints

- Files are **never hard-deleted**. Removing an attachment sets `removed_at`; the blob and its
  row stay.
- Storage key = `blobs/<sha256[:2]>/<sha256>`. One blob per (company, sha256).
- Allowed upload types (by extension, case-insensitive): `.pdf .xls .xlsx .doc .docx .zip .jpg
  .jpeg .png .csv .txt`. Anything else → 415, nothing stored.
- `MAX_UPLOAD_BYTES` default **25 MB** per file (setting), larger → 413. ZIPs are unpacked on the
  server: at most **100 entries** and **150 MB** total uncompressed, entries with disallowed
  extensions are skipped (reported), nested ZIPs are not unpacked, paths are flattened (no
  directories, no `..`).
- The bucket is **private**. Downloads: `GET /files/{stored_file_id}/url` → `{url, expires_in: 300}`
  after checking the file belongs to the caller's company. URLs expire after 5 minutes.
- `STORAGE_QUOTA_BYTES` default **1 073 741 824** (Supabase free 1 GB). Usage = sum of distinct blob
  sizes. The meter warns at 70% and 90%.
- Secrets: `SUPABASE_URL` (`https://<ref>.supabase.co`), `SUPABASE_SECRET_KEY`, `STORAGE_BUCKET`
  (default `tender-files`), `FILE_STORE` = `local` | `supabase` (default `local`),
  `LOCAL_FILE_DIR` (default `./data/files`). Never logged or returned by any endpoint.
- Every row carries `company_id`; every endpoint scopes by the caller's company. An id from
  another company → 404.
- Profile identifier formats: PAN `^[A-Z]{5}[0-9]{4}[A-Z]$`, GSTIN
  `^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$`, IFSC `^[A-Z]{4}0[A-Z0-9]{6}$`. Input is
  upper-cased and trimmed before checking. Empty is allowed.
- Frontend uploads go through the existing proxy with the `X-Requested-With: tender-app` header
  and `multipart/form-data`.

## Review Focus

1. **The same file uploaded twice, or the same NIT attached to two tenders:** stored once, attached
   where asked, no error. *Test in Task 3.*
2. **A huge file, a ZIP bomb, or a non-document (`.exe`):** a clear 413/415 message, nothing
   stored, and other files in the same batch still succeed. *Tests in Tasks 3 and 4.*
3. **Expected names that differ in case or spacing** (`tendernotice_1.PDF` against
   `Tendernotice_1.pdf`) count as received. *Test in Task 4.*
4. **Someone asks for a file id from another company, or a removed attachment:** 404; signed URLs
   expire. *Test in Task 4.*
5. **The backend is asleep or a file is over the limit while uploading from the browser:** the
   panel shows the server's message per file, and the files that worked stay listed.
   *Test in Task 7.*

---

## File Structure

```
backend/
  app/files/
    store.py          FileStore protocol, LocalFileStore, SupabaseFileStore, get_file_store()
    service.py        ingest_upload(): checks, ZIP unpacking, dedupe, blob + StoredFile row
    routes.py         /tenders/{id}/files, /files/{id}/url, /storage/usage
  app/library/routes.py   /library (company documents), /library/types
  app/company/routes.py   /company/profile
  app/models.py           + StoredFile, TenderFile, LibraryDocument, CompanyProfile
  alembic/versions/0002_documents.py
  tests/test_file_store.py  test_file_ingest.py  test_tender_files.py  test_library.py  test_profile.py
frontend/src/
  lib/api.ts              + apiUpload()
  lib/types.ts            + StoredFile, TenderFile, TenderFiles, LibraryDocument, CompanyProfile, StorageUsage
  features/files/TenderFilesPanel.tsx      (used by TenderDetail)
  features/library/LibraryPage.tsx  StorageMeter.tsx
  features/company/ProfileForm.tsx
  app/(app)/library/page.tsx  app/(app)/company/page.tsx
docs/deploy.md            + "File storage (Supabase Storage)"
```

---

### Task 1: File store

**Files:** Create `backend/app/files/__init__.py`, `backend/app/files/store.py`,
`backend/tests/test_file_store.py`. Modify `backend/app/config.py`.

**Interfaces:**
- Settings additions: `file_store: Literal["local","supabase"] = "local"`,
  `local_file_dir: str = "./data/files"`, `supabase_url: str = ""`, `supabase_secret_key: str = ""`,
  `storage_bucket: str = "tender-files"`, `max_upload_bytes: int = 26_214_400`,
  `storage_quota_bytes: int = 1_073_741_824`.
- `class FileStore(Protocol)`: `async put(key: str, data: bytes, content_type: str) -> None`
  (idempotent: an existing key is overwritten or kept), `async get(key: str) -> bytes`,
  `async exists(key: str) -> bool`, `async signed_url(key: str, filename: str, expires_in: int) -> str`.
- `LocalFileStore(root: Path)`: files under root; `signed_url` returns
  `file://` + path (dev only; documented as such).
- `SupabaseFileStore(base_url, secret_key, bucket, client: httpx.AsyncClient | None = None)`:
  - put → `POST {base}/storage/v1/object/{bucket}/{key}` with header `x-upsert: true`
  - get → `GET {base}/storage/v1/object/{bucket}/{key}`
  - exists → `HEAD` the same URL (404 → False)
  - signed_url → `POST {base}/storage/v1/object/sign/{bucket}/{key}` with
    `{"expiresIn": n, "download": filename}`, returning `base + "/storage/v1" + signedURL`
  - headers `apikey` and `Authorization: Bearer <secret>`. Non-2xx raises `FileStoreError`
    (message without the key). Retries 5xx and network errors twice, using
    `sources.http.send_with_retry`.
  - `async ensure_bucket()`: `POST /storage/v1/bucket {"id": bucket, "name": bucket, "public": false}`;
    409 or "already exists" is fine.
- `get_file_store() -> FileStore` (cached): picks by `settings.file_store`. `supabase` with a
  missing URL or key raises at startup with a clear message.
- `blob_key(sha256: str) -> str` = `blobs/<sha256[:2]>/<sha256>`.

- [ ] **Step 1: Write failing tests:** `test_local_put_get_exists_roundtrip` (tmp_path);
  `test_blob_key_layout`; with respx: `test_supabase_put_sends_upsert_and_auth` (asserts URL,
  `x-upsert: true`, `apikey` header, body bytes); `test_supabase_get_returns_bytes`;
  `test_supabase_exists_false_on_404`; `test_supabase_signed_url_uses_download_name_and_expiry`
  (request JSON `{"expiresIn": 300, "download": "NIT.pdf"}`, returned URL starts with
  `https://ref.supabase.co/storage/v1/object/sign/`); `test_supabase_error_message_has_no_key`;
  `test_ensure_bucket_tolerates_existing`; `test_factory_rejects_supabase_without_key`.
- [ ] **Step 2: Run** `cd backend && .venv/Scripts/python -m pytest tests/test_file_store.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `store.py` and the settings.
- [ ] **Step 4: Run.** Expected: PASS. Then the full suite: PASS.
- [ ] **Step 5: Commit** `feat(files): FileStore with local and Supabase Storage backends`.

### Task 2: Document tables

**Files:** Modify `backend/app/models.py`. Create `backend/alembic/versions/0002_documents.py`,
`backend/tests/test_document_models.py`.

**Interfaces** (all with `id: UUID`, `created_at`, `updated_at`, `company_id`):
- `StoredFile(sha256: str(64), size: int, content_type: str, storage_key: str, original_name: str)`,
  unique `(company_id, sha256)`.
- `TenderFile(tender_id: FK tenders, stored_file_id: FK stored_files, filename: str,
  kind: str ["tender_document"|"extra"], uploaded_by: FK users | None, removed_at: datetime | None)`,
  index on `tender_id`.
- `LibraryDocument(doc_type: str, title: str, stored_file_id: FK stored_files, filename: str,
  valid_from: date | None, valid_until: date | None, year: str | None (e.g. "2025-26"),
  notes: str | None, uploaded_by: FK users | None, removed_at: datetime | None)`.
- `CompanyProfile(company_id unique, legal_name, registered_address, pan, gstin, cin, udyam,
  year_of_incorporation: int | None, signatory_name, signatory_designation, phone, email,
  bank_account_name, bank_account_number, bank_ifsc, bank_name_branch, turnover: JSONB list of
  {"year": str, "amount_inr": str}, extras: JSONB dict[str,str])`. All text fields nullable.
- Migration `0002` creates the four tables. Autogenerate, then check it by hand. Downgrade drops
  them.

- [ ] **Step 1: Write failing tests:** `test_stored_file_unique_per_company_sha`;
  `test_tender_file_defaults_not_removed`; `test_company_profile_one_per_company`;
  `test_profile_turnover_defaults_empty_list`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the models and migration (`alembic revision --autogenerate --rev-id 0002 -m documents`
  against the dev DB, then review).
- [ ] **Step 4: Run** the full suite. Expected: PASS. Also `alembic upgrade head` then
  `alembic downgrade 0001` then `alembic upgrade head` on the dev DB: all succeed.
- [ ] **Step 5: Commit** `feat(files): document tables and migration 0002`.

### Task 3: Ingesting uploads

**Files:** Create `backend/app/files/service.py`, `backend/tests/test_file_ingest.py`.

**Interfaces:**
- `class UploadRejected(Exception)`: `status: int` (413 or 415), `message: str`.
- `@dataclass IngestedFile(stored: StoredFile, filename: str, from_zip: str | None)`.
- `@dataclass IngestResult(files: list[IngestedFile], skipped: list[str])`, where `skipped` holds
  messages such as `"setup.exe (inside docs.zip): file type not allowed"`.
- `async ingest_upload(session, store: FileStore, company_id: UUID, filename: str, data: bytes,
  content_type: str | None) -> IngestResult`:
  1. Clean the filename: take the basename only, strip control characters, cap at 200
     characters, keep the extension. Empty name → `"file"`.
  2. Extension not allowed → `UploadRejected(415, "<name>: file type not allowed")`.
  3. `len(data) > max_upload_bytes` → `UploadRejected(413, "<name>: larger than 25 MB")`, with
     the limit shown in MB.
  4. `.zip` → unpack within the limits in Global Constraints. Each allowed entry goes through
     steps 5–6. Disallowed entries and nested ZIPs go into `skipped`. Exceeding a limit, or a
     corrupt ZIP → `UploadRejected(413/415, …)` with nothing stored. A ZIP whose entries are all
     skipped → 415 "no supported documents inside".
  5. SHA-256 the bytes. If a `StoredFile` with that (company, sha) exists, reuse it (no upload).
     Otherwise `store.put(blob_key(sha), data, content_type)` and insert the row.
     `content_type` comes from the extension (`mimetypes`), not from the client.
  6. Return the `IngestedFile` list in input order.
- `async storage_usage(session, company_id) -> StorageUsage(used_bytes: int, quota_bytes: int,
  percent: float, level: Literal["ok","warn","critical"])`: `warn` at ≥70%, `critical` at ≥90%.

- [ ] **Step 1: Write failing tests** (LocalFileStore on tmp_path):
  `test_pdf_stored_with_sha_key`; `test_same_bytes_twice_stored_once` (one StoredFile, one blob,
  two results); `test_disallowed_extension_415_nothing_stored`; `test_too_large_413`;
  `test_filename_path_and_control_chars_cleaned` (`"../../a\x00b.pdf"` → `"ab.pdf"`);
  `test_zip_unpacked_and_flattened` (entries `docs/NIT.pdf`, `BOQ.xls` → two files named
  `NIT.pdf`, `BOQ.xls`, `from_zip="pack.zip"`); `test_zip_skips_disallowed_and_nested`;
  `test_zip_bomb_rejected` (an entry declaring more than 150 MB uncompressed → 413, nothing
  stored); `test_zip_too_many_entries_rejected` (101 entries); `test_corrupt_zip_415`;
  `test_content_type_from_extension_not_client`; `test_storage_usage_levels` (quota set small:
  ok, warn and critical).
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** Use `zipfile.ZipFile` and check `ZipInfo.file_size` before reading.
  Read each entry with a capped read, so a lying header can't exceed the cap.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(files): upload ingest with type/size checks, ZIP unpacking and dedupe`.

### Task 4: Tender files API

**Files:** Create `backend/app/files/routes.py`, `backend/tests/test_tender_files.py`. Modify
`backend/app/main.py` (router), `backend/requirements.txt` (+ `python-multipart>=0.0.12`),
`backend/pyproject.toml`.

**Interfaces:**
- `POST /tenders/{tender_id}/files` (logged in), multipart field `files` (one or more), optional
  form field `kind` = `tender_document` (default) | `extra` → 200
  `{"attached": [TenderFileOut…], "rejected": [{"filename", "status", "message"}…], "skipped": [str…]}`.
  Each file is ingested on its own, so one rejection doesn't stop the others. Attaching a stored
  file already attached (not removed) to the same tender returns the existing attachment (no
  duplicate). The first non-removed `tender_document` moves the tender from `new` or `shortlisted`
  to `documents_received`, and any upload of a `tender_document` clears `documents_changed`. Activity
  `tender.files_uploaded` with the filenames.
- `GET /tenders/{tender_id}/files` →
  `{"files": [TenderFileOut…], "expected": [{"name": str, "received": bool, "file_id": UUID | None}…],
  "unexpected": [UUID…]}`. A file matches an expected name when the two are equal after
  normalising: lower-case, trim, collapse whitespace. `unexpected` lists `tender_document` files
  that match no expected name (empty when the tender has no expected list).
- `DELETE /tenders/{tender_id}/files/{file_id}` → 204. Sets `removed_at` and keeps the blob.
  Activity `tender.file_removed`.
- `GET /files/{stored_file_id}/url` → `{"url": str, "expires_in": 300}`. 404 unless the stored
  file belongs to the caller's company and is referenced by at least one non-removed
  TenderFile or LibraryDocument. The filename is the referencing row's name.
- `GET /storage/usage` → `StorageUsage`.
- `TenderFileOut {id, stored_file_id, filename, kind, size, content_type, uploaded_by_name: str | None, created_at}`.

- [ ] **Step 1: Write failing tests** (client fixture; override `get_file_store` with a
  LocalFileStore on tmp_path): `test_upload_attaches_and_lists`;
  `test_batch_with_bad_file_keeps_good_ones` (a pdf and an exe → one attached, one rejected
  415); `test_same_file_twice_same_tender_no_duplicate`;
  `test_same_file_two_tenders_one_blob`;
  `test_expected_documents_matched_case_insensitive` (`Tendernotice_1.pdf` expected,
  `tendernotice_1.PDF` uploaded → received); `test_unexpected_files_listed`;
  `test_status_moves_to_documents_received_and_clears_changed`;
  `test_extra_kind_does_not_change_status`;
  `test_remove_hides_file_keeps_blob` (row has `removed_at`, blob still exists, list excludes it,
  `url` endpoint → 404); `test_url_for_other_company_file_404`;
  `test_url_returns_signed_url_with_expiry`; `test_upload_requires_login`;
  `test_upload_to_other_company_tender_404`; `test_storage_usage_endpoint`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.** FastAPI `UploadFile` list; read each with a cap of
  `max_upload_bytes + 1`, so an oversize file is rejected without reading it all into memory.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(files): tender file upload, list, remove and signed download URLs`.

### Task 5: Document library API

**Files:** Create `backend/app/library/__init__.py`, `backend/app/library/routes.py`,
`backend/tests/test_library.py`. Modify `backend/app/main.py`.

**Interfaces:**
- `STARTER_DOC_TYPES` (exact list from spec 5.5): `"GST certificate"`, `"PAN card"`,
  `"Incorporation certificate"`, `"MSME/Udyam certificate"`, `"ISO certificate"`,
  `"Audited balance sheet"`, `"CA turnover certificate"`, `"Experience certificate"`,
  `"Work order"`, `"Power of attorney"`, `"EPF registration"`, `"ESI registration"`,
  `"Labour licence"`, `"No-blacklisting declaration"`, `"Other"`.
- `GET /library/types` → STARTER_DOC_TYPES plus distinct types already used, starter order
  first, then alphabetical.
- `POST /library` multipart: `file` (one), `doc_type` (required, trimmed, at most 100 chars),
  `title` (default filename stem), `valid_from`, `valid_until` (ISO dates, optional;
  `valid_until < valid_from` → 422), `year`, `notes` → 201 `LibraryDocumentOut`. A ZIP is
  rejected here (415 "upload library documents one at a time").
- `GET /library?doc_type=` → non-removed documents, newest first.
- `PATCH /library/{id}` → `doc_type`, `title`, `valid_from`, `valid_until`, `year`, `notes`.
- `DELETE /library/{id}` → 204 (soft, `removed_at`).
- `LibraryDocumentOut {id, doc_type, title, filename, stored_file_id, size, valid_from, valid_until,
  year, notes, expired: bool, expires_soon: bool, created_at}`: `expired` when `valid_until < today`
  (IST); `expires_soon` when it's within 30 days.
- Activity: `library.added`, `library.updated`, `library.removed`.

- [ ] **Step 1: Write failing tests:** `test_add_list_document`; `test_types_include_starter_and_custom`;
  `test_validity_flags_expired_and_soon`; `test_valid_until_before_from_422`;
  `test_zip_rejected_in_library`; `test_patch_updates_fields`; `test_delete_is_soft`;
  `test_other_company_document_404`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(library): company document library API`.

### Task 6: Company profile API

**Files:** Create `backend/app/company/__init__.py`, `backend/app/company/routes.py`,
`backend/tests/test_profile.py`. Modify `backend/app/main.py`.

**Interfaces:**
- `GET /company/profile` → `CompanyProfileOut` (every field; an empty profile is created on
  first read).
- `PUT /company/profile` (logged in) with the full `CompanyProfileIn` → 200. Checks the formats in
  Global Constraints: 422 with field names. `email` is an EmailStr. `year_of_incorporation` is
  1800 to the current year. `turnover` items must be `{"year": "YYYY-YY", "amount_inr": decimal string ≥ 0}`,
  at most 10 years. `extras` has at most 50 keys, each key at most 100 characters. Activity
  `company.profile_updated` lists the changed field names only, never their values.

- [ ] **Step 1: Write failing tests:** `test_empty_profile_on_first_read`;
  `test_put_and_get_roundtrip_uppercases_ids` (lowercase `pan` input stored upper-case);
  `test_invalid_pan_gstin_ifsc_422` (each field named in the error);
  `test_turnover_validation`; `test_activity_lists_changed_fields_not_values` (the activity
  details contain `"pan"` but not the PAN value); `test_requires_login`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(company): company profile API with ID format checks`.

### Task 7: Tender files panel (frontend)

**Files:** Create `frontend/src/features/files/TenderFilesPanel.tsx`,
`TenderFilesPanel.test.tsx`. Modify `frontend/src/lib/api.ts`, `frontend/src/lib/types.ts`,
`frontend/src/features/tenders/TenderDetail.tsx` (replace the plain "Documents on the portal"
card with the panel).

**Interfaces:**
- `apiUpload<T>(path: string, form: FormData): Promise<T>`: POST with the CSRF header and **no**
  content-type (the browser sets the boundary). Same error handling as `apiSend`.
- `TenderFilesPanel({tenderId, onChanged})`:
  - **Expected documents** list. Each name shows ✅ (received) with its file, or "Not received
    yet". When there is no expected list: "The portal listed no documents for this tender."
  - **Uploaded files** list: filename, size (KB/MB), who uploaded it, when, a **Download** button
    (calls `/files/{id}/url`, then `window.open(url, "_blank", "noopener")`), a **Remove** button
    (confirm "Remove <name> from this tender? The file is kept on record."), and an "Unexpected"
    badge for files the portal didn't list.
  - **Upload area:** drag-and-drop zone plus a "Choose files" button (multiple; accept
    `.pdf,.xls,.xlsx,.doc,.docx,.zip,.jpg,.jpeg,.png,.csv,.txt`), and a kind select ("Tender
    document" / "Other file for this tender"). While uploading it shows "Uploading N files…".
    Afterwards it shows one line per rejected or skipped file, with the server's message, and
    "Uploaded N files." `onChanged` refreshes the tender, whose status may have changed.
  - A GeM tender with no files shows the hint: "GeM's public list has no value, EMD or
    documents. Download the bid document from the portal and upload it here."

- [ ] **Step 1: Write failing tests** (MSW): `shows_expected_received_and_missing`;
  `upload_posts_multipart_with_csrf_and_kind`; `upload_reports_rejected_files_and_keeps_good`;
  `upload_network_failure_shows_message` (502 UNREACHABLE → message, list unchanged);
  `download_opens_signed_url`; `remove_asks_then_deletes`; `unexpected_badge_shown`;
  `gem_hint_when_no_files`.
- [ ] **Step 2: Run** `npx vitest run` in PowerShell. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the suite and `npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): tender files panel with upload, expected-document checklist, download`.

### Task 8: Document library and storage meter (frontend)

**Files:** Create `frontend/src/features/library/LibraryPage.tsx`, `StorageMeter.tsx`, tests,
`frontend/src/app/(app)/library/page.tsx`. Modify `frontend/src/components/Nav.tsx` (add
"Company documents" `/library` and "Company profile" `/company` links).

**Interfaces:**
- `LibraryPage`:
  - a filter by type;
  - a table: type, title, year, valid until (with "Expired" in red or "Expires soon" in amber),
    size, added, Download, Edit, Remove;
  - an add form: file, type (select from `/library/types`, plus "New type…" that reveals a text
    field), title, year, valid from and until, notes.
- `StorageMeter`: "Storage: 312 MB of 1 GB (30%)" with a bar; amber at `warn` with "Storage is
  filling up", red at `critical` with "Storage almost full: ask your admin to move old files to the
  archive." It appears at the top of the library page.

- [ ] **Step 1: Write failing tests:** `lists_documents_with_expiry_badges`;
  `add_document_posts_multipart`; `new_type_option_reveals_text_field`;
  `remove_asks_and_deletes`; `storage_meter_levels`; `nav_shows_company_links`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the suite and the build. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): company document library and storage meter`.

### Task 9: Company profile page (frontend)

**Files:** Create `frontend/src/features/company/ProfileForm.tsx`, `ProfileForm.test.tsx`,
`frontend/src/app/(app)/company/page.tsx`.

**Interfaces:**
- `ProfileForm` has sections Company, Identifiers, Authorised signatory, Contact, Bank (for
  refunds), Turnover (rows of year and amount, add/remove, at most 10) and Other details (key and
  value rows). Save does a PUT and shows "Saved." Backend 422 errors appear beside the named
  fields. It warns before leaving with unsaved changes (`beforeunload`).

- [ ] **Step 1: Write failing tests:** `loads_and_shows_profile`; `save_puts_full_profile`;
  `field_errors_from_422_shown_next_to_fields`; `turnover_rows_add_remove_max_10`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the suite and the build. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): company profile page`.

### Task 10: Turn it on in production

**Files:** Modify `docs/deploy.md` (add "File storage (Supabase Storage)").

- [ ] **Step 1: Bucket.** Create the private bucket `tender-files` with `SupabaseFileStore.ensure_bucket()`,
  run once from this PC with the secret key read from the Supabase CLI (`projects api-keys`, the
  `secret` type key) and **never printed**. Save it to `private-data/deploy-secrets.txt` as
  `SUPABASE_SECRET_KEY`.
- [ ] **Step 2: Render env** through the API, the same way as the earlier env setup:
  `FILE_STORE=supabase`, `SUPABASE_URL=https://qinoukqbssjtvkyxmzxb.supabase.co`,
  `SUPABASE_SECRET_KEY`, `STORAGE_BUCKET=tender-files`. Push the branch. Render auto-deploys and
  migration 0002 runs on start. Check that `/health` answers 200.
- [ ] **Step 3: Frontend** `npm run deploy`.
- [ ] **Step 4: End-to-end on the live site** in the browser pane:
  1. sign in;
  2. open a Jharkhand tender, upload a PDF and an `.xls` → both listed, the matching expected
     names turn ✅, the status becomes "Documents received";
  3. upload the same PDF to a second tender → the storage meter grows only once;
  4. Download → the signed URL opens;
  5. Remove → it disappears from the list;
  6. upload a `.exe` → the 415 message appears;
  7. add a library document with a validity date in the past → "Expired";
  8. save the company profile with an invalid PAN → field error, then a valid one → "Saved.".
- [ ] **Step 5: Docs and commit** `chore: file storage in production, deploy docs`.
