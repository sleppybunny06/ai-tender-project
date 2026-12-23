"use client";

import Link from "next/link";
import { type ReactNode, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Input, LinesSkeleton, Select, cx } from "@/components/ui";
import { type ApiError, apiDownload, apiSend, fetcher } from "@/lib/api";
import { PdfView, fileName } from "@/features/drafting/BidDocuments";
import type { LibraryDocument } from "@/lib/types";
import { StepTracker } from "./StepTracker";
import type { Annexure, AnnexureItem, AnnexureProblem, Director, ExperienceEntry, ItemKind } from "./types";
import { isBusy } from "./types";

type Profile = { directors?: Director[]; experience?: ExperienceEntry[]; signatory_name?: string | null };

const GROUPS: { kind: ItemKind; title: string }[] = [
  { kind: "field", title: "Fields" },
  { kind: "table", title: "Tables" },
  { kind: "declaration", title: "Declarations" },
  { kind: "attachment", title: "Attachments" },
  { kind: "signature", title: "Signature" },
];

/** Where a value came from, in words a reviewer can check. */
export function sourceText(item: AnnexureItem): string {
  if (item.state === "not_applicable") return "Marked not applicable";
  const s = item.source;
  if (!s || item.value === null || item.value === undefined || item.value === "") return "Needs your input";
  if (s.type === "person") return "Typed by you";
  if (s.document) return `From ${s.document.doc_type || s.document.title || "a Library document"}${s.document.page ? `, page ${s.document.page}` : ""}`;
  if (s.type === "profile") return "From the Company page";
  if (s.type === "director") return "From the director chosen to sign";
  if (s.type === "tender") return "From the tender";
  if (s.type === "today") return "Today's date";
  return "Matched";
}

/** One annexure: progress, problems, every item with its value and source, and the filled document. */
export function AnnexureReview({ id }: { id: string }) {
  const key = `annexures/${encodeURIComponent(id)}`;
  const { data, error, mutate } = useSWR<Annexure, ApiError>(key, fetcher, {
    refreshInterval: (latest) => (latest && isBusy(latest) ? 3000 : 0),
  });
  const { data: profile } = useSWR<Profile, ApiError>("company/profile", fetcher);
  const [busy, setBusy] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [final, setFinal] = useState(false);

  async function run(label: string, fn: () => Promise<Annexure | void>) {
    setBusy(label);
    setActionError(null);
    try {
      const next = await fn();
      if (next) await mutate(next, { revalidate: false });
    } catch (e) {
      setActionError((e as ApiError).detail);
    } finally {
      setBusy(null);
    }
  }
  const patchItem = (item: AnnexureItem, body: Record<string, unknown>) =>
    run(`item:${item.id}`, () => apiSend<Annexure>("PATCH", `${key}/items/${encodeURIComponent(item.id)}`, body));

  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!data) {
    return (
      <Card className="sm:p-7">
        <LinesSkeleton label="Loading the annexure" lines={6} />
      </Card>
    );
  }

  const a = data;
  const working = isBusy(a) && a.steps.some((s) => s.state === "running");
  const download = (format: "pdf" | "docx") =>
    run(format, () => apiDownload(`bid-documents/${encodeURIComponent(a.bid_document_id ?? "")}/file?format=${format}`, fileName(a.title, format)));
  const fillAgain = () => run("fill", () => apiSend<Annexure>("POST", `${key}/fill`));
  const signer = a.signatory.kind === "director" ? `director:${a.signatory.index ?? 0}` : "profile";
  const chooseSigner = (value: string) =>
    run("signatory", () =>
      apiSend<Annexure>("PATCH", key, {
        signatory: value === "profile" ? { kind: "profile" } : { kind: "director", index: Number(value.split(":")[1]) },
      }),
    );
  const restartFrom = problemsToRestart(a);
  const runAgain = () => run("rerun", () => apiSend<Annexure>("POST", `${key}/rerun`, { from_step: restartFrom }));
  const markFinal = () =>
    run("final", async () => {
      await apiSend("PATCH", `bid-documents/${encodeURIComponent(a.bid_document_id ?? "")}`, { status: "final" });
      setFinal(true);
    });
  const setPages = (pageFrom: number | null, pageTo: number | null) =>
    run("pages", () => apiSend<Annexure>("PATCH", key, { page_from: pageFrom, page_to: pageTo }));
  const dropOrphan = (index: number) => run(`orphan:${index}`, () => apiSend<Annexure>("DELETE", `${key}/orphans/${index}`));
  const problems = [...a.checks].sort((x, y) => (x.severity === y.severity ? 0 : x.severity === "error" ? -1 : 1));

  return (
    <div className="space-y-5">
      <Card className="sm:p-7">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-3">
            <div className="flex flex-wrap items-center gap-1.5">
              {a.reading_mode === "basic" && <Badge tone="amber">Read without AI</Badge>}
              {a.tender_id && (
                <Link href={`/tenders/${a.tender_id}`} className="text-[12.5px] text-ink-2 underline underline-offset-2 hover:text-ink">
                  Open the tender
                </Link>
              )}
            </div>
            <StepTracker steps={a.steps} />
          </div>
          <div className="flex flex-wrap gap-2">
            {restartFrom && (
              <Button variant="secondary" onClick={runAgain} disabled={busy !== null}>
                {busy === "rerun" ? "Starting…" : "Run again"}
              </Button>
            )}
            <Button onClick={fillAgain} disabled={busy !== null || working}>
              {busy === "fill" ? "Starting…" : "Fill again"}
            </Button>
            <Button variant="secondary" onClick={() => download("docx")} disabled={busy !== null || !a.bid_document_id}>
              {busy === "docx" ? "Preparing…" : "Download Word"}
            </Button>
            <Button variant="secondary" onClick={() => download("pdf")} disabled={busy !== null || !a.bid_document_id}>
              {busy === "pdf" ? "Preparing…" : "Download PDF"}
            </Button>
            {a.bid_document_id && (
              <Button variant="ghost" onClick={markFinal} disabled={busy !== null || final}>
                {final ? "Marked final" : "Mark final"}
              </Button>
            )}
          </div>
        </div>
        {actionError && (
          <p role="alert" className="mt-4 text-[13px] text-bad">
            {actionError}
          </p>
        )}
        {problems.length > 0 && <Problems problems={problems} />}
        <Pages key={`${a.page_from}-${a.page_to}`} from={a.page_from} to={a.page_to} busy={busy !== null || working} onSave={setPages} />
      </Card>

      {a.orphaned_edits.length > 0 && (
        <Card className="sm:p-7">
          <h2 className="text-[14px] font-medium text-ink">Your earlier edits that no longer match an item</h2>
          <p className="mt-1 text-[12.5px] text-ink-2">The annexure was read again and these fields changed. Copy each value into the right field below, then drop it.</p>
          <ul className="mt-3 divide-y divide-line-soft border-y border-line-soft">
            {a.orphaned_edits.map((o, i) => (
              <li key={`${o.label}-${i}`} className="flex items-center justify-between gap-3 py-2 text-[13px]">
                <span>
                  <span className="text-ink">{o.label}</span>
                  <span className="text-ink-2">: {typeof o.value === "string" ? o.value : JSON.stringify(o.value)}</span>
                </span>
                <Button size="sm" variant="ghost" disabled={busy !== null} onClick={() => dropOrphan(i)} aria-label={`Drop the edit for ${o.label}`}>
                  Drop
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      )}

      {a.bid_document_id && !working && <FilledDocument path={`bid-documents/${encodeURIComponent(a.bid_document_id)}/file?format=pdf`} version={a.updated_at ?? ""} />}

      {GROUPS.map(({ kind, title }) => {
        const items = a.items.filter((i) => i.kind === kind);
        if (items.length === 0) return null;
        return (
          <Card key={kind} className="sm:p-7">
            <h2 className="text-[14px] font-medium tracking-[-0.01em] text-ink">{title}</h2>
            <div className="mt-3 divide-y divide-line-soft">
              {items.map((item) => (
                // Keyed by what the server holds, so values matched after the page opened replace the empty inputs.
                <div key={`${item.id}:${itemVersion(item)}`} className="py-3">
                  {kind === "field" && <FieldRow item={item} busy={busy !== null} onSave={(body) => patchItem(item, body)} />}
                  {kind === "table" && <TableItem item={item} experience={profile?.experience ?? []} busy={busy !== null} onSave={(body) => patchItem(item, body)} />}
                  {kind === "declaration" && <Quote item={item} />}
                  {kind === "attachment" && <AttachmentRow item={item} busy={busy !== null} onSave={(body) => patchItem(item, body)} />}
                  {kind === "signature" && (
                    <SignatureRow item={item} signer={signer} directors={profile?.directors ?? []} busy={busy !== null} onChoose={chooseSigner} />
                  )}
                </div>
              ))}
            </div>
          </Card>
        );
      })}
    </div>
  );
}

const itemVersion = (i: AnnexureItem) =>
  JSON.stringify([i.value, i.state, i.rows, i.picked, i.selected_experience_ids, i.library_document_id, i.expired, i.signer]);

const RESTART_CODES = new Set(["stalled", "not_started", "failed", "render_failed", "needs_attention", "no_text", "no_items"]);

/** The step to run again when one is stuck, failed or needs attention; null when nothing is wrong that way. */
function problemsToRestart(a: Annexure): string | null {
  const problem = a.checks.find((c) => RESTART_CODES.has(c.code) && c.step);
  if (problem?.step) return problem.step;
  const step = a.steps.find((s) => s.state === "failed" || s.state === "attention");
  return step ? step.name : null;
}

function Pages({ from, to, busy, onSave }: { from: number | null; to: number | null; busy: boolean; onSave: (f: number | null, t: number | null) => void }) {
  const [first, setFirst] = useState(from?.toString() ?? "");
  const [last, setLast] = useState(to?.toString() ?? "");
  const num = (v: string) => (v.trim() && Number.isInteger(Number(v)) && Number(v) > 0 ? Number(v) : null);
  const dirty = first !== (from?.toString() ?? "") || last !== (to?.toString() ?? "");
  return (
    <div className="mt-5 flex flex-wrap items-end gap-2 text-[12.5px]">
      <div>
        <label htmlFor="pages-first" className="mb-1 block text-ink-2">
          First page
        </label>
        <Input id="pages-first" inputMode="numeric" className="w-20" value={first} onChange={(e) => setFirst(e.target.value)} />
      </div>
      <div>
        <label htmlFor="pages-last" className="mb-1 block text-ink-2">
          Last page
        </label>
        <Input id="pages-last" inputMode="numeric" className="w-20" value={last} onChange={(e) => setLast(e.target.value)} />
      </div>
      <Button size="sm" variant="ghost" disabled={busy || !dirty} onClick={() => onSave(num(first), num(last))}>
        Use these pages
      </Button>
      <span className="pb-1.5 text-ink-3">Changing the pages reads the annexure again; press Fill again after.</span>
    </div>
  );
}

function Problems({ problems }: { problems: AnnexureProblem[] }) {
  return (
    <ul aria-label="Problems" className="mt-5 space-y-2">
      {problems.map((p) => (
        <li
          key={`${p.code}-${p.step}`}
          className={cx("rounded-lg border px-3.5 py-2.5 text-[13px]", p.severity === "error" ? "border-bad-line bg-bad-soft" : "border-marigold/25 bg-marigold-soft")}
        >
          <span className={cx("font-medium", p.severity === "error" ? "text-bad" : "text-[#8a5600]")}>{p.message}</span>{" "}
          <span className="text-ink-2">{p.action}</span>
        </li>
      ))}
    </ul>
  );
}

function Where({ item }: { item: AnnexureItem }) {
  return <span className="text-[11.5px] text-ink-3">{`Page ${item.page}`}</span>;
}

function FieldRow({ item, busy, onSave }: { item: AnnexureItem; busy: boolean; onSave: (body: Record<string, unknown>) => void }) {
  const [value, setValue] = useState(item.value ?? "");
  const id = `field-${item.id}`;
  const dirty = value !== (item.value ?? "");
  const needs = sourceText(item) === "Needs your input";
  return (
    <div className="grid gap-2 sm:grid-cols-[minmax(0,15rem)_1fr] sm:items-start">
      <div>
        <label htmlFor={id} className="text-[13px] text-ink">
          {item.label}
        </label>
        <div>
          <Where item={item} />
        </div>
      </div>
      <div>
        <div className="flex gap-2">
          <Input id={id} value={value} onChange={(e) => setValue(e.target.value)} className={cx(needs && !dirty && "border-marigold")} />
          {dirty && (
            <Button size="sm" disabled={busy} onClick={() => onSave({ value })} aria-label={`Save ${item.label}`}>
              Save
            </Button>
          )}
          {!dirty && item.state !== "not_applicable" && needs && (
            <Button size="sm" variant="ghost" disabled={busy} onClick={() => onSave({ state: "not_applicable" })} aria-label={`${item.label} doesn't apply`}>
              N/A
            </Button>
          )}
        </div>
        <p className={cx("mt-1 text-[12px]", needs ? "text-[#8a5600]" : "text-ink-2")}>{sourceText(item)}</p>
      </div>
    </div>
  );
}

function TableItem(props: { item: AnnexureItem; experience: ExperienceEntry[]; busy: boolean; onSave: (body: Record<string, unknown>) => void }) {
  const { item, experience, busy, onSave } = props;
  const columns = item.columns ?? [];
  const [rows, setRows] = useState<string[][]>(item.rows ?? []);
  const [choosing, setChoosing] = useState(false);
  const [chosen, setChosen] = useState<string[]>(item.selected_experience_ids ?? item.picked?.map((p) => p.id) ?? []);
  const dirty = JSON.stringify(rows) !== JSON.stringify(item.rows ?? []);
  const setCell = (r: number, c: number, v: string) => setRows((all) => all.map((row, i) => (i === r ? row.map((x, j) => (j === c ? v : x)) : row)));
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="text-[13px] text-ink">{item.label}</span>
        <Where item={item} />
      </div>
      {item.conditions && <p className="text-[12.5px] text-ink-2">Conditions: {item.conditions}</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-[12.5px]">
          <thead>
            <tr>
              {columns.map((c) => (
                <th key={c} className="border border-line bg-subtle px-2 py-1 text-left font-medium">
                  {c}
                </th>
              ))}
              <th className="w-8" />
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                {columns.map((c, ci) => (
                  <td key={c} className="border border-line p-0">
                    <input
                      aria-label={`${item.label} row ${r + 1} ${c}`}
                      value={row[ci] ?? ""}
                      onChange={(e) => setCell(r, ci, e.target.value)}
                      className="w-full bg-transparent px-2 py-1 outline-none"
                    />
                  </td>
                ))}
                <td>
                  <Button size="sm" variant="ghost" onClick={() => setRows((all) => all.filter((_, i) => i !== r))} aria-label={`Remove row ${r + 1} of ${item.label}`}>
                    ×
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="text-[12px] text-[#8a5600]">No rows yet: add them, or fill the Company page and fill again.</p>}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="ghost" onClick={() => setRows((all) => [...all, columns.map(() => "")])}>
          Add row
        </Button>
        {dirty && (
          <Button size="sm" disabled={busy} onClick={() => onSave({ rows })} aria-label={`Save ${item.label}`}>
            Save table
          </Button>
        )}
        {item.asks_for === "experience" && experience.length > 0 && (
          <Button size="sm" variant="secondary" onClick={() => setChoosing((v) => !v)}>
            Choose past works
          </Button>
        )}
      </div>
      {item.picked && item.picked.length > 0 && (
        <ul className="space-y-0.5 text-[12px] text-ink-2">
          {item.picked.map((p) => {
            const work = experience.find((e) => e.id === p.id);
            return <li key={p.id}>{`${work ? `${work.client}: ` : ""}${p.reason}`}</li>;
          })}
        </ul>
      )}
      {choosing && (
        <fieldset className="rounded-lg border border-line p-3">
          <legend className="px-1 text-[12px] text-ink-2">Past works from the Company page</legend>
          {experience.map((e) => (
            <label key={e.id} className="flex items-start gap-2 py-0.5 text-[12.5px]">
              <input
                type="checkbox"
                checked={chosen.includes(e.id)}
                onChange={(ev) => setChosen((all) => (ev.target.checked ? [...all, e.id] : all.filter((x) => x !== e.id)))}
              />
              <span>
                {e.client}: {e.work}
              </span>
            </label>
          ))}
          <Button size="sm" className="mt-2" disabled={busy} onClick={() => onSave({ selected_experience_ids: chosen })}>
            Use these works
          </Button>
        </fieldset>
      )}
    </div>
  );
}

function Quote({ item }: { item: AnnexureItem }) {
  return (
    <div className="flex items-start justify-between gap-3">
      <p className="text-[13px] text-ink">{item.quote}</p>
      <Where item={item} />
    </div>
  );
}

function AttachmentRow({ item, busy, onSave }: { item: AnnexureItem; busy: boolean; onSave: (body: Record<string, unknown>) => void }) {
  const { data: docs } = useSWR<LibraryDocument[], ApiError>("library", fetcher);
  const id = `attach-${item.id}`;
  let status: ReactNode;
  if (item.library_document_id && !item.expired) status = <span className="text-ink-2">Enclosing: {item.library_title}</span>;
  else if (item.library_document_id) status = <span className="text-[#8a5600]">The Library copy ({item.library_title}) has expired: upload a current one.</span>;
  else status = <span className="text-[#8a5600]">Not in the Library yet.</span>;
  return (
    <div className="grid gap-2 sm:grid-cols-[minmax(0,15rem)_1fr] sm:items-start">
      <div>
        <label htmlFor={id} className="text-[13px] text-ink">
          {item.doc_type || item.label}
        </label>
        <div>
          <Where item={item} />
        </div>
      </div>
      <div className="space-y-1">
        <Select
          id={id}
          aria-label={`Document for ${item.label}`}
          value={item.library_document_id ?? ""}
          disabled={busy}
          onChange={(e) => onSave({ library_document_id: e.target.value || null })}
        >
          <option value="">No document</option>
          {item.library_document_id && !(docs ?? []).some((d) => d.id === item.library_document_id) && (
            <option value={item.library_document_id}>{item.library_title ?? "Chosen document"}</option>
          )}
          {(docs ?? []).map((d) => (
            <option key={d.id} value={d.id}>
              {`${d.doc_type} — ${d.title}${d.expired ? " (expired)" : ""}`}
            </option>
          ))}
        </Select>
        <p className="text-[12px]">{status}</p>
        <p className="text-[12px] text-ink-3">{item.quote}</p>
      </div>
    </div>
  );
}

function SignatureRow(props: { item: AnnexureItem; signer: string; directors: Director[]; busy: boolean; onChoose: (value: string) => void }) {
  const { item, signer, directors, busy, onChoose } = props;
  return (
    <div className="grid gap-2 sm:grid-cols-[minmax(0,15rem)_1fr] sm:items-start">
      <div>
        <label htmlFor={`sign-${item.id}`} className="text-[13px] text-ink">
          Who signs
        </label>
        <div>
          <Where item={item} />
        </div>
      </div>
      <div className="space-y-1">
        <Select id={`sign-${item.id}`} value={signer} disabled={busy} onChange={(e) => onChoose(e.target.value)}>
          <option value="profile">The signatory on the Company page</option>
          {directors.map((d, i) => (
            <option key={`${d.name}-${i}`} value={`director:${i}`}>
              {`${d.name}${d.designation ? `, ${d.designation}` : ""}`}
            </option>
          ))}
        </Select>
        <p className="text-[12px] text-ink-2">
          {item.signer?.name ? `${item.signer.name}${item.signer.designation ? `, ${item.signer.designation}` : ""}` : "No signatory on the Company page yet."}
          {item.parts && item.parts.length > 0 ? ` · The form asks for: ${item.parts.join(", ")}` : ""}
        </p>
      </div>
    </div>
  );
}

/** The filled annexure as the document it will be submitted as (the same PDF "Download PDF" gives). */
function FilledDocument({ path, version }: { path: string; version: string }) {
  const [open, setOpen] = useState(true);
  return (
    <Card className="sm:p-7">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-[14px] font-medium tracking-[-0.01em] text-ink">The filled document</h2>
        <Button size="sm" variant="ghost" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
          {open ? "Hide" : "Show"}
        </Button>
      </div>
      {open && (
        <div className="mt-3">
          <PdfView path={path} stale={false} version={version} />
        </div>
      )}
    </Card>
  );
}
