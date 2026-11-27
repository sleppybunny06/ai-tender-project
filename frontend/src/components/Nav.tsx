"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { CSRF_HEADERS, useMe } from "@/lib/api";
import { goTo } from "@/lib/navigate";
import { Button, cx } from "./ui";

const LINKS = [
  { href: "/tenders", label: "Tenders" },
  { href: "/tenders/new", label: "Add tender" },
  { href: "/settings/watchlist", label: "Watch list" },
  { href: "/library", label: "Company documents" },
  { href: "/company", label: "Company profile" },
  { href: "/status", label: "Crawl status" },
];

export function Nav() {
  const pathname = usePathname();
  const { data: me } = useMe();
  const links = me?.role === "admin" ? [...LINKS, { href: "/settings/users", label: "Users" }] : LINKS;

  async function signOut() {
    await fetch("/api/auth/logout", { method: "POST", headers: CSRF_HEADERS }).catch(() => undefined);
    goTo("/login");
  }

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
        <span className="font-semibold text-slate-900">Tender Desk</span>
        <nav className="flex flex-wrap gap-1">
          {links.map((l) => {
            const active = l.href === "/tenders" ? pathname === "/tenders" || /^\/tenders\/(?!new)/.test(pathname) : pathname.startsWith(l.href);
            return (
              <Link
                key={l.href}
                href={l.href}
                className={cx("rounded-md px-3 py-1.5 text-sm", active ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100")}
              >
                {l.label}
              </Link>
            );
          })}
        </nav>
        <div className="ml-auto flex items-center gap-3 text-sm text-slate-600">
          {me && <span>{me.name}</span>}
          <Button variant="ghost" onClick={signOut}>
            Sign out
          </Button>
        </div>
      </div>
    </header>
  );
}
