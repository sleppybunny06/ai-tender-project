import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { WatchItem } from "@/lib/types";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { WatchlistEditor } from "./WatchlistEditor";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const item = (id: string, kind: WatchItem["kind"], value: string, portal: string | null = null): WatchItem => ({
  id,
  kind,
  value,
  portal,
  created_at: "2026-11-24T00:00:00Z",
});

let items: WatchItem[];
beforeEach(() => {
  items = [item("k1", "keyword", "software"), item("g1", "gem_category", "Desktop Computers"), item("o1", "nic_org", "BCD EinC", "jharkhand")];
  server.use(http.get(backend("watchlist"), () => HttpResponse.json(items)));
});

const section = (name: string) => screen.getByRole("region", { name });

describe("WatchlistEditor", () => {
  it("groups_items_by_kind", async () => {
    renderWithSWR(<WatchlistEditor />);
    await screen.findByText("software");
    expect(within(section("Keywords")).getByText("software")).toBeInTheDocument();
    expect(within(section("GeM categories")).getByText("Desktop Computers")).toBeInTheDocument();
    expect(within(section("Organisations (CPPP / Jharkhand)")).getByRole("listitem")).toHaveTextContent("BCD EinC · Jharkhand");
  });

  it("add_keyword_posts_trimmed", async () => {
    let body: unknown;
    server.use(
      http.post(backend("watchlist"), async ({ request }) => {
        body = await request.json();
        items = [...items, item("k2", "keyword", "ERP")];
        return HttpResponse.json(items[items.length - 1], { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderWithSWR(<WatchlistEditor />);
    await screen.findByText("software");
    const keywords = section("Keywords");
    await user.type(within(keywords).getByLabelText("New keyword"), "  ERP  ");
    await user.click(within(keywords).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(body).toEqual({ kind: "keyword", value: "ERP" }));
    expect(await within(keywords).findByText("ERP")).toBeInTheDocument();
    expect(within(keywords).getByLabelText("New keyword")).toHaveValue("");
  });

  it("duplicate_shows_409_message", async () => {
    server.use(http.post(backend("watchlist"), () => HttpResponse.json({ detail: "already on the watch list" }, { status: 409 })));
    const user = userEvent.setup();
    renderWithSWR(<WatchlistEditor />);
    await screen.findByText("software");
    const keywords = section("Keywords");
    await user.type(within(keywords).getByLabelText("New keyword"), "software");
    await user.click(within(keywords).getByRole("button", { name: "Add" }));
    expect(await within(keywords).findByRole("alert")).toHaveTextContent("Already on the watch list.");
  });

  it("remove_calls_delete", async () => {
    let deleted = "";
    server.use(
      http.delete(backend("watchlist/:id"), ({ params }) => {
        deleted = String(params.id);
        items = items.filter((i) => i.id !== deleted);
        return new HttpResponse(null, { status: 204 });
      }),
    );
    renderWithSWR(<WatchlistEditor />);
    await screen.findByText("software");
    await userEvent.setup().click(screen.getByRole("button", { name: "Remove software" }));
    await waitFor(() => expect(deleted).toBe("k1"));
    await waitFor(() => expect(screen.queryByText("software")).not.toBeInTheDocument());
  });

  it("org_add_sends_portal", async () => {
    let body: unknown;
    server.use(
      http.post(backend("watchlist"), async ({ request }) => {
        body = await request.json();
        return HttpResponse.json(item("o2", "nic_org", "AIIMS New Delhi", "cppp"), { status: 201 });
      }),
    );
    const user = userEvent.setup();
    renderWithSWR(<WatchlistEditor />);
    await screen.findByText("software");
    const orgs = section("Organisations (CPPP / Jharkhand)");
    await user.selectOptions(within(orgs).getByLabelText("Portal"), "cppp");
    await user.type(within(orgs).getByLabelText("New organisation"), "AIIMS New Delhi");
    await user.click(within(orgs).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(body).toEqual({ kind: "nic_org", portal: "cppp", value: "AIIMS New Delhi" }));
  });

  it("empty_keywords_note", async () => {
    items = [item("o1", "nic_org", "BCD EinC", "jharkhand")];
    renderWithSWR(<WatchlistEditor />);
    expect(
      await screen.findByText("No keywords yet. The CPPP and Jharkhand crawls only follow the organisations listed below."),
    ).toBeInTheDocument();
  });

  it("blank value is not sent", async () => {
    let called = false;
    server.use(http.post(backend("watchlist"), () => ((called = true), HttpResponse.json({}, { status: 201 }))));
    renderWithSWR(<WatchlistEditor />);
    await screen.findByText("software");
    await userEvent.setup().click(within(section("Keywords")).getByRole("button", { name: "Add" }));
    expect(called).toBe(false);
  });
});
