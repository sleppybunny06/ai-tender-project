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
2. Root directory: `backend`. Runtime: Docker. Region: Singapore (nearest to
   India). Instance: Free.
3. Environment variables:

   | Name | Value |
   | --- | --- |
   | `DATABASE_URL` | Postgres URL, `postgresql+psycopg://...` (see "Database") |
   | `JWT_SECRET` | long random string |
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
cd backend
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

### Railway

New project → Deploy from GitHub repo → set the service root to `backend`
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
3. Schedule it. With a full checkout, `apps/api/dev/run-crawl.ps1` does everything: it reads the
   token from `$env:RUNNER_TOKEN` or `private-data/deploy-secrets.txt`, wakes the backend, runs
   all three portals and logs to `private-data/runner-logs/` (kept 30 days). Check it first
   without crawling:
   ```powershell
   powershell -ExecutionPolicy Bypass -File backend\dev\run-crawl.ps1 -Check
   ```
   Then register the task, which runs daily at 07:00 and 16:00, wakes the PC when plugged in, and
   catches up after a missed time:
   ```powershell
   $s = "C:\path\to\ai-tender-project\backend\dev\run-crawl.ps1"
   $a = New-ScheduledTaskAction -Execute powershell.exe -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$s`""
   $t = @((New-ScheduledTaskTrigger -Daily -At 07:00), (New-ScheduledTaskTrigger -Daily -At 16:00))
   $o = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
   Register-ScheduledTask -TaskName "Tender Desk crawl" -Action $a -Trigger $t -Settings $o
   ```
   It runs only while that Windows user is signed in (no stored password). The PC must be on,
   or able to wake, at those times.

**In use (2026-11-27):** task "Tender Desk crawl" on the developer's PC, against
https://tender-api-9erm.onrender.com.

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

The backend reads each tender's documents itself, with open-source tools only. There is no AI
model, no API key and nothing to run on anyone's PC.

- **How it works.** PDFs are read with PyMuPDF; Excel BOQs with openpyxl (`.xlsx`) and xlrd
  (`.xls`); Word with python-docx. Pages without usable text (scans, or Hindi typed in an old
  non-Unicode font such as Kruti Dev, which comes out as junk) go to **Tesseract** OCR, English and
  Hindi. Rules then find the values, the required documents, the eligibility criteria and the
  annexures, each with its page and a quote.
- **When.** Reading starts by itself once every document the portal listed has been uploaded (or on
  the first upload when the portal listed none). **Read documents** / **Read again** on the tender
  page starts it by hand. It runs as a `read_tender` job inside the web process; there's nothing
  else to deploy.
- **Tesseract in the image.** The Dockerfile installs `tesseract-ocr`, `tesseract-ocr-eng` and
  `tesseract-ocr-hin` from Debian. To check an image locally:
  ```powershell
  docker build -t tender-api-test backend
  docker run --rm -m 512m --cpus 0.1 -v "${PWD}\backend\dev\ocr_smoke.py:/app/dev/ocr_smoke.py:ro" tender-api-test python -m dev.ocr_smoke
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
- **Optional settings** (defaults are right for Render free):

  | Name | Default | What it does |
  | --- | --- | --- |
  | `OCR_LANGUAGES` | `eng+hin` | Tesseract languages |
  | `OCR_DPI` | `200` | Resolution scanned pages are drawn at |
  | `OCR_MAX_PAGES_PER_FILE` | `60` | Scanned pages read per file |
  | `OCR_TIMEOUT_SECONDS` | `180` | A page taking longer is skipped |

  Migration `0004` (the reading tables) runs on the next start.

## Third-party licences

| Component | Licence | Notes |
| --- | --- | --- |
| PyMuPDF (MuPDF) | AGPL-3.0 | Used by the backend to read PDFs. The AGPL asks that users of a network service can get its source; the client receives the full source of this app, which satisfies it. A commercial MuPDF licence is the alternative if the source is ever not to be shared. |
| Tesseract OCR and its English/Hindi data | Apache-2.0 | Installed in the backend image from Debian. |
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
   `{ "BACKEND_URL": "https://tender-api-xxxx.onrender.com" }`, then:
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
