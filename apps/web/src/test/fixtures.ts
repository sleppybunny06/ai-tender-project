import type {
  Analysis,
  Checklist,
  ChecklistEntry,
  CompanyProfile,
  ExtractedItem,
  FileReading,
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
