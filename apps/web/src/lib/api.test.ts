import { http, HttpResponse } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { server } from "@/test/msw";
import { backend } from "@/test/render";
import { ApiError, apiGet, apiSend, safeNext } from "./api";
import { goTo } from "./navigate";

vi.mock("./navigate", () => ({ goTo: vi.fn() }));

beforeEach(() => vi.mocked(goTo).mockClear());

describe("apiGet", () => {
  it("returns JSON", async () => {
    server.use(http.get(backend("tenders"), () => HttpResponse.json({ total: 3 })));
    expect(await apiGet("tenders")).toEqual({ total: 3 });
  });

  it("api_get_redirects_to_login_on_401", async () => {
    server.use(http.get(backend("auth/me"), () => HttpResponse.json({ detail: "session expired" }, { status: 401 })));
    await expect(apiGet("auth/me")).rejects.toBeInstanceOf(ApiError);
    expect(goTo).toHaveBeenCalledWith("/login?next=%2F");
  });

  it("throws ApiError with the backend detail", async () => {
    server.use(http.get(backend("x"), () => HttpResponse.json({ detail: "The server is waking up" }, { status: 502 })));
    const err = (await apiGet("x").catch((e) => e)) as ApiError;
    expect(err.status).toBe(502);
    expect(err.detail).toBe("The server is waking up");
    expect(goTo).not.toHaveBeenCalled();
  });
});

describe("apiSend", () => {
  it("api_send_sets_csrf_header_and_json", async () => {
    let seen: { method: string; csrf: string | null; type: string | null; body: unknown } | null = null;
    server.use(
      http.post(backend("watchlist"), async ({ request }) => {
        seen = {
          method: request.method,
          csrf: request.headers.get("x-requested-with"),
          type: request.headers.get("content-type"),
          body: await request.json(),
        };
        return HttpResponse.json({ id: "1" }, { status: 201 });
      }),
    );
    expect(await apiSend("POST", "watchlist", { kind: "keyword", value: "erp" })).toEqual({ id: "1" });
    expect(seen).toEqual({ method: "POST", csrf: "tender-app", type: "application/json", body: { kind: "keyword", value: "erp" } });
  });

  it("resolves undefined on 204", async () => {
    server.use(http.delete(backend("watchlist/1"), () => new HttpResponse(null, { status: 204 })));
    expect(await apiSend("DELETE", "watchlist/1")).toBeUndefined();
  });

  it("api_error_joins_422_details", async () => {
    server.use(
      http.post(backend("users"), () =>
        HttpResponse.json(
          { detail: [{ loc: ["body", "password"], msg: "String should have at least 10 characters" }, { loc: ["body", "email"], msg: "value is not a valid email address" }] },
          { status: 422 },
        ),
      ),
    );
    const err = (await apiSend("POST", "users", {}).catch((e) => e)) as ApiError;
    expect(err.detail).toBe("password: String should have at least 10 characters; email: value is not a valid email address");
  });

  it("api_error_maps_422_fields_by_path", async () => {
    let csrf: string | null = null;
    server.use(
      http.put(backend("company/profile"), ({ request }) => {
        csrf = request.headers.get("x-requested-with");
        return HttpResponse.json(
          {
            detail: [
              { loc: ["body", "pan"], msg: "Value error, PAN format is not valid" },
              { loc: ["body", "turnover", 0, "year"], msg: "Value error, year must be a financial year like 2024-25" },
              { loc: ["query"], msg: "odd" },
            ],
          },
          { status: 422 },
        );
      }),
    );
    const err = (await apiSend("PUT", "company/profile", {}).catch((e) => e)) as ApiError;
    expect(csrf).toBe("tender-app");
    expect(err.fields).toEqual({
      pan: "PAN format is not valid",
      "turnover.0.year": "year must be a financial year like 2024-25",
      query: "odd",
    });
    expect(err.detail).toBe("pan: PAN format is not valid; turnover.0.year: year must be a financial year like 2024-25; query: odd");
  });

  it("has no field errors for plain failures", async () => {
    server.use(http.post(backend("y"), () => HttpResponse.json({ detail: "nope" }, { status: 400 })));
    const err = (await apiSend("POST", "y").catch((e) => e)) as ApiError;
    expect(err.fields).toEqual({});
  });

  it("reads Retry-After", async () => {
    server.use(http.post(backend("x"), () => HttpResponse.json({ detail: "slow down" }, { status: 429, headers: { "retry-after": "42" } })));
    const err = (await apiSend("POST", "x").catch((e) => e)) as ApiError;
    expect(err.retryAfter).toBe(42);
  });
});

describe("safeNext", () => {
  it("allows only same-site paths", () => {
    expect(safeNext("/tenders?q=1")).toBe("/tenders?q=1");
    expect(safeNext("//evil.com")).toBe("/dashboard");
    expect(safeNext("https://evil.com")).toBe("/dashboard");
    expect(safeNext(undefined)).toBe("/dashboard");
    expect(safeNext("/login")).toBe("/dashboard");
  });

  it("rejects backslash and control-character tricks browsers turn into another host", () => {
    expect(safeNext("/\\evil.com")).toBe("/dashboard");
    expect(safeNext("/\t/evil.com")).toBe("/dashboard");
    expect(safeNext("/\\/evil.com")).toBe("/dashboard");
    expect(safeNext("/tenders/abc?status=new")).toBe("/tenders/abc?status=new");
  });
});
