import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { goTo } from "@/lib/navigate";
import { tender } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend } from "@/test/render";
import { ManualTenderForm } from "./ManualTenderForm";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
beforeEach(() => vi.mocked(goTo).mockClear());

describe("ManualTenderForm", () => {
  it("manual_form_requires_title", async () => {
    let called = false;
    server.use(http.post(backend("tenders"), () => ((called = true), HttpResponse.json({}))));
    render(<ManualTenderForm />);
    await userEvent.setup().click(screen.getByRole("button", { name: "Add tender" }));
    expect(screen.getByLabelText("Title")).toBeInvalid();
    expect(called).toBe(false);
  });

  it("manual_form_posts_and_navigates", async () => {
    let body: Record<string, unknown> = {};
    server.use(
      http.post(backend("tenders"), async ({ request }) => {
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(tender({ id: "m1", portal: "manual" }), { status: 201 });
      }),
    );
    const user = userEvent.setup();
    render(<ManualTenderForm />);
    await user.type(screen.getByLabelText("Title"), "Supply of desktops (from email)");
    await user.type(screen.getByLabelText("Reference no."), "REF-9");
    await user.type(screen.getByLabelText("Closing date and time"), "2026-12-01T11:00");
    await user.type(screen.getByLabelText("EMD (₹)"), "25000");
    await user.click(screen.getByRole("button", { name: "Add tender" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("/tenders/m1"));
    expect(body).toEqual({ title: "Supply of desktops (from email)", reference_no: "REF-9", closing_at: "2026-12-01T11:00", emd_inr: "25000" });
  });

  it("manual_form_shows_backend_error", async () => {
    server.use(
      http.post(backend("tenders"), () =>
        HttpResponse.json({ detail: [{ loc: ["body", "value_inr"], msg: "Input should be a valid decimal" }] }, { status: 422 }),
      ),
    );
    const user = userEvent.setup();
    render(<ManualTenderForm />);
    await user.type(screen.getByLabelText("Title"), "X");
    await user.type(screen.getByLabelText("Value (₹)"), "12abc");
    await user.click(screen.getByRole("button", { name: "Add tender" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("value_inr: Input should be a valid decimal");
    expect(goTo).not.toHaveBeenCalled();
  });
});
