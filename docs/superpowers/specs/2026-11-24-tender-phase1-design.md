# AI Tender Project: phase 1 design

Date: 2026-11-24
Status: approved 2026-11-24

## 1. Intent and why

A single Indian company bids on government tenders (GeM, CPPP and the Jharkhand
state portal). Today its team finds tenders by hand, reads long tender
documents, works out which company documents are required, and fills annexure
forms by hand.

The client has commissioned a full bid management system (tender information,
AI bid management, EMD/BG tracking, dashboards, competitor intelligence). One
freelancer builds it and **submits it as a product**: a public web app that
several of the company's staff log in to. The client will not pay for
maintenance, so running costs must stay at or near zero, using free tiers and
open-source parts.

This document covers **phase 1** of that product, built to production
standard (real login, tests, error handling, deployable). Phase 1 delivers the
core flow:

> tender appears in a list → team shortlists it → documents come in →
> the system reads them → required documents are checked against the company's
> library (present or missing) → annexures come out as filled Word files.

Later phases (approvals and roles, EMD/BG, dashboards, notifications,
competitor intelligence) are out of scope here, but this design must not block
them.

## 2. Goals, non-goals, anti-goals

**Goals**

1. Tender list filled automatically and for free from GeM, CPPP eProcure and
   Jharkhand e-tender, plus manual entry for any other source.
2. Documents attached to a shortlisted tender in two ways: a Chrome extension
   that catches portal downloads, and plain drag-and-drop upload.
3. The system reads the tender documents and extracts key facts, the list of
   documents the bidder must submit, and the annexures to fill. Every extracted
   item cites the file and page it came from.
4. A reusable company document library. Each tender gets a checklist where every
   required document shows as present (with the matched file) or **missing**
   (with the clause that asks for it).
5. Annexures produced as editable Word (.docx) files filled from the company
   profile, ready for the team to review, print, sign and stamp.
6. Several users, logging in over the internet.

**Non-goals for phase 1**

- Approvals, roles and hierarchy-wise access (all users equal for now).
- EMD/BG tracking, finance requests.
- Dashboards, email/desktop notifications, corrigendum alerts.
- Competitor intelligence and results tracking.
- Submitting bids on any portal.
- Multiple companies (one company only, see constraints).

**Anti-goals (would make it a failure even if it works)**

- A recurring paid service being *required* to run it.
- Getting around captchas or other portal protections in any way: no
  captcha-solving services, no spoofing a browser to fetch protected files, no
  reverse-engineering encrypted portal APIs. A human always solves the captcha.
- Scraping paid aggregators (Tender247 and similar).
- AI output the team cannot check: an extracted requirement without a source
  page is not acceptable.
- Heavy load on government portals that could get an IP blocked.
- Company documents (PAN, GST, bank details) exposed publicly. The app is on
  the public internet, so every file and record sits behind login.

## 3. Constraints

- **Hosting (decided by the freelancer):** frontend on **Cloudflare**
  (Next.js on Workers via the OpenNext Cloudflare adapter; the free plan
  allows commercial use), backend on
  **Render or Railway**. Known limits of their free tiers that shape this
  design:
  - Render free web services sleep after about 15 minutes without traffic
    and take tens of seconds to wake. Their free Postgres expires after
    30 days. Free instances have little RAM (about 512 MB), and the disk is
    wiped on every deploy and restart. Free background workers and cron jobs
    are not available.
  - Railway has no permanent free tier: a trial credit, then a small monthly
    plan.
  - Neither offers an Indian region; the nearest is Singapore.
  - Vercel was first chosen for the frontend, then replaced by Cloudflare
    because Vercel's free Hobby plan is for non-commercial use only.
  - The backend cannot move to Cloudflare's free tier: Workers have a small
    CPU budget per request and cannot run the Python document tooling or
    long crawls, and Cloudflare Containers need a paid plan.
- **Zero or near-zero running cost.** Every external service is on a free
  tier, and each one sits behind an interface so it can be swapped.
- **One company**, possibly more later. Every core record carries a
  `company_id` from day one. No multi-company UI or isolation now.
- **One developer** (the freelancer, with Claude).
- **Handover (2026-11-27):** the freelancer leaves after delivery, and the
  client runs the product alone. Nothing may depend on the freelancer's own
  PC. Work that needs an Indian IP (portal crawls) runs on a runner the client
  owns (section 8).
- **Open-source tooling only for reading documents (2026-11-27):** no hosted
  LLM API and no local model. PyMuPDF, Tesseract and rules (section 5.4).
- **Portal facts established by testing from an Indian IP on 2026-11-24:**
  - **GeM** (`bidplus.gem.gov.in/all-bids`): public bid list available as JSON
    via a POST to `/all-bids-data` with a CSRF token taken from the page. No
    captcha. About 42,000 ongoing bids; 10 per page; supports keyword search,
    date filter and sort by newest. Fields include bid number, items,
    quantity, ministry, department, start and end dates, high-value flag,
    single/two-packet flag, GeM bid id. **No tender value or EMD in the
    list.** Bid PDF download (`/showbidDocument/{id}`) returns an empty body
    to a script, so documents come in through the extension or upload.
  - **CPPP eProcure** (`eprocure.gov.in/eprocure/app`) and **Jharkhand**
    (`jharkhandtenders.gov.in/nicgep/app`) run the same NIC GePNIC software.
    Search pages have a captcha. The home page "latest tenders" table and the
    path **Tenders by Organisation → organisation's tender list → tender
    detail** need no captcha. The detail page gives tender value, EMD, EMD
    exemption, tender fee, work description, category, contract type, number
    of covers, bid validity, period of work, location, pincode, inviting
    authority, key dates, and the **names** of attached documents (NIT, work
    item documents, BOQ, corrigenda). Document download is behind a captcha.
    Links are session-bound (Tapestry `DirectLink` with a session parameter),
    so a crawl must follow links within one session rather than store URLs.
  - **GeM-CPPP** (the new central site) encrypts every API request with a
    per-session key and has a captcha. Not used.
  - GeM is reported to answer only Indian IP addresses. Whether GeM and NIC
    answer from Render/Railway's Singapore region is **untested** (see 5.2).
- **Polite crawling:** at most twice a day per portal, a few seconds between
  requests, only re-fetch tender details that are new or changed.
- **Windows dev machine.** The backend ships as a Docker image so it can move
  between Render, Railway or any other host.

## 4. Approaches

Three ways were considered.

| | Approach | Trade-off |
| --- | --- | --- |
| **A (chosen)** | Python FastAPI backend + Next.js frontend + PostgreSQL | Two codebases, but Python has the strongest open-source tools for the hard part (PDF reading, Excel BOQs, Word templates) |
| B | Single Next.js (TypeScript) app | One codebase, but PDF/Excel/Word tooling in JavaScript is weaker on exactly what the product is judged on |
| C | Streamlit (Python only) | Fastest to build, but throwaway: cannot grow into roles, approvals, dashboards, notifications |

The freelancer handed over the choice of stack, and A was picked for its
document tooling and for growing into the later phases. Hosting then settled
on Cloudflare (frontend) plus Render or Railway (backend), which fits A:
Next.js on Cloudflare, the FastAPI Docker image on Render or Railway.

For tender data, a paid API (Tenderbook) was first chosen, then dropped because
of the cost constraint. It stays as an optional connector slot.

A local AI model (Ollama) was planned for zero cost, then dropped because
free hosting has nowhere to run one. A hosted LLM API (Gemini free tier) was
then planned, and dropped on 2026-11-27 in favour of open-source tools only:
document reading uses PyMuPDF, Tesseract OCR and rules (section 5.4). Running
a model on the freelancer's PC was ruled out by the handover constraint.

## 5. The design

### 5.1 Parts and hosting

```
   Users' browsers ──► Next.js frontend (Cloudflare)
         │                    │  REST + auth token
         │                    ▼
  Chrome extension ──► FastAPI backend (Render / Railway, Docker)
  "Send to Tender App"   - REST API, auth
                         - in-process job runner (analysis, crawls)
                         - fetchers, document pipeline, annexure generator
                              │            │              │
                              ▼            ▼              ▼
                     PostgreSQL     Object storage     Tesseract OCR
                     (Supabase      (Supabase          (in the backend image,
                      free)          Storage, 1 GB)     low-priority process)

  External scheduler (GitHub Actions cron) ──► POST /jobs/crawl  (twice daily)
```

**Builder's calls on services, each behind an interface:**

- **Database:** Supabase free Postgres, not Render's, because Render's free
  Postgres expires after 30 days. Any Postgres works (Neon is the fallback).
  A Supabase free project pauses after a week without activity; the
  twice-daily crawl keeps it active.
- **File storage:** Cloudflare R2 (S3-compatible, 10 GB free, no download
  fees). The backend's disk is wiped on restart, so files cannot live there.
  1 GB alternatives (Supabase Storage) fill up after roughly a hundred
  tenders.
- **Background jobs:** free tiers have no separate worker. Jobs run in the
  backend process from a Postgres-backed queue, so a job that dies in a
  restart is picked up again. Jobs must be **resumable in steps** (per file,
  per chunk), because the process can be stopped.
- **Scheduling:** a GitHub Actions cron calls a protected endpoint twice a
  day to start crawls. This also wakes a sleeping Render service. While a job
  runs, the backend keeps itself awake.
- **Memory budget:** about 512 MB and a tenth of a CPU on Render free. No ML
  libraries in the backend. PDFs are read with PyMuPDF page by page. Scanned
  pages are rendered one at a time and passed to the Tesseract command-line
  program as a separate, low-priority process, so memory stays bounded and the
  API stays responsive. OCR is slow there (seconds per page) and runs as a
  background job. Docling is dropped.

**File storage and records (decided):** files are **never deleted**, because
the company needs every tender's documents as a permanent record. Original
files are never altered (no re-compression). Duplicates are stored once, keyed
by SHA-256 hash. Storage has two tiers behind a `FileStore` interface:

- **Active tier:** Cloudflare R2, for open and recently closed tenders and the
  company library.
- **Archive tier:** 60 days after a tender's closing date, its files move
  automatically to the **company's own cloud storage** (Google Drive or
  OneDrive, whichever the company uses), in folders like
  `Tenders/<year>/<portal>/<tender ref>/`. The app keeps the link and fetches
  an archived file back on demand. Which archive provider to build first is
  open (section 8). The interface comes first, and archiving stays off until
  a provider is configured.
- A **storage meter** in Settings warns at 70% and 90% of the active tier.
- Estimated growth is about 1 GB a month (to be checked against real
  volumes). Extracted text is kept as compressed files in object storage, not
  in the 500 MB free database.

### 5.2 Tender sources

A `TenderSource` interface with one implementation per source, each producing
normalised tender records. Sources:

1. **GeM fetcher.** Runs GeM's own keyword search once per watched keyword,
   newest first, and stops at bids already stored. Stores the fields listed in
   section 3. Value and EMD stay empty until a document is read.
2. **NIC fetcher (GePNIC)**, one configured instance each for CPPP eProcure and
   Jharkhand. Walks only the **watched organisations** (Tenders by
   Organisation → organisation list → detail page, inside one session), plus
   the no-captcha home-page "latest tenders" table. Stores the detail fields
   from section 3 and the list of expected document names. Adding another NIC
   state portal later is a config entry.
3. **Manual entry.** A form to add a tender by hand (title, reference, portal,
   authority, closing date, value, EMD, portal link) for any other source.
4. **Tenderbook connector slot.** Interface only, not implemented.

**Watch list:** a settings screen holds the keywords, GeM categories and NIC
organisations to follow. The first run takes only tenders that are still open;
there is no archive backfill.

**Indian IP risk (builder's call):** the fetchers are a standalone Python
package with a small command-line entry point. They can run either inside the
backend, or as a **"local runner"** on any machine in India (the client's
office PC, or the freelancer's) that posts results to the backend's ingest API
using a runner token. The first build task is to test GeM and NIC from the
hosted backend. If the portals refuse it, the local runner is used, scheduled
with Windows Task Scheduler. The backend never needs to reach the portals
itself for anything except crawling.

Every tender keeps its **source portal**, **portal reference**, and a **portal
URL the user can open** (for NIC, a link to the portal's organisation page,
since detail links are session-bound). De-duplication key: (portal, portal
reference).

Each crawl run is logged (started, finished, counts, errors) and shown on a
status screen, so a broken fetcher is visible, not silent.

**Corrigenda:** if a re-fetch sees new document names on a tender, the tender
is flagged "documents changed" and, if shortlisted, shown as needing
re-download.

### 5.3 Getting documents onto a tender

Documents matter only for **shortlisted** tenders. A tender has a status:
`new → shortlisted → documents_received → analysed`, and `dropped` at any point.

**(a) Chrome extension, "Send to Tender App"**

- The user installs the extension and signs in once inside it. It stores the
  backend URL and an auth token.
- In the web app, a shortlisted tender has a **Get documents** button. It
  marks that tender as the user's **active tender** on the backend (expires
  after 30 minutes) and opens the portal in a new tab.
- The user finds the tender on the portal if needed, types the captcha, and
  downloads as usual.
- The extension uses the Chrome `downloads` API to see downloads from known
  portal domains (GeM, eprocure.gov.in, jharkhandtenders.gov.in, plus a
  configurable list). When a download completes, it uploads the file to the
  backend, which attaches it to the user's active tender. The extension never
  touches captchas, page content or portal requests.
- The extension popup shows the active tender, the files sent, and a **Stop**
  button.
- Matching check: where the tender has expected document names (NIC detail
  page), the app shows each one as received or still to download. A file
  matching no expected name is still attached and marked "unexpected".
- Packaging: the extension is loaded unpacked in Chrome developer mode, or
  shipped as a .zip. A Chrome Web Store listing is out of scope for phase 1.

**(b) Plain upload**

- Drag and drop (or file picker) on the tender page. Multiple files and ZIP
  files (unpacked on the server) accepted.
- The same "expected documents" checklist shows what is still missing.

Once at least one file is attached, the user clicks **Analyse**. Analysis also
starts automatically once every expected document has arrived.

### 5.4 Reading tender documents

Pipeline per tender (background job, resumable per step and per OCR page),
using open-source tools only:

1. **Convert** each tender document to text with page numbers. PDFs via
   PyMuPDF. A page with little or no text, or with garbled text (Hindi PDFs
   often use legacy fonts that extract as junk), is rendered to an image and
   read by **Tesseract** (English and Hindi). Excel BOQs via openpyxl (.xlsx)
   and xlrd (.xls, common on NIC), Word via python-docx, images via Tesseract,
   CSV and text as they are. ZIPs are already unpacked at upload. Old binary
   Word (.doc) is reported as unreadable ("save it as PDF or .docx").
   Extracted text is kept as a compressed file in object storage, keyed by
   the source file's hash, so a file attached to two tenders is read once.
2. **Rules** for the fixed fields that follow NIC and GeM patterns: tender
   value, EMD, tender fee, bid closing and opening dates, bid validity and
   period of work. Amounts are read as Indians write them ("₹ 1,95,100",
   "Rs. 50,000/-", "2.5 Lakh", "1.2 Crore").
3. **Pattern and keyword extraction** for the rest:
   - **documents the bidder must submit:** GeM's "Document required from
     seller" list, NIC's numbered "documents to be submitted" sections, and
     clear mentions elsewhere (marked for checking). Each gets a normalised
     document type (see 5.5) by keywords, and a "years required" count where
     the text asks for e.g. "last 3 years".
   - **eligibility criteria:** GeM's turnover and experience lines, and the
     items under NIC "eligibility / qualification criteria" headings.
   - **annexures and forms to fill:** headings such as "Annexure-A",
     "Form 3", "Proforma", with the page where the format starts.
   There is no generated summary; the tender's own work description serves.
4. **Store** every extracted item with file, page and quoted snippet. The UI
   shows the snippet on click so the team can check it. Values found in the
   documents fill the tender's empty fields (GeM lists have no value or EMD);
   a portal value is never overwritten, and a document value that differs
   from it is flagged.

**Accuracy:** pattern extraction works well on NIC and GeM documents, which
follow fixed layouts, and misses things in free-form documents. Every item is
checkable at its source, and the team corrects what is wrong. Test with real
Jharkhand tenders early, because Hindi and scan quality are the main risk.
Snippets keep the original language. Annexure output is English only in
phase 1.

**Corrections:** users can edit, delete or add any extracted item, and
corrections are saved. Reading a tender again (for example after a
corrigendum) keeps the team's corrections and checklist choices.

**Privacy:** documents never leave the hosting (backend, database, storage).

### 5.5 Company profile and document library

**Company profile:** one record with the fields annexures need: legal name,
registered address, PAN, GSTIN, CIN or registration number, MSME/Udyam number,
year of incorporation, authorised signatory name and designation, contact
phone and email, bank details for refunds, annual turnover for recent years,
and free-form key/value extras.

**Document library:** reusable company documents, each with a **document
type** from a starter list (GST certificate, PAN card, incorporation
certificate, MSME/Udyam certificate, ISO certificates, audited balance sheets
and CA turnover certificate per year, experience and work-order certificates,
power of attorney, EPF/ESI registration, labour licence, no-blacklisting
declaration, and "other"), plus title, validity dates where relevant, and the
file. Users can add their own types. The starter list is refined from the
client's real documents.

**Per-tender extras:** files attached only to one tender, separate from the
tender documents themselves.

### 5.6 Document checklist

For each required document extracted in 5.4:

- Match it to library documents by document type first, then, where the type
  is "other", by the words the requirement shares with library document
  **titles** (never file contents).
- Show **present** (matched file, with a warning if it has expired or the
  years don't cover what is asked, e.g. "last 3 years" turnover) or
  **missing** (with the quoted clause and page).
- The user can override a match: pick a different file, or mark it "not
  applicable" or "will be arranged".

### 5.7 Annexure generation

- An **annexure template library** of .docx templates with placeholders filled
  by docxtpl (Jinja-style tags) from the company profile, the tender (name,
  reference, authority, dates, EMD) and today's date.
- For each annexure found in 5.4, the system suggests a template by title. If
  one matches, it fills it. If not, the annexure is listed as "no template
  yet" with its source page, and the user can **create a template from the
  tender's format**: the system drafts a .docx from that page's text, inserts
  placeholders for fields it recognises, and the user edits and saves it to
  the library for reuse.
- Output: one .docx per annexure, downloadable one at a time or as a ZIP.
  Placeholders that couldn't be filled are highlighted so the team sees what
  to complete by hand.
- Starter templates come from the annexure formats the client usually fills
  (they will supply them).

### 5.8 Screens

1. **Tender list:** search, filters (portal, closing date, value range,
   authority, status), columns for title, reference, authority, portal,
   closing date, value, EMD, status. Actions: shortlist, drop, open.
2. **Tender detail:** facts (with source), work description, eligibility, document
   checklist, annexures, files, expected-documents panel, Get documents and
   upload area, Analyse button, analysis progress.
3. **Company profile** form.
4. **Document library:** list, upload, type, validity.
5. **Annexure templates:** list, upload, edit placeholders, preview.
6. **Settings:** watch list (keywords, GeM categories, NIC organisations),
   users.
7. **Fetcher status:** last runs, counts, errors, run now.

Sketch of the tender detail checklist:

```
Tender: Renovation of Boundary Wall … Ranchi   Closes 01-Dec-2026 11:00
Value ₹97,54,441 · EMD ₹1,95,100 · Fee ₹10,000         [Get documents]
─────────────────────────────────────────────────────────────────────
Expected documents        Tendernotice_1.pdf ✅  BOQ_164278.xls ✅
                          F-2-51.pdf ✅          Corrigendum.pdf ⏳
Required documents
  GST registration certificate        ✅ gst_cert.pdf
  Turnover ≥ ₹5 Cr (3 yrs, CA cert)   ⚠️ only 2 years in library (p.6, cl.3.1)
  ISO 9001                            ❌ Missing (p.14, cl.4.2)
Annexures
  Annexure-III Bidder declaration     📝 Filled · download .docx
  Annexure-V Technical bid form       ⚪ No template yet (p.21)
```

### 5.9 Users, login and security

- Email and password login, with users created by an admin (no public
  sign-up). The first user is the admin. Password reset by the admin is
  enough for phase 1. The user table carries a `role` field (admin or member
  now) so phase 2 can add roles and approvals.
- Tokens: short-lived access token plus refresh token. The extension uses the
  same login. The builder picks the library (FastAPI's own JWT handling, or
  Supabase Auth).
- **All files are private.** The R2 bucket is never public, and downloads go
  through short-lived signed URLs issued after an auth check.
- CORS allows only the frontend's Cloudflare domain and the extension's ID.
  HTTPS everywhere (Cloudflare and Render/Railway provide it).
- An activity log records who shortlisted, uploaded, analysed and generated
  what.
- Secrets (database URL, storage keys, runner token) live in the hosts'
  environment settings, never in the repo.

### 5.10 Test data

The client will supply past tenders, annexure formats and sample company
documents. **Builder's call:** real company data (PAN, GSTIN, bank details,
certificates) never goes into the repo. Tests use an anonymised fixture set
built from the real material. Real files stay in a private folder outside
git. Public tender documents may be committed as fixtures.

## 6. Decided, as decided

- One company; `company_id` on core records for later.
- A real product, delivered in phases; this is phase 1.
- Several users over a public URL.
- Frontend on Cloudflare, backend on Render or Railway.
- Free tender data only: the GeM list, and CPPP eProcure and Jharkhand via the
  organisation path. No captcha bypass, no paid aggregators.
- Documents via the Chrome extension **and** plain upload.
- Annexures as editable Word files.
- Stack: FastAPI + Next.js + PostgreSQL.
- The client can supply real tenders, annexure formats and company documents.

## 7. Left to the builder

- Library choices within the stack (ORM, migrations, UI kit, auth library,
  queue implementation).
- Render vs Railway.
- Exact schema, API shape, folder layout.
- Exact starter document types and annexure templates, refined from the
  client's material.
- Test strategy: fetcher parsers tested against saved HTML/JSON samples,
  extraction tested against real public tenders kept as fixtures.

## 8. Open, to be answered later by the freelancer

- **Deadline** for phase 1, and whether anything must be cut to meet it.
- **Watch-list contents:** the keywords, categories and organisations the
  company bids on. The system works without them (users fill in Settings), but
  real values are needed to test and tune the fetchers.
- **Archive provider:** whether the company uses Google Workspace, Microsoft
  365, or neither.
- **Logged-in downloads:** whether NIC still shows a captcha on document
  download when the company's bidder account is logged in. This doesn't
  change the design, but may make the extension flow faster.
- **India runner after handover:** crawls (and any later Playwright download
  of GeM bid PDFs) need an Indian IP, and today run on the freelancer's PC as
  a stopgap. Before delivery they move to something the client owns: an
  office PC with an installer and a scheduled task, or an Oracle Cloud Always
  Free VM in Mumbai on the client's account. Likely the client's decision.
