import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { formAnalysis } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { FormAnalysis } from "./FormAnalysis";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const PATH = backend("tenders/t1/forms/x1/analysis");
const TITLE = "Annexure-C: Bidder's particulars";

describe("FormAnalysis", () => {
  it("analyses a form field by field, with each answer's source and status, and redoes it with force", async () => {
    const urls: string[] = [];
    server.use(
      http.post(PATH, ({ request }) => {
        urls.push(request.url);
        return HttpResponse.json(urls.length === 1 ? formAnalysis() : formAnalysis({ reused: false }));
      }),
    );
    renderWithSWR(<FormAnalysis tenderId="t1" itemId="x1" title={TITLE} />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: `Analyse fields of ${TITLE}` }));

    const table = await screen.findByRole("table");
    const [, name, turnover, works, signature] = within(table).getAllByRole("row");
    expect(within(name).getByText("Name of the bidder: Example Infra Pvt Ltd")).toBeInTheDocument();
    expect(within(name).getByText("Verified fact")).toBeInTheDocument();
    expect(within(name).queryByText("Review required")).not.toBeInTheDocument();

    expect(within(turnover).getByText("Average turnover of last 3 years")).toBeInTheDocument();
    expect(within(turnover).getByText("₹1,25,00,000 (2024-25)")).toBeInTheDocument();
    expect(within(turnover).getByText("Turnover 2024-25: ₹1,25,00,000")).toBeInTheDocument();
    expect(within(turnover).getByText("Supported by records")).toBeInTheDocument();
    expect(within(turnover).getByText("Review required")).toBeInTheDocument();
    expect(within(turnover).getByText("Critical")).toBeInTheDocument();
    expect(within(turnover).getByText("Needed: Turnover for 2022-23 and 2023-24")).toBeInTheDocument();

    expect(within(works).getByText("Unsupported (answer dropped)")).toBeInTheDocument();
    expect(within(works).getByText("Left blank")).toBeInTheDocument();
    expect(within(works).getByText("No record cited.")).toBeInTheDocument();
    expect(within(signature).getByText("Needs input")).toBeInTheDocument();
    expect(within(signature).getByText("Needed: The authorised signatory must sign.")).toBeInTheDocument();

    expect(screen.getByText("Verified fact: 1")).toBeInTheDocument();
    expect(screen.getByText(/3 of 4 fields must be reviewed by a person/)).toBeInTheDocument();
    expect(screen.getByText("I/We declare that the information given is true.")).toBeInTheDocument();
    expect(screen.getByText("To be submitted on the bidder's letterhead.")).toBeInTheDocument();
    expect(new URL(urls[0]).searchParams.get("force")).toBeNull();

    await user.click(screen.getByRole("button", { name: `Analyse ${TITLE} again` }));
    await waitFor(() => expect(urls).toHaveLength(2));
    expect(new URL(urls[1]).searchParams.get("force")).toBe("true");
  });

  it("says when the saved analysis was reused", async () => {
    server.use(http.post(PATH, () => HttpResponse.json(formAnalysis({ reused: true }))));
    renderWithSWR(<FormAnalysis tenderId="t1" itemId="x1" title={TITLE} />);
    await userEvent.setup().click(screen.getByRole("button", { name: `Analyse fields of ${TITLE}` }));
    expect(await screen.findByText(/Unchanged since the last analysis/)).toBeInTheDocument();
  });

  it("shows why the AI could not analyse the form", async () => {
    server.use(http.post(PATH, () => HttpResponse.json({ detail: "Claude API could not be reached" }, { status: 502 })));
    renderWithSWR(<FormAnalysis tenderId="t1" itemId="x1" title={TITLE} />);
    await userEvent.setup().click(screen.getByRole("button", { name: `Analyse fields of ${TITLE}` }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The AI could not answer: Claude API could not be reached");
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("says so when the form has no fields to complete", async () => {
    server.use(http.post(PATH, () => HttpResponse.json(formAnalysis({ fields: [], counts: { verified_fact: 0, supported: 0, needs_input: 0, unsupported: 0 } }))));
    renderWithSWR(<FormAnalysis tenderId="t1" itemId="x1" title={TITLE} />);
    await userEvent.setup().click(screen.getByRole("button", { name: `Analyse fields of ${TITLE}` }));
    expect(await screen.findByText("No fields to complete were found in this form.")).toBeInTheDocument();
  });
});
