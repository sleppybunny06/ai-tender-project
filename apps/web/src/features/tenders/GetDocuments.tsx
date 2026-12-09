"use client";

import { useState } from "react";
import useSWR from "swr";
import { Button, cx } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import type { ActiveTender, Tender, TenderStatus } from "@/lib/types";

// "Get documents": makes this the tender the Send to Tender App extension sends portal downloads to.
// Split in two so the page stays still when it starts: a same-size control in the header, and the
// explanation as a notice under the header that slides open.

const COLLECTABLE: TenderStatus[] = ["shortlisted", "documents_received", "analysed"];

const istTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });

export type GetDocumentsState = ReturnType<typeof useGetDocuments>;

export function useGetDocuments(tender: Tender | undefined) {
  const collectable = !!tender && COLLECTABLE.includes(tender.status);
  const { data: active, mutate } = useSWR<ActiveTender | null, ApiError>(collectable ? "active-tender" : null, fetcher);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError((e as ApiError).detail);
    } finally {
      setBusy(false);
    }
  }

  return {
    collectable,
    busy,
    error,
    mine: !!tender && active?.tender_id === tender.id,
    other: active && tender && active.tender_id !== tender.id ? active : null,
    until: active ? istTime.format(new Date(active.expires_at)) : null,
    start: () =>
      run(async () => {
        const updated = await apiSend<ActiveTender>("PUT", "active-tender", { tender_id: tender!.id });
        await mutate(updated, { revalidate: false });
        if (tender!.portal_url) window.open(tender!.portal_url, "_blank", "noopener,noreferrer");
      }),
    stop: () =>
      run(async () => {
        await apiSend<void>("DELETE", "active-tender");
        await mutate(null, { revalidate: false });
      }),
  };
}

// Both labels get the same width, so swapping them never nudges the controls beside them.
const CONTROL_WIDTH = "min-w-[9.75rem]";

/** Header control: "Get documents" when idle, "Stop collecting" while collecting. Same size either
 *  way, so the row never reflows; the strip under the header says what's happening. */
export function GetDocumentsControl({ docs }: { docs: GetDocumentsState }) {
  if (!docs.collectable) return null;
  return docs.mine ? (
    <Button variant="secondary" onClick={docs.stop} disabled={docs.busy} aria-busy={docs.busy} className={CONTROL_WIDTH}>
      Stop collecting
    </Button>
  ) : (
    <Button onClick={docs.start} disabled={docs.busy} aria-busy={docs.busy} className={CONTROL_WIDTH}>
      <svg aria-hidden viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" className="h-3.5 w-3.5">
        <path d="M8 2.5v8M4.5 7 8 10.5 11.5 7M3 13.5h10" />
      </svg>
      Get documents
    </Button>
  );
}

/** One slim strip under the header: collecting, another tender collecting, or an error. It opens and
 *  closes by animating its height, so the page below glides instead of jumping. */
export function GetDocumentsNotice({ docs }: { docs: GetDocumentsState }) {
  const content = docs.error
    ? { tone: "border-bad-line bg-bad-soft text-bad", role: "alert" as const, dot: false, text: docs.error }
    : docs.mine
      ? {
          tone: "border-ok-line bg-ok-soft text-ok-ink",
          role: undefined,
          dot: true,
          text: `Collecting documents until ${docs.until} IST. Download them on the portal and the Send to Tender App extension sends each file here.`,
        }
      : docs.other
        ? { tone: "border-line bg-surface text-ink-2", role: undefined, dot: false, text: `Collecting for another tender: ${docs.other.title}. Get documents here switches to this one.` }
        : null;

  // Keep showing the last message while the strip closes; dropping it at once would collapse the
  // strip to nothing before its height animation could run.
  const [kept, setKept] = useState(content);
  if (content && (content.text !== kept?.text || content.tone !== kept?.tone)) setKept(content);
  const shown = content ?? kept;
  const open = !!content;

  return (
    <div
      aria-hidden={!open}
      className={cx(
        "grid transition-[grid-template-rows,opacity,margin] duration-300 ease-out",
        open ? "grid-rows-[1fr] opacity-100" : "!mt-0 grid-rows-[0fr] opacity-0",
      )}
    >
      <div className="min-h-0 overflow-hidden">
        {shown && (
          <p role={open ? shown.role : undefined} className={cx("flex items-center gap-3 rounded-xl border px-4 py-2.5 text-[13.5px] leading-relaxed", shown.tone)}>
            {shown.dot && (
              <span aria-hidden className="relative flex h-2 w-2 shrink-0">
                <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ok opacity-40 motion-reduce:hidden" />
                <span className="relative inline-flex h-2 w-2 rounded-full bg-ok" />
              </span>
            )}
            <span>{shown.text}</span>
          </p>
        )}
      </div>
    </div>
  );
}
