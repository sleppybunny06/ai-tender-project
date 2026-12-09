import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { SECURITY_HEADERS } from "./securityHeaders";

const header = (key: string) => SECURITY_HEADERS.find((h) => h.key === key)?.value;
const frontend = (file: string) => readFileSync(path.resolve(__dirname, "../..", file), "utf8");

describe("security headers", () => {
  it("forbid framing, so no other site can overlay the app and trick a signed-in user into clicking", () => {
    expect(header("X-Frame-Options")).toBe("DENY");
    expect(header("Content-Security-Policy")).toBe("frame-ancestors 'none'");
  });

  it("stop type sniffing, keep the address of a page to ourselves, and switch off unused browser features", () => {
    expect(header("X-Content-Type-Options")).toBe("nosniff");
    expect(header("Referrer-Policy")).toBe("same-origin");
    expect(header("Permissions-Policy")).toBe("camera=(), microphone=(), geolocation=(), payment=()");
    expect(header("Strict-Transport-Security")).toBe("max-age=31536000");
  });

  it("are applied to every page, with Next's x-powered-by banner turned off", () => {
    const config = frontend("next.config.ts");
    expect(config).toContain("poweredByHeader: false");
    expect(config).toMatch(/source: "\/:path\*", headers: SECURITY_HEADERS/);
  });
});

describe("static asset caching (public/_headers, read by Cloudflare Workers static assets)", () => {
  it("caches Next's content-hashed files for a year", () => {
    const rules = frontend("public/_headers");
    expect(rules).toMatch(/^\/_next\/static\/\*\n {2}Cache-Control: public, max-age=31536000, immutable$/m);
  });
});
