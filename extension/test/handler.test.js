import assert from "node:assert/strict";
import { beforeEach, describe, it } from "node:test";
import { createClient } from "../src/api.js";
import { DEFAULT_PORTAL_DOMAINS, RETRY_DELAY_MS } from "../src/config.js";
import { FILE_ACCESS_HELP } from "../src/files.js";
import { INTERRUPTED, NO_ACTIVE_TENDER, handleDownload, recoverInterrupted, retryEntry } from "../src/handler.js";

const BASE = "https://api.example.com";
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const ACTIVE = { tender_id: "t1", title: "Boundary wall, Ranchi", expected_documents: ["Tendernotice_1.pdf"], expires_at: "2099-01-01T00:00:00Z" };

/** A fake backend: answers GET /active-tender and POST /active-tender/files, and records uploads. */
function fakeServer() {
  const server = {
    active: ACTIVE,
    uploads: [],
    failures: [], // queued Errors/Responses returned before the normal answer, one per request
    async fetch(url, init = {}) {
      const failure = server.failures.shift();
      if (failure instanceof Error) throw failure;
      if (failure) return failure;
      const path = url.slice(BASE.length);
      if (path === "/active-tender" && (init.method ?? "GET") === "GET") return json(server.active);
      if (path === "/active-tender/files") {
        const file = init.body.get("file");
        server.uploads.push({ tenderId: init.body.get("tender_id"), name: file.name, text: await file.text() });
        if (file.name.endsWith(".exe")) return json({ attached: [], rejected: [{ filename: file.name, status: 415, message: `${file.name}: file type not allowed` }], skipped: [] });
        return json({ attached: [{ filename: file.name }], rejected: [], skipped: [] });
      }
      throw new Error(`unexpected ${init.method ?? "GET"} ${url}`);
    },
  };
  return server;
}

function memoryLog() {
  const entries = [];
  return {
    entries,
    async add(entry) {
      entries.unshift({ ...entry });
    },
    async update(id, patch) {
      const e = entries.find((x) => x.id === id);
      Object.assign(e, patch);
    },
  };
}

let server, log, sleeps, reads, deps;
const session = { baseUrl: BASE, email: "a@b.in", accessToken: "A1", refreshToken: "R1" };
const storageWith = (s) => ({
  getSession: async () => s,
  setSession: async () => {},
  clearSession: async () => {},
});

beforeEach(() => {
  server = fakeServer();
  log = memoryLog();
  sleeps = [];
  reads = [];
  deps = {
    client: createClient({ storage: storageWith(session), fetchFn: (u, i) => server.fetch(u, i) }),
    readFile: async (path) => {
      reads.push(path);
      return new Blob([`bytes of ${path}`]);
    },
    getDomains: async () => DEFAULT_PORTAL_DOMAINS,
    log,
    sleep: async (ms) => {
      sleeps.push(ms);
    },
    now: () => 1_000,
  };
});

const download = (overrides = {}) => ({
  id: 7,
  state: "complete",
  url: "https://jharkhandtenders.gov.in/nicgep/app?component=download",
  finalUrl: "https://jharkhandtenders.gov.in/nicgep/app?component=download",
  referrer: "https://jharkhandtenders.gov.in/nicgep/app",
  filename: "C:\\Users\\me\\Downloads\\Tendernotice_1 (1).pdf",
  ...overrides,
});

describe("handleDownload", () => {
  it("ignores a non-portal download", async () => {
    const out = await handleDownload(download({ url: "https://mail.example.com/a.pdf", finalUrl: "https://mail.example.com/a.pdf", referrer: "https://mail.example.com/" }), deps);
    assert.equal(out, null);
    assert.equal(log.entries.length, 0);
    assert.equal(server.uploads.length, 0);
  });

  it("ignores an incomplete download", async () => {
    assert.equal(await handleDownload(download({ state: "in_progress" }), deps), null);
    assert.equal(await handleDownload(download({ state: "interrupted" }), deps), null);
    assert.equal(log.entries.length, 0);
  });

  it("sends a browser copy under the portal's listed name", async () => {
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "sent");
    assert.equal(out.tenderTitle, "Boundary wall, Ranchi");
    assert.deepEqual(server.uploads, [{ tenderId: "t1", name: "Tendernotice_1.pdf", text: "bytes of C:\\Users\\me\\Downloads\\Tendernotice_1 (1).pdf" }]);
    assert.equal(log.entries[0].status, "sent");
    assert.equal(log.entries[0].filename, "Tendernotice_1.pdf");
  });

  it("keeps the saved name when the tender lists no matching document", async () => {
    server.active = { ...ACTIVE, expected_documents: [] };
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "sent");
    assert.equal(server.uploads[0].name, "Tendernotice_1 (1).pdf");
  });

  it("skips, without reading the file, when no tender is active", async () => {
    server.active = null;
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "skipped");
    assert.equal(out.message, NO_ACTIVE_TENDER);
    assert.equal(reads.length, 0);
    assert.equal(server.uploads.length, 0);
  });

  it("fails when not signed in", async () => {
    deps.client = createClient({ storage: storageWith(null), fetchFn: (u, i) => server.fetch(u, i) });
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "failed");
    assert.equal(out.message, "Not signed in to Send to Tender App.");
  });

  it("shows the file access help when the file cannot be read", async () => {
    deps.readFile = async () => {
      throw new Error(FILE_ACCESS_HELP);
    };
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "failed");
    assert.equal(out.message, FILE_ACCESS_HELP);
    assert.equal(server.uploads.length, 0);
  });

  it("retries once when the server is unreachable", async () => {
    server.failures.push(new TypeError("Failed to fetch"));
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "sent");
    assert.deepEqual(sleeps, [RETRY_DELAY_MS]);
    assert.equal(RETRY_DELAY_MS, 5000);
  });

  it("retries once when the upload hits a 503", async () => {
    // first GET /active-tender succeeds, then the upload gets a 503, then the retried upload works
    const realFetch = server.fetch;
    let calls = 0;
    server.fetch = async (url, init) => {
      calls += 1;
      if (calls === 2) return json({ detail: "waking up" }, 503);
      return realFetch(url, init);
    };
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "sent");
    assert.deepEqual(sleeps, [RETRY_DELAY_MS]);
  });

  it("fails after a second unreachable attempt", async () => {
    server.failures.push(new TypeError("Failed to fetch"), new TypeError("Failed to fetch"));
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "failed");
    assert.equal(out.message, "The server is waking up or unreachable.");
    assert.equal(sleeps.length, 1);
  });

  it("shows the server's message for a rejected file", async () => {
    const out = await handleDownload(download({ filename: "C:\\D\\setup.exe" }), deps);
    assert.equal(out.status, "failed");
    assert.equal(out.message, "setup.exe: file type not allowed");
  });

  it("does not retry a 409", async () => {
    server.failures.push(json(ACTIVE), json({ detail: "The tender collecting documents has changed. Nothing was saved." }, 409));
    const out = await handleDownload(download(), deps);
    assert.equal(out.status, "failed");
    assert.equal(out.message, "The tender collecting documents has changed. Nothing was saved.");
    assert.equal(sleeps.length, 0);
  });
});

describe("retryEntry", () => {
  it("resends a skipped entry once a tender is active, updating the same entry", async () => {
    server.active = null;
    const first = await handleDownload(download(), deps);
    assert.equal(first.status, "skipped");
    server.active = ACTIVE;
    deps.now = () => 2_000;
    const again = await retryEntry(first, deps);
    assert.equal(again.id, first.id);
    assert.equal(again.status, "sent");
    assert.equal(log.entries.length, 1);
    assert.equal(log.entries[0].status, "sent");
    assert.equal(log.entries[0].at, 2_000);
  });

  it("never sends a file meant for one tender to another tender", async () => {
    deps.readFile = async () => {
      throw new Error(FILE_ACCESS_HELP);
    };
    const first = await handleDownload(download(), deps);
    assert.equal(first.status, "failed");
    assert.equal(first.tenderId, "t1");
    server.active = { ...ACTIVE, tender_id: "t2", title: "Road repair" };
    deps.readFile = async () => new Blob(["x"]);
    const again = await retryEntry(first, deps);
    assert.equal(server.uploads.length, 0);
    assert.equal(again.status, "failed");
    assert.equal(again.tenderId, "t1");
    assert.equal(again.tenderTitle, "Boundary wall, Ranchi");
    assert.equal(again.message, 'This file was for "Boundary wall, Ranchi". Click Get documents on that tender, then retry.');
  });

  it("resends a failed entry to its own tender once that tender is active again", async () => {
    deps.readFile = async () => {
      throw new Error(FILE_ACCESS_HELP);
    };
    const first = await handleDownload(download(), deps);
    deps.readFile = async () => new Blob(["x"]);
    const again = await retryEntry(first, deps);
    assert.equal(again.status, "sent");
    assert.deepEqual(server.uploads.map((u) => u.tenderId), ["t1"]);
  });
});

describe("recoverInterrupted", () => {
  const entry = (id, status, at) => ({ id, status, at, message: null });

  it("marks sends that never finished as failed, so they can be retried", () => {
    const now = 10 * 60_000;
    const out = recoverInterrupted(
      [entry("old", "sending", now - 3 * 60_000), entry("fresh", "sending", now - 30_000), entry("done", "sent", 0)],
      now,
    );
    assert.deepEqual(out.map((e) => [e.id, e.status]), [["old", "failed"], ["fresh", "sending"], ["done", "sent"]]);
    assert.equal(out[0].message, INTERRUPTED);
  });

  it("returns null when nothing changed", () => {
    assert.equal(recoverInterrupted([entry("done", "sent", 0)], 10 * 60_000), null);
  });
});
