import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { Footer } from "@/components/brand";
import { Nav } from "@/components/Nav";
import { ACCESS_COOKIE, REFRESH_COOKIE } from "@/lib/backend.server";

// Pages behind login. Without any session cookie, go to /login; an expired session is caught by the
// proxy (401) and the client then redirects to /login as well.
export default async function AppLayout({ children }: { children: ReactNode }) {
  const jar = await cookies();
  if (!jar.get(ACCESS_COOKIE) && !jar.get(REFRESH_COOKIE)) redirect("/login");
  return (
    <div className="flex min-h-screen flex-col bg-canvas">
      <Nav />
      <main className="flex-1">{children}</main>
      <Footer />
    </div>
  );
}
