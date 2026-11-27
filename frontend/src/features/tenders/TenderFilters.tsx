"use client";

import { type FormEvent, useState } from "react";
import { Button, Input, Select, smallLabelClass } from "@/components/ui";
import { PORTAL_LABELS } from "@/lib/labels";
import type { TenderQuery } from "./query";

type TextKey = "q" | "authority" | "closing_to" | "value_min" | "value_max";
const TEXT_KEYS: TextKey[] = ["q", "authority", "closing_to", "value_min", "value_max"];

/** Text filters apply on Enter or Apply; the portal select and "include closed" apply at once. */
export function TenderFilters({ query, onApply }: { query: TenderQuery; onApply: (changes: TenderQuery) => void }) {
  const [draft, setDraft] = useState<Record<TextKey, string>>(() => pick(query));
  // When the applied query changes (Apply, a tab, the URL), reset the draft to it. Done during render
  // rather than in an effect, so the form never paints once with the old text.
  const [shown, setShown] = useState(query);
  if (shown !== query) {
    setShown(query);
    setDraft(pick(query));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    onApply(draft);
  }
  const text = (key: TextKey) => ({
    value: draft[key],
    onChange: (e: { target: { value: string } }) => setDraft((d) => ({ ...d, [key]: e.target.value })),
  });

  return (
    <form onSubmit={submit} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-6 lg:items-end">
      <label className="lg:col-span-2">
        <span className={smallLabelClass}>Search</span>
        <span className="relative block">
          <svg
            aria-hidden
            viewBox="0 0 16 16"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            strokeLinecap="round"
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-3"
          >
            <circle cx="7" cy="7" r="4.75" />
            <path d="m10.5 10.5 3 3" />
          </svg>
          <Input aria-label="Search" placeholder="Title, reference or authority" className="pl-9" {...text("q")} />
        </span>
      </label>
      <label>
        <span className={smallLabelClass}>Portal</span>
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
        <span className={smallLabelClass}>Authority</span>
        <Input aria-label="Authority" {...text("authority")} />
      </label>
      <label>
        <span className={smallLabelClass}>Closing before</span>
        <Input aria-label="Closing before" type="date" {...text("closing_to")} />
      </label>
      <div className="flex gap-2">
        <label className="min-w-0 flex-1">
          <span className={smallLabelClass}>Min value (₹)</span>
          <Input aria-label="Min value (₹)" inputMode="numeric" {...text("value_min")} />
        </label>
        <label className="min-w-0 flex-1">
          <span className={smallLabelClass}>Max value (₹)</span>
          <Input aria-label="Max value (₹)" inputMode="numeric" {...text("value_max")} />
        </label>
      </div>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-3 border-t border-line-soft pt-4 sm:col-span-2 lg:col-span-6">
        <Button type="submit">Apply</Button>
        <label className="flex cursor-pointer items-center gap-2 text-[13.5px] text-ink-2 hover:text-ink">
          <input
            type="checkbox"
            aria-label="Include closed tenders"
            className="h-4 w-4 cursor-pointer rounded accent-ink"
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
