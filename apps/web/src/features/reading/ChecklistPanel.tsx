"use client";

import { type FormEvent, useId, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Eyebrow, Input, Select, LinesSkeleton } from "@/components/ui";
import { type ApiError, apiGet, apiSend, fetcher } from "@/lib/api";
import { startDownload } from "@/lib/download";
import { formatDate } from "@/lib/format";
import type { Checklist, ChecklistEntry, ChecklistStatus, ChecklistWarning, LibraryDocument, SignedUrl } from "@/lib/types";
import { SourceButton } from "./SourceButton";

const STATUS: Record<ChecklistStatus, { label: string; tone: "green" | "red" | "grey" | "blue" }> = {
  present: { label: "Present", tone: "green" },
  missing: { label: "Missing", tone: "red" },
  not_applicable: { label: "Not applicable", tone: "grey" },
  will_arrange: { label: "Will be arranged", tone: "blue" },
};
const MATCH_NOTE = { type: "matched by type", title: "matched by title — check", user: "chosen by you" } as const;

function warningText(w: ChecklistWarning): string {
  if (w.code === "expired") return `Expired on ${formatDate(w.date)}`;
  if (w.code === "years") return `${w.required} years asked, ${w.available} in the library`;
  return "The chosen file was removed";
}

function selectValue(entry: ChecklistEntry): string {
  if (entry.item.checklist_choice === "file") return entry.document ? `file:${entry.document.id}` : "auto";
  return entry.item.checklist_choice;
}

export function ChecklistPanel({ tenderId }: { tenderId: string }) {
  const base = `tenders/${encodeURIComponent(tenderId)}`;
  const { data, error, mutate } = useSWR<Checklist, ApiError>(`${base}/checklist`, fetcher);
  const { data: library } = useSWR<LibraryDocument[], ApiError>("library", fetcher);
  const { data: types } = useSWR<string[], ApiError>("library/types", fetcher);
  const [problem, setProblem] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [docType, setDocType] = useState("Other");
  const [editing, setEditing] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [draftType, setDraftType] = useState("Other");
  const textId = useId();
  const typeId = useId();

  async function run(action: () => Promise<unknown>) {
    setProblem(null);
    try {
      await action();
      await mutate();
      return true;
    } catch (e) {
      setProblem((e as ApiError).detail);
      return false;
    }
  }

  async function saveEdit(entry: ChecklistEntry) {
    const body = { text: draftText.trim(), doc_type: draftType };
    if (await run(() => apiSend("PATCH", `${base}/items/${encodeURIComponent(entry.item.id)}`, body))) setEditing(null);
  }

  async function remove(entry: ChecklistEntry) {
    if (!window.confirm("Remove this requirement? It stays on record.")) return;
    await run(() => apiSend("DELETE", `${base}/items/${encodeURIComponent(entry.item.id)}`));
  }

  async function choose(entry: ChecklistEntry, value: string) {
    setProblem(null);
    const body = value.startsWith("file:") ? { choice: "file", library_document_id: value.slice(5) } : { choice: value };
    try {
      await apiSend("PUT", `${base}/checklist/${encodeURIComponent(entry.item.id)}`, body);
      await mutate();
    } catch (e) {
      setProblem((e as ApiError).detail);
    }
  }

  async function download(storedFileId: string) {
    setProblem(null);
    try {
      const { url } = await apiGet<SignedUrl>(`files/${encodeURIComponent(storedFileId)}/url`);
      startDownload(url);
    } catch (e) {
      setProblem((e as ApiError).detail);
    }
  }

  async function add(e: FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setProblem(null);
    try {
      await apiSend("POST", `${base}/items`, { kind: "required_document", text: text.trim(), doc_type: docType });
      setText("");
      await mutate();
    } catch (err) {
      setProblem((err as ApiError).detail);
    }
  }

  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;

  // A title match is only a suggestion until someone confirms it (it counts apart from "present").
  const isSuggestion = (e: ChecklistEntry) => e.status === "present" && e.match === "title";
  const suggested = data ? data.entries.filter(isSuggestion).length : 0;

  return (
    <Card className="space-y-6 sm:p-7">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <Eyebrow as="h2">Document checklist</Eyebrow>
        {data && (
          <p className="text-[13px] text-ink-2">
            {`${data.counts.present - suggested} present${suggested ? ` · ${suggested} suggested` : ""} · ${data.counts.missing} missing · ${data.counts.not_applicable} not applicable · ${data.counts.will_arrange} to arrange`}
          </p>
        )}
      </div>

      {!data ? (
        <LinesSkeleton label="Loading the checklist" lines={4} />
      ) : data.entries.length === 0 ? (
        <p className="text-[13.5px] text-ink-2">No required documents found yet. Read the documents, or add one.</p>
      ) : (
        <ul aria-label="Required documents" className="divide-y divide-line-soft">
          {data.entries.map((entry) => {
            const { item, document } = entry;
            const sameType = (library ?? []).filter((d) => d.doc_type === item.doc_type);
            const others = (library ?? []).filter((d) => d.doc_type !== item.doc_type);
            return (
              <li key={item.id} className="grid gap-3 py-4 md:grid-cols-[minmax(0,1fr)_260px]">
                <div className="min-w-0 space-y-1.5">
                  {editing === item.id ? (
                    <div className="flex flex-col gap-2 sm:flex-row">
                      <Input aria-label="Edit requirement" value={draftText} onChange={(e) => setDraftText(e.target.value)} />
                      <Select aria-label="Edit document type" className="sm:w-56" value={draftType} onChange={(e) => setDraftType(e.target.value)}>
                        {(types ?? [draftType]).map((t) => (
                          <option key={t} value={t}>
                            {t}
                          </option>
                        ))}
                      </Select>
                      <div className="flex gap-1.5">
                        <Button size="sm" onClick={() => saveEdit(entry)} disabled={!draftText.trim()}>
                          Save
                        </Button>
                        <Button variant="ghost" size="sm" onClick={() => setEditing(null)}>
                          Cancel
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <p className="break-words text-[14px] leading-snug text-ink">{item.text}</p>
                  )}
                  <div className="flex flex-wrap items-center gap-2">
                    {isSuggestion(entry) ? (
                      <Badge tone="amber">Suggested</Badge>
                    ) : (
                      <Badge tone={STATUS[entry.status].tone}>{STATUS[entry.status].label}</Badge>
                    )}
                    {item.doc_type && <Badge tone="grey">{item.doc_type}</Badge>}
                    {item.needs_review && <Badge tone="amber">Check</Badge>}
                    <SourceButton file={item.file} page={item.page} snippet={item.snippet} />
                  </div>
                  {document && (
                    <div className="flex flex-wrap items-center gap-2 text-[13px] text-ink-2">
                      <span className="font-medium text-ink">{document.title}</span>
                      {document.valid_until && <span>valid until {formatDate(document.valid_until)}</span>}
                      {entry.match && <span className="text-ink-3">· {MATCH_NOTE[entry.match]}</span>}
                      <Button variant="secondary" size="sm" aria-label={`Download ${document.title}`} onClick={() => download(document.stored_file_id)}>
                        Download
                      </Button>
                    </div>
                  )}
                  {entry.draft && (
                    <p className="text-[12.5px] text-ink-2">
                      Drafted for this: <span className="text-ink">{entry.draft.title}</span> (see Bid documents below)
                      {entry.draft.status === "final" ? ", marked final" : ""}. Attach the supporting document too if the tender asks for one.
                    </p>
                  )}
                  {entry.warnings.map((w) => (
                    <p key={w.code} className="text-[12.5px] text-amber-800">
                      {warningText(w)}
                    </p>
                  ))}
                </div>
                <div className="space-y-2">
                  <Select
                    aria-label={`Document for ${item.text}`}
                    className="h-8 w-full text-[13px]"
                    value={selectValue(entry)}
                    onChange={(e) => void choose(entry, e.target.value)}
                  >
                    <option value="auto">Automatic</option>
                    <option value="not_applicable">Not applicable</option>
                    <option value="will_arrange">Will be arranged</option>
                    {[...sameType, ...others].map((d) => (
                      <option key={d.id} value={`file:${d.id}`}>{`${d.title} (${d.doc_type})`}</option>
                    ))}
                  </Select>
                  {editing !== item.id && (
                    <div className="flex justify-end gap-1.5">
                      <Button
                        variant="secondary"
                        size="sm"
                        onClick={() => {
                          setEditing(item.id);
                          setDraftText(item.text);
                          setDraftType(item.doc_type ?? "Other");
                        }}
                      >
                        Edit
                      </Button>
                      <Button variant="ghost" size="sm" className="hover:bg-red-50 hover:text-bad" onClick={() => remove(entry)}>
                        Remove
                      </Button>
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {problem && <ErrorPanel message={problem} />}

      <form onSubmit={add} className="flex flex-col gap-2 border-t border-line-soft pt-5 sm:flex-row">
        <label htmlFor={textId} className="sr-only">
          New required document
        </label>
        <Input id={textId} value={text} onChange={(e) => setText(e.target.value)} placeholder="A document the rules missed" />
        <label htmlFor={typeId} className="sr-only">
          Document type
        </label>
        <Select id={typeId} className="sm:w-56" value={docType} onChange={(e) => setDocType(e.target.value)}>
          {(types ?? ["Other"]).map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </Select>
        <Button type="submit" variant="secondary" disabled={!text.trim()}>
          Add required document
        </Button>
      </form>
    </Card>
  );
}
