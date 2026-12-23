import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { goTo } from "@/lib/navigate";
import { server } from "@/test/msw";
import { backend, renderWithSWR } from "@/test/render";
import { Nav } from "./Nav";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
vi.mock("next/navigation", () => ({ usePathname: () => "/tenders" }));
beforeEach(() => vi.mocked(goTo).mockClear());

const me = (role: "admin" | "member") =>
  http.get(backend("auth/me"), () =>
    HttpResponse.json({ id: "u1", email: "a@x.in", name: "Asha", role, is_active: true, created_at: "2026-11-24T00:00:00Z" }),
  );

describe("Nav", () => {
  it("nav_hides_users_for_member", async () => {
    server.use(me("member"));
    renderWithSWR(<Nav />);
    expect(await screen.findByText("Asha")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Tenders" })).toHaveAttribute("href", "/tenders");
    expect(screen.getByRole("link", { name: "Watch list" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "AI usage" })).not.toBeInTheDocument();
  });

  it("nav_shows_company_links", async () => {
    server.use(me("member"));
    renderWithSWR(<Nav />);
    await screen.findByText("Asha");
    expect(screen.getByRole("link", { name: "Company documents" })).toHaveAttribute("href", "/library");
    expect(screen.getByRole("link", { name: "Company profile" })).toHaveAttribute("href", "/company");
  });

  it("nav_shows_users_for_admin", async () => {
    server.use(me("admin"));
    renderWithSWR(<Nav />);
    expect(await screen.findByRole("link", { name: "Users" })).toHaveAttribute("href", "/settings/users");
    expect(screen.getByRole("link", { name: "AI usage" })).toHaveAttribute("href", "/settings/ai-usage");
  });

  it("sign_out_posts_logout_and_goes_to_login", async () => {
    let csrf: string | null = null;
    server.use(
      me("member"),
      http.post("*/api/auth/logout", ({ request }) => {
        csrf = request.headers.get("x-requested-with");
        return HttpResponse.json({ ok: true });
      }),
    );
    renderWithSWR(<Nav />);
    await userEvent.setup().click(await screen.findByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(goTo).toHaveBeenCalledWith("/login"));
    expect(csrf).toBe("tender-app");
  });
});
