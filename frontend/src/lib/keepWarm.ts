// Render's free plan puts the backend to sleep after 15 idle minutes, and waking it takes 30-40 seconds, so the
// first person to open the app after a quiet spell waits. The Worker's cron (worker.mjs, wrangler.jsonc) calls
// pingBackend on this schedule to keep it awake in office hours: every 10 minutes, 07:30-20:20 IST, Monday to
// Saturday (Cloudflare cron runs in UTC). That is about 340 hours a month, inside Render's 750 free hours.
export const KEEP_WARM_CRON = "*/10 2-14 * * 1-6";

const TIMEOUT_MS = 60_000; // a backend that is already asleep needs this long to wake

/** Calls the backend's /health and returns a line for the Worker log. Never throws. */
export async function pingBackend(backendUrl: string | undefined, fetchImpl: typeof fetch = fetch): Promise<string> {
  // Same cleaning as backendUrl() in backend.server.ts: Windows tools can add a byte-order mark to the secret.
  const base = backendUrl?.replace(/^﻿/, "").trim().replace(/\/+$/, "");
  if (!base) return "BACKEND_URL is not set";
  try {
    const res = await fetchImpl(`${base}/health`, { signal: AbortSignal.timeout(TIMEOUT_MS) });
    return `backend /health: HTTP ${res.status}`;
  } catch (err) {
    return `backend /health failed: ${err instanceof Error ? err.message : String(err)}`;
  }
}
