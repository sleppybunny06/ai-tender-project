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

  it("fills the tender's own forms through the annexure workflow", async () => {
    const { goTo } = await import("@/lib/navigate");
    let started = false;
    server.use(
      http.get(backend(KEY), () =>
        HttpResponse.json({
          ...empty,
          forms: [
            { ...empty.forms[0], drafted: true, annexure_id: "a1" },
            { extracted_item_id: "x2", title: "Annexure-F: Experience", page: 9, filename: "nit.pdf", drafted: false, annexure_id: null },
          ],
        }),
      ),
      http.post(backend("tenders/t1/annexures/from-item/x2"), () => {
        started = true;
        return HttpResponse.json({ id: "a2" }, { status: 201 });
      }),
    );
    renderWithSWR(<BidDocuments tenderId="t1" />);
    const user = userEvent.setup();
    expect(await screen.findByRole("link", { name: "Open Annexure-C: Bidder's particulars" })).toHaveAttribute("href", "/annexures/a1");
    expect(screen.getByRole("link", { name: "Upload annexure" })).toHaveAttribute("href", "/annexures?tender_id=t1");
    await user.click(screen.getByRole("button", { name: "Fill Annexure-F: Experience" }));
    await waitFor(() => expect(started).toBe(true));
    expect(goTo).toHaveBeenCalledWith("/annexures/a2");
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

  it("shows a draft as a document first, and the text editor and document stay in step", async () => {
    server.use(http.get(backend(KEY), () => HttpResponse.json({ ...empty, drafts: [draft()] })));
    renderWithSWR(<BidDocuments tenderId="t1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Review Covering letter for bid submission" }));
    expect(screen.getByRole("tab", { name: "Document" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("heading", { level: 1, name: "Covering letter" })).toBeInTheDocument();
    expect(screen.queryByRole("textbox", { name: "Text" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "Edit text" }));
    const text = screen.getByRole("textbox", { name: "Text" });
    await user.clear(text);
    await user.type(text, "# New title");
    await user.click(screen.getByRole("tab", { name: "Document" }));
    expect(screen.getByRole("heading", { level: 1, name: "New title" })).toBeInTheDocument();
  });

  it("fills the blanks with AI, shows what it wrote and where from, and marks it in the document", async () => {
    const blank = "______________________";
    const before = draft({ body: `# Undertaking\n\nValid for ${blank} days.\n\n[[signature]]`, blanks: 1 });
    const after = draft({
      body: "# Undertaking\n\nValid for 90 days.\n\n[[signature]]", blanks: 0,
      ai_fills: [{ value: "90", context: "Valid for ____ days.", source: { kind: "tender", file_name: "NIT.pdf", page: 2, quote: "Bid Validity(Days) : 90" }, at: "2026-12-23T00:00:00Z" }],
    });
    let filled = false;
    server.use(
      http.get(backend(KEY), () => HttpResponse.json({ ...empty, ai: true, drafts: [filled ? after : before] })),
      http.post(backend("bid-documents/b1/fill-blanks"), () => {
        filled = true;
        return HttpResponse.json(after);
      }),
    );
    renderWithSWR(<BidDocuments tenderId="t1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Review Covering letter for bid submission" }));
    await user.click(screen.getByRole("button", { name: "Fill 1 blank with AI" }));
    expect(await screen.findByText(/The AI filled 1 blank\. Check each value/)).toBeInTheDocument();
    expect(screen.getByText(/From NIT\.pdf, page 2/)).toBeInTheDocument();
    expect(screen.getByTitle("Filled by AI: check it")).toHaveTextContent("90");
    expect(await screen.findByText("1 filled by AI: check")).toBeInTheDocument();
  });

  it("fills every draft's blanks with one button", async () => {
    const blank = "______________________";
    const calls: string[] = [];
    server.use(
      http.get(backend(KEY), () => HttpResponse.json({ ...empty, ai: true, drafts: [draft({ body: blank, blanks: 1 }), draft({ id: "b2", body: blank, blanks: 1 })] })),
      http.post(backend("bid-documents/:id/fill-blanks"), ({ params }) => {
        calls.push(String(params.id));
        return HttpResponse.json(draft({ id: String(params.id) }));
      }),
    );
    renderWithSWR(<BidDocuments tenderId="t1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Fill blanks with AI (2)" }));
    await waitFor(() => expect(calls).toEqual(["b1", "b2"]));
  });
});

