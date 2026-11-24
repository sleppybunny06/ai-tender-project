# Deployment

## Deploy the backend

The backend is a Docker image built from `backend/Dockerfile`.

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
   | `CORS_ORIGINS` | JSON list of allowed frontend origins, e.g. `["https://tender.example.com"]` |

   Generate random strings with
   `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
4. Health check path: `/health`.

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

| | Render / Railway (Singapore) — to fill in after first deploy | | | | |

## Local runner (fallback for portals that refuse the host)

If `/diag/portals` shows a portal failing from Render/Railway, crawl that portal from a
Windows PC in India instead:

1. On the backend, set `CRAWL_MODE_<PORTAL>=runner` for each failing portal
   (`CRAWL_MODE_GEM`, `CRAWL_MODE_CPPP`, `CRAWL_MODE_JHARKHAND`). The hosted crawl then
   skips it and the status screen shows "handled by local runner".
2. On the PC: install Python 3.11+, copy the repo's `backend/sources/` folder and
   `backend/requirements-runner.txt` into e.g. `C:\TenderRunner\`, then:

   ```powershell
   cd C:\TenderRunner
   python -m venv .venv
   .\.venv\Scripts\pip install -r requirements-runner.txt
   $env:RUNNER_TOKEN = "<the backend's RUNNER_TOKEN>"
   .\.venv\Scripts\python -m sources.runner_cli --api https://<your-backend> --sources cppp jharkhand
   ```

   It prints one line per portal and exits with code 0 on success, 1 if any portal failed.
   Failures are also reported to the backend and appear on the status screen.
3. Schedule it with Task Scheduler at 07:00 and 16:00: action
   `C:\TenderRunner\.venv\Scripts\python.exe`, arguments
   `-m sources.runner_cli --api https://<your-backend> --sources cppp jharkhand`, start in
   `C:\TenderRunner`, and set `RUNNER_TOKEN` as a user environment variable.
