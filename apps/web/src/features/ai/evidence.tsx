import { Badge } from "@/components/ui";
import type { ApiError } from "@/lib/api";
import { formatDate, formatInr } from "@/lib/format";
import type { CompanySource, EvidenceStatus, TenderEvidence } from "@/lib/types";
import { fieldLabel } from "@/features/company/fieldLabels";

// Shared by the AI screens: what an AI error means, and how a source (a tender quote or a company record) reads.

/** The message for a failed AI request. The backend answers 503 when AI isn't set up (no API key) and 502 when
 *  Claude couldn't answer (API error, refusal, cut-off answer, or the monthly budget is used up). */
export function aiErrorMessage(e: unknown): string {
  const err = e as ApiError;
  if (err?.status === 503) return `AI is not available: ${err.detail}`;
  if (err?.status === 502) return `The AI could not answer: ${err.detail}`;
  return err?.detail ?? String(e);
}

const EVIDENCE: Record<EvidenceStatus, { label: string; tone: "green" | "amber" | "grey" }> = {
  verified: { label: "Quote verified", tone: "green" },
  unverified: { label: "Quote not found in the document", tone: "amber" },
  no_source: { label: "No source", tone: "grey" },
};

export function EvidenceBadge({ status }: { status: EvidenceStatus }) {
  const e = EVIDENCE[status] ?? EVIDENCE.no_source;
  return <Badge tone={e.tone}>{e.label}</Badge>;
}

/** A tender claim's source: file, page, the quoted text and whether the quote was found on that page. */
export function TenderQuote({ evidence }: { evidence: TenderEvidence | null | undefined }) {
  if (!evidence) return null;
  const where = [evidence.file_name, evidence.page ? `page ${evidence.page}` : null].filter(Boolean).join(", ");
  return (
    <div className="space-y-1 text-[12.5px] leading-relaxed">
      <div className="flex flex-wrap items-center gap-1.5">
        <EvidenceBadge status={evidence.status} />
        {where && <span className="text-ink-2">{where}</span>}
      </div>
      {evidence.quote && <blockquote className="border-l-2 border-line pl-2.5 text-ink-2">“{evidence.quote}”</blockquote>}
      {evidence.note && <p className="text-ink-3">{evidence.note}</p>}
    </div>
  );
}

const RECORD_STATUS: Record<string, { label: string; tone: "green" | "amber" | "red" | "grey" | "blue" }> = {
  confirmed: { label: "Confirmed", tone: "green" },
  extracted: { label: "Read from a document, not confirmed", tone: "amber" },
  conflicting: { label: "Conflicting", tone: "red" },
  valid: { label: "Valid", tone: "green" },
  no_expiry_recorded: { label: "No expiry recorded", tone: "grey" },
  expired: { label: "Expired", tone: "red" },
  expires_before_closing: { label: "Expires before closing", tone: "red" },
  missing: { label: "Missing", tone: "red" },
};

export function RecordStatusBadge({ status }: { status: string | undefined }) {
  if (!status) return null;
  const s = RECORD_STATUS[status] ?? { label: status.replace(/_/g, " "), tone: "grey" as const };
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** What a company ref points at, in words, when only the ref is known ("turnover.2024-25" → "Turnover 2024-25"). */
export function refLabel(ref: string): string {
  const [head, ...rest] = ref.split(".");
  const tail = rest.join(".");
  switch (head) {
    case "turnover":
      return `Turnover ${tail}`;
    case "net_worth":
      return `Net worth ${tail}`;
    case "profile":
      return tail.startsWith("extras.") ? `Profile: ${tail.slice(7)}` : `Profile: ${fieldLabel(tail)}`;
    case "doc":
      return "Company document";
    case "experience":
      return "Past work on the profile";
    case "director":
      return "Director on the profile";
    case "ctx":
      return tail.startsWith("tender.") ? `Tender: ${tail.slice(7).replace(/_/g, " ")}` : `Profile: ${fieldLabel(tail.replace(/^company\./, ""))}`;
    case "bid":
      return "Approved bid document";
    default:
      return ref;
  }
}

const looksLikeAmount = (ref: string) => /^(turnover|net_worth)\./.test(ref);

/** One company record a claim rests on, resolved to what it is. */
export function SourceLine({ source }: { source: CompanySource }) {
  let what: string;
  let detail: string | null = null;
  if (source.source === "library") {
    what = [source.file_name, source.doc_type && source.doc_type !== "Other" ? `(${source.doc_type})` : null].filter(Boolean).join(" ") || "Company document";
    detail = source.valid_until ? `valid until ${formatDate(source.valid_until)}` : null;
  } else if (source.source === "approved_bid_document") {
    what = `Approved bid document: ${source.title ?? source.ref}`;
    detail = source.finalised ? `finalised ${formatDate(source.finalised)}` : null;
  } else {
    const label = source.label ?? refLabel(source.ref);
    const value = source.value ? (looksLikeAmount(source.ref) ? formatInr(source.value) : source.value) : null;
    what = value ? `${label}: ${value}` : label;
    if (source.ref.startsWith("experience.") && source.completed_value_inr) detail = `completed value ${formatInr(source.completed_value_inr)}`;
    if (source.document) {
      const d = source.document;
      detail = `from ${d.doc_type && d.doc_type !== "Other" ? d.doc_type : (d.file_name ?? "a document")}${d.page ? `, page ${d.page}` : ""}`;
    }
  }
  return (
    <li className="flex flex-wrap items-center gap-1.5 text-[12.5px] leading-relaxed">
      <span className="text-ink">{what}</span>
      {detail && <span className="text-ink-3">· {detail}</span>}
      <RecordStatusBadge status={source.status} />
    </li>
  );
}

export function SourceList({ sources, empty }: { sources: CompanySource[]; empty?: string }) {
  if (sources.length === 0) return empty ? <p className="text-[12.5px] text-ink-3">{empty}</p> : null;
  return (
    <ul className="space-y-1">
      {sources.map((s) => (
        <SourceLine key={s.ref} source={s} />
      ))}
    </ul>
  );
}
