// Service worker: watches downloads and sends portal files to the active tender.

import { createClient } from "./api.js";
import { readSavedFile } from "./files.js";
import { handleDownload, retryEntry } from "./handler.js";
import { getDomains, log, sessionStore } from "./store.js";

const MOVED = "Could not read the saved file. It may have been moved or deleted.";
const client = createClient({ storage: sessionStore });

async function readFile(path) {
  try {
    return await readSavedFile(path);
  } catch (err) {
    // With file access on, a failed read means the file is gone, not that Chrome blocked it.
    if (await chrome.extension.isAllowedFileSchemeAccess()) throw new Error(MOVED);
    throw err;
  }
}

const deps = {
  client,
  readFile,
  getDomains,
  log,
  sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  now: () => Date.now(),
};

// A fresh worker start means any send still marked "sending" died with the previous worker
// (Chrome stops idle workers). Make those retryable. This runs before any event is handled.
log.recover(Date.now(), 0);

/** Chrome stops a worker after 30 s without extension events or API calls. A cheap API call
 *  every 20 s keeps it alive while a file is being sent. */
async function keepAlive(work) {
  const timer = setInterval(() => chrome.runtime.getPlatformInfo(), 20_000);
  try {
    return await work();
  } finally {
    clearInterval(timer);
  }
}

/** Green badge while a tender is collecting, showing how many files went to it. */
async function refreshBadge() {
  let active = null;
  try {
    active = await client.getActiveTender();
  } catch {
    active = null;
  }
  if (!active) {
    await chrome.action.setBadgeText({ text: "" });
    return;
  }
  const sent = (await log.list()).filter((e) => e.status === "sent" && e.tenderId === active.tender_id).length;
  await chrome.action.setBadgeBackgroundColor({ color: "#15803d" });
  await chrome.action.setBadgeText({ text: String(sent) });
}

chrome.downloads.onChanged.addListener(async (delta) => {
  if (delta.state?.current !== "complete") return;
  const [item] = await chrome.downloads.search({ id: delta.id });
  if (!item) return;
  const entry = await keepAlive(() => handleDownload(item, deps));
  if (entry) await refreshBadge();
});

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "retry") {
    (async () => {
      const entry = (await log.list()).find((e) => e.id === message.id);
      if (entry) await keepAlive(() => retryEntry(entry, deps));
      await refreshBadge();
      sendResponse({ ok: true });
    })();
    return true; // answer asynchronously
  }
  if (message?.type === "refresh-badge") {
    refreshBadge().then(() => sendResponse({ ok: true }));
    return true;
  }
  return false;
});

chrome.runtime.onStartup.addListener(refreshBadge);
chrome.runtime.onInstalled.addListener(refreshBadge);
