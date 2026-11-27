import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ApiError, createClient } from "../src/api.js";

function memoryStorage(initial = null) {
  let session = initial;
  return {
    async getSession() {
      return session;
    },
    async setSession(s) {
      session = s;
    },
    async clearSession() {
      session = null;
    },
    peek: () => session,
  };
}

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const signedIn = () => memoryStorage({ baseUrl: "https://api.example.com", email: "a@b.in", accessToken: "A1", refreshToken: "R1" });

/** A fetch fake that answers from a list of handlers, in order, and records every call. */
function scriptedFetch(...responses) {
  const calls = [];
  const fetchFn = async (url, init = {}) => {
    calls.push({ url, init });
    const next = responses.shift();
    if (!next) throw new Error(`unexpected fetch ${url}`);
    return typeof next === "function" ? next(url, init) : next;
  };
  return { fetchFn, calls };
}

describe("login", () => {
  it("posts credentials and saves the session, without a trailing slash on the address", async () => {
    const storage = memoryStorage();
    const { fetchFn, calls } = scriptedFetch(json({ access_token: "A1", refresh_token: "R1", token_type: "bearer" }));
    await createClient({ storage, fetchFn }).login("https://api.example.com/", "a@b.in", "pw");
    assert.equal(calls[0].url, "https://api.example.com/auth/login");
    assert.equal(calls[0].init.method, "POST");
    assert.deepEqual(JSON.parse(calls[0].init.body), { email: "a@b.in", password: "pw" });
    assert.deepEqual(storage.peek(), { baseUrl: "https://api.example.com", email: "a@b.in", accessToken: "A1", refreshToken: "R1" });
  });

  it("throws the server's message on a bad password", async () => {
    const { fetchFn } = scriptedFetch(json({ detail: "incorrect email or password" }, 401));
    await assert.rejects(createClient({ storage: memoryStorage(), fetchFn }).login("https://api.example.com", "a@b.in", "x"), {
      status: 401,
      message: "incorrect email or password",
    });
  });
});

describe("authed calls", () => {
  it("send the bearer token", async () => {
    const { fetchFn, calls } = scriptedFetch(json(null));
    const active = await createClient({ storage: signedIn(), fetchFn }).getActiveTender();
    assert.equal(active, null);
    assert.equal(calls[0].url, "https://api.example.com/active-tender");
    assert.equal(new Headers(calls[0].init.headers).get("authorization"), "Bearer A1");
  });

  it("refresh once on 401 and retry", async () => {
    const storage = signedIn();
    const { fetchFn, calls } = scriptedFetch(
      json({ detail: "invalid token" }, 401),
      json({ access_token: "A2", refresh_token: "R2", token_type: "bearer" }),
      json({ tender_id: "t1", title: "T" }),
    );
    const active = await createClient({ storage, fetchFn }).getActiveTender();
    assert.equal(active.tender_id, "t1");
    assert.equal(calls.length, 3);
    assert.equal(calls[1].url, "https://api.example.com/auth/refresh");
    assert.deepEqual(JSON.parse(calls[1].init.body), { refresh_token: "R1" });
    assert.equal(new Headers(calls[2].init.headers).get("authorization"), "Bearer A2");
    assert.equal(storage.peek().accessToken, "A2");
    assert.equal(storage.peek().refreshToken, "R2");
  });

  it("clear the session when the refresh fails", async () => {
    const storage = signedIn();
    const { fetchFn } = scriptedFetch(json({ detail: "invalid token" }, 401), json({ detail: "invalid refresh token" }, 401));
    await assert.rejects(createClient({ storage, fetchFn }).getActiveTender(), {
      status: 401,
      message: "Signed out. Sign in again from the extension.",
    });
    assert.equal(storage.peek(), null);
  });

  it("report an unreachable server as status 0", async () => {
    const fetchFn = async () => {
      throw new TypeError("Failed to fetch");
    };
    await assert.rejects(createClient({ storage: signedIn(), fetchFn }).getActiveTender(), (err) => {
      assert.ok(err instanceof ApiError);
      assert.equal(err.status, 0);
      assert.equal(err.message, "The server is waking up or unreachable.");
      return true;
    });
  });

  it("throw the server's detail on other errors", async () => {
    const { fetchFn } = scriptedFetch(json({ detail: "The tender collecting documents has changed. Nothing was saved." }, 409));
    await assert.rejects(createClient({ storage: signedIn(), fetchFn }).uploadToActive("t1", "NIT.pdf", new Blob(["x"])), {
      status: 409,
      message: "The tender collecting documents has changed. Nothing was saved.",
    });
  });

  it("fall back to a generic message when the body has no detail", async () => {
    const { fetchFn } = scriptedFetch(new Response("<html>bad gateway</html>", { status: 502 }));
    await assert.rejects(createClient({ storage: signedIn(), fetchFn }).getActiveTender(), { status: 502, message: "Request failed (502)" });
  });

  it("fail fast when not signed in", async () => {
    const { fetchFn, calls } = scriptedFetch();
    await assert.rejects(createClient({ storage: memoryStorage(), fetchFn }).getActiveTender(), {
      status: 401,
      message: "Not signed in to Send to Tender App.",
    });
    assert.equal(calls.length, 0);
  });
});

describe("uploadToActive", () => {
  it("sends the file and the tender id as multipart form data", async () => {
    const { fetchFn, calls } = scriptedFetch(json({ attached: [{ filename: "NIT.pdf" }], rejected: [], skipped: [] }));
    const out = await createClient({ storage: signedIn(), fetchFn }).uploadToActive("t1", "NIT.pdf", new Blob(["%PDF"]));
    assert.equal(out.attached[0].filename, "NIT.pdf");
    assert.equal(calls[0].url, "https://api.example.com/active-tender/files");
    assert.equal(calls[0].init.method, "POST");
    const form = calls[0].init.body;
    assert.ok(form instanceof FormData);
    assert.equal(form.get("tender_id"), "t1");
    assert.equal(form.get("file").name, "NIT.pdf");
    assert.equal(await form.get("file").text(), "%PDF");
  });
});

describe("other calls", () => {
  it("clearActiveTender sends DELETE and tenderFiles reads the tender's files", async () => {
    const { fetchFn, calls } = scriptedFetch(new Response(null, { status: 204 }), json({ files: [], expected: [], unexpected: [] }));
    const client = createClient({ storage: signedIn(), fetchFn });
    await client.clearActiveTender();
    const files = await client.tenderFiles("t 1");
    assert.equal(calls[0].init.method, "DELETE");
    assert.equal(calls[0].url, "https://api.example.com/active-tender");
    assert.equal(calls[1].url, "https://api.example.com/tenders/t%201/files");
    assert.deepEqual(files.expected, []);
  });

  it("signOut clears the session", async () => {
    const storage = signedIn();
    await createClient({ storage, fetchFn: async () => json({}) }).signOut();
    assert.equal(storage.peek(), null);
  });
});

describe("timeouts", () => {
  it("turn a request that hangs (a sleeping server) into ApiError 0", { timeout: 2000 }, async () => {
    const fetchFn = (url, init) =>
      new Promise((_resolve, reject) => init.signal?.addEventListener("abort", () => reject(new DOMException("timed out", "TimeoutError"))));
    await assert.rejects(createClient({ storage: signedIn(), fetchFn, timeoutMs: 20 }).getActiveTender(), {
      status: 0,
      message: "The server is waking up or unreachable.",
    });
  });
});
