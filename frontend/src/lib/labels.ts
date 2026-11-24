import type { Portal, TenderStatus } from "./types";

export const STATUS_LABELS: Record<TenderStatus, string> = {
  new: "New",
  shortlisted: "Shortlisted",
  documents_received: "Documents received",
  analysed: "Analysed",
  dropped: "Dropped",
};

export const PORTAL_LABELS: Record<Portal, string> = {
  gem: "GeM",
  cppp: "CPPP",
  jharkhand: "Jharkhand",
  manual: "Manual",
};
