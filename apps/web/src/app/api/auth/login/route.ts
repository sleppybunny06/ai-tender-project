import { NextRequest, NextResponse } from "next/server";
import { loginVia } from "@/lib/backend.server";

export const dynamic = "force-dynamic";

export async function POST(req: NextRequest): Promise<NextResponse> {
  return loginVia(req, "auth/login");
}
