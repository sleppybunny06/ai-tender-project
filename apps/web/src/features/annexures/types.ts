// The annexure workflow: an annexure on its way from a file to a filled Word/PDF document (app/annexures).

export type StepName = "read" | "identify" | "match" | "fill" | "ready";
// stale: a person changed something; the step waits for "Fill again".
export type StepState = "waiting" | "running" | "done" | "failed" | "attention" | "stale";

export interface AnnexureStep {
  name: StepName;
  label: string;
  state: StepState;
  started_at: string | null;
  finished_at: string | null;
  message: string | null;
}

export type ItemKind = "field" | "table" | "declaration" | "attachment" | "signature";
export type ItemState = "pending" | "matched" | "needs_input" | "not_applicable";

export interface ItemSource {
  type: string; // profile | director | tender | today | person | experience | turnover | directors | other
  ref?: string;
  document?: { library_document_id: string; title: string | null; doc_type: string | null; page: number | null };
}

export interface AnnexureItem {
  id: string;
  kind: ItemKind;
  label: string;
  quote: string;
  page: number;
  state: ItemState;
  edited_by_person?: boolean;
  // field
  key?: string | null;
  value?: string | null;
  source?: ItemSource | null;
  // table
  columns?: string[];
  rows?: string[][];
  asks_for?: string | null;
  conditions?: string | null;
  picked?: { id: string; reason: string }[];
  incomplete_entry_ids?: string[];
  selected_experience_ids?: string[];
  // attachment
  doc_type?: string | null;
  library_document_id?: string | null;
  library_title?: string | null;
  expired?: boolean;
  // signature
  parts?: string[];
  signer?: { name: string | null; designation: string | null };
}

export interface AnnexureProblem {
  code: string;
  severity: "error" | "warning";
  step: StepName | null;
  message: string;
  action: string;
}

export interface OrphanedEdit {
  label: string;
  kind?: string;
  value?: unknown;
  quote?: string;
}

export interface Signatory {
  kind: "profile" | "director";
  index?: number | null;
}

export interface Annexure {
  id: string;
  title: string;
  source: "upload" | "tender_reading";
  tender_id: string | null;
  extracted_item_id: string | null;
  tender_file_id: string | null;
  stored_file_id: string | null;
  parent_id: string | null;
  page_from: number | null;
  page_to: number | null;
  steps: AnnexureStep[];
  items: AnnexureItem[];
  orphaned_edits: OrphanedEdit[];
  checks: AnnexureProblem[];
  reading_mode: "ai" | "basic" | null;
  signatory: Signatory;
  bid_document_id: string | null;
  created_at: string;
  updated_at: string | null;
}

export interface Director {
  name: string;
  designation?: string | null;
  din?: string | null;
  pan?: string | null;
  address?: string | null;
  share_percent?: string | number | null;
  /** Their signature image in the Library (doc type "Signature"), printed when they sign. */
  signature_document_id?: string | null;
}

export interface ExperienceEntry {
  id: string;
  client: string;
  work: string;
  order_no?: string | null;
  order_date?: string | null;
  completion_date?: string | null;
  order_value_inr?: string | null;
  completed_value_inr?: string | null;
  status?: "completed" | "ongoing" | null;
  sources?: { library_document_id: string; page: number | null }[];
}

export interface ListSuggestion {
  id: string;
  kind: "director" | "experience";
  data: Record<string, unknown>;
  sources: { library_document_id?: string; title?: string; page?: number | null; quote?: string }[];
}

/** Steps still to happen or happening: the review refreshes while any is. */
export const isBusy = (a: Pick<Annexure, "steps">) => a.steps.some((s) => s.state === "running" || s.state === "waiting");
