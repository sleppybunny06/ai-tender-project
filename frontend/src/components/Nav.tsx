"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { CSRF_HEADERS, useMe } from "@/lib/api";
import { goTo } from "@/lib/navigate";
import { Logo } from "./brand";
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
  // The bar is translucent; a hairline appears once content scrolls under it.
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 4);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  async function signOut() {
    await fetch("/api/auth/logout", { method: "POST", headers: CSRF_HEADERS }).catch(() => undefined);
    goTo("/login");
  }

  return (
    <header
      className={cx(
        "sticky top-0 z-40 border-b bg-canvas/95 backdrop-blur-[8px] transition-colors",
        scrolled ? "border-line" : "border-transparent",
      )}
    >
      {/* One nav for every width: centred on wide screens, its own scrolling row below that. */}
      <div className="grid grid-cols-[1fr_auto] items-center px-6 lg:px-8 xl:h-[72px] xl:grid-cols-[1fr_auto_1fr]">
        <div className="flex h-16 items-center xl:h-auto">
          <Logo href="/tenders" />
        </div>
        <nav
          aria-label="Main"
          className="no-scrollbar col-span-2 row-start-2 -mx-6 flex gap-7 overflow-x-auto border-t border-line-soft px-6 lg:-mx-8 lg:px-8 xl:col-span-1 xl:col-start-2 xl:row-start-1 xl:mx-0 xl:overflow-visible xl:border-0 xl:px-0"
        >
          {links.map((l) => {
            const active = l.href === "/tenders" ? pathname === "/tenders" || /^\/tenders\/(?!new)/.test(pathname) : pathname.startsWith(l.href);
            return (
              <Link
                key={l.href}
                href={l.href}
                aria-current={active ? "page" : undefined}
                className={cx(
                  "inline-flex h-11 shrink-0 items-center whitespace-nowrap text-[14px] tracking-[-0.01em] transition-colors",
                  active ? "text-ink" : "text-ink-2 hover:text-ink",
                )}
              >
                <span className="relative pb-0.5">
                  {l.label}
                  <span
                    aria-hidden
                    className={cx("absolute inset-x-0 -bottom-2 h-0.5 rounded-full bg-ink transition-opacity", active ? "opacity-100" : "opacity-0")}
                  />
                </span>
              </Link>
            );
          })}
        </nav>
        <div className="col-start-2 row-start-1 flex items-center justify-end gap-4 xl:col-start-3">
          {me && <span className="hidden max-w-[12rem] truncate text-[13.5px] text-ink-2 sm:inline">{me.name}</span>}
          <Button variant="secondary" onClick={signOut}>
            Sign out
          </Button>
        </div>
      </div>
    </header>
  );
}
