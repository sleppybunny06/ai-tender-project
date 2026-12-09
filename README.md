# ai-tender-project

Monorepo managed with [Turborepo](https://turborepo.com) and npm workspaces.

```
apps/
  web/        Next.js web app (Cloudflare Worker via OpenNext)
  api/        FastAPI backend (Python, not an npm workspace)
  extension/  Chrome extension
docs/         specs, plans, deploy guide
```

From the repo root:

```bash
npm install        # installs every JS workspace
npm run dev        # next dev for apps/web
npm test           # tests for web + extension
npm run build      # production build of apps/web
```

Run one app: `npx turbo run dev --filter=web`. The backend has its own setup: see `apps/api` and `docs/deploy.md`.
