import { Badge, TableShell, cx, tableClass } from "@/components/ui";
import type {
  Assessment,
  CheckResult,
  CompanyConflict,
  CompanySource,
  CriterionAssessment,
  CriterionStatus,
  EligibilityCheck,
  Recommendation,
} from "@/lib/types";
import { SourceList, TenderQuote, refLabel } from "./evidence";

// The per-criterion half of the bid/no-bid assessment (backend app/ai/assist.py, assessment-v2): each eligibility
// criterion with the backend's own checks, Claude's reading of it and the evidence on both sides, then the checks
// that belong to no criterion (deadline, document validity, exemptions) and conflicts in the company's records.

type Tone = "green" | "red" | "amber" | "grey" | "blue";

export const RECOMMENDATION: Record<Recommendation, { label: string; tone: Tone }> = {
  BID: { label: "Bid", tone: "green" },
  NO_BID: { label: "Don't bid", tone: "red" },
  REVIEW: { label: "Needs a closer look", tone: "amber" },
};

const STATUS: Record<CriterionStatus, { label: string; tone: Tone }> = {
  COMPLIANT: { label: "Compliant", tone: "green" },
  NON_COMPLIANT: { label: "Not compliant", tone: "red" },
  PARTIALLY_COMPLIANT: { label: "Partly compliant", tone: "amber" },
  NEEDS_VERIFICATION: { label: "Needs verification", tone: "amber" },
  MISSING_INFORMATION: { label: "Missing information", tone: "grey" },
};

const RESULT: Record<CheckResult, { label: string; tone: Tone }> = {
  pass: { label: "Pass", tone: "green" },
  fail: { label: "Fail", tone: "red" },
  insufficient_data: { label: "Not enough data", tone: "amber" },
  info: { label: "Info", tone: "blue" },
};

const CHECK_KIND: Record<string, string> = {
  deadline: "Deadline",
  turnover: "Turnover",
  registration: "Registration",
  similar_work: "Similar work",
  net_worth: "Net worth",
  document_validity: "Document validity",
  exemption: "Exemption",
};

const CATEGORY: Record<string, string> = {
  turnover: "Turnover",
  average_turnover: "Average turnover",
  net_worth: "Net worth",
  similar_work: "Similar work",
  blacklisting: "Blacklisting",
  joint_venture: "Joint venture",
  oem_authorisation: "OEM authorisation",
  msme_startup: "MSE / startup",
  certification: "Certification",
  registration: "Registration",
  other: "Other",
};

export const categoryLabel = (c: string) => CATEGORY[c] ?? c.replace(/_/g, " ");

export function CheckBadge({ result }: { result: CheckResult }) {
  const r = RESULT[result] ?? RESULT.info;
  return <Badge tone={r.tone}>{r.label}</Badge>;
}

/** A check's ref by name: the resolved record's own name when the criterion cites it, else what the ref says. */
function refName(ref: string, sources: CompanySource[]): string {
  const s = sources.find((x) => x.ref === ref);
  return s?.source === "library" && s.file_name ? s.file_name : refLabel(ref);
}

function CheckItem({ check, sources = [] }: { check: EligibilityCheck; sources?: CompanySource[] }) {
  return (
    <li className="space-y-1">
      <div className="flex flex-wrap items-center gap-1.5">
        <CheckBadge result={check.result} />
        <span className="text-[12px] font-medium text-ink-2">{CHECK_KIND[check.kind] ?? check.kind}</span>
      </div>
      <p className="text-[12.5px] leading-relaxed text-ink">{check.detail}</p>
      {check.evidence_refs.length > 0 && <p className="text-[12px] text-ink-3">Based on: {check.evidence_refs.map((r) => refName(r, sources)).join("; ")}</p>}
    </li>
  );
}

function CriterionRow({ c }: { c: CriterionAssessment }) {
  const s = STATUS[c.status] ?? STATUS.NEEDS_VERIFICATION;
  return (
    <tr className="align-top">
      <td className={cx(tableClass.td, "min-w-[240px] max-w-[360px]")}>
        <p className="leading-relaxed text-ink">{c.requirement}</p>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <Badge tone="grey">{categoryLabel(c.category)}</Badge>
          {c.hard ? <Badge tone="slate">Disqualifying</Badge> : <Badge tone="grey">Not disqualifying</Badge>}
        </div>
        <div className="mt-2">
          <TenderQuote evidence={c.tender_source} />
        </div>
      </td>
      <td className={cx(tableClass.td, "min-w-[220px]")}>
        {c.checks.length === 0 ? (
          <p className="text-[12.5px] text-ink-3">No backend check for this kind of criterion.</p>
        ) : (
          <ul className="space-y-3">
            {c.checks.map((check, i) => (
              <CheckItem key={`${check.kind}-${i}`} check={check} sources={c.company_sources} />
            ))}
          </ul>
        )}
      </td>
      <td className={cx(tableClass.td, "min-w-[240px]")}>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={s.tone}>{s.label}</Badge>
          {c.risk === "high" && <Badge tone="red">High risk</Badge>}
          {c.relies_on_exemption && <Badge tone="blue">Relies on an exemption</Badge>}
        </div>
        {c.explanation && <p className="mt-1.5 text-[12.5px] leading-relaxed text-ink">{c.explanation}</p>}
        {c.action_required && <p className="mt-1 text-[12.5px] leading-relaxed text-ink">→ {c.action_required}</p>}
      </td>
      <td className={cx(tableClass.td, "min-w-[220px]")}>
        {c.company_evidence && <p className="mb-1.5 text-[12.5px] leading-relaxed text-ink-2">{c.company_evidence}</p>}
        <SourceList sources={c.company_sources} empty="No company record cited." />
      </td>
    </tr>
  );
}

function Conflicts({ conflicts }: { conflicts: CompanyConflict[] }) {
  if (conflicts.length === 0) return null;
  return (
    <div>
      <p className="text-[12px] font-medium text-ink-2">Conflicts in the company&apos;s records</p>
      <ul className="mt-1.5 space-y-2">
        {conflicts.map((c) => (
          <li key={`${c.field}:${c.document_value}`} className="rounded-xl border border-red-200 bg-red-50/50 px-4 py-3 text-[13px] leading-relaxed">
            <p className="font-medium text-ink">{c.field.replace(/_/g, " ")}</p>
            <p className="text-ink-2">
              Profile: <span className="text-ink">{c.profile_value}</span> · {c.source.file_name ?? "A document"}
              {c.source.page ? ` (page ${c.source.page})` : ""}: <span className="text-ink">{c.document_value}</span>
            </p>
            {c.source.quote && <p className="mt-1 text-[12.5px] text-ink-3">“{c.source.quote}”</p>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Recommendation (and Claude's own, when the backend overruled it), the criteria table, other checks, conflicts. */
export function EligibilityDetails({ assessment }: { assessment: Assessment }) {
  const criteria = assessment.criteria ?? [];
  const general = (assessment.checks ?? []).filter((c) => c.criterion_index === null);
  const overruled = assessment.ai_recommendation && assessment.recommendation && assessment.ai_recommendation !== assessment.recommendation;
  const overrides = assessment.overrides ?? [];

  return (
    <div className="space-y-5">
      {overruled && (
        <div className="rounded-xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-[13px] leading-relaxed text-amber-950">
          <p>
            Claude recommended <strong>{RECOMMENDATION[assessment.ai_recommendation!].label}</strong>; the backend&apos;s checks lowered it to{" "}
            <strong>{RECOMMENDATION[assessment.recommendation!].label}</strong>.
          </p>
        </div>
      )}
      {overrides.length > 0 && (
        <div>
          <p className="text-[12px] font-medium text-ink-2">Corrections the backend made to the AI&apos;s answer</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-[13px] leading-relaxed text-ink">
            {overrides.map((o) => (
              <li key={o}>{o}</li>
            ))}
          </ul>
        </div>
      )}

      <div>
        <p className="text-[12px] font-medium text-ink-2">Eligibility criteria ({criteria.length})</p>
        {criteria.length === 0 ? (
          <p className="mt-1.5 text-[13px] text-ink-2">No eligibility criteria were read from the documents, so nothing could be checked one by one.</p>
        ) : (
          <div className="mt-2">
            <TableShell>
              <table className={tableClass.table}>
                <thead className={tableClass.thead}>
                  <tr>
                    <th className={tableClass.th}>Criterion and tender source</th>
                    <th className={tableClass.th}>Backend checks</th>
                    <th className={tableClass.th}>AI assessment</th>
                    <th className={tableClass.th}>Company evidence</th>
                  </tr>
                </thead>
                <tbody className={tableClass.tbody}>
                  {criteria.map((c) => (
                    <CriterionRow key={c.index} c={c} />
                  ))}
                </tbody>
              </table>
            </TableShell>
          </div>
        )}
      </div>

      {general.length > 0 && (
        <div>
          <p className="text-[12px] font-medium text-ink-2">Other checks</p>
          <ul className="mt-2 space-y-3 rounded-xl border border-line bg-subtle px-4 py-3">
            {general.map((check, i) => (
              <CheckItem key={`${check.kind}-${i}`} check={check} />
            ))}
          </ul>
        </div>
      )}

      <Conflicts conflicts={assessment.company_conflicts ?? []} />
    </div>
  );
}
