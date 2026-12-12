import type { Annexure, AnnexureItem, AnnexureStep, StepName } from "./types";

const LABELS: Record<StepName, string> = { read: "Read", identify: "Identified", match: "Matched", fill: "Filled", ready: "Ready" };

export function steps(states: Partial<Record<StepName, AnnexureStep["state"]>> = {}, messages: Partial<Record<StepName, string>> = {}): AnnexureStep[] {
  return (Object.keys(LABELS) as StepName[]).map((name) => ({
    name, label: LABELS[name], state: states[name] ?? "done", started_at: null, finished_at: null, message: messages[name] ?? null,
  }));
}

export function item(overrides: Partial<AnnexureItem> = {}): AnnexureItem {
  return { id: "f1", kind: "field", label: "Name of the Bidder", quote: "Name of the Bidder : ____", page: 1, state: "matched", value: null, source: null, ...overrides };
}

export function annexure(overrides: Partial<Annexure> = {}): Annexure {
  return {
    id: "a1", title: "Annexure-C: Bidder's particulars", source: "upload", tender_id: null, extracted_item_id: null, tender_file_id: null,
    stored_file_id: "s1", parent_id: null, page_from: null, page_to: null, steps: steps(), items: [], orphaned_edits: [], checks: [],
    reading_mode: "ai", signatory: { kind: "profile" }, bid_document_id: "b1", created_at: "2026-12-12T05:30:00Z", updated_at: null,
    ...overrides,
  };
}
