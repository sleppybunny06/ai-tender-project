import { NextRequest, NextResponse } from "next/server";
import { clearSessionCookies, csrfCheck } from "@/lib/backend.server";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest): Promise<NextResponse> {
  const blocked = csrfCheck(req);
  if (blocked) return blocked;
  const out = NextResponse.json({ ok: true });
  clearSessionCookies(out);
  return out;
}
