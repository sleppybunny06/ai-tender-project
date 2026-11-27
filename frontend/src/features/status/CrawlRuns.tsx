"use client";

import { Fragment, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, EmptyState, ErrorPanel, Eyebrow, TableShell, cx, tableClass } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { formatIst } from "@/lib/format";
import { PORTAL_LABELS } from "@/lib/labels";
import type { CrawlRun, Enqueued, Portal } from "@/lib/types";

const SOURCES: Portal[] = ["gem", "cppp", "jharkhand"];
const statusTone = { running: "blue", succeeded: "green", failed: "red", skipped: "grey" } as const;
const statusLabel = { running: "Running", succeeded: "Succeeded", failed: "Failed", skipped: "Skipped" } as const;

const portal = (source: string) => PORTAL_LABELS[source as Portal] ?? source;

function duration(run: CrawlRun): string {
  if (!run.finished_at) return "running";
  const s = Math.max(0, Math.round((new Date(run.finished_at).getTime() - new Date(run.started_at).getTime()) / 1000));
  return s >= 60 ? `${Math.floor(s / 60)}m ${s % 60}s` : `${s}s`;
}

const WATCH_AFTER_RUN_NOW_MS = 120_000;

/** pollMs: refresh rate right after "Run now" (the queued jobs appear a few seconds later). */
export function CrawlRuns({ pollMs = 5_000 }: { pollMs?: number }) {
  const [watchUntil, setWatchUntil] = useState(0);
  const { data, error, mutate } = useSWR<CrawlRun[], ApiError>("crawl-runs?limit=50", fetcher, {
    refreshInterval: (latest) =>
      Date.now() < watchUntil ? pollMs : latest?.some((r) => r.status === "running") ? 15_000 : 0,
  });
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [message, setMessage] = useState<string | null>(null);
  const [runError, setRunError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function runNow() {
    setBusy(true);
    setMessage(null);
    setRunError(null);
    try {
      const res = await apiSend<Enqueued>("POST", "crawl-runs");
      const skipped = new Set(res.skipped);
      const started = SOURCES.filter((s) => !skipped.has(s));
      const parts = [];
      if (started.length && res.job_ids.length) parts.push(`Started: ${started.map(portal).join(", ")}.`);
      if (res.skipped.length) parts.push(`Already running: ${res.skipped.map(portal).join(", ")}.`);
      setMessage(parts.join(" "));
      setWatchUntil(Date.now() + WATCH_AFTER_RUN_NOW_MS);
      await mutate();
    } catch (e) {
      setRunError((e as ApiError).detail);
    } finally {
      setBusy(false);
    }
  }

  const toggle = (id: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-4">
        <Button onClick={runNow} disabled={busy}>
          {busy ? "Starting…" : "Run now"}
        </Button>
        {message && (
          <p role="status" className="text-[13.5px] text-ink-2">
            {message}
          </p>
        )}
      </div>
      {runError && <ErrorPanel message={runError} />}
      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}

      {data && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          {SOURCES.map((s) => {
            const runsFor = data.filter((r) => r.source === s);
            const latest = runsFor[0];
            const lastOk = runsFor.find((r) => r.status === "succeeded");
            return (
              <Card key={s}>
                <div data-testid={`summary-${s}`} className="space-y-3">
                  <div className="flex min-h-6 items-center justify-between gap-3">
                    <Eyebrow as="h2">{portal(s)}</Eyebrow>
                    {latest?.status === "failed" && <Badge tone="red">Latest run failed</Badge>}
                  </div>
                  <p className="text-[13.5px] leading-relaxed text-ink">
                    {lastOk ? `Last success: ${formatIst(lastOk.finished_at ?? lastOk.started_at)}` : "No successful crawl yet"}
                  </p>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {data && data.length === 0 && (
        <Card>
          <EmptyState>No crawls have run yet. Press Run now to start one.</EmptyState>
        </Card>
      )}

      {data && data.length > 0 && (
        <TableShell>
          <table className={tableClass.table}>
            <thead className={tableClass.thead}>
              <tr>
                <th className={tableClass.th}>Portal</th>
                <th className={tableClass.th}>Started</th>
                <th className={tableClass.th}>Duration</th>
                <th className={tableClass.th}>Mode</th>
                <th className={tableClass.th}>Status</th>
                <th className={cx(tableClass.th, "text-right")}>Found</th>
                <th className={cx(tableClass.th, "text-right")}>New</th>
                <th className={cx(tableClass.th, "text-right")}>Updated</th>
                <th className={tableClass.th} />
              </tr>
            </thead>
            <tbody className={tableClass.tbody}>
              {data.map((r) => (
                <Fragment key={r.id}>
                  <tr data-testid={`run-${r.id}`} className={tableClass.tr}>
                    <td className={cx(tableClass.td, "font-medium text-ink")}>{portal(r.source)}</td>
                    <td className={cx(tableClass.td, "whitespace-nowrap text-ink-2")}>{formatIst(r.started_at)}</td>
                    <td className={cx(tableClass.td, "tabular-nums text-ink-2")}>{duration(r)}</td>
                    <td className={cx(tableClass.td, "whitespace-nowrap text-ink-2")}>{r.mode === "runner" ? "Local runner" : "Hosted"}</td>
                    <td className={tableClass.td}>
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Badge tone={statusTone[r.status]}>{statusLabel[r.status]}</Badge>
                        {r.warnings.length > 0 && <Badge tone="amber">{`${r.warnings.length} ${r.warnings.length === 1 ? "warning" : "warnings"}`}</Badge>}
                      </div>
                    </td>
                    <td className={cx(tableClass.td, "text-right tabular-nums")}>{r.found}</td>
                    <td className={cx(tableClass.td, "text-right tabular-nums")}>{r.created}</td>
                    <td className={cx(tableClass.td, "text-right tabular-nums")}>{r.updated}</td>
                    <td className={cx(tableClass.td, "py-2.5 text-right")}>
                      {(r.error || r.warnings.length > 0) && (
                        <Button variant="ghost" size="sm" aria-expanded={open.has(r.id)} onClick={() => toggle(r.id)}>
                          Details
                        </Button>
                      )}
                    </td>
                  </tr>
                  {open.has(r.id) && (
                    <tr className="bg-subtle">
                      <td colSpan={9} className="px-4 py-4 text-[12.5px] leading-relaxed text-ink-2">
                        {r.error && <p className="text-red-700">{r.error}</p>}
                        {r.warnings.length > 0 && (
                          <ul className="list-inside list-disc space-y-1 marker:text-ink-3">
                            {r.warnings.map((w, i) => (
                              <li key={i}>{w}</li>
                            ))}
                          </ul>
                        )}
                      </td>
                    </tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </TableShell>
      )}
    </div>
  );
}
