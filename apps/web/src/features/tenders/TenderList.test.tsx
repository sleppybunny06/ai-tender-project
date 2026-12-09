import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { UNREACHABLE_TEXT } from "@/lib/api";
import { page, tender } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { TenderList } from "./TenderList";
import { buildTenderQuery, closingToParam } from "./query";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

let requests: URL[];
let rows = [tender(), tender({ id: "t2", portal: "gem", portal_ref: "GEM/2026/B/1", title: "Laptop supply", value_inr: null, emd_inr: null, closing_at: null })];
let total = 2;

beforeEach(() => {
  requests = [];
  rows = [tender(), tender({ id: "t2", portal: "gem", portal_ref: "GEM/2026/B/1", title: "Laptop supply", value_inr: null, emd_inr: null, closing_at: null })];
  total = 2;
  server.use(
    http.get(backend("tenders"), ({ request }) => {
      requests.push(new URL(request.url));
      return HttpResponse.json(page(rows, total, Number(new URL(request.url).searchParams.get("page") ?? 1)));
    }),
  );
});

const last = () => requests[requests.length - 1].searchParams;

function setup(initial = "") {
  const onQueryChange = vi.fn();
  renderWithSWR(<TenderList initialQuery={initial} onQueryChange={onQueryChange} />);
  return { onQueryChange, user: userEvent.setup() };
}

describe("query helpers", () => {
  it("closingToParam is the end of that day in IST", () => {
    expect(closingToParam("2026-12-05")).toBe("2026-12-05T23:59:00+05:30");
  });
  it("buildTenderQuery adds closing_from unless closed tenders are included", () => {
    const now = new Date("2026-11-24T06:30:00Z");
    expect(new URLSearchParams(buildTenderQuery({ q: "laptop" }, now)).get("closing_from")).toBe("2026-11-24T06:30:00.000Z");
    expect(new URLSearchParams(buildTenderQuery({ include_closed: "1" }, now)).has("closing_from")).toBe(false);
  });
});

describe("TenderList", () => {
  it("renders_rows_with_formatted_money_and_dashes", async () => {
    setup();
    const nic = (await screen.findByRole("link", { name: /Renovation of Boundary Wall/ })).closest("tr")!;
    expect(within(nic).getByText("₹97,54,441")).toBeInTheDocument();
    expect(within(nic).getByText("₹1,95,100")).toBeInTheDocument();
    expect(within(nic).getByText("Jharkhand")).toBeInTheDocument();
    const gem = screen.getByRole("link", { name: "Laptop supply" }).closest("tr")!;
    expect(within(gem).getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(within(gem).getByText("No closing date")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Renovation/ })).toHaveAttribute("href", "/tenders/t1");
  });

  it("requests_open_tenders_by_default", async () => {
    setup();
    await screen.findByText("Laptop supply");
    expect(last().has("closing_from")).toBe(true);
    expect(last().get("page_size")).toBe("50");
  });

  it("include_closed_drops_closing_from", async () => {
    const { user, onQueryChange } = setup();
    await screen.findByText("Laptop supply");
    await user.click(screen.getByLabelText("Include closed tenders"));
    await waitFor(() => expect(last().has("closing_from")).toBe(false));
    expect(onQueryChange).toHaveBeenLastCalledWith("include_closed=1");
  });

  it("search_and_portal_filter_update_request_and_url", async () => {
    const { user, onQueryChange } = setup();
    await screen.findByText("Laptop supply");
    await user.type(screen.getByLabelText("Search"), "laptop{Enter}");
    await waitFor(() => expect(last().get("q")).toBe("laptop"));
    await user.selectOptions(screen.getByLabelText("Portal"), "gem");
    await waitFor(() => expect(last().get("portal")).toBe("gem"));
    expect(onQueryChange).toHaveBeenLastCalledWith("q=laptop&portal=gem");
  });

  it("authority_and_closing_before_filters", async () => {
    const { user } = setup();
    await screen.findByText("Laptop supply");
    await user.type(screen.getByLabelText("Authority"), "JUIDCO");
    await user.type(screen.getByLabelText("Closing before"), "2026-12-05");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(last().get("authority")).toBe("JUIDCO"));
    expect(last().get("closing_to")).toBe("2026-12-05T23:59:00+05:30");
  });

  it("value range filter", async () => {
    const { user } = setup();
    await screen.findByText("Laptop supply");
    await user.type(screen.getByLabelText("Min value (₹)"), "500000");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(last().get("value_min")).toBe("500000"));
  });

  it("status_tab_filters", async () => {
    const { user } = setup();
    await screen.findByText("Laptop supply");
    await user.click(screen.getByRole("tab", { name: "Shortlisted" }));
    await waitFor(() => expect(last().get("status")).toBe("shortlisted"));
    await user.click(screen.getByRole("tab", { name: "All" }));
    await waitFor(() => expect(last().has("status")).toBe(false));
  });

  it("follows the URL when it changes from outside (e.g. the Tenders nav link)", async () => {
    const onQueryChange = vi.fn();
    const { rerender } = renderWithSWR(<TenderList initialQuery="status=shortlisted" onQueryChange={onQueryChange} />);
    await screen.findByText("Laptop supply");
    expect(last().get("status")).toBe("shortlisted");
    rerender(<TenderList initialQuery="" onQueryChange={onQueryChange} />);
    await waitFor(() => expect(last().has("status")).toBe(false));
  });

  it("starts from the URL query", async () => {
    setup("q=erp&status=shortlisted&page=2");
    await screen.findByText("Laptop supply");
    expect(last().get("q")).toBe("erp");
    expect(last().get("status")).toBe("shortlisted");
    expect(last().get("page")).toBe("2");
    expect(screen.getByLabelText("Search")).toHaveValue("erp");
  });

  it("shortlist_calls_patch_then_refreshes", async () => {
    let patched: unknown;
    server.use(
      http.patch(backend("tenders/t1/status"), async ({ request }) => {
        patched = await request.json();
        rows = [tender({ status: "shortlisted" }), rows[1]];
        return HttpResponse.json(rows[0]);
      }),
    );
    const { user } = setup();
    const row = (await screen.findByRole("link", { name: /Renovation/ })).closest("tr")!;
    const before = requests.length;
    await user.click(within(row).getByRole("button", { name: "Shortlist" }));
    expect(patched).toEqual({ status: "shortlisted" });
    await waitFor(() => expect(requests.length).toBeGreaterThan(before));
    await waitFor(() => expect(within(screen.getByRole("link", { name: /Renovation/ }).closest("tr")!).getByText("Shortlisted")).toBeInTheDocument());
  });

  it("drop is hidden for dropped tenders and shortlist only for new", async () => {
    rows = [tender({ status: "dropped" }), tender({ id: "t3", title: "Shortlisted one", status: "shortlisted" })];
    setup();
    const dropped = (await screen.findByRole("link", { name: /Renovation/ })).closest("tr")!;
    expect(within(dropped).queryByRole("button", { name: "Drop" })).not.toBeInTheDocument();
    const shortlisted = screen.getByRole("link", { name: "Shortlisted one" }).closest("tr")!;
    expect(within(shortlisted).queryByRole("button", { name: "Shortlist" })).not.toBeInTheDocument();
    expect(within(shortlisted).getByRole("button", { name: "Drop" })).toBeInTheDocument();
  });

  it("pagination_next_requests_page_2", async () => {
    total = 120;
    const { user, onQueryChange } = setup();
    expect(await screen.findByText("Showing 1–2 of 120")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(last().get("page")).toBe("2"));
    expect(onQueryChange).toHaveBeenLastCalledWith("page=2");
    expect(screen.getByRole("button", { name: "Previous" })).toBeEnabled();
  });

  it("empty_state_message", async () => {
    rows = [];
    total = 0;
    setup();
    expect(await screen.findByText("No tenders match these filters.")).toBeInTheDocument();
  });

  it("backend_down_shows_message_and_retry", async () => {
    let fail = true;
    server.use(
      http.get(backend("tenders"), ({ request }) => {
        requests.push(new URL(request.url));
        return fail ? HttpResponse.json({ detail: UNREACHABLE_TEXT }, { status: 502 }) : HttpResponse.json(page(rows));
      }),
    );
    const { user } = setup();
    expect(await screen.findByRole("alert")).toHaveTextContent(UNREACHABLE_TEXT);
    fail = false;
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Laptop supply")).toBeInTheDocument();
  });
});
