"use client";

import { type FormEvent, useId, useState } from "react";
import useSWR from "swr";
import { Button, Card, ErrorPanel, Input, Notice, SectionTitle, Select, CardSkeleton } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { PORTAL_LABELS } from "@/lib/labels";
import type { Portal, WatchItem, WatchKind } from "@/lib/types";

const NIC_PORTALS: Portal[] = ["cppp", "jharkhand"];

export function WatchlistEditor() {
  const { data, error, mutate } = useSWR<WatchItem[], ApiError>("watchlist", fetcher);
  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!data) return <CardSkeleton label="Loading the watch list" lines={5} />;

  const of = (kind: WatchKind) => data.filter((i) => i.kind === kind);
  const refresh = () => mutate();

  return (
    <div className="space-y-6">
      {of("keyword").length === 0 && <Notice>No keywords yet. The CPPP and Jharkhand crawls only follow the organisations listed below.</Notice>}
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
    <Card className="sm:p-7">
      <section aria-labelledby={headingId} className="grid grid-cols-1 gap-6 lg:grid-cols-[280px_minmax(0,1fr)] lg:gap-12">
        <SectionTitle id={headingId} title={props.title} description={props.help} />
        <div className="space-y-5">
          <ul className="flex flex-wrap gap-2">
            {props.items.map((item) => (
              <li key={item.id} className="flex items-center gap-1 rounded-full border border-line bg-surface py-1 pl-3 pr-1 text-[13px] text-ink">
                <span>
                  {item.value}
                  {item.portal && <span className="text-ink-3"> · {PORTAL_LABELS[item.portal as Portal] ?? item.portal}</span>}
                </span>
                <button
                  type="button"
                  aria-label={`Remove ${item.value}`}
                  onClick={() => remove(item)}
                  className="grid h-5 w-5 place-items-center rounded-full text-ink-3 transition-colors hover:bg-muted hover:text-ink"
                >
                  <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" className="h-3 w-3">
                    <path d="m4.5 4.5 7 7M11.5 4.5l-7 7" />
                  </svg>
                </button>
              </li>
            ))}
            {props.items.length === 0 && <li className="py-1 text-[13px] text-ink-3">None yet</li>}
          </ul>
          <form onSubmit={add} className="flex flex-wrap gap-2 border-t border-line-soft pt-5">
            {props.withPortal && (
              <Select aria-label="Portal" value={portal} onChange={(e) => setPortal(e.target.value as Portal)}>
                {NIC_PORTALS.map((p) => (
                  <option key={p} value={p}>
                    {PORTAL_LABELS[p]}
                  </option>
                ))}
              </Select>
            )}
            <Input aria-label={props.inputLabel} placeholder={props.inputLabel} className="max-w-xs" value={value} onChange={(e) => setValue(e.target.value)} />
            <Button type="submit" variant="secondary" disabled={busy}>
              Add
            </Button>
          </form>
          {error && (
            <p role="alert" className="text-[13px] text-red-700">
              {error}
            </p>
          )}
        </div>
      </section>
    </Card>
  );
}
