import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import type { BidDocument, BidDocuments as Data, BidResponseResult } from "@/lib/types";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { BidDocuments } from "./BidDocuments";
import { BidResponse, outline } from "./BidResponse";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const KEY = "tenders/t1/bid-documents";
const BODY = [
  "# Technical bid",
  "",
  "## Company introduction",
  "",
  "Example Infra Pvt Ltd, registered under GSTIN 20ABCDE1234F1Z5, builds civil works in Jharkhand.",
  "",
  "______________________ (to be written by the team: the draft stated figures not in the company's records)",
  "",
  "## Technical approach",
  "",
  "The work will be carried out in three stages as the scope describes.",
  "",
  "[[signature]]",
].join("\n");

const doc: BidDocument = {
  id: "b9", tender_id: "t1", template_key: null, source: "ai", title: "Technical bid", body: BODY, missing: ["Team CVs"], blanks: 1,
  status: "draft", extracted_item_id: null, created_at: "2026-12-20T05:30:00Z", updated_at: "2026-12-20T05:30:00Z",
};

const result: BidResponseResult = {
  document: doc,
  evidence: [
    { section: 0, paragraph: 0, status: "supported", sources: [{ source: "profile", ref: "ctx.company.gstin", label: "GSTIN", value: "20ABCDE1234F1Z5" }], dropped_refs: [] },
    { section: 0, paragraph: 1, status: "unsupported", sources: [], dropped_refs: ["experience.w9"] },
    { section: 1, paragraph: 0, status: "general", sources: [], dropped_refs: [] },
  ],
  inputs_needed: ["Company introduction: paragraph 2 needs figures from the team (45000000 could not be traced).", "Technical approach: Team CVs"],
};

const data = (drafts: BidDocument[] = []): Data => ({
  drafts,
  suggestions: [],
  forms: [{ extracted_item_id: "x1", title: "Annexure-C: Bidder's particulars", page: 4, filename: "nit.pdf", drafted: false }],
  images: { letterhead: true, signature: true, seal: true },
  ai: true,
});

describe("outline", () => {
  it("reads the sections and paragraphs back from the draft's markup", () => {
    expect(outline(BODY)).toEqual([
      { heading: "Company introduction", paragraphs: [expect.stringContaining("Example Infra"), expect.stringContaining("to be written by the team")] },
      { heading: "Technical approach", paragraphs: ["The work will be carried out in three stages as the scope describes."] },
    ]);
  });
});

describe("BidResponse", () => {
  it("drafts the chosen sections, then shows the new draft, each paragraph's evidence and the inputs needed", async () => {
    let sent: unknown = null;
    let created = false;
    server.use(
      http.get(backend(KEY), () => HttpResponse.json(data(created ? [doc] : []))),
      http.post(backend("tenders/t1/bid-response"), async ({ request }) => {
        sent = await request.json();
        created = true;
        return HttpResponse.json(result, { status: 201 });
      }),
    );
    renderWithSWR(<BidDocuments tenderId="t1" />);
    const user = userEvent.setup();
    // Forms can be analysed field by field when AI is on.
    expect(await screen.findByRole("button", { name: "Analyse fields of Annexure-C: Bidder's particulars" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Draft with AI" }));
    await user.click(screen.getByLabelText("Relevant project experience"));
    await user.click(screen.getByLabelText("Undertakings and declarations"));
    await user.type(screen.getByLabelText("Instructions (optional)"), "Keep it short.");
    await user.click(screen.getByRole("button", { name: "Draft sections" }));

    await waitFor(() =>
      expect(sent).toEqual({ sections: ["company_introduction", "technical_approach", "methodology", "undertakings"], instructions: "Keep it short." }),
    );
    expect(await screen.findByText(/it is in the drafts list above/)).toBeInTheDocument();
    // The drafts list was refreshed: the AI draft is there like any other.
    expect(await screen.findByText("Filled by AI")).toBeInTheDocument();

    expect(screen.getByText("Company introduction: paragraph 2 needs figures from the team (45000000 could not be traced).")).toBeInTheDocument();
    expect(screen.getByText("Technical approach: Team CVs")).toBeInTheDocument();
    expect(screen.getByText("Backed by company records")).toBeInTheDocument();
    expect(screen.getByText("GSTIN: 20ABCDE1234F1Z5")).toBeInTheDocument();
    expect(screen.getByText("Removed: for the team to write")).toBeInTheDocument();
    expect(screen.getByText("Cited records that don't exist (dropped): experience.w9")).toBeInTheDocument();
    expect(screen.getByText("General text, no company facts")).toBeInTheDocument();
    expect(screen.getByText("The work will be carried out in three stages as the scope describes.")).toBeInTheDocument();

    // "Review" opens the draft in the editor.
    const reviews = screen.getAllByRole("button", { name: "Review Technical bid" });
    await user.click(reviews[reviews.length - 1]);
    expect(screen.getByRole("heading", { name: "Review: Technical bid" })).toBeInTheDocument();
  }, 15_000);

  it("needs at least one section, and shows AI errors", async () => {
    server.use(http.post(backend("tenders/t1/bid-response"), () => HttpResponse.json({ detail: "AI is not set up on this server (ANTHROPIC_API_KEY is empty)." }, { status: 503 })));
    renderWithSWR(<BidResponse tenderId="t1" onCreated={() => {}} onReview={() => {}} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Draft with AI" }));
    for (const label of ["Company introduction", "Technical approach", "Project methodology", "Relevant project experience"]) await user.click(screen.getByLabelText(label));
    await user.click(screen.getByRole("button", { name: "Draft sections" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Choose at least one section.");

    await user.click(screen.getByLabelText("Technical approach"));
    await user.click(screen.getByRole("button", { name: "Draft sections" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("AI is not available: AI is not set up on this server"));
  });

  it("is not offered when AI is off", async () => {
    server.use(http.get(backend(KEY), () => HttpResponse.json({ ...data(), ai: false })));
    renderWithSWR(<BidDocuments tenderId="t1" />);
    expect(await screen.findByText("Annexure-C: Bidder's particulars")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Draft with AI" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Analyse fields/ })).not.toBeInTheDocument();
  });
});
