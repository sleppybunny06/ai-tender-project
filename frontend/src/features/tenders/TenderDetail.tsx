"use client";

import Link from "next/link";
import { useState } from "react";
import useSWR, { useSWRConfig } from "swr";
import { ClosingBadge, StatusBadge } from "@/components/badges";
import { BackLink, PageBody, PageHeader } from "@/components/page";
import { Card, ErrorPanel, Eyebrow, Notice, Select, buttonClass, smallLabelClass } from "@/components/ui";
import { TenderFilesPanel } from "@/features/files/TenderFilesPanel";
import { ChecklistPanel } from "@/features/reading/ChecklistPanel";
import { ReadingPanel } from "@/features/reading/ReadingPanel";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { DASH, formatInr, formatIst } from "@/lib/format";
import { PORTAL_LABELS, STATUS_LABELS } from "@/lib/labels";
import type { Tender, TenderStatus } from "@/lib/types";
import { GetDocuments } from "./GetDocuments";

const text = (v: string | number | null | undefined) => (v === null || v === undefined || v === "" ? DASH : String(v));
const days = (v: number | null) => (v === null ? DASH : `${v} days`);
const emdText = (t: Tender) => (t.emd_exempt ? `${formatInr(t.emd_inr)} (exempt)` : formatInr(t.emd_inr));

const rawText = (t: Tender, key: string) => (typeof t.raw?.[key] === "string" ? (t.raw[key] as string) : null);

// GeM has no page per bid, only documents it always serves as downloads, so its links say what they
// fetch. A reverse auction links its original bid's document (specifications, terms, annexure links)
// and, from raw.ra_url, the auction's own document or schedules page.
function gemLabel(url: string): string {
  if (url.includes("/list-ra-schedules/")) return "RA schedules on GeM ↗";
  if (/\/show(direct)?radocumentPdf\//.test(url)) return "Download RA document ↓";
  if (url.includes("/showbidDocument/")) return "Download bid document ↓";
  return "Open on GeM ↗";
}

function portalLinks(t: Tender): { href: string; label: string }[] {
  if (t.portal !== "gem") return t.portal_url ? [{ href: t.portal_url, label: "Open on portal ↗" }] : [];
  return [t.portal_url, rawText(t, "ra_url")].filter((u): u is string => !!u).map((href) => ({ href, label: gemLabel(href) }));
}

function facts(t: Tender): [string, string][] {
  const parentBid = rawText(t, "parent_bid_number");
  return [
    ["Reference no.", text(t.reference_no)],
    ["Tender ID", t.portal_ref],
    ...(parentBid ? [["Original bid", parentBid] as [string, string]] : []),
    ["Authority", text(t.authority)],
    ["Organisation", text(t.organisation_chain?.split("||").join(" › "))],
    ["Ministry", text(t.ministry)],
    ["Department", text(t.department)],
    ["Location", text([t.location, t.pincode].filter(Boolean).join(" ") || null)],
    ["Category", text(t.category)],
    ["Contract type", text(t.contract_type)],
    ["Covers", text(t.covers)],
    ["Value", formatInr(t.value_inr)],
    ["EMD", emdText(t)],
    ["Tender fee", formatInr(t.tender_fee_inr)],
    ["Published", formatIst(t.published_at)],
    ["Closing", formatIst(t.closing_at)],
    ["Opening", formatIst(t.opening_at)],
    ["Bid validity", days(t.bid_validity_days)],
    ["Period of work", days(t.work_period_days)],
  ];
}

const back = <BackLink href="/tenders">Tenders</BackLink>;

export function TenderDetail({ id }: { id: string }) {
  const { data: t, error, mutate } = useSWR<Tender, ApiError>(`tenders/${encodeURIComponent(id)}`, fetcher);
  const { mutate: mutateKey } = useSWRConfig();
  const [saveError, setSaveError] = useState<string | null>(null);

  if (error?.status === 404) {
    return (
      <PageBody>
        <Card className="max-w-lg">
          <p className="text-[15px] font-medium tracking-[-0.02em] text-ink">Tender not found.</p>
          <Link href="/tenders" className="mt-3 inline-block text-[13.5px] text-ink-2 underline decoration-ink-3 underline-offset-4 hover:text-ink">
            Back to tenders
          </Link>
        </Card>
      </PageBody>
    );
  }
  if (error)
    return (
      <PageBody>
        <ErrorPanel message={error.detail} onRetry={() => mutate()} />
      </PageBody>
    );
  if (!t)
    return (
      <PageBody>
        <p className="text-[13.5px] text-ink-2">Loading tender…</p>
      </PageBody>
    );

  async function changeStatus(status: TenderStatus) {
    setSaveError(null);
    try {
      const updated = await apiSend<Tender>("PATCH", `tenders/${t!.id}/status`, { status });
      await mutate(updated, { revalidate: false });
    } catch (e) {
      setSaveError((e as ApiError).detail);
    }
  }

  const keyFigures: [string, string][] = [
    ["Value", formatInr(t.value_inr)],
    ["EMD", emdText(t)],
    ["Closes", formatIst(t.closing_at)],
  ];

  return (
    <>
      <PageHeader
        size="md"
        back={back}
        eyebrow={PORTAL_LABELS[t.portal]}
        title={t.title}
        actions={
          <>
            <GetDocuments tender={t} />
            {portalLinks(t).map(({ href, label }) => (
              <a key={href} href={href} target="_blank" rel="noopener noreferrer" className={buttonClass("secondary")}>
                {label}
              </a>
            ))}
            <label>
              <span className={smallLabelClass}>Status</span>
              <Select aria-label="Status" value={t.status} onChange={(e) => changeStatus(e.target.value as TenderStatus)}>
                {Object.entries(STATUS_LABELS).map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </Select>
            </label>
          </>
        }
      >
        <div className="flex flex-wrap items-center gap-2 pt-1">
          <StatusBadge status={t.status} />
          <ClosingBadge closingAt={t.closing_at} />
        </div>
      </PageHeader>

      <PageBody>
        {saveError && <ErrorPanel message={saveError} />}
        {t.documents_changed && <Notice>New documents were published for this tender (corrigendum).</Notice>}

        <div className="grid grid-cols-1 divide-y divide-line rounded-xl border border-line bg-surface sm:grid-cols-3 sm:divide-x sm:divide-y-0">
          {keyFigures.map(([label, value]) => (
            <div key={label} className="px-6 py-5">
              <Eyebrow>{label}</Eyebrow>
              <p className="mt-2 text-[1.5rem] font-medium leading-tight tracking-[-0.035em] text-ink tabular-nums">{value}</p>
            </div>
          ))}
        </div>

        <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_420px]">
          <Card className="sm:p-7">
            <Eyebrow as="h2">Tender details</Eyebrow>
            <dl className="mt-6 grid grid-cols-1 gap-x-10 gap-y-6 sm:grid-cols-2">
              {facts(t).map(([label, value]) => (
                <div key={label} className="min-w-0">
                  <dt className="text-[12px] font-medium text-ink-2">{label}</dt>
                  <dd className="mt-1 break-words text-[14px] leading-relaxed text-ink">{value}</dd>
                </div>
              ))}
            </dl>
          </Card>

          <TenderFilesPanel
            tenderId={t.id}
            portal={t.portal}
            onChanged={() => {
              void mutate(); // the status may have moved to "Documents received"
              void mutateKey(`tenders/${encodeURIComponent(t.id)}/analysis`); // reading may have started by itself
            }}
          />
        </div>

        <ReadingPanel tenderId={t.id} portal={t.portal} onChanged={() => mutate()} />
        <ChecklistPanel tenderId={t.id} />
      </PageBody>
    </>
  );
}
