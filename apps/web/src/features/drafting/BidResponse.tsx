"use client";

import { type FormEvent, useId, useState } from "react";
import { Badge, Button, ErrorPanel, Textarea } from "@/components/ui";
import { aiErrorMessage, SourceList } from "@/features/ai/evidence";
import { apiSend } from "@/lib/api";
import type { BidDocument, BidResponseEvidence, BidResponseResult, BidResponseSection } from "@/lib/types";

// Bid-response drafting (backend app/ai/bid_response.py): Claude writes narrative sections of the technical bid from
// the tender and the company's records; every paragraph is held to the records it cites. The result is an ordinary
// bid document (source "ai") in the drafts list, returned here with its evidence and what the team must supply.

export const SECTIONS: { key: BidResponseSection; label: string }[] = [
  { key: "company_introduction", label: "Company introduction" },
  { key: "technical_approach", label: "Technical approach" },
  { key: "methodology", label: "Project methodology" },
  { key: "relevant_experience", label: "Relevant project experience" },
  { key: "resource_deployment", label: "Resource deployment plan" },
  { key: "compliance_statement", label: "Technical compliance statement" },
  { key: "undertakings", label: "Undertakings and declarations" },
];
const DEFAULT_SECTIONS: BidResponseSection[] = ["company_introduction", "technical_approach", "methodology", "relevant_experience"];
const MAX_INSTRUCTIONS = 2000;

const PARAGRAPH_STATUS: Record<BidResponseEvidence["status"], { label: string; tone: "green" | "grey" | "red" | "amber" }> = {
  supported: { label: "Backed by company records", tone: "green" },
  general: { label: "General text, no company facts", tone: "grey" },
  unsupported: { label: "Removed: for the team to write", tone: "red" },
  outdated: { label: "Cites only expired documents", tone: "amber" },
};

/** The draft's sections and paragraphs, read back from its markup ("## " headings, blank lines between paragraphs),
 *  so each paragraph's evidence can be shown next to its text. */
export function outline(body: string): { heading: string; paragraphs: string[] }[] {
  const sections: { heading: string; paragraphs: string[] }[] = [];
  for (const block of body.split(/\n\s*\n/)) {
    const text = block.trim();
    if (!text || text.startsWith("# ") || text === "[[signature]]") continue;
    if (text.startsWith("## ")) sections.push({ heading: text.slice(3).trim(), paragraphs: [] });
    else sections.at(-1)?.paragraphs.push(text);
  }
  return sections;
}

const excerpt = (text: string) => (text.length > 220 ? `${text.slice(0, 220).trimEnd()}…` : text);

function Evidence({ result }: { result: BidResponseResult }) {
  const parts = outline(result.document.body);
  const bySection = new Map<number, BidResponseEvidence[]>();
  for (const e of result.evidence) bySection.set(e.section, [...(bySection.get(e.section) ?? []), e]);
  return (
    <div className="space-y-4">
      {[...bySection.entries()].map(([section, paragraphs]) => (
        <div key={section}>
          <p className="text-[13px] font-medium text-ink">{parts[section]?.heading ?? `Section ${section + 1}`}</p>
          <ul className="mt-1.5 space-y-2.5">
            {paragraphs.map((e) => {
              const s = PARAGRAPH_STATUS[e.status] ?? PARAGRAPH_STATUS.general;
              const text = parts[section]?.paragraphs[e.paragraph];
              return (
                <li key={e.paragraph} className="rounded-xl border border-line bg-surface px-3.5 py-2.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[12px] text-ink-3">Paragraph {e.paragraph + 1}</span>
                    <Badge tone={s.tone}>{s.label}</Badge>
                  </div>
                  {text && <p className="mt-1 text-[12.5px] leading-relaxed text-ink-2">{excerpt(text)}</p>}
                  <div className="mt-1.5">
                    <SourceList sources={e.sources} />
                  </div>
                  {e.dropped_refs.length > 0 && (
                    <p className="mt-1 text-[12px] text-bad">Cited records that don&apos;t exist (dropped): {e.dropped_refs.join(", ")}</p>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </div>
  );
}

/** Choose sections, add instructions, draft; then the new document's evidence and the inputs it still needs. */
export function BidResponse({
  tenderId,
  onCreated,
  onReview,
}: {
  tenderId: string;
  onCreated: (doc: BidDocument) => void | Promise<void>;
  onReview: (doc: BidDocument) => void;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [sections, setSections] = useState<BidResponseSection[]>(DEFAULT_SECTIONS);
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BidResponseResult | null>(null);

  const toggle = (key: BidResponseSection) =>
    setSections((s) => (s.includes(key) ? s.filter((k) => k !== key) : SECTIONS.map((x) => x.key).filter((k) => k === key || s.includes(k))));

  async function draft(e: FormEvent) {
    e.preventDefault();
    if (sections.length === 0) {
      setError("Choose at least one section.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const res = await apiSend<BidResponseResult>("POST", `tenders/${encodeURIComponent(tenderId)}/bid-response`, { sections, instructions: instructions.trim() });
      setResult(res);
      await onCreated(res.document);
    } catch (err) {
      setError(aiErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-xl border border-line bg-subtle/60 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h3 className="text-[13px] font-medium text-ink">Technical bid narrative (AI)</h3>
          <p className="text-[12.5px] leading-relaxed text-ink-2">
            Claude drafts sections such as the approach and methodology from the tender and your company&apos;s records. Every paragraph cites the records it
            rests on; anything it can&apos;t support is left blank for you.
          </p>
        </div>
        {!open && (
          <Button size="sm" variant="secondary" onClick={() => setOpen(true)}>
            Draft with AI
          </Button>
        )}
      </div>

      {open && (
        <form onSubmit={draft} className="mt-4 space-y-4" noValidate>
          <fieldset>
            <legend className="text-[12.5px] font-medium text-ink-2">Sections</legend>
            <div className="mt-2 grid gap-2 sm:grid-cols-2">
              {SECTIONS.map((s) => (
                <label key={s.key} className="flex items-center gap-2 text-[13px] text-ink">
                  <input type="checkbox" checked={sections.includes(s.key)} onChange={() => toggle(s.key)} className="h-4 w-4 accent-navy" />
                  {s.label}
                </label>
              ))}
            </div>
          </fieldset>
          <div>
            <label htmlFor={`${id}-instructions`} className="block text-[12.5px] font-medium text-ink-2">
              Instructions (optional)
            </label>
            <Textarea
              id={`${id}-instructions`}
              className="mt-1"
              rows={3}
              maxLength={MAX_INSTRUCTIONS}
              value={instructions}
              placeholder="e.g. Stress our O&M experience in Jharkhand; keep each section short."
              onChange={(e) => setInstructions(e.target.value)}
            />
          </div>
          {error && <ErrorPanel message={error} />}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={busy}>
              {busy ? "Drafting… (a minute or two)" : "Draft sections"}
            </Button>
            <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
              Close
            </Button>
          </div>
        </form>
      )}

      {result && (
        <div className="mt-5 space-y-4 border-t border-line pt-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-[13px] text-ink">
              Drafted <span className="font-medium">{result.document.title}</span>; it is in the drafts list above.
            </p>
            <Button size="sm" variant="secondary" onClick={() => onReview(result.document)} aria-label={`Review ${result.document.title}`}>
              Review
            </Button>
          </div>
          {result.inputs_needed.length > 0 && (
            <div>
              <p className="text-[12px] font-medium text-ink-2">Before submitting, the team must supply</p>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-[12.5px] leading-relaxed text-ink">
                {result.inputs_needed.map((t) => (
                  <li key={t}>{t}</li>
                ))}
              </ul>
            </div>
          )}
          <Evidence result={result} />
        </div>
      )}
    </div>
  );
}
