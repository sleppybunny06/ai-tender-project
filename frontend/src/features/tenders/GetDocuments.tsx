"use client";

import { useState } from "react";
import useSWR from "swr";
import { Button } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import type { ActiveTender, Tender, TenderStatus } from "@/lib/types";

// "Get documents": makes this the tender the Send to Tender App extension sends portal downloads to.

const COLLECTABLE: TenderStatus[] = ["shortlisted", "documents_received", "analysed"];

const istTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });

export function GetDocuments({ tender }: { tender: Tender }) {
  const collectable = COLLECTABLE.includes(tender.status);
  const { data: active, mutate } = useSWR<ActiveTender | null, ApiError>(collectable ? "active-tender" : null, fetcher);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!collectable) return null;
  const mine = active?.tender_id === tender.id;

  async function start() {
    setBusy(true);
    setError(null);
    try {
      const updated = await apiSend<ActiveTender>("PUT", "active-tender", { tender_id: tender.id });
      await mutate(updated, { revalidate: false });
      if (tender.portal_url) window.open(tender.portal_url, "_blank", "noopener,noreferrer");
    } catch (e) {
      setError((e as ApiError).detail);
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    setBusy(true);
    setError(null);
    try {
      await apiSend<void>("DELETE", "active-tender");
      await mutate(null, { revalidate: false });
    } catch (e) {
      setError((e as ApiError).detail);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="max-w-xs space-y-1.5">
      {mine ? (
        <div className="flex items-start gap-3 rounded-xl border border-line bg-surface px-3.5 py-3">
          <span aria-hidden className="relative mt-1.5 flex h-2 w-2 shrink-0">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-ok opacity-40 motion-reduce:hidden" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-ok" />
          </span>
          <p className="min-w-0 flex-1 text-[12.5px] leading-relaxed text-ink-2">
            Collecting documents until {istTime.format(new Date(active.expires_at))} IST. Downloads from the portal are sent here by the
            Send to Tender App extension.
          </p>
          <Button variant="secondary" size="sm" onClick={stop} disabled={busy}>
            Stop
          </Button>
        </div>
      ) : (
        <>
          <Button onClick={start} disabled={busy}>
            Get documents
          </Button>
          {active && (
            <p className="text-[12px] leading-relaxed text-ink-3">
              Collecting for another tender: {active.title}. Get documents here switches to this one.
            </p>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="text-[12px] leading-relaxed text-bad">
          {error}
        </p>
      )}
    </div>
  );
}
