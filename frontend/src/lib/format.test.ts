import { describe, expect, it } from "vitest";
import { closingLabel, formatBytes, formatDate, formatInr, formatIst } from "./format";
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

  it("later the same IST day is today and urgent", () => {
    expect(closingLabel(plus(3), now)).toEqual({ text: "Closes today", tone: "urgent" });
  });
  it("the next IST calendar day is tomorrow, even under 24 hours away", () => {
    // Seen live: at 9 pm a bid closing 4 pm the next day said "Closes today".
    const ninePm = new Date("2026-11-24T15:30:00Z");
    expect(closingLabel("2026-11-25T10:30:00Z", ninePm)).toEqual({ text: "Closes tomorrow", tone: "urgent" });
  });
  it("tomorrow but over a day away is soon, not urgent", () => {
    const sixAm = new Date("2026-11-24T00:30:00Z"); // 06:00 IST
    expect(closingLabel("2026-11-25T14:30:00Z", sixAm)).toEqual({ text: "Closes tomorrow", tone: "soon" });
  });
  it("counts IST calendar days", () => {
    expect(closingLabel(plus(48), now)).toEqual({ text: "Closes in 2 days", tone: "soon" }); // 26 Nov 12:00 IST
    expect(closingLabel(plus(60), now)).toEqual({ text: "Closes in 3 days", tone: "open" }); // 27 Nov 00:00 IST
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

describe("formatBytes", () => {
  it("uses KB, MB and GB", () => {
    expect(formatBytes(0)).toBe("0 KB");
    expect(formatBytes(200)).toBe("1 KB");
    expect(formatBytes(250_000)).toBe("244 KB");
    expect(formatBytes(3_355_443)).toBe("3.2 MB");
    expect(formatBytes(3_145_728)).toBe("3 MB");
    expect(formatBytes(327_155_712)).toBe("312 MB");
    expect(formatBytes(1_073_741_824)).toBe("1 GB");
    expect(formatBytes(1_342_177_280)).toBe("1.25 GB");
  });

  it("dashes for missing or bad values", () => {
    expect(formatBytes(null)).toBe("—");
    expect(formatBytes(-1)).toBe("—");
    expect(formatBytes(Number.NaN)).toBe("—");
  });
});

describe("formatDate", () => {
  it("formats a calendar date without shifting it", () => {
    expect(formatDate("2027-03-31")).toBe("31 Mar 2027");
    expect(formatDate("2026-01-01")).toBe("1 Jan 2026");
  });

  it("dashes for missing or bad values", () => {
    expect(formatDate(null)).toBe("—");
    expect(formatDate("31/03/2027")).toBe("—");
  });
});
