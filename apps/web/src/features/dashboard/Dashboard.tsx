"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import useSWR from "swr";
import { ClosingBadge, StatusBadge } from "@/components/badges";
import { container } from "@/components/page";
import { ErrorPanel, Input, Loading, Skeleton, buttonClass, cx } from "@/components/ui";
import { type ApiError, fetcher, useMe } from "@/lib/api";
import { formatInr, formatIst, istDay } from "@/lib/format";
import { PORTAL_LABELS, STATUS_LABELS } from "@/lib/labels";
import { usePrefersReducedMotion } from "@/lib/motion";
import type { CrawlRun, Portal, Tender, TenderPage, TenderStatus } from "@/lib/types";

const STAGES: TenderStatus[] = ["new", "shortlisted", "documents_received", "analysed"];
const STAGE_COLOR: Record<TenderStatus, string> = {
  new: "bg-ink-3",
  shortlisted: "bg-accent",
  documents_received: "bg-marigold",
  analysed: "bg-ok",
  dropped: "bg-line-strong",
};
const PORTALS: Portal[] = ["gem", "cppp", "jharkhand"];
const DAYS = 7;
const DAY_MS = 24 * 3600_000;

const weekday = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", weekday: "short" });
const dayNum = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric" });
const longDate = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", weekday: "long", day: "numeric", month: "long" });
const istHour = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", hourCycle: "h23" });

function greeting(now: Date) {
  const h = Number(istHour.format(now));
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

/** Counts up from 0 when a number first arrives; instant for people who ask for reduced motion. */
function useCountUp(target: number | undefined, ms = 700) {
  const reduced = usePrefersReducedMotion();
  const [shown, setShown] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    if (target === undefined || reduced) return;
    const start = performance.now();
    const base = from.current;
    let raf = 0;
    const tick = (t: number) => {
      const p = Math.min(1, (t - start) / ms);
      const v = Math.round(base + (target - base) * (1 - Math.pow(1 - p, 3)));
      setShown(v);
      from.current = v;
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [target, ms, reduced]);
  return reduced ? (target ?? 0) : shown;
}

/** The time window the dashboard looks at, fixed per visit so SWR keys stay stable. */
function useWindow() {
  return useMemo(() => {
    const now = new Date();
    return { now, from: now.toISOString(), to: new Date(now.getTime() + DAYS * DAY_MS).toISOString() };
  }, []);
}

function useStageCount(status: TenderStatus, from: string) {
  const qs = new URLSearchParams({ status, closing_from: from, page: "1", page_size: "1" });
  return useSWR<TenderPage, ApiError>(`tenders?${qs}`, fetcher);
}

export function Dashboard() {
  const { now, from, to } = useWindow();
  const { data: me } = useMe();
  const stageQueries = {
    new: useStageCount("new", from),
    shortlisted: useStageCount("shortlisted", from),
    documents_received: useStageCount("documents_received", from),
    analysed: useStageCount("analysed", from),
  } as Record<string, ReturnType<typeof useStageCount>>;
  const week = useSWR<TenderPage, ApiError>(
    `tenders?${new URLSearchParams({ closing_from: from, closing_to: to, page: "1", page_size: "200" })}`,
    fetcher,
  );
  const runs = useSWR<CrawlRun[], ApiError>("crawl-runs?limit=20", fetcher);

  const error = week.error ?? Object.values(stageQueries).find((q) => q.error)?.error;
  const upcoming = week.data?.items.filter((t) => t.status !== "dropped");

  return (
    <div className={cx(container, "space-y-6 pb-16 pt-8 sm:pt-10")}>
      <Header now={now} name={me?.name} runs={runs.data} />
      {error && <ErrorPanel message={error.detail} onRetry={() => [week, ...Object.values(stageQueries)].forEach((q) => q.mutate())} />}
      <DeadlineRail now={now} tenders={upcoming} />
      <Pipeline counts={Object.fromEntries(STAGES.map((s) => [s, stageQueries[s].data?.total])) as Record<TenderStatus, number | undefined>} />
      <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <ClosingSoon tenders={upcoming} />
        <PortalHealth runs={runs.data} error={runs.error} />
      </div>
    </div>
  );
}

function Header({ now, name, runs }: { now: Date; name?: string; runs?: CrawlRun[] }) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const last = runs?.find((r) => r.finished_at);
  function search(e: FormEvent) {
    e.preventDefault();
    router.push(q.trim() ? `/tenders?q=${encodeURIComponent(q.trim())}` : "/tenders");
  }
  return (
    <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
      <div className="space-y-2">
        <p className="text-[13.5px] text-ink-2">{longDate.format(now)}</p>
        <h1 className="text-title-sm font-medium text-ink sm:text-title">
          {greeting(now)}
          {name ? `, ${name.split(" ")[0]}` : ""}
        </h1>
        <p className="flex items-center gap-2 text-[13.5px] text-ink-2">
          <span aria-hidden className={cx("h-2 w-2 rounded-full", !last ? "bg-ink-3" : last.status === "failed" ? "bg-bad" : "bg-ok")} />
          {last ? `Portals last checked ${formatIst(last.finished_at)}` : "Waiting for the first portal check"}
        </p>
      </div>
      {/* On desktop the top bar has search and Add tender */}
      <div className="flex flex-col gap-2.5 sm:flex-row lg:hidden">
        <form role="search" onSubmit={search} className="relative">
          <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-3">
            <circle cx="7" cy="7" r="4.5" />
            <path d="m10.5 10.5 3 3" />
          </svg>
          <label htmlFor="dash-search" className="sr-only">
            Search tenders
          </label>
          <Input id="dash-search" type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search tenders" className="h-10 pl-9 sm:w-72" />
        </form>
        <Link href="/tenders/new" className={buttonClass("primary", "lg", "h-10")}>
          Add tender
        </Link>
      </div>
    </div>
  );
}

/** The week ahead as seven columns: each tender closing that day sits in its column. */
function DeadlineRail({ now, tenders }: { now: Date; tenders?: Tender[] }) {
  const today = istDay(now);
  const days = Array.from({ length: DAYS }, (_, i) => {
    const date = new Date(now.getTime() + i * DAY_MS);
    return { key: today + i, date, items: (tenders ?? []).filter((t) => t.closing_at && istDay(new Date(t.closing_at)) === today + i) };
  });
  const total = tenders?.length;
  return (
    <section aria-labelledby="rail-title" className="overflow-hidden rounded-2xl border border-line bg-surface shadow-raised">
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line-soft px-6 py-4">
        <h2 id="rail-title" className="text-[15px] font-medium tracking-[-0.02em]">
          Closing in the next 7 days
        </h2>
        {total === undefined ? (
          <Skeleton className="h-4 w-24" />
        ) : (
          <Link href="/tenders" className="text-[13.5px] text-ink-2 hover:text-ink">
            {total === 0 ? "Nothing due this week" : `${total} ${total === 1 ? "tender" : "tenders"} due`}
          </Link>
        )}
      </div>
      <div className="no-scrollbar grid grid-flow-col auto-cols-[minmax(150px,1fr)] overflow-x-auto">
        {days.map((d, i) => {
          const urgent = i < 2;
          return (
            <div key={d.key} className={cx("min-h-[180px] border-line-soft p-3", i > 0 && "border-l", urgent && "bg-marigold-soft/40")}>
              <div className="mb-3 flex items-baseline gap-2 px-1">
                <span className={cx("text-[22px] font-medium tabular-nums tracking-[-0.03em]", urgent ? "text-[#8a5600]" : "text-ink")}>{dayNum.format(d.date)}</span>
                <span className="text-[12.5px] text-ink-2">{i === 0 ? "Today" : i === 1 ? "Tomorrow" : weekday.format(d.date)}</span>
                {d.items.length > 0 && <span className="ml-auto rounded-full bg-navy px-1.5 text-[11px] font-medium tabular-nums leading-5 text-white">{d.items.length}</span>}
              </div>
              {tenders === undefined ? (
                <div aria-hidden className="space-y-2">
                  <Skeleton className="h-12 w-full rounded-lg" />
                  {i % 2 === 0 && <Skeleton className="h-12 w-full rounded-lg" />}
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {d.items.slice(0, 3).map((t) => (
                    <li key={t.id}>
                      <Link
                        href={`/tenders/${t.id}`}
                        title={t.title}
                        className="group block rounded-lg border border-line-soft bg-surface px-2.5 py-2 transition-[border-color,box-shadow] hover:border-line-strong hover:shadow-raised"
                      >
                        <span className="flex items-center gap-1.5">
                          <span aria-hidden className={cx("h-1.5 w-1.5 shrink-0 rounded-full", STAGE_COLOR[t.status])} />
                          <span className="text-[11.5px] text-ink-3">{PORTAL_LABELS[t.portal]}</span>
                        </span>
                        <span className="mt-0.5 line-clamp-2 text-[12.5px] leading-snug text-ink">{t.title}</span>
                      </Link>
                    </li>
                  ))}
                  {d.items.length > 3 && <li className="px-1 text-[12px] text-ink-2">+{d.items.length - 3} more</li>}
                </ul>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}

function StageTile({ status, count, share }: { status: TenderStatus; count?: number; share: number }) {
  const shown = useCountUp(count);
  return (
    <Link
      href={`/tenders?status=${status}`}
      className="group rounded-2xl border border-line bg-surface p-5 shadow-raised transition-colors hover:border-line-strong"
    >
      <span className="flex items-center gap-2 text-[13px] text-ink-2">
        <span aria-hidden className={cx("h-2 w-2 rounded-full", STAGE_COLOR[status])} />
        {STATUS_LABELS[status]}
      </span>
      {count === undefined ? (
        <Skeleton className="mt-3 h-9 w-16" />
      ) : (
        <span className="mt-2 block text-[2.25rem] font-medium leading-none tracking-[-0.045em] tabular-nums text-ink">{shown}</span>
      )}
      <span className="mt-4 block h-1 overflow-hidden rounded-full bg-muted">
        <span className={cx("block h-full rounded-full transition-[width] duration-700", STAGE_COLOR[status])} style={{ width: `${Math.round(share * 100)}%` }} />
      </span>
    </Link>
  );
}

function Pipeline({ counts }: { counts: Record<TenderStatus, number | undefined> }) {
  const sum = STAGES.reduce((n, s) => n + (counts[s] ?? 0), 0);
  return (
    <section aria-labelledby="pipeline-title">
      <h2 id="pipeline-title" className="mb-3 text-[15px] font-medium tracking-[-0.02em]">
        Open tenders by stage
      </h2>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
        {STAGES.map((s) => (
          <StageTile key={s} status={s} count={counts[s]} share={sum ? (counts[s] ?? 0) / sum : 0} />
        ))}
      </div>
    </section>
  );
}

function ClosingSoon({ tenders }: { tenders?: Tender[] }) {
  return (
    <section aria-labelledby="soon-title" className="rounded-2xl border border-line bg-surface shadow-raised">
      <div className="flex items-baseline justify-between px-6 pb-2 pt-5">
        <h2 id="soon-title" className="text-[15px] font-medium tracking-[-0.02em]">
          Needs attention first
        </h2>
        <Link href="/tenders?status=shortlisted" className="text-[13.5px] text-ink-2 hover:text-ink">
          All shortlisted
        </Link>
      </div>
      {tenders === undefined ? (
        <Loading label="Loading tenders" className="space-y-1 px-6 pb-5 pt-2">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="flex items-center gap-4 py-3">
              <div className="flex-1 space-y-2">
                <Skeleton className="h-3.5 w-4/5" />
                <Skeleton className="h-3 w-2/5" />
              </div>
              <Skeleton className="h-6 w-28 rounded-full" />
            </div>
          ))}
        </Loading>
      ) : tenders.length === 0 ? (
        <p className="px-6 pb-8 pt-4 text-[13.5px] text-ink-2">
          No open tenders close this week. Check the <Link href="/settings/watchlist" className="underline underline-offset-4">watch list</Link> if you expected some.
        </p>
      ) : (
        <ul className="divide-y divide-line-soft px-3 pb-3">
          {[...tenders]
            .sort((a, b) => Number(b.status !== "new") - Number(a.status !== "new"))
            .slice(0, 6)
            .map((t) => (
              <li key={t.id}>
                <Link href={`/tenders/${t.id}`} className="flex flex-col gap-2 rounded-lg px-3 py-3.5 transition-colors hover:bg-subtle sm:flex-row sm:items-center sm:gap-4">
                  <span className="min-w-0 flex-1">
                    <span className="line-clamp-1 text-[14px] font-medium tracking-[-0.01em] text-ink">{t.title}</span>
                    <span className="mt-0.5 block truncate text-[12.5px] text-ink-2">
                      {PORTAL_LABELS[t.portal]}
                      {t.authority ? `, ${t.authority}` : ""}
                      {t.value_inr ? ` · ${formatInr(t.value_inr)}` : ""}
                    </span>
                  </span>
                  <span className="flex shrink-0 items-center gap-2">
                    <StatusBadge status={t.status} />
                    <ClosingBadge closingAt={t.closing_at} />
                  </span>
                </Link>
              </li>
            ))}
        </ul>
      )}
    </section>
  );
}

function PortalHealth({ runs, error }: { runs?: CrawlRun[]; error?: ApiError }) {
  return (
    <section aria-labelledby="portals-title" className="rounded-2xl border border-line bg-surface p-6 shadow-raised">
      <div className="flex items-baseline justify-between">
        <h2 id="portals-title" className="text-[15px] font-medium tracking-[-0.02em]">
          Portals
        </h2>
        <Link href="/status" className="text-[13.5px] text-ink-2 hover:text-ink">
          Crawl status
        </Link>
      </div>
      {error ? (
        <p className="mt-4 text-[13.5px] text-ink-2">Portal checks could not be loaded.</p>
      ) : (
        <ul className="mt-4 space-y-3">
          {PORTALS.map((p) => {
            const last = runs?.find((r) => r.source === p);
            const tone = !last ? "bg-ink-3" : last.status === "failed" ? "bg-bad" : last.status === "running" ? "bg-accent animate-pulse" : "bg-ok";
            return (
              <li key={p} className="flex items-center gap-3 rounded-xl border border-line-soft px-3.5 py-3">
                <span aria-hidden className={cx("h-2 w-2 shrink-0 rounded-full", tone)} />
                <span className="min-w-0 flex-1">
                  <span className="block text-[14px] font-medium">{PORTAL_LABELS[p]}</span>
                  {runs === undefined ? (
                    <Skeleton className="mt-1.5 h-3 w-32" />
                  ) : (
                    <span className="block truncate text-[12.5px] text-ink-2">
                      {!last ? "Not checked yet" : last.status === "running" ? "Checking now" : `${last.status === "failed" ? "Failed" : "Checked"} ${formatIst(last.finished_at ?? last.started_at)}`}
                    </span>
                  )}
                </span>
                {last && last.status !== "running" && (
                  <span className="text-right text-[12px] tabular-nums text-ink-2">
                    <span className="block text-[14px] font-medium text-ink">{last.created}</span>
                    new
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
