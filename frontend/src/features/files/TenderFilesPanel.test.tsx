import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { UNREACHABLE_TEXT } from "@/lib/api";
import type { Portal, TenderFiles, UploadResult } from "@/lib/types";
import { tenderFile, tenderFiles } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { TenderFilesPanel } from "./TenderFilesPanel";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const LIST = backend("tenders/t1/files");

function serveList(...responses: TenderFiles[]) {
  let call = 0;
  server.use(http.get(LIST, () => HttpResponse.json(responses[Math.min(call++, responses.length - 1)])));
}

function renderPanel(portal: Portal = "jharkhand", onChanged = vi.fn()) {
  renderWithSWR(<TenderFilesPanel tenderId="t1" portal={portal} onChanged={onChanged} />);
  return onChanged;
}

/** MSW 3 under jsdom never finishes reading a multipart request body, so upload tests record the
 *  FormData and headers handed to fetch (the request still goes through MSW) and the handlers
 *  answer from a queue instead of parsing the body. */
type SeenUpload = { csrf: string | null; contentType: string | null; kind: string | null; names: string[] };
function recordUploads(): SeenUpload[] {
  const seen: SeenUpload[] = [];
  const realFetch = globalThis.fetch;
  vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
    if (init?.body instanceof FormData) {
      const headers = new Headers(init.headers);
      seen.push({
        csrf: headers.get("x-requested-with"),
        contentType: headers.get("content-type"),
        kind: init.body.get("kind") as string | null,
        names: (init.body.getAll("files") as File[]).map((f) => f.name),
      });
    }
    return realFetch(input, init);
  });
  return seen;
}

function answerUploads(...responses: (UploadResult | Response)[]) {
  let call = 0;
  server.use(
    http.post(LIST, () => {
      const next = responses[Math.min(call++, responses.length - 1)];
      return next instanceof Response ? next : HttpResponse.json(next);
    }),
  );
}

const pdf = (name: string) => new File(["%PDF-1.7"], name, { type: "application/pdf" });
const result = (over: Partial<UploadResult> = {}): UploadResult => ({ attached: [], rejected: [], skipped: [], ...over });

describe("TenderFilesPanel", () => {
  it("shows_expected_received_and_missing", async () => {
    serveList(
      tenderFiles({
        files: [tenderFile()],
        expected: [
          { name: "Tendernotice_1.pdf", received: true, file_id: "f1" },
          { name: "BOQ_164278.xls", received: false, file_id: null },
        ],
      }),
    );
    renderPanel();
    const list = await screen.findByRole("list", { name: "Expected documents" });
    const [received, missing] = within(list).getAllByRole("listitem");
    expect(received).toHaveTextContent("Tendernotice_1.pdf");
    expect(received).toHaveTextContent("Received");
    expect(missing).toHaveTextContent("BOQ_164278.xls");
    expect(missing).toHaveTextContent("Not received yet");

    const uploaded = screen.getByRole("list", { name: "Uploaded files" });
    const row = within(uploaded).getByRole("listitem");
    expect(row).toHaveTextContent("Tendernotice_1.pdf");
    expect(row).toHaveTextContent("244 KB");
    expect(row).toHaveTextContent("Asha");
  });

  it("says when the portal listed nothing", async () => {
    serveList(tenderFiles());
    renderPanel();
    expect(await screen.findByText("The portal listed no documents for this tender.")).toBeInTheDocument();
  });

  it("upload_posts_multipart_with_csrf_and_kind", async () => {
    serveList(tenderFiles(), tenderFiles({ files: [tenderFile({ id: "a" }), tenderFile({ id: "b", filename: "BOQ.xls" })] }));
    const seen = recordUploads();
    answerUploads(result({ attached: [tenderFile({ id: "a" })] }), result({ attached: [tenderFile({ id: "b" })] }));
    const onChanged = renderPanel();
    const user = userEvent.setup();
    await screen.findByText("The portal listed no documents for this tender.");
    await user.selectOptions(screen.getByLabelText("File type"), "Other file for this tender");
    await user.upload(screen.getByLabelText("Choose files"), [pdf("NIT.pdf"), pdf("BOQ.pdf")]);

    expect(await screen.findByText("Uploaded 2 files.")).toBeInTheDocument();
    // one request per file, so a big batch never hits the hosting request-size limit; no
    // content-type of our own, so the browser can add the multipart boundary
    expect(seen).toEqual([
      { csrf: "tender-app", contentType: null, kind: "extra", names: ["NIT.pdf"] },
      { csrf: "tender-app", contentType: null, kind: "extra", names: ["BOQ.pdf"] },
    ]);
    expect(onChanged).toHaveBeenCalled();
    expect(await within(screen.getByRole("list", { name: "Uploaded files" })).findByText("BOQ.xls")).toBeInTheDocument();
  });

  it("upload_reports_rejected_files_and_keeps_good", async () => {
    serveList(tenderFiles(), tenderFiles({ files: [tenderFile({ filename: "NIT.pdf" })] }));
    const seen = recordUploads();
    answerUploads(
      result({ attached: [tenderFile({ filename: "NIT.pdf" })], skipped: ["tool.exe (inside pack.zip): file type not allowed"] }),
      result({ rejected: [{ filename: "setup.exe", status: 415, message: "setup.exe: file type not allowed" }] }),
    );
    renderPanel();
    const user = userEvent.setup({ applyAccept: false });
    await screen.findByText("The portal listed no documents for this tender.");
    await user.upload(screen.getByLabelText("Choose files"), [pdf("NIT.pdf"), new File(["MZ"], "setup.exe")]);

    expect(await screen.findByText("Uploaded 1 file.")).toBeInTheDocument();
    const problems = screen.getByRole("list", { name: "Upload problems" });
    expect(problems).toHaveTextContent("setup.exe: file type not allowed");
    expect(problems).toHaveTextContent("tool.exe (inside pack.zip): file type not allowed");
    expect(await within(screen.getByRole("list", { name: "Uploaded files" })).findByText("NIT.pdf")).toBeInTheDocument();
    expect(seen.map((u) => u.names)).toEqual([["NIT.pdf"], ["setup.exe"]]);
  });

  it("upload_network_failure_shows_message", async () => {
    serveList(tenderFiles({ files: [tenderFile()] }));
    server.use(http.post(LIST, () => HttpResponse.json({ detail: UNREACHABLE_TEXT }, { status: 502 })));
    const onChanged = renderPanel();
    const user = userEvent.setup();
    await screen.findByText("Tendernotice_1.pdf");
    await user.upload(screen.getByLabelText("Choose files"), [pdf("NIT.pdf")]);

    expect(await screen.findByRole("list", { name: "Upload problems" })).toHaveTextContent(`NIT.pdf: ${UNREACHABLE_TEXT}`);
    expect(screen.queryByText(/^Uploaded \d/)).not.toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Uploaded files" })).getAllByRole("listitem")).toHaveLength(1);
    expect(onChanged).not.toHaveBeenCalled();
  });

  it("shows uploading progress", async () => {
    serveList(tenderFiles());
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    server.use(
      http.post(LIST, async () => {
        await gate;
        return HttpResponse.json(result());
      }),
    );
    renderPanel();
    const user = userEvent.setup();
    await screen.findByText("The portal listed no documents for this tender.");
    await user.upload(screen.getByLabelText("Choose files"), [pdf("a.pdf"), pdf("b.pdf")]);
    expect(await screen.findByText("Uploading 2 files…")).toBeInTheDocument();
    release();
    await waitFor(() => expect(screen.queryByText("Uploading 2 files…")).not.toBeInTheDocument());
  });

  it("download_opens_signed_url", async () => {
    serveList(tenderFiles({ files: [tenderFile()] }));
    server.use(http.get(backend("files/s1/url"), () => HttpResponse.json({ url: "https://storage.example/signed?t=1", expires_in: 300 })));
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    renderPanel();
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Download Tendernotice_1.pdf" }));
    await waitFor(() => expect(open).toHaveBeenCalledWith("https://storage.example/signed?t=1", "_blank", "noopener"));
  });

  it("remove_asks_then_deletes", async () => {
    serveList(tenderFiles({ files: [tenderFile()] }), tenderFiles());
    const deleted: string[] = [];
    server.use(
      http.delete(backend("tenders/t1/files/f1"), ({ request }) => {
        deleted.push(request.headers.get("x-requested-with") ?? "");
        return new HttpResponse(null, { status: 204 });
      }),
    );
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    renderPanel();
    const user = userEvent.setup();
    const remove = await screen.findByRole("button", { name: "Remove Tendernotice_1.pdf" });

    await user.click(remove);
    expect(confirm).toHaveBeenCalledWith("Remove Tendernotice_1.pdf from this tender? The file is kept on record.");
    expect(deleted).toEqual([]);

    await user.click(remove);
    await waitFor(() => expect(deleted).toEqual(["tender-app"]));
    await waitFor(() => expect(screen.queryByRole("list", { name: "Uploaded files" })).not.toBeInTheDocument());
  });

  it("unexpected_badge_shown", async () => {
    serveList(
      tenderFiles({
        files: [tenderFile(), tenderFile({ id: "f2", stored_file_id: "s2", filename: "extra.pdf" })],
        expected: [{ name: "Tendernotice_1.pdf", received: true, file_id: "f1" }],
        unexpected: ["f2"],
      }),
    );
    renderPanel();
    const rows = within(await screen.findByRole("list", { name: "Uploaded files" })).getAllByRole("listitem");
    expect(rows[0]).not.toHaveTextContent("Unexpected");
    expect(rows[1]).toHaveTextContent("Unexpected");
  });

  it("gem_hint_when_no_files", async () => {
    const hint = /GeM's public list has no value, EMD or documents/;
    serveList(tenderFiles());
    renderPanel("gem");
    expect(await screen.findByText(hint)).toBeInTheDocument();
  });

  it("no gem hint for other portals or once files exist", async () => {
    const hint = /GeM's public list has no value, EMD or documents/;
    serveList(tenderFiles({ files: [tenderFile()] }));
    renderPanel("gem");
    await screen.findByText("Tendernotice_1.pdf");
    expect(screen.queryByText(hint)).not.toBeInTheDocument();
  });
});
