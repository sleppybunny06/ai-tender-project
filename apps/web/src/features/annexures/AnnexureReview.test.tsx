import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { apiDownload } from "@/lib/api";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { AnnexureReview } from "./AnnexureReview";
import { annexure, item, steps } from "./fixtures";
import type { Annexure } from "./types";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), apiDownload: vi.fn(async () => {}) }));

const ITEMS = [
  item({ id: "f1", label: "Name of the Bidder", value: "Demo IT Solutions Pvt Ltd", source: { type: "profile", ref: "company.legal_name" } }),
  item({
    id: "f2", label: "GSTIN", value: "27AAPFU0939F1ZV",
    source: { type: "profile", ref: "company.gstin", document: { library_document_id: "d1", title: "gst", doc_type: "GST certificate", page: 1 } },
  }),
  item({ id: "f3", label: "CIN", state: "needs_input", value: null, source: null, key: "company.cin" }),
  item({
    id: "t1", kind: "table", label: "Similar works", columns: ["S.No", "Name of client"], rows: [["1", "JUIDCO"]], asks_for: "experience",
    conditions: "last 7 years, above Rs 50 lakh", picked: [{ id: "w1", reason: "Rs 1.2 cr, completed Nov 2025" }],
  }),
  item({ id: "d1", kind: "declaration", label: "Declaration", quote: "I/We hereby declare that the information is true." }),
  item({ id: "x1", kind: "attachment", label: "GST", doc_type: "GST certificate", library_document_id: "d1", library_title: "gst" }),
  item({ id: "s1", kind: "signature", label: "Signature", parts: ["sign", "seal"], signer: { name: "A. Kumar", designation: "Director" } }),
];

const serve = (a: Annexure) => server.use(http.get(backend("annexures/a1"), () => HttpResponse.json(a)));

beforeEach(() => {
  server.use(
    http.get(backend("company/profile"), () => HttpResponse.json({ directors: [{ name: "A. Kumar" }, { name: "S. Devi" }], experience: [] })),
    http.get(backend("library"), () => HttpResponse.json([])),
  );
});

describe("AnnexureReview", () => {
  it("groups the items and says where each value came from", async () => {
    serve(annexure({ items: ITEMS }));
    renderWithSWR(<AnnexureReview id="a1" />);
    expect(await screen.findByRole("heading", { name: "Fields" })).toBeInTheDocument();
    for (const name of ["Tables", "Declarations", "Attachments", "Signature"]) expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    expect(screen.getByLabelText("GSTIN")).toHaveValue("27AAPFU0939F1ZV");
    expect(screen.getByText("From GST certificate, page 1")).toBeInTheDocument();
    expect(screen.getByText("From the Company page")).toBeInTheDocument();
    expect(screen.getByText("Needs your input")).toBeInTheDocument();
    expect(screen.getByDisplayValue("JUIDCO")).toBeInTheDocument();
    expect(screen.getByText(/Rs 1.2 cr, completed Nov 2025/)).toBeInTheDocument();
    expect(screen.getByText(/Enclosing: gst/)).toBeInTheDocument();
  });

  it("saves an edited value and shows that the annexure must be filled again", async () => {
    serve(annexure({ items: ITEMS }));
    let patched: unknown = null;
    server.use(
      http.patch(backend("annexures/a1/items/f3"), async ({ request }) => {
        patched = await request.json();
        const items = ITEMS.map((i) => (i.id === "f3" ? { ...i, value: "U72200JH2016PTC000001", state: "matched" as const, source: { type: "person" } } : i));
        const next = annexure({ items, steps: steps({ fill: "waiting", ready: "waiting" }, { fill: "Changed — fill again" }) });
        serve(next);
        return HttpResponse.json(next);
      }),
    );
    renderWithSWR(<AnnexureReview id="a1" />);
    const user = userEvent.setup();
    const cin = await screen.findByLabelText("CIN");
    await user.type(cin, "U72200JH2016PTC000001");
    await user.click(screen.getByRole("button", { name: "Save CIN" }));
    await waitFor(() => expect(patched).toEqual({ value: "U72200JH2016PTC000001" }));
    expect(await screen.findByText("Changed — fill again")).toBeInTheDocument();
    expect(screen.getByText("Typed by you")).toBeInTheDocument();
  });

  it("lists problems, errors first, with what to do", async () => {
    serve(annexure({
      items: ITEMS,
      checks: [
        { code: "blanks_left", severity: "warning", step: "fill", message: "1 blank left to fill: CIN.", action: "Fill them in on this page." },
        { code: "item_lost", severity: "error", step: "fill", message: "Matched but missing from the filled document: GSTIN.", action: "Use \"Fill again\"." },
      ],
    }));
    renderWithSWR(<AnnexureReview id="a1" />);
    const problems = await screen.findByRole("list", { name: "Problems" });
    const rows = within(problems).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Matched but missing from the filled document: GSTIN.");
    expect(rows[0]).toHaveTextContent('Use "Fill again".');
    expect(rows[1]).toHaveTextContent("1 blank left to fill: CIN.");
  });

  it("downloads the filled document as Word and PDF, and fills again", async () => {
    serve(annexure({ items: ITEMS }));
    let filled = false;
    server.use(http.post(backend("annexures/a1/fill"), () => {
      filled = true;
      return HttpResponse.json(annexure({ items: ITEMS, steps: steps({ fill: "running", ready: "waiting" }) }), { status: 202 });
    }));
    renderWithSWR(<AnnexureReview id="a1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Download Word" }));
    expect(apiDownload).toHaveBeenCalledWith("bid-documents/b1/file?format=docx", "Annexure-C Bidders particulars.docx");
    await user.click(screen.getByRole("button", { name: "Download PDF" }));
    expect(apiDownload).toHaveBeenCalledWith("bid-documents/b1/file?format=pdf", "Annexure-C Bidders particulars.pdf");
    await user.click(screen.getByRole("button", { name: "Fill again" }));
    await waitFor(() => expect(filled).toBe(true));
  });

  it("chooses a director to sign", async () => {
    serve(annexure({ items: ITEMS }));
    let patched: unknown = null;
    server.use(http.patch(backend("annexures/a1"), async ({ request }) => {
      patched = await request.json();
      return HttpResponse.json(annexure({ items: ITEMS, signatory: { kind: "director", index: 1 }, steps: steps({ match: "waiting", fill: "waiting", ready: "waiting" }) }));
    }));
    renderWithSWR(<AnnexureReview id="a1" />);
    const user = userEvent.setup();
    await user.selectOptions(await screen.findByLabelText("Who signs"), "director:1");
    await waitFor(() => expect(patched).toEqual({ signatory: { kind: "director", index: 1 } }));
  });
  it("shows values matched after the page opened", async () => {
    let matched = false;
    server.use(http.get(backend("annexures/a1"), () => {
      const items = ITEMS.map((i) => (i.id === "f3" && matched ? { ...i, value: "U72200JH2016PTC000001", state: "matched" as const, source: { type: "profile" } } : i));
      return HttpResponse.json(annexure({ items, steps: matched ? steps() : steps({ match: "running", fill: "waiting", ready: "waiting" }) }));
    }));
    renderWithSWR(<AnnexureReview id="a1" />);
    expect(await screen.findByLabelText("CIN")).toHaveValue("");
    matched = true;
    expect(await screen.findByDisplayValue("U72200JH2016PTC000001", {}, { timeout: 6000 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save CIN" })).not.toBeInTheDocument();
  }, 10000);

  it("runs a stuck step again, sets the pages and marks the document final", async () => {
    serve(annexure({
      items: ITEMS, page_from: 3, page_to: 4,
      steps: steps({ identify: "running", match: "waiting", fill: "waiting", ready: "waiting" }),
      checks: [{ code: "stalled", severity: "error", step: "identify", message: "Identified has been running for 12 minutes.", action: "Run again." }],
    }));
    const sent: Record<string, unknown> = {};
    server.use(
      http.post(backend("annexures/a1/rerun"), async ({ request }) => {
        sent.rerun = await request.json();
        return HttpResponse.json(annexure({ items: ITEMS, page_from: 3, page_to: 4 }), { status: 202 });
      }),
      http.patch(backend("annexures/a1"), async ({ request }) => {
        sent.pages = await request.json();
        return HttpResponse.json(annexure({ items: ITEMS }));
      }),
      http.patch(backend("bid-documents/b1"), async ({ request }) => {
        sent.final = await request.json();
        return HttpResponse.json({});
      }),
    );
    renderWithSWR(<AnnexureReview id="a1" />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Run again" }));
    await waitFor(() => expect(sent.rerun).toEqual({ from_step: "identify" }));
    const last = await screen.findByLabelText("Last page");
    await user.clear(last);
    await user.type(last, "5");
    await user.click(screen.getByRole("button", { name: "Use these pages" }));
    await waitFor(() => expect(sent.pages).toEqual({ page_from: 3, page_to: 5 }));
    await user.click(screen.getByRole("button", { name: "Mark final" }));
    await waitFor(() => expect(sent.final).toEqual({ status: "final" }));
  });
});
