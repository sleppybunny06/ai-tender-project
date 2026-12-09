# Tender Desk

Government tenders for a bid team: GeM, CPPP and Jharkhand are checked twice a day, new tenders are
matched to a watch list, and their documents are read (RapidOCR/Tesseract for scans) so the team sees
EMD, eligibility and annexures at a glance. With an `ANTHROPIC_API_KEY`, Claude reads the documents
with page citations, ranks new tenders by fit, assesses bid/no-bid, and answers questions in an
**Ask AI** chat. See [docs/deploy.md, AI features](docs/deploy.md#ai-features-claude).

A Turborepo monorepo with npm workspaces:

```
apps/
  web/        Next.js 16 web app: landing page, dashboard (Cloudflare Worker via OpenNext)
  api/        FastAPI backend + Postgres (Python, not an npm workspace)
  extension/  Chrome extension that sends portal documents to the app
scripts/
  dev.mjs     one-command local setup and start
docs/         specs, plans, deploy and security guide
```

## Run it locally

You need **Node.js 22+**, **Docker Desktop** and **Python 3.11–3.13**. Then, from the repo root:

```bash
npm run dev
```

That one command sets up whatever is missing and starts everything:

1. installs JS dependencies (first run only)
2. starts Postgres in Docker on port 5433 (starts Docker Desktop on macOS if it isn't running)
3. creates the Python environment in `apps/api/.venv` and installs the backend's packages (again only when `requirements*.txt` change)
4. writes local secrets to `apps/api/.env` and `apps/web/.dev.vars` (generated once, both git-ignored)
5. applies database migrations
6. creates a dev admin account, once
7. runs the API on http://localhost:8000 and the web app on http://localhost:3000, side by side; Ctrl+C stops both

Open http://localhost:3000 and sign in with `DEV_ADMIN_EMAIL` and `DEV_ADMIN_PASSWORD` from
`apps/api/.env`. The first run takes a few minutes for the Python packages; later runs start in seconds.

The database is empty at first. Add a tender with **Add tender**, or crawl the portals from **Crawl
status**, then **Run now**.

### Other commands

```bash
npm test                              # web + extension tests
npm run build                         # production build of the web app
npm run dev:web                       # web app only (expects the API on :8000)
docker compose -f apps/api/docker-compose.dev.yml down   # stop the database
```

Backend tests need the database from `npm run dev` (or `docker compose ... up -d`):

```bash
cd apps/api
TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/tender_test .venv/bin/python -m pytest -q
```

On Windows use `.venv\Scripts\python` and set the variable with `$env:TEST_DATABASE_URL = "..."`.

To start over with a fresh database, delete the `api_tender-pg` Docker volume, then remove the
`DEV_ADMIN_*` lines from `apps/api/.env` so the dev admin is created again.

## Security

The backend limits requests per visitor and failed sign-ins per email and network, caps request
sizes, sets security headers, hides its API docs in production and refuses to start in production
with a weak `JWT_SECRET`. Flood protection at scale comes from Cloudflare in front of the API. Details
and production settings: [docs/deploy.md, Security and abuse protection](docs/deploy.md).

## Deploy

See [docs/deploy.md](docs/deploy.md): the API runs on Render (Docker, root directory `apps/api`) and
the web app on Cloudflare Workers (`npm run deploy` in `apps/web`).
