import type {
  AiUsageReport,
  Analysis,
  Assessment,
  Checklist,
  ChecklistEntry,
  CompanyProfile,
  ExtractedItem,
  FileReading,
  FormAnalysis,
  LibraryDocument,
  Reading,
  Tender,
  TenderFile,
  TenderFiles,
} from "@/lib/types";

export function tender(overrides: Partial<Tender> = {}): Tender {
  return {
    id: "t1",
    portal: "jharkhand",
    portal_ref: "2026_BCD_121399_1",
    title: "Renovation of Boundary Wall, Main Gate",
    reference_no: "BCD/Div.No.-1, Ranchi/51/ 2026-27",
    authority: "E.E. BCD, Building Division No.-1, Ranchi",
    organisation_chain: "BCD EinC||BCD CE",
    ministry: null,
    department: null,
    location: "Ranchi",
    pincode: "834001",
    category: "Civil Works - Buildings",
    contract_type: "Works",
    covers: 2,
    value_inr: "9754441.00",
    emd_inr: "195100.00",
    emd_exempt: false,
    tender_fee_inr: "10000.00",
    published_at: "2026-11-24T05:30:00Z",
    closing_at: "2099-12-01T05:30:00Z",
    opening_at: "2099-12-02T05:30:00Z",
    bid_validity_days: 30,
    work_period_days: 30,
    portal_url: "https://jharkhandtenders.gov.in/nicgep/app?page=FrontEndTendersByOrganisation&service=page",
    expected_documents: ["Tendernotice_1.pdf", "BOQ_164278.xls"],
    raw: {},
    status: "new",
    documents_changed: false,
    created_at: "2026-11-24T06:00:00Z",
    updated_at: "2026-11-24T06:00:00Z",
    ...overrides,
  };
}

export const page = (items: Tender[], total = items.length, pageNo = 1) => ({ items, total, page: pageNo, page_size: 50 });

export function tenderFile(overrides: Partial<TenderFile> = {}): TenderFile {
  return {
    id: "f1",
    stored_file_id: "s1",
    filename: "Tendernotice_1.pdf",
    kind: "tender_document",
    size: 250_000,
    content_type: "application/pdf",
    uploaded_by_name: "Asha",
    created_at: "2026-11-27T05:30:00Z",
    ...overrides,
  };
}

export const tenderFiles = (overrides: Partial<TenderFiles> = {}): TenderFiles => ({ files: [], expected: [], unexpected: [], ...overrides });

export function libraryDoc(overrides: Partial<LibraryDocument> = {}): LibraryDocument {
  return {
    id: "d1",
    doc_type: "GST certificate",
    title: "GST registration",
    filename: "GST.pdf",
    stored_file_id: "s9",
    size: 180_000,
    valid_from: "2026-04-01",
    valid_until: "2031-03-31",
    year: null,
    notes: null,
    expired: false,
    expires_soon: false,
    created_at: "2026-11-27T05:30:00Z",
    read_status: null,
    read_message: null,
    facts: [],
    ...overrides,
  };
}

export const usage = (percent: number, level: "ok" | "warn" | "critical" = "ok") => ({
  used_bytes: Math.round((1_073_741_824 * percent) / 100),
  quota_bytes: 1_073_741_824,
  percent,
  level,
});

export function companyProfile(overrides: Partial<CompanyProfile> = {}): CompanyProfile {
  return {
    id: "p1",
    legal_name: "Example Infra Pvt Ltd",
    registered_address: "12 Main Road, Ranchi 834001",
    pan: "ABCDE1234F",
    gstin: "20ABCDE1234F1Z5",
    cin: null,
    udyam: null,
    year_of_incorporation: 2015,
    signatory_name: "A. Kumar",
    signatory_designation: "Director",
    phone: "+91 90000 00000",
    email: "bids@example.com",
    bank_account_name: "Example Infra Pvt Ltd",
    bank_account_number: "000011112222",
    bank_ifsc: "SBIN0001234",
    bank_name_branch: "SBI, Main Road Ranchi",
    turnover: [{ year: "2024-25", amount_inr: "12500000.50" }],
    net_worth: [{ year: "2024-25", amount_inr: "5000000.00" }],
    extras: { "EPF code": "JH/RNC/0000000" },
    updated_at: "2026-11-27T05:30:00Z",
    ...overrides,
  };
}

export function analysis(overrides: Partial<Analysis> = {}): Analysis {
  return {
    id: "a1",
    status: "done",
    step: null,
    message: "Read 1 files (0 pages by OCR). Found 2 values, 1 required documents, 1 eligibility criteria, 1 annexures.",
    trigger: "auto",
    started_at: "2026-11-27T05:30:00Z",
    finished_at: "2026-11-27T05:31:00Z",
    created_at: "2026-11-27T05:30:00Z",
    ...overrides,
  };
}

export function fileReading(overrides: Partial<FileReading> = {}): FileReading {
  return {
    tender_file_id: "f1",
    filename: "bid.pdf",
    status: "done",
    page_count: 12,
    ocr_pages_done: 0,
    ocr_pages_total: 0,
    message: null,
    ...overrides,
  };
}

export function extractedItem(overrides: Partial<ExtractedItem> = {}): ExtractedItem {
  return {
    id: "i1",
    kind: "eligibility",
    field_key: null,
    text: "The bidder must have a valid GST registration.",
    value: null,
    doc_type: null,
    years_required: null,
    file: { tender_file_id: "f1", filename: "bid.pdf" },
    page: 2,
    snippet: "1. The bidder must have a valid GST registration.",
    source: "rule",
    needs_review: false,
    user_edited: false,
    checklist_choice: "auto",
    differs_from_portal: false,
    ...overrides,
  };
}

export function reading(overrides: Partial<Reading> = {}): Reading {
  return { analysis: analysis(), files: [fileReading()], items: [], ...overrides };
}

export function checklistEntry(overrides: Partial<ChecklistEntry> = {}): ChecklistEntry {
  return {
    item: extractedItem({ id: "r1", kind: "required_document", text: "Scanned copy of GST registration certificate.", doc_type: "GST certificate" }),
    status: "present",
    document: { id: "d1", title: "GST registration", doc_type: "GST certificate", valid_until: "2031-03-31", stored_file_id: "s9" },
    match: "type",
    warnings: [],
    ...overrides,
  };
}

export function checklist(entries: ChecklistEntry[]): Checklist {
  const count = (status: ChecklistEntry["status"]) => entries.filter((e) => e.status === status).length;
  return {
    entries,
    counts: { present: count("present"), missing: count("missing"), not_applicable: count("not_applicable"), will_arrange: count("will_arrange") },
  };
}

/** A per-criterion assessment (assessment-v2) where the backend overruled Claude's BID. */
export function assessment(overrides: Partial<Assessment> = {}): Assessment {
  return {
    verdict: "review",
    recommendation: "REVIEW",
    ai_recommendation: "BID",
    fit_score: 72,
    summary: "Recommendation BID → REVIEW: not every hard criterion is shown to be met. The work fits the company.",
    strengths: ["Civil works in Ranchi"],
    gaps: [{ criterion: "Average annual turnover of Rs. 50 lakh", issue: "Needs Verification: only one year on record", fix: "Add turnover for 2022-23 and 2023-24." }],
    missing_documents: ["CA turnover certificate"],
    questions_for_authority: [],
    next_steps: ["Add the missing turnover years."],
    criteria: [
      {
        index: 0,
        requirement: "Average annual turnover of Rs. 50 lakh in the last 3 financial years.",
        category: "average_turnover",
        hard: true,
        tender_source: { source: "tender", document_id: "f1", file_name: "NIT.pdf", page: 4, quote: "Average annual turnover of Rs. 50 lakh", status: "verified" },
        status: "NEEDS_VERIFICATION",
        company_evidence: "Turnover 2024-25 is ₹1.25 crore.",
        company_sources: [{ source: "profile", ref: "turnover.2024-25", value: "12500000.00", status: "confirmed" }],
        explanation: "Only one of the three years is on record.",
        risk: "medium",
        action_required: "Add turnover for 2022-23 and 2023-24.",
        relies_on_exemption: false,
        checks: [
          { criterion_index: 0, kind: "turnover", result: "insufficient_data", detail: "Needs 3 financial years of turnover; on record: 2024-25.", evidence_refs: ["turnover.2024-25"] },
        ],
      },
      {
        index: 1,
        requirement: "The bidder must have a valid GST registration.",
        category: "registration",
        hard: true,
        tender_source: { source: "tender", document_id: "f1", file_name: "NIT.pdf", page: 5, quote: "valid GST registration certificate", status: "unverified", note: "The quoted text was not found in the document; check it before relying on it." },
        status: "COMPLIANT",
        company_evidence: "GST certificate in the library.",
        company_sources: [
          { source: "library", ref: "doc.d1", document_id: "d1", file_name: "GST registration", doc_type: "GST certificate", status: "valid", valid_until: "2031-03-31" },
        ],
        explanation: "The GST certificate is valid on the closing date.",
        risk: "low",
        action_required: "",
        relies_on_exemption: false,
        checks: [{ criterion_index: 1, kind: "registration", result: "pass", detail: "GST registration: GST registration in the library.", evidence_refs: ["doc.d1", "profile.gstin"] }],
      },
    ],
    checks: [
      { criterion_index: null, kind: "deadline", result: "info", detail: "12 day(s) to closing (01-12-2099 11:00 IST).", evidence_refs: [] },
      { criterion_index: 0, kind: "turnover", result: "insufficient_data", detail: "Needs 3 financial years of turnover; on record: 2024-25.", evidence_refs: ["turnover.2024-25"] },
      { criterion_index: null, kind: "document_validity", result: "info", detail: "ISO 9001 (ISO certificate) is expired (valid until 2025-03-31).", evidence_refs: ["doc.d9"] },
      { criterion_index: null, kind: "exemption", result: "fail", detail: "Exemption from turnover for mse: clause verified in the documents. No Udyam registration on record.", evidence_refs: [], exemption_index: 0, applies_to: "turnover" },
    ],
    overrides: ["Recommendation BID → REVIEW: not every hard criterion is shown to be met.", "Criterion 0: COMPLIANT → NEEDS_VERIFICATION: the backend could not confirm it (Needs 3 financial years of turnover; on record: 2024-25.)"],
    company_conflicts: [
      {
        field: "turnover 2024-25", profile_value: "12500000.00", document_value: "11800000", status: "conflicting",
        source: { source: "library", document_id: "d3", file_name: "CA certificate", doc_type: "CA turnover certificate", page: 1, quote: "Turnover FY 2024-25: Rs 1,18,00,000" },
      },
    ],
    model: "claude-opus-5-5",
    at: "2026-12-20T05:30:00Z",
    ...overrides,
  };
}

export function formAnalysis(overrides: Partial<FormAnalysis> = {}): FormAnalysis {
  return {
    title: "Annexure-C: Bidder's particulars",
    instructions: ["To be submitted on the bidder's letterhead."],
    declarations: ["I/We declare that the information given is true."],
    fields: [
      {
        field_id: "1", question: "Name of the bidder", kind: "company_fact", suggested_response: "Example Infra Pvt Ltd",
        sources: [{ source: "profile", ref: "ctx.company.legal_name", label: "Name of the bidder", value: "Example Infra Pvt Ltd" }],
        status: "verified_fact", missing: "", needs_reasoning: false, critical: false, review_required: false, blank: null,
      },
      {
        field_id: "2", question: "Average turnover of last 3 years", kind: "financial", suggested_response: "₹1,25,00,000 (2024-25)",
        sources: [{ source: "profile", ref: "turnover.2024-25", value: "12500000.00", status: "confirmed" }],
        status: "supported", missing: "Turnover for 2022-23 and 2023-24", needs_reasoning: true, critical: true, review_required: true, blank: null,
      },
      {
        field_id: "3", question: "Details of similar works completed", kind: "experience", suggested_response: "",
        sources: [], status: "unsupported", missing: "No company record supports an answer.", needs_reasoning: true, critical: false, review_required: true, blank: "______________________",
      },
      {
        field_id: "4", question: "Signature and seal of the bidder", kind: "signature", suggested_response: "",
        sources: [], status: "needs_input", missing: "The authorised signatory must sign.", needs_reasoning: false, critical: true, review_required: true, blank: "______________________",
      },
    ],
    counts: { verified_fact: 1, supported: 1, needs_input: 1, unsupported: 1 },
    source: { file_name: "nit.pdf", page: 4, extracted_item_id: "x1" },
    ...overrides,
  };
}

export function aiUsageReport(overrides: Partial<AiUsageReport> = {}): AiUsageReport {
  const row = { cache_read_tokens: 0, cache_write_tokens: 0 };
  return {
    days: 30,
    rows: [
      { ...row, operation: "assess", label: "Eligibility assessment", model: "claude-opus-5-5", status: "ok", calls: 4, input_tokens: 120000, output_tokens: 18000, cache_read_tokens: 40000, duration_ms: 96000, estimated_cost_usd: "2.4000" },
      { ...row, operation: "assess", label: "Eligibility assessment", model: "claude-opus-5-5", status: "cached", calls: 3, input_tokens: 0, output_tokens: 0, duration_ms: 0, estimated_cost_usd: "0" },
      { ...row, operation: "tender_reading", label: "Tender reading", model: "claude-opus-5-5", status: "ok", calls: 10, input_tokens: 900000, output_tokens: 60000, cache_write_tokens: 50000, duration_ms: 600000, estimated_cost_usd: "9.7500" },
      { ...row, operation: "chat", label: "Ask AI", model: "claude-opus-5-5", status: "error", calls: 1, input_tokens: 2000, output_tokens: 0, duration_ms: 1500, estimated_cost_usd: "0.0100" },
    ],
    total_estimated_cost_usd: "12.16",
    month_to_date_usd: "8.5",
    monthly_budget_usd: 10,
    note: "Costs are estimates from token counts at list prices.",
    ...overrides,
  };
}
