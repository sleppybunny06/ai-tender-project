"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { type ReactNode, useEffect, useState } from "react";
import { CSRF_HEADERS, useMe } from "@/lib/api";
import { goTo } from "@/lib/navigate";
import { LogoMark } from "./brand";
import { cx } from "./ui";

// Stroke icons on a 16px grid, drawn to match the logo mark.
const ICONS: Record<string, ReactNode> = {
  overview: <path d="M2.5 2.5h4.5v5.5H2.5zM9 2.5h4.5V6H9zM9 8h4.5v5.5H9zM2.5 10h4.5v3.5H2.5z" />,
  tenders: <path d="M3 2.5h7l3 3v8H3zM10 2.5v3h3M5.5 8.5h5M5.5 11h3.5" />,
  annexures: <path d="M3.5 2.5h6l3 3v8h-9zM9.5 2.5v3h3M5.5 9l1.75 1.75L10.5 7.5" />,
  add: <path d="M8 3v10M3 8h10" />,
  watch: <path d="M1.75 8s2.25-4.5 6.25-4.5S14.25 8 14.25 8 12 12.5 8 12.5 1.75 8 1.75 8zM8 10a2 2 0 1 0 0-4 2 2 0 0 0 0 4z" />,
  library: <path d="M2.5 3.5h4l1.5 1.5h5.5v7.5h-11z" />,
  templates: <path d="M4 2.5h6l2.5 2.5v8.5h-8.5zM10 2.5V5h2.5M5.5 8h5M5.5 10.5h5" />,
  company: <path d="M2.5 13.5v-9l5-2 5 2v9M2.5 13.5h10M6 7h.5M9.5 7h.5M6 10h.5M9.5 10h.5" />,
  status: <path d="M1.75 8.5h2.5l2-4.5 3.5 8 2-3.5h2.5" />,
  usage: <path d="M2.5 13.5h11M4 11V8M7 11V4.5M10 11V6.5M13 11V3" />,
  users: <path d="M6 7.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5zM1.5 13.5c.5-2.5 2.25-4 4.5-4s4 1.5 4.5 4M11 3a2.25 2.25 0 0 1 0 4.5M12.5 9.75c1.1.6 1.8 1.9 2 3.75" />,
};

type NavLink = { href: string; label: string; icon: keyof typeof ICONS };
const GROUPS: { label: string; links: NavLink[] }[] = [
  {
    label: "Work",
    links: [
      { href: "/dashboard", label: "Overview", icon: "overview" },
      { href: "/tenders", label: "Tenders", icon: "tenders" },
      { href: "/annexures", label: "Annexures", icon: "annexures" },
      { href: "/tenders/new", label: "Add tender", icon: "add" },
    ],
  },
  {
    label: "Company",
    links: [
      { href: "/library", label: "Company documents", icon: "library" },
      { href: "/company", label: "Company profile", icon: "company" },
      { href: "/templates", label: "Templates", icon: "templates" },
      { href: "/settings/watchlist", label: "Watch list", icon: "watch" },
    ],
  },
  { label: "System", links: [{ href: "/status", label: "Crawl status", icon: "status" }] },
];
// Admin-only pages (the backend refuses the rest of the team too).
const ADMIN_LINKS: NavLink[] = [
  { href: "/settings/users", label: "Users", icon: "users" },
  { href: "/settings/ai-usage", label: "AI usage", icon: "usage" },
];

function isActive(href: string, pathname: string) {
  if (href === "/tenders") return pathname === "/tenders" || /^\/tenders\/(?!new)/.test(pathname);
  return pathname === href || pathname.startsWith(`${href}/`);
}

function Icon({ name }: { name: keyof typeof ICONS }) {
  return (
    <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4 shrink-0">
      {ICONS[name]}
    </svg>
  );
}

const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]!.toUpperCase())
    .join("");

/** The app's sidebar: fixed on wide screens, a drawer behind a menu button on phones and tablets. */
export function Nav() {
  const pathname = usePathname();
  const { data: me } = useMe();
  const [open, setOpen] = useState(false);
  const groups = me?.role === "admin" ? GROUPS.map((g) => (g.label === "System" ? { ...g, links: [...g.links, ...ADMIN_LINKS] } : g)) : GROUPS;

  // Close the drawer when the page changes (during render, so it never paints open) or on Escape.
  const [seenPath, setSeenPath] = useState(pathname);
  if (seenPath !== pathname) {
    setSeenPath(pathname);
    setOpen(false);
  }
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  async function signOut() {
    await fetch("/api/auth/logout", { method: "POST", headers: CSRF_HEADERS }).catch(() => undefined);
    goTo("/login");
  }

  return (
    <>
      {/* Phone and tablet bar */}
      <header style={{ viewTransitionName: "app-mobilebar" }} className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-white/10 bg-navy px-4 lg:hidden">
        <Link href="/dashboard" className="inline-flex items-center gap-2 text-white">
          <LogoMark inverted />
          <span className="text-[15px] font-semibold tracking-[-0.02em]">Tender Desk</span>
        </Link>
        <button
          type="button"
          aria-label={open ? "Close menu" : "Open menu"}
          aria-expanded={open}
          aria-controls="app-sidebar"
          onClick={() => setOpen((o) => !o)}
          className="grid h-9 w-9 place-items-center rounded-lg text-white/80 hover:bg-white/10 hover:text-white"
        >
          <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="h-4 w-4">
            {open ? <path d="M4 4l8 8M12 4l-8 8" /> : <path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" />}
          </svg>
        </button>
      </header>

      {open && <div aria-hidden onClick={() => setOpen(false)} className="fixed inset-0 z-40 bg-navy/40 backdrop-blur-[2px] lg:hidden" />}

      <aside
        id="app-sidebar"
        style={{ viewTransitionName: "app-sidebar" }}
        className={cx(
          "fixed inset-y-0 left-0 z-50 flex w-64 flex-col bg-navy text-white transition-transform duration-300 ease-out lg:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full",
        )}
      >
        <div className="flex h-16 items-center px-5">
          <Link href="/dashboard" className="inline-flex items-center gap-2.5">
            <LogoMark inverted />
            <span className="text-[15px] font-semibold tracking-[-0.02em]">Tender Desk</span>
          </Link>
        </div>

        <nav aria-label="Main" className="no-scrollbar flex-1 space-y-7 overflow-y-auto px-3 pb-6 pt-3">
          {groups.map((group) => (
            <div key={group.label}>
              <p className="px-3 pb-2 text-[12px] font-medium text-white/40">{group.label}</p>
              <ul className="space-y-0.5">
                {group.links.map((l) => {
                  const active = isActive(l.href, pathname);
                  return (
                    <li key={l.href}>
                      <Link
                        href={l.href}
                        aria-current={active ? "page" : undefined}
                        className={cx(
                          "group relative flex h-9 items-center gap-3 rounded-lg px-3 text-[14px] tracking-[-0.01em] transition-colors",
                          active ? "bg-white/[0.09] text-white" : "text-white/65 hover:bg-white/[0.05] hover:text-white",
                        )}
                      >
                        {active && <span aria-hidden className="absolute -left-3 top-2 bottom-2 w-[3px] rounded-r-full bg-marigold" />}
                        <Icon name={l.icon} />
                        {l.label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>

        <div className="border-t border-white/10 p-3">
          <div className="flex items-center gap-3 rounded-lg px-2 py-2">
            <span aria-hidden className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-white/10 text-[12px] font-semibold">
              {me ? initials(me.name) : ""}
            </span>
            <div className="min-w-0 flex-1">
              {me ? (
                <>
                  <p className="truncate text-[13.5px] font-medium">{me.name}</p>
                  <p className="truncate text-[12px] text-white/45">{me.role === "admin" ? "Admin" : "Member"}</p>
                </>
              ) : (
                <span className="skeleton block h-3 w-24 opacity-20" />
              )}
            </div>
            <button
              type="button"
              onClick={signOut}
              className="rounded-md px-2 py-1 text-[12.5px] text-white/60 transition-colors hover:bg-white/10 hover:text-white"
            >
              Sign out
            </button>
          </div>
        </div>
      </aside>
    </>
  );
}
