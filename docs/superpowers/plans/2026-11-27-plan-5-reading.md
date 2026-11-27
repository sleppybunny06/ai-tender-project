# Reading Tender Documents (Plan 5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Read each tender's documents with open-source tools, pull out the values, required documents, eligibility criteria and annexures with their page and quote, fill the tender's empty fields, and show a document checklist matched against the company library.

**Architecture:** A `read_tender` background job in the existing in-process Postgres job queue converts each tender document to page text (PyMuPDF, openpyxl, xlrd, python-docx). Pages without usable text go to the Tesseract command-line program (English and Hindi) one at a time, at low priority. Page text is cached as gzip JSON in the file store, keyed by the file's hash, so re-reading costs nothing and an interrupted OCR resumes at the next page. Rules and keyword patterns then produce `ExtractedItem` rows. A checklist endpoint matches required documents to library documents by type, then by title words. Everything runs on Render; no AI model, no LLM API, nothing on anyone's PC.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, PyMuPDF, openpyxl, xlrd, python-docx, Tesseract 5 (Debian package in the Docker image), Next.js 16, SWR, Vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-11-24-tender-phase1-design.md`, sections 5.3 (when reading starts), 5.4 (reading), 5.6 (checklist). Also binding: the handover constraint and "open-source tooling only" in section 3.

## Global Constraints

- **Open-source tools only:** no hosted LLM API and no local model. PyMuPDF, Tesseract, openpyxl, xlrd, python-docx, rules.
- **Nothing on the freelancer's PC:** all of this plan runs in the Render backend.
- **Render free has about 512 MB and a tenth of a CPU:** process PDFs page by page, OCR one page at a time in a separate `tesseract` process run under `nice -n 19` (POSIX), and never hold more than one rendered page image.
- **Extracted text goes to object storage, not the database:** gzip JSON at `texts/<sha256[:2]>/<sha256>.json.gz` in the `FileStore`, keyed by the source file's hash, so a file attached to two tenders is read once.
- **Resumable per step and per OCR page:** a restart or a Render sleep in the middle of a job must resume, not start over and not end as "failed".
- **Every extracted item has file, page and a quoted snippet** (at most 300 characters, original language). Exception: items a user adds may leave them empty.
- **Rules run first and are exact:** document values fill the tender's empty fields only. A crawled portal value is never overwritten, and a different document value is flagged.
- **Records are never hard-deleted:** items are soft-removed (`removed_at`) or superseded on re-reading (`superseded_at`).
- **Re-reading keeps the team's corrections and checklist choices.**
- **Reading starts automatically** once every expected document has arrived (or on the first tender document of a tender with no expected list), and on demand with **Read documents**.
- **Every row carries `company_id`:** every endpoint scopes by the caller's company, and an id from another company gives 404.
- **Checklist matching never reads file contents:** by document type, then by words shared with library document titles (`doc_type == "Other"` only).
- **Frontend writes** go through the existing proxy with `X-Requested-With: tender-app`.
- **Migration number:** the next after the current Alembic head (`0003_active_tender` today; plan 4 may add more, so run `alembic heads` first).
- **Licences:** PyMuPDF is AGPL-3.0. That's acceptable because the client receives the source; it is recorded in `docs/deploy.md`. Tesseract and Playwright are Apache-2.0.

## Review Focus

1. **A Hindi PDF whose text extracts as junk** (legacy Kruti Dev fonts): the page goes to OCR, and junk is never stored or matched as text. *Tests in Tasks 2 and 7.*
2. **The server restarts or sleeps in the middle of OCR on a 40-page scan:** reading resumes at the next unread page, and pages already read are not read again. *Test in Task 7.*
3. **Reading again after a corrigendum:** the team's edited and added items, and their checklist choices, survive. Old machine items are not shown twice. *Test in Task 7.*
4. **The document's EMD differs from the portal's EMD:** the portal value stays, and the item is flagged "differs from portal". *Tests in Tasks 7 and 8.*
5. **A requirement the keywords cannot place** ("OEM authorization", "Certificate requested in ATC"): it shows as "Other" and is still listed. A mention outside a document list is marked for checking. A title match is only a suggestion, never a silent tick. *Tests in Tasks 5 and 9.*

---

## File Structure

```
backend/app/reading/
  __init__.py
  convert.py       file bytes → page texts; garble detection; PDF page → PNG
  ocr.py           Tesseract subprocess wrapper
  texts.py         gzip JSON page cache in the FileStore
  numbers.py       Indian amounts, IST dates, day counts
  sections.py      numbered-list items under a heading (shared by requirements and eligibility)
  fields.py        rule extraction of the fixed fields
  requirements.py  documents the bidder must submit, document-type keywords, years required
  eligibility.py   eligibility criteria
  annexures.py     annexures and forms
  pipeline.py      request_reading(), run_reading() — the job
  checklist.py     matching required documents to the library
  schemas.py       API models
  routes.py        /tenders/{id}/analysis, /items, /checklist
backend/tests/fixtures/reading/  gem_bid.txt, nic_nit.txt (pages separated by \f), boq.xls
frontend/src/features/reading/
  ReadingPanel.tsx, SourceButton.tsx, ChecklistPanel.tsx (+ tests)
```

---

### Task 1: Settings, dependencies and reading tables

**Files:**
- Modify: `backend/app/config.py`, `backend/requirements.txt`, `backend/pyproject.toml`, `backend/app/models.py`
- Create: `backend/alembic/versions/0004_reading.py` (number per `alembic heads`), `backend/tests/test_reading_models.py`

**Interfaces:**
- Produces settings: `ocr_languages: str = "eng+hin"`, `ocr_dpi: int = 200`, `ocr_max_pages_per_file: int = 60`, `ocr_timeout_seconds: int = 180`.
- Produces dependencies: `pymupdf>=1.24`, `openpyxl>=3.1`, `xlrd>=2.0.1`, `python-docx>=1.1` (requirements.txt and pyproject `dependencies`).
- Produces models (all with `TimestampMixin` and `company_id`):
  - `DocumentText` (`document_texts`): `stored_file_id` FK; `status: str(20)`, one of `converting|ocr|done|unsupported|failed`; `page_count: int = 0`; `ocr_pages_total: int = 0`; `ocr_pages_done: int = 0`; `text_key: Text | None`; `message: Text | None`. Unique `(company_id, stored_file_id)`, named `uq_document_text_file`.
  - `TenderAnalysis` (`tender_analyses`): `tender_id` FK, indexed; `status: str(20) = "queued"`, one of `queued|running|done|failed`; `step: str(20) | None`, one of `convert|ocr|extract`; `message: Text | None`; `trigger: str(10)`, `auto|manual`; `requested_by` FK users, nullable; `started_at`, `finished_at` (nullable timestamptz).
  - `ExtractedItem` (`extracted_items`):
    - `tender_id` FK, indexed;
    - `analysis_id` FK, nullable;
    - `kind: str(20)`, one of `field|eligibility|required_document|annexure`;
    - `field_key: str(30) | None`;
    - `text: Text`;
    - `value: JSONB | None`;
    - `doc_type: str(100) | None`;
    - `years_required: int | None`;
    - `tender_file_id` FK, nullable;
    - `page: int | None`;
    - `snippet: Text | None`;
    - `source: str(10)`, `rule|user`;
    - `needs_review: bool = False`;
    - `user_edited: bool = False`;
    - `removed_at`, `superseded_at` (nullable);
    - `checklist_choice: str(20) = "auto"`, one of `auto|file|not_applicable|will_arrange`;
    - `chosen_library_document_id` FK `library_documents`, nullable.
- Produces constants in `app/models.py`: `ITEM_KINDS`, `CHECKLIST_CHOICES`, and `FIELD_KEYS = ("value_inr", "emd_inr", "tender_fee_inr", "closing_at", "opening_at", "bid_validity_days", "work_period_days")`. These are the `Tender` columns that rules may fill.

- [ ] **Step 1: Write failing tests** in `test_reading_models.py`:
  - `test_document_text_unique_per_file` (second row for the same company and stored file → `IntegrityError`);
  - `test_item_defaults` (`source="rule"` set by the caller; after refresh `needs_review is False`, `user_edited is False`, `checklist_choice == "auto"`, `removed_at is None`);
  - `test_analysis_defaults_queued`.
- [ ] **Step 2: Run** `cd backend && .venv/Scripts/python -m pytest tests/test_reading_models.py -q`. Expected: FAIL (`ImportError`).
- [ ] **Step 3: Implement** the models and settings, then `alembic revision --autogenerate -m reading`, renamed to the next number. Check that upgrade → downgrade → upgrade works on the dev database. Install the new dependencies with `pip install --isolated --no-cache-dir`.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): settings, dependencies and reading tables`.

### Task 2: Converting files to page text

**Files:**
- Create: `backend/app/reading/__init__.py`, `backend/app/reading/convert.py`, `backend/tests/test_reading_convert.py`, `backend/tests/fixtures/reading/boq.xls`

**Interfaces:**
- `@dataclass PageText(page: int, text: str, method: Literal["text", "ocr", "pending", "skipped"])`. Pages are 1-based. `pending` means OCR is still needed; `skipped` means OCR was impossible or over the cap.
- `@dataclass Converted(pages: list[PageText], unsupported: str | None)`.
- `convert(data: bytes, filename: str) -> Converted`. Dispatches on the lower-case extension:
  - **`.pdf`:** PyMuPDF `open(stream=data)`, one `PageText` per page. A page with fewer than 40 non-space characters, or where `looks_garbled` is true, becomes `pending` with `text=""`. An encrypted or unreadable PDF → `unsupported="This PDF is password-protected or damaged."`.
  - **`.xlsx`** (openpyxl, `read_only=True`, `data_only=True`) **and `.xls`** (xlrd): one page per sheet. The text is `"Sheet: <name>"` and then each non-empty row's cells joined with `" | "`, one row per line.
  - **`.docx`:** python-docx paragraphs, then table rows joined with `" | "`, as page 1.
  - **`.csv`, `.txt`:** decoded as UTF-8, falling back to cp1252, as page 1.
  - **`.jpg`, `.jpeg`, `.png`:** page 1, `pending`.
  - **`.doc`:** `unsupported="Old Word (.doc) files can't be read; save it as PDF or .docx and upload it again."`.
  - **anything else:** `unsupported="This file type can't be read."`.
- `looks_garbled(text: str) -> bool`. Latin tokens are runs of two or more ASCII letters. The result is true when there are at least 30 Latin tokens, fewer than 4% of them are in a fixed list of common English words, and Devanagari characters (U+0900–U+097F) are under 10% of letters. The word list must include at least: the, of, and, to, in, for, be, by, is, on, with, shall, or, as, any, this, that, are, will, from, at, all, not, which, bid, bidder, tender, work, date, amount.
- `render_png(data: bytes, page: int, dpi: int) -> bytes`. Renders one PDF page with PyMuPDF `get_pixmap(dpi=dpi)` and returns PNG bytes.

- [ ] **Step 1: Write failing tests.** Build PDFs inside the tests with PyMuPDF (`pymupdf.open()`, `new_page()`, `insert_text`):
  - `test_text_pdf_pages_keep_numbers` (two pages, page 2 text found, method `text`);
  - `test_blank_page_needs_ocr` (`pending`, text `""`);
  - `test_garbled_page_needs_ocr`: a page whose text is this Kruti Dev sample repeated 3 times: `"fufonk lwpuk ,oa vU; 'krsZ fufonk nkrk }kjk izLrqr dh tkus okyh fufonk dk ewY; vkSj vfxze /kujkf'k dk Hkqxrku fd;k tk;sxk"`;
  - `test_looks_garbled_false_for_english_and_hindi_unicode` (an English paragraph of 40+ words; `"निविदा सूचना ई-निविदा आमंत्रण सूचना"` repeated);
  - `test_xlsx_one_page_per_sheet` (openpyxl workbook made in the test);
  - `test_xls_boq_fixture` (`boq.xls`, page 1 text contains `"Sheet: BOQ"`);
  - `test_docx_paragraphs_and_tables`;
  - `test_csv_and_txt_decode`;
  - `test_image_needs_ocr`;
  - `test_doc_unsupported_message`;
  - `test_damaged_pdf_unsupported`;
  - `test_render_png_returns_png` (starts with `b"\x89PNG"`).
- [ ] **Step 2: Create the `.xls` fixture** once with `xlwt`, which is installed in a scratch environment, not added as a dependency. Sheet `BOQ`, rows `["Item", "Description", "Qty", "Rate"]` and `[1, "Excavation in earth", 120, 450]`. Commit the file.
- [ ] **Step 3: Run** `pytest tests/test_reading_convert.py -q`. Expected: FAIL.
- [ ] **Step 4: Implement** `convert.py`.
- [ ] **Step 5: Run** the full suite. Expected: PASS.
- [ ] **Step 6: Commit** `feat(reading): convert PDFs, Excel, Word and images to page text`.

### Task 3: OCR with Tesseract

**Files:**
- Create: `backend/app/reading/ocr.py`, `backend/tests/test_reading_ocr.py`

**Interfaces:**
- `class OcrUnavailable(Exception)` and `class OcrFailed(Exception)`.
- `tesseract_path() -> str | None`, using `shutil.which("tesseract")`.
- `ocr_command(tesseract: str, image_path: str, languages: str) -> list[str]` returns `[tesseract, image_path, "stdout", "-l", languages, "--psm", "3"]`, prefixed with `["nice", "-n", "19"]` when `os.name == "posix"`.
- `async ocr_png(png: bytes, languages: str, timeout: float) -> str`:
  - writes a temporary file and runs `asyncio.create_subprocess_exec`;
  - returns stdout decoded as UTF-8, stripped;
  - when no binary is found, raises `OcrUnavailable`;
  - on a timeout, kills the process and raises `OcrFailed("OCR timed out")`;
  - on a non-zero exit, raises `OcrFailed` with the first stderr line.

- [ ] **Step 1: Write failing tests:**
  - `test_command_is_low_priority_on_posix` (monkeypatch `os.name`);
  - `test_command_has_no_nice_on_windows`;
  - `test_missing_tesseract_raises_unavailable`;
  - `test_timeout_kills_and_raises` (monkeypatch `ocr_command` to a `python -c "import time; time.sleep(10)"` command, timeout 1);
  - `test_real_ocr_reads_rendered_text`. This last test is marked `skipif(tesseract_path() is None)`. It renders a PyMuPDF page containing `"EMD Amount 50000"` at 200 dpi and asserts `"50000"` is in the result.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS. The real-OCR test is skipped locally unless Tesseract is installed. Task 12 proves real OCR inside the Docker image with `dev/ocr_smoke.py`.
- [ ] **Step 5: Commit** `feat(reading): low-priority Tesseract OCR wrapper`.

### Task 4: Amounts, dates and the fixed fields

**Files:**
- Create: `backend/app/reading/numbers.py`, `backend/app/reading/fields.py`, `backend/tests/test_reading_fields.py`, `backend/tests/fixtures/reading/gem_bid.txt`, `backend/tests/fixtures/reading/nic_nit.txt`

**Interfaces:**
- `parse_inr(text: str) -> Decimal | None`:
  - Strips `₹`, `Rs`, `Rs.`, `INR`, `/-`, commas and spaces.
  - Multiplies by lakh (`lakh`, `lakhs`, `lac`, `Lakh (s)`) = 100000, or crore (`crore`, `crores`, `cr`, `Cr.`) = 10000000.
  - Returns `None` when no number is found.
- `parse_datetime_ist(text: str) -> datetime | None`:
  - Accepts `05-12-2026 15:00:00`, `05-12-2026 15:00`, `05/12/2026 03:00 PM`, `01-Dec-2026 11:00 AM`, and a date only (`05.12.2026`) as 00:00.
  - Day comes first, and the result is timezone-aware in Asia/Kolkata.
- `parse_days(text: str) -> int | None`: `"120 (Days)"` → 120, `"90"` → 90, `"6 months"` → 180, `"1 year"` → 365.
- `@dataclass FieldHit(key: str, value: Decimal | datetime | int, page: int, snippet: str)`.
- `extract_fields(pages: list[PageText]) -> list[FieldHit]`:
  - Returns at most one hit per key, the earliest page and line.
  - The value is taken from the rest of the label's line, or else from the next non-empty line.
  - A Hindi label and `/` may come before the English label.
  - Labels are matched case-insensitively:
    - `emd_inr`: `EMD Amount`, `Earnest Money Deposit`, `Amount of EMD`, `Bid Security`, `EMD (in Rs|₹)`;
    - `value_inr`: `Estimated Bid Value`, `Tender Value`, `Estimated Cost`, `Estimated Value`, `Value of Work`;
    - `tender_fee_inr`: `Tender Fee`, `Cost of Tender Document`, `Tender Document Fee`, `Document Fee`;
    - `closing_at`: `Bid End Date/Time`, `Bid Submission End Date`, `Bid Due Date`, `Last Date (and Time )?(of|for) (Online )?(Bid )?Submission`;
    - `opening_at`: `Bid Opening Date/Time`, `Bid Opening Date`, `Technical Bid Opening Date`, `Date of Opening`;
    - `bid_validity_days`: `Bid Offer Validity (From End Date)`, `Bid Validity(Days)`, `Bid Validity`;
    - `work_period_days`: `Period of Work(Days)`, `Period of Work`, `Completion Period`.
- Fixtures: plain text, with pages separated by `\f`. A test helper `pages_from_fixture(name) -> list[PageText]` loads them.
  - `gem_bid.txt` (GeM bid document, bilingual labels with the value on the next line) must contain, on page 1:
    - `बिड समाप्ति की तारीख/समय/Bid End Date/Time` / `05-12-2026 15:00:00`
    - `बिड खोलने की तारीख/समय/Bid Opening Date/Time` / `05-12-2026 15:30:00`
    - `बिड पेशकश वैधता (बंद होने की तारीख से)/Bid Offer Validity (From End Date)` / `120 (Days)`
    - `न्यूनतम औसत वार्षिक टर्नओवर/Minimum Average Annual Turnover of the bidder (For 3 Years)` / `50 Lakh (s)`
    - `अनुभव के वर्ष/Years of Past Experience Required for same/similar service` / `3 Year (s)`
    - `एमएसई को छूट/MSE Exemption for Years of Experience and Turnover` / `Yes`
    - `विक्रेता से मांगे गए दस्तावेज़/Document required from seller` / `Experience Criteria,Past Performance,Bidder Turnover,Certificate (Requested in ATC),OEM Authorization Certificate,Additional Doc 1 (Requested in ATC)` / `*In case any bidder is seeking exemption from Experience / Turnover Criteria, the supporting documents to prove his eligibility for exemption must be uploaded for evaluation by the buyer`

    and on page 2:
    - `ईएमडी राशि/EMD Amount` / `1,20,000`
    - `अनुमानित बिड मूल्य/Estimated Bid Value` / `60,00,000`
  - `nic_nit.txt` (NIC tender notice):
    - **Page 1**, colon style on one line:
      - `Tender Value in ₹ : 97,54,441.00`, `EMD Amount in ₹ : 1,95,100`, `Tender Fee in ₹ : 10,000`
      - `Bid Validity(Days) : 90`, `Period Of Work(Days) : 180`
      - `Bid Submission End Date : 01-Dec-2026 11:00 AM`, `Bid Opening Date : 02-Dec-2026 11:30 AM`
      - a contents line `Annexure-A ........ 4`
    - **Page 2:**
      - `ELIGIBILITY CRITERIA`, then items:
        1. `The bidder must have a valid GST registration.`
        2. `Average annual turnover of the last three financial years shall be at least Rs. 50 Lakh.`
        3. `The bidder must have completed at least one similar work of value 40% of the estimated cost in the last five years.`
      - `DOCUMENTS TO BE SUBMITTED (Technical Bid)`, then items:
        1. `Scanned copy of GST registration certificate.`
        2. `PAN card of the firm.`
        3. `Copy of EPF registration and ESI registration.`
        4. `CA certified turnover certificate for the last 3 financial years.`
        5. `Experience certificate of similar work in the last five years`, with a continuation line `   issued by an officer not below the rank of Executive Engineer.`
        6. `Affidavit that the firm has not been blacklisted by any department (Annexure-B).`
        7. `Valid labour licence.`
    - **Page 3:** `SPECIAL CONDITIONS` and `The bidder shall also submit a copy of the Udyam registration, if claiming MSE benefits.`
    - **Page 4:** first line `Annexure-A`, second line `Format of Bid Covering Letter`.
    - **Page 5:** first line `Annexure-B - Affidavit regarding non-blacklisting`.

- [ ] **Step 1: Write failing tests:**
  - `test_parse_inr_indian_formats`: `"₹ 1,95,100"`→195100, `"Rs. 50,000/-"`→50000, `"2.5 Lakh"`→250000, `"50 Lakh (s)"`→5000000, `"1.2 Crore"`→12000000, `"97,54,441.00"`→9754441.00, `"NIL"`→None;
  - `test_parse_datetime_ist_formats`;
  - `test_parse_days`;
  - `test_gem_fields` (closing 2026-12-05 15:00 IST, opening 15:30, validity 120, EMD 120000 on page 2, value 6000000 on page 2);
  - `test_nic_fields` (value 9754441.00, EMD 195100, fee 10000, validity 90, period 180, closing 2026-12-01 11:00 IST, opening 2026-12-02 11:30 IST, all on page 1);
  - `test_snippet_is_the_matched_line_and_capped` (≤ 300 chars, contains `"EMD Amount"`).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): Indian amount and date parsing, fixed-field rules`.

### Task 5: Documents the bidder must submit

**Files:**
- Create: `backend/app/reading/sections.py`, `backend/app/reading/requirements.py`, `backend/tests/test_reading_requirements.py`

**Interfaces:**
- `@dataclass ListItem(text: str, page: int, snippet: str)`.
- `list_items_under(pages: list[PageText], heading: re.Pattern, max_lines: int = 60) -> list[ListItem]`:
  - Starts after the first line matching `heading`.
  - Collects items that begin with `1.`, `1)`, `(1)`, `(a)`, `a)`, `i)`, `•`, `-` or `*`.
  - A non-numbered, indented line continues the previous item.
  - Stops at a line that is a heading: upper-case, under 80 characters and not numbered.
  - Continues across a page break; the item keeps its first page.
- `DOC_TYPE_KEYWORDS: list[tuple[str, re.Pattern]]` is ordered, first match wins, and every value is a type from `app.library.routes.STARTER_DOC_TYPES`:
  1. No-blacklisting declaration: `black ?list|debar`
  2. Power of attorney: `power of attorney`
  3. Labour licence: `labou?r licen[cs]e|\bclra\b`
  4. EPF registration: `\bepf\b|provident fund|\bpf\b`
  5. ESI registration: `\besic?\b|state insurance`
  6. GST certificate: `\bgst(in)?\b|goods and services tax`
  7. PAN card: `\bpan\b|permanent account number`
  8. MSME/Udyam certificate: `\bmsme\b|\budyam\b|\bnsic\b|\bmse\b`
  9. ISO certificate: `\biso\b`
  10. Audited balance sheet: `balance sheet|audited (accounts|financial)|profit (and|&) loss`
  11. CA turnover certificate: `turnover`
  12. Experience certificate: `experience|past performance|completion certificate|similar (nature )?works?`
  13. Work order: `work orders?|purchase orders?|letter of award`
  14. Incorporation certificate: `incorporation|partnership deed`

  Each pattern is case-insensitive.
- `doc_type_for(text: str) -> str` returns the first match, or `"Other"`.
- `years_required(text: str) -> int | None`. Matches `last|preceding|past` + a number as digits or words (two to ten) + optional `financial` + `years`, and `3 (three) years`.
- `@dataclass Requirement(text: str, doc_type: str, years_required: int | None, page: int, snippet: str, from_list: bool)`.
- `extract_requirements(pages: list[PageText]) -> list[Requirement]` works in three passes:
  1. **GeM:** the value after the `Document required from seller` label, comma-split, stopping before a line that starts with `*`. Each item gets `from_list=True`.
  2. **NIC:** `list_items_under` with the heading `documents? (to be )?(submitted|uploaded)|documents required|list of documents|check ?list|following documents`, `from_list=True`.
  3. **Mentions:** sentences outside those lists that contain a document-type keyword and one of `submit|upload|furnish|enclose|attach|copy of`, where that type was not found in passes 1–2. These get `from_list=False`.

  Duplicates by normalised text (lower-case, collapsed spaces, trailing punctuation dropped) are removed.

- [ ] **Step 1: Write failing tests:**
  - `test_gem_document_list` gives the types `[Experience certificate, Experience certificate, CA turnover certificate, Other, Other, Other]` in the order of the list. No item contains `"In case any bidder"`.
  - `test_nic_document_section` gives 7 items with the types `[GST certificate, PAN card, EPF registration, CA turnover certificate, Experience certificate, No-blacklisting declaration, Labour licence]`. Item 4 has `years_required == 3`. Item 5's text includes `"Executive Engineer"` (the continuation line is merged), and item 5 has `years_required == 5`. All have `from_list=True` and page 2.
  - `test_mention_outside_list_is_marked` gives the Udyam sentence on page 3 → `MSME/Udyam certificate`, `from_list=False`.
  - `test_unplaceable_requirement_is_other_not_dropped` (`"OEM Authorization Certificate"` → `"Other"`).
  - `test_doc_type_for_table` covers one sample per type, plus `"rates are inclusive of GST"` as a non-mention sentence (no submit verb) giving no mention.
  - `test_years_required_forms` covers `"last 3 years"`, `"preceding five financial years"`, `"3 (three) years"`, and `"three years ago"` (None).
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): required documents with document types and years`.

### Task 6: Eligibility criteria and annexures

**Files:**
- Create: `backend/app/reading/eligibility.py`, `backend/app/reading/annexures.py`, `backend/tests/test_reading_eligibility_annexures.py`

**Interfaces:**
- `@dataclass Criterion(text: str, page: int, snippet: str)`.
- `extract_eligibility(pages) -> list[Criterion]`:
  - **GeM labelled lines** become English sentences:
    - `Minimum Average Annual Turnover of the bidder (For N Years)` + value → `"Minimum average annual turnover (N years): <value>"`;
    - `Years of Past Experience Required for same/similar service` + value → `"Past experience required: <value>"`;
    - `MSE Exemption for Years of Experience and Turnover` + value → `"MSE exemption from experience and turnover: <value>"`;
    - `Startup Exemption for Years of Experience and Turnover` + value → `"Startup exemption from experience and turnover: <value>"`.
  - **NIC:** `list_items_under` with the heading `eligibility criteria|qualification criteria|pre-?qualification|minimum (eligibility|qualifying) criteria`.
- `@dataclass Annexure(title: str, page: int, snippet: str)`.
- `extract_annexures(pages) -> list[Annexure]`:
  - **Candidate lines:** at most 100 characters, matching `^(annexure|annex|appendix|form|proforma|format)\s*[-–:.]?\s*([A-Z]|[IVXL]+|\d+)\b[\s\-–:.]*(.*)$`, case-insensitive.
  - **Skipped:** contents lines (ending in dot leaders and a page number) and `form` lines whose remainder starts with a lower-case word, such as "form part of".
  - **One annexure per normalised label** (e.g. `Annexure-A`). Prefer an occurrence among the first 6 non-empty lines of a page; otherwise take the last occurrence.
  - **Title:** the label plus the rest of the line, or the next non-empty line when the rest is empty, e.g. `"Annexure-A: Format of Bid Covering Letter"`.

- [ ] **Step 1: Write failing tests:**
  - `test_gem_eligibility` gives 3 criteria: turnover `"(3 years): 50 Lakh (s)"`, experience `"3 Year (s)"`, MSE exemption `"Yes"`.
  - `test_nic_eligibility_items` gives 3 items, page 2.
  - `test_annexures_prefer_format_page_over_contents` gives `Annexure-A` on page 4 with title `"Annexure-A: Format of Bid Covering Letter"`, and `Annexure-B` on page 5. There is no page-1 hit.
  - `test_form_part_of_is_not_an_annexure`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): eligibility criteria and annexures`.

### Task 7: The reading job

**Files:**
- Create: `backend/app/reading/texts.py`, `backend/app/reading/pipeline.py`, `backend/tests/test_reading_pipeline.py`
- Modify: `backend/app/jobs/runner.py` (register the handler)

**Interfaces:**
- `texts.py`:
  - `text_key(sha256: str) -> str`, which gives `texts/<sha[:2]>/<sha>.json.gz`;
  - `async save_pages(store, key, pages: list[PageText]) -> None`, gzip JSON `{"pages": [{"page", "text", "method"}]}`, content type `application/gzip`;
  - `async load_pages(store, key) -> list[PageText]`.
- `JOB_KIND_READ = "read_tender"`.
- `async request_reading(session, tender: Tender, user_id: UUID | None, trigger: Literal["auto", "manual"]) -> TenderAnalysis`:
  - Returns the tender's existing `queued` analysis if there is one.
  - Otherwise creates one and `enqueue`s a job with payload `{"analysis_id": str}`.
  - Flushes but does not commit.
- `async run_reading(session, store: FileStore, analysis_id: UUID) -> None` runs these steps, committing after each file and after each OCR page:
  1. **convert:**
     - Set `running` and `started_at`.
     - For each non-removed `tender_document` TenderFile (oldest first) without a `DocumentText` for its stored file: download, `convert`, `save_pages`, and create the `DocumentText` with:
       - `status` = `ocr` if any page is pending, `unsupported` if `Converted.unsupported` is set, else `done`;
       - `ocr_pages_total = min(pending count, ocr_max_pages_per_file)`.
     - Pending pages over the cap become `skipped`, with `message` `"Only the first 60 scanned pages are read."`.
  2. **ocr:**
     - For each `DocumentText` in `ocr` status, read its pending pages in order: `render_png` for a PDF page, the raw bytes for an image; then `ocr_png`. Set the page to method `ocr` with its text, `save_pages`, `ocr_pages_done += 1`, update `analysis.message` to `"Reading scanned pages: X of Y"`, and commit.
     - `OcrUnavailable` → the remaining pages are `skipped` and the `DocumentText.message` is `"Scanned pages can't be read on this server (OCR is not installed)."`. `OcrFailed` on one page → that page is `skipped`.
     - When no pending pages remain → `done`.
  3. **extract:**
     - For each file, in order, run `extract_fields`, `extract_requirements`, `extract_eligibility` and `extract_annexures` on its pages. Pages with method `pending` or `skipped` are excluded.
     - Fields: the first hit per key across files wins. The other lists are de-duplicated across files by normalised text.
     - Supersede the tender's live machine items (`source="rule"`, `user_edited` false, not removed, not superseded) by setting `superseded_at`.
     - Insert the new items with `tender_file_id`, `page`, `snippet` and `analysis_id`, and `needs_review = not from_list` for requirements. Skip a new item when a live user item (`user_edited` or `source="user"`) has the same kind and normalised text. For fields, compare the same `field_key` instead.
     - Copy `checklist_choice` and `chosen_library_document_id` from a superseded `required_document` with the same normalised text.
     - Item `value` JSON: money is `{"inr": "195100.00"}`, datetimes are `{"at": iso}`, days are `{"days": 90}`.
     - **Fill empty tender fields:** for each field hit whose `Tender` column is `None`, set it and record `tender.raw["filled_from_documents"][key] = str(item.id)` (reassign `raw` so SQLAlchemy sees the change). Never overwrite a set column.
  4. **finish:**
     - Set `done`, `finished_at` and `step=None`.
     - `message` = `"Read N files (M pages by OCR). Found A values, B required documents, C eligibility criteria, D annexures."`.
     - If the tender status is `documents_received`, change it to `analysed` through `tenders.change_status`, and log `tender.status_changed`. Always log `tender.documents_read`.
  - Any `Exception` in `run_reading` → roll back, set the analysis to `failed` with `message = "Reading failed: <reason>"`, commit, and do not re-raise. The cached work stays, so **Read again** continues cheaply.
    - Catch `Exception` only, never `BaseException`. Cancellation and shutdown must propagate, so the job stays locked and the queue's stale-job reclaim resumes it after a restart.
    - `run_reading` accepts an analysis in `queued` or `running` (a resumed job). It returns without changes for one already `done` or `failed`.
- Handler registration: `HANDLERS[JOB_KIND_READ]` runs `run_reading(session, get_file_store(), UUID(payload["analysis_id"]))`.

- [ ] **Step 1: Write failing tests** (LocalFileStore on `tmp_path`, PDFs built with PyMuPDF from fixture lines, files attached with `ingest_upload` and `TenderFile` rows, `ocr_png` monkeypatched with a counting fake):
  - `test_text_pdf_fills_empty_fields_and_marks_analysed`:
    - the tender is in `documents_received` with `emd_inr=None`;
    - after the job, `emd_inr == 120000` and `raw["filled_from_documents"]["emd_inr"]` is the field item's id;
    - the status is `analysed`, the analysis is `done`, and the message reports the counts.
  - `test_portal_value_is_never_overwritten`: `emd_inr` was already 100000 and stays 100000, and the field item still exists.
  - `test_scanned_page_ocr_once_and_cached`: a blank page, with the fake OCR returning `"EMD Amount : Rs. 25,000"`. EMD 25000 is found. A second `request_reading` and `run_reading` makes no further OCR calls.
  - `test_garbled_hindi_page_goes_to_ocr`: the Kruti Dev page from Task 2 → OCR is called for it, and no item contains `"fufonk"`.
  - `test_ocr_resumes_after_interruption`:
    - a 3-page scan, where the fake raises `asyncio.CancelledError` on page 2 of the first run;
    - the second run OCRs only pages 2 and 3;
    - `ocr_pages_done == 3`.
  - `test_ocr_unavailable_skips_with_message` (the analysis is `done`, and the file message mentions OCR).
  - `test_rereading_keeps_corrections_and_choices`:
    - on run 1, the user edits an eligibility item (`user_edited`) and sets `not_applicable` on the PAN requirement;
    - run 2 does not supersede the edited item, the new PAN item carries `not_applicable`, and no duplicate live items exist.
  - `test_same_file_on_two_tenders_converted_once` (one `DocumentText`).
  - `test_unsupported_doc_reported_and_finishes`.
  - `test_storage_failure_marks_failed_with_message`.
  - `test_request_reading_reuses_queued`: one `Job` row with kind `read_tender`, and the same analysis is returned twice.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): resumable read_tender job with OCR cache and field filling`.

### Task 8: Reading API and automatic start

**Files:**
- Create: `backend/app/reading/schemas.py`, `backend/app/reading/routes.py`, `backend/tests/test_reading_api.py`
- Modify: `backend/app/main.py` (router), `backend/app/files/attach.py`: one call at the end, keeping the change small because plan 4 also edits this file.

**Interfaces:**
- `POST /tenders/{tender_id}/analysis` → 202 `AnalysisOut`, via `request_reading(trigger="manual")`. A tender with no live `tender_document` → 409 `"Upload the tender documents first."`. Activity: `tender.reading_requested`.
- `GET /tenders/{tender_id}/analysis` → `ReadingOut {analysis: AnalysisOut | None, files: [FileReadingOut], items: [ItemOut]}`:
  - `analysis` is the latest by `created_at`.
  - `files` lists the live tender documents with their `DocumentText` state.
  - `items` are live items (not removed, not superseded), ordered by kind (`field`, `required_document`, `eligibility`, `annexure`), then page.
- `AnalysisOut {id, status, step, message, trigger, started_at, finished_at, created_at}`.
- `FileReadingOut {tender_file_id, filename, status: str | None, page_count, ocr_pages_done, ocr_pages_total, message}`. `status` is `None` when the file has not been converted yet.
- `ItemOut`:
  - `id`, `kind`, `field_key`, `text`;
  - `value: dict | None`, `doc_type`, `years_required`;
  - `file: {tender_file_id, filename} | None`, `page`, `snippet`;
  - `source`, `needs_review`, `user_edited`, `checklist_choice`;
  - `differs_from_portal: bool`. This is true for a field item when the tender column is set, `filled_from_documents` does not point to this item, and the item's value differs from the column.
- `POST /tenders/{tender_id}/items`:
  - Body `ItemIn {kind, text (1–2000), field_key?, value?, doc_type? (≤100, default "Other" for required_document), years_required? (1–20), page? (≥1), tender_file_id? (must be a live file of this tender)}`.
  - Returns 201 `ItemOut` with `source="user"`.
- `PATCH /tenders/{tender_id}/items/{item_id}`:
  - Body `ItemPatch`, any subset of `text, doc_type, years_required, page, value`.
  - Sets `user_edited=True` and `needs_review=False`.
  - A field's `value` is validated by `field_key` type. When `filled_from_documents[field_key]` points to this item, the tender column is updated too.
- `DELETE /tenders/{tender_id}/items/{item_id}` → 204. Sets `removed_at`; when `filled_from_documents[field_key]` points to it, the tender column is cleared and the map entry dropped.
- Item activity: `tender.item_added`, `tender.item_edited`, `tender.item_removed`.
- **Automatic start** in `attach_uploads`, after its commit, when `kind == "tender_document"` and something was attached: if the tender has no expected names, or every expected name is received, call `request_reading(session, tender, user.id, "auto")` and commit.
  - For the "every expected name is received" check, extract a helper `async all_expected_received(session, tender) -> bool` next to the expected-name matching that `GET /tenders/{id}/files` uses (browser `(1)` copies included).
  - Use that helper both there and here.

- [ ] **Step 1: Write failing tests:**
  - `test_start_reading_enqueues_job` (202; a `read_tender` job exists; a second POST returns the same analysis id);
  - `test_start_without_documents_409`;
  - `test_get_reading_shape` (after running the job inline with `run_reading`: analysis `done`, file `page_count`, items with `file.filename`);
  - `test_differs_from_portal_flag`;
  - `test_add_edit_delete_item` (POST 201 `source user`; PATCH sets `user_edited`; DELETE hides it, and the row keeps `removed_at`);
  - `test_editing_filled_field_updates_tender`;
  - `test_deleting_filled_field_clears_tender`;
  - `test_other_company_404` (GET, POST, PATCH, DELETE);
  - `test_auto_start_when_last_expected_document_arrives` (two expected; the first upload → no job; the second → job);
  - `test_auto_start_for_tender_without_expected_list`;
  - `test_extra_files_do_not_start_reading`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): reading and item API, automatic start after the last document`.

### Task 9: Document checklist

**Files:**
- Create: `backend/app/reading/checklist.py`, `backend/tests/test_reading_checklist.py`
- Modify: `backend/app/reading/routes.py`, `backend/app/reading/schemas.py`

**Interfaces:**
- `title_match(requirement_text: str, docs: list[LibraryDocument]) -> LibraryDocument | None`:
  - Significant words are lower-case words of 3 or more letters that are not in a fixed stop-word list (the, and, for, with, copy, certificate, document, documents, of, from, any, valid, scanned).
  - The score is the number of shared words divided by the number of the title's significant words.
  - Returns the highest score that is at least 0.5 with at least one shared word; a tie goes to the newest document.
- `async build_checklist(session, tender: Tender) -> ChecklistOut`. There is one entry per live `required_document` item:
  - **`not_applicable` / `will_arrange` choice:** that status, with no document.
  - **`file` choice:** the chosen library document if it is live, `match="user"`. If it was removed → `missing` with the warning `chosen_removed`.
  - **`auto`:**
    - The company's live library documents with `doc_type == item.doc_type` → the non-expired one with the latest `valid_until`; otherwise the latest created. `match="type"`.
    - Else, if `doc_type == "Other"`, `title_match` → `match="title"`.
    - Else `missing`.
  - **Warnings** are structured:
    - `{"code": "expired", "date": "YYYY-MM-DD"}`;
    - `{"code": "years", "required": N, "available": M}`, where M is the count of distinct non-empty `year` values among live library documents of that type, shown when `years_required` > M;
    - `{"code": "chosen_removed"}`.
- `ChecklistEntryOut {item: ItemOut, status: "present" | "missing" | "not_applicable" | "will_arrange", document: {id, title, doc_type, valid_until, stored_file_id} | None, match: "type" | "title" | "user" | None, warnings: [dict]}`.
- `ChecklistOut {entries, counts: {present, missing, not_applicable, will_arrange}}`.
- `GET /tenders/{tender_id}/checklist` → `ChecklistOut`.
- `PUT /tenders/{tender_id}/checklist/{item_id}`:
  - Body `{choice: "auto" | "file" | "not_applicable" | "will_arrange", library_document_id?: UUID}`.
  - `file` needs a live library document of the caller's company, otherwise 422 or 404.
  - Returns the entry. Activity: `tender.checklist_changed`.

- [ ] **Step 1: Write failing tests:**
  - `test_type_match_prefers_valid_newest`;
  - `test_expired_only_match_is_present_with_warning`;
  - `test_other_type_title_match` (the requirement `"OEM Authorization Certificate"` matches the library title `"OEM authorization letter - Dell"`, `match="title"`);
  - `test_missing_keeps_quote_and_page`;
  - `test_years_warning` (3 required, library years `2024-25` and `2023-24` → `available 2`);
  - `test_override_not_applicable_and_will_arrange`;
  - `test_override_specific_file`;
  - `test_chosen_file_removed_warns_missing`;
  - `test_other_company_library_document_rejected`;
  - `test_superseded_and_removed_items_excluded`;
  - `test_counts`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(reading): document checklist matched by type and title`.

### Task 10: Reading panel (frontend)

**Files:**
- Create: `frontend/src/features/reading/ReadingPanel.tsx`, `ReadingPanel.test.tsx`, `SourceButton.tsx`
- Modify: `frontend/src/lib/types.ts` (`Analysis`, `FileReading`, `ExtractedItem`, `Reading`), `frontend/src/test/fixtures.ts`, `frontend/src/features/tenders/TenderDetail.tsx` (panel after `TenderFilesPanel`, with `onChanged={() => mutate()}`)

**Interfaces:**
- `ReadingPanel({tenderId, onChanged})`:
  - **Data:** SWR key `tenders/{id}/analysis`, with `refreshInterval` 3000 while the status is `queued` or `running`. When the status becomes `done`, call `onChanged` (the tender's fields and status changed) and revalidate `tenders/{id}/checklist`.
  - **Status copy:**
    - no analysis: `"The documents have not been read yet."` with the button **Read documents**;
    - `queued`: `"Waiting to start…"`;
    - `running`, step `convert`: `"Reading the files…"`;
    - `running`, step `ocr`: the server `message`;
    - `running`, step `extract`: `"Finding values and requirements…"`;
    - `done`: `"Read on <formatIst(finished_at)>. <message>"` with **Read again**;
    - `failed`: an `ErrorPanel` with the message and **Try again**.
    - A 409 from the POST shows its detail inline.
  - **Values found:** a table of field items with these labels:
    - `value_inr` "Tender value", `emd_inr` "EMD", `tender_fee_inr` "Tender fee";
    - `closing_at` "Bid closing", `opening_at` "Bid opening";
    - `bid_validity_days` "Bid validity", `work_period_days` "Period of work".

    Money shows with `formatInr`, dates with `formatIst`, days as `"90 days"`. Badges: amber "Differs from portal" and amber "Check" for `needs_review`.
  - **Lists:** "Eligibility" and "Annexures and forms", each item with its source button, **Edit**, **Remove**, and an **Add criterion** / **Add annexure** form.
  - **Edit** is inline: the text input is labelled `"Edit <kind>"`, followed by **Save** (PATCH) and **Cancel**.
  - **Remove** asks `"Remove this item? It stays on record."` and then sends DELETE.
  - **File lines:** `"<filename>: <page_count> pages"` plus `", <ocr_pages_done> read by OCR"` when there are OCR pages, or the file `message`.
- `SourceButton({file, page, snippet})` is a button labelled `"p. <page> · <filename>"` with `aria-expanded`. It toggles a `<blockquote>` holding the snippet. With no page it renders nothing.

- [ ] **Step 1: Write failing tests** (MSW):
  - `not_read_shows_button_and_starts_reading` (POST with the CSRF header; then "Waiting to start…");
  - `polling_shows_ocr_progress` (queued → running/ocr "Reading scanned pages: 2 of 5" → done);
  - `done_shows_values_with_source_quote` (click "p. 2 · bid.pdf" → snippet visible, `aria-expanded="true"`);
  - `differs_from_portal_badge`;
  - `failed_shows_try_again`;
  - `start_without_documents_shows_409_detail`;
  - `edit_item_patches`;
  - `remove_asks_then_deletes`;
  - `add_criterion_posts`;
  - `file_lines_show_ocr_and_messages`;
  - `calls_onChanged_when_reading_finishes`.
- [ ] **Step 2: Run** `npx vitest run src/features/reading` (in PowerShell). Expected: FAIL.
- [ ] **Step 3: Implement.** **Step 4: Run** the suite, `npx tsc --noEmit` and `npm run build`. Expected: PASS. The pre-existing lint errors in TenderFilters/TenderList are not this plan's.
- [ ] **Step 5: Commit** `feat(frontend): reading panel with values, eligibility, annexures and sources`.

### Task 11: Checklist panel (frontend)

**Files:**
- Create: `frontend/src/features/reading/ChecklistPanel.tsx`, `ChecklistPanel.test.tsx`
- Modify: `frontend/src/lib/types.ts` (`ChecklistEntry`, `Checklist`), `frontend/src/features/tenders/TenderDetail.tsx` (below `ReadingPanel`)

**Interfaces:**
- `ChecklistPanel({tenderId})`:
  - **Data:** SWR key `tenders/{id}/checklist`, also library documents from `library` for the picker.
  - **Header counts:** `"N present · N missing · N not applicable · N to arrange"`.
  - **Each entry shows:**
    - the requirement text, a doc-type badge, and a status badge: Present (green), Missing (red), Not applicable (grey), Will be arranged (blue);
    - for a match: the document title, `formatDate(valid_until)` and **Download** (`files/{stored_file_id}/url` → `startDownload`);
    - the match note: "matched by type", "matched by title — check" or "chosen by you".
  - **Warnings:**
    - `expired` → `"Expired on <formatDate>"`;
    - `years` → `"<required> years asked, <available> in the library"`;
    - `chosen_removed` → `"The chosen file was removed"`.
  - **Missing:** the snippet and `SourceButton`.
  - **Override select,** labelled `"Document for <text>"`:
    - options: Automatic, Not applicable, Will be arranged, then the library documents of the same type first, then all others;
    - sends PUT, then revalidates.
  - **Empty state:** `"No required documents found yet. Read the documents, or add one."`.
  - **Add required document** has a text field and a doc-type select (from `library/types`) and POSTs the item.

- [ ] **Step 1: Write failing tests:**
  - `renders_present_missing_and_warnings`;
  - `override_marks_not_applicable` (PUT body `{choice: "not_applicable"}`, CSRF header);
  - `choose_specific_file` (PUT `{choice: "file", library_document_id}`);
  - `download_matched_document` (`startDownload` mocked);
  - `add_required_document_posts`;
  - `empty_state_text`.
- [ ] **Step 2: Run.** Expected: FAIL. **Step 3: Implement.** **Step 4: Run** the suite, typecheck and build. Expected: PASS.
- [ ] **Step 5: Commit** `feat(frontend): document checklist with overrides`.

### Task 12: Turn it on in production, with real documents

**Files:**
- Modify: `backend/Dockerfile`, `docs/deploy.md`; add real-document fixtures under `backend/tests/fixtures/reading/` with tests in `backend/tests/test_reading_real.py`.

- [ ] **Step 1: Dockerfile.** Before `pip install`, add `apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin && rm -rf /var/lib/apt/lists/*`.
- [ ] **Step 2: Image check, locally with Docker Desktop.**
  - Create `backend/dev/ocr_smoke.py`. It renders a PyMuPDF page containing `"EMD Amount 50000"` at 200 dpi, runs `ocr_png` with `eng+hin`, prints the text, and exits 1 unless `"50000"` is in it.
  - Run `docker build -t tender-api-test backend`, then `docker run --rm -m 512m tender-api-test python dev/ocr_smoke.py`. Pytest is not in the production image. Expected: exit 0 and the text printed.
  - Record the image size in the ledger.
- [ ] **Step 3: Real documents.** Ask the user for 2–3 real public tender documents: a GeM bid PDF (downloaded in their browser), a Jharkhand or CPPP NIT, and if possible a scanned or Hindi one.
  - Save them as fixtures; they are public documents.
  - Write `test_reading_real.py` with the values a person reads off each document: EMD, value, closing date, at least 3 required documents with their types, and an annexure.
  - Tune the patterns until those tests pass, keeping all earlier tests green.
  - Each pattern change gets a ledger ruling.
- [ ] **Step 4: Deploy.**
  - Merge the branch to `main`. This needs the user's go-ahead at this point, because `main` deploys: Render builds from `main`, and the new migration runs on start.
  - `npm run deploy` for the frontend.
  - Check `/health` and that `/openapi.json` lists `/tenders/{tender_id}/analysis`.
- [ ] **Step 5: Live check** in the browser pane, on the user's session:
  1. on a test tender, upload one real document;
  2. reading starts by itself; watch the status;
  3. the values match the document, and clicking a source shows the quote;
  4. if the document is scanned, the OCR progress advances, and the Render service stays responsive while it runs (open another page);
  5. the checklist shows present and missing documents against the library;
  6. edit an item, then Read again → the edit is kept;
  7. remove the test files and reset the tender's status and fields afterwards.
- [ ] **Step 6: Docs:**
  - `docs/deploy.md` gets a section "Reading documents": Tesseract in the image, OCR speed on Render free, the text cache in storage.
  - It also gets a note "Third-party licences": PyMuPDF AGPL-3.0, Tesseract Apache-2.0.
  - Commit `chore: reading documents in production, deploy docs`.
