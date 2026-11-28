import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { analysis, reading, tender, tenderFile, tenderFiles } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { TenderDetail } from "./TenderDetail";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const serve = (t: ReturnType<typeof tender>) =>
  server.use(
    http.get(backend(`tenders/${t.id}`), () => HttpResponse.json(t)),
    http.get(backend("active-tender"), () => HttpResponse.json(null)),
    http.get(backend(`tenders/${t.id}/files`), () =>
      HttpResponse.json(tenderFiles({ expected: t.expected_documents.map((name) => ({ name, received: false, file_id: null })) })),
    ),
  );

const fact = (label: string) => screen.getByText(label, { selector: "dt" }).nextElementSibling;

describe("TenderDetail", () => {
  it("detail_shows_facts_and_dashes", async () => {
    serve(tender({ ministry: null, emd_exempt: false }));
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByRole("heading", { name: /Renovation of Boundary Wall/ })).toBeInTheDocument();
    expect(fact("Value")).toHaveTextContent("₹97,54,441");
    expect(fact("EMD")).toHaveTextContent("₹1,95,100");
    expect(fact("Tender fee")).toHaveTextContent("₹10,000");
    expect(fact("Tender ID")).toHaveTextContent("2026_BCD_121399_1");
    expect(fact("Ministry")).toHaveTextContent("—");
    expect(fact("Bid validity")).toHaveTextContent("30 days");
    expect(await screen.findByText("Tendernotice_1.pdf")).toBeInTheDocument();
    expect(screen.getByText("BOQ_164278.xls")).toBeInTheDocument();
  });

  it("shows Get documents for a shortlisted tender", async () => {
    serve(tender({ status: "shortlisted" }));
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByRole("button", { name: "Get documents" })).toBeInTheDocument();
  });

  it("shows EMD exempt", async () => {
    serve(tender({ emd_exempt: true }));
    renderWithSWR(<TenderDetail id="t1" />);
    await screen.findByRole("heading", { name: /Renovation/ });
    expect(fact("EMD")).toHaveTextContent("exempt");
  });

  it("no documents listed message", async () => {
    serve(tender({ expected_documents: [] }));
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByText("The portal listed no documents for this tender.")).toBeInTheDocument();
  });

  it("detail_corrigendum_notice", async () => {
    serve(tender({ documents_changed: true, status: "shortlisted" }));
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByText("New documents were published for this tender (corrigendum).")).toBeInTheDocument();
  });

  it("detail_portal_link_safe", async () => {
    serve(tender());
    renderWithSWR(<TenderDetail id="t1" />);
    const link = await screen.findByRole("link", { name: /Open on portal/ });
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("names GeM links by what they are: GeM serves documents, not pages", async () => {
    serve(tender({ portal: "gem", portal_ref: "GEM/2026/B/8259141", portal_url: "https://bidplus.gem.gov.in/showbidDocument/10148746" }));
    renderWithSWR(<TenderDetail id="t1" />);
    const link = await screen.findByRole("link", { name: /Download bid document/ });
    expect(link).toHaveAttribute("href", "https://bidplus.gem.gov.in/showbidDocument/10148746");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("link", { name: /Open on portal/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Original bid", { selector: "dt" })).not.toBeInTheDocument();
  });

  it("gives a GeM reverse auction its original bid's document and its own", async () => {
    serve(
      tender({
        portal: "gem",
        portal_ref: "GEM/2026/R/777320",
        portal_url: "https://bidplus.gem.gov.in/showbidDocument/10148746",
        raw: { ra_url: "https://bidplus.gem.gov.in/showradocumentPdf/10217632", parent_bid_number: "GEM/2026/B/8259141" },
      }),
    );
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByRole("link", { name: /Download bid document/ })).toHaveAttribute(
      "href",
      "https://bidplus.gem.gov.in/showbidDocument/10148746",
    );
    expect(screen.getByRole("link", { name: /Download RA document/ })).toHaveAttribute(
      "href",
      "https://bidplus.gem.gov.in/showradocumentPdf/10217632",
    );
    expect(fact("Original bid")).toHaveTextContent("GEM/2026/B/8259141");
  });

  it("links a schedule-wise reverse auction to its schedules page", async () => {
    serve(
      tender({
        portal: "gem",
        portal_url: "https://bidplus.gem.gov.in/showbidDocument/77",
        raw: { ra_url: "https://bidplus.gem.gov.in/list-ra-schedules/1001", parent_bid_number: "GEM/2026/B/77" },
      }),
    );
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByRole("link", { name: /RA schedules on GeM/ })).toHaveAttribute(
      "href",
      "https://bidplus.gem.gov.in/list-ra-schedules/1001",
    );
  });

  it("hides portal link when there is none", async () => {
    serve(tender({ portal_url: null }));
    renderWithSWR(<TenderDetail id="t1" />);
    await screen.findByRole("heading", { name: /Renovation/ });
    expect(screen.queryByRole("link", { name: /Open on portal/ })).not.toBeInTheDocument();
  });

  it("detail_status_change_patches", async () => {
    let body: unknown;
    serve(tender());
    server.use(
      http.patch(backend("tenders/t1/status"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(tender({ status: "analysed" }));
      }),
    );
    renderWithSWR(<TenderDetail id="t1" />);
    await userEvent.setup().selectOptions(await screen.findByLabelText("Status"), "analysed");
    await waitFor(() => expect(body).toEqual({ status: "analysed" }));
  });

  it("detail_404_message", async () => {
    server.use(http.get(backend("tenders/nope"), () => HttpResponse.json({ detail: "tender not found" }, { status: 404 })));
    renderWithSWR(<TenderDetail id="nope" />);
    expect(await screen.findByText("Tender not found.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to tenders" })).toHaveAttribute("href", "/tenders");
  });

  it("refreshes_the_reading_after_an_upload", async () => {
    serve(tender({ expected_documents: [] }));
    let uploaded = false;
    server.use(
      http.get(backend("tenders/t1/analysis"), () =>
        HttpResponse.json(reading({ analysis: uploaded ? analysis({ status: "queued", finished_at: null }) : null, files: [] })),
      ),
      http.post(backend("tenders/t1/files"), () => {
        uploaded = true;
        return HttpResponse.json({ attached: [tenderFile()], rejected: [], skipped: [] });
      }),
    );
    renderWithSWR(<TenderDetail id="t1" />);
    expect(await screen.findByText("The documents have not been read yet.")).toBeInTheDocument();
    await userEvent.upload(screen.getByLabelText("Choose files"), new File(["%PDF-1.7"], "NIT.pdf", { type: "application/pdf" }));
    expect(await screen.findByText("Waiting to start…")).toBeInTheDocument();
  });
});
