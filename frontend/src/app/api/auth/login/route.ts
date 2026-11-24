import { NextRequest, NextResponse } from "next/server";
import { UNREACHABLE, backendUrl, csrfCheck, detail, setSessionCookies } from "@/lib/backend.server";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest): Promise<NextResponse> {
  const blocked = csrfCheck(req);
  if (blocked) return blocked;
  let res: Response;
  try {
    res = await fetch(backendUrl("auth/login"), {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: await req.text(),
      signal: AbortSignal.timeout(60_000),
    });
  } catch {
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
