import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DocumentPreview, parseDraft } from "./DocumentPreview";

const BANK = [
  "# Bank Account Details and e-Payment Mandate",
  "",
  "| Particular | Details |",
  "| --- | --- |",
  "| Name of the account holder | Jharkhand IT Solutions OPC Pvt Ltd |",
  "| IFSC | ______________________ |",
  "",
  "We request that refunds be made",
  "to the account above.",
  "",
  "[[signature]]",
].join("\n");

describe("parseDraft", () => {
  it("reads headings, tables (without the separator row), paragraphs and the signature like the backend", () => {
    expect(parseDraft(BANK)).toEqual([
      { kind: "h1", text: "Bank Account Details and e-Payment Mandate" },
      { kind: "table", rows: [["Particular", "Details"], ["Name of the account holder", "Jharkhand IT Solutions OPC Pvt Ltd"], ["IFSC", "______________________"]] },
      { kind: "p", text: "We request that refunds be made\nto the account above." },
      { kind: "signature" },
    ]);
  });

  it("ends a table at the first line that isn't a row, and knows sub-headings and the turnover table", () => {
    expect(parseDraft("| a | b |\nafter\n## Section\n[[turnover_table]]")).toEqual([
      { kind: "table", rows: [["a", "b"]] },
      { kind: "p", text: "after" },
      { kind: "h2", text: "Section" },
      { kind: "turnover" },
    ]);
  });
});

describe("DocumentPreview", () => {
  it("lays the draft out as a page: title, a real table, highlighted blanks and the signatory block", () => {
    render(<DocumentPreview body={BANK} title="Bank account details" />);
    const page = screen.getByRole("article", { name: "Document: Bank account details" });
    expect(within(page).getByRole("heading", { level: 1, name: "Bank Account Details and e-Payment Mandate" })).toBeInTheDocument();
    const table = within(page).getByRole("table");
    expect(within(table).getByRole("columnheader", { name: "Particular" })).toBeInTheDocument();
    expect(within(table).getByRole("cell", { name: "Jharkhand IT Solutions OPC Pvt Ltd" })).toBeInTheDocument();
    expect(within(table).getByTitle("To fill in")).toBeInTheDocument();
    expect(within(page).getByText("(Signature of the authorised signatory with seal)")).toBeInTheDocument();
    expect(page.textContent).not.toContain("|");
    expect(page.textContent).not.toContain("[[signature]]");
  });

  it("says so when the document is empty", () => {
    render(<DocumentPreview body="" />);
    expect(screen.getByText("This document is empty.")).toBeInTheDocument();
  });
});
