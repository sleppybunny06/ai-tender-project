"use client";

import { type DragEvent, useId, useRef, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, cx, ErrorPanel, Select } from "@/components/ui";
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
    <Card className="space-y-4">
      <h2 className="text-sm font-semibold text-slate-900">Documents</h2>
      {!data ? (
        <p className="text-sm text-slate-500">Loading files…</p>
      ) : (
        <>
          {portal === "gem" && data.files.length === 0 && (
            <p className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-blue-900">{GEM_HINT}</p>
          )}

          <div>
            <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">Listed on the portal</h3>
            {data.expected.length === 0 ? (
              <p className="text-sm text-slate-500">The portal listed no documents for this tender.</p>
            ) : (
              <ul aria-label="Expected documents" className="space-y-1 text-sm">
                {data.expected.map((d) => {
                  const file = d.file_id ? byId.get(d.file_id) : undefined;
                  return (
                    <li key={d.name} className="flex flex-wrap items-center gap-2">
                      <span aria-hidden="true">{d.received ? "✅" : "⬜"}</span>
                      <span className="text-slate-900">{d.name}</span>
                      {d.received ? (
                        <span className="text-xs text-green-700">
                          Received{file && file.filename !== d.name ? ` as ${file.filename}` : ""}
                        </span>
                      ) : (
                        <span className="text-xs text-slate-500">Not received yet</span>
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          {data.files.length > 0 && (
            <div>
              <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">Uploaded files</h3>
              <ul aria-label="Uploaded files" className="divide-y divide-slate-100 text-sm">
                {data.files.map((f) => (
                  <li key={f.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                    <div className="min-w-0 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="break-all font-medium text-slate-900">{f.filename}</span>
                        {f.kind === "extra" && <Badge tone="slate">Other file</Badge>}
                        {unexpected.has(f.id) && <Badge tone="amber">Unexpected</Badge>}
                      </div>
                      <div className="text-xs text-slate-500">
                        {formatBytes(f.size)} · {f.uploaded_by_name ?? DASH} · {formatIst(f.created_at)}
                      </div>
                    </div>
                    <div className="flex gap-2">
                      <Button variant="secondary" aria-label={`Download ${f.filename}`} onClick={() => download(f)}>
                        Download
                      </Button>
                      <Button variant="danger" aria-label={`Remove ${f.filename}`} onClick={() => remove(f)}>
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
          "flex flex-wrap items-center gap-3 rounded-md border-2 border-dashed p-4 text-sm",
          dragging ? "border-blue-500 bg-blue-50" : "border-slate-300",
        )}
      >
        <span className="text-slate-600">Drop files here, or</span>
        <label htmlFor={inputId} className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 font-medium text-slate-800 hover:bg-slate-50">
          Choose files
        </label>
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
        <Select id={kindId} value={kind} onChange={(e) => setKind(e.target.value as TenderFileKind)} disabled={uploading !== null}>
          <option value="tender_document">Tender document</option>
          <option value="extra">Other file for this tender</option>
        </Select>
        <span className="text-xs text-slate-500">PDF, Word, Excel, images, CSV, text or ZIP · up to 25 MB each</span>
      </div>

      {uploading !== null && (
        <p role="status" className="text-sm text-slate-600">
          Uploading {plural(uploading, "file")}…
        </p>
      )}
      {report && (
        <div className="space-y-1 text-sm">
          {report.uploaded > 0 && <p className="text-green-700">Uploaded {plural(report.uploaded, "file")}.</p>}
          {report.problems.length > 0 && (
            <ul aria-label="Upload problems" className="list-inside list-disc text-red-700">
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
