import { NextRequest, NextResponse } from "next/server";
import { UNREACHABLE, backendUrl, csrfCheck, detail, logUnreachable, setSessionCookies } from "@/lib/backend.server";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest): Promise<NextResponse> {
  const blocked = csrfCheck(req);
  if (blocked) return blocked;
  // Every login reaches the backend from the Worker's IP; pass the visitor's IP so the backend's
  // per-IP rate limit applies per person, not to the whole team at once.
  const clientIp = req.headers.get("cf-connecting-ip") ?? req.headers.get("x-forwarded-for")?.split(",")[0]?.trim();
  let res: Response;
  try {
    res = await fetch(backendUrl("auth/login"), {
      method: "POST",
      headers: { "content-type": "application/json", ...(clientIp ? { "x-forwarded-for": clientIp } : {}) },
      body: await req.text(),
      redirect: "manual",
      signal: AbortSignal.timeout(60_000),
    });
  } catch (err) {
    logUnreachable("login", err);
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
