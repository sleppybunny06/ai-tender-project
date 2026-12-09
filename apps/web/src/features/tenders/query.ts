// Tender list filters, kept in the page URL so links and Back work.

export const FILTER_KEYS = ["q", "portal", "status", "authority", "closing_to", "value_min", "value_max", "include_closed", "sort", "page"] as const;
export type FilterKey = (typeof FILTER_KEYS)[number];
export type TenderQuery = Partial<Record<FilterKey, string>>;

export const PAGE_SIZE = 50;

export function parseQuery(qs: string): TenderQuery {
  const params = new URLSearchParams(qs);
  const out: TenderQuery = {};
  for (const key of FILTER_KEYS) {
    const value = params.get(key)?.trim();
    if (value) out[key] = value;
  }
  return out;
}

/** The query string for the page URL: only set filters, in a stable order; page 1 is implied. */
export function toUrlQuery(q: TenderQuery): string {
  const params = new URLSearchParams();
  for (const key of FILTER_KEYS) {
    const value = q[key]?.trim();
    if (!value || (key === "page" && value === "1")) continue;
    params.set(key, value);
  }
  return params.toString();
}

/** "2026-12-05" (date input) -> end of that day in IST, as the backend's closing_to. */
export function closingToParam(date: string): string {
  return `${date}T23:59:00+05:30`;
}

/** The backend request: open tenders only unless closed ones are included. */
export function buildTenderQuery(q: TenderQuery, now: Date = new Date()): string {
  const params = new URLSearchParams();
  for (const key of ["q", "portal", "status", "authority", "value_min", "value_max", "sort"] as const) {
    if (q[key]) params.set(key, q[key]!);
  }
  if (q.closing_to) params.set("closing_to", closingToParam(q.closing_to));
  if (q.include_closed !== "1") params.set("closing_from", now.toISOString());
  params.set("page", q.page ?? "1");
  params.set("page_size", String(PAGE_SIZE));
  return params.toString();
}
