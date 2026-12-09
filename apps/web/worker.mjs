// Cloudflare entry point (wrangler.jsonc "main"): OpenNext's generated Worker, plus a cron handler that keeps the
// backend awake (see src/lib/keepWarm.ts). `.open-next/worker.js` only exists after `opennextjs-cloudflare build`;
// this file is plain JavaScript so the TypeScript check never needs it.
import nextWorker from "./.open-next/worker.js";
import { pingBackend } from "./src/lib/keepWarm.ts";

export { BucketCachePurge, DOQueueHandler, DOShardedTagCache } from "./.open-next/worker.js";

const worker = {
  fetch: nextWorker.fetch,
  async scheduled(controller, env, ctx) {
    ctx.waitUntil(pingBackend(env.BACKEND_URL).then((result) => console.log(`[keep-warm] ${controller.cron}: ${result}`)));
  },
};

export default worker;
