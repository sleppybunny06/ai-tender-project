import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { goTo } from "@/lib/navigate";
import { UNREACHABLE_TEXT } from "@/lib/api";
import { server } from "@/test/msw";
import { GoogleSignIn } from "./GoogleSignIn";

vi.mock("@/lib/navigate", () => ({ goTo: vi.fn() }));
beforeEach(() => vi.mocked(goTo).mockClear());

const click = () => userEvent.setup().click(screen.getByRole("button", { name: "Sign in with Google" }));

describe("GoogleSignIn", () => {
  it("goes to safeNext(next) after sign-in", async () => {
    let body: unknown;
    let csrf: string | null = null;
    server.use(
      http.post("*/api/auth/google", async ({ request }) => {
        body = await request.json();
        csrf = request.headers.get("x-requested-with");
        return HttpResponse.json({ ok: true });
      }),
    );
    render(<GoogleSignIn next="/tenders" signIn={async () => "tok"} />);
    await click();
    await vi.waitFor(() => expect(goTo).toHaveBeenCalledWith("/tenders"));
    expect(body).toEqual({ id_token: "tok" });
    expect(csrf).toBe("tender-app");
  });

  it("ignores an off-site next", async () => {
    server.use(http.post("*/api/auth/google", () => HttpResponse.json({ ok: true })));
    render(<GoogleSignIn next="https://evil.example" signIn={async () => "tok"} />);
    await click();
    await vi.waitFor(() => expect(goTo).toHaveBeenCalledWith("/dashboard"));
  });

  it("shows not invited on 403", async () => {
    server.use(http.post("*/api/auth/google", () => HttpResponse.json({ detail: "not_invited" }, { status: 403 })));
    render(<GoogleSignIn signIn={async () => "tok"} />);
    await click();
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "This Google account isn't set up for Tender Desk. Ask your admin to add your email under Users.",
    );
    expect(goTo).not.toHaveBeenCalled();
  });

  it("says too many attempts on 429", async () => {
    server.use(http.post("*/api/auth/google", () => HttpResponse.json({ detail: "too many" }, { status: 429 })));
    render(<GoogleSignIn signIn={async () => "tok"} />);
    await click();
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many sign-in attempts. Try again in a minute.");
  });

  it("popup closed", async () => {
    let called = false;
    server.use(
      http.post("*/api/auth/google", () => {
        called = true;
        return HttpResponse.json({ ok: true });
      }),
    );
    render(<GoogleSignIn signIn={async () => Promise.reject(new Error("cancelled"))} />);
    await click();
    expect(await screen.findByRole("alert")).toHaveTextContent("Google sign-in was cancelled.");
    expect(called).toBe(false);
  });

  it("server asleep", async () => {
    server.use(http.post("*/api/auth/google", () => HttpResponse.json({ detail: "x" }, { status: 502 })));
    render(<GoogleSignIn signIn={async () => "tok"} />);
    await click();
    expect(await screen.findByRole("alert")).toHaveTextContent(UNREACHABLE_TEXT);
  });
});
