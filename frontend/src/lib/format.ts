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

export function closingLabel(
  iso: string | null | undefined,
  now: Date = new Date(),
): { text: string; tone: ClosingTone } {
  const d = parse(iso);
  if (!d) return { text: "No closing date", tone: "unknown" };
  const left = d.getTime() - now.getTime();
  if (left <= 0) return { text: "Closed", tone: "closed" };
  if (left < DAY_MS) return { text: "Closes today", tone: "urgent" };
  const days = Math.max(1, Math.floor(left / DAY_MS));
  const text = `Closes in ${days} ${days === 1 ? "day" : "days"}`;
  return { text, tone: left < 3 * DAY_MS ? "soon" : "open" };
}
