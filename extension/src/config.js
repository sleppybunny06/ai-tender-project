// Set DEFAULT_BACKEND_URL before zipping the extension for the team, e.g.
// "https://tender-api.onrender.com", so nobody has to type the server address.
export const DEFAULT_BACKEND_URL = "";

// Downloads whose address or referring page is on one of these (or a subdomain) are sent.
export const DEFAULT_PORTAL_DOMAINS = ["gem.gov.in", "eprocure.gov.in", "jharkhandtenders.gov.in"];

// A sleeping free-tier backend takes a while to wake; one retry after this long.
export const RETRY_DELAY_MS = 5000;
