import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import type { Assessment } from "@/lib/types";
import { assessment, tender } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { AiInsights } from "./AiInsights";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const STATUS = http.get(backend("ai/status"), () => HttpResponse.json({ enabled: true, model: "claude-opus-5-5", ocr_engine: "tesseract", document_search: false }));
const READING = { summary: "Boundary wall works for BCD Ranchi.", risks: ["Short work period"], model: "claude-opus-5-5", at: "2026-12-20T05:00:00Z", cut: false };
const ASSESS = backend("ai/tenders/t1/assessment");

const withAssessment = (a: Assessment) => tender({ ai: { reading: READING, assessment: a } });

describe("AiInsights", () => {
  it("shows the recommendation, why the backend overruled Claude, and each criterion with its checks and evidence", async () => {
    server.use(STATUS);
    renderWithSWR(<AiInsights tender={withAssessment(assessment())} onChanged={() => {}} />);

    expect(await screen.findByRole("button", { name: "Re-assess" })).toBeInTheDocument();
    expect(screen.getAllByText("Needs a closer look")[0]).toBeInTheDocument();
    expect(screen.getByText(/Claude recommended/)).toHaveTextContent("Claude recommended Bid; the backend's checks lowered it to Needs a closer look.");
    expect(screen.getByText(/Criterion 0: COMPLIANT → NEEDS_VERIFICATION/)).toBeInTheDocument();

    const table = screen.getByRole("table");
    const [, turnover, gst] = within(table).getAllByRole("row");
    expect(within(turnover).getByText("Average annual turnover of Rs. 50 lakh in the last 3 financial years.")).toBeInTheDocument();
    expect(within(turnover).getByText("Average turnover")).toBeInTheDocument();
    expect(within(turnover).getByText("Disqualifying")).toBeInTheDocument();
    expect(within(turnover).getByText("Not enough data")).toBeInTheDocument();
    expect(within(turnover).getByText("Needs 3 financial years of turnover; on record: 2024-25.")).toBeInTheDocument();
    expect(within(turnover).getByText("Based on: Turnover 2024-25")).toBeInTheDocument();
    expect(within(turnover).getByText("Needs verification")).toBeInTheDocument();
    expect(within(turnover).getByText("Only one of the three years is on record.")).toBeInTheDocument();
    expect(within(turnover).getByText("Quote verified")).toBeInTheDocument();
    expect(within(turnover).getByText("NIT.pdf, page 4")).toBeInTheDocument();
    expect(within(turnover).getByText("“Average annual turnover of Rs. 50 lakh”")).toBeInTheDocument();
    expect(within(turnover).getByText("Turnover 2024-25: ₹1,25,00,000")).toBeInTheDocument();
    expect(within(turnover).getByText("Confirmed")).toBeInTheDocument();

    expect(within(gst).getByText("Compliant")).toBeInTheDocument();
    expect(within(gst).getByText("Pass")).toBeInTheDocument();
    expect(within(gst).getByText("Quote not found in the document")).toBeInTheDocument();
    expect(within(gst).getByText("GST registration (GST certificate)")).toBeInTheDocument();
    expect(within(gst).getByText("· valid until 31 Mar 2031")).toBeInTheDocument();
    expect(within(gst).getByText("Based on: GST registration; Profile: GSTIN")).toBeInTheDocument();

    // Checks that belong to no criterion, and conflicts in the company's records.
    expect(screen.getByText("Deadline")).toBeInTheDocument();
    expect(screen.getByText("12 day(s) to closing (01-12-2099 11:00 IST).")).toBeInTheDocument();
    expect(screen.getByText("Document validity")).toBeInTheDocument();
    expect(screen.getByText("Exemption")).toBeInTheDocument();
    expect(screen.getByText(/No Udyam registration on record/)).toBeInTheDocument();
    expect(screen.getByText("Conflicts in the company's records")).toBeInTheDocument();
    expect(screen.getByText("turnover 2024-25")).toBeInTheDocument();
    expect(screen.getByText("11800000")).toBeInTheDocument();

    // The per-criterion table replaces the old gap list.
    expect(screen.queryByText("Gaps")).not.toBeInTheDocument();
  });

  it("re-assesses with force and says when the stored result was reused", async () => {
    const urls: string[] = [];
    server.use(
      STATUS,
      http.post(ASSESS, ({ request }) => {
        urls.push(request.url);
        const force = new URL(request.url).searchParams.get("force") === "true";
        return HttpResponse.json({
          assessment: force ? assessment({ recommendation: "BID", ai_recommendation: "BID", verdict: "bid", overrides: [] }) : { ...assessment(), reused: true },
          reading: READING,
        });
      }),
    );
    const onChanged = vi.fn();
    renderWithSWR(<AiInsights tender={withAssessment(assessment())} onChanged={onChanged} />);
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: "Update assessment" }));
    expect(await screen.findByText(/the saved result was shown without a new AI call/)).toBeInTheDocument();
    expect(new URL(urls[0]).searchParams.get("force")).toBeNull();

    await user.click(screen.getByRole("button", { name: "Re-assess" }));
    await waitFor(() => expect(urls).toHaveLength(2));
    expect(new URL(urls[1]).searchParams.get("force")).toBe("true");
    expect(await screen.findByText("Bid")).toBeInTheDocument();
    expect(screen.queryByText(/the saved result was shown/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Claude recommended/)).not.toBeInTheDocument();
    expect(onChanged).toHaveBeenCalledTimes(2);
  });

  it("explains an AI failure: not set up (503) or over budget (502)", async () => {
    let calls = 0;
    server.use(
      STATUS,
      http.post(ASSESS, () => {
        calls += 1;
        return calls === 1
          ? HttpResponse.json({ detail: "AI is not set up on this server (ANTHROPIC_API_KEY is empty)." }, { status: 503 })
          : HttpResponse.json({ detail: "This month's AI budget (US$ 10) is used up; raise AI_MONTHLY_BUDGET_USD or wait for next month." }, { status: 502 });
      }),
    );
    renderWithSWR(<AiInsights tender={tender({ ai: { reading: READING } })} onChanged={() => {}} />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Should we bid?" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("AI is not available: AI is not set up on this server (ANTHROPIC_API_KEY is empty).");
    await user.click(screen.getByRole("button", { name: "Should we bid?" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("The AI could not answer: This month's AI budget (US$ 10) is used up"));
  });

  it("still shows an assessment stored before per-criterion results, with its gaps", async () => {
    server.use(STATUS);
    const old = assessment();
    for (const k of ["recommendation", "ai_recommendation", "criteria", "checks", "overrides", "company_conflicts"] as const) delete old[k];
    renderWithSWR(<AiInsights tender={withAssessment(old)} onChanged={() => {}} />);
    expect(await screen.findByText("Gaps")).toBeInTheDocument();
    expect(screen.getByText("Needs a closer look")).toBeInTheDocument();
    expect(screen.getByText("→ Add turnover for 2022-23 and 2023-24.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
