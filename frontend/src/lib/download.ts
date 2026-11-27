/**
 * Start downloading a signed file URL in this tab. The URL carries `download=<name>`, so storage
 * answers with Content-Disposition: attachment and the page stays where it is.
 *
 * Not window.open: browsers allow a popup only for a few seconds after the click, and getting
 * the signed URL can take longer than that while the backend wakes up, which would make the
 * Download button silently do nothing.
 */
export function startDownload(url: string): void {
  window.location.assign(url);
}
