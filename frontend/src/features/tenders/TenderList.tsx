"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { ClosingBadge, StatusBadge } from "@/components/badges";
import { Button, ErrorPanel, cx } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { formatInr, formatIst } from "@/lib/format";
import { PORTAL_LABELS, STATUS_LABELS } from "@/lib/labels";
import type { TenderPage, TenderStatus } from "@/lib/types";
import { TenderFilters } from "./TenderFilters";
import { PAGE_SIZE, type TenderQuery, buildTenderQuery, parseQuery, toUrlQuery } from "./query";

const TABS: (TenderStatus | "")[] = ["", "new", "shortlisted", "documents_received", "analysed", "dropped"];

export function TenderList({ initialQuery, onQueryChange }: { initialQuery: string; onQueryChange: (qs: string) => void }) {
  const [query, setQuery] = useState<TenderQuery>(() => parseQuery(initialQuery));
  const [actionError, setActionError] = useState<string | null>(null);
  // Follow URL changes made outside this component (nav link, Back button). Our own updates already
  // match the URL, so they don't loop.
  useEffect(() => {
    const fromUrl = parseQuery(initialQuery);
    setQuery((current) => (toUrlQuery(current) === toUrlQuery(fromUrl) ? current : fromUrl));
  }, [initialQuery]);
  // The "now" used for open-tenders-only is fixed per query, so SWR keeps a stable key.
  const key = useMemo(() => `tenders?${buildTenderQuery(query)}`, [query]);
  const { data, error, isLoading, mutate } = useSWR<TenderPage, ApiError>(key, fetcher, { keepPreviousData: true });

  function update(changes: TenderQuery, resetPage = true) {
    const next = { ...query, ...changes, ...(resetPage ? { page: undefined } : {}) };
    for (const k of Object.keys(next) as (keyof TenderQuery)[]) if (!next[k]) delete next[k];
    setQuery(next);
    onQueryChange(toUrlQuery(next));
  }

  async function setStatus(id: string, status: TenderStatus) {
    setActionError(null);
    try {
      await apiSend("PATCH", `tenders/${id}/status`, { status });
      await mutate();
    } catch (e) {
      setActionError((e as ApiError).detail ?? "Could not update the tender.");
    }
  }

  const pageNo = Number(query.page ?? "1");
  const total = data?.total ?? 0;
  const first = total === 0 ? 0 : (pageNo - 1) * PAGE_SIZE + 1;
  const lastRow = data ? first + data.items.length - 1 : 0;

  return (
    <div className="space-y-4">
      <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-sm">
        <TenderFilters query={query} onApply={(c) => update(c)} />
      </div>

      <div role="tablist" className="flex flex-wrap gap-1">
        {TABS.map((s) => (
          <button
            key={s || "all"}
            role="tab"
            type="button"
            aria-selected={(query.status ?? "") === s}
            onClick={() => update({ status: s })}
            className={cx("rounded-full px-3 py-1 text-sm", (query.status ?? "") === s ? "bg-slate-900 text-white" : "bg-white text-slate-700 hover:bg-slate-100")}
          >
            {s ? STATUS_LABELS[s] : "All"}
          </button>
        ))}
      </div>

      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}
      {actionError && <ErrorPanel message={actionError} />}

      {!error && (
        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-sm">
            <thead className="bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
              <tr>
                <th className="px-3 py-2">Title</th>
                <th className="px-3 py-2">Portal</th>
                <th className="px-3 py-2">Closing</th>
                <th className="px-3 py-2 text-right">Value</th>
                <th className="px-3 py-2 text-right">EMD</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {data?.items.map((t) => (
                <tr key={t.id} className="align-top">
                  <td className="max-w-md px-3 py-2">
                    <Link href={`/tenders/${t.id}`} className="font-medium text-blue-800 hover:underline">
                      {t.title}
                    </Link>
                    <div className="mt-0.5 text-xs text-slate-500">{[t.reference_no, t.authority].filter(Boolean).join(" · ")}</div>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">{PORTAL_LABELS[t.portal]}</td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <ClosingBadge closingAt={t.closing_at} />
                    <div className="mt-0.5 text-xs text-slate-500">{t.closing_at ? formatIst(t.closing_at) : ""}</div>
                  </td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{formatInr(t.value_inr)}</td>
                  <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{formatInr(t.emd_inr)}</td>
                  <td className="px-3 py-2">
                    <StatusBadge status={t.status} />
                  </td>
                  <td className="whitespace-nowrap px-3 py-2">
                    <div className="flex gap-1">
                      {t.status === "new" && (
                        <Button variant="secondary" onClick={() => setStatus(t.id, "shortlisted")}>
                          Shortlist
                        </Button>
                      )}
                      {t.status !== "dropped" && (
                        <Button variant="ghost" onClick={() => setStatus(t.id, "dropped")}>
                          Drop
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data && data.items.length === 0 && <p className="p-6 text-center text-sm text-slate-500">No tenders match these filters.</p>}
          {isLoading && !data && <p className="p-6 text-center text-sm text-slate-500">Loading tenders…</p>}
        </div>
      )}

      {data && total > 0 && (
        <div className="flex items-center justify-between text-sm text-slate-600">
          <span>
            Showing {first}–{lastRow} of {total}
          </span>
          <div className="flex gap-2">
            <Button variant="secondary" disabled={pageNo <= 1} onClick={() => update({ page: String(pageNo - 1) }, false)}>
              Previous
            </Button>
            <Button variant="secondary" disabled={lastRow >= total} onClick={() => update({ page: String(pageNo + 1) }, false)}>
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
