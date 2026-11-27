// What happens when a download finishes: decide whether it is a portal file, find the active
// tender, read the saved file and upload it. Every outcome is written to the popup's log.

import { ApiError } from "./api.js";
import { RETRY_DELAY_MS } from "./config.js";
import { uploadName } from "./files.js";
import { isPortalDownload } from "./portals.js";

export const NO_ACTIVE_TENDER = "No tender is collecting documents. Click Get documents in the app, then retry.";
const RETRYABLE = new Set([0, 502, 503, 504]);

async function withRetry(fn, deps) {
  try {
    return await fn();
  } catch (err) {
    if (!(err instanceof ApiError) || !RETRYABLE.has(err.status)) throw err;
    await deps.sleep(RETRY_DELAY_MS);
    return fn();
  }
}

/** The outcome of one send attempt, as a patch for the log entry. */
async function attempt(entry, deps) {
  let active;
  try {
    active = await withRetry(() => deps.client.getActiveTender(), deps);
  } catch (err) {
    return { status: "failed", message: err.message };
  }
  if (!active) return { status: "skipped", message: NO_ACTIVE_TENDER, tenderId: null, tenderTitle: null };

  const tender = { tenderId: active.tender_id, tenderTitle: active.title };
  let blob;
  try {
    blob = await deps.readFile(entry.path);
  } catch (err) {
    return { ...tender, status: "failed", message: err.message };
  }
  try {
    const out = await withRetry(() => deps.client.uploadToActive(active.tender_id, entry.filename, blob), deps);
    if (out.attached.length > 0) return { ...tender, status: "sent", message: null };
    return { ...tender, status: "failed", message: out.rejected[0]?.message ?? "The server did not keep the file." };
  } catch (err) {
    return { ...tender, status: "failed", message: err.message };
  }
}

async function send(entry, deps) {
  const patch = await attempt(entry, deps);
  await deps.log.update(entry.id, patch);
  return { ...entry, ...patch };
}

/**
 * item: a chrome.downloads DownloadItem.
 * deps: { client, readFile(path), getDomains(), log: { add, update }, sleep(ms), now() }
 * Returns the log entry, or null when the download is not one to send.
 */
export async function handleDownload(item, deps) {
  if (item.state !== "complete" || !item.filename) return null;
  if (!isPortalDownload(item, await deps.getDomains())) return null;
  const at = deps.now();
  const entry = {
    id: `${item.id}-${at}`,
    downloadId: item.id,
    path: item.filename,
    filename: uploadName(item.filename),
    tenderId: null,
    tenderTitle: null,
    status: "sending",
    message: null,
    at,
  };
  await deps.log.add(entry);
  return send(entry, deps);
}

/** Send a failed or skipped entry again, in place. */
export async function retryEntry(entry, deps) {
  const restarted = { ...entry, status: "sending", message: null, at: deps.now() };
  await deps.log.update(entry.id, { status: "sending", message: null, at: restarted.at });
  return send(restarted, deps);
}
