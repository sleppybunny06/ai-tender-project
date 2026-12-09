import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";
import { KEEP_WARM_CRON, pingBackend } from "./keepWarm";

describe("pingBackend", () => {
  it("calls the backend's /health, tolerating a byte-order mark and a trailing slash", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response('{"status":"ok"}'));
    expect(await pingBackend("﻿ https://api.example.test/ ", fetchImpl)).toBe("backend /health: HTTP 200");
    expect(fetchImpl).toHaveBeenCalledWith("https://api.example.test/health", expect.objectContaining({ signal: expect.any(AbortSignal) }));
  });

  it("reports a failure instead of throwing, so the cron run still logs something useful", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(new TypeError("fetch failed"));
    expect(await pingBackend("https://api.example.test", fetchImpl)).toBe("backend /health failed: fetch failed");
  });

  it("says when BACKEND_URL is missing", async () => {
    const fetchImpl = vi.fn<typeof fetch>();
    expect(await pingBackend(undefined, fetchImpl)).toBe("BACKEND_URL is not set");
    expect(await pingBackend("  ", fetchImpl)).toBe("BACKEND_URL is not set");
    expect(fetchImpl).not.toHaveBeenCalled();
  });
});

describe("keep-warm schedule", () => {
  it("is the cron the Worker is deployed with", () => {
    const wrangler = readFileSync(path.resolve(__dirname, "../../wrangler.jsonc"), "utf8");
    expect(wrangler).toContain(`"crons": ["${KEEP_WARM_CRON}"]`);
    expect(wrangler).toMatch(/"main":\s*"worker\.mjs"/);
  });

  it("pings more often than Render's 15-minute idle limit", () => {
    const [minutes] = KEEP_WARM_CRON.split(" ");
    expect(minutes).toMatch(/^\*\/\d+$/);
    expect(Number(minutes.slice(2))).toBeLessThan(15);
  });
});
