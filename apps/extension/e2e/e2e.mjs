// End-to-end check: the real extension in Playwright's Chromium, a running backend, and a fake
// portal on localhost. Not run in CI (it needs Postgres, the backend and a browser).
//
// 1. Start the backend with FILE_STORE=local and
//      CORS_ORIGINS='["chrome-extension://bmlbapohahioobdobbmaeaokffhnkfgo"]'
//    and create an admin with `python -m app.cli create-admin`.
// 2. Set E2E_BACKEND_URL (default http://127.0.0.1:8000), E2E_EMAIL, E2E_PASSWORD, and
//    E2E_RUNNER_TOKEN (the backend's RUNNER_TOKEN, used to create a test tender with expected
//    documents). If `playwright` is not installed here, set PLAYWRIGHT_MODULE to a folder whose
//    node_modules has it.
// 3. node apps/extension/e2e/e2e.mjs        → prints each check, then "E2E PASS".

import fs from "node:fs";
import http from "node:http";
import { createRequire } from "node:module";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const require = createRequire(process.env.PLAYWRIGHT_MODULE ?? import.meta.url);
const { chromium } = require("playwright");

const EXT_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const EXT_ID = "bmlbapohahioobdobbmaeaokffhnkfgo";
const BACKEND = (process.env.E2E_BACKEND_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
const { E2E_EMAIL: EMAIL, E2E_PASSWORD: PASSWORD, E2E_RUNNER_TOKEN: RUNNER_TOKEN } = process.env;
if (!EMAIL || !PASSWORD || !RUNNER_TOKEN) throw new Error("set E2E_EMAIL, E2E_PASSWORD and E2E_RUNNER_TOKEN");

let failures = 0;
function check(name, ok, detail = "") {
  console.log(`${ok ? "ok  " : "FAIL"} ${name}${detail ? ` (${detail})` : ""}`);
  if (!ok) failures += 1;
}

async function api(method, pathname, { token, body, headers = {} } = {}) {
  const res = await fetch(`${BACKEND}${pathname}`, {
    method,
    headers: { ...headers, ...(token ? { authorization: `Bearer ${token}` } : {}), ...(body ? { "content-type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  if (!res.ok) throw new Error(`${method} ${pathname} → ${res.status} ${text}`);
  return text ? JSON.parse(text) : null;
}

async function waitFor(what, fn, timeoutMs = 20_000) {
  const end = Date.now() + timeoutMs;
  for (;;) {
    const value = await fn();
    if (value) return value;
    if (Date.now() > end) return null;
    await new Promise((r) => setTimeout(r, 500));
  }
}

function serve(port, files) {
  const server = http.createServer((req, res) => {
    const name = decodeURIComponent(req.url.slice(1));
    if (files[name]) {
      res.writeHead(200, { "content-type": "application/pdf", "content-disposition": `attachment; filename="${name}"` });
      res.end(files[name]);
      return;
    }
    res.writeHead(200, { "content-type": "text/html" });
    res.end(Object.keys(files).map((f) => `<a id="${f.replace(/\W/g, "_")}" href="/${encodeURIComponent(f)}">${f}</a>`).join("<br>"));
  });
  return new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve(server)));
}

// ---- backend setup -----------------------------------------------------------------------------

const { access_token: token } = await api("POST", "/auth/login", { body: { email: EMAIL, password: PASSWORD } });
await api("DELETE", "/active-tender", { token }); // start clean, even if an earlier run stopped halfway
const ref = `E2E_${Date.now()}`;
await api("POST", "/ingest/tenders", {
  headers: { "X-Runner-Token": RUNNER_TOKEN },
  body: { source: "jharkhand", records: [{ portal: "jharkhand", portal_ref: ref, title: `E2E tender ${ref}`, expected_documents: ["NIT_E2E.pdf", "BOQ_E2E.pdf"] }] },
});
const tender = (await api("GET", `/tenders?q=${ref}`, { token })).items[0];
await api("PATCH", `/tenders/${tender.id}/status`, { token, body: { status: "shortlisted" } });
console.log(`tender ${tender.id} (${ref}) shortlisted`);

const portal = await serve(18765, { "NIT_E2E.pdf": "%PDF-1.4 NIT e2e", "BOQ_E2E.pdf": "%PDF-1.4 BOQ e2e" });
const elsewhere = await serve(18766, { "PERSONAL.pdf": "%PDF-1.4 personal" });

// ---- browser -----------------------------------------------------------------------------------

const downloads = fs.mkdtempSync(path.join(os.tmpdir(), "e2e-downloads-"));
// The profile's own download folder, so Chrome behaves as it does for a user (real names, and a
// " (1)" copy when a name is taken) without touching anyone's Downloads folder.
const profile = fs.mkdtempSync(path.join(os.tmpdir(), "e2e-profile-"));
fs.mkdirSync(path.join(profile, "Default"), { recursive: true });
fs.writeFileSync(
  path.join(profile, "Default", "Preferences"),
  JSON.stringify({ download: { default_directory: downloads, prompt_for_download: false, directory_upgrade: true } }),
);
const context = await chromium.launchPersistentContext(profile, {
  channel: "chromium",
  headless: !process.env.HEADED,
  acceptDownloads: true,
  args: [`--disable-extensions-except=${EXT_DIR}`, `--load-extension=${EXT_DIR}`],
});
const worker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
check("extension loads with the fixed ID", worker.url().startsWith(`chrome-extension://${EXT_ID}/`), worker.url());

const page = await context.newPage();
// Hand downloads back to Chrome's normal handling (Playwright otherwise renames them to GUIDs).
const cdp = await context.newCDPSession(page);
await cdp.send("Browser.setDownloadBehavior", { behavior: "default" });

const popup = await context.newPage();
const popupUrl = `chrome-extension://${EXT_ID}/popup/popup.html`;
await popup.goto(popupUrl);
await popup.fill("#server", BACKEND);
await popup.fill("#email", EMAIL);
await popup.fill("#password", PASSWORD);
await popup.click("button[type=submit]");
await popup.getByText("No tender is collecting documents").waitFor({ timeout: 15_000 });
check("signs in from the popup", true);

await popup.click("summary");
await popup.fill("#domain", "http://localhost:18765/");
await popup.getByRole("button", { name: "Add", exact: true }).click();
await popup.getByRole("button", { name: "Remove localhost" }).waitFor({ timeout: 5_000 });
check("adds localhost as a portal site, list stays open", true);

// "Get documents" in the web app does exactly this PUT.
await api("PUT", "/active-tender", { token, body: { tender_id: tender.id } });

const files = () => api("GET", `/tenders/${tender.id}/files`, { token });
const download = async (url, linkId) => {
  await page.goto(url);
  await page.click(`#${linkId}`);
};

await download("http://localhost:18765/", "NIT_E2E_pdf");
await download("http://127.0.0.1:18766/", "PERSONAL_pdf");
const afterFirst = await waitFor("NIT attached", async () => {
  const f = await files();
  return f.files.some((x) => x.filename === "NIT_E2E.pdf") ? f : null;
});
check("portal download is attached to the active tender", Boolean(afterFirst));
check("expected document shows as received", afterFirst?.expected.find((e) => e.name === "NIT_E2E.pdf")?.received === true);
await new Promise((r) => setTimeout(r, 1500)); // give a wrongly-sent personal file time to arrive
check("non-portal download is not sent", !(await files()).files.some((x) => x.filename === "PERSONAL.pdf"));

await popup.reload();
await popup.locator("#log").getByText("NIT_E2E.pdf").waitFor();
const logText = await popup.locator("#log").innerText();
check("popup lists the file as sent", /✓\s*NIT_E2E\.pdf/.test(logText) && logText.includes("Sent →"), logText.replace(/\s+/g, " ").slice(0, 120));
check("popup does not list the personal file", !logText.includes("PERSONAL.pdf"));
check("popup checklist ticks the received document", (await popup.locator(".expected").innerText()).includes("✓ NIT_E2E.pdf"));
check("badge counts one file sent", (await popup.evaluate(() => chrome.action.getBadgeText({}))) === "1");
if (process.env.E2E_SCREENSHOT) {
  await popup.setViewportSize({ width: 360, height: 640 });
  await popup.screenshot({ path: process.env.E2E_SCREENSHOT, fullPage: true });
}

await popup.getByRole("button", { name: "Stop", exact: true }).click();
await popup.getByText("No tender is collecting documents").waitFor();
check("Stop in the popup clears the active tender", (await api("GET", "/active-tender", { token })) === null);

// A download after Stop is listed as not sent, and Retry sends it once a tender is active again.
await download("http://localhost:18765/", "BOQ_E2E_pdf");
await popup.locator("#log li.skipped").getByText("BOQ_E2E.pdf").waitFor({ timeout: 15_000 });
check("download with no active tender is listed as not sent", true);
await api("PUT", "/active-tender", { token, body: { tender_id: tender.id } });
await popup.locator("#log li.skipped").getByRole("button", { name: "Retry" }).click();
const afterRetry = await waitFor("BOQ attached", async () => ((await files()).files.some((x) => x.filename === "BOQ_E2E.pdf") ? true : null));
check("Retry sends it once a tender is active", Boolean(afterRetry));

// Every NIC tender lists the same notice name, so Chrome saves the second tender's copy as
// "NIT_E2E (1).pdf". It should arrive under the name the portal listed.
const refB = `${ref}_B`;
await api("POST", "/ingest/tenders", {
  headers: { "X-Runner-Token": RUNNER_TOKEN },
  body: { source: "jharkhand", records: [{ portal: "jharkhand", portal_ref: refB, title: `E2E tender ${refB}`, expected_documents: ["NIT_E2E.pdf"] }] },
});
const tenderB = (await api("GET", `/tenders?q=${refB}`, { token })).items[0];
await api("PATCH", `/tenders/${tenderB.id}/status`, { token, body: { status: "shortlisted" } });
await api("PUT", "/active-tender", { token, body: { tender_id: tenderB.id } });
const portalB = await serve(18767, { "NIT_E2E.pdf": "%PDF-1.4 NIT for tender B" });
await download("http://localhost:18767/", "NIT_E2E_pdf");
const filesB = await waitFor("B's notice attached", async () => {
  const f = await api("GET", `/tenders/${tenderB.id}/files`, { token });
  return f.files.length > 0 ? f : null;
});
check("Chrome saved the second notice as a (1) copy", fs.readdirSync(downloads).includes("NIT_E2E (1).pdf"), fs.readdirSync(downloads).join(" | "));
check(
  "a (1) copy is sent under the portal's listed name",
  filesB?.files.map((f) => f.filename).join() === "NIT_E2E.pdf" && filesB.expected[0].received === true,
  filesB?.files.map((f) => f.filename).join(),
);
portalB.close();

// A send that died with the worker (Chrome stops idle workers) must come back as retryable.
// Plant a stuck "sending" entry, stop the worker the way Chrome does, then open the popup,
// which wakes a fresh worker.
await api("DELETE", "/active-tender", { token });
await popup.evaluate(async () => {
  const { log = [] } = await chrome.storage.local.get("log");
  const stuck = { id: "stuck-1", downloadId: 99, path: "C:\\x\\Stuck.pdf", filename: "Stuck.pdf", tenderId: null, tenderTitle: null, status: "sending", message: null, at: Date.now() };
  await chrome.storage.local.set({ log: [stuck, ...log] });
});
const devtools = await context.newCDPSession(popup);
await devtools.send("ServiceWorker.enable");
await devtools.send("ServiceWorker.stopAllWorkers");
await popup.reload(); // opening the popup wakes the fresh worker, as it would for a user
const stuckRow = popup.locator("#log li.failed").filter({ hasText: "Stuck.pdf" });
await stuckRow.waitFor({ timeout: 10_000 }).catch(() => {});
check("a send interrupted by a worker restart becomes retryable", (await stuckRow.count()) === 1 && (await stuckRow.innerText()).includes("Interrupted"));

await context.close();
portal.close();
elsewhere.close();

if (failures) {
  console.log(`E2E FAIL (${failures} check(s) failed)`);
  process.exit(1);
}
console.log("E2E PASS");
