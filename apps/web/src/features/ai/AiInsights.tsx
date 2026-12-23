"use client";

import { useState } from "react";
import useSWR from "swr";
import { Badge, Button, Card, ErrorPanel, Eyebrow, Notice, cx } from "@/components/ui";
import { type ApiError, apiSend, fetcher } from "@/lib/api";
import { formatIst } from "@/lib/format";
import type { AiStatus, Assessment, AssessmentResponse, Tender } from "@/lib/types";
import { EligibilityDetails, RECOMMENDATION } from "./EligibilityAssessment";
import { aiErrorMessage } from "./evidence";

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
  const [busy, setBusy] = useState<"assess" | "force" | null>(null);
  const [error, setError] = useState<string | null>(null);
  // The latest POST answer: shown at once (the tender refetch follows) and the only place `reused` is given.
  const [fresh, setFresh] = useState<Assessment | null>(null);
  const reading = tender.ai?.reading;
  const assessment = fresh ?? tender.ai?.assessment;

  if (!status?.enabled && !reading && !assessment) return null;

  /** force: assess again even when nothing it depends on has changed (otherwise the stored answer is reused). */
  async function assess(force: boolean) {
    setBusy(force ? "force" : "assess");
    setError(null);
    try {
      const res = await apiSend<AssessmentResponse>("POST", `ai/tenders/${encodeURIComponent(tender.id)}/assessment${force ? "?force=true" : ""}`);
      setFresh(res.assessment);
      onChanged();
    } catch (e) {
      setError(aiErrorMessage(e));
    } finally {
      setBusy(null);
    }
  }

  const verdict = assessment?.recommendation ? RECOMMENDATION[assessment.recommendation] : assessment ? VERDICT[assessment.verdict] : null;
  const perCriterion = assessment?.criteria !== undefined;

  return (
    <Card className="space-y-6 sm:p-7">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Eyebrow as="h2">AI insights</Eyebrow>
          <p className="mt-1 text-[13px] text-ink-2">
            Read by Claude from the documents{reading ? ` · ${formatIst(reading.at)}` : ""}. Check anything important against the source.
          </p>
        </div>
        {status?.enabled &&
          (assessment ? (
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" size="sm" onClick={() => assess(false)} disabled={busy !== null}>
                {busy === "assess" ? "Checking…" : "Update assessment"}
              </Button>
              <Button variant="secondary" size="sm" onClick={() => assess(true)} disabled={busy !== null}>
                {busy === "force" ? "Assessing… (up to a minute)" : "Re-assess"}
              </Button>
            </div>
          ) : (
            <Button size="sm" onClick={() => assess(false)} disabled={busy !== null}>
              {busy ? "Assessing… (up to a minute)" : "Should we bid?"}
            </Button>
          ))}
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

      {assessment && verdict && (
        <div className="space-y-4 border-t border-line pt-5">
          <div className="flex flex-wrap items-center gap-3">
            <Badge tone={verdict.tone}>{verdict.label}</Badge>
            <span className="text-[13px] tabular-nums text-ink-2">Fit {assessment.fit_score}/100</span>
            <span className="text-[12px] text-ink-3">assessed {formatIst(assessment.at)}</span>
          </div>
          {assessment.reused && (
            <Notice tone="info">
              Nothing this assessment depends on (criteria, company records, checks) has changed, so the saved result was shown without a new AI call. Use
              Re-assess to run it again anyway.
            </Notice>
          )}
          <p className="text-[14px] leading-relaxed text-ink">{assessment.summary}</p>
          {perCriterion && <EligibilityDetails assessment={assessment} />}
          {!perCriterion && assessment.gaps.length > 0 && (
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
