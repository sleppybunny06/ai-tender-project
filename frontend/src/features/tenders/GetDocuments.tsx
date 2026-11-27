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
    <div className="max-w-xs space-y-1 text-sm">
      {mine ? (
        <div className="space-y-2 rounded-md border border-green-300 bg-green-50 p-2 text-green-900">
          <p>
            Collecting documents until {istTime.format(new Date(active.expires_at))} IST. Downloads from the portal are sent here by the
            Send to Tender App extension.
          </p>
          <Button variant="secondary" onClick={stop} disabled={busy}>
            Stop
          </Button>
        </div>
      ) : (
        <>
          <Button onClick={start} disabled={busy}>
            Get documents
          </Button>
          {active && (
            <p className="text-xs text-slate-600">
              Collecting for another tender: {active.title}. Get documents here switches to this one.
            </p>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="text-xs text-red-700">
          {error}
        </p>
      )}
    </div>
  );
}
