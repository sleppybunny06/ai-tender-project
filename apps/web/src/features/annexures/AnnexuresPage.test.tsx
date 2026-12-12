import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { goTo } from "@/lib/navigate";
import { page, tender } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { recordUploads } from "@/test/upload";
import { AnnexuresPage } from "./AnnexuresPage";
import { annexure, steps } from "./fixtures";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

describe("AnnexuresPage", () => {
  it("lists annexures with their progress and problems", async () => {
    server.use(
      http.get(backend("annexures"), () =>
        HttpResponse.json([
          annexure(),
          annexure({ id: "a2", title: "Annexure-F: Experience", steps: steps({ fill: "running", ready: "waiting" }),
            checks: [{ code: "profile_gaps", severity: "warning", step: "match", message: "m", action: "a" }] }),
        ]),
      ),
      http.get(backend("tenders"), () => HttpResponse.json(page([]))),
    );
    renderWithSWR(<AnnexuresPage />);
    expect(await screen.findByRole("link", { name: "Annexure-F: Experience" })).toHaveAttribute("href", "/annexures/a2");
    expect(screen.getByText("Filling")).toBeInTheDocument();
    expect(screen.getByText("Ready to review")).toBeInTheDocument();
    expect(screen.getByText("1 to check")).toBeInTheDocument();
  });

  it("uploads an annexure for a tender and opens it", async () => {
    const seen = recordUploads();
    server.use(
      http.get(backend("annexures"), () => HttpResponse.json([])),
      http.get(backend("tenders"), () => HttpResponse.json(page([tender({ id: "t1", title: "CCTV for Ranchi" })]))),
      http.post(backend("annexures"), () => HttpResponse.json(annexure({ id: "a9", steps: steps({ read: "waiting", identify: "waiting", match: "waiting", fill: "waiting", ready: "waiting" }) }), { status: 201 })),
    );
    renderWithSWR(<AnnexuresPage />);
    const user = userEvent.setup();
    expect(await screen.findByText(/No annexures yet/)).toBeInTheDocument();
    await user.selectOptions(await screen.findByLabelText("For tender (optional)"), "t1");
    await user.upload(screen.getByLabelText("Annexure file"), new File(["%PDF-1.4"], "annexure-c.pdf", { type: "application/pdf" }));
    await user.click(screen.getByRole("button", { name: "Upload and fill" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("/annexures/a9"));
    expect(seen[0].fields.tender_id).toBe("t1");
  });
});
