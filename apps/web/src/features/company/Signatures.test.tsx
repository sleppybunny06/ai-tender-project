import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { libraryDoc } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { pickSignatureImages } from "./signatureImages";
import { Signatures } from "./Signatures";

const signatory = libraryDoc({ id: "s1", doc_type: "Signature", filename: "signature.png", stored_file_id: "f1", created_at: "2026-12-01T00:00:00Z" });
const devi = libraryDoc({ id: "s2", doc_type: "Signature", filename: "devi.png", stored_file_id: "f2", created_at: "2026-12-05T00:00:00Z" });
const seal = libraryDoc({ id: "s3", doc_type: "Company seal", filename: "seal.png", stored_file_id: "f3" });
const directors = [{ name: "S. Devi", designation: "MD", din: "07654321", signature_document_id: "s2" }, { name: "R. Rao", din: "01111111" }];
const profile = { id: "p1", signatory_name: "R. Kumar", signatory_designation: "Director", turnover: [], extras: {}, directors, experience: [] };

describe("pickSignatureImages", () => {
  it("chooses like the backend: a director's own signature, and for the signatory the newest one that isn't a director's", () => {
    const picked = pickSignatureImages([signatory, devi, seal, libraryDoc({ id: "x", doc_type: "Signature", filename: "scan.pdf" })], directors);
    expect(picked.signatory?.id).toBe("s1");
    expect(picked.director(directors[0])?.id).toBe("s2");
    expect(picked.director(directors[1])).toBeNull();
    expect(picked.seal?.id).toBe("s3");
  });
});

describe("Signatures", () => {
  function serve() {
    let put: { directors: { signature_document_id?: string | null }[] } | null = null;
    let deleted: string | null = null;
    server.use(
      http.get(backend("company/profile"), () => HttpResponse.json(profile)),
      http.get(backend("library"), () => HttpResponse.json([signatory, devi, seal])),
      http.get(backend("files/:id/url"), ({ params }) => HttpResponse.json({ url: `https://files.example/${params.id}.png`, expires_in: 600 })),
      http.put(backend("company/profile"), async ({ request }) => {
        put = (await request.json()) as typeof put;
        return HttpResponse.json(profile);
      }),
      http.delete(backend("library/:id"), ({ params }) => {
        deleted = String(params.id);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    return { put: () => put, deleted: () => deleted };
  }

  it("shows each signer with their signature, and says who has none", async () => {
    serve();
    renderWithSWR(<Signatures />);
    expect(await screen.findByRole("img", { name: "Signature of R. Kumar" })).toHaveAttribute("src", "https://files.example/f1.png");
    expect(await screen.findByRole("img", { name: "Signature of S. Devi" })).toHaveAttribute("src", "https://files.example/f2.png");
    const rao = screen.getByText("R. Rao").closest("li")!;
    expect(within(rao).getByText("No signature yet")).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: "Company seal" })).toBeInTheDocument();
  });

  it("removing a director's signature unlinks it and removes the image", async () => {
    const calls = serve();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    renderWithSWR(<Signatures />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Remove the signature of S. Devi" }));
    await waitFor(() => expect(calls.deleted()).toBe("s2"));
    expect(calls.put()?.directors[0].signature_document_id).toBeNull();
  });

  it("opens the signature pad to draw", async () => {
    serve();
    renderWithSWR(<Signatures />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Draw the signature of R. Rao" }));
    expect(screen.getByRole("img", { name: "Signature pad for R. Rao" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use this signature" })).toBeDisabled();
  });
});
