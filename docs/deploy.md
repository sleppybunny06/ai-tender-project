# Deployment

Order: database → backend → first admin → portal check → scheduled crawls.

## Database (Supabase, free)

1. Create a Supabase project. Pick the region closest to the backend (Singapore,
   or Mumbai if the backend runs there).
2. Project Settings → Database → Connection string → **Session pooler** (port 5432).
   Don't use the transaction pooler (port 6543): the backend's async driver uses
   prepared statements, which it breaks.
3. Turn it into the backend's `DATABASE_URL` by changing the scheme and adding SSL:
   `postgresql+psycopg://postgres.<ref>:<password>@aws-0-<region>.pooler.supabase.com:5432/postgres?sslmode=require`
4. Optional: set `COMPANY_NAME` on the backend before its first start. The first
   migration stores it as the one company.

A free Supabase project pauses after a week without activity. The twice-daily crawl
keeps it active.

## Deploy the backend

The backend is a Docker image built from `apps/api/Dockerfile`.

### Render

1. New → Web Service → connect the GitHub repo.
2. Root directory: `apps/api`. Runtime: Docker. Region: Singapore (nearest to
   India). Instance: Free.
3. Environment variables:

   | Name | Value |
   | --- | --- |
   | `DATABASE_URL` | Postgres URL, `postgresql+psycopg://...` (see "Database") |
   | `ENVIRONMENT` | `production` (refuses to start with a `JWT_SECRET` under 32 characters; hides `/docs`) |
   | `JWT_SECRET` | long random string, at least 32 characters |
   | `PROXY_TOKEN` | long random string, the same value as on the Worker (see "Security and abuse protection") |
   | `TRUSTED_PROXY_HOPS` | `1` (see "Security and abuse protection") |
   | `CRON_TOKEN` | long random string, also stored as a GitHub secret |
   | `RUNNER_TOKEN` | long random string, given to the local runner |
   | `DIAG_TOKEN` | long random string, used for `/diag/portals` |
   | `PUBLIC_BASE_URL` | the service's own URL, e.g. `https://tender-api.onrender.com` |
   | `CORS_ORIGINS` | JSON list of origins that call the backend from a browser. Include the Chrome extension: `["chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo"]` |

   Generate random strings with
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
4. Health check path: `/health`.

The container runs `alembic upgrade head` on every start (set `RUN_MIGRATIONS=false`
to skip it), because Render's free tier has no pre-deploy command.

## First admin user

Render's free tier has no shell, so create the first admin from your own PC against
the Supabase database:

```powershell
cd apps\api
# DATABASE_URL comes from apps/api/.env (git-ignored), or set $env:DATABASE_URL first.
.\.venv\Scripts\python -m app.cli create-admin --email you@company.com --name "Your Name"
```

It asks for the password twice with hidden typing, so it never lands in your shell history.

That admin then adds the other users through the app (`POST /users`). There is no
public sign-up.

Then load the company's starting keywords (from its category list) into the watch list.
It's safe to run again; it only adds keywords that are missing:

```powershell
.\.venv\Scripts\python -m app.cli seed-keywords
```

With keywords on the watch list, the CPPP and Jharkhand crawls read **every**
organisation's tender list and open only the tenders whose title matches a keyword.
Jharkhand takes about 70 requests and 2–3 minutes per run (measured 2026-11-24, 27
matches). CPPP has about 250 organisations, so allow about 15 minutes. Organisations on
the watch list contribute all their tenders, whatever the keywords say.

## Sign in with Google (Firebase)

Password login always works. On top of it, people an admin has added under Users can sign in with
the Google account that has the same email. Firebase only confirms who the Google account belongs
to; the session is the app's own, so locking a user out or signing everyone out works as before.
A Google account whose email isn't a user is refused ("isn't set up for Tender Desk").

1. **Firebase project.** Firebase console → Add project (or `firebase projects:create`), then add a
   Web app (`firebase apps:create WEB "Tender Desk web"`) and read its config
   (`firebase apps:sdkconfig WEB <app id>`).
2. **Google provider.** Authentication → Sign-in method → Google → Enable, pick the support email,
   Save. Firebase creates the Google OAuth client itself.
3. **Authorized domains.** Authentication → Settings → Authorized domains → add the web app's host
   (`tender-app.tender-desk.workers.dev`). `localhost` is there already.
4. **Backend (Render):** `FIREBASE_PROJECT_ID` = the project id. Empty turns `/auth/google` off (503).
5. **Web app:** the four public values go in `apps/web/.env.production` (git-ignored) before
   `npm run deploy`. They are build-time values, public by design. Without them the button is hidden.

   ```
   NEXT_PUBLIC_FIREBASE_API_KEY=<apiKey>
   NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN=<project id>.firebaseapp.com
   NEXT_PUBLIC_FIREBASE_PROJECT_ID=<project id>
   NEXT_PUBLIC_FIREBASE_APP_ID=<appId>
   ```

**In use (2026-12-12):** Firebase project `tender-desk-7126`, owned by the developer's Google account.

### Railway

New project → Deploy from GitHub repo → set the service root to `apps/api`
(Railway detects the Dockerfile) → add the same environment variables →
region: Southeast Asia.

## Portal reachability

After the first deploy, check whether the portals answer from the host:

```
curl -H "X-Diag-Token: $DIAG_TOKEN" https://<your-service>/diag/portals
```

Each entry has `ok`, `status`, `marker_found` and `error`. Record the result
below. If a portal fails from the host, crawl it with the local runner
instead (see "Local runner").

| Date | Host / region | gem | gem_data | cppp | jharkhand |
| --- | --- | --- | --- | --- | --- |
| 2026-11-24 | Dev PC in India (baseline, Docker) | ✅ | ✅ | ✅ | ✅ |
| 2026-11-26 | Render, Singapore (tender-api) | ❌ connect refused | ❌ | ❌ connect refused | ❌ connect refused |

**Result:** the portals refuse connections from outside India (tested twice). The hosted
backend runs with `CRAWL_MODE_GEM/CPPP/JHARKHAND=runner`; crawls come from the local runner on a
PC in India (below).

## Scheduled crawls (GitHub Actions)

`.github/workflows/crawl.yml` runs at 07:00 and 16:00 IST. It wakes the backend and
calls `POST /jobs/crawl`. In the GitHub repo → Settings → Secrets and variables →
Actions, add:

| Secret | Value |
| --- | --- |
| `API_URL` | backend URL, e.g. `https://tender-api.onrender.com` |
| `CRON_TOKEN` | the backend's `CRON_TOKEN` |

Run it once by hand (Actions → Crawl tenders → Run workflow) to check it works.

While every portal is set to `runner` (see "Portal reachability"), this workflow is optional: the
backend only records "handled by local runner", and the web app's keep-warm cron (see "Deploy the
frontend") already keeps the backend, and with it the database, awake. Without both secrets the
workflow skips with a notice instead of failing. Add them if a portal is ever crawled by the
hosted backend.

## End-to-end check

1. Log in: `POST /auth/login` with the admin's email and password.
2. Add one keyword and one Jharkhand organisation to the watch list, e.g.
   `POST /watchlist {"kind":"keyword","value":"laptop"}` and
   `POST /watchlist {"kind":"nic_org","portal":"jharkhand","value":"BCD EinC"}`.
3. Run the Crawl tenders workflow by hand, then after a few minutes:
   `GET /crawl-runs` shows succeeded runs, and `GET /tenders` returns real tenders.

## Local runner (fallback for portals that refuse the host)

If `/diag/portals` shows a portal failing from Render/Railway, crawl that portal from a
Windows PC in India instead:

1. On the backend, set `CRAWL_MODE_<PORTAL>=runner` for each failing portal
   (`CRAWL_MODE_GEM`, `CRAWL_MODE_CPPP`, `CRAWL_MODE_JHARKHAND`). The hosted crawl then
   skips it and the status screen shows "handled by local runner".
2. On the PC: install Python 3.11+, copy the repo's `apps/api/sources/` folder and
   `apps/api/requirements-runner.txt` into e.g. `C:\TenderRunner\`, then:

   ```powershell
   cd C:\TenderRunner
   python -m venv .venv
   .\.venv\Scripts\pip install -r requirements-runner.txt
   $env:RUNNER_TOKEN = "<the backend's RUNNER_TOKEN>"
   .\.venv\Scripts\python -m sources.runner_cli --api https://<your-backend> --sources cppp jharkhand
   ```

   It prints a line when each portal starts and one when it ends, and exits with code 0 on success,
   1 if any portal failed. Failures are also reported to the backend and appear on the status screen.
   A portal that takes more than 45 minutes (a normal one takes 3–15) is stopped and reported, and the
   other portals still run. If the whole run blocks for 2.5 hours, Python prints where every thread is
   stuck and exits, so the log shows the cause instead of ending at "crawl started".
3. Schedule it with Docker (recommended). With Docker Desktop installed and a full checkout, the
   runner runs in a small container (`apps/api/runner.Dockerfile`, only `sources/` and its three
   libraries) that crawls at 07:00 and 16:00 IST and fetches GeM documents (below). Put the token in
   `private-data/runner.env`, one line `RUNNER_TOKEN=...` (git-ignored), then from `apps/api/`:
   ```powershell
   docker compose -f compose.runner.yml up -d --build      # start; again after pulling new code
   docker compose -f compose.runner.yml logs -f            # watch
   docker compose -f compose.runner.yml run --rm runner python -m sources.schedule --once   # crawl now
   ```
   The container restarts on its own and starts with Docker Desktop, so turn on Docker Desktop's
   "Start Docker Desktop when you sign in". Times and portals are in `compose.runner.yml`
   (`CRAWL_TIMES`, `CRAWL_SOURCES`, `DOCUMENTS_EVERY_MINUTES`). Python on the PC isn't needed.

   **GeM documents.** Every 30 minutes, and right after each crawl, the runner asks the backend
   (`GET /ingest/wanted-documents`) for **shortlisted** GeM tenders that are still open and have no
   tender document, downloads each one's document from GeM and attaches it
   (`POST /ingest/tenders/{id}/documents`). The tender moves to "documents received" and its reading
   starts, as with an upload. Only shortlisted tenders: a crawl finds hundreds of bids, and each
   document takes storage and an AI reading. A reverse auction whose link is a schedules page, not
   a PDF, is skipped and logged. CPPP and Jharkhand documents are behind a captcha, which the app
   never gets past: those stay with the person and the Chrome extension.

   Without Docker, `apps/api/dev/run-crawl.ps1` does the crawl (not the documents): it reads the
   token from `$env:RUNNER_TOKEN` or `private-data/deploy-secrets.txt`, wakes the backend, runs
   all three portals and logs to `private-data/runner-logs/` (kept 30 days). Check it first
   without crawling:
   ```powershell
   powershell -ExecutionPolicy Bypass -File apps\api\dev\run-crawl.ps1 -Check
   ```
   Then register the task, which runs daily at 07:00 and 16:00, wakes the PC when plugged in, and
   catches up after a missed time:
   ```powershell
   $s = "C:\path\to\ai-tender-project\apps\api\dev\run-crawl.ps1"
   $a = New-ScheduledTaskAction -Execute powershell.exe -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$s`""
   $t = @((New-ScheduledTaskTrigger -Daily -At 07:00), (New-ScheduledTaskTrigger -Daily -At 16:00))
   $o = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
   Register-ScheduledTask -TaskName "Tender Desk crawl" -Action $a -Trigger $t -Settings $o
   ```
   It runs only while that Windows user is signed in (no stored password). The PC must be on,
   or able to wake, at those times.

**In use (2026-12-16):** the Docker runner (`tender-runner`) on the developer's PC, against
https://tender-api-9erm.onrender.com. The earlier scheduled task "Tender Desk crawl" is gone.

## File storage (Supabase Storage)

Uploaded documents (tender files and the company library) live in a **private** Supabase
Storage bucket, `tender-files`, on the same Supabase project as the database. Each file is
stored once per company under `blobs/<first two hex chars>/<sha256>`, however many tenders it
is attached to. Nothing is ever deleted: "Remove" only hides a file, the blob and its record stay.

1. **Secret key.** Read the project's server-side secret key (type `secret`, `sb_secret_...`)
   with the Supabase CLI and save it to `private-data/deploy-secrets.txt` as
   `SUPABASE_SECRET_KEY`. Never paste it into chat, logs or the frontend:
   ```powershell
   supabase projects api-keys --remote=<project-ref> --reveal -o json
   ```
2. **Bucket.** Create it once, private, from `apps/api/` (reads the key from the secrets file):
   ```powershell
   .venv\Scripts\python -c "import asyncio; from pathlib import Path; from app.files.store import SupabaseFileStore; s = dict(l.split('=', 1) for l in Path('../../private-data/deploy-secrets.txt').read_text().splitlines() if '=' in l and not l.startswith('#')); asyncio.run(SupabaseFileStore('https://' + s['SUPABASE_PROJECT_REF'].strip() + '.supabase.co', s['SUPABASE_SECRET_KEY'].strip(), 'tender-files').ensure_bucket())"
   ```
   Running it again is harmless (an existing bucket is left as it is).
3. **Backend environment** (Render):

   | Name | Value |
   | --- | --- |
   | `FILE_STORE` | `supabase` (default `local`, for development) |
   | `SUPABASE_URL` | `https://<project-ref>.supabase.co` |
   | `SUPABASE_SECRET_KEY` | the secret key from step 1 |
   | `STORAGE_BUCKET` | `tender-files` |
   | `MAX_UPLOAD_BYTES` | optional, default 26214400 (25 MB per file) |
   | `STORAGE_QUOTA_BYTES` | optional, default 1073741824 (the free tier's 1 GB) |

   Set them in the dashboard, or one at a time through the API
   (`PUT /v1/services/<service-id>/env-vars/<NAME>` with `{"value": "..."}`), which leaves the
   other variables alone. Migration `0002` (the document tables) runs on the next start.

Downloads use signed URLs that expire after 5 minutes and carry `download=<file name>`, so the
browser saves the file under its real name. The storage meter on the Company documents page
warns at 70% and 90% of the quota.

Local development needs nothing: with `FILE_STORE=local` files go to `LOCAL_FILE_DIR`
(default `./data/files`, git-ignored).

**In use (2026-11-27):** bucket `tender-files` on project `qinoukqbssjtvkyxmzxb`; Render
service `tender-api` builds from `main` (auto-deploy on push).

## Reading documents

The backend reads each tender's documents itself: open-source converters and OCR, rules, and,
when `ANTHROPIC_API_KEY` is set, Claude (see [AI features](#ai-features-claude)). Without the key
everything below still works on the rules alone.

- **How it works.** PDFs are read with PyMuPDF; Excel BOQs with openpyxl (`.xlsx`) and xlrd
  (`.xls`); Word with python-docx. Pages without usable text (scans, or Hindi typed in an old
  non-Unicode font such as Kruti Dev, which comes out as junk) go to OCR: **RapidOCR** (PaddleOCR
  models in ONNX, Apache-2.0, ~15 MB, better on tables, stamps and faint scans) and **Tesseract**
  (English and Hindi) for any page RapidOCR is unsure of. Rules then find the values, the required documents, the eligibility criteria and the
  annexures, each with its page and a quote.
- **When.** Reading starts by itself once every document the portal listed has been uploaded (or on
  the first upload when the portal listed none). **Read documents** / **Read again** on the tender
  page starts it by hand. It runs as a `read_tender` job inside the web process; there's nothing
  else to deploy.
- **Tesseract in the image.** The Dockerfile installs `tesseract-ocr`, `tesseract-ocr-eng` and
  `tesseract-ocr-hin` from Debian. To check an image locally:
  ```powershell
  docker build -t tender-api-test backend
  docker run --rm -m 512m --cpus 0.1 -v "${PWD}\apps\api\dev\ocr_smoke.py:/app/dev/ocr_smoke.py:ro" tender-api-test python -m dev.ocr_smoke
  ```
  It prints the languages and the text it read, and exits 1 if anything is missing.
- **Speed on Render free.** Measured in the production image limited like Render free (512 MB,
  a tenth of a CPU): a dense full page of scanned text takes about 40 seconds, and Tesseract peaks
  around 115 MB. A 40-page scan therefore takes about 25 minutes; text PDFs, Excel and Word take
  seconds. The job runner does one job at a time, so a crawl queued meanwhile waits its turn.
  OCR runs one page at a time at the lowest priority (`nice -n 19`, one thread), so the app keeps
  answering while a scan is read; the tender page shows "Reading scanned pages: X of Y".
  At most 60 scanned pages per file are read (`OCR_MAX_PAGES_PER_FILE`).
- **Resuming.** Page text is saved after every page, so a restart or a Render sleep resumes where
  it stopped instead of starting again. The job pings `/health` every 5 minutes while it runs, which
  keeps the free instance awake.
- **Text cache.** Extracted text is stored as gzip JSON in the same bucket, under
  `texts/<first two hex chars>/<sha256>.json.gz`, keyed by the file's hash: a file attached to two
  tenders is read once, and **Read again** costs almost nothing. It is a few percent of the size
  of the documents and is not counted by the storage meter.
- **RapidOCR needs about 1 GB of RAM.** A page peaks around 380 MB in its own child process on top
  of the app, which is too much for Render's 512 MB instances (Free and Starter). The Docker
  image therefore defaults to `OCR_ENGINE=tesseract`; set `OCR_ENGINE=rapid` on a 1 GB+ host. Run from source
  (locally, on the runner PC) the default is `rapid`.
- **Optional settings:**

  | Name | Default | What it does |
  | --- | --- | --- |
  | `OCR_LANGUAGES` | `eng+hin` | Tesseract languages |
  | `OCR_DPI` | `200` | Resolution scanned pages are drawn at |
  | `OCR_MAX_PAGES_PER_FILE` | `60` | Scanned pages read per file |
  | `OCR_TIMEOUT_SECONDS` | `180` | A page taking longer is skipped |
  | `OCR_ENGINE` | `tesseract` in the Docker image, `rapid` from source | `rapid` (RapidOCR, Tesseract fallback; needs 1 GB+) or `tesseract` (512 MB hosts such as Render Free) |
  | `RAPID_OCR_MAX_SIDE` | `1024` | Page images are scaled to this many pixels for RapidOCR; higher reads small print better and uses more memory |
  | `RAPID_OCR_MIN_CONFIDENCE` | `0.75` | Below this, the page is read again by Tesseract |

  Migration `0004` (the reading tables) runs on the next start.

## AI features (Claude)

Set `ANTHROPIC_API_KEY` on the backend (from console.anthropic.com) to switch these on. Without it
the app works as before and the AI buttons are hidden.

- **AI reading.** After OCR, Claude reads all of a tender's documents together and extracts the
  values, eligibility criteria, required documents and annexures, plus a summary and the risks a
  bidder could miss. Every item cites a file and page and quotes the source; an item whose quote
  isn't on that page is marked "check". The rules still run: they fill any value Claude missed and
  are the whole reading if the API call fails. Items show an **AI** badge.
- **Should we bid?** On the tender page, Claude compares the eligibility criteria and required
  documents with the company profile and document library: verdict, fit score, gaps with fixes,
  missing documents, questions for the pre-bid meeting. Saved on the tender.
- **Best match.** New tenders from a crawl are scored 0-100 against the watch list and profile (an
  `ai_rank` job); the tender list can sort by **Best match (AI)**.
- **Ask AI.** A chat panel on every page. It looks things up with tools over the company's own data
  (tender search, tender details, full-text search of the documents, single pages, the profile and
  library, bid assessment) and cites file and page. It knows the tender open on screen.

- **Document search (RAG).** See the next section. Without it the assistant searches one tender's
  documents by exact words only.

Tender text and the profile are sent to Anthropic's API, except the company's **PAN, GSTIN (it contains the PAN)
and bank account numbers**. Every request passes one check before it leaves the server (`app/ai/privacy.py`):
those numbers, from the profile, its directors and what its documents state, are replaced by tokens wherever they
appear (in any spacing: `AAAPL 1234 C`, `5040-6627-371`), including inside tender pages, extracted facts, partly
filled drafts and the assistant's tool results; other PAN- or GSTIN-shaped values and account numbers written after
"A/c No." are redacted too. If anything protected is still there, or the request holds content that can't be
checked (an image or a PDF), nothing is sent and the feature falls back as it does when AI is off. Claude may write a
token where a value belongs; the backend puts the real value back locally, so bid documents still print it. In the
assistant's chat replies a token is shown as it is. The one exception is reading the company's own documents (a PAN
card, a cancelled cheque, a director list: operations `library_reading` and `library_lists`), whose job is to read
these numbers; those documents are sent as they are.

| Name | Default | What it does |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | empty | Turns AI on |
| `AI_MODEL` | `claude-opus-5-5` | Model for every AI feature |
| `AI_EFFORT` | `high` | Reasoning effort for reading and assessment |
| `AI_CHAT_EFFORT` | `medium` | Reasoning effort for chat (lower answers faster) |
| `AI_MAX_DOCUMENT_CHARS` | `600000` | Text sent per reading (~150k tokens); longer tenders are cut and say so |
| `AI_MODEL_OVERRIDES` | `{}` | JSON, model per operation, e.g. `{"rank": "claude-sonnet-5-5"}` (operations: `tender_reading`, `library_reading`, `assess`, `rank`, `form_fill`, `annexure_analysis`, `bid_response`, `chat`) |
| `AI_EFFORT_OVERRIDES` | `{}` | JSON, reasoning effort per operation, e.g. `{"assess": "xhigh"}` |
| `AI_MAX_OUTPUT_TOKENS` | `32000` | Output limit per structured answer (streamed) |
| `AI_TIMEOUT_SECONDS` | `600` | Per-request timeout to the Claude API |
| `AI_MAX_RETRIES` | `3` | SDK retries on 429/5xx/connection errors |
| `AI_MONTHLY_BUDGET_USD` | `0` | Estimated spend limit per company per calendar month; `0` = no limit |
| `AI_PRICES` | `{}` | JSON, USD per million tokens per model, merged over the built-in list prices used for cost estimates |

Usage and estimated cost per operation: `GET /ai/usage?days=30` (admins). See `docs/ai-brain/` for how the AI layer works.

Cost: the model is priced per token ($4 / $20 per million input / output tokens for Opus 5.5).
A typical 30-page tender reading is roughly 25-40k input tokens. Ranking runs at low effort in
batches of 40 tenders. Migration `0005` adds `tenders.ai`.

## Annexure workflow

The main way to fill a tender's forms. Upload an annexure on **Annexures** (or open a tender: its
forms are listed under Bid documents with **Fill this annexure**, and reading a tender starts them by
itself). One `annexure_process` job runs five steps in order, each saved as it finishes so the page
shows progress:

1. **Read**: the file's text (OCR for scans). A file holding several annexures is split, one per annexure.
2. **Identify**: fields, tables, declarations, attachments and signature spots, each with its quote and
   page. Claude finds them; an item whose quote isn't on its page is dropped and counted. Without AI the
   rules find them (`reading_mode = basic`).
3. **Match**: each field to the Company page, the chosen signatory, the tender or the Library (every
   value keeps its source); turnover, director and past-work tables (works picked against the table's
   conditions, and re-checked by the rules); attachments to the best Library document. A person's edits
   always win.
4. **Fill**: the form in the authority's own wording with the values put in by code; anything without a
   source is a highlighted blank. Items the layout left out are added under "Items to complete".
5. **Ready**: the Word and PDF render, each starting with a "Before submitting" box (blanks, documents to
   enclose, where to sign).

**The checker** runs after every step and stores what isn't right, each with what to do: a failed or stuck
step, no text, nothing found, values it couldn't trace, gaps in the company details, missing or expired
attachments, past works without the value or date the conditions need, items lost from the document,
blanks left. While idle, the job runner checks unfinished annexures every 10 minutes and restarts a stuck
one once; `POST /jobs/annexure-checks` (header `X-Cron-Token`) does the same on demand. Opening an
annexure recomputes whether a step is stuck.

Directors and past works live on the Company page. Reading a Company profile, Director details,
Incorporation certificate, Work order or Experience certificate in Company documents offers the ones it
finds there to add. Claude sees the form's text, the item labels and the past works it is choosing between; the
company's PAN, GSTIN and bank account numbers are removed from every request (see "AI features").

Migration `0008` adds the annexure tables and the profile's directors and past works.

## Document search (Cloudflare)

The assistant's main tool searches tender documents by meaning and by exact words together. Each
read document is cut into chunks (a page, or ~1,800-character parts of one, cut at clause breaks
with a little overlap), embedded by Workers AI (`@cf/baai/bge-m3`, multilingual, so Hindi works),
and stored in Cloudflare Vectorize with the chunk text, tender, file and page in its metadata.
Indexing runs as an `ai_index` job after each reading. In chat, Claude splits a question into
sub-questions, searches each (one tender or all of them), searches again or reads the full page
when hits are thin, and cites file and page. Vector hits and keyword hits are merged (reciprocal
rank fusion), so amounts and clause numbers surface as well as paraphrases.

**Setup (once)**, from `apps/web` (wrangler is installed there), signed in with `npx wrangler login`:

```bash
npx wrangler vectorize create tender-chunks --dimensions=1024 --metric=cosine
npx wrangler vectorize create-metadata-index tender-chunks --propertyName=company_id --type=string
npx wrangler vectorize create-metadata-index tender-chunks --propertyName=tender_id --type=string
```

Create the metadata indexes **before** any vectors are stored: vectors stored earlier aren't
filtered by them. Then make an API token (My Profile → API Tokens → Create Custom Token) with
**Account → Vectorize → Edit** and **Account → Workers AI → Read** and **Edit**, and set on the backend:

| Name | Default | What it does |
| --- | --- | --- |
| `CLOUDFLARE_ACCOUNT_ID` | empty | Your account id (dashboard sidebar) |
| `CLOUDFLARE_API_TOKEN` | empty | The token above; with the id, turns search on |
| `VECTORIZE_INDEX` | `tender-chunks` | Index name |
| `EMBEDDING_MODEL` | `@cf/baai/bge-m3` | Must match the index's dimensions |
| `VECTOR_MAX_CHUNKS` | `4500` | Chunk budget, see below |
| `CHUNK_CHARS` / `CHUNK_OVERLAP_CHARS` | `1800` / `200` | Chunk size |

Tenders read before setup: an admin calls `POST /ai/index` (queues every open, read tender).

**Free plan budget.** Vectorize Free stores 5 million dimensions: 4,880 chunks at 1,024 each,
roughly 25-40 tenders of 100 pages. Before indexing a tender, dropped tenders and then closed
ones (longest closed first) are removed from the index to make room. A tender that still doesn't
fit is indexed up to the budget and marked partial; the assistant's exact-word search still covers
all its pages. On Workers Paid ($5/month, 10M dimensions included, then $0.05 per 100M) raise
`VECTOR_MAX_CHUNKS`. Embedding costs about $0.012 per million tokens (a 100-page tender is
roughly 60k tokens) and Workers AI's free daily allowance covers light use.

## Security and abuse protection

The backend enforces, per process and in memory (one free Render instance; counts reset on restart):

- **Rate limit per client:** `RATE_LIMIT_PER_MINUTE` (default 300) overall and
  `AUTH_RATE_LIMIT_PER_MINUTE` (default 20) on `/auth/*`; `/health` is exempt. Over the limit:
  429 `{"detail": ...}` with `Retry-After`. Failed logins are also limited per email (5/min) and per IP (20/min).
- **Body size:** `MAX_BODY_BYTES` (default 1048576, 1 MB) per request; multipart uploads get
  `MAX_UPLOAD_BYTES` plus 1 MB. Larger bodies get 413, before reading when `Content-Length` says so.
- **Headers:** `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`
  on `/auth/*`, HSTS over https. `/docs`, `/redoc` and `/openapi.json` are off unless
  `ENVIRONMENT=development` (the default) or `ENABLE_DOCS=true`.
- **Startup check:** with `ENVIRONMENT=production` the app won't start if `JWT_SECRET` is shorter than 32 characters.

**Which IP counts as the client.** The web app's Worker sends the visitor's IP in `X-Client-IP`
with `X-Proxy-Token`; the backend trusts it only if the token matches `PROXY_TOKEN`. Set the same
random `PROXY_TOKEN` on Render and as a Worker secret. Without it, every web visitor shares the
Worker's limits. Other callers (the Chrome extension, the GitHub cron) are identified by
`X-Forwarded-For`: with `TRUSTED_PROXY_HOPS=N` the backend takes the Nth entry from the right, the one
Render's proxy appended (entries further left are whatever the client sent, so never trust those).
With `0` (the default, for local dev) it uses the socket address, which uvicorn's `--proxy-headers`
sets from the spoofable leftmost entry, so set `TRUSTED_PROXY_HOPS` on Render. `1` assumes Render
adds one entry; if rate-limit keys look like Render/Cloudflare addresses rather than visitors, adjust it.

**The honest limit.** None of this stops a volumetric DDoS: a flood still reaches and saturates one
free instance before the app can refuse it. For that, put Cloudflare in front of the backend: serve it
from a domain on Cloudflare with proxied DNS (orange cloud) and add a WAF rate-limiting rule, so
floods are dropped at Cloudflare's edge.

## Third-party licences

| Component | Licence | Notes |
| --- | --- | --- |
| PyMuPDF (MuPDF) | AGPL-3.0 | Used by the backend to read PDFs. The AGPL asks that users of a network service can get its source; the client receives the full source of this app, which satisfies it. A commercial MuPDF licence is the alternative if the source is ever not to be shared. |
| Tesseract OCR and its English/Hindi data | Apache-2.0 | Installed in the backend image from Debian. |
| RapidOCR (rapidocr-onnxruntime) and its PaddleOCR models | Apache-2.0 | Scanned pages; models ship in the wheel. |
| ONNX Runtime | MIT | Runs the RapidOCR models. |
| OpenCV (headless) | Apache-2.0 | Image handling for RapidOCR. |
| Anthropic Python SDK | MIT | Claude API client (AI features). |
| BGE-M3 (via Cloudflare Workers AI) | MIT | Embeddings for document search. |
| openpyxl | MIT | Excel `.xlsx` |
| xlrd | BSD | Excel `.xls` |
| python-docx | MIT | Word `.docx` |
| Playwright (local runner only) | Apache-2.0 | |

## Deploy the frontend (Cloudflare)

The web app in `apps/web/` runs as a Cloudflare Worker. Cloudflare's free plan allows
commercial use.

1. Create a Cloudflare account. In PowerShell, from `apps/web/`:
   ```powershell
   npm install
   npx wrangler login
   ```
2. Deploy:
   ```powershell
   npm run deploy
   ```
   The first deploy on a new Cloudflare account asks for a `workers.dev` subdomain (once per
   account). Wrangler then prints the Worker URL (`https://tender-app.<subdomain>.workers.dev`).
   A new subdomain can take a few minutes before it serves. Add a custom domain in the
   Cloudflare dashboard if you want one.
3. Point it at the backend. This value is server-side only and never reaches the browser.
   Put it in a small JSON file, e.g. `secrets.json` containing
   `{ "BACKEND_URL": "https://tender-api-xxxx.onrender.com", "PROXY_TOKEN": "<same as on Render>" }`, then:
   ```powershell
   npx wrangler secret bulk secrets.json
   ```
   Don't pipe the value into `wrangler secret put` from Windows PowerShell 5.1: it adds an
   invisible byte-order mark that breaks the URL. The app now strips one, but the file is cleaner.

**Live (2026-11-27):** https://tender-app.tender-desk.workers.dev → backend
https://tender-api-9erm.onrender.com.
4. **CORS:** not needed for the web app. The browser only talks to the Worker, and the
   Worker calls the backend server-to-server. The Chrome extension does call the backend
   directly, so its origin `chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo` must be in the
   backend's `CORS_ORIGINS` (see "Chrome extension" below).
5. **Keeping the backend awake:** Render's free plan puts the backend to sleep after 15 idle
   minutes, and the first visit after that waits 30–40 seconds. The Worker's entry point,
   `apps/web/worker.mjs`, wraps OpenNext's Worker and adds a cron handler that calls the backend's
   `/health` every 10 minutes from 07:30 to 20:20 IST, Monday to Saturday (`triggers` in
   `wrangler.jsonc`; schedule explained in `src/lib/keepWarm.ts`). That is about 340 hours a month,
   inside Render's 750 free hours. Each ping is logged as `[keep-warm]` in the Worker's logs
   (Cloudflare dashboard → Workers → `tender-app` → Logs). Cloudflare's free plan includes cron
   triggers. To check it locally: `npx wrangler dev --test-scheduled`, then open
   `/__scheduled?cron=*/10+2-14+*+*+1-6`.

### Automatic deploys from GitHub (optional)

Cloudflare dashboard → Workers & Pages → `tender-app` → Settings → Builds → connect the
GitHub repo:

- Root directory: `frontend`
- Build command: `npx opennextjs-cloudflare build`
- Deploy command: `npx opennextjs-cloudflare deploy`
- Add `BACKEND_URL` as a build variable or secret.

### Check it

Open the Worker URL. You should be redirected to `/login`. Sign in with the admin created in
"First admin user". The Tenders, Watch list, Crawl status and (for admins) Users pages should
all load. If the backend is asleep, the first page may show "The server is waking up or
unreachable" for up to a minute; press Retry.

## Chrome extension ("Send to Tender App")

The extension sends portal downloads to the tender a user is collecting for. Full install and
use instructions for staff are in [`apps/extension/README.md`](../apps/extension/README.md).

1. **Backend:** add `chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo` to `CORS_ORIGINS` on
   Render (keep anything already in the list), then redeploy. The ID is fixed by the `key` in
   `apps/extension/manifest.json`, so it is the same on every computer.
2. **Database:** migration `0003` adds the active-tender columns. It runs with the other
   migrations when the backend starts (see "Deploy the backend").
3. **Build the zip:** `apps/extension/src/config.js` pre-fills the server address
   (`DEFAULT_BACKEND_URL`). Check it is the live backend, then in `apps/extension/`:

   ```powershell
   Compress-Archive -Path manifest.json, src, popup, icons -DestinationPath send-to-tender-app.zip -Force
   ```

4. **Share** the zip with the team. Each person loads it unpacked once and turns on "Allow
   access to file URLs" (see the extension README).
5. **Check it:** open a shortlisted tender, click **Get documents**, download a document from the
   portal, and confirm the popup lists it as sent.
