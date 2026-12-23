"use client";

import { useState } from "react";
import { Badge, Button, ErrorPanel, LinesSkeleton, TableShell, cx, tableClass } from "@/components/ui";
import { aiErrorMessage, SourceList } from "@/features/ai/evidence";
import { apiSend } from "@/lib/api";
import type { FormAnalysis as FormAnalysisData, FormFieldAnalysis, FormFieldStatus } from "@/lib/types";

// Field-by-field analysis of one of the tender's forms (backend drafting/ai_draft.py::analyse_form): what each field
// asks, the suggested answer with the records it rests on, and what a person must supply or approve.

export const FIELD_STATUS: Record<FormFieldStatus, { label: string; tone: "green" | "blue" | "amber" | "red" }> = {
  verified_fact: { label: "Verified fact", tone: "green" },
  supported: { label: "Supported by records", tone: "blue" },
  needs_input: { label: "Needs input", tone: "amber" },
  unsupported: { label: "Unsupported (answer dropped)", tone: "red" },
};

const KIND: Record<FormFieldAnalysis["kind"], string> = {
  company_fact: "Company detail",
  tender_fact: "Tender detail",
  date_place: "Date / place",
  financial: "Financial",
  experience: "Experience",
  technical: "Technical",
  declaration: "Declaration",
  choice: "Choice",
  signature: "Signature",
  other: "Other",
};

function FieldRow({ f }: { f: FormFieldAnalysis }) {
  const s = FIELD_STATUS[f.status];
  return (
    <tr className="align-top">
      <td className={cx(tableClass.td, "min-w-[220px]")}>
        <p className="text-[12px] text-ink-3">{f.field_id}</p>
        <p className="leading-relaxed text-ink">{f.question}</p>
        <p className="mt-1 text-[12px] text-ink-3">{KIND[f.kind] ?? f.kind}</p>
      </td>
      <td className={cx(tableClass.td, "min-w-[200px]")}>
        {f.suggested_response ? (
          <p className="whitespace-pre-line leading-relaxed text-ink">{f.suggested_response}</p>
        ) : (
          <p className="text-ink-3">Left blank</p>
        )}
        {f.missing && <p className="mt-1 text-[12.5px] text-ink-2">Needed: {f.missing}</p>}
      </td>
      <td className={cx(tableClass.td, "min-w-[200px]")}>
        <SourceList sources={f.sources} empty="No record cited." />
      </td>
      <td className={cx(tableClass.td, "min-w-[160px]")}>
        <div className="flex flex-col items-start gap-1.5">
          <Badge tone={s.tone}>{s.label}</Badge>
          {f.review_required && <Badge tone="amber">Review required</Badge>}
          {f.critical && <Badge tone="red">Critical</Badge>}
          {f.needs_reasoning && <span className="text-[12px] text-ink-3">Needs judgement</span>}
        </div>
      </td>
    </tr>
  );
}

/** The analysis of one form, with the button that runs it (and runs it again). */
export function FormAnalysis({ tenderId, itemId, title }: { tenderId: string; itemId: string; title: string }) {
  const [data, setData] = useState<FormAnalysisData | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function analyse(force: boolean) {
    setBusy(true);
    setError(null);
    try {
      const path = `tenders/${encodeURIComponent(tenderId)}/forms/${encodeURIComponent(itemId)}/analysis${force ? "?force=true" : ""}`;
      setData(await apiSend<FormAnalysisData>("POST", path));
    } catch (e) {
      setError(aiErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  const toReview = data?.fields.filter((f) => f.review_required).length ?? 0;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="secondary" disabled={busy} onClick={() => analyse(data !== null)} aria-label={data ? `Analyse ${title} again` : `Analyse fields of ${title}`}>
          {busy ? "Analysing… (up to a minute)" : data ? "Analyse again" : "Analyse fields"}
        </Button>
        {data?.reused && <span className="text-[12px] text-ink-3">Unchanged since the last analysis: the saved result is shown.</span>}
      </div>
      {error && <ErrorPanel message={error} />}
      {busy && !data && <LinesSkeleton label={`Analysing ${title}`} lines={3} />}
      {data && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-1.5 text-[12.5px] text-ink-2">
            <span className="font-medium text-ink">{data.title}</span>
            {data.source?.file_name && (
              <span>
                · {data.source.file_name}
                {data.source.page ? `, page ${data.source.page}` : ""}
              </span>
            )}
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(FIELD_STATUS) as FormFieldStatus[]).map((k) => (
              <Badge key={k} tone={FIELD_STATUS[k].tone}>{`${FIELD_STATUS[k].label}: ${data.counts?.[k] ?? 0}`}</Badge>
            ))}
          </div>
          {toReview > 0 && (
            <p className="text-[12.5px] text-ink-2">
              {toReview} of {data.fields.length} field{data.fields.length === 1 ? "" : "s"} must be reviewed by a person before the form is submitted. Declarations,
              choices and signatures are never answered by the AI.
            </p>
          )}
          {data.fields.length === 0 ? (
            <p className="text-[13px] text-ink-2">No fields to complete were found in this form.</p>
          ) : (
            <TableShell>
              <table className={tableClass.table}>
                <thead className={tableClass.thead}>
                  <tr>
                    <th className={tableClass.th}>Field</th>
                    <th className={tableClass.th}>Suggested value</th>
                    <th className={tableClass.th}>Source</th>
                    <th className={tableClass.th}>Status</th>
                  </tr>
                </thead>
                <tbody className={tableClass.tbody}>
                  {data.fields.map((f, i) => (
                    <FieldRow key={`${f.field_id}-${i}`} f={f} />
                  ))}
                </tbody>
              </table>
            </TableShell>
          )}
          {data.instructions.length > 0 && (
            <div>
              <p className="text-[12px] font-medium text-ink-2">Instructions to the bidder</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-ink">
                {data.instructions.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </div>
          )}
          {data.declarations.length > 0 && (
            <div>
              <p className="text-[12px] font-medium text-ink-2">Declarations the signatory makes</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-ink">
                {data.declarations.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
