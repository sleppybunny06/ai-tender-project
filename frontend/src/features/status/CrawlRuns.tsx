"use client";

import { Fragment, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel } from "@/components/ui";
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
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={runNow} disabled={busy}>
          {busy ? "Starting…" : "Run now"}
        </Button>
        {message && (
          <p role="status" className="text-sm text-slate-700">
            {message}
          </p>
        )}
      </div>
      {runError && <ErrorPanel message={runError} />}
      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}

      {data && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          {SOURCES.map((s) => {
            const runsFor = data.filter((r) => r.source === s);
            const latest = runsFor[0];
            const lastOk = runsFor.find((r) => r.status === "succeeded");
            return (
              <Card key={s}>
                <div data-testid={`summary-${s}`} className="space-y-1">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-semibold text-slate-900">{portal(s)}</h2>
                    {latest?.status === "failed" && <Badge tone="red">Latest run failed</Badge>}
                  </div>
                  <p className="text-xs text-slate-600">
                    {lastOk ? `Last success: ${formatIst(lastOk.finished_at ?? lastOk.started_at)}` : "No successful crawl yet"}
                  </p>
                </div>
              </Card>
            );
          })}
        </div>
      )}

      {data && data.length === 0 && <p className="text-sm text-slate-500">No crawls have run yet. Press Run now to start one.</p>}

      {data && data.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2">Portal</th>
                <th className="px-3 py-2">Started</th>
                <th className="px-3 py-2">Duration</th>
                <th className="px-3 py-2">Mode</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2 text-right">Found</th>
                <th className="px-3 py-2 text-right">New</th>
                <th className="px-3 py-2 text-right">Updated</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data.map((r) => (
                <Fragment key={r.id}>
                  <tr data-testid={`run-${r.id}`}>
                    <td className="px-3 py-2">{portal(r.source)}</td>
                    <td className="whitespace-nowrap px-3 py-2">{formatIst(r.started_at)}</td>
                    <td className="px-3 py-2">{duration(r)}</td>
                    <td className="px-3 py-2">{r.mode === "runner" ? "Local runner" : "Hosted"}</td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap items-center gap-1">
                        <Badge tone={statusTone[r.status]}>{statusLabel[r.status]}</Badge>
                        {r.warnings.length > 0 && <Badge tone="amber">{`${r.warnings.length} ${r.warnings.length === 1 ? "warning" : "warnings"}`}</Badge>}
                      </div>
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums">{r.found}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{r.created}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{r.updated}</td>
                    <td className="px-3 py-2 text-right">
                      {(r.error || r.warnings.length > 0) && (
                        <Button variant="ghost" aria-expanded={open.has(r.id)} onClick={() => toggle(r.id)}>
                          Details
                        </Button>
                      )}
                    </td>
                  </tr>
                  {open.has(r.id) && (
                    <tr className="bg-slate-50">
                      <td colSpan={9} className="px-3 py-2 text-xs text-slate-700">
                        {r.error && <p className="text-red-800">{r.error}</p>}
                        {r.warnings.length > 0 && (
                          <ul className="list-inside list-disc">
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
        </div>
      )}
    </div>
  );
}
