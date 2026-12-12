import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import type { BidDocument, BidDocuments as Data } from "@/lib/types";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { BidDocuments } from "./BidDocuments";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const KEY = "tenders/t1/bid-documents";

function draft(overrides: Partial<BidDocument> = {}): BidDocument {
  return {
    id: "b1", tender_id: "t1", template_key: "covering_letter", source: "template", title: "Covering letter for bid submission",
    body: "# Covering letter\n\nWe submit our bid.\n\n[[signature]]", missing: [], blanks: 0, status: "draft",
    extracted_item_id: null, created_at: "2026-12-10T05:30:00Z", updated_at: "2026-12-10T05:30:00Z", ...overrides,
  };
}

const empty: Data = {
  drafts: [],
  suggestions: [
    { template_key: "covering_letter", title: "Covering letter for bid submission", category: "Letter", reason: "Needed in almost every tender", drafted: false },
    { template_key: "land_border", title: "Declaration regarding bidders from countries sharing a land border with India", category: "Declaration", reason: "The tender asks for: land border", drafted: false },
  ],
  forms: [{ extracted_item_id: "x1", title: "Annexure-C: Bidder's particulars", page: 4, filename: "nit.pdf", drafted: false }],
  images: { letterhead: false, signature: true, seal: false },
  ai: false,
};

describe("BidDocuments", () => {
  it("offers the tender's forms and suggested templates, and prepares them all", async () => {
    server.use(http.get(backend(KEY), () => HttpResponse.json(empty)));
    let prepared = false;
    server.use(
      http.post(backend(`${KEY}/prepare`), () => {
        prepared = true;
        return HttpResponse.json({
          ...empty,
          drafts: [draft(), draft({ id: "b2", source: "tender_form", title: "Annexure-C: Bidder's particulars", blanks: 2, template_key: null, extracted_item_id: "x1" })],
          suggestions: empty.suggestions.map((s) => ({ ...s, drafted: true })),
          forms: empty.forms.map((f) => ({ ...f, drafted: true })),
        });
      }),
    );
    renderWithSWR(<BidDocuments tenderId="t1" portalRef="2026_X_1" />);
    const user = userEvent.setup();
    expect(await screen.findByText("Annexure-C: Bidder's particulars")).toBeInTheDocument();
    expect(screen.getByText(/nit\.pdf, page 4/)).toBeInTheDocument();
    expect(screen.getByText(/To print your letterhead, company seal on the forms/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Prepare all (3)" }));
    await waitFor(() => expect(prepared).toBe(true));
    expect(await screen.findByText("2 blanks to fill")).toBeInTheDocument();
    expect(screen.getByText("Tender form")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Prepare all/ })).not.toBeInTheDocument();
  });

  it("reviews a draft and marks it final", async () => {
    let patched: unknown = null;
    server.use(
      http.get(backend(KEY), () => HttpResponse.json({ ...empty, drafts: [draft({ missing: ["CIN"], blanks: 1 })] })),
      http.patch(backend("bid-documents/b1"), async ({ request }) => {
        patched = await request.json();
        return HttpResponse.json(draft({ status: "final" }));
      }),
    );
    renderWithSWR(<BidDocuments tenderId="t1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Review Covering letter for bid submission" }));
    expect(screen.getByText(/Not in the profile, left blank: CIN\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Mark final" }));
    await waitFor(() => expect(patched).toMatchObject({ status: "final", title: "Covering letter for bid submission" }));
  });
});
