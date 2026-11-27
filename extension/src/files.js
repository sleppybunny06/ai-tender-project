// Reading the file the user has already downloaded. Chrome only allows this with the manifest's
// "file:///*" host permission and the user's "Allow access to file URLs" switch.

export const FILE_ACCESS_HELP =
  'Chrome blocked reading the file. Turn on "Allow access to file URLs" for Send to Tender App, then retry.';

/** A local path as reported by chrome.downloads, as a file:// URL. */
export function toFileUrl(path) {
  const parts = path.replaceAll("\\", "/").split("/");
  if (/^[A-Za-z]:$/.test(parts[0])) {
    const [drive, ...rest] = parts;
    return `file:///${drive}/${rest.map(encodeURIComponent).join("/")}`;
  }
  return `file://${parts.map(encodeURIComponent).join("/")}`;
}

// Same comparison as the server's expected-document check: case and runs of spaces ignored.
const normalise = (name) => name.toLowerCase().split(/\s+/).filter(Boolean).join(" ");

/** The name to upload under. Every NIC tender lists Tendernotice_1.pdf, so Chrome saves the second
 *  one as "Tendernotice_1 (1).pdf". When dropping that " (N)" gives a name the portal listed, the
 *  file is sent under the listed name. Otherwise the saved name is kept as is, so a portal file
 *  really called "Corrigendum (2).pdf" keeps its name. */
export function uploadName(path, expected = []) {
  const saved = path.replaceAll("\\", "/").split("/").pop();
  const listed = new Set(expected.map(normalise));
  if (listed.has(normalise(saved))) return saved;
  const withoutCopy = saved.replace(/\s*\(\d{1,3}\)(?=\.[^.]*$|$)/, "");
  return withoutCopy !== saved && listed.has(normalise(withoutCopy)) ? withoutCopy : saved;
}

/** The saved file's bytes. Throws FILE_ACCESS_HELP when Chrome refuses the read. */
export async function readSavedFile(path, fetchFn = fetch) {
  let response;
  try {
    response = await fetchFn(toFileUrl(path));
  } catch {
    throw new Error(FILE_ACCESS_HELP);
  }
  return response.blob();
}
