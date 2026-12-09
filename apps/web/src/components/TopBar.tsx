"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type FormEvent, Fragment, useEffect, useRef, useState, useSyncExternalStore } from "react";
import useSWR from "swr";
import { fetcher } from "@/lib/api";
import { lastTenderList } from "@/lib/lastList";
import type { Tender } from "@/lib/types";
import { buttonClass, cx } from "./ui";

// Browser-only values read during render; the server renders the fallback, the client the real one.
const noSubscribe = () => () => {};
const useBrowserValue = <T,>(read: () => T, fallback: T) => useSyncExternalStore(noSubscribe, read, () => fallback);

const LABELS: Record<string, string> = {
  dashboard: "Overview",
  tenders: "Tenders",
  new: "Add tender",
  library: "Company documents",
  company: "Company profile",
  watchlist: "Watch list",
  users: "Users",
  status: "Crawl status",
};

type Crumb = { label: string; href?: string };

/** Where am I and how do I get back: Overview › Tenders › <tender title>. */
function useCrumbs(pathname: string): Crumb[] {
  const parts = pathname.split("/").filter(Boolean).filter((p) => p !== "settings");
  const tenderId = parts[0] === "tenders" && parts[1] && parts[1] !== "new" ? parts[1] : null;
  // Same key as the detail page, so this reuses its request instead of making another.
  const { data: tender } = useSWR<Tender>(tenderId ? `tenders/${encodeURIComponent(tenderId)}` : null, fetcher);
  const listHref = useBrowserValue(lastTenderList, "/tenders");

  if (parts[0] === "dashboard") return [{ label: "Overview" }];
  const crumbs: Crumb[] = [{ label: "Overview", href: "/dashboard" }];
  if (parts[0] === "tenders") {
    crumbs.push({ label: "Tenders", href: parts.length > 1 ? listHref : undefined });
    if (parts[1] === "new") crumbs.push({ label: "Add tender" });
    else if (tenderId) crumbs.push({ label: tender?.title ?? "Tender" });
    return crumbs;
  }
  crumbs.push({ label: LABELS[parts[parts.length - 1] ?? ""] ?? "Page" });
  return crumbs;
}

/** Desktop bar above every signed-in page: breadcrumbs, search (⌘K or /) and the main action. */
export function TopBar() {
  const pathname = usePathname();
  const router = useRouter();
  const crumbs = useCrumbs(pathname);
  const [q, setQ] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const mac = useBrowserValue(() => /Mac|iPhone|iPad/.test(navigator.platform), false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, select, [contenteditable]");
      if ((e.key === "k" && (e.metaKey || e.ctrlKey)) || (e.key === "/" && !typing)) {
        e.preventDefault();
        input.current?.focus();
        input.current?.select();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  function search(e: FormEvent) {
    e.preventDefault();
    const term = q.trim();
    router.push(term ? `/tenders?q=${encodeURIComponent(term)}` : "/tenders");
    input.current?.blur();
  }

  return (
    <div style={{ viewTransitionName: "app-topbar" }} className="sticky top-0 z-30 hidden h-14 items-center gap-6 border-b border-line/80 bg-white/55 px-8 backdrop-blur-md lg:flex xl:px-10">
      <nav aria-label="Breadcrumb" className="min-w-0 flex-1">
        <ol className="flex min-w-0 items-center gap-1.5 text-[13.5px]">
          {crumbs.map((c, i) => (
            <Fragment key={`${c.label}-${i}`}>
              {i > 0 && (
                <li aria-hidden className="text-ink-3">
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
                    <path d="m6 3.5 4.5 4.5L6 12.5" />
                  </svg>
                </li>
              )}
              <li className={cx("min-w-0", i === crumbs.length - 1 ? "truncate" : "shrink-0")}>
                {c.href ? (
                  <Link href={c.href} className="rounded px-1 py-0.5 text-ink-2 transition-colors hover:bg-muted hover:text-ink">
                    {c.label}
                  </Link>
                ) : (
                  <span aria-current="page" className="px-1 font-medium text-ink">
                    {c.label}
                  </span>
                )}
              </li>
            </Fragment>
          ))}
        </ol>
      </nav>

      <form role="search" onSubmit={search} className="relative w-72 xl:w-80">
        <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-3">
          <circle cx="7" cy="7" r="4.5" />
          <path d="m10.5 10.5 3 3" />
        </svg>
        <label htmlFor="global-search" className="sr-only">
          Search tenders
        </label>
        <input
          ref={input}
          id="global-search"
          type="search"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search tenders"
          className="h-10 w-full rounded-lg border border-line bg-surface pl-9 pr-14 text-[13.5px] text-ink outline-none transition-[border-color,box-shadow] placeholder:text-ink-3 hover:border-line-strong focus:border-accent/60 focus:ring-4 focus:ring-accent/10"
        />
        <kbd className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-line bg-subtle px-1.5 font-sans text-[11px] text-ink-3">
          {mac ? "⌘K" : "Ctrl K"}
        </kbd>
      </form>

      <Link href="/tenders/new" className={buttonClass("primary", "md")}>
        <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" className="h-3.5 w-3.5">
          <path d="M8 3v10M3 8h10" />
        </svg>
        Add tender
      </Link>
    </div>
  );
}
