"use client";

import Link from "next/link";
import { type FormEvent, useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, EmptyState, ErrorPanel, LinesSkeleton, SectionTitle, Select, fileInputClass, smallLabelClass } from "@/components/ui";
import { type ApiError, apiUpload, fetcher } from "@/lib/api";
import { formatIst } from "@/lib/format";
import { goTo } from "@/lib/navigate";
import type { TenderPage } from "@/lib/types";
import { StepTracker, currentStep } from "./StepTracker";
import type { Annexure } from "./types";
import { isBusy } from "./types";

const DOING: Record<string, string> = { read: "Reading", identify: "Identifying", match: "Matching", fill: "Filling", ready: "Rendering" };

/** Where an annexure is, in two words. */
export function progressText(a: Annexure): string {
  const step = currentStep(a.steps);
  if (a.steps.every((s) => s.state === "done")) return "Ready to review";
  if (step.state === "failed") return "Stopped";
  if (step.state === "attention") return "Needs you";
  if (step.state === "waiting" && step.message) return "Changed — fill again";
  return DOING[step.name] ?? "Waiting";
}

/** Every annexure, newest first, and the form to upload one (optionally for a tender). */
export function AnnexuresPage({ tenderId }: { tenderId?: string }) {
  const key = tenderId ? `annexures?tender_id=${encodeURIComponent(tenderId)}` : "annexures";
  const { data, error, mutate } = useSWR<Annexure[], ApiError>(key, fetcher, {
    refreshInterval: (latest) => (latest?.some(isBusy) ? 4000 : 0),
  });

  return (
    <div className="space-y-5">
      <UploadForm tenderId={tenderId} />
      {error ? (
        <ErrorPanel message={error.detail} onRetry={() => mutate()} />
      ) : !data ? (
        <Card>
          <LinesSkeleton label="Loading annexures" lines={4} />
        </Card>
      ) : data.length === 0 ? (
        <EmptyState>No annexures yet. Upload one above, or open a tender and fill the annexures its documents contain.</EmptyState>
      ) : (
        <Card className="sm:p-7">
          <ul className="divide-y divide-line-soft">
            {data.map((a) => {
              const errors = a.checks.filter((c) => c.severity === "error").length;
              const toCheck = a.checks.length;
              return (
                <li key={a.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                  <div className="min-w-0 space-y-1.5">
                    <Link href={`/annexures/${a.id}`} className="font-medium tracking-[-0.01em] text-ink hover:underline">
                      {a.title}
                    </Link>
                    <div className="text-[12px] text-ink-3">{`${a.source === "tender_reading" ? "From the tender's documents" : "Uploaded"} · ${formatIst(a.created_at)}`}</div>
                    <StepTracker steps={a.steps} compact />
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Badge tone={progressText(a) === "Ready to review" ? "green" : progressText(a) === "Stopped" ? "red" : "blue"}>{progressText(a)}</Badge>
                    {toCheck > 0 && <Badge tone={errors ? "red" : "amber"}>{`${toCheck} to check`}</Badge>}
                  </div>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </div>
  );
}

function UploadForm({ tenderId }: { tenderId?: string }) {
  const { data: tenders } = useSWR<TenderPage, ApiError>("tenders?page_size=100", fetcher);
  const [file, setFile] = useState<File | null>(null);
  const [tender, setTender] = useState(tenderId ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file, file.name);
      if (tender) form.append("tender_id", tender);
      const a = await apiUpload<Annexure>("annexures", form);
      goTo(`/annexures/${a.id}`);
    } catch (err) {
      setError((err as ApiError).detail);
      setBusy(false);
    }
  }

  return (
    <Card className="sm:p-7">
      <SectionTitle
        title="Upload an annexure"
        description="A tender's form, declaration or format (PDF, Word or a scan). It is read, its fields, tables, declarations, attachments and signature spots are found, matched to your company's details, and filled into a Word and PDF for you to check."
      />
      <form onSubmit={submit} className="mt-4 grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <div>
          <label htmlFor="annexure-file" className={smallLabelClass}>
            Annexure file
          </label>
          <input
            id="annexure-file"
            type="file"
            accept=".pdf,.doc,.docx,.png,.jpg,.jpeg,.tif,.tiff,.txt"
            className={fileInputClass}
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </div>
        <div>
          <label htmlFor="annexure-tender" className={smallLabelClass}>
            For tender (optional)
          </label>
          <Select id="annexure-tender" value={tender} onChange={(e) => setTender(e.target.value)}>
            <option value="">No tender</option>
            {tenderId && !(tenders?.items ?? []).some((t) => t.id === tenderId) && <option value={tenderId}>This tender</option>}
            {(tenders?.items ?? []).map((t) => (
              <option key={t.id} value={t.id}>
                {(t.title || t.portal_ref).slice(0, 90)}
              </option>
            ))}
          </Select>
        </div>
        <Button type="submit" disabled={busy || !file}>
          {busy ? "Uploading…" : "Upload and fill"}
        </Button>
      </form>
      {error && (
        <p role="alert" className="mt-3 text-[13px] text-bad">
          {error}
        </p>
      )}
    </Card>
  );
}
