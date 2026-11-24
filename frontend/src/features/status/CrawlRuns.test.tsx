import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CrawlRun } from "@/lib/types";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { CrawlRuns } from "./CrawlRuns";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const run = (id: string, source: string, status: CrawlRun["status"], startedAt: string, extra: Partial<CrawlRun> = {}): CrawlRun => ({
  id,
  source,
  mode: "hosted",
  status,
  started_at: startedAt,
  finished_at: status === "running" ? null : new Date(new Date(startedAt).getTime() + 150_000).toISOString(),
  found: 27,
  created: 5,
  updated: 22,
  error: null,
  warnings: [],
  ...extra,
});

let runs: CrawlRun[];
beforeEach(() => {
  runs = [
    run("r3", "cppp", "failed", "2026-11-24T10:30:00Z", { error: "cppp: the portal showed a captcha instead of the organisation list", found: 0, created: 0, updated: 0 }),
    run("r2", "jharkhand", "succeeded", "2026-11-24T10:30:00Z", { warnings: ["jharkhand: UDD lists 139 tenders but only 50 could be read"] }),
    run("r1", "cppp", "succeeded", "2026-11-24T01:30:00Z"),
    run("r0", "gem", "skipped", "2026-11-24T01:30:00Z", { mode: "hosted", error: "handled by local runner", found: 0, created: 0, updated: 0 }),
  ];
  server.use(http.get(backend("crawl-runs"), () => HttpResponse.json(runs)));
});

const runRow = (id: string) => screen.getByTestId(`run-${id}`);

describe("CrawlRuns", () => {
  it("lists_runs_with_badges", async () => {
    renderWithSWR(<CrawlRuns />);
    expect(await screen.findByTestId("run-r2")).toBeInTheDocument();
    expect(within(runRow("r3")).getByText("Failed")).toBeInTheDocument();
    expect(within(runRow("r2")).getByText("Succeeded")).toBeInTheDocument();
    expect(within(runRow("r0")).getByText("Skipped")).toBeInTheDocument();
    expect(within(runRow("r2")).getByText("Jharkhand")).toBeInTheDocument();
    expect(within(runRow("r2")).getByText("2m 30s")).toBeInTheDocument();
    expect(within(runRow("r2")).getByText("27")).toBeInTheDocument();
  });

  it("failed_run_shows_error_in_details", async () => {
    renderWithSWR(<CrawlRuns />);
    await screen.findByTestId("run-r3");
    await userEvent.setup().click(within(runRow("r3")).getByRole("button", { name: "Details" }));
    expect(screen.getByText("cppp: the portal showed a captcha instead of the organisation list")).toBeInTheDocument();
  });

  it("warnings_listed", async () => {
    renderWithSWR(<CrawlRuns />);
    await screen.findByTestId("run-r2");
    expect(within(runRow("r2")).getByText("1 warning")).toBeInTheDocument();
    await userEvent.setup().click(within(runRow("r2")).getByRole("button", { name: "Details" }));
    expect(screen.getByText("jharkhand: UDD lists 139 tenders but only 50 could be read")).toBeInTheDocument();
  });

  it("run_now_reports_started_and_skipped", async () => {
    let posted = false;
    server.use(
      http.post(backend("crawl-runs"), ({ request }) => {
        posted = request.headers.get("x-requested-with") === "tender-app";
        return HttpResponse.json({ job_ids: ["j1", "j2"], skipped: ["jharkhand"] }, { status: 202 });
      }),
    );
    renderWithSWR(<CrawlRuns />);
    await screen.findByTestId("run-r2");
    await userEvent.setup().click(screen.getByRole("button", { name: "Run now" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Started: GeM, CPPP. Already running: Jharkhand.");
    expect(posted).toBe(true);
  });

  it("summary_flags_portal_whose_latest_run_failed", async () => {
    renderWithSWR(<CrawlRuns />);
    await screen.findByTestId("run-r2");
    const cppp = screen.getByTestId("summary-cppp");
    expect(within(cppp).getByText("Latest run failed")).toBeInTheDocument();
    expect(within(cppp).getByText(/Last success/)).toBeInTheDocument();
    expect(within(screen.getByTestId("summary-jharkhand")).queryByText("Latest run failed")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("summary-gem")).getByText("No successful crawl yet")).toBeInTheDocument();
  });

  it("shows empty state", async () => {
    runs = [];
    renderWithSWR(<CrawlRuns />);
    expect(await screen.findByText("No crawls have run yet. Press Run now to start one.")).toBeInTheDocument();
  });

  it("keeps polling after run now until the new runs appear", async () => {
    runs = [];
    server.use(http.post(backend("crawl-runs"), () => HttpResponse.json({ job_ids: ["j1"], skipped: [] }, { status: 202 })));
    renderWithSWR(<CrawlRuns pollMs={50} />);
    await screen.findByText("No crawls have run yet. Press Run now to start one.");
    await userEvent.setup().click(screen.getByRole("button", { name: "Run now" }));
    // The job starts a moment later on the server; no further clicks or reloads.
    runs = [run("r9", "gem", "running", "2026-11-24T10:30:00Z")];
    expect(await screen.findByTestId("run-r9", {}, { timeout: 2000 })).toBeInTheDocument();
  });

  it("refreshes after run now", async () => {
    let gets = 0;
    server.use(
      http.get(backend("crawl-runs"), () => ((gets += 1), HttpResponse.json(runs))),
      http.post(backend("crawl-runs"), () => HttpResponse.json({ job_ids: ["j1"], skipped: [] }, { status: 202 })),
    );
    renderWithSWR(<CrawlRuns />);
    await screen.findByTestId("run-r2");
    const before = gets;
    await userEvent.setup().click(screen.getByRole("button", { name: "Run now" }));
    await waitFor(() => expect(gets).toBeGreaterThan(before));
  });
});
