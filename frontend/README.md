# Tender Desk: web app

Next.js 16 app, deployed to Cloudflare Workers with OpenNext. The browser never holds backend
tokens: `src/app/api/auth/*` keeps them in httpOnly cookies, and `src/app/api/backend/[...path]`
forwards every API call to the FastAPI backend (see `src/lib/backend.server.ts`).

Run npm from **PowerShell** on Windows.

## Run locally

1. Start the backend (see `../docs/deploy.md`). On Windows:
   `cd ../backend; .\.venv\Scripts\python dev\serve.py`
2. `Copy-Item .dev.vars.example .dev.vars` (it points at `http://localhost:8000`).
3. `npm install`, then either:
   - `npm run dev` for the Next.js dev server on http://localhost:3000, or
   - `npm run preview` to build for Cloudflare and serve the real Worker on http://localhost:8787.

## Test

- `npm test` runs Vitest with React Testing Library and MSW (mocked backend).
- `npm run build` runs the type check and production build.

## Deploy

`npm run deploy` (OpenNext build, then `wrangler deploy`). First-time setup is in
`../docs/deploy.md` under "Deploy the frontend (Cloudflare)".
