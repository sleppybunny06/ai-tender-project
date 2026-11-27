"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { ClosingBadge, StatusBadge } from "@/components/badges";
import { Card, ErrorPanel, Select } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { DASH, formatInr, formatIst } from "@/lib/format";
import { PORTAL_LABELS, STATUS_LABELS } from "@/lib/labels";
import type { Tender, TenderStatus } from "@/lib/types";
import { GetDocuments } from "./GetDocuments";

const text = (v: string | number | null | undefined) => (v === null || v === undefined || v === "" ? DASH : String(v));
const days = (v: number | null) => (v === null ? DASH : `${v} days`);

function facts(t: Tender): [string, string][] {
  const emd = t.emd_exempt ? `${formatInr(t.emd_inr)} (exempt)` : formatInr(t.emd_inr);
  return [
    ["Reference no.", text(t.reference_no)],
    ["Tender ID", t.portal_ref],
    ["Authority", text(t.authority)],
    ["Organisation", text(t.organisation_chain?.split("||").join(" › "))],
    ["Ministry", text(t.ministry)],
    ["Department", text(t.department)],
    ["Location", text([t.location, t.pincode].filter(Boolean).join(" ") || null)],
    ["Category", text(t.category)],
    ["Contract type", text(t.contract_type)],
    ["Covers", text(t.covers)],
    ["Value", formatInr(t.value_inr)],
    ["EMD", emd],
    ["Tender fee", formatInr(t.tender_fee_inr)],
    ["Published", formatIst(t.published_at)],
    ["Closing", formatIst(t.closing_at)],
    ["Opening", formatIst(t.opening_at)],
    ["Bid validity", days(t.bid_validity_days)],
    ["Period of work", days(t.work_period_days)],
  ];
}

export function TenderDetail({ id }: { id: string }) {
  const { data: t, error, mutate } = useSWR<Tender, ApiError>(`tenders/${encodeURIComponent(id)}`, fetcher);
  const [saveError, setSaveError] = useState<string | null>(null);

  if (error?.status === 404) {
    return (
      <Card>
        <p className="text-slate-700">Tender not found.</p>
        <Link href="/tenders" className="mt-2 inline-block text-sm text-blue-800 hover:underline">
          Back to tenders
        </Link>
      </Card>
    );
  }
  if (error) return <ErrorPanel message={error.detail} onRetry={() => mutate()} />;
  if (!t) return <p className="text-sm text-slate-500">Loading tender…</p>;

  async function changeStatus(status: TenderStatus) {
    setSaveError(null);
    try {
      const updated = await apiSend<Tender>("PATCH", `tenders/${t!.id}/status`, { status });
      await mutate(updated, { revalidate: false });
    } catch (e) {
      setSaveError((e as ApiError).detail);
    }
  }

  return (
    <div className="space-y-4">
      <Link href="/tenders" className="text-sm text-blue-800 hover:underline">
        ← Tenders
      </Link>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <h1 className="text-xl font-semibold text-slate-900">{t.title}</h1>
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">
            <span>{PORTAL_LABELS[t.portal]}</span>
            <StatusBadge status={t.status} />
            <ClosingBadge closingAt={t.closing_at} />
          </div>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <GetDocuments tender={t} />
          {t.portal_url && (
            <a href={t.portal_url} target="_blank" rel="noopener noreferrer" className="text-sm text-blue-800 hover:underline">
              Open on portal ↗
            </a>
          )}
          <label className="text-sm">
            <span className="mb-1 block text-xs font-medium text-slate-600">Status</span>
            <Select aria-label="Status" value={t.status} onChange={(e) => changeStatus(e.target.value as TenderStatus)}>
              {Object.entries(STATUS_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </Select>
          </label>
        </div>
      </div>

      {saveError && <ErrorPanel message={saveError} />}
      {t.documents_changed && (
        <div className="rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          New documents were published for this tender (corrigendum).
        </div>
      )}

      <Card>
        <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
          {facts(t).map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs font-medium uppercase tracking-wide text-slate-500">{label}</dt>
              <dd className="text-sm text-slate-900">{value}</dd>
            </div>
          ))}
        </dl>
      </Card>

      <Card>
        <h2 className="mb-2 text-sm font-semibold text-slate-900">Documents on the portal</h2>
        {t.expected_documents.length === 0 ? (
          <p className="text-sm text-slate-500">No documents listed yet</p>
        ) : (
          <ul className="list-inside list-disc text-sm text-slate-800">
            {t.expected_documents.map((d) => (
              <li key={d}>{d}</li>
            ))}
          </ul>
        )}
      </Card>
    </div>
  );
}
