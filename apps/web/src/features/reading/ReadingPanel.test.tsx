import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Reading } from "@/lib/types";
import { analysis, extractedItem, fileReading, reading } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { ReadingPanel } from "./ReadingPanel";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const ANALYSIS = backend("tenders/t1/analysis");
const ITEMS = backend("tenders/t1/items");

function serveReading(...responses: Reading[]) {
  let call = 0;
  server.use(http.get(ANALYSIS, () => HttpResponse.json(responses[Math.min(call++, responses.length - 1)])));
}

function renderPanel(onChanged = vi.fn()) {
  renderWithSWR(<ReadingPanel tenderId="t1" onChanged={onChanged} pollMs={20} />);
  return onChanged;
}

const emd = extractedItem({
  id: "e1", kind: "field", field_key: "emd_inr", text: "EMD: ₹ 1,20,000", value: { inr: "120000.00" },
  page: 2, snippet: "ईएमडी राशि/EMD Amount\n1,20,000",
});
const closing = extractedItem({
  id: "c1", kind: "field", field_key: "closing_at", text: "Bid closing", value: { at: "2026-12-05T15:00:00+05:30" }, page: 1, snippet: "Bid End Date/Time",
});
const validity = extractedItem({ id: "v1", kind: "field", field_key: "bid_validity_days", text: "Bid validity", value: { days: 90 }, page: 1, snippet: "Bid Validity(Days) : 90" });
const criterion = extractedItem({ id: "g1" });
const annexure = extractedItem({ id: "x1", kind: "annexure", text: "Annexure-A: Format of Bid Covering Letter", page: 4, snippet: "Annexure-A" });

afterEach(() => vi.restoreAllMocks());

describe("ReadingPanel", () => {
  it("not_read_shows_button_and_starts_reading", async () => {
    let csrf: string | null = null;
    serveReading(reading({ analysis: null, files: [fileReading({ status: null, page_count: 0 })] }), reading({ analysis: analysis({ status: "queued", finished_at: null }) }));
    server.use(
      http.post(ANALYSIS, ({ request }) => {
        csrf = request.headers.get("x-requested-with");
        return HttpResponse.json(analysis({ status: "queued", finished_at: null }), { status: 202 });
      }),
    );
    renderPanel();
    expect(await screen.findByText("The documents have not been read yet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Read documents" }));
    expect(await screen.findByText("Waiting to start…")).toBeInTheDocument();
    expect(csrf).toBe("tender-app");
  });

  it("polling_shows_ocr_progress", async () => {
    serveReading(
      reading({ analysis: analysis({ status: "queued", finished_at: null }) }),
      reading({ analysis: analysis({ status: "running", step: "ocr", message: "Reading scanned pages: 2 of 5", finished_at: null }) }),
      reading({ analysis: analysis({ status: "running", step: "ocr", message: "Reading scanned pages: 2 of 5", finished_at: null }) }),
      reading({ analysis: analysis() }),
    );
    renderPanel();
    expect(await screen.findByText("Waiting to start…")).toBeInTheDocument();
    expect(await screen.findByText("Reading scanned pages: 2 of 5")).toBeInTheDocument();
    expect(await screen.findByText(/^Read on .*Found 2 values/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read again" })).toBeInTheDocument();
  });

  it("shows_step_copy_while_converting_and_extracting", async () => {
    serveReading(
      reading({ analysis: analysis({ status: "running", step: "convert", finished_at: null }) }),
      reading({ analysis: analysis({ status: "running", step: "extract", finished_at: null }) }),
    );
    renderPanel();
    expect(await screen.findByText("Reading the files…")).toBeInTheDocument();
    expect(await screen.findByText("Finding values and requirements…")).toBeInTheDocument();
  });

  it("done_shows_values_with_source_quote", async () => {
    serveReading(reading({ items: [emd, closing, validity] }));
    renderPanel();
    const table = await screen.findByRole("table", { name: "Values found" });
    const emdRow = within(table).getByRole("row", { name: /EMD/ });
    expect(emdRow).toHaveTextContent("₹1,20,000");
    expect(within(table).getByRole("row", { name: /Bid closing/ })).toHaveTextContent("5 Dec 2026");
    expect(within(table).getByRole("row", { name: /Bid validity/ })).toHaveTextContent("90 days");
    const source = within(emdRow).getByRole("button", { name: "p. 2 · bid.pdf" });
    expect(source).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(source);
    expect(source).toHaveAttribute("aria-expanded", "true");
    expect(within(emdRow).getByText(/ईएमडी राशि\/EMD Amount/)).toBeInTheDocument();
  });

  it("differs_from_portal_badge", async () => {
    serveReading(reading({ items: [{ ...emd, differs_from_portal: true }, { ...validity, needs_review: true }] }));
    renderPanel();
    const table = await screen.findByRole("table", { name: "Values found" });
    expect(within(within(table).getByRole("row", { name: /EMD/ })).getByText("Differs from portal")).toBeInTheDocument();
    expect(within(within(table).getByRole("row", { name: /Bid validity/ })).getByText("Check")).toBeInTheDocument();
  });

  it("failed_shows_try_again", async () => {
    let posted = 0;
    serveReading(reading({ analysis: analysis({ status: "failed", message: "Reading failed: storage: download failed with HTTP 503" }) }));
    server.use(http.post(ANALYSIS, () => (posted++, HttpResponse.json(analysis({ status: "queued" }), { status: 202 }))));
    renderPanel();
    expect(await screen.findByRole("alert")).toHaveTextContent("Reading failed: storage: download failed with HTTP 503");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(posted).toBe(1));
  });

  it("without_documents_explains_the_next_step_instead_of_offering_a_button", async () => {
    // A button here could only fail ("Upload the tender documents first."), which read as "reading is broken".
    serveReading(reading({ analysis: null, files: [] }));
    renderPanel();
    expect(await screen.findByText(/Nothing to read yet\. Upload this tender's documents in the Documents panel/)).toBeInTheDocument();
    expect(screen.getByText(/reading starts by itself/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Read documents" })).not.toBeInTheDocument();
    expect(screen.queryByText("The documents have not been read yet.")).not.toBeInTheDocument();
  });

  it("for_gem_says_to_download_the_bid_document_first", async () => {
    serveReading(reading({ analysis: null, files: [] }));
    renderWithSWR(<ReadingPanel tenderId="t1" portal="gem" pollMs={20} />);
    expect(await screen.findByText(/Download the bid document with the button at the top of the page/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Read documents" })).not.toBeInTheDocument();
  });

  it("start_shows_409_detail_when_the_documents_went_away_meanwhile", async () => {
    // e.g. removed in another tab after this page loaded
    serveReading(reading({ analysis: null, files: [fileReading({ status: null, page_count: 0 })] }));
    server.use(http.post(ANALYSIS, () => HttpResponse.json({ detail: "Upload the tender documents first." }, { status: 409 })));
    renderPanel();
    await userEvent.click(await screen.findByRole("button", { name: "Read documents" }));
    expect(await screen.findByText("Upload the tender documents first.")).toBeInTheDocument();
  });

  it("edit_item_patches", async () => {
    let body: unknown = null;
    let csrf: string | null = null;
    serveReading(reading({ items: [criterion] }));
    server.use(
      http.patch(backend("tenders/t1/items/g1"), async ({ request }) => {
        csrf = request.headers.get("x-requested-with");
        body = await request.json();
        return HttpResponse.json({ ...criterion, text: "Valid GST registration in Jharkhand", user_edited: true });
      }),
    );
    renderPanel();
    const list = await screen.findByRole("list", { name: "Eligibility" });
    await userEvent.click(within(list).getByRole("button", { name: "Edit" }));
    const input = within(list).getByRole("textbox", { name: "Edit criterion" });
    await userEvent.clear(input);
    await userEvent.type(input, "Valid GST registration in Jharkhand");
    await userEvent.click(within(list).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body).toEqual({ text: "Valid GST registration in Jharkhand" }));
    expect(csrf).toBe("tender-app");
  });

  it("cancel_edit_keeps_text", async () => {
    serveReading(reading({ items: [criterion] }));
    renderPanel();
    const list = await screen.findByRole("list", { name: "Eligibility" });
    await userEvent.click(within(list).getByRole("button", { name: "Edit" }));
    await userEvent.type(within(list).getByRole("textbox", { name: "Edit criterion" }), " changed");
    await userEvent.click(within(list).getByRole("button", { name: "Cancel" }));
    expect(within(list).getByText(criterion.text)).toBeInTheDocument();
    expect(within(list).queryByRole("textbox")).not.toBeInTheDocument();
  });

  it("remove_asks_then_deletes", async () => {
    let deleted = 0;
    serveReading(reading({ items: [annexure] }));
    server.use(http.delete(backend("tenders/t1/items/x1"), () => (deleted++, new HttpResponse(null, { status: 204 }))));
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    renderPanel();
    const list = await screen.findByRole("list", { name: "Annexures and forms" });
    await userEvent.click(within(list).getByRole("button", { name: "Remove" }));
    expect(confirm).toHaveBeenCalledWith("Remove this item? It stays on record.");
    expect(deleted).toBe(0);
    await userEvent.click(within(list).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(deleted).toBe(1));
  });

  it("add_criterion_posts", async () => {
    let body: unknown = null;
    serveReading(reading({ items: [] }));
    server.use(
      http.post(ITEMS, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(extractedItem({ id: "n1", source: "user", text: "Registered with RCD" }), { status: 201 });
      }),
    );
    renderPanel();
    await userEvent.type(await screen.findByRole("textbox", { name: "New criterion" }), "Registered with RCD");
    await userEvent.click(screen.getByRole("button", { name: "Add criterion" }));
    await waitFor(() => expect(body).toEqual({ kind: "eligibility", text: "Registered with RCD" }));
    expect(screen.getByRole("textbox", { name: "New criterion" })).toHaveValue("");
  });

  it("file_lines_show_ocr_and_messages", async () => {
    serveReading(
      reading({
        files: [
          fileReading({ filename: "scan.pdf", page_count: 5, ocr_pages_done: 5, ocr_pages_total: 5 }),
          fileReading({ tender_file_id: "f2", filename: "old.doc", status: "unsupported", page_count: 0, message: "Old Word (.doc) files can't be read; save it as PDF or .docx and upload it again." }),
          fileReading({ tender_file_id: "f3", filename: "big.pdf", page_count: 90, ocr_pages_done: 60, ocr_pages_total: 60, message: "Only the first 60 scanned pages are read." }),
        ],
      }),
    );
    renderPanel();
    const files = await screen.findByRole("list", { name: "Files read" });
    const [scan, old, big] = within(files).getAllByRole("listitem");
    expect(scan).toHaveTextContent("scan.pdf: 5 pages, 5 read by OCR");
    expect(old).toHaveTextContent("old.doc: Old Word (.doc) files can't be read");
    expect(big).toHaveTextContent("big.pdf: 90 pages, 60 read by OCR. Only the first 60 scanned pages are read.");
  });

  it("calls_onChanged_when_reading_finishes", async () => {
    serveReading(reading({ analysis: analysis({ status: "running", step: "extract", finished_at: null }) }), reading({ analysis: analysis() }));
    const onChanged = renderPanel();
    expect(await screen.findByText("Finding values and requirements…")).toBeInTheDocument();
    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1));
    await new Promise((r) => setTimeout(r, 100)); // further polls of a finished reading don't call it again
    expect(onChanged).toHaveBeenCalledTimes(1);
  });

  it("does_not_call_onChanged_for_a_reading_already_done", async () => {
    serveReading(reading());
    const onChanged = renderPanel();
    expect(await screen.findByText(/^Read on/)).toBeInTheDocument();
    expect(onChanged).not.toHaveBeenCalled();
  });

  it("edit_value_patches_and_refreshes_the_tender", async () => {
    const bodies: unknown[] = [];
    serveReading(reading({ items: [emd, closing, validity] }));
    server.use(
      http.patch(backend("tenders/t1/items/:id"), async ({ request }) => {
        bodies.push(await request.json());
        return HttpResponse.json(emd);
      }),
    );
    const onChanged = renderPanel();
    const table = await screen.findByRole("table", { name: "Values found" });
    await userEvent.click(within(within(table).getByRole("row", { name: /EMD/ })).getByRole("button", { name: "Edit" }));
    const amount = within(table).getByRole("textbox", { name: "Edit EMD" });
    expect(amount).toHaveValue("120000");
    await userEvent.clear(amount);
    await userEvent.type(amount, "1,50,000");
    await userEvent.click(within(table).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies).toEqual([{ value: { inr: "1,50,000" } }]));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());

    await userEvent.click(within(within(table).getByRole("row", { name: /Bid closing/ })).getByRole("button", { name: "Edit" }));
    const when = within(table).getByLabelText("Edit Bid closing");
    expect(when).toHaveValue("2026-12-05T15:00");
    await userEvent.clear(when);
    await userEvent.type(when, "2026-12-06T17:00");
    await userEvent.click(within(table).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies[1]).toEqual({ value: { at: "2026-12-06T17:00" } }));

    await userEvent.click(within(within(table).getByRole("row", { name: /Bid validity/ })).getByRole("button", { name: "Edit" }));
    const days = within(table).getByRole("spinbutton", { name: "Edit Bid validity" });
    await userEvent.clear(days);
    await userEvent.type(days, "120");
    await userEvent.click(within(table).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(bodies[2]).toEqual({ value: { days: 120 } }));
  });

  it("remove_value_asks_then_deletes", async () => {
    let deleted = 0;
    serveReading(reading({ items: [emd] }));
    server.use(http.delete(backend("tenders/t1/items/e1"), () => (deleted++, new HttpResponse(null, { status: 204 }))));
    vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    renderPanel();
    const table = await screen.findByRole("table", { name: "Values found" });
    await userEvent.click(within(table).getByRole("button", { name: "Remove" }));
    expect(window.confirm).toHaveBeenCalledWith("Remove this value? It stays on record.");
    await waitFor(() => expect(deleted).toBe(1));
  });
});
