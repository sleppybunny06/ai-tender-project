"use client";

import { type FormEvent, useEffect, useState } from "react";
import { Button, Input, Select } from "@/components/ui";
import { PORTAL_LABELS } from "@/lib/labels";
import type { TenderQuery } from "./query";

type TextKey = "q" | "authority" | "closing_to" | "value_min" | "value_max";
const TEXT_KEYS: TextKey[] = ["q", "authority", "closing_to", "value_min", "value_max"];

/** Text filters apply on Enter or Apply; the portal select and "include closed" apply at once. */
export function TenderFilters({ query, onApply }: { query: TenderQuery; onApply: (changes: TenderQuery) => void }) {
  const [draft, setDraft] = useState<Record<TextKey, string>>(() => pick(query));
  useEffect(() => setDraft(pick(query)), [query]);

  function submit(e: FormEvent) {
    e.preventDefault();
    onApply(draft);
  }
  const text = (key: TextKey) => ({
    value: draft[key],
    onChange: (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [key]: e.target.value })),
  });

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6 lg:items-end">
      <label className="lg:col-span-2">
        <span className="mb-1 block text-xs font-medium text-slate-600">Search</span>
        <Input aria-label="Search" placeholder="Title, reference or authority" {...text("q")} />
      </label>
      <label>
        <span className="mb-1 block text-xs font-medium text-slate-600">Portal</span>
        <Select aria-label="Portal" className="w-full" value={query.portal ?? ""} onChange={(e) => onApply({ ...draft, portal: e.target.value })}>
          <option value="">All portals</option>
          {Object.entries(PORTAL_LABELS).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
        </Select>
      </label>
      <label>
        <span className="mb-1 block text-xs font-medium text-slate-600">Authority</span>
        <Input aria-label="Authority" {...text("authority")} />
      </label>
      <label>
        <span className="mb-1 block text-xs font-medium text-slate-600">Closing before</span>
        <Input aria-label="Closing before" type="date" {...text("closing_to")} />
      </label>
      <div className="flex gap-2">
        <label className="flex-1">
          <span className="mb-1 block text-xs font-medium text-slate-600">Min value (₹)</span>
          <Input aria-label="Min value (₹)" inputMode="numeric" {...text("value_min")} />
        </label>
        <label className="flex-1">
          <span className="mb-1 block text-xs font-medium text-slate-600">Max value (₹)</span>
          <Input aria-label="Max value (₹)" inputMode="numeric" {...text("value_max")} />
        </label>
      </div>
      <div className="flex items-center gap-4 lg:col-span-6">
        <Button type="submit">Apply</Button>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            aria-label="Include closed tenders"
            checked={query.include_closed === "1"}
            onChange={(e) => onApply({ ...draft, include_closed: e.target.checked ? "1" : "" })}
          />
          Include closed tenders
        </label>
      </div>
    </form>
  );
}

function pick(query: TenderQuery): Record<TextKey, string> {
  return Object.fromEntries(TEXT_KEYS.map((k) => [k, query[k] ?? ""])) as Record<TextKey, string>;
}
