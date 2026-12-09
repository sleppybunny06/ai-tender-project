// Which downloads came from a tender portal. Only the download's own URLs are looked at: the
// extension never reads portal pages or makes requests to portals.

/** The lower-cased host of an http(s) or blob: URL, or null. */
export function hostOf(url) {
  if (typeof url !== "string" || url === "") return null;
  const target = url.startsWith("blob:") ? url.slice(5) : url;
  let parsed;
  try {
    parsed = new URL(target);
  } catch {
    return null;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
  return parsed.hostname.toLowerCase() || null;
}

const onDomain = (host, domain) => host === domain || host.endsWith(`.${domain}`);

/** True when the download's URL, final URL or referring page is on one of the portal domains. */
export function isPortalDownload(item, domains) {
  const hosts = [item.url, item.finalUrl, item.referrer].map(hostOf).filter(Boolean);
  return hosts.some((host) => domains.some((domain) => onDomain(host, domain)));
}

const HOSTNAME = /^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$/;

/** What the user typed in the domains editor, as a bare hostname, or null if it is not one. */
export function normaliseDomain(input) {
  let value = String(input ?? "").trim().toLowerCase();
  value = value.replace(/^[a-z][a-z0-9+.-]*:\/\//, ""); // scheme
  value = value.split(/[/?#]/)[0]; // path, query
  value = value.replace(/:\d+$/, ""); // port
  value = value.replace(/^\*\./, ""); // wildcard
  if (value === "localhost") return value;
  return HOSTNAME.test(value) ? value : null;
}
