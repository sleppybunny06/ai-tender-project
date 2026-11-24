import { describe, expect, it } from "vitest";
import { closingLabel, formatInr, formatIst } from "./format";
import { PORTAL_LABELS, STATUS_LABELS } from "./labels";

// Intl may put a narrow no-break space before "am"/"pm"; compare with plain spaces.
const plain = (s: string) => s.replace(/[  ]/g, " ");

describe("formatInr", () => {
  it("formats backend decimal strings with Indian grouping", () => {
    expect(formatInr("9754441.00")).toBe("₹97,54,441");
  });
  it("formats numbers", () => {
    expect(formatInr(195100)).toBe("₹1,95,100");
  });
  it("shows a dash for missing or bad values", () => {
    expect(formatInr(null)).toBe("—");
    expect(formatInr(undefined)).toBe("—");
    expect(formatInr("")).toBe("—");
    expect(formatInr("abc")).toBe("—");
  });
});

describe("formatIst", () => {
  it("shows times in IST", () => {
    expect(plain(formatIst("2026-12-01T05:30:00Z"))).toBe("1 Dec 2026, 11:00 am");
  });
  it("shows a dash for missing or bad values", () => {
    expect(formatIst(null)).toBe("—");
    expect(formatIst(undefined)).toBe("—");
    expect(formatIst("nope")).toBe("—");
  });
});

describe("closingLabel", () => {
  const now = new Date("2026-11-24T06:30:00Z"); // 12:00 IST
  const plus = (hours: number) => new Date(now.getTime() + hours * 3600_000).toISOString();

  it("under a day is urgent", () => {
    expect(closingLabel(plus(3), now)).toEqual({ text: "Closes today", tone: "urgent" });
  });
  it("under three days is soon", () => {
    expect(closingLabel(plus(60), now)).toEqual({ text: "Closes in 2 days", tone: "soon" });
  });
  it("later is open", () => {
    expect(closingLabel(plus(240), now)).toEqual({ text: "Closes in 10 days", tone: "open" });
  });
  it("past is closed", () => {
    expect(closingLabel(plus(-1), now)).toEqual({ text: "Closed", tone: "closed" });
  });
  it("missing date is unknown", () => {
    expect(closingLabel(null, now)).toEqual({ text: "No closing date", tone: "unknown" });
  });
});

describe("labels", () => {
  it("has a label for every status and portal", () => {
    expect(STATUS_LABELS.documents_received).toBe("Documents received");
    expect(PORTAL_LABELS.gem).toBe("GeM");
    expect(PORTAL_LABELS.jharkhand).toBe("Jharkhand");
  });
});
