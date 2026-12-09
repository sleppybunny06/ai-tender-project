import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ActiveTender } from "@/lib/types";
import { tender } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import type { Tender } from "@/lib/types";
import { GetDocumentsControl, GetDocumentsNotice, useGetDocuments } from "./GetDocuments";

// The page puts the control in the header and the notice under it; render both together here.
function GetDocuments({ tender }: { tender: Tender }) {
  const docs = useGetDocuments(tender);
  return (
    <>
      <GetDocumentsControl docs={docs} />
      <GetDocumentsNotice docs={docs} />
    </>
  );
}

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const active = (overrides: Partial<ActiveTender> = {}): ActiveTender => ({
  tender_id: "t1",
  title: "Renovation of Boundary Wall, Main Gate",
  portal: "jharkhand",
  portal_ref: "2026_BCD_121399_1",
  reference_no: null,
  portal_url: null,
  expected_documents: [],
  expires_at: "2026-11-27T09:30:00Z", // 15:00 IST
  ...overrides,
});

const serveActive = (value: ActiveTender | null) => server.use(http.get(backend("active-tender"), () => HttpResponse.json(value)));
const button = (name: string) => screen.findByRole("button", { name });

afterEach(() => vi.restoreAllMocks());

describe("GetDocuments", () => {
  it.each(["new", "dropped"] as const)("hidden for %s tenders", async (status) => {
    serveActive(null);
    renderWithSWR(<GetDocuments tender={tender({ status })} />);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("button", { name: "Get documents" })).not.toBeInTheDocument();
  });

  it("get documents sets the active tender and opens the portal", async () => {
    serveActive(null);
    let body: unknown;
    server.use(
      http.put(backend("active-tender"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(active());
      }),
    );
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    const t = tender({ status: "shortlisted" });
    renderWithSWR(<GetDocuments tender={t} />);
    await userEvent.click(await button("Get documents"));
    expect(body).toEqual({ tender_id: "t1" });
    expect(open).toHaveBeenCalledWith(t.portal_url, "_blank", "noopener,noreferrer");
    expect(await screen.findByText(/Collecting documents until 15:00 IST/)).toBeInTheDocument();
  });

  it("stop clears the active tender", async () => {
    serveActive(active());
    let deleted = false;
    server.use(
      http.delete(backend("active-tender"), () => {
        deleted = true;
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderWithSWR(<GetDocuments tender={tender({ status: "documents_received" })} />);
    await userEvent.click(await button("Stop collecting"));
    expect(deleted).toBe(true);
    expect(await button("Get documents")).toBeInTheDocument();
  });

  it("notes another tender collecting", async () => {
    serveActive(active({ tender_id: "t9", title: "Road repair" }));
    renderWithSWR(<GetDocuments tender={tender({ status: "analysed" })} />);
    expect(await screen.findByText(/Collecting for another tender: Road repair/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Get documents" })).toBeInTheDocument();
  });

  it("shows the server error", async () => {
    serveActive(null);
    server.use(
      http.put(backend("active-tender"), () =>
        HttpResponse.json({ detail: "Shortlist this tender before collecting its documents" }, { status: 409 }),
      ),
    );
    vi.spyOn(window, "open").mockReturnValue(null);
    renderWithSWR(<GetDocuments tender={tender({ status: "shortlisted" })} />);
    await userEvent.click(await button("Get documents"));
    expect(await screen.findByText("Shortlist this tender before collecting its documents")).toBeInTheDocument();
    expect(window.open).not.toHaveBeenCalled();
  });
});
