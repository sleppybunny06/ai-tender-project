# Annexure workflow (main feature) — design

Date: 2026-12-12 · Status: approved by the owner 2026-12-12

## Intent and why

Filling a tender's annexures (bidder information forms, declarations, experience and turnover tables,
undertakings) is the slowest, most error-prone part of bidding: the same company facts are typed again
for every tender. Tender Desk should take that work from hours to minutes, with a person still reviewing
every document before it is submitted. This flow is to be **the main feature** of the product, and it must
work end to end, every step visible and checked.

The owner's workflow, verbatim in substance:

1. Upload the company's master documents: company profile, GST certificate, PAN, registration
   certificates, previous work orders, turnover statements, experience certificates, director details.
2. Upload a tender's annexure.
3. The system identifies: questions and fields, tables, declarations, required attachments, signature fields.
4. It matches the fields against the company's stored information.
5. It fills the annexure automatically.
6. It produces a downloadable Word/PDF document for human review.

Plus: a checker that watches every step of every annexure and says when a step is not progressing
correctly. The owner chose option (a): **built into the app** (an automated daily end-to-end test run is
out of scope for now).

## What exists today (build on it)

- **Library** (`app/library`): upload master documents with a type (GST certificate, PAN card,
  Incorporation, MSME/Udyam, ISO, audited balance sheet, CA turnover certificate, experience certificate,
  work order, power of attorney, EPF, ESI, labour licence, no-blacklisting, letterhead, signature, seal,
  Other). A background job reads each file (rules + Claude, `library/reading.py`, `ai_facts.py`) into
  facts with page and quote; facts become **suggestions** on the Company profile, accepted by a person.
- **Company profile** (`app/company`): legal name, address, PAN, GSTIN, CIN, Udyam, year, one
  signatory, contacts, bank, turnover by year (JSONB list), `extras`, and `filled_from` (where each value
  came from).
- **Tender reading** (`app/reading`): converts PDF/DOCX/XLSX (with OCR for scans), finds annexures by
  their labels (`annexures.py`) and required documents, matched to Library files (`checklist.py`).
- **Drafting** (`app/drafting`): templates; `fill_form_text` (rules) and `fill_form_with_ai` (Claude
  writes the whole form out filled, blanks as `______`, `[[signature]]`); BidDocument with `missing`;
  render to **PDF and DOCX** with letterhead, signature and seal images (`render.py`); bid pack zip.
- Postgres job queue (`app/jobs`), Claude structured output (`app/ai/client.structured`), file store.

The gap: steps 3 and 4 are invisible (one opaque AI pass); directors and an experience list are not
stored; tables are not filled from company data; an annexure can't be uploaded on its own; nothing
tracks or checks the steps.

## Goals

- G1. Library accepts every master document named above; types added: **Company profile**,
  **Director details** (Registration certificates = the existing registration types).
- G2. The Company profile gains **Directors** (name, designation, DIN, PAN, address, share %) and an
  **Experience** list (client, work / scope, order no., order date, completion date, order value,
  completed value, status, source document), both read automatically from Director-details /
  Work-order / Experience-certificate documents as suggestions a person accepts, and editable by hand.
- G3. **Upload an annexure** as its own object: from a tender page ("Upload annexure"), from an
  annexure the tender reading already found ("Fill this annexure"), or standalone (a new "Annexures"
  page), as PDF (text or scanned), DOCX, or image.
- G4. **Identify**: the annexure is broken into items, each with the text it came from and its page:
  `field` (a question / blank to fill, with its label), `table` (columns, and which company data it asks
  for: experience, turnover, directors, other), `declaration` (a statement the bidder affirms),
  `attachment` (a document it asks to be enclosed), `signature` (where to sign, seal, date, place).
- G5. **Match**: every field and table is matched to stored company information (profile, directors,
  experience, turnover, tender details) with the source shown ("GSTIN ← GST certificate, p.1");
  every attachment is matched to a Library file; each item has a state: `matched`, `needs_input`,
  `not_applicable`. A person can change any value, pick another Library file, or type an answer;
  their changes are kept on re-run.
- G6. **Fill**: produce the filled annexure keeping the form's own wording, numbering and order;
  fields from the confirmed values only (never invented); tables as real tables filled from the data;
  declarations in the company's name; the signature block with signature and seal images; anything
  still unknown left as a visible highlighted blank.
- G7. **Download** Word (.docx) and PDF for review, with a short cover list of what still needs a
  person (blanks, attachments to enclose, where to sign). Status draft → final as today.
- G8. **Step tracker + checker** on every annexure: steps `uploaded → read → identified → matched →
  filled → ready`, each with state (waiting / running / done / failed / needs attention), time, and
  a plain message. The checker runs after every step and on a schedule and raises problems.

## Non-goals

- A daily automated end-to-end test run against sample documents (option b) — later.
- Fetching annexures from portals automatically (separate decision, pending).
- Submitting bids or signing digitally (DSC). The output is for human review and manual submission.
- Filling price schedules / BOQs with prices.

## Anti-goals (a failure even if it "works")

- **Invented facts.** A value with no source in company data or a person's input is never filled.
- **Silent loss.** An item the system found must never disappear between identify and the document;
  a blank must never print as if it were filled.
- **Rewriting the form.** The filled document must keep the authority's wording; no summarising.
- **Stuck without telling.** No step may sit "running" or fail without a visible message and a retry.
- **Breaking what exists.** Tender reading, templates, bid pack, password and Google login keep working.

## Constraints

- Stack as is: FastAPI + SQLAlchemy + Alembic (Postgres on Supabase), Next.js on a Cloudflare Worker,
  Claude via `app/ai/client.structured`, Postgres job queue, Supabase file storage. Render free plan
  (single instance, sleeps) — long work runs as jobs, not in a request.
- Claude may be unavailable (no key, outage): identify falls back to the existing rules
  (`fill_form_text`, `annexures.py`), clearly marked as "basic reading"; the checker reports it.
- Every company's data stays scoped to its `company_id` (as everywhere today).
- Annexure files ≤ the existing upload limit; scanned pages use the existing OCR.

## Approaches considered

1. **One AI pass, as today, plus a tracker** — keep `fill_form_with_ai` writing the whole form and only
   show its `missing` list. Cheapest, but steps 3–4 stay invisible: nothing to review or correct before
   filling, tables still blank. Fails the owner's workflow.
2. **Structured pipeline (chosen).** Separate, stored steps: Claude reads the annexure into a structured
   list of items with page and quote (identify); deterministic code matches items to company data, with
   Claude only proposing a mapping for labels the rules don't know (match); filling is driven by the
   confirmed items: Claude writes the form text with the confirmed values and table placeholders, code
   inserts real tables and the signature block (fill); the existing renderer produces DOCX/PDF.
   Each step is a job that records its result, so the tracker and checker are natural. More work, but
   every step is visible, correctable and testable.
3. **Template-per-annexure library** — recognise common annexures (bidder info, no-blacklisting, …)
   and fill fixed templates. Precise for known forms, useless for the long tail of authority-specific
   forms. Kept only as a fast path inside approach 2 (existing templates still used when the tender
   asks for them).

Choice: **approach 2** (the builder's call; the owner handed over the how).

## Design

### Data

- `annexures` (new): id, company_id, tender_id (nullable), source (`upload` | `tender_reading`),
  extracted_item_id (nullable, the annexure found by tender reading), stored_file_id / tender_file_id +
  page range, title, `items` (JSONB list, below), `steps` (JSONB: per step state, started/finished,
  message), `checks` (JSONB list of current problems), `reading_mode` (`ai` | `basic`), bid_document_id
  (the filled output), created_by, timestamps, removed_at.
- Item: `id` (stable), `kind` (field | table | declaration | attachment | signature), `label`,
  `quote`, `page`, `order`, and per kind: field → `key` (matched company key or null), `value`,
  `source` ({type: profile|director|experience|turnover|tender|library|person, ref, page}), `state`;
  table → `columns`, `asks_for` (experience | turnover | directors | other), `rows` (filled), `state`;
  attachment → `doc_type`, `library_document_id`, `state`; signature → `parts` (sign, seal, date,
  place, name, designation). `edited_by_person: bool` protects a person's changes on re-run.
- `company_profiles`: add `directors` and `experience` JSONB lists (same pattern as `turnover`, with
  validation and limits), and suggestions for them from Library reading.
- Library: add types "Company profile", "Director details"; Library reading extracts directors from
  Director details / incorporation / company profile, and experience entries from Work orders and
  Experience certificates (Claude, with page + quote, rules as fallback where feasible).

### Steps (each a job on the existing queue)

1. **read** — convert the file (existing `convert`, OCR for scans); for a tender annexure, take its page
   range from the tender file.
2. **identify** — Claude returns the item list (structured output); rules fallback when AI is off.
   Every item must carry its quote and page.
3. **match** — code maps items to data: a synonym table for common labels (name of bidder, GSTIN,
   PAN, address, CIN, Udyam, year of incorporation, bank, signatory, turnover per FY, EMD, tender
   ref, …); unknown labels go to Claude in one batch to propose a key from the known list or
   "needs input"; tables by `asks_for`; attachments to Library by type (reusing checklist matching).
   A person's edits win.
4. **fill** — builds the filled body from confirmed items (Claude for the prose/form layout with the
   confirmed values, never inventing; code inserts tables and `[[signature]]`), stored as a BidDocument
   linked to the annexure (`source = "annexure"`), with `missing` = items still `needs_input`.
5. **ready** — DOCX and PDF render on demand (existing renderer), with highlighted blanks and a
   review cover list.

"Re-run from here" on any step re-runs it and the steps after it. Editing an item marks match/fill as
stale (needs re-fill), shown in the tracker.

### Checker (in-app, option a)

Runs after each step and every few minutes for annexures with unfinished steps. Problems, each with a
plain message and a suggested action:

- a step running longer than its limit (stalled) or failed (with the error, retry button);
- read: no text found / text looks garbled;
- identify: zero items; items without quote/page; fell back to basic reading (AI unavailable);
- match: fields found but none matched; required company data missing in the profile (points to the
  Company page or the Library document to upload); attachment with no Library file or an expired one;
- fill: an identified item missing from the filled document; a value in the document not traceable to
  a source; blanks left (count);
- ready: render failed.

The checker's results show on the annexure (tracker + problem list) and as a badge on the Annexures
list and the tender page.

### Screens

- **Library**: new types; Director/experience suggestions appear like existing profile suggestions.
- **Company**: new **Directors** and **Experience** sections (tables, add/edit/remove, source shown).
- **Annexures** (new nav item): list (title, tender, step tracker summary, problems badge) and
  "Upload annexure" (file, optional tender).
- **Tender page**: "Upload annexure", and "Fill this annexure" next to each annexure found by reading.
- **Annexure review**: tracker on top; items grouped by kind with value, source, state; edit inline;
  pick a Library file for attachments; buttons **Fill**, **Download Word**, **Download PDF**, mark final.

### Testing

TDD for every backend step with fixture annexures (text PDF, scanned PDF, DOCX) and a fake Claude
(structured responses); matcher unit tests over the synonym table; checker rules each with a test;
renderer tests for tables and highlighted blanks; web component tests for the review screen and
tracker; one end-to-end API test running upload → ready with the fake Claude. A final live check on
the deployed site with a real annexure.

## Decisions settled after the builder check

- **No review gate before fill** (the owner's workflow: "fills automatically", review happens on the
  output). The pipeline runs upload → ready by itself; `matched` values are used as they are. A person
  reviews the result, edits items, and presses **Fill again**. Items gain `confirmed_by_person` only as
  a marker, not a gate. "Waiting" states don't exist in the pipeline, so the checker never treats a
  finished annexure as stalled.
- **One flow, not two (builder's call).** After tender reading, every annexure found becomes an
  `annexure` object run through this pipeline, replacing today's one-pass AI draft for annexures
  (`bid_prepare` keeps making template documents, e.g. covering letter, as today). Existing drafts are
  left as they are; no migration of old drafts.
- **Bid pack (builder's call).** The annexure's filled document is the tender's document for that
  annexure (it replaces the older draft for the same `extracted_item_id` in the list and the zip);
  matched attachment files are added to the zip under `Attachments/`.
- **Directors and experience suggestions (builder's call).** Stored as suggestion rows with accept /
  dismiss (dismissed stays dismissed); duplicates merged by order number, else client + work + value
  (a work order and its completion certificate become one entry with both sources). Nothing is added to
  the lists without a person accepting, matching how the profile works today.
- **A file with several annexures (builder's call)** becomes one annexure object per annexure, split by
  the identify step using the existing annexure labels; each gets its page range, editable.
- **Re-running identify (builder's call)** carries a person's edits over by matching label + quote; edits
  that no longer match are shown as "orphaned edits" for the person to re-apply or drop — never lost
  silently.
- **Signatory (builder's call).** Defaults to the profile's signatory; per annexure a person can pick any
  director or the signatory instead; the signature block uses the chosen person.
- **Experience rows in tables (owner: "go ahead" on the recommended option a).** Claude reads the
  annexure's conditions (period, minimum value, kind of work) and picks qualifying entries from the
  Experience list, each with a one-line reason tied to the condition ("Rs 1.2 cr, completed Mar 2024,
  road work: meets 'above Rs 50 lakh, last 7 years'"). A person can add or remove rows; their choice
  wins on re-run. With no stated conditions, all entries are used, newest first. Entries missing the
  value or date a condition needs are not picked and are flagged by the checker.

## Left to the builder

Exact synonym list, step time limits, checker schedule interval, migration details, UI layout within
the existing design system, how many items per Claude call (chunking long annexures), prompt wording.
