import { NextRequest } from "next/server";
import { forward } from "@/lib/backend.server";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ path: string[] }> };

const handle = async (req: NextRequest, ctx: Ctx) => forward(req, (await ctx.params).path);

export const GET = handle;
export const POST = handle;
export const PATCH = handle;
export const PUT = handle;
export const DELETE = handle;
