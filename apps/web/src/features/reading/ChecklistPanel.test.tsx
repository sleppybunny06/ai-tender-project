import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { startDownload } from "@/lib/download";
import type { Checklist } from "@/lib/types";
import { analysis, checklist, checklistEntry, extractedItem, libraryDoc, reading } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { ChecklistPanel } from "./ChecklistPanel";
import { ReadingPanel } from "./ReadingPanel";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
vi.mock("@/lib/download", () => ({ startDownload: vi.fn() }));

const CHECKLIST = backend("tenders/t1/checklist");
const LIBRARY = [
  libraryDoc({ id: "d1", title: "GST registration", doc_type: "GST certificate" }),
  libraryDoc({ id: "d2", title: "ISO 9001", doc_type: "ISO certificate", valid_until: null }),
  libraryDoc({ id: "d3", title: "PAN of the firm", doc_type: "PAN card", valid_until: null }),
];

function serve(...responses: Checklist[]) {
  let call = 0;
  server.use(
    http.get(CHECKLIST, () => HttpResponse.json(responses[Math.min(call++, responses.length - 1)])),
    http.get(backend("library"), () => HttpResponse.json(LIBRARY)),
    http.get(backend("library/types"), () => HttpResponse.json(["GST certificate", "PAN card", "ISO certificate", "Other"])),
  );
}

const pan = extractedItem({ id: "r2", kind: "required_document", text: "PAN card of the firm.", doc_type: "PAN card", page: 2, snippet: "2. PAN card of the firm." });
const labour = extractedItem({ id: "r3", kind: "required_document", text: "Valid labour licence.", doc_type: "Labour licence", page: 2, snippet: "7. Valid labour licence." });
const turnover = extractedItem({ id: "r4", kind: "required_document", text: "CA turnover certificate for 3 years", doc_type: "CA turnover certificate", years_required: 3 });
const oem = extractedItem({ id: "r5", kind: "required_document", text: "OEM Authorization Certificate", doc_type: "Other", needs_review: true });

describe("ChecklistPanel", () => {
  it("renders_present_missing_and_warnings", async () => {
    serve(
      checklist([
        checklistEntry({ warnings: [{ code: "expired", date: "2026-10-31" }] }),
        checklistEntry({ item: labour, status: "missing", document: null, match: null }),
        checklistEntry({
          item: turnover, match: "type", warnings: [{ code: "years", required: 3, available: 2 }],
          document: { id: "d7", title: "Turnover 2024-25", doc_type: "CA turnover certificate", valid_until: null, stored_file_id: "s7" },
        }),
        checklistEntry({
          item: oem, match: "title",
          document: { id: "d8", title: "OEM authorization letter - Dell", doc_type: "Other", valid_until: null, stored_file_id: "s8" },
        }),
        checklistEntry({ item: pan, status: "missing", document: null, match: null, warnings: [{ code: "chosen_removed" }] }),
        checklistEntry({ item: { ...pan, id: "r6", text: "ESI registration" }, status: "not_applicable", document: null, match: null }),
      ]),
    );
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    expect(await screen.findByText("2 present · 1 suggested · 2 missing · 1 not applicable · 0 to arrange")).toBeInTheDocument();
    const [gst, missing, years, title, removed, na] = within(screen.getByRole("list", { name: "Required documents" })).getAllByRole("listitem");
    expect(gst).toHaveTextContent("Present");
    expect(gst).toHaveTextContent("GST registration");
    expect(gst).toHaveTextContent("31 Mar 2031");
    expect(gst).toHaveTextContent("matched by type");
    expect(gst).toHaveTextContent("Expired on 31 Oct 2026");
    expect(missing).toHaveTextContent("Missing");
    expect(missing).toHaveTextContent("Labour licence");
    await userEvent.click(within(missing).getByRole("button", { name: "p. 2 · bid.pdf" }));
    expect(within(missing).getByText("7. Valid labour licence.")).toBeInTheDocument();
    expect(years).toHaveTextContent("3 years asked, 2 in the library");
    expect(title).toHaveTextContent("matched by title — check");
    expect(within(title).getByText("Suggested")).toBeInTheDocument();
    expect(within(title).queryByText("Present")).not.toBeInTheDocument();
    expect(title).toHaveTextContent("Check");
    expect(removed).toHaveTextContent("The chosen file was removed");
    expect(na).toHaveTextContent("Not applicable");
  });

  it("override_marks_not_applicable", async () => {
    let seen: { body: unknown; csrf: string | null } | null = null;
    serve(checklist([checklistEntry({ item: labour, status: "missing", document: null, match: null })]), checklist([checklistEntry({ item: labour, status: "not_applicable", document: null, match: null })]));
    server.use(
      http.put(backend("tenders/t1/checklist/r3"), async ({ request }) => {
        seen = { body: await request.json(), csrf: request.headers.get("x-requested-with") };
        return HttpResponse.json(checklistEntry({ item: labour, status: "not_applicable", document: null, match: null }));
      }),
    );
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    await userEvent.selectOptions(await screen.findByRole("combobox", { name: "Document for Valid labour licence." }), "not_applicable");
    await waitFor(() => expect(seen).toEqual({ body: { choice: "not_applicable" }, csrf: "tender-app" }));
    expect(await screen.findByText("0 present · 0 missing · 1 not applicable · 0 to arrange")).toBeInTheDocument();
  });

  it("choose_specific_file", async () => {
    let body: unknown = null;
    serve(checklist([checklistEntry({ item: pan, status: "missing", document: null, match: null })]));
    server.use(
      http.put(backend("tenders/t1/checklist/r2"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(checklistEntry({ item: pan, match: "user" }));
      }),
    );
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    const select = await screen.findByRole("combobox", { name: "Document for PAN card of the firm." });
    await waitFor(() => expect(within(select).getAllByRole("option").length).toBe(6));
    const labels = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(labels.slice(0, 4)).toEqual(["Automatic", "Not applicable", "Will be arranged", "PAN of the firm (PAN card)"]);
    await userEvent.selectOptions(select, "file:d3");
    await waitFor(() => expect(body).toEqual({ choice: "file", library_document_id: "d3" }));
  });

  it("download_matched_document", async () => {
    serve(checklist([checklistEntry()]));
    server.use(http.get(backend("files/s9/url"), () => HttpResponse.json({ url: "https://storage.example/s9?token=x", expires_in: 300 })));
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Download GST registration" }));
    await waitFor(() => expect(startDownload).toHaveBeenCalledWith("https://storage.example/s9?token=x"));
  });

  it("add_required_document_posts", async () => {
    let body: unknown = null;
    serve(checklist([]), checklist([checklistEntry({ item: { ...pan, source: "user", text: "Bank solvency certificate", doc_type: "Other" }, status: "missing", document: null, match: null })]));
    server.use(
      http.post(backend("tenders/t1/items"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(extractedItem({ id: "n1", kind: "required_document", source: "user" }), { status: 201 });
      }),
    );
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    await userEvent.type(await screen.findByRole("textbox", { name: "New required document" }), "Bank solvency certificate");
    const type = screen.getByRole("combobox", { name: "Document type" });
    await waitFor(() => expect(within(type).getAllByRole("option").length).toBe(4));
    await userEvent.selectOptions(type, "Other");
    await userEvent.click(screen.getByRole("button", { name: "Add required document" }));
    await waitFor(() => expect(body).toEqual({ kind: "required_document", text: "Bank solvency certificate", doc_type: "Other" }));
    expect(await screen.findByText("Bank solvency certificate")).toBeInTheDocument();
  });

  it("empty_state_text", async () => {
    serve(checklist([]));
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    expect(await screen.findByText("No required documents found yet. Read the documents, or add one.")).toBeInTheDocument();
  });

  it("refreshes_when_reading_finishes", async () => {
    serve(checklist([]), checklist([checklistEntry()]));
    let call = 0;
    const states = [reading({ analysis: analysis({ status: "running", step: "extract", finished_at: null }) }), reading()];
    server.use(http.get(backend("tenders/t1/analysis"), () => HttpResponse.json(states[Math.min(call++, 1)])));
    renderWithSWR(
      <>
        <ReadingPanel tenderId="t1" pollMs={20} />
        <ChecklistPanel tenderId="t1" />
      </>,
    );
    expect(await screen.findByText("No required documents found yet. Read the documents, or add one.")).toBeInTheDocument();
    expect(await screen.findByText("1 present · 0 missing · 0 not applicable · 0 to arrange")).toBeInTheDocument();
  });

  it("edit_required_document_patches", async () => {
    let body: unknown = null;
    serve(checklist([checklistEntry({ item: oem, status: "missing", document: null, match: null })]));
    server.use(
      http.patch(backend("tenders/t1/items/r5"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ...oem, text: "OEM authorisation letter", doc_type: "Other", needs_review: false });
      }),
    );
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    const list = await screen.findByRole("list", { name: "Required documents" });
    await userEvent.click(within(list).getByRole("button", { name: "Edit" }));
    const text = within(list).getByRole("textbox", { name: "Edit requirement" });
    await userEvent.clear(text);
    await userEvent.type(text, "OEM authorisation letter");
    const type = within(list).getByRole("combobox", { name: "Edit document type" });
    await waitFor(() => expect(within(type).getAllByRole("option").length).toBe(4));
    await userEvent.selectOptions(type, "ISO certificate");
    await userEvent.click(within(list).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(body).toEqual({ text: "OEM authorisation letter", doc_type: "ISO certificate" }));
  });

  it("remove_required_document_asks_then_deletes", async () => {
    let deleted = 0;
    serve(checklist([checklistEntry({ item: labour, status: "missing", document: null, match: null })]), checklist([]));
    server.use(http.delete(backend("tenders/t1/items/r3"), () => (deleted++, new HttpResponse(null, { status: 204 }))));
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(true);
    renderWithSWR(<ChecklistPanel tenderId="t1" />);
    const list = await screen.findByRole("list", { name: "Required documents" });
    await userEvent.click(within(list).getByRole("button", { name: "Remove" }));
    expect(confirm).toHaveBeenCalledWith("Remove this requirement? It stays on record.");
    await waitFor(() => expect(deleted).toBe(1));
    expect(await screen.findByText("No required documents found yet. Read the documents, or add one.")).toBeInTheDocument();
  });
});
