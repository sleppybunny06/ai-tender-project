"use client";

import { type FormEvent, useId, useState } from "react";
import useSWR from "swr";
import { Button, Card, ErrorPanel, Input, Select } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { PORTAL_LABELS } from "@/lib/labels";
import type { Portal, WatchItem, WatchKind } from "@/lib/types";

const NIC_PORTALS: Portal[] = ["cppp", "jharkhand"];

export function WatchlistEditor() {
  const { data, error, mutate } = useSWR<WatchItem[], ApiError>("watchlist", fetcher);
  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!data) return <p className="text-sm text-slate-500">Loading the watch list…</p>;

  const of = (kind: WatchKind) => data.filter((i) => i.kind === kind);
  const refresh = () => mutate();

  return (
    <div className="space-y-4">
      {of("keyword").length === 0 && (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          No keywords yet. The CPPP and Jharkhand crawls only follow the organisations listed below.
        </div>
      )}
      <Section
        title="Keywords"
        help="Tenders whose title contains any keyword are picked up from GeM, CPPP and Jharkhand."
        kind="keyword"
        inputLabel="New keyword"
        items={of("keyword")}
        onChange={refresh}
      />
      <Section
        title="GeM categories"
        help="Optional: only keep GeM bids in these categories."
        kind="gem_category"
        inputLabel="New GeM category"
        items={of("gem_category")}
        onChange={refresh}
      />
      <Section
        title="Organisations (CPPP / Jharkhand)"
        help="Every tender from these organisations is picked up, whatever the keywords."
        kind="nic_org"
        inputLabel="New organisation"
        items={of("nic_org")}
        onChange={refresh}
        withPortal
      />
    </div>
  );
}

function Section(props: {
  title: string;
  help: string;
  kind: WatchKind;
  inputLabel: string;
  items: WatchItem[];
  onChange: () => void;
  withPortal?: boolean;
}) {
  const headingId = useId();
  const [value, setValue] = useState("");
  const [portal, setPortal] = useState<Portal>("jharkhand");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: FormEvent) {
    e.preventDefault();
    const trimmed = value.trim();
    if (!trimmed) return;
    setBusy(true);
    setError(null);
    try {
      await apiSend("POST", "watchlist", { kind: props.kind, ...(props.withPortal ? { portal } : {}), value: trimmed });
      setValue("");
      props.onChange();
    } catch (err) {
      const apiErr = err as ApiError;
      setError(apiErr.status === 409 ? "Already on the watch list." : apiErr.detail);
    } finally {
      setBusy(false);
    }
  }

  async function remove(item: WatchItem) {
    setError(null);
    try {
      await apiSend("DELETE", `watchlist/${item.id}`);
      props.onChange();
    } catch (err) {
      setError((err as ApiError).detail);
    }
  }

  return (
    <Card>
      <section aria-labelledby={headingId} className="space-y-3">
        <div>
          <h2 id={headingId} className="text-sm font-semibold text-slate-900">
            {props.title}
          </h2>
          <p className="text-xs text-slate-500">{props.help}</p>
        </div>
        <ul className="flex flex-wrap gap-2">
          {props.items.map((item) => (
            <li key={item.id} className="flex items-center gap-1 rounded-full bg-slate-100 py-0.5 pl-3 pr-1 text-sm text-slate-800">
              <span>
                {item.value}
                {item.portal && <span className="text-slate-500"> · {PORTAL_LABELS[item.portal as Portal] ?? item.portal}</span>}
              </span>
              <button
                type="button"
                aria-label={`Remove ${item.value}`}
                onClick={() => remove(item)}
                className="rounded-full px-1.5 text-slate-500 hover:bg-slate-200 hover:text-slate-900"
              >
                ✕
              </button>
            </li>
          ))}
          {props.items.length === 0 && <li className="text-sm text-slate-400">None yet</li>}
        </ul>
        <form onSubmit={add} className="flex flex-wrap gap-2">
          {props.withPortal && (
            <Select aria-label="Portal" value={portal} onChange={(e) => setPortal(e.target.value as Portal)}>
              {NIC_PORTALS.map((p) => (
                <option key={p} value={p}>
                  {PORTAL_LABELS[p]}
                </option>
              ))}
            </Select>
          )}
          <Input aria-label={props.inputLabel} className="max-w-xs" value={value} onChange={(e) => setValue(e.target.value)} />
          <Button type="submit" variant="secondary" disabled={busy}>
            Add
          </Button>
        </form>
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
      </section>
    </Card>
  );
}
