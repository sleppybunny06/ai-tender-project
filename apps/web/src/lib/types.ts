// Shapes returned by the backend (plan 1). Money is a decimal string, datetimes are ISO strings.

export type Portal = "gem" | "cppp" | "jharkhand" | "manual";
export type TenderStatus = "new" | "shortlisted" | "documents_received" | "analysed" | "dropped";

export interface Tender {
  id: string;
  portal: Portal;
  portal_ref: string;
  title: string;
  reference_no: string | null;
  authority: string | null;
  organisation_chain: string | null;
  ministry: string | null;
  department: string | null;
  location: string | null;
  pincode: string | null;
  category: string | null;
  contract_type: string | null;
  covers: number | null;
  value_inr: string | null;
  emd_inr: string | null;
  emd_exempt: boolean | null;
  tender_fee_inr: string | null;
  published_at: string | null;
  closing_at: string | null;
  opening_at: string | null;
  bid_validity_days: number | null;
  work_period_days: number | null;
  portal_url: string | null;
  expected_documents: string[];
  raw: Record<string, unknown>;
  status: TenderStatus;
  documents_changed: boolean;
  created_at: string;
  updated_at: string;
  ai?: TenderAi;
}

// Claude's results kept on a tender (backend app/ai).
export interface TenderAi {
  reading?: { summary: string; risks: string[]; model: string; at: string; cut: boolean };
  assessment?: Assessment;
  relevance?: { score: number; reason: string; at: string };
}

export interface Assessment {
  verdict: "bid" | "no_bid" | "review";
  fit_score: number;
  summary: string;
  strengths: string[];
  gaps: { criterion: string; issue: string; fix: string }[];
  missing_documents: string[];
  questions_for_authority: string[];
  next_steps: string[];
  model: string;
  at: string;
}

export interface AiStatus {
  enabled: boolean;
  model: string | null;
  ocr_engine: string;
  document_search: boolean;
}

export interface TenderPage {
  items: Tender[];
  total: number;
  page: number;
  page_size: number;
}

export type WatchKind = "keyword" | "gem_category" | "nic_org";

export interface WatchItem {
  id: string;
  kind: WatchKind;
  portal: string | null;
  value: string;
  created_at: string;
}

export interface User {
  id: string;
  email: string;
  name: string;
  role: "admin" | "member";
  is_active: boolean;
  created_at: string;
}

export interface CrawlRun {
  id: string;
  source: string;
  mode: string;
  status: "running" | "succeeded" | "failed" | "skipped";
  started_at: string;
  finished_at: string | null;
  found: number;
  created: number;
  updated: number;
  error: string | null;
  warnings: string[];
}

export interface Enqueued {
  job_ids: string[];
  skipped: string[];
}

/** The tender the Chrome extension is sending portal downloads to (plan 4). */
export interface ActiveTender {
  tender_id: string;
  title: string;
  portal: Portal;
  portal_ref: string;
  reference_no: string | null;
  portal_url: string | null;
  expected_documents: string[];
  expires_at: string;
}

// --- Documents (plan 3) ---

export type TenderFileKind = "tender_document" | "extra";

export interface TenderFile {
  id: string;
  stored_file_id: string;
  filename: string;
  kind: TenderFileKind;
  size: number;
  content_type: string;
  uploaded_by_name: string | null;
  created_at: string;
}

export interface ExpectedDocument {
  name: string;
  received: boolean;
  file_id: string | null;
}

export interface TenderFiles {
  files: TenderFile[];
  expected: ExpectedDocument[];
  unexpected: string[];
}

export interface RejectedFile {
  filename: string;
  status: number;
  message: string;
}

export interface UploadResult {
  attached: TenderFile[];
  rejected: RejectedFile[];
  skipped: string[];
}

export interface SignedUrl {
  url: string;
  expires_in: number;
}

export interface StorageUsage {
  used_bytes: number;
  quota_bytes: number;
  percent: number;
  level: "ok" | "warn" | "critical";
}

export interface LibraryDocument {
  id: string;
  doc_type: string;
  title: string;
  filename: string;
  stored_file_id: string;
  size: number;
  valid_from: string | null;
  valid_until: string | null;
  year: string | null;
  notes: string | null;
  expired: boolean;
  expires_soon: boolean;
  created_at: string;
  read_status: "queued" | "reading" | "done" | "unsupported" | "failed" | null;
  read_message: string | null;
  facts: DocumentFact[];
}

/** A company detail read from a library document. */
export interface DocumentFact {
  key: string;
  value: string;
  page: number;
  quote: string;
  source: "rule" | "ai";
}

/** Where an automatically filled profile field came from. */
export interface FilledFrom {
  library_document_id: string;
  title: string;
  doc_type: string;
  page: number | null;
  quote: string | null;
  via: "rule" | "ai";
  at: string;
}

/** A detail in the company's documents that the profile lacks or holds differently. */
export interface ProfileSuggestion {
  field: string;
  value: string | number;
  current: string | number | null;
  library_document_id: string;
  title: string;
  doc_type: string;
  page: number | null;
  quote: string | null;
  via: "rule" | "ai";
}

export interface TurnoverYear {
  year: string;
  amount_inr: string;
}

export interface CompanyProfile {
  id: string;
  legal_name: string | null;
  registered_address: string | null;
  pan: string | null;
  gstin: string | null;
  cin: string | null;
  udyam: string | null;
  year_of_incorporation: number | null;
  signatory_name: string | null;
  signatory_designation: string | null;
  phone: string | null;
  email: string | null;
  bank_account_name: string | null;
  bank_account_number: string | null;
  bank_ifsc: string | null;
  bank_name_branch: string | null;
  turnover: TurnoverYear[];
  extras: Record<string, string>;
  filled_from?: Record<string, FilledFrom>;
  updated_at: string | null;
}

// --- Reading documents (plan 5) ---

export type AnalysisStatus = "queued" | "running" | "done" | "failed";

export interface Analysis {
  id: string;
  status: AnalysisStatus;
  step: "convert" | "ocr" | "extract" | null;
  message: string | null;
  trigger: "auto" | "manual";
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface FileReading {
  tender_file_id: string;
  filename: string;
  status: "ocr" | "done" | "unsupported" | "failed" | null;
  page_count: number;
  ocr_pages_done: number;
  ocr_pages_total: number;
  message: string | null;
}

export type ItemKind = "field" | "eligibility" | "required_document" | "annexure";
export type ChecklistChoice = "auto" | "file" | "not_applicable" | "will_arrange";

export interface ItemSource {
  tender_file_id: string;
  filename: string;
}

export interface ExtractedItem {
  id: string;
  kind: ItemKind;
  field_key: string | null;
  text: string;
  value: { inr?: string; at?: string; days?: number } | null;
  doc_type: string | null;
  years_required: number | null;
  file: ItemSource | null;
  page: number | null;
  snippet: string | null;
  source: "rule" | "ai" | "user";
  needs_review: boolean;
  user_edited: boolean;
  checklist_choice: ChecklistChoice;
  differs_from_portal: boolean;
}

export interface Reading {
  analysis: Analysis | null;
  files: FileReading[];
  items: ExtractedItem[];
}

export interface ChecklistDocument {
  id: string;
  title: string;
  doc_type: string;
  valid_until: string | null;
  stored_file_id: string;
}

export type ChecklistWarning =
  | { code: "expired"; date: string }
  | { code: "years"; required: number; available: number }
  | { code: "chosen_removed" };

export type ChecklistStatus = "present" | "missing" | "not_applicable" | "will_arrange";

export interface ChecklistEntry {
  item: ExtractedItem;
  status: ChecklistStatus;
  document: ChecklistDocument | null;
  match: "type" | "title" | "user" | null;
  warnings: ChecklistWarning[];
  /** A bid document drafted for this requirement, e.g. the turnover statement for "Bidder turnover". */
  draft?: { id: string; title: string; status: string } | null;
}

export interface Checklist {
  entries: ChecklistEntry[];
  counts: Record<ChecklistStatus, number>;
}

// --- Bid documents (drafting) ---

export interface BidTemplate {
  key: string;
  title: string;
  category: string;
  description: string;
}

export interface BidDocument {
  id: string;
  tender_id: string | null;
  template_key: string | null;
  source: "template" | "tender_form" | "ai" | "annexure";
  title: string;
  body: string;
  missing: string[];
  blanks: number;
  status: "draft" | "final";
  extracted_item_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface BidDocuments {
  drafts: BidDocument[];
  suggestions: { template_key: string; title: string; category: string; reason: string; drafted: boolean }[];
  forms: { extracted_item_id: string; title: string; page: number | null; filename: string | null; drafted: boolean; annexure_id?: string | null }[];
  images: { letterhead: boolean; signature: boolean; seal: boolean };
  ai: boolean;
}
