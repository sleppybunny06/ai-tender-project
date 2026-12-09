import { screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { page, tender } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { Dashboard } from "./Dashboard";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

// Role queries walk the whole dashboard; on a busy CI runner they take longer than the 1 s default.
const WAIT = { timeout: 5000 };
const inHours = (h: number) => new Date(Date.now() + h * 3600_000).toISOString();

describe("Dashboard", () => {
  it("shows stage counts, the week's deadlines and portal checks", async () => {
    const soon = tender({ id: "s1", title: "Solar street lights", status: "shortlisted", closing_at: inHours(50) });
    const dropped = tender({ id: "d1", title: "Dropped one", status: "dropped", closing_at: inHours(30) });
    server.use(
      http.get(backend("auth/me"), () => HttpResponse.json({ id: "u1", email: "a@x.in", name: "Asha Rao", role: "member", is_active: true, created_at: "2026-11-24T00:00:00Z" })),
      http.get(backend("tenders"), ({ request }) => {
        const q = new URL(request.url).searchParams;
        if (q.get("status")) return HttpResponse.json(page([], q.get("status") === "shortlisted" ? 3 : 1));
        return HttpResponse.json(page([soon, dropped], 2));
      }),
      http.get(backend("crawl-runs"), () =>
        HttpResponse.json([{ id: "r1", source: "gem", mode: "hosted", status: "succeeded", started_at: inHours(-2), finished_at: inHours(-1.9), found: 9, created: 4, updated: 1, error: null, warnings: [] }]),
      ),
    );
    renderWithSWR(<Dashboard />);

    expect(await screen.findByRole("heading", { level: 1, name: /, Asha$/ }, WAIT)).toBeInTheDocument();
    const shortlisted = await screen.findByRole("link", { name: /Shortlisted\s*3/ }, WAIT);
    expect(shortlisted).toHaveAttribute("href", "/tenders?status=shortlisted");

    const rail = screen.getByRole("region", { name: "Closing in the next 7 days" });
    expect(await within(rail).findByTitle("Solar street lights", {}, WAIT)).toHaveAttribute("href", "/tenders/s1");
    expect(within(rail).queryByTitle("Dropped one")).not.toBeInTheDocument(); // dropped tenders stay off the week
    expect(within(rail).getByText("1 tender due")).toBeInTheDocument();

    const portals = screen.getByRole("region", { name: "Portals" });
    expect(within(portals).getByText(/^Checked /)).toBeInTheDocument();
  });
});
