"use client";

import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { Badge, Button, Card, ErrorPanel, Eyebrow, Input, TableShell, smallLabelClass, tableClass, LinesSkeleton } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { DASH, formatInr, formatIst } from "@/lib/format";
import type { Analysis, AnalysisStatus, ExtractedItem, FileReading, Portal, Reading } from "@/lib/types";
import { SourceButton } from "./SourceButton";

export const FIELD_LABELS: Record<string, string> = {
  value_inr: "Tender value",
  emd_inr: "EMD",
  tender_fee_inr: "Tender fee",
  closing_at: "Bid closing",
  opening_at: "Bid opening",
  bid_validity_days: "Bid validity",
  work_period_days: "Period of work",
};
const FIELD_ORDER = Object.keys(FIELD_LABELS);
const ACTIVE: AnalysisStatus[] = ["queued", "running"];

export function formatItemValue(item: ExtractedItem): string {
  const v = item.value;
  if (!v) return DASH;
  if (v.inr !== undefined) return formatInr(v.inr);
  if (v.at !== undefined) return formatIst(v.at);
  if (v.days !== undefined) return `${v.days} days`;
  return DASH;
}

function statusText(a: Analysis): string {
  if (a.status === "queued") return "Waiting to start…";
  if (a.status === "running") {
    if (a.step === "ocr") return a.message ?? "Reading scanned pages…";
    if (a.step === "extract") return "Finding values and requirements…";
    return "Reading the files…";
  }
  return `Read on ${formatIst(a.finished_at)}. ${a.message ?? ""}`.trim();
}

function fileLine(f: FileReading): string {
  if (f.status === null) return `${f.filename}: not read yet`;
  if (f.status === "unsupported" || f.status === "failed") return `${f.filename}: ${f.message ?? "can't be read"}`;
  const ocr = f.ocr_pages_done > 0 ? `, ${f.ocr_pages_done} read by OCR` : "";
  const note = f.message ? `. ${f.message}` : "";
  return `${f.filename}: ${f.page_count} pages${ocr}${note}`;
}

// With no tender documents there is nothing to read, so the panel says how to get them in rather than offering a
// button that could only fail. Each tender-document upload starts the reading by itself, a few seconds later.
function nothingToRead(portal?: Portal): string {
  const upload = "Upload this tender's documents in the Documents panel, and reading starts by itself a few seconds after each upload.";
  if (portal === "gem") {
    return "Nothing to read yet. GeM gives no documents to download automatically: Download the bid document with the button at the top of the page, then upload it in the Documents panel, and reading starts by itself.";
  }
  return `Nothing to read yet. ${upload}`;
}

export function ReadingPanel({
  tenderId,
  portal,
  onChanged,
  pollMs = 3000,
}: {
  tenderId: string;
  portal?: Portal;
  onChanged?: () => void;
  pollMs?: number;
}) {
  const base = `tenders/${encodeURIComponent(tenderId)}`;
  // A new function each render: SWR re-checks the interval whenever the data changes, so polling
  // starts as soon as a reading is queued and stops when it ends.
  const { data, error, mutate } = useSWR<Reading, ApiError>(`${base}/analysis`, fetcher, {
    refreshInterval: (latest?: Reading) => (latest?.analysis && ACTIVE.includes(latest.analysis.status) ? pollMs : 0),
  });
  const { mutate: mutateKey } = useSWRConfig();
  const [actionError, setActionError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const previous = useRef<AnalysisStatus | null | undefined>(undefined);

  const status = data?.analysis?.status ?? null;
  useEffect(() => {
    if (data === undefined) return;
    const before = previous.current;
    previous.current = status;
    if (status === "done" && before && ACTIVE.includes(before)) {
      onChanged?.(); // the tender's fields and status were filled in
      void mutateKey(`${base}/checklist`);
    }
  }, [data, status, base, onChanged, mutateKey]);

  async function start() {
    setActionError(null);
    setStarting(true);
    try {
      const analysis = await apiSend<Analysis>("POST", `${base}/analysis`);
      await mutate((d) => (d ? { ...d, analysis } : d), { revalidate: false });
    } catch (e) {
      setActionError((e as ApiError).detail);
    } finally {
      setStarting(false);
    }
  }

  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;

  const items = data?.items ?? [];
  const fields = items
    .filter((i) => i.kind === "field")
    .sort((a, b) => FIELD_ORDER.indexOf(a.field_key ?? "") - FIELD_ORDER.indexOf(b.field_key ?? ""));
  const analysis = data?.analysis ?? null;

  return (
    <Card className="space-y-6 sm:p-7">
      <Eyebrow as="h2">Reading the documents</Eyebrow>
      {!data ? (
        <LinesSkeleton label="Loading what was read" lines={5} />
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3">
            {analysis === null && data.files.length === 0 ? (
              <p className="max-w-prose text-[13.5px] leading-relaxed text-ink-2">{nothingToRead(portal)}</p>
            ) : analysis === null ? (
              <p className="text-[13.5px] text-ink-2">The documents have not been read yet.</p>
            ) : analysis.status === "failed" ? null : (
              <p role="status" className="text-[13.5px] leading-relaxed text-ink-2">
                {statusText(analysis)}
              </p>
            )}
            {analysis === null && data.files.length > 0 && (
              <Button onClick={start} disabled={starting}>
                Read documents
              </Button>
            )}
            {analysis?.status === "done" && (
              <Button variant="secondary" size="sm" onClick={start} disabled={starting}>
                Read again
              </Button>
            )}
          </div>
          {analysis?.status === "failed" && (
            <div className="space-y-3">
              <ErrorPanel message={analysis.message ?? "Reading failed."} />
              <Button variant="secondary" size="sm" onClick={start} disabled={starting}>
                Try again
              </Button>
            </div>
          )}
          {actionError && <ErrorPanel message={actionError} />}

          {data.files.length > 0 && (
            <ul aria-label="Files read" className="space-y-1 text-[12.5px] text-ink-3">
              {data.files.map((f) => (
                <li key={f.tender_file_id} className="break-words">
                  {fileLine(f)}
                </li>
              ))}
            </ul>
          )}

          {fields.length > 0 && (
            <div className="space-y-3">
              <h3 className={smallLabelClass}>Values found</h3>
              <TableShell>
                <table aria-label="Values found" className={tableClass.table}>
                  <tbody className={tableClass.tbody}>
                    {fields.map((item) => (
                      <ValueRow
                        key={item.id}
                        item={item}
                        itemUrl={`${base}/items/${encodeURIComponent(item.id)}`}
                        onSaved={async () => {
                          await mutate();
                          onChanged?.(); // a value read from the documents may have filled the tender
                        }}
                      />
                    ))}
                  </tbody>
                </table>
              </TableShell>
            </div>
          )}

          <ItemList
            title="Eligibility"
            kind="eligibility"
            noun="criterion"
            items={items.filter((i) => i.kind === "eligibility")}
            itemsUrl={`${base}/items`}
            onSaved={() => mutate()}
          />
          <ItemList
            title="Annexures and forms"
            kind="annexure"
            noun="annexure"
            items={items.filter((i) => i.kind === "annexure")}
            itemsUrl={`${base}/items`}
            onSaved={() => mutate()}
          />
        </>
      )}
    </Card>
  );
}

type ValueKind = "money" | "date" | "days";

function valueKind(fieldKey: string | null): ValueKind {
  if (fieldKey?.endsWith("_at")) return "date";
  if (fieldKey?.endsWith("_days")) return "days";
  return "money";
}

/** The value as the editor shows it: plain rupees, an IST date-time-local string, or a day count. */
function draftOf(item: ExtractedItem): string {
  const v = item.value;
  if (v?.inr !== undefined) return String(Number(v.inr));
  if (v?.at !== undefined) {
    const d = new Date(v.at);
    return Number.isNaN(d.getTime()) ? "" : new Date(d.getTime() + 5.5 * 3600_000).toISOString().slice(0, 16);
  }
  if (v?.days !== undefined) return String(v.days);
  return "";
}

function ValueRow({ item, itemUrl, onSaved }: { item: ExtractedItem; itemUrl: string; onSaved: () => Promise<unknown> }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const label = FIELD_LABELS[item.field_key ?? ""] ?? item.field_key ?? "Value";
  const kind = valueKind(item.field_key);

  async function run(action: () => Promise<unknown>) {
    setProblem(null);
    try {
      await action();
      await onSaved();
      return true;
    } catch (e) {
      setProblem((e as ApiError).detail);
      return false;
    }
  }

  async function save() {
    const value = kind === "money" ? { inr: draft.trim() } : kind === "date" ? { at: draft } : { days: Number(draft) };
    if (await run(() => apiSend("PATCH", itemUrl, { value }))) setEditing(false);
  }

  async function remove() {
    if (!window.confirm("Remove this value? It stays on record.")) return;
    await run(() => apiSend("DELETE", itemUrl));
  }

  return (
    <tr className="align-top">
      <th scope="row" className="whitespace-nowrap px-4 py-3 text-left text-[13px] font-medium text-ink-2">
        {label}
      </th>
      <td className="px-4 py-3">
        {editing ? (
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
            <Input
              aria-label={`Edit ${label}`}
              type={kind === "date" ? "datetime-local" : kind === "days" ? "number" : "text"}
              inputMode={kind === "money" ? "decimal" : undefined}
              min={kind === "days" ? 0 : undefined}
              className="sm:w-56"
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
            />
            <div className="flex gap-1.5">
              <Button size="sm" onClick={save} disabled={!draft.trim()}>
                Save
              </Button>
              <Button variant="ghost" size="sm" onClick={() => setEditing(false)}>
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium tabular-nums text-ink">{formatItemValue(item)}</span>
            {item.differs_from_portal && <Badge tone="amber">Differs from portal</Badge>}
            {item.needs_review && <Badge tone="amber">Check</Badge>}
            {item.user_edited && <Badge tone="grey">Edited</Badge>}
          </div>
        )}
        {problem && <p className="mt-1.5 text-[12.5px] text-red-700">{problem}</p>}
      </td>
      <td className="px-4 py-3">
        <SourceButton file={item.file} page={item.page} snippet={item.snippet} />
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-right">
        {!editing && (
          <div className="flex justify-end gap-1.5">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setDraft(draftOf(item));
                setEditing(true);
              }}
            >
              Edit
            </Button>
            <Button variant="ghost" size="sm" className="hover:bg-red-50 hover:text-bad" onClick={remove}>
              Remove
            </Button>
          </div>
        )}
      </td>
    </tr>
  );
}

function ItemList({
  title,
  kind,
  noun,
  items,
  itemsUrl,
  onSaved,
}: {
  title: string;
  kind: "eligibility" | "annexure";
  noun: string;
  items: ExtractedItem[];
  itemsUrl: string;
  onSaved: () => Promise<unknown>;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [adding, setAdding] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const addId = useId();

  async function run(action: () => Promise<unknown>) {
    setProblem(null);
    try {
      await action();
      await onSaved();
      return true;
    } catch (e) {
      setProblem((e as ApiError).detail);
      return false;
    }
  }

  async function save(item: ExtractedItem) {
    if (await run(() => apiSend("PATCH", `${itemsUrl}/${encodeURIComponent(item.id)}`, { text: draft }))) setEditing(null);
  }

  async function remove(item: ExtractedItem) {
    if (!window.confirm("Remove this item? It stays on record.")) return;
    await run(() => apiSend("DELETE", `${itemsUrl}/${encodeURIComponent(item.id)}`));
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!adding.trim()) return;
    if (await run(() => apiSend("POST", itemsUrl, { kind, text: adding.trim() }))) setAdding("");
  }

  return (
    <div className="space-y-3 border-t border-line-soft pt-5">
      <h3 className={smallLabelClass}>{title}</h3>
      {items.length === 0 ? (
        <p className="text-[13px] text-ink-3">None found.</p>
      ) : (
        <ul aria-label={title} className="divide-y divide-line-soft">
          {items.map((item) => (
            <li key={item.id} className="space-y-2 py-3">
              {editing === item.id ? (
                <div className="flex flex-col gap-2 sm:flex-row">
                  <Input aria-label={`Edit ${noun}`} value={draft} onChange={(e) => setDraft(e.target.value)} />
                  <div className="flex gap-1.5">
                    <Button size="sm" onClick={() => save(item)} disabled={!draft.trim()}>
                      Save
                    </Button>
                    <Button variant="ghost" size="sm" onClick={() => setEditing(null)}>
                      Cancel
                    </Button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0 flex-1 space-y-1">
                    <p className="break-words text-[14px] leading-snug text-ink">{item.text}</p>
                    <div className="flex flex-wrap items-center gap-2">
                      {item.source === "user" && <Badge tone="grey">Added by you</Badge>}
                      {item.source === "ai" && <Badge tone="blue">AI</Badge>}
                      {item.user_edited && item.source !== "user" && <Badge tone="grey">Edited</Badge>}
                      <SourceButton file={item.file} page={item.page} snippet={item.snippet} />
                    </div>
                  </div>
                  <div className="flex gap-1.5">
                    <Button
                      variant="secondary"
                      size="sm"
                      onClick={() => {
                        setEditing(item.id);
                        setDraft(item.text);
                      }}
                    >
                      Edit
                    </Button>
                    <Button variant="ghost" size="sm" className="hover:bg-red-50 hover:text-bad" onClick={() => remove(item)}>
                      Remove
                    </Button>
                  </div>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={add} className="flex flex-col gap-2 sm:flex-row">
        <label htmlFor={addId} className="sr-only">
          {`New ${noun}`}
        </label>
        <Input id={addId} value={adding} onChange={(e) => setAdding(e.target.value)} placeholder={`Add a ${noun} the rules missed`} />
        <Button type="submit" variant="secondary" disabled={!adding.trim()}>
          {`Add ${noun}`}
        </Button>
      </form>
      {problem && <ErrorPanel message={problem} />}
    </div>
  );
}
