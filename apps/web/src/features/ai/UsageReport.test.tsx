import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { aiUsageReport } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { UsageReport, byOperation } from "./UsageReport";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const me = (role: "admin" | "member") =>
  http.get(backend("auth/me"), () => HttpResponse.json({ id: "u1", email: "a@x.in", name: "Asha", role, is_active: true, created_at: "2026-11-24T00:00:00Z" }));

describe("byOperation", () => {
  it("sums the rows of each operation, costliest first", () => {
    const groups = byOperation(aiUsageReport().rows);
    expect(groups.map((g) => g.operation)).toEqual(["tender_reading", "assess", "chat"]);
    expect(groups[1].totals).toMatchObject({ calls: 7, input_tokens: 120000, cost: 2.4 });
    expect(groups[1].rows).toHaveLength(2);
  });
});

describe("UsageReport", () => {
  it("shows totals, the budget and the breakdown by operation, and changes the period", async () => {
    const asked: (string | null)[] = [];
    server.use(
      me("admin"),
      http.get(backend("ai/usage"), ({ request }) => {
        const days = new URL(request.url).searchParams.get("days");
        asked.push(days);
        return HttpResponse.json(days === "7" ? aiUsageReport({ days: 7, rows: [], total_estimated_cost_usd: "0" }) : aiUsageReport());
      }),
    );
    renderWithSWR(<UsageReport />);
    const user = userEvent.setup();

    expect(await screen.findByText("US$ 12.16")).toBeInTheDocument();
    expect(asked[0]).toBe("30");
    expect(screen.getByText("Estimated cost, last 30 days")).toBeInTheDocument();
    expect(screen.getByText("US$ 8.50")).toBeInTheDocument();
    expect(screen.getByText("85% of the US$ 10.00 monthly budget")).toBeInTheDocument();
    expect(screen.getByText("Over 80% of this month's AI budget is used.")).toBeInTheDocument();
    expect(screen.getByText("18")).toBeInTheDocument(); // calls in total

    const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(within(rows[0]).getByText("Tender reading")).toBeInTheDocument();
    expect(within(rows[0]).getByText("US$ 9.75")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Eligibility assessment")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Answered")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Reused, no call")).toBeInTheDocument();
    expect(within(rows[1]).getByText("7")).toBeInTheDocument();
    expect(within(rows[2]).getByText("Error")).toBeInTheDocument();
    expect(within(rows[2]).getByText("US$ 0.01")).toBeInTheDocument();
    expect(screen.getByText(/Costs are estimates from token counts at list prices/)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Period"), "7");
    await waitFor(() => expect(asked).toContain("7"));
    expect(await screen.findByText("No AI calls in the last 7 days.")).toBeInTheDocument();
  });

  it("is for admins only", async () => {
    server.use(me("member"));
    renderWithSWR(<UsageReport />);
    expect(await screen.findByText("Only admins can see AI usage.")).toBeInTheDocument();
  });

  it("shows an error from the backend with a retry", async () => {
    server.use(me("admin"), http.get(backend("ai/usage"), () => HttpResponse.json({ detail: "Admins only" }, { status: 403 })));
    renderWithSWR(<UsageReport />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Admins only");
    expect(screen.getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("says when no budget is set", async () => {
    server.use(me("admin"), http.get(backend("ai/usage"), () => HttpResponse.json(aiUsageReport({ monthly_budget_usd: null }))));
    renderWithSWR(<UsageReport />);
    expect(await screen.findByText("No monthly budget set (AI_MONTHLY_BUDGET_USD).")).toBeInTheDocument();
    expect(screen.queryByText(/of this month's AI budget/)).not.toBeInTheDocument();
  });
});
