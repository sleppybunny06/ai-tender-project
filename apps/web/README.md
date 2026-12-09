# Tender Desk: web app

Next.js 16 app, deployed to Cloudflare Workers with OpenNext. The browser never holds backend
tokens: `src/app/api/auth/*` keeps them in httpOnly cookies, and `src/app/api/backend/[...path]`
forwards every API call to the FastAPI backend (see `src/lib/backend.server.ts`).

## Run locally

From the repo root, `npm run dev` sets up and starts the database, API and this app together (see the
root README). To run this app alone against an API already on http://localhost:8000:
`npm run dev:web` from the root, or `npm run dev` here (needs `.dev.vars`, see `.dev.vars.example`).
`npm run preview` builds for Cloudflare and serves the real Worker on http://localhost:8787.

## Test

- `npm test` runs Vitest with React Testing Library and MSW (mocked backend).
- `npm run build` runs the type check and production build.

## Deploy

`npm run deploy` (OpenNext build, then `wrangler deploy`). First-time setup is in
`../docs/deploy.md` under "Deploy the frontend (Cloudflare)".
