import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { startDownload } from "@/lib/download";
import type { LibraryDocument } from "@/lib/types";
import { libraryDoc, usage } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { recordUploads } from "@/test/upload";
import { LibraryPage } from "./LibraryPage";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
vi.mock("@/lib/download", () => ({ startDownload: vi.fn() }));

const TYPES = ["GST certificate", "PAN card", "Other", "Solvency certificate"];

function serve(...lists: LibraryDocument[][]) {
  let call = 0;
  server.use(
    http.get(backend("library"), () => HttpResponse.json(lists[Math.min(call++, lists.length - 1)])),
    http.get(backend("library/types"), () => HttpResponse.json(TYPES)),
    http.get(backend("storage/usage"), () => HttpResponse.json(usage(30))),
  );
}

const rows = async () => within(await screen.findByRole("table")).getAllByRole("row").slice(1); // skip the header

describe("LibraryPage", () => {
  it("lists_documents_with_expiry_badges", async () => {
    serve([
      libraryDoc({ id: "a", title: "Old GST", valid_until: "2025-03-31", expired: true }),
      libraryDoc({ id: "b", title: "PAN", doc_type: "PAN card", valid_until: "2026-12-10", expires_soon: true, year: "2026-27" }),
      libraryDoc({ id: "c", title: "ISO 9001", valid_until: null }),
    ]);
    renderWithSWR(<LibraryPage />);
    const [expired, soon, undated] = await rows();
    expect(expired).toHaveTextContent("Old GST");
    expect(expired).toHaveTextContent("31 Mar 2025");
    expect(within(expired).getByText("Expired")).toBeInTheDocument();
    expect(soon).toHaveTextContent("PAN card");
    expect(soon).toHaveTextContent("2026-27");
    expect(within(soon).getByText("Expires soon")).toBeInTheDocument();
    expect(undated).not.toHaveTextContent(/Expire/);
    expect(undated).toHaveTextContent("176 KB");
    expect(screen.getByText("Storage: 307 MB of 1 GB (30%)")).toBeInTheDocument();
  });

  it("filters by type", async () => {
    const asked: string[] = [];
    server.use(
      http.get(backend("library"), ({ request }) => {
        asked.push(new URL(request.url).searchParams.get("doc_type") ?? "");
        return HttpResponse.json([]);
      }),
      http.get(backend("library/types"), () => HttpResponse.json(TYPES)),
      http.get(backend("storage/usage"), () => HttpResponse.json(usage(1))),
    );
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    expect(await screen.findByText("No documents yet.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Filter by type"), "PAN card");
    await waitFor(() => expect(asked).toContain("PAN card"));
  });

  it("add_document_posts_multipart", async () => {
    serve([], [libraryDoc({ id: "n", title: "Company PAN", doc_type: "PAN card" })]);
    const seen = recordUploads();
    server.use(http.post(backend("library"), () => HttpResponse.json(libraryDoc({ id: "n", title: "Company PAN" }), { status: 201 })));
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    await screen.findByText("No documents yet.");

    await user.upload(screen.getByLabelText("File"), new File(["%PDF"], "PAN.pdf", { type: "application/pdf" }));
    await user.selectOptions(screen.getByLabelText("Document type"), "PAN card");
    await user.type(screen.getByLabelText("Title"), "Company PAN");
    await user.type(screen.getByLabelText("Valid until"), "2030-03-31");
    await user.click(screen.getByRole("button", { name: "Add document" }));

    expect(await screen.findByText(/^Added Company PAN. It is being read now/)).toBeInTheDocument();
    expect(seen).toHaveLength(1);
    expect(seen[0].csrf).toBe("tender-app");
    expect(seen[0].contentType).toBeNull();
    expect(seen[0].fields).toMatchObject({ file: "PAN.pdf", doc_type: "PAN card", title: "Company PAN", valid_until: "2030-03-31" });
    const [row] = await rows();
    await waitFor(() => expect(row).toHaveTextContent("Company PAN"));
  });

  it("add_document_needs_a_file_and_detects_the_type_by_default", async () => {
    serve([]);
    const seen = recordUploads();
    server.use(http.post(backend("library"), () => HttpResponse.json(libraryDoc({ read_status: "queued" }), { status: 201 })));
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    await screen.findByText("No documents yet.");
    expect(screen.getByLabelText("Document type")).toHaveValue("auto");
    await user.click(screen.getByRole("button", { name: "Add document" }));
    expect(await screen.findByText("Choose a file to add.")).toBeInTheDocument();
    expect(seen).toHaveLength(0);
    await user.upload(screen.getByLabelText("File"), new File(["%PDF"], "x.pdf"));
    await user.click(screen.getByRole("button", { name: "Add document" }));
    await waitFor(() => expect(seen).toHaveLength(1));
    expect(seen[0].fields).toMatchObject({ doc_type: "auto" });
  });

  it("shows_what_reading_found_and_offers_read_again", async () => {
    serve([
      libraryDoc({
        read_status: "done",
        read_message: "Filled 3 profile details.",
        facts: [
          { key: "doc_type", value: "GST certificate", page: 1, quote: "GST", source: "rule" },
          { key: "gstin", value: "20AADCJ6770A1Z3", page: 1, quote: "GSTIN 20AADCJ6770A1Z3", source: "rule" },
          { key: "legal_name", value: "DEMO PRIVATE LIMITED", page: 1, quote: "Legal Name", source: "ai" },
        ],
      }),
    ]);
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    expect(await screen.findByText(/Filled 3 profile details./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "2 details found" }));
    expect(screen.getByText("GSTIN")).toBeInTheDocument();
    expect(screen.getByText(/20AADCJ6770A1Z3/)).toBeInTheDocument();
    expect(screen.getByText(/page 1, AI/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read GST registration again" })).toBeInTheDocument();
  });

  it("new_type_option_reveals_text_field", async () => {
    serve([]);
    const seen = recordUploads();
    server.use(http.post(backend("library"), () => HttpResponse.json(libraryDoc(), { status: 201 })));
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    await screen.findByText("No documents yet.");
    expect(screen.queryByLabelText("New type name")).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Document type"), "New type…");
    await user.type(screen.getByLabelText("New type name"), "Bank solvency letter");
    await user.upload(screen.getByLabelText("File"), new File(["%PDF"], "solvency.pdf"));
    await user.click(screen.getByRole("button", { name: "Add document" }));
    await waitFor(() => expect(seen).toHaveLength(1));
    expect(seen[0].fields.doc_type).toBe("Bank solvency letter");
  });

  it("edit_patches_fields", async () => {
    serve([libraryDoc()], [libraryDoc({ title: "GSTIN certificate", notes: "renewed" })]);
    let body: unknown = null;
    server.use(
      http.patch(backend("library/d1"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(libraryDoc({ title: "GSTIN certificate", notes: "renewed" }));
      }),
    );
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit GST registration" }));
    const form = screen.getByRole("form", { name: "Edit GST registration" });
    const title = within(form).getByLabelText("Title");
    await user.clear(title);
    await user.type(title, "GSTIN certificate");
    await user.type(within(form).getByLabelText("Notes"), "renewed");
    await user.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() =>
      expect(body).toEqual({
        doc_type: "GST certificate",
        title: "GSTIN certificate",
        year: null,
        valid_from: "2026-04-01",
        valid_until: "2031-03-31",
        notes: "renewed",
      }),
    );
    await waitFor(() => expect(screen.queryByRole("form", { name: "Edit GST registration" })).not.toBeInTheDocument());
  });

  it("remove_asks_and_deletes", async () => {
    serve([libraryDoc()], []);
    const deleted: string[] = [];
    server.use(
      http.delete(backend("library/d1"), ({ request }) => {
        deleted.push(request.headers.get("x-requested-with") ?? "");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    renderWithSWR(<LibraryPage />);
    const user = userEvent.setup();
    const remove = await screen.findByRole("button", { name: "Remove GST registration" });
    await user.click(remove);
    expect(confirm).toHaveBeenCalledWith("Remove GST registration from the library? The file is kept on record.");
    expect(deleted).toEqual([]);
    await user.click(remove);
    await waitFor(() => expect(deleted).toEqual(["tender-app"]));
    expect(await screen.findByText("No documents yet.")).toBeInTheDocument();
  });

  it("download_opens_signed_url", async () => {
    serve([libraryDoc()]);
    server.use(http.get(backend("files/s9/url"), () => HttpResponse.json({ url: "https://storage.example/gst", expires_in: 300 })));
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    renderWithSWR(<LibraryPage />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Download GST registration" }));
    await waitFor(() => expect(startDownload).toHaveBeenCalledWith("https://storage.example/gst"));
    expect(open).not.toHaveBeenCalled();
  });
});
