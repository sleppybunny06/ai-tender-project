import { NextRequest, NextResponse } from "next/server";
import { loginVia } from "@/lib/backend.server";

export const dynamic = "force-dynamic";

/** Body: {"id_token": "<Firebase ID token from the Google popup>"}. The backend verifies it and,
 *  for an existing active user, answers with the same tokens as a password login. */
export async function POST(req: NextRequest): Promise<NextResponse> {
  return loginVia(req, "auth/google");
}
