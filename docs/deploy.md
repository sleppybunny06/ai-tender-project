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
