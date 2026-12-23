"use client";

import { useId, useState } from "react";
import useSWR from "swr";
import { Badge, Card, CardSkeleton, EmptyState, ErrorPanel, Eyebrow, Select, TableShell, cx, tableClass } from "@/components/ui";
import { type ApiError, fetcher, useMe } from "@/lib/api";
import type { AiUsageReport, AiUsageRow } from "@/lib/types";

// The company's Claude usage (GET ai/usage, admins only): calls, tokens, time and estimated cost by operation.

export const DAY_OPTIONS = [7, 30, 90, 365] as const;

const usd = (v: string | number | null | undefined) => {
  const n = Number(v ?? 0);
  return `US$ ${(Number.isFinite(n) ? n : 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: n > 0 && n < 1 ? 4 : 2 })}`;
};
const count = (n: number) => n.toLocaleString("en-IN");
const seconds = (ms: number) => (ms < 60_000 ? `${(ms / 1000).toFixed(1)} s` : `${(ms / 60_000).toFixed(1)} min`);

const STATUS: Record<string, { label: string; tone: "green" | "blue" | "amber" | "red" | "grey" }> = {
  ok: { label: "Answered", tone: "green" },
  cached: { label: "Reused, no call", tone: "blue" },
  refused: { label: "Refused", tone: "amber" },
  cut_off: { label: "Cut off", tone: "amber" },
  error: { label: "Error", tone: "red" },
  budget: { label: "Over budget", tone: "red" },
};

type Totals = Omit<AiUsageRow, "operation" | "label" | "model" | "status" | "estimated_cost_usd"> & { cost: number };
const zero = (): Totals => ({ calls: 0, input_tokens: 0, output_tokens: 0, cache_read_tokens: 0, cache_write_tokens: 0, duration_ms: 0, cost: 0 });

function add(t: Totals, r: AiUsageRow): Totals {
  return {
    calls: t.calls + r.calls,
    input_tokens: t.input_tokens + r.input_tokens,
    output_tokens: t.output_tokens + r.output_tokens,
    cache_read_tokens: t.cache_read_tokens + r.cache_read_tokens,
    cache_write_tokens: t.cache_write_tokens + r.cache_write_tokens,
    duration_ms: t.duration_ms + r.duration_ms,
    cost: t.cost + Number(r.estimated_cost_usd || 0),
  };
}

/** Rows (one per operation, model and status) summed by operation, costliest first. */
export function byOperation(rows: AiUsageRow[]): { operation: string; label: string; totals: Totals; rows: AiUsageRow[] }[] {
  const groups = new Map<string, { operation: string; label: string; totals: Totals; rows: AiUsageRow[] }>();
  for (const r of rows) {
    const g = groups.get(r.operation) ?? { operation: r.operation, label: r.label, totals: zero(), rows: [] };
    g.totals = add(g.totals, r);
    g.rows.push(r);
    groups.set(r.operation, g);
  }
  return [...groups.values()].sort((a, b) => b.totals.cost - a.totals.cost || b.totals.calls - a.totals.calls);
}

function Figure({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="px-6 py-5">
      <Eyebrow>{label}</Eyebrow>
      <p className="mt-2 text-[1.4rem] font-medium leading-tight tracking-[-0.035em] text-ink tabular-nums">{value}</p>
      {note && <p className="mt-1 text-[12px] text-ink-3">{note}</p>}
    </div>
  );
}

function Report({ data }: { data: AiUsageReport }) {
  const totals = data.rows.reduce(add, zero());
  const groups = byOperation(data.rows);
  const budget = data.monthly_budget_usd;
  const spent = Number(data.month_to_date_usd || 0);
  const used = budget ? Math.min(100, Math.round((spent / budget) * 100)) : null;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 divide-y divide-line rounded-2xl border border-line bg-surface shadow-raised sm:grid-cols-4 sm:divide-x sm:divide-y-0">
        <Figure label={`Estimated cost, last ${data.days} days`} value={usd(data.total_estimated_cost_usd)} />
        <Figure label="Calls" value={count(totals.calls)} note={`${seconds(totals.duration_ms)} in total`} />
        <Figure
          label="Tokens in / out"
          value={`${count(totals.input_tokens)} / ${count(totals.output_tokens)}`}
          note={`Cache: ${count(totals.cache_read_tokens)} read, ${count(totals.cache_write_tokens)} written`}
        />
        <Figure
          label="This month"
          value={usd(data.month_to_date_usd)}
          note={budget ? `${used}% of the ${usd(budget)} monthly budget` : "No monthly budget set (AI_MONTHLY_BUDGET_USD)."}
        />
      </div>
      {used !== null && used >= 80 && (
        <p role="status" className={cx("text-[13px]", used >= 100 ? "text-bad" : "text-ink-2")}>
          {used >= 100 ? "The monthly AI budget is used up: AI features fail until next month or until the budget is raised." : "Over 80% of this month's AI budget is used."}
        </p>
      )}

      <TableShell>
        <table className={tableClass.table}>
          <thead className={tableClass.thead}>
            <tr>
              <th className={tableClass.th}>Operation</th>
              <th className={tableClass.th}>Model and outcome</th>
              <th className={cx(tableClass.th, "text-right")}>Calls</th>
              <th className={cx(tableClass.th, "text-right")}>Tokens in</th>
              <th className={cx(tableClass.th, "text-right")}>Tokens out</th>
              <th className={cx(tableClass.th, "text-right")}>Cache read / write</th>
              <th className={cx(tableClass.th, "text-right")}>Time</th>
              <th className={cx(tableClass.th, "text-right")}>Est. cost</th>
            </tr>
          </thead>
          <tbody className={tableClass.tbody}>
            {groups.map((g) => (
              <tr key={g.operation} className={cx(tableClass.tr, "align-top")}>
                <td className={tableClass.td}>
                  <p className="font-medium text-ink">{g.label}</p>
                  <p className="text-[12px] text-ink-3">{g.operation}</p>
                </td>
                <td className={tableClass.td}>
                  <ul className="space-y-1">
                    {g.rows.map((r) => {
                      const s = STATUS[r.status] ?? { label: r.status, tone: "grey" as const };
                      return (
                        <li key={`${r.model}:${r.status}`} className="flex flex-wrap items-center gap-1.5 text-[12.5px]">
                          <span className="text-ink-2">{r.model}</span>
                          <Badge tone={s.tone}>{s.label}</Badge>
                          <span className="tabular-nums text-ink-3">× {count(r.calls)}</span>
                        </li>
                      );
                    })}
                  </ul>
                </td>
                <td className={cx(tableClass.td, "text-right tabular-nums")}>{count(g.totals.calls)}</td>
                <td className={cx(tableClass.td, "text-right tabular-nums")}>{count(g.totals.input_tokens)}</td>
                <td className={cx(tableClass.td, "text-right tabular-nums")}>{count(g.totals.output_tokens)}</td>
                <td className={cx(tableClass.td, "text-right tabular-nums")}>
                  {count(g.totals.cache_read_tokens)} / {count(g.totals.cache_write_tokens)}
                </td>
                <td className={cx(tableClass.td, "text-right tabular-nums")}>{seconds(g.totals.duration_ms)}</td>
                <td className={cx(tableClass.td, "text-right tabular-nums")}>{usd(g.totals.cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </TableShell>
      <p className="text-[12px] text-ink-3">{data.note} No prompt or answer text is stored, only counts.</p>
    </div>
  );
}

/** Admins only (the backend refuses others): the report, with a choice of period. */
export function UsageReport() {
  const id = useId();
  const { data: me, error: meError } = useMe();
  const isAdmin = me?.role === "admin";
  const [days, setDays] = useState<number>(30);
  const { data, error, mutate, isLoading } = useSWR<AiUsageReport, ApiError>(isAdmin ? `ai/usage?days=${days}` : null, fetcher, { keepPreviousData: true });

  if (meError) return <ErrorPanel message={meError.detail} />;
  if (!me) return <CardSkeleton label="Loading AI usage" lines={4} />;
  if (!isAdmin) return <Card className="text-[13.5px] text-ink-2">Only admins can see AI usage.</Card>;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <label htmlFor={`${id}-days`} className="text-[13px] text-ink-2">
          Period
        </label>
        <Select id={`${id}-days`} className="w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {DAY_OPTIONS.map((d) => (
            <option key={d} value={d}>
              {d === 365 ? "Last year" : `Last ${d} days`}
            </option>
          ))}
        </Select>
        {isLoading && data && <span className="text-[12px] text-ink-3">Updating…</span>}
      </div>
      {error && <ErrorPanel message={error.detail} onRetry={() => mutate()} />}
      {!data && !error && <CardSkeleton label="Loading AI usage" lines={4} />}
      {data &&
        (data.rows.length === 0 ? (
          <TableShell>
            <EmptyState>No AI calls in the last {data.days} days.</EmptyState>
          </TableShell>
        ) : (
          <Report data={data} />
        ))}
    </div>
  );
}
