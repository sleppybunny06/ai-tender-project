"use client";

import { type DragEvent, useId, useRef, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, cx, ErrorPanel, Eyebrow, Notice, Select, buttonClass, smallLabelClass } from "@/components/ui";
import { type ApiError, apiGet, apiSend, apiUpload, fetcher } from "@/lib/api";
import { startDownload } from "@/lib/download";
import { DASH, formatBytes, formatIst } from "@/lib/format";
import type { Portal, SignedUrl, TenderFile, TenderFileKind, TenderFiles, UploadResult } from "@/lib/types";

export const ACCEPT = ".pdf,.xls,.xlsx,.doc,.docx,.zip,.jpg,.jpeg,.png,.csv,.txt";
const GEM_HINT = "GeM's public list has no value, EMD or documents. Download the bid document from the portal and upload it here.";

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;

type Report = { uploaded: number; problems: string[] };

export function TenderFilesPanel({ tenderId, portal, onChanged }: { tenderId: string; portal: Portal; onChanged?: () => void }) {
  const base = `tenders/${encodeURIComponent(tenderId)}/files`;
  const { data, error, mutate } = useSWR<TenderFiles, ApiError>(base, fetcher);
  const [kind, setKind] = useState<TenderFileKind>("tender_document");
  const [uploading, setUploading] = useState<number | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const kindId = useId();

  async function upload(files: File[]) {
    if (files.length === 0 || uploading !== null) return;
    setActionError(null);
    setReport(null);
    setUploading(files.length);
    let uploaded = 0;
    const problems: string[] = [];
    // One request per file: the proxy buffers each request, and the host caps request size.
    for (const file of files) {
      const form = new FormData();
      form.append("files", file, file.name);
      form.append("kind", kind);
      try {
        const res = await apiUpload<UploadResult>(base, form);
        uploaded += res.attached.length;
        problems.push(...res.rejected.map((r) => r.message), ...res.skipped);
      } catch (e) {
        problems.push(`${file.name}: ${(e as ApiError).detail}`);
      }
    }
    setUploading(null);
    setReport({ uploaded, problems });
    if (inputRef.current) inputRef.current.value = "";
    if (uploaded > 0) {
      await mutate();
      onChanged?.(); // the tender's status may have moved to "Documents received"
    }
  }

  async function download(f: TenderFile) {
    setActionError(null);
    try {
      const { url } = await apiGet<SignedUrl>(`files/${encodeURIComponent(f.stored_file_id)}/url`);
      startDownload(url);
    } catch (e) {
      setActionError((e as ApiError).detail);
    }
  }

  async function remove(f: TenderFile) {
    if (!window.confirm(`Remove ${f.filename} from this tender? The file is kept on record.`)) return;
    setActionError(null);
    try {
      await apiSend("DELETE", `${base}/${encodeURIComponent(f.id)}`);
      await mutate();
    } catch (e) {
      setActionError((e as ApiError).detail);
    }
  }

  function onDrop(e: DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragging(false);
    void upload(Array.from(e.dataTransfer.files));
  }

  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;

  const unexpected = new Set(data?.unexpected ?? []);
  const byId = new Map((data?.files ?? []).map((f) => [f.id, f]));

  return (
    <Card className="space-y-6 sm:p-7">
      <Eyebrow as="h2">Documents</Eyebrow>
      {!data ? (
        <p className="text-[13.5px] text-ink-2">Loading files…</p>
      ) : (
        <>
          {portal === "gem" && data.files.length === 0 && <Notice tone="info">{GEM_HINT}</Notice>}

          <div className="space-y-3">
            <h3 className={smallLabelClass}>Listed on the portal</h3>
            {data.expected.length === 0 ? (
              <p className="text-[13.5px] text-ink-2">The portal listed no documents for this tender.</p>
            ) : (
              <ul aria-label="Expected documents" className="space-y-3.5">
                {data.expected.map((d) => {
                  const file = d.file_id ? byId.get(d.file_id) : undefined;
                  return (
                    <li key={d.name} className="flex gap-3">
                      {d.received ? <ReceivedIcon /> : <PendingIcon />}
                      <div className="min-w-0">
                        <p className="break-all text-[14px] leading-snug text-ink">{d.name}</p>
                        {d.received ? (
                          <p className="mt-0.5 text-[12px] text-ok">Received{file && file.filename !== d.name ? ` as ${file.filename}` : ""}</p>
                        ) : (
                          <p className="mt-0.5 text-[12px] text-ink-3">Not received yet</p>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {data.files.length > 0 && (
            <div className="space-y-1 border-t border-line-soft pt-5">
              <h3 className={smallLabelClass}>Uploaded files</h3>
              <ul aria-label="Uploaded files" className="divide-y divide-line-soft">
                {data.files.map((f) => (
                  <li key={f.id} className="space-y-2.5 py-3.5">
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="break-all text-[14px] font-medium tracking-[-0.01em] text-ink">{f.filename}</span>
                        {f.kind === "extra" && <Badge tone="grey">Other file</Badge>}
                        {unexpected.has(f.id) && <Badge tone="amber">Unexpected</Badge>}
                      </div>
                      <p className="text-[12px] text-ink-3">
                        {formatBytes(f.size)} · {f.uploaded_by_name ?? DASH} · {formatIst(f.created_at)}
                      </p>
                    </div>
                    <div className="flex gap-1.5">
                      <Button variant="secondary" size="sm" aria-label={`Download ${f.filename}`} onClick={() => download(f)}>
                        Download
                      </Button>
                      <Button variant="ghost" size="sm" className="hover:bg-red-50 hover:text-bad" aria-label={`Remove ${f.filename}`} onClick={() => remove(f)}>
                        Remove
                      </Button>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      {actionError && <ErrorPanel message={actionError} />}

      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={onDrop}
        className={cx(
          "flex flex-col items-center gap-3 rounded-xl border border-dashed px-5 py-6 text-center transition-colors",
          dragging ? "border-ink bg-muted" : "border-line-strong bg-subtle/60",
        )}
      >
        <span aria-hidden className="grid h-9 w-9 place-items-center rounded-full border border-line bg-surface text-ink-2">
          <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-4 w-4">
            <path d="M8 10.5V2.75M5 5.5l3-3 3 3M2.75 10v2.25a1 1 0 0 0 1 1h8.5a1 1 0 0 0 1-1V10" />
          </svg>
        </span>
        <div className="flex flex-wrap items-center justify-center gap-2 text-[13.5px] text-ink-2">
          <span>Drop files here, or</span>
          <label htmlFor={inputId} className={buttonClass("secondary", "sm", "cursor-pointer")}>
            Choose files
          </label>
        </div>
        <input
          ref={inputRef}
          id={inputId}
          type="file"
          multiple
          accept={ACCEPT}
          className="sr-only"
          disabled={uploading !== null}
          onChange={(e) => void upload(Array.from(e.target.files ?? []))}
        />
        <label htmlFor={kindId} className="sr-only">
          File type
        </label>
        <Select id={kindId} className="h-8 text-[13px]" value={kind} onChange={(e) => setKind(e.target.value as TenderFileKind)} disabled={uploading !== null}>
          <option value="tender_document">Tender document</option>
          <option value="extra">Other file for this tender</option>
        </Select>
        <span className="text-[12px] text-ink-3">PDF, Word, Excel, images, CSV, text or ZIP · up to 25 MB each</span>
      </div>

      {uploading !== null && (
        <p role="status" className="text-[13px] text-ink-2">
          Uploading {plural(uploading, "file")}…
        </p>
      )}
      {report && (
        <div className="space-y-1 text-[13px]">
          {report.uploaded > 0 && <p className="text-ok">Uploaded {plural(report.uploaded, "file")}.</p>}
          {report.problems.length > 0 && (
            <ul aria-label="Upload problems" className="list-inside list-disc space-y-0.5 text-red-700">
              {report.problems.map((p, i) => (
                <li key={`${i}-${p}`}>{p}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Card>
  );
}

function ReceivedIcon() {
  return (
    <span aria-hidden className="mt-px grid h-[22px] w-[22px] shrink-0 place-items-center rounded-full bg-ink text-white">
      <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="h-3 w-3">
        <path d="m3.5 8.5 3 3 6-7" />
      </svg>
    </span>
  );
}

function PendingIcon() {
  return <span aria-hidden className="mt-px h-[22px] w-[22px] shrink-0 rounded-full border-[1.5px] border-dashed border-ink-3 bg-surface" />;
}
