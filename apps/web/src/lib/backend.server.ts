import "server-only";
import { NextRequest, NextResponse } from "next/server";

// The browser never sees backend tokens: they live in httpOnly cookies set here, and every API call
// goes through forward(), which adds the bearer token and refreshes it once when it has expired.

export const ACCESS_COOKIE = "ta_access";
export const REFRESH_COOKIE = "ta_refresh";
export const UNREACHABLE = "The server is waking up or unreachable. Try again in a minute.";
export const CSRF_HEADER = "x-requested-with";
export const CSRF_VALUE = "tender-app";

const ACCESS_MAX_AGE = 900; // backend access token lifetime
const REFRESH_MAX_AGE = 604800; // 7 days
const TIMEOUT_MS = 60_000; // free hosts take tens of seconds to wake
const AI_TIMEOUT_MS = 300_000; // a chat turn or bid assessment reads documents and can run minutes
const BLOCKED_PREFIXES = new Set(["ingest", "jobs", "diag"]); // shared-token endpoints, never browser-facing
// Token endpoints are only used server-side by login/refresh here; via the proxy they'd hand tokens to browser JS.
const BLOCKED_PATHS = new Set(["auth/login", "auth/refresh", "auth/google"]);
const REFRESH_REFUSED = new Set([400, 401, 403, 422]);
const FORWARDED_HEADERS = ["content-type", "accept"];
const MUTATING = new Set(["POST", "PUT", "PATCH", "DELETE"]);

type Tokens = { access_token: string; refresh_token: string };

export function backendUrl(path: string): string {
  // Strip a byte-order mark and whitespace: Windows tools can add them when the value is piped in.
  const base = process.env.BACKEND_URL?.replace(/^﻿/, "").trim();
  if (!base) throw new Error("BACKEND_URL is not set");
  return `${base.replace(/\/+$/, "")}/${path.replace(/^\/+/, "")}`;
}

/** Lets the backend rate-limit per visitor, not per Worker: it trusts X-Client-IP only alongside the
 *  shared PROXY_TOKEN. Without PROXY_TOKEN nothing is sent and all visitors share the Worker's limit. */
export function clientIpHeaders(req: NextRequest): Record<string, string> {
  const token = process.env.PROXY_TOKEN?.replace(/^\uFEFF/, "").trim();
  const ip = req.headers.get("cf-connecting-ip") ?? req.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  return token && ip ? { "x-proxy-token": token, "x-client-ip": ip } : {};
}

const cookieOptions = (maxAge: number) => ({
  httpOnly: true,
  sameSite: "lax" as const,
  path: "/",
  secure: process.env.NODE_ENV !== "development",
  maxAge,
});

export function setSessionCookies(res: NextResponse, tokens: Tokens): void {
  res.cookies.set(ACCESS_COOKIE, tokens.access_token, cookieOptions(ACCESS_MAX_AGE));
  res.cookies.set(REFRESH_COOKIE, tokens.refresh_token, cookieOptions(REFRESH_MAX_AGE));
}

export function clearSessionCookies(res: NextResponse): void {
  res.cookies.set(ACCESS_COOKIE, "", cookieOptions(0));
  res.cookies.set(REFRESH_COOKIE, "", cookieOptions(0));
}

/** Record why the backend couldn't be reached (visible in `wrangler tail` / Cloudflare logs). No secrets. */
export function logUnreachable(where: string, err: unknown): void {
  const e = err instanceof Error ? err : new Error(String(err));
  const cause = e.cause instanceof Error ? ` (cause: ${e.cause.name}: ${e.cause.message})` : "";
  console.error(`[backend unreachable] ${where}: ${e.name}: ${e.message}${cause}`);
}

export function detail(status: number, message: string, init: ResponseInit = {}): NextResponse {
  return NextResponse.json({ detail: message }, { ...init, status });
}

/** 403 unless a mutating request carries the custom header a cross-site form cannot send. */
export function csrfCheck(req: NextRequest): NextResponse | null {
  if (MUTATING.has(req.method) && req.headers.get(CSRF_HEADER) !== CSRF_VALUE) {
    return detail(403, "missing X-Requested-With");
  }
  return null;
}

/** Exchange credentials (a password, or a Google ID token) at a backend token endpoint for the
 *  session cookies. Every login reaches the backend from the Worker's IP, so pass the visitor's IP:
 *  the backend's per-IP rate limit then applies per person, not to the whole team at once. */
export async function loginVia(req: NextRequest, backendPath: "auth/login" | "auth/google"): Promise<NextResponse> {
  const blocked = csrfCheck(req);
  if (blocked) return blocked;
  let res: Response;
  try {
    res = await fetch(backendUrl(backendPath), {
      method: "POST",
      headers: { "content-type": "application/json", ...clientIpHeaders(req) },
      body: await req.text(),
      redirect: "manual",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
  } catch (err) {
    logUnreachable(backendPath === "auth/login" ? "login" : "google login", err);
    return detail(502, UNREACHABLE);
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: "login failed" }));
    const headers: Record<string, string> = {};
    const retryAfter = res.headers.get("retry-after");
    if (retryAfter) headers["retry-after"] = retryAfter;
    return NextResponse.json(body, { status: res.status, headers });
  }
  const out = NextResponse.json({ ok: true });
  setSessionCookies(out, await res.json());
  return out;
}

async function backendFetch(url: string, init: RequestInit, timeoutMs = TIMEOUT_MS): Promise<Response> {
  return fetch(url, { ...init, redirect: "manual", signal: AbortSignal.timeout(timeoutMs) });
}

class BackendUnavailable extends Error {}

/** Exchange a refresh token for a new pair; null only when the backend refuses the token. A server
 *  error (waking up, deploying, database hiccup) throws, so a valid session isn't thrown away. */
async function refreshTokens(refreshToken: string, req: NextRequest): Promise<Tokens | null> {
  const res = await backendFetch(backendUrl("auth/refresh"), {
    method: "POST",
    headers: { "content-type": "application/json", ...clientIpHeaders(req) },
    body: JSON.stringify({ refresh_token: refreshToken }),
  });
  if (res.ok) return (await res.json()) as Tokens;
  if (REFRESH_REFUSED.has(res.status)) return null;
  throw new BackendUnavailable(`refresh failed with ${res.status}`);
}

/** A 5xx that isn't the backend's own JSON error is the host's error page (asleep, deploying, crashed). */
function isHostError(res: Response): boolean {
  return res.status >= 502 && res.status <= 504 && !(res.headers.get("content-type") ?? "").includes("application/json");
}

async function relay(res: Response): Promise<NextResponse> {
  const headers = new Headers();
  const type = res.headers.get("content-type");
  if (type) headers.set("content-type", type);
  const retryAfter = res.headers.get("retry-after");
  if (retryAfter) headers.set("retry-after", retryAfter);
  if (res.status === 204 || res.status === 304) return new NextResponse(null, { status: res.status, headers });
  // The assistant streams its answer as server-sent events: pass the body through as it arrives.
  if (type?.startsWith("text/event-stream")) {
    headers.set("cache-control", "no-cache");
    return new NextResponse(res.body, { status: res.status, headers });
  }
  return new NextResponse(await res.arrayBuffer(), { status: res.status, headers });
}

export async function forward(req: NextRequest, path: string[]): Promise<NextResponse> {
  const blocked = csrfCheck(req);
  if (blocked) return blocked;
  // Segments arrive URL-decoded, so "ingest%2Ftenders" is one segment "ingest/tenders": refuse any slash.
  if (
    path.length === 0 ||
    path.some((p) => /[\\/]/.test(p) || p === "" || p === "." || p === "..") ||
    BLOCKED_PREFIXES.has(path[0]) ||
    BLOCKED_PATHS.has(path.join("/"))
  ) {
    return detail(404, "not found");
  }

  let access = req.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = req.cookies.get(REFRESH_COOKIE)?.value;
  if (!access && !refresh) return detail(401, "not logged in");

  let url: string;
  try {
    url = backendUrl(path.map(encodeURIComponent).join("/") + req.nextUrl.search);
  } catch (err) {
    logUnreachable("proxy config", err);
    return detail(502, UNREACHABLE);
  }
  const body = req.method === "GET" || req.method === "HEAD" ? undefined : await req.arrayBuffer();
  const send = (token: string) => {
    const headers = new Headers({ authorization: `Bearer ${token}`, ...clientIpHeaders(req) });
    for (const name of FORWARDED_HEADERS) {
      const value = req.headers.get(name);
      if (value) headers.set(name, value);
    }
    return backendFetch(url, { method: req.method, headers, body }, path[0] === "ai" ? AI_TIMEOUT_MS : TIMEOUT_MS);
  };

  try {
    let renewed: Tokens | null = null;
    let res: Response | null = access ? await send(access) : null;
    if ((res === null || res.status === 401) && refresh) {
      renewed = await refreshTokens(refresh, req);
      if (!renewed) {
        const out = detail(401, "session expired");
        clearSessionCookies(out);
        return out;
      }
      access = renewed.access_token;
      res = await send(access);
    }
    if (res === null) return detail(401, "not logged in");
    if (isHostError(res)) return detail(502, UNREACHABLE);
    const out = await relay(res);
    if (renewed) setSessionCookies(out, renewed);
    return out;
  } catch (err) {
    logUnreachable(`proxy ${req.method} /${path[0]}`, err);
    return detail(502, UNREACHABLE);
  }
}
