import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import type { CompanyProfile } from "@/lib/types";
import { companyProfile } from "@/test/fixtures";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { ProfileForm } from "./ProfileForm";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const PROFILE = backend("company/profile");
const serve = (p: CompanyProfile) => server.use(http.get(PROFILE, () => HttpResponse.json(p)));
const turnoverRows = () => within(screen.getByRole("group", { name: "Turnover" })).getAllByRole("row").slice(1);

describe("ProfileForm", () => {
  it("offers_details_found_in_documents_and_applies_one", async () => {
    serve(companyProfile({ cin: null, filled_from: { gstin: { library_document_id: "d1", title: "gst", doc_type: "GST certificate", page: 1, quote: "q", via: "rule", at: "2026-12-10T05:30:00Z" } } }));
    let accepted: unknown = null;
    server.use(
      http.get(backend("company/profile/suggestions"), () =>
        HttpResponse.json(accepted ? [] : [{ field: "cin", value: "U72200JH2016OPC003609", current: null, library_document_id: "d2", title: "cin", doc_type: "Incorporation certificate", page: 1, quote: "q", via: "rule" }]),
      ),
      http.post(backend("company/profile/suggestions/accept"), async ({ request }) => {
        accepted = await request.json();
        return HttpResponse.json(companyProfile({ cin: "U72200JH2016OPC003609" }));
      }),
    );
    renderWithSWR(<ProfileForm />);
    const user = userEvent.setup();
    expect(await screen.findByText("Found in your documents")).toBeInTheDocument();
    expect(screen.getByText(/From Incorporation certificate, page 1. The profile has: nothing/)).toBeInTheDocument();
    expect(screen.getByText("15 characters. Filled from GST certificate, page 1.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Use CIN from cin" }));
    await waitFor(() => expect(accepted).toEqual({ field: "cin", library_document_id: "d2" }));
    expect(await screen.findByLabelText("CIN")).toHaveValue("U72200JH2016OPC003609");
  });

  it("loads_and_shows_profile", async () => {
    serve(companyProfile());
    renderWithSWR(<ProfileForm />);
    expect(await screen.findByLabelText("Legal name")).toHaveValue("Example Infra Pvt Ltd");
    expect(screen.getByLabelText("PAN")).toHaveValue("ABCDE1234F");
    expect(screen.getByLabelText("IFSC")).toHaveValue("SBIN0001234");
    expect(screen.getByLabelText("Year of incorporation")).toHaveValue(2015);
    const [row] = turnoverRows();
    expect(within(row).getByLabelText("Financial year 1")).toHaveValue("2024-25");
    expect(within(row).getByLabelText("Turnover 1 (₹)")).toHaveValue("12500000.50");
    expect(screen.getByLabelText("Detail name 1")).toHaveValue("EPF code");
    expect(screen.getByLabelText("Detail value 1")).toHaveValue("JH/RNC/0000000");
  });

  it("empty profile shows empty fields", async () => {
    serve(companyProfile({ legal_name: null, pan: null, turnover: [], extras: {}, year_of_incorporation: null }));
    renderWithSWR(<ProfileForm />);
    expect(await screen.findByLabelText("Legal name")).toHaveValue("");
    expect(screen.getByLabelText("Year of incorporation")).toHaveValue(null);
    expect(screen.getByText("No turnover added yet.")).toBeInTheDocument();
  });

  it("save_puts_full_profile", async () => {
    serve(companyProfile());
    let body: Record<string, unknown> | null = null;
    let csrf: string | null = null;
    server.use(
      http.put(PROFILE, async ({ request }) => {
        csrf = request.headers.get("x-requested-with");
        body = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(companyProfile({ legal_name: "Example Infra Ltd", pan: "ABCDE1234F" }));
      }),
    );
    renderWithSWR(<ProfileForm />);
    const user = userEvent.setup();
    const name = await screen.findByLabelText("Legal name");
    await user.clear(name);
    await user.type(name, "Example Infra Ltd");
    await user.clear(screen.getByLabelText("CIN"));
    await user.type(screen.getByLabelText("CIN"), "U45200JH2015PTC000000");
    await user.click(screen.getByRole("button", { name: "Add detail" }));
    await user.type(screen.getByLabelText("Detail name 2"), "ESI code");
    await user.type(screen.getByLabelText("Detail value 2"), "123");
    await user.click(screen.getByRole("button", { name: "Save profile" }));

    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(csrf).toBe("tender-app");
    expect(body).toEqual({
      legal_name: "Example Infra Ltd",
      registered_address: "12 Main Road, Ranchi 834001",
      pan: "ABCDE1234F",
      gstin: "20ABCDE1234F1Z5",
      cin: "U45200JH2015PTC000000",
      udyam: "",
      year_of_incorporation: 2015,
      signatory_name: "A. Kumar",
      signatory_designation: "Director",
      phone: "+91 90000 00000",
      email: "bids@example.com",
      bank_account_name: "Example Infra Pvt Ltd",
      bank_account_number: "000011112222",
      bank_ifsc: "SBIN0001234",
      bank_name_branch: "SBI, Main Road Ranchi",
      turnover: [{ year: "2024-25", amount_inr: "12500000.50" }],
      extras: { "EPF code": "JH/RNC/0000000", "ESI code": "123" },
    });
    // ~60 typed keystrokes: about 2.5 s on an idle machine, past the 5 s default when the suite runs
    // alongside a dev server.
  }, 15_000);

  it("field_errors_from_422_shown_next_to_fields", async () => {
    serve(companyProfile());
    server.use(
      http.put(PROFILE, () =>
        HttpResponse.json(
          {
            detail: [
              { loc: ["body", "pan"], msg: "Value error, PAN format is not valid", type: "value_error" },
              { loc: ["body", "turnover", 0, "year"], msg: "Value error, year must be a financial year like 2024-25", type: "value_error" },
            ],
          },
          { status: 422 },
        ),
      ),
    );
    renderWithSWR(<ProfileForm />);
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Save profile" }));

    const pan = screen.getByLabelText("PAN");
    await waitFor(() => expect(pan).toHaveAttribute("aria-invalid", "true"));
    expect(pan).toHaveAccessibleDescription("PAN format is not valid");
    expect(screen.getByLabelText("Financial year 1")).toHaveAccessibleDescription("year must be a financial year like 2024-25");
    expect(screen.getByLabelText("GSTIN")).not.toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("alert")).toHaveTextContent("Some fields need attention.");
    expect(screen.queryByText("Saved.")).not.toBeInTheDocument();
  });

  it("turnover_rows_add_remove_max_10", async () => {
    serve(companyProfile());
    renderWithSWR(<ProfileForm />);
    const user = userEvent.setup();
    const add = await screen.findByRole("button", { name: "Add year" });
    for (let i = 0; i < 9; i++) await user.click(add);
    expect(turnoverRows()).toHaveLength(10);
    expect(add).toBeDisabled();
    expect(screen.getByText("At most 10 years.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Remove year 1" }));
    expect(turnoverRows()).toHaveLength(9);
    expect(add).toBeEnabled();
  });

  it("warns before leaving with unsaved changes", async () => {
    serve(companyProfile());
    renderWithSWR(<ProfileForm />);
    const user = userEvent.setup();
    const name = await screen.findByLabelText("Legal name");

    const clean = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(clean);
    expect(clean.defaultPrevented).toBe(false);

    await user.type(name, " (India)");
    const dirty = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(dirty);
    expect(dirty.defaultPrevented).toBe(true);
  });
});
