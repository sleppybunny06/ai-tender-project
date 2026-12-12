# Annexure Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upload master documents → upload an annexure → identify its fields, tables, declarations, attachments and signature spots → match them to company data → fill → download Word/PDF for review, with a step tracker and checker on every annexure.

**Architecture:** A new `app/annexures` package owns an `Annexure` row whose `items` and `steps` are JSONB. One queued job (`annexure_process`) runs the steps read → identify → match → fill → ready in order, committing each step's state; the checker runs after every step and from a cron endpoint. Filling reuses `app/drafting` (BidDocument, `render.py` for DOCX/PDF). Company data gains `directors` and `experience` lists fed by Library reading through stored, dismissable suggestions.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Postgres (JSONB), Claude via `app.ai.client.structured`, Next.js App Router + SWR + Tailwind, vitest + msw, pytest.

**Spec:** `docs/superpowers/specs/2026-12-12-annexure-workflow-design.md`

## Global Constraints

- Never fill a value with no source: every filled field/table cell traces to profile, director, experience, turnover, tender, Library or a person's input; otherwise it stays `______________________` (`app.drafting.fill.BLANK`).
- Every identified item keeps `quote` and `page`; an item found must appear in the filled document (filled or blank) — no silent loss.
- Keep the authority's wording, numbering and order in the filled form; no summarising.
- No step may stay `running` past its limit or fail without a visible message and a retry.
- All rows scoped by `company_id`; every route uses `CurrentUser` and filters by `user.company_id`.
- Work longer than a request runs as a job on `app/jobs/queue.enqueue` (Render free plan, single instance).
- Claude unavailable → identify/match/fill fall back to rules, `reading_mode = "basic"`, reported by the checker.
- Existing behaviour keeps working: tender reading, templates, bid pack, password and Google login.
- Backend tests: `D:/tools/venvs/tender-api-test/Scripts/python.exe -m pytest -q` from `apps/api` (Postgres on 5433, `PYTHONIOENCODING=utf-8`). Web: `npx vitest run` from `apps/web`; plus `npx tsc --noEmit` and `npm run lint`.

## Review Focus

1. A scanned (image-only) annexure: read must OCR it; if no text, the checker says "No text could be read" and identify does not run on empty text.
2. A tender file holding Annexures I–VIII: one annexure object per annexure, each with its own pages; none dropped.
3. Claude returns an item whose quote is not on the page (hallucinated field): it is dropped and counted, never filled.
4. A person edits a value, then "Re-run from identify": the edit survives (matched by label+quote) or is listed as an orphaned edit — never silently lost.
5. Experience table with conditions where some entries lack value or completion date: those entries are not picked and the checker flags them.

---

### Task 1: Directors and experience on the company profile

**Files:**
- Create: `apps/api/alembic/versions/0008_annexures.py` (all schema changes of this plan: profile columns, `profile_list_suggestions`, `annexures`)
- Modify: `apps/api/app/models.py`, `apps/api/app/company/schemas.py`, `apps/api/app/company/routes.py`
- Test: `apps/api/tests/test_profile.py`

**Interfaces:**
- Produces: `CompanyProfile.directors: list[dict]`, `CompanyProfile.experience: list[dict]`; schemas `Director` {name (required), designation, din, pan, address, share_percent: str|None} max 30; `ExperienceEntry` {id: str (uuid4 hex, server-set if absent), client (required), work (required), order_no, order_date: date|None, completion_date: date|None, order_value_inr: str|None (digits, same cleaning as turnover amounts), completed_value_inr, status: "completed"|"ongoing"|None, sources: list[{library_document_id, page}]} max 200.
- Produces models: `ProfileListSuggestion(id, company_id, kind: "director"|"experience", merge_key: str, data: dict, sources: list, status: "pending"|"accepted"|"dismissed")` with unique (company_id, kind, merge_key); `Annexure` (columns listed in Task 3, created here so there is one migration).

- [ ] **Step 1: Write failing tests** in `test_profile.py`:
  `test_put_profile_saves_directors_and_experience` (PUT with 1 director + 1 experience → GET returns them; experience gets an `id`), `test_experience_amounts_are_cleaned` ("Rs. 1,20,00,000/-" → "12000000"), `test_director_needs_a_name` (422), `test_experience_limit` (201 entries → 422).
- [ ] **Step 2: Run** `pytest tests/test_profile.py -q` → FAIL (unknown fields).
- [ ] **Step 3: Implement** migration `0008` (revision "0008", down "0007"): `company_profiles.directors` and `.experience` JSONB default `[]`; tables `profile_list_suggestions` and `annexures`; models; schemas; routes persist the lists.
- [ ] **Step 4: Run** `pytest tests/test_profile.py tests/test_models.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(company): directors and an experience list on the company profile`.

### Task 2: Library reads directors and experience into suggestions

**Files:**
- Modify: `apps/api/app/library/routes.py` (STARTER_DOC_TYPES add "Company profile", "Director details" before "Other"), `apps/api/app/library/ai_facts.py`, `apps/api/app/library/reading.py`, `apps/api/app/company/routes.py`
- Create: `apps/api/app/library/lists.py`
- Test: `apps/api/tests/test_library_lists.py`

**Interfaces:**
- Produces in `lists.py`: `experience_merge_key(entry: dict) -> str` (normalised order_no if present, else `client|work|value` lower-cased, spaces collapsed); `director_merge_key(d: dict) -> str` (DIN if present else normalised name); `async def store_list_suggestions(session, doc: LibraryDocument, directors: list[dict], experience: list[dict]) -> int` (upsert by merge key; merging sources and filling empty fields of an existing pending row; never resurrects `dismissed`; skips keys already in the profile lists).
- Produces in `ai_facts.py`: `async def read_lists_with_ai(pages: list[PageText], doc_type: str) -> tuple[list[dict], list[dict]]` — run only for doc types "Director details", "Company profile", "Incorporation certificate", "Work order", "Experience certificate"; every entry must carry `page` and `quote`; entries whose quote is not in that page's text are dropped (same check as existing facts).
- Routes: `GET /company/list-suggestions` → pending rows; `POST /company/list-suggestions/{id}/accept` (appends to profile list, status accepted, returns profile); `POST /company/list-suggestions/{id}/dismiss` (204).

- [ ] **Step 1: Write failing tests:** `test_merge_key_prefers_order_number`, `test_work_order_and_completion_certificate_merge` (two docs, same order no → one pending suggestion with two sources and completion_date filled), `test_dismissed_suggestion_stays_dismissed` (re-reading the doc doesn't recreate it), `test_accept_appends_to_profile`, `test_ai_entry_without_quote_on_page_is_dropped` (monkeypatch `ai_facts.structured` like `test_library_reading.py::test_claude_values_are_kept_only_with_a_quote_on_the_page`), `test_new_doc_types_listed` (GET library types contains "Company profile" and "Director details").
- [ ] **Step 2: Run** `pytest tests/test_library_lists.py -q` → FAIL.
- [ ] **Step 3: Implement**; call `read_lists_with_ai` + `store_list_suggestions` inside `run_library_reading` after facts, only when `ai_enabled()`; add the count to `read_message` ("Found 2 past works.").
- [ ] **Step 4: Run** `pytest tests/test_library_lists.py tests/test_library_reading.py tests/test_library.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(library): read directors and past works into suggestions`.

### Task 3: Annexure objects, upload and the step engine

**Files:**
- Create: `apps/api/app/annexures/__init__.py`, `models` already in Task 1, `schemas.py`, `steps.py`, `routes.py`, `jobs.py`
- Modify: `apps/api/app/main.py` (router), `apps/api/app/jobs/runner.py` (handler)
- Test: `apps/api/tests/test_annexures_api.py`

**Interfaces:**
- `Annexure` columns (from Task 1): id, company_id, tender_id?, source ("upload"|"tender_reading"), extracted_item_id?, stored_file_id?, tender_file_id?, page_from?, page_to?, parent_id? (the upload it was split from), title, items JSONB [], orphaned_edits JSONB [], steps JSONB {}, checks JSONB [], reading_mode ("ai"|"basic"|null), signatory JSONB {"kind":"profile"} | {"kind":"director","index":int}, bid_document_id?, created_by, timestamps, removed_at.
- `steps.py`: `STEPS = ("read", "identify", "match", "fill", "ready")`; `STEP_LIMIT_SECONDS = {"read": 300, "identify": 300, "match": 180, "fill": 300, "ready": 60}`; `def start(a, step)`, `def finish(a, step, message: str)`, `def fail(a, step, message: str)`, `def needs_attention(a, step, message)`, `def reset_from(a, step)` (that step and later → "waiting"); each step value `{"state": waiting|running|done|failed|attention, "started_at", "finished_at", "message"}`; `def next_step(a) -> str | None`.
- `jobs.py`: `JOB_KIND_ANNEXURE = "annexure_process"`; `async def request_processing(session, a, from_step="read")`; `async def run_annexure(session, store, annexure_id) -> None` runs remaining steps in order via a `STEP_RUNNERS: dict[str, Callable]` registry (filled by Tasks 4–7), commits after each, runs `checker.check_and_store` (Task 7) after each, catches exceptions per step → `fail(...)` with the message and stops.
- Routes: `POST /annexures` (multipart `file`, optional `tender_id`) → 201 AnnexureOut; `POST /tenders/{tender_id}/annexures/from-item/{item_id}` → 201 (item must be kind "annexure"); `GET /annexures?tender_id=` list; `GET /annexures/{id}`; `DELETE /annexures/{id}` (soft); `POST /annexures/{id}/rerun` body `{"from_step": "identify"}` → 202; reject unsupported file types with the same rule as tender files.

- [ ] **Step 1: Write failing tests:** `test_upload_creates_annexure_and_queues_job` (steps all waiting, a Job of kind annexure_process with the id), `test_from_tender_item` (uses `tests/reading_fixtures.make_tender/attach`), `test_other_company_cannot_see_it` (404), `test_rerun_resets_later_steps`, `test_step_engine_runs_in_order_and_stops_on_failure` (register fake runners: read ok, identify raises → identify failed with message, match still waiting).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `pytest tests/test_annexures_api.py tests/test_jobs.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(annexures): upload an annexure and run its steps as a job`.

### Task 4: Read and identify

**Files:**
- Create: `apps/api/app/annexures/read.py`, `apps/api/app/annexures/identify.py`
- Test: `apps/api/tests/test_annexures_identify.py`

**Interfaces:**
- `read.py`: `async def run_read(session, store, a) -> str` — text via `app.reading.pipeline.text_of` + `load_pages` (OCR included); for tender items the page range like `drafting.routes._form_text` (move that page-range logic into `read.py` as `form_pages(pages, page, next_form_page) -> list[PageText]` and make drafting import it); stores page texts' key on the annexure (`steps.read.text_key`). For an upload with ≥2 labels from `reading.annexures.extract_annexures`: becomes the parent; creates one child annexure per label with `page_from/page_to` and queues each; the parent's remaining steps become "done" with message "Split into N annexures". No text → `needs_attention("read", "No text could be read from this file.")` and stop.
- `identify.py`: `Item` TypedDict per spec (id, kind, label, quote, page, order, state, key, value, source, columns, asks_for, rows, doc_type, library_document_id, parts, edited_by_person, reason); `async def identify_with_ai(pages) -> list[Item]` (Claude structured, schema `IdentifiedItems`); `def identify_with_rules(pages) -> list[Item]` (`Label : ____`/dots → field; lines with "declare|undertake|certify|hereby" → declaration; `|`-separated rows or a header line followed by numbered columns → table with columns; "enclose|attach|copy of|self-attested" → attachment with doc_type guessed by `app.library.facts.guess_doc_type`; "signature|seal|stamp" → signature); `def keep_grounded(items, pages) -> tuple[list[Item], int]` (drop items whose normalised quote isn't on their page); `def carry_over_edits(old: list[Item], new: list[Item]) -> tuple[list[Item], list[Item]]` (match on normalised label + quote; copy value/state/source/rows/library_document_id when old `edited_by_person`; unmatched edited → orphans); `async def run_identify(session, store, a)`.
- Item ids: `uuid4().hex[:12]`.

- [ ] **Step 1: Write failing tests:** `test_rules_find_each_kind` (fixture text with one of each kind → kinds set equals all five), `test_hallucinated_item_is_dropped` (`keep_grounded` drops a quote not on page; count 1), `test_ai_items_used_when_enabled` (monkeypatch `identify.structured`), `test_ai_off_uses_rules_and_marks_basic`, `test_scanned_pdf_without_text_needs_attention` (image-only PDF via pymupdf, OCR monkeypatched to return ""), `test_upload_with_three_annexures_splits` (PDF pages "ANNEXURE-A…", "ANNEXURE-B…", "ANNEXURE-C…" → 3 children with page ranges 1-1, 2-2, 3-3), `test_edits_survive_reidentify`, `test_unmatched_edit_becomes_orphan`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**, register `read`/`identify` in `STEP_RUNNERS`. **Step 4: Run** `pytest tests/test_annexures_identify.py tests/test_drafting.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(annexures): read an annexure and identify its fields, tables, declarations, attachments and signatures`.

### Task 5: Match items to company data

**Files:**
- Create: `apps/api/app/annexures/match.py`
- Test: `apps/api/tests/test_annexures_match.py`

**Interfaces:**
- `KNOWN_KEYS`: the keys of `app.drafting.fill.LABELS` plus `directors`, `experience`, `turnover`.
- `SYNONYMS: list[tuple[re.Pattern, str]]` (at least: name of bidder/firm/company/tenderer → company.legal_name; registered/office address → company.address; PAN → company.pan; GST/GSTIN → company.gstin; CIN → company.cin; Udyam/MSME → company.udyam; year of incorporation/establishment → company.year; phone/mobile/contact no → company.phone; e-mail → company.email; bank account no → company.bank_account_number; IFSC → company.bank_ifsc; bank name/branch → company.bank_name_branch; authorised signatory/name of signatory → signatory.name; designation → signatory.designation; tender/NIT/reference no → tender.reference_no; name of work/tender title → tender.title; EMD → tender.emd; date → today; place → place).
- `def build_match_context(profile, tender, signatory_choice) -> dict` (`app.drafting.fill.build_context` + `directors`, `experience`, `turnover`; the chosen director overrides signatory.name/designation).
- `def match_field(item, ctx) -> Item` (synonym → value + source {"type": "profile"|"tender"|"director", "ref": key}; no value → state needs_input with key kept).
- `async def propose_keys_with_ai(labels: list[str]) -> dict[str, str | None]` (one batch; answers outside KNOWN_KEYS ignored).
- `def table_rows(item, ctx, picked_experience: list[dict]) -> list[list[str]]` (turnover → year/amount via `indian_amount`; directors → name, designation, DIN, PAN; experience → per columns best-effort mapping: S.No, client, work, order no/date, value, completion date).
- `async def pick_experience(conditions_text: str, entries: list[dict]) -> list[tuple[dict, str]]` — Claude returns ids + reasons; ids not in entries ignored; entries missing value or completion date are never picked when the text states a value or period; with no conditions → all, newest completion first, reason "No conditions stated".
- Attachments: reuse `app.reading.checklist` matching by doc_type (extract a function `best_library_document(session, company_id, doc_type) -> LibraryDocument | None` there if none is public; prefer unexpired).
- `async def run_match(session, store, a)`: person-edited items untouched.

- [ ] **Step 1: Write failing tests:** `test_synonyms_cover_common_labels` (parametrised label → key for the list above), `test_missing_profile_value_needs_input`, `test_person_edit_wins`, `test_unknown_label_asks_claude_once` (fake structured counts calls == 1; invalid key ignored), `test_turnover_table_rows`, `test_pick_experience_skips_entries_without_value_when_conditions` (fake Claude picks an entry with no value → excluded), `test_pick_experience_without_conditions_takes_all_newest_first`, `test_attachment_matched_to_unexpired_library_doc`, `test_chosen_director_signs`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**, register `match`. **Step 4: Run** `pytest tests/test_annexures_match.py tests/test_reading_checklist.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(annexures): match fields, tables and attachments to company data`.

### Task 6: Fill and render for review

**Files:**
- Create: `apps/api/app/annexures/fill.py`
- Modify: `apps/api/app/drafting/render.py` (highlight blanks; review cover), `apps/api/app/drafting/routes.py` (source "annexure" allowed in lists/downloads)
- Test: `apps/api/tests/test_annexures_fill.py`

**Interfaces:**
- `async def layout_with_ai(form_text: str, items: list[Item]) -> str` — Claude rewrites the form in drafting markup keeping wording/order, putting `{{item:<id>}}` exactly where each field's answer goes, `{{table:<id>}}` where each table goes, `[[signature]]` for signature items; never values.
- `def layout_with_rules(form_text, items) -> str` — `_form_markup`-style copy with each field line's blank replaced by its `{{item:<id>}}` (matched by quote), tables appended after the line holding their quote.
- `def substitute(layout: str, items) -> tuple[str, list[str]]` → body and `missing` labels; a placeholder with no value → BLANK; tables → `| a | b |` rows (header = columns; empty rows → one BLANK row).
- `def missing_from_layout(layout, items) -> list[str]` — ids of field/table/signature items with no placeholder in the layout; those items are appended at the end under "## Items to complete" (never dropped).
- `async def run_fill(session, store, a)` creates or updates the BidDocument (`source="annexure"`, `tender_id`, `extracted_item_id`, `title`), sets `a.bid_document_id`; `run_ready` renders both formats once to prove they render (`render.to_pdf`, DOCX) and finishes with "Word and PDF ready".
- `render.py`: BLANK runs highlighted yellow in HTML/PDF and DOCX (`WD_COLOR_INDEX.YELLOW`); when `missing` or attachments exist, a first-page box "Before submitting" listing blanks, attachments to enclose (titles) and where to sign.

- [ ] **Step 1: Write failing tests:** `test_substitute_fills_values_and_blanks`, `test_tables_render_as_rows`, `test_item_missing_from_ai_layout_is_appended` (silent-loss guard), `test_no_value_without_source` (an item with value but `source` None prints BLANK), `test_docx_highlights_blanks` (python-docx: a run with text BLANK has highlight YELLOW), `test_pdf_renders_with_cover`, `test_fill_creates_bid_document_linked_to_annexure`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement**, register `fill`, `ready`. **Step 4: Run** `pytest tests/test_annexures_fill.py tests/test_drafting.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(annexures): fill the annexure and render Word and PDF for review`.

### Task 7: The checker

**Files:**
- Create: `apps/api/app/annexures/checker.py`
- Modify: `apps/api/app/jobs/routes.py` (cron route), `apps/api/app/annexures/routes.py` (GET recomputes stalled)
- Test: `apps/api/tests/test_annexures_checker.py`

**Interfaces:**
- `Problem = {"code": str, "step": str, "severity": "error"|"warning", "message": str, "action": str}`.
- `def check(a: Annexure, ctx_summary: dict, now: datetime) -> list[Problem]` — codes: `stalled` (running > STEP_LIMIT_SECONDS), `failed`, `no_text`, `no_items`, `ungrounded_items` (count dropped > 0, warning), `basic_reading` (warning), `nothing_matched` (fields > 0 and none matched), `profile_gaps` (needs_input fields whose key is a profile key — action "Fill it on the Company page or upload the document to the Library"), `attachment_missing` / `attachment_expired`, `experience_incomplete` (entries lacking value/date under conditions), `item_lost` (an item id not in the document body and not in "Items to complete"), `untraceable_value`, `blanks_left` (warning with count), `render_failed`, `orphaned_edits`.
- `async def check_and_store(session, a) -> list[Problem]`; `POST /jobs/annexure-checks` (X-Cron-Token) re-checks annexures with unfinished steps and re-queues stalled ones once.

- [ ] **Step 1: Write failing tests:** one test per code above (build annexure dicts directly), plus `test_finished_annexure_is_never_stalled` and `test_cron_requeues_stalled_once`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `pytest tests/test_annexures_checker.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(annexures): checker that flags stalled, failed and incomplete steps`.

### Task 8: Review API, tender integration and bid pack

**Files:**
- Modify: `apps/api/app/annexures/routes.py`, `apps/api/app/drafting/jobs.py` + `routes.py` (`prepare_bid_documents`, `bid_pack`)
- Test: `apps/api/tests/test_annexures_review.py`

**Interfaces:**
- `PATCH /annexures/{id}/items/{item_id}` body any of `value`, `state` ("matched"|"needs_input"|"not_applicable"), `rows`, `library_document_id`, `selected_experience_ids` → sets `edited_by_person`, source `{"type":"person"}`, marks `fill` and `ready` waiting ("Changed — fill again"); `PATCH /annexures/{id}` body `signatory`, `page_from`, `page_to`; `POST /annexures/{id}/fill` → re-runs from fill (202); `DELETE /annexures/{id}/orphans/{index}`.
- Tender reading: `prepare_bid_documents` stops making `tender_form` drafts for annexure items and instead creates an Annexure (source "tender_reading") per annexure item without one, queued; templates unchanged.
- Bid pack: for each annexure with a bid document, that document replaces any older draft with the same `extracted_item_id`; matched attachment files go under `Attachments/<doc_type> - <filename>`.

- [ ] **Step 1: Write failing tests:** `test_edit_item_marks_fill_stale`, `test_refill_uses_edit`, `test_tender_reading_creates_annexures_not_tender_forms`, `test_bid_pack_has_annexure_document_and_attachments`, `test_signatory_choice_changes_signature_block`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** `pytest tests/test_annexures_review.py tests/test_drafting.py tests/test_reading_pipeline.py -q` → PASS.
- [ ] **Step 5: Commit** `feat(annexures): review edits, tender annexures through the new flow, bid pack`.

### Task 9: End-to-end API test

**Files:**
- Create: `apps/api/tests/test_annexures_e2e.py`

- [ ] **Step 1:** `test_upload_to_ready_with_fake_claude`: profile with directors/experience/turnover; Library GST certificate; upload a 1-page annexure PDF containing a name field, GSTIN field, an experience table with conditions "last 7 years, above Rs 50 lakh", a declaration, "Enclose copy of GST certificate", "Signature of authorised signatory"; fake `structured` per module; run the job synchronously (`run_annexure`); assert: steps all done, five kinds identified, name and GSTIN matched with sources, experience rows = qualifying entries only, attachment linked, `checks` contains only `blanks_left` or nothing, DOCX and PDF download 200 via `/bid-documents/{id}/file?format=docx|pdf`.
- [ ] **Step 2:** `test_upload_to_ready_without_ai` (ai off) → steps done, reading_mode basic, checker `basic_reading` warning, document downloads.
- [ ] **Step 3: Run** full backend suite → PASS. **Step 4: Commit** `test(annexures): the whole flow end to end`.

### Task 10: Web — Company directors/experience, Annexures pages, tender buttons

**Files:**
- Create: `apps/web/src/features/annexures/AnnexuresPage.tsx`, `AnnexureReview.tsx`, `StepTracker.tsx`, `types.ts`, tests `AnnexureReview.test.tsx`, `StepTracker.test.tsx`; `apps/web/src/app/(app)/annexures/page.tsx`, `apps/web/src/app/(app)/annexures/[id]/page.tsx`; `apps/web/src/features/company/DirectorsExperience.tsx` + test
- Modify: `apps/web/src/components/Nav.tsx` ("Annexures" after "Tenders"), `apps/web/src/features/company/ProfileForm.tsx` (render DirectorsExperience and list suggestions), `apps/web/src/features/drafting/BidDocuments.tsx` or the tender page (`Upload annexure`, `Fill this annexure` per found annexure linking to the review)

**Interfaces:**
- `StepTracker({steps})`: five steps in order with labels Uploaded/Read, Identified, Matched, Filled, Ready; state icons; message under the current one.
- `AnnexureReview({id})`: SWR `GET /annexures/{id}` refreshing every 3 s while any step is waiting/running; problem list (error first) with action text; items grouped Fields / Tables / Declarations / Attachments / Signature; field rows show label, value input, source text ("GSTIN ← GST certificate, p.1" / "Needs your input"); tables editable, experience rows with reason and remove/add from the Experience list; attachments with a Library picker; signatory select; buttons **Fill again**, **Download Word**, **Download PDF** (via `apiDownload` of the bid document), orphaned edits with re-apply/drop.
- AnnexuresPage: list (title, tender, tracker summary, problem badge) and upload form (file, optional tender select).

- [ ] **Step 1: Write failing tests:** tracker renders states; review shows grouped items and sources; editing a value PATCHes then shows "Changed — fill again"; problem with action renders; downloads call the right URLs; Company page adds a director and accepts an experience suggestion.
- [ ] **Step 2: Run** `npx vitest run src/features/annexures src/features/company` → FAIL. **Step 3: Implement.** **Step 4: Run** `npx vitest run`, `npx tsc --noEmit`, `npm run lint` → clean.
- [ ] **Step 5: Commit** `feat(web): annexure upload, review screen with step tracker, directors and experience`.

### Task 11: Docs, ship, live check

- [ ] **Step 1:** `docs/deploy.md`: "Annexure workflow" section (what runs as jobs, the cron route `/jobs/annexure-checks` every 10 minutes in the existing scheduler, AI fallback).
- [ ] **Step 2:** Full suites green; final review; PR; merge with the owner's go-ahead (already given: "build it"); Render deploy runs migration 0008 (check `alembic upgrade head` in the start command as for 0007); web deploy.
- [ ] **Step 3: Live check:** upload a real annexure PDF on the live site as the test admin, watch the tracker reach Ready, download Word and PDF, confirm sources and highlighted blanks; then delete the test annexure.
