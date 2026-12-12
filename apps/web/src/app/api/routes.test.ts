// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { POST as googleLogin } from "./auth/google/route";
import { POST as login } from "./auth/login/route";
import { POST as logout } from "./auth/logout/route";
import { DELETE, GET, PATCH, POST } from "./backend/[...path]/route";
import { UNREACHABLE, backendUrl } from "@/lib/backend.server";

const BACKEND = "https://api.example.test";
const CSRF = { "x-requested-with": "tender-app" };

type Call = { url: string; init: RequestInit };
let calls: Call[];
let replies: Array<Response | Error>;

function json(status: number, body: unknown, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } });
}

function req(path: string, init: { method?: string; headers?: Record<string, string>; body?: string; cookies?: Record<string, string> } = {}) {
  const headers = new Headers(init.headers);
  if (init.cookies) headers.set("cookie", Object.entries(init.cookies).map(([k, v]) => `${k}=${v}`).join("; "));
  return new NextRequest(`http://app.test${path}`, { method: init.method ?? "GET", headers, body: init.body });
}

const ctx = (...path: string[]) => ({ params: Promise.resolve({ path }) });

function setCookies(res: Response): string[] {
  return res.headers.getSetCookie();
}

beforeEach(() => {
  process.env.BACKEND_URL = BACKEND;
  calls = [];
  replies = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string | URL, init: RequestInit = {}) => {
      calls.push({ url: String(url), init });
      const next = replies.shift();
      if (!next) throw new Error("unexpected fetch " + url);
      if (next instanceof Error) throw next;
      return next;
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env.PROXY_TOKEN;
});

describe("backendUrl", () => {
  it("joins the base URL and path", () => {
    expect(backendUrl("tenders?q=1")).toBe(`${BACKEND}/tenders?q=1`);
    process.env.BACKEND_URL = `${BACKEND}/`;
    expect(backendUrl("/auth/me")).toBe(`${BACKEND}/auth/me`);
  });
  it("ignores a byte-order mark or stray whitespace around BACKEND_URL", () => {
    // Seen live: Windows PowerShell 5.1 piped the secret with a leading U+FEFF, breaking every request.
    process.env.BACKEND_URL = `﻿ ${BACKEND}/ \n`;
    expect(backendUrl("auth/login")).toBe(`${BACKEND}/auth/login`);
  });

  it("throws when BACKEND_URL is unset", () => {
    delete process.env.BACKEND_URL;
    expect(() => backendUrl("x")).toThrow();
  });
});

describe("login", () => {
  it("login_sets_httponly_cookies", async () => {
    replies.push(json(200, { access_token: "A1", refresh_token: "R1", token_type: "bearer" }));
    const res = await login(req("/api/auth/login", { method: "POST", headers: CSRF, body: JSON.stringify({ email: "a@b.c", password: "pw" }) }));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
    expect(calls[0].url).toBe(`${BACKEND}/auth/login`);
    const cookies = setCookies(res);
    const access = cookies.find((c) => c.startsWith("ta_access=A1"));
    const refresh = cookies.find((c) => c.startsWith("ta_refresh=R1"));
    for (const c of [access, refresh]) {
      expect(c).toBeDefined();
      expect(c).toMatch(/HttpOnly/i);
      expect(c).toMatch(/SameSite=lax/i);
      expect(c).toMatch(/Path=\//);
    }
    expect(access).toMatch(/Max-Age=900/);
    expect(refresh).toMatch(/Max-Age=604800/);
  });

  it("login_passes_401_detail", async () => {
    replies.push(json(401, { detail: "incorrect email or password" }));
    const res = await login(req("/api/auth/login", { method: "POST", headers: CSRF, body: "{}" }));
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ detail: "incorrect email or password" });
    expect(setCookies(res)).toEqual([]);
  });

  it("login_passes_429_and_retry_after", async () => {
    replies.push(json(429, { detail: "too many login attempts" }, { "retry-after": "42" }));
    const res = await login(req("/api/auth/login", { method: "POST", headers: CSRF, body: "{}" }));
    expect(res.status).toBe(429);
    expect(res.headers.get("retry-after")).toBe("42");
  });

  it("login_backend_down_returns_502", async () => {
    replies.push(new TypeError("fetch failed"));
    const res = await login(req("/api/auth/login", { method: "POST", headers: CSRF, body: "{}" }));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ detail: UNREACHABLE });
  });

  it("login sends the visitor's IP with the proxy token so the backend rate-limits per person, not per Worker", async () => {
    process.env.PROXY_TOKEN = "p-secret";
    replies.push(json(200, { access_token: "A1", refresh_token: "R1", token_type: "bearer" }));
    await login(req("/api/auth/login", { method: "POST", headers: { ...CSRF, "cf-connecting-ip": "203.0.113.7" }, body: "{}" }));
    let sent = new Headers(calls[0].init.headers);
    expect(sent.get("x-client-ip")).toBe("203.0.113.7");
    expect(sent.get("x-proxy-token")).toBe("p-secret");
    replies.push(json(200, { access_token: "A1", refresh_token: "R1", token_type: "bearer" }));
    await login(req("/api/auth/login", { method: "POST", headers: { ...CSRF, "x-forwarded-for": "198.51.100.9, 10.0.0.1" }, body: "{}" }));
    expect(new Headers(calls[1].init.headers).get("x-client-ip")).toBe("198.51.100.9");

    delete process.env.PROXY_TOKEN; // without the token the backend wouldn't trust the IP, so neither is sent
    replies.push(json(200, { access_token: "A1", refresh_token: "R1", token_type: "bearer" }));
    await login(req("/api/auth/login", { method: "POST", headers: { ...CSRF, "cf-connecting-ip": "203.0.113.7" }, body: "{}" }));
    sent = new Headers(calls[2].init.headers);
    expect(sent.get("x-client-ip")).toBeNull();
    expect(sent.get("x-proxy-token")).toBeNull();
  });

  it("logs why the backend was unreachable (for Cloudflare logs), without tokens", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    replies.push(new TypeError("fetch failed: connect ECONNREFUSED"));
    await login(req("/api/auth/login", { method: "POST", headers: CSRF, body: JSON.stringify({ email: "a@b.c", password: "secret-pw" }) }));
    expect(spy).toHaveBeenCalled();
    const logged = spy.mock.calls.flat().join(" ");
    expect(logged).toContain("ECONNREFUSED");
    expect(logged).not.toContain("secret-pw");
    spy.mockClear();
    delete process.env.BACKEND_URL;
    await GET(req("/api/backend/tenders", { cookies: { ta_access: "A1" } }), ctx("tenders"));
    expect(spy.mock.calls.flat().join(" ")).toContain("BACKEND_URL");
  });

  it("login_requires_csrf_header", async () => {
    const res = await login(req("/api/auth/login", { method: "POST", body: "{}" }));
    expect(res.status).toBe(403);
    expect(calls).toEqual([]);
  });
});

describe("google login", () => {
  const body = JSON.stringify({ id_token: "t" });

  it("google login forwards the token and sets cookies", async () => {
    replies.push(json(200, { access_token: "A1", refresh_token: "R1", token_type: "bearer" }));
    const res = await googleLogin(req("/api/auth/google", { method: "POST", headers: CSRF, body }));
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
    expect(calls[0].url).toBe(`${BACKEND}/auth/google`);
    expect(calls[0].init.body).toBe(body);
    const cookies = setCookies(res);
    expect(cookies.find((c) => c.startsWith("ta_access=A1"))).toMatch(/HttpOnly/i);
    expect(cookies.find((c) => c.startsWith("ta_refresh=R1"))).toMatch(/HttpOnly/i);
  });

  it("google login relays 403 not_invited", async () => {
    replies.push(json(403, { detail: "not_invited" }));
    const res = await googleLogin(req("/api/auth/google", { method: "POST", headers: CSRF, body }));
    expect(res.status).toBe(403);
    expect(await res.json()).toEqual({ detail: "not_invited" });
    expect(setCookies(res)).toEqual([]);
  });

  it("google login needs the CSRF header", async () => {
    const res = await googleLogin(req("/api/auth/google", { method: "POST", body }));
    expect(res.status).toBe(403);
    expect(calls).toEqual([]);
  });

  it("the proxy refuses auth/google", async () => {
    const res = await POST(req("/api/backend/auth/google", { method: "POST", headers: CSRF, body, cookies: { ta_access: "A" } }), ctx("auth", "google"));
    expect(res.status).toBe(404);
    expect(calls).toEqual([]);
  });
});

describe("logout", () => {
  it("logout_clears_cookies", async () => {
    const res = await logout(req("/api/auth/logout", { method: "POST", headers: CSRF, cookies: { ta_access: "A1", ta_refresh: "R1" } }));
    expect(res.status).toBe(200);
    const cookies = setCookies(res);
    expect(cookies.find((c) => c.startsWith("ta_access="))).toMatch(/Max-Age=0/);
    expect(cookies.find((c) => c.startsWith("ta_refresh="))).toMatch(/Max-Age=0/);
  });
});

describe("proxy", () => {
  const session = { ta_access: "A1", ta_refresh: "R1" };

  it("proxy_rejects_mutation_without_csrf_header", async () => {
    const res = await POST(req("/api/backend/watchlist", { method: "POST", body: "{}", cookies: session }), ctx("watchlist"));
    expect(res.status).toBe(403);
    expect(calls).toEqual([]);
  });

  it("proxy_blocks_internal_paths", async () => {
    for (const first of ["ingest", "jobs", "diag"]) {
      const res = await GET(req(`/api/backend/${first}/x`, { cookies: session }), ctx(first, "x"));
      expect(res.status).toBe(404);
    }
    expect(calls).toEqual([]);
  });

  it("proxy_requires_session", async () => {
    const res = await GET(req("/api/backend/tenders"), ctx("tenders"));
    expect(res.status).toBe(401);
    expect(calls).toEqual([]);
  });

  it("proxy_forwards_query_body_and_bearer", async () => {
    replies.push(json(200, { items: [] }));
    const res = await GET(
      req("/api/backend/tenders?portal=gem&q=laptop", { cookies: session, headers: { "x-runner-token": "evil", accept: "application/json" } }),
      ctx("tenders"),
    );
    expect(res.status).toBe(200);
    expect(calls[0].url).toBe(`${BACKEND}/tenders?portal=gem&q=laptop`);
    const sent = new Headers(calls[0].init.headers);
    expect(sent.get("authorization")).toBe("Bearer A1");
    expect(sent.get("x-runner-token")).toBeNull();
    expect(sent.get("accept")).toBe("application/json");
    expect(sent.get("x-client-ip")).toBeNull(); // no PROXY_TOKEN configured

    replies.push(json(201, { id: "1" }));
    const body = JSON.stringify({ kind: "keyword", value: "laptop" });
    const created = await POST(
      req("/api/backend/watchlist", { method: "POST", body, cookies: session, headers: { ...CSRF, "content-type": "application/json" } }),
      ctx("watchlist"),
    );
    expect(created.status).toBe(201);
    expect(calls[1].init.method).toBe("POST");
    expect(new TextDecoder().decode(calls[1].init.body as ArrayBuffer)).toBe(body);
    expect(new Headers(calls[1].init.headers).get("content-type")).toBe("application/json");
  });

  it("proxy streams the assistant's server-sent events as they arrive", async () => {
    let push!: (text: string) => void;
    let close!: () => void;
    const body = new ReadableStream<Uint8Array>({
      start(c) {
        push = (text) => c.enqueue(new TextEncoder().encode(text));
        close = () => c.close();
      },
    });
    replies.push(new Response(body, { status: 200, headers: { "content-type": "text/event-stream" } }));
    const res = await POST(
      req("/api/backend/ai/chat", { method: "POST", body: "{}", cookies: session, headers: { ...CSRF, "content-type": "application/json" } }),
      ctx("ai", "chat"),
    );
    expect(res.headers.get("content-type")).toBe("text/event-stream");
    const reader = res.body!.getReader();
    push('data: {"type":"text","text":"Hi"}\n\n'); // readable before the backend finishes
    expect(new TextDecoder().decode((await reader.read()).value)).toContain('"Hi"');
    close();
    expect((await reader.read()).done).toBe(true);
  });

  it("proxy passes the visitor's IP and proxy token on calls and refreshes", async () => {
    process.env.PROXY_TOKEN = "p-secret";
    replies.push(json(401, { detail: "invalid token" }));
    replies.push(json(200, { access_token: "A2", refresh_token: "R2", token_type: "bearer" }));
    replies.push(json(200, { items: [] }));
    await GET(req("/api/backend/tenders", { cookies: session, headers: { "cf-connecting-ip": "203.0.113.7" } }), ctx("tenders"));
    expect(calls.map((c) => c.url)).toEqual([`${BACKEND}/tenders`, `${BACKEND}/auth/refresh`, `${BACKEND}/tenders`]);
    for (const call of calls) {
      const sent = new Headers(call.init.headers);
      expect(sent.get("x-client-ip")).toBe("203.0.113.7");
      expect(sent.get("x-proxy-token")).toBe("p-secret");
    }
  });

  it("proxy_refreshes_once_on_401", async () => {
    replies.push(json(401, { detail: "invalid token" }));
    replies.push(json(200, { access_token: "A2", refresh_token: "R2", token_type: "bearer" }));
    replies.push(json(200, { ok: 1 }));
    const res = await GET(req("/api/backend/auth/me", { cookies: session }), ctx("auth", "me"));
    expect(res.status).toBe(200);
    expect(calls).toHaveLength(3);
    expect(calls[1].url).toBe(`${BACKEND}/auth/refresh`);
    expect(JSON.parse(calls[1].init.body as string)).toEqual({ refresh_token: "R1" });
    expect(new Headers(calls[2].init.headers).get("authorization")).toBe("Bearer A2");
    expect(setCookies(res).some((c) => c.startsWith("ta_access=A2"))).toBe(true);
  });

  it("proxy_refreshes_when_only_refresh_cookie_left", async () => {
    replies.push(json(200, { access_token: "A2", refresh_token: "R2", token_type: "bearer" }));
    replies.push(json(200, { ok: 1 }));
    const res = await GET(req("/api/backend/auth/me", { cookies: { ta_refresh: "R1" } }), ctx("auth", "me"));
    expect(res.status).toBe(200);
    expect(calls[0].url).toBe(`${BACKEND}/auth/refresh`);
  });

  it("proxy_expired_refresh_clears_cookies", async () => {
    replies.push(json(401, { detail: "invalid token" }));
    replies.push(json(401, { detail: "invalid refresh token" }));
    const res = await GET(req("/api/backend/auth/me", { cookies: session }), ctx("auth", "me"));
    expect(res.status).toBe(401);
    expect(await res.json()).toEqual({ detail: "session expired" });
    expect(setCookies(res).find((c) => c.startsWith("ta_access="))).toMatch(/Max-Age=0/);
  });

  it("refresh failing with a server error keeps the session and says unreachable", async () => {
    replies.push(json(401, { detail: "invalid token" }));
    replies.push(new Response("boom", { status: 500 }));
    const res = await GET(req("/api/backend/auth/me", { cookies: session }), ctx("auth", "me"));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ detail: UNREACHABLE });
    expect(setCookies(res)).toEqual([]);
  });

  it("host error page (5xx, not JSON) becomes the friendly unreachable message", async () => {
    replies.push(new Response("<html>Service Unavailable</html>", { status: 503, headers: { "content-type": "text/html" } }));
    const res = await GET(req("/api/backend/tenders", { cookies: session }), ctx("tenders"));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ detail: UNREACHABLE });
  });

  it("backend JSON 5xx errors keep their detail", async () => {
    replies.push(json(500, { detail: "no company configured" }));
    const res = await GET(req("/api/backend/x", { cookies: session }), ctx("x"));
    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ detail: "no company configured" });
  });

  it("blocks encoded-slash tricks and the token endpoints", async () => {
    for (const path of [["ingest/tenders"], ["auth", "login"], ["auth", "refresh"], ["x\\y"]]) {
      const res = await POST(req("/api/backend/x", { method: "POST", headers: CSRF, body: "{}", cookies: session }), ctx(...path));
      expect(res.status).toBe(404);
    }
    expect(calls).toEqual([]);
  });

  it("proxy_backend_down_returns_502_with_message", async () => {
    replies.push(new TypeError("fetch failed"));
    const res = await GET(req("/api/backend/tenders", { cookies: session }), ctx("tenders"));
    expect(res.status).toBe(502);
    expect(await res.json()).toEqual({ detail: UNREACHABLE });
  });

  it("proxy_passes_204", async () => {
    replies.push(new Response(null, { status: 204 }));
    const res = await DELETE(req("/api/backend/watchlist/1", { method: "DELETE", headers: CSRF, cookies: session }), ctx("watchlist", "1"));
    expect(res.status).toBe(204);
    expect(await res.text()).toBe("");
  });

  it("proxy_passes_backend_errors_through", async () => {
    replies.push(json(409, { detail: "already on the watch list" }));
    const res = await PATCH(req("/api/backend/x", { method: "PATCH", headers: CSRF, body: "{}", cookies: session }), ctx("x"));
    expect(res.status).toBe(409);
    expect(await res.json()).toEqual({ detail: "already on the watch list" });
  });
});
