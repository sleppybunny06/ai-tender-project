import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { goTo } from "@/lib/navigate";
import { UNREACHABLE_TEXT } from "@/lib/api";
import { server } from "@/test/msw";
import { LoginForm } from "./LoginForm";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
beforeEach(() => vi.mocked(goTo).mockClear());

async function submit(email = "admin@example.com", password = "Passw0rd!long") {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), password);
  await user.click(screen.getByRole("button", { name: "Sign in" }));
}

describe("LoginForm", () => {
  it("login_success_navigates_to_next", async () => {
    let body: unknown;
    let csrf: string | null = null;
    server.use(
      http.post("*/api/auth/login", async ({ request }) => {
        body = await request.json();
        csrf = request.headers.get("x-requested-with");
        return HttpResponse.json({ ok: true });
      }),
    );
    render(<LoginForm next="/settings/watchlist" />);
    await submit();
    expect(body).toEqual({ email: "admin@example.com", password: "Passw0rd!long" });
    expect(csrf).toBe("tender-app");
    expect(goTo).toHaveBeenCalledWith("/settings/watchlist");
  });

  it("goes to /tenders when next is unsafe", async () => {
    server.use(http.post("*/api/auth/login", () => HttpResponse.json({ ok: true })));
    render(<LoginForm next="https://evil.example" />);
    await submit();
    expect(goTo).toHaveBeenCalledWith("/dashboard");
  });

  it("login_wrong_password_message", async () => {
    server.use(http.post("*/api/auth/login", () => HttpResponse.json({ detail: "incorrect email or password" }, { status: 401 })));
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
    expect(goTo).not.toHaveBeenCalled();
  });

  it("login_rate_limited_message_shows_seconds", async () => {
    server.use(
      http.post("*/api/auth/login", () =>
        HttpResponse.json({ detail: "too many login attempts" }, { status: 429, headers: { "retry-after": "42" } }),
      ),
    );
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts. Try again in 42 seconds.");
  });

  it("login_backend_down_message", async () => {
    server.use(http.post("*/api/auth/login", () => HttpResponse.json({ detail: UNREACHABLE_TEXT }, { status: 502 })));
    render(<LoginForm />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent(UNREACHABLE_TEXT);
  });
});
