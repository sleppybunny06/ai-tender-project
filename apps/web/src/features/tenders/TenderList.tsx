"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { ClosingBadge, StatusBadge } from "@/components/badges";
import { Tabs } from "@/components/Tabs";
import { Badge, Button, Card, EmptyState, ErrorPanel, Select, TableShell, cx, tableClass, TableSkeleton } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { formatInr, formatIst } from "@/lib/format";
import { rememberTenderList } from "@/lib/lastList";
import { PORTAL_LABELS, STATUS_LABELS } from "@/lib/labels";
import type { TenderPage, TenderStatus } from "@/lib/types";
import { TenderFilters } from "./TenderFilters";
import { PAGE_SIZE, type TenderQuery, buildTenderQuery, parseQuery, toUrlQuery } from "./query";

const TABS: (TenderStatus | "")[] = ["", "new", "shortlisted", "documents_received", "analysed", "dropped"];

export function TenderList({ initialQuery, onQueryChange }: { initialQuery: string; onQueryChange: (qs: string) => void }) {
  const [query, setQuery] = useState<TenderQuery>(() => parseQuery(initialQuery));
  const [actionError, setActionError] = useState<string | null>(null);
  // Follow URL changes made outside this component (nav link, Back button). Our own updates already
  // match the URL, so they don't loop. Done during render rather than in an effect, so the old list
  // never paints for a frame after the URL moves.
  const [seenUrl, setSeenUrl] = useState(initialQuery);
  if (seenUrl !== initialQuery) {
    setSeenUrl(initialQuery);
    const fromUrl = parseQuery(initialQuery);
    if (toUrlQuery(query) !== toUrlQuery(fromUrl)) setQuery(fromUrl);
  }
  // Remember this exact list (filters, page) for the breadcrumb and back link on a tender's page.
  useEffect(() => rememberTenderList(toUrlQuery(query)), [query]);
  // The "now" used for open-tenders-only is fixed per query, so SWR keeps a stable key.
  const key = useMemo(() => `tenders?${buildTenderQuery(query)}`, [query]);
  const { data, error, isLoading, isValidating, mutate } = useSWR<TenderPage, ApiError>(key, fetcher, { keepPreviousData: true });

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
    <div className="space-y-6">
      <Card className="p-5">
        <TenderFilters query={query} onApply={(c) => update(c)} />
      </Card>

      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs
          label="Tender stage"
          items={TABS.map((s) => ({ value: s, label: s ? STATUS_LABELS[s] : "All" }))}
          value={query.status ?? ""}
          onChange={(s) => update({ status: s })}
        />
        <label className="flex items-center gap-2">
          <span className="text-[13px] text-ink-2">Sort</span>
          <Select aria-label="Sort" className="w-auto" value={query.sort ?? ""} onChange={(e) => update({ sort: e.target.value })}>
            <option value="">Closing soonest</option>
            <option value="relevance">Best match (AI)</option>
          </Select>
        </label>
      </div>

      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}
      {actionError && <ErrorPanel message={actionError} />}

      {!error && (
        // While a new tab or filter loads, the previous rows stay but dim, so the change is visible.
        <div className={cx("transition-opacity duration-200", isValidating && data ? "opacity-55" : "opacity-100")} aria-busy={isValidating}>
        <TableShell>
          <table className={tableClass.table}>
            <thead className={tableClass.thead}>
              <tr>
                <th className={tableClass.th}>Title</th>
                <th className={tableClass.th}>Portal</th>
                <th className={tableClass.th}>Closing</th>
                <th className={cx(tableClass.th, "text-right")}>Value</th>
                <th className={cx(tableClass.th, "text-right")}>EMD</th>
                <th className={tableClass.th}>Status</th>
                <th className={tableClass.th}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody className={tableClass.tbody}>
              {data?.items.map((t) => (
                <tr key={t.id} className={cx(tableClass.tr, "align-top")}>
                  <td className={cx(tableClass.td, "min-w-[18rem] max-w-md")}>
                    <Link
                      href={`/tenders/${t.id}`}
                      className="font-medium leading-snug tracking-[-0.01em] text-ink decoration-ink-3 underline-offset-4 hover:underline"
                    >
                      {t.title}
                    </Link>
                    <div className="mt-1 text-[12.5px] leading-relaxed text-ink-2">{[t.reference_no, t.authority].filter(Boolean).join(" · ")}</div>
                    {t.ai?.relevance && (
                      <div className="mt-1.5" title={t.ai.relevance.reason}>
                        <Badge tone={t.ai.relevance.score >= 80 ? "green" : t.ai.relevance.score >= 50 ? "blue" : "grey"}>
                          Match {t.ai.relevance.score}
                        </Badge>
                      </div>
                    )}
                  </td>
                  <td className={cx(tableClass.td, "whitespace-nowrap text-ink-2")}>{PORTAL_LABELS[t.portal]}</td>
                  <td className={cx(tableClass.td, "whitespace-nowrap")}>
                    <ClosingBadge closingAt={t.closing_at} />
                    <div className="mt-1.5 text-[12px] text-ink-3">{t.closing_at ? formatIst(t.closing_at) : ""}</div>
                  </td>
                  <td className={cx(tableClass.td, "whitespace-nowrap text-right tabular-nums text-ink")}>{formatInr(t.value_inr)}</td>
                  <td className={cx(tableClass.td, "whitespace-nowrap text-right tabular-nums text-ink-2")}>{formatInr(t.emd_inr)}</td>
                  <td className={tableClass.td}>
                    <StatusBadge status={t.status} />
                  </td>
                  <td className={cx(tableClass.td, "whitespace-nowrap")}>
                    <div className="flex justify-end gap-1.5">
                      {t.status === "new" && (
                        <Button variant="secondary" size="sm" onClick={() => setStatus(t.id, "shortlisted")}>
                          Shortlist
                        </Button>
                      )}
                      {t.status !== "dropped" && (
                        <Button variant="ghost" size="sm" onClick={() => setStatus(t.id, "dropped")}>
                          Drop
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {data && data.items.length === 0 && <EmptyState>No tenders match these filters.</EmptyState>}
          {isLoading && !data && <TableSkeleton label="Loading tenders" rows={8} cols={6} />}
        </TableShell>
        </div>
      )}

      {data && total > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 text-[13px] text-ink-2">
          <span className="tabular-nums">
            Showing {first}–{lastRow} of {total}
          </span>
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" disabled={pageNo <= 1} onClick={() => update({ page: String(pageNo - 1) }, false)}>
              Previous
            </Button>
            <Button variant="secondary" size="sm" disabled={lastRow >= total} onClick={() => update({ page: String(pageNo + 1) }, false)}>
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
