import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { companyProfile } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { DirectorsExperience } from "./DirectorsExperience";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const WORK = { id: "w1", client: "JUIDCO", work: "CCTV at 40 junctions", order_value_inr: "12000000", completion_date: "2025-11-07" };

describe("DirectorsExperience", () => {
  it("adds a director and saves the whole profile with it", async () => {
    const profile = { ...companyProfile({ legal_name: "Demo Ltd" }), directors: [], experience: [WORK] };
    let put: Record<string, unknown> | null = null;
    server.use(
      http.get(backend("company/profile"), () => HttpResponse.json(profile)),
      http.get(backend("company/list-suggestions"), () => HttpResponse.json([])),
      http.put(backend("company/profile"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...profile, directors: put.directors });
      }),
    );
    renderWithSWR(<DirectorsExperience />);
    const user = userEvent.setup();
    expect(await screen.findByText("JUIDCO")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add director" }));
    await user.type(screen.getByLabelText("Director's name"), "S. Devi");
    await user.type(screen.getByLabelText("Designation"), "Managing Director");
    await user.type(screen.getByLabelText("DIN"), "07654321");
    await user.click(screen.getByRole("button", { name: "Save director" }));
    await waitFor(() => expect(put).not.toBeNull());
    expect(put!.directors).toEqual([{ name: "S. Devi", designation: "Managing Director", din: "07654321", pan: null, address: null, share_percent: null }]);
    expect(put!.legal_name).toBe("Demo Ltd");
    expect(put).not.toHaveProperty("id");
    expect(put).not.toHaveProperty("filled_from");
    expect(await screen.findByText("S. Devi")).toBeInTheDocument();
  });

  it("accepts a past work found in the documents", async () => {
    let accepted = false;
    server.use(
      http.get(backend("company/profile"), () => HttpResponse.json({ ...companyProfile(), directors: [], experience: accepted ? [WORK] : [] })),
      http.get(backend("company/list-suggestions"), () =>
        HttpResponse.json(accepted ? [] : [{ id: "g1", kind: "experience", data: { client: "JUIDCO", work: "CCTV at 40 junctions", order_value_inr: "12000000" }, sources: [{ title: "Work order", page: 2 }] }]),
      ),
      http.post(backend("company/list-suggestions/g1/accept"), () => {
        accepted = true;
        return HttpResponse.json({ ...companyProfile(), directors: [], experience: [WORK] });
      }),
    );
    renderWithSWR(<DirectorsExperience />);
    const user = userEvent.setup();
    expect(await screen.findByText(/Found in your documents/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Add past work JUIDCO" }));
    await waitFor(() => expect(accepted).toBe(true));
    expect(await screen.findByText("1,20,00,000")).toBeInTheDocument();
  });

  it("edits a past work and keeps its id", async () => {
    const profile = { ...companyProfile(), directors: [], experience: [WORK] };
    let put: Record<string, unknown> | null = null;
    server.use(
      http.get(backend("company/profile"), () => HttpResponse.json(profile)),
      http.get(backend("company/list-suggestions"), () => HttpResponse.json([])),
      http.put(backend("company/profile"), async ({ request }) => {
        put = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({ ...profile, experience: put.experience });
      }),
    );
    renderWithSWR(<DirectorsExperience />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Edit past work JUIDCO" }));
    const value = screen.getByLabelText("Order value (Rs)");
    expect(value).toHaveValue("12000000");
    await user.clear(value);
    await user.type(value, "12500000");
    await user.click(screen.getByRole("button", { name: "Save past work" }));
    await waitFor(() => expect(put).not.toBeNull());
    expect(put!.experience).toEqual([expect.objectContaining({ id: "w1", client: "JUIDCO", order_value_inr: "12500000", completion_date: "2025-11-07" })]);
  });
});
