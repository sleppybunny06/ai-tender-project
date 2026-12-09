"use client";

import { useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Eyebrow, cx } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { formatIst } from "@/lib/format";
import type { AiStatus, Assessment, Tender } from "@/lib/types";

const VERDICT: Record<Assessment["verdict"], { label: string; tone: "green" | "red" | "amber" }> = {
  bid: { label: "Bid", tone: "green" },
  no_bid: { label: "Don't bid", tone: "red" },
  review: { label: "Needs a closer look", tone: "amber" },
};

export function useAiStatus() {
  return useSWR<AiStatus, ApiError>("ai/status", fetcher, { revalidateOnFocus: false });
}

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div>
      <p className="text-[12px] font-medium text-ink-2">{title}</p>
      <ul className="mt-1.5 list-disc space-y-1 pl-5 text-[13.5px] leading-relaxed text-ink">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

/** Claude's summary and risks from reading the documents, and the bid/no-bid assessment. */
export function AiInsights({ tender, onChanged }: { tender: Tender; onChanged: () => void }) {
  const { data: status } = useAiStatus();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const reading = tender.ai?.reading;
  const assessment = tender.ai?.assessment;

  if (!status?.enabled && !reading && !assessment) return null;

  async function assess() {
    setBusy(true);
    setError(null);
    try {
      await apiSend("POST", `ai/tenders/${tender.id}/assessment`);
      onChanged();
    } catch (e) {
      setError((e as ApiError).detail);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-6 sm:p-7">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Eyebrow as="h2">AI insights</Eyebrow>
          <p className="mt-1 text-[13px] text-ink-2">
            Read by Claude from the documents{reading ? ` · ${formatIst(reading.at)}` : ""}. Check anything important against the source.
          </p>
        </div>
        {status?.enabled && (
          <Button variant={assessment ? "secondary" : "primary"} size="sm" onClick={assess} disabled={busy}>
            {busy ? "Assessing… (up to a minute)" : assessment ? "Assess again" : "Should we bid?"}
          </Button>
        )}
      </div>
      {error && <ErrorPanel message={error} />}

      {reading ? (
        <div className="space-y-4">
          <p className="text-[14px] leading-relaxed text-ink">{reading.summary}</p>
          {reading.cut && <p className="text-[12.5px] text-ink-3">The documents were long: only the first part was read by AI.</p>}
          <List title="Watch out for" items={reading.risks} />
        </div>
      ) : (
        <p className="text-[13.5px] text-ink-2">No AI summary yet: it appears after the documents are read.</p>
      )}

      {assessment && (
        <div className="space-y-4 border-t border-line pt-5">
          <div className="flex flex-wrap items-center gap-3">
            <Badge tone={VERDICT[assessment.verdict].tone}>{VERDICT[assessment.verdict].label}</Badge>
            <span className="text-[13px] tabular-nums text-ink-2">Fit {assessment.fit_score}/100</span>
            <span className="text-[12px] text-ink-3">assessed {formatIst(assessment.at)}</span>
          </div>
          <p className="text-[14px] leading-relaxed text-ink">{assessment.summary}</p>
          {assessment.gaps.length > 0 && (
            <div>
              <p className="text-[12px] font-medium text-ink-2">Gaps</p>
              <ul className="mt-1.5 space-y-2">
                {assessment.gaps.map((g) => (
                  <li key={g.criterion} className="rounded-xl border border-line bg-subtle px-4 py-3 text-[13.5px] leading-relaxed">
                    <p className="font-medium text-ink">{g.criterion}</p>
                    <p className="text-ink-2">{g.issue}</p>
                    <p className={cx("mt-1 text-ink")}>→ {g.fix}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <div className="grid gap-5 sm:grid-cols-2">
            <List title="Strengths" items={assessment.strengths} />
            <List title="Missing documents" items={assessment.missing_documents} />
            <List title="Next steps" items={assessment.next_steps} />
            <List title="Ask the authority (pre-bid)" items={assessment.questions_for_authority} />
          </div>
        </div>
      )}
    </Card>
  );
}
