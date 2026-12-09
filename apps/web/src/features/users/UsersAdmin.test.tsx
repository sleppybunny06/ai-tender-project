import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { User } from "@/lib/types";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { UsersAdmin } from "./UsersAdmin";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));

const user = (id: string, name: string, role: User["role"], is_active = true): User => ({
  id,
  name,
  email: `${name.toLowerCase()}@company.in`,
  role,
  is_active,
  created_at: "2026-11-24T00:00:00Z",
});

const admin = user("u1", "Asha", "admin");
let users: User[];
let usersRequested: boolean;

beforeEach(() => {
  users = [admin, user("u2", "Ravi", "member")];
  usersRequested = false;
  server.use(
    http.get(backend("auth/me"), () => HttpResponse.json(admin)),
    http.get(backend("users"), () => ((usersRequested = true), HttpResponse.json(users))),
  );
});

const row = (name: string) => screen.getByRole("cell", { name }).closest("tr")!;

describe("UsersAdmin", () => {
  it("member_sees_admin_only_message_and_no_users_request", async () => {
    server.use(http.get(backend("auth/me"), () => HttpResponse.json(user("u2", "Ravi", "member"))));
    renderWithSWR(<UsersAdmin />);
    expect(await screen.findByText("Only admins can manage users.")).toBeInTheDocument();
    expect(usersRequested).toBe(false);
  });

  it("admin_lists_users", async () => {
    renderWithSWR(<UsersAdmin />);
    expect(await screen.findByRole("cell", { name: "Ravi" })).toBeInTheDocument();
    expect(within(row("Ravi")).getByText("ravi@company.in")).toBeInTheDocument();
    expect(within(row("Ravi")).getByText("Member")).toBeInTheDocument();
    expect(screen.getByText("Changing a password, role or active status signs that person out everywhere.")).toBeInTheDocument();
  });

  it("add_user_posts", async () => {
    let body: unknown;
    server.use(
      http.post(backend("users"), async ({ request }) => {
        body = await request.json();
        users = [...users, user("u3", "Meena", "member")];
        return HttpResponse.json(users[2], { status: 201 });
      }),
    );
    const u = userEvent.setup();
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Ravi" });
    await u.type(screen.getByLabelText("Name"), "Meena");
    await u.type(screen.getByLabelText("Email"), "meena@company.in");
    await u.type(screen.getByLabelText("Temporary password"), "Temp-pass-123");
    await u.click(screen.getByRole("button", { name: "Add user" }));
    await waitFor(() => expect(body).toEqual({ name: "Meena", email: "meena@company.in", role: "member", password: "Temp-pass-123" }));
    expect(await screen.findByRole("cell", { name: "Meena" })).toBeInTheDocument();
  });

  it("add_user_short_password_blocked_client_side", async () => {
    let called = false;
    server.use(http.post(backend("users"), () => ((called = true), HttpResponse.json({}, { status: 201 }))));
    const u = userEvent.setup();
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Ravi" });
    await u.type(screen.getByLabelText("Name"), "Meena");
    await u.type(screen.getByLabelText("Email"), "meena@company.in");
    await u.type(screen.getByLabelText("Temporary password"), "short");
    await u.click(screen.getByRole("button", { name: "Add user" }));
    expect(screen.getByLabelText("Temporary password")).toBeInvalid();
    expect(called).toBe(false);
  });

  it("deactivate_patches_is_active_false", async () => {
    let body: unknown;
    server.use(
      http.patch(backend("users/u2"), async ({ request }) => {
        body = await request.json();
        users = [admin, user("u2", "Ravi", "member", false)];
        return HttpResponse.json(users[1]);
      }),
    );
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Ravi" });
    await userEvent.setup().click(within(row("Ravi")).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(body).toEqual({ is_active: false }));
    expect(await within(row("Ravi")).findByRole("button", { name: "Reactivate" })).toBeInTheDocument();
  });

  it("make admin patches role", async () => {
    let body: unknown;
    server.use(http.patch(backend("users/u2"), async ({ request }) => ((body = await request.json()), HttpResponse.json(users[1]))));
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Ravi" });
    await userEvent.setup().click(within(row("Ravi")).getByRole("button", { name: "Make admin" }));
    await waitFor(() => expect(body).toEqual({ role: "admin" }));
  });

  it("reset password patches the new password", async () => {
    let body: unknown;
    server.use(http.patch(backend("users/u2"), async ({ request }) => ((body = await request.json()), HttpResponse.json(users[1]))));
    const u = userEvent.setup();
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Ravi" });
    await u.click(within(row("Ravi")).getByRole("button", { name: "Reset password" }));
    await u.type(within(row("Ravi")).getByLabelText("New password for Ravi"), "Brand-new-pass-1");
    await u.click(within(row("Ravi")).getByRole("button", { name: "Save password" }));
    await waitFor(() => expect(body).toEqual({ password: "Brand-new-pass-1" }));
  });

  it("own_row_actions_disabled", async () => {
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Asha" });
    const mine = row("Asha");
    expect(within(mine).getByRole("button", { name: "Deactivate" })).toBeDisabled();
    expect(within(mine).getByRole("button", { name: "Make member" })).toBeDisabled();
    expect(within(mine).getByRole("button", { name: "Deactivate" })).toHaveAttribute("title", "You can't change your own access.");
  });

  it("duplicate_email_shows_message", async () => {
    server.use(http.post(backend("users"), () => HttpResponse.json({ detail: "email already in use" }, { status: 409 })));
    const u = userEvent.setup();
    renderWithSWR(<UsersAdmin />);
    await screen.findByRole("cell", { name: "Ravi" });
    await u.type(screen.getByLabelText("Name"), "Ravi Two");
    await u.type(screen.getByLabelText("Email"), "ravi@company.in");
    await u.type(screen.getByLabelText("Temporary password"), "Temp-pass-123");
    await u.click(screen.getByRole("button", { name: "Add user" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("A user with this email already exists.");
  });
});
