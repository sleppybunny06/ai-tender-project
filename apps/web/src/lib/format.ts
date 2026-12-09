// Display helpers: rupees with Indian grouping, times in IST, and a human closing label.

export const DASH = "—";

const inr = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const ist = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "short" });

export function formatInr(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return DASH;
  const n = typeof value === "number" ? value : Number(value);
  return Number.isFinite(n) ? inr.format(n) : DASH;
}

function parse(iso: string | null | undefined): Date | null {
  if (!iso) return null;
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatIst(iso: string | null | undefined): string {
  const d = parse(iso);
  return d ? ist.format(d) : DASH;
}

export type ClosingTone = "closed" | "urgent" | "soon" | "open" | "unknown";

const DAY_MS = 24 * 3600_000;
const IST_OFFSET_MS = 5.5 * 3600_000;

/** Calendar day number in IST, so "today"/"tomorrow" match the wall calendar in India. */
export const istDay = (d: Date) => Math.floor((d.getTime() + IST_OFFSET_MS) / DAY_MS);

export function closingLabel(
  iso: string | null | undefined,
  now: Date = new Date(),
): { text: string; tone: ClosingTone } {
  const d = parse(iso);
  if (!d) return { text: "No closing date", tone: "unknown" };
  const left = d.getTime() - now.getTime();
  if (left <= 0) return { text: "Closed", tone: "closed" };
  const days = istDay(d) - istDay(now);
  if (days <= 0) return { text: "Closes today", tone: "urgent" };
  if (days === 1) return { text: "Closes tomorrow", tone: left < DAY_MS ? "urgent" : "soon" };
  return { text: `Closes in ${days} days`, tone: days <= 2 ? "soon" : "open" };
}

const KB = 1024;
const MB = KB * 1024;
const GB = MB * 1024;

/** File sizes as people read them: "244 KB", "3.2 MB", "312 MB", "1 GB", "1.25 GB". */
export function formatBytes(n: number | null | undefined): string {
  if (n === null || n === undefined || !Number.isFinite(n) || n < 0) return DASH;
  if (n < MB) return `${Math.max(n === 0 ? 0 : 1, Math.round(n / KB))} KB`;
  if (n < GB) return n < 10 * MB ? `${Number((n / MB).toFixed(1))} MB` : `${Math.round(n / MB)} MB`;
  return `${Number((n / GB).toFixed(2))} GB`;
}

const dateOnly = new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", dateStyle: "medium" });

/** A calendar date from the API ("2027-03-31") as "31 Mar 2027", with no time-zone shift. */
export function formatDate(iso: string | null | undefined): string {
  const m = iso ? /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso) : null;
  return m ? dateOnly.format(new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])))) : DASH;
}
