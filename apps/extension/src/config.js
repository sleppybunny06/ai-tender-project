// The server address pre-filled on the sign-in form: the live backend from docs/deploy.md.
// Change it before zipping the extension if the backend moves.
export const DEFAULT_BACKEND_URL = "https://tender-api-9erm.onrender.com";

// Downloads whose address or referring page is on one of these (or a subdomain) are sent.
export const DEFAULT_PORTAL_DOMAINS = ["gem.gov.in", "eprocure.gov.in", "jharkhandtenders.gov.in"];

// A sleeping free-tier backend takes a while to wake; one retry after this long.
export const RETRY_DELAY_MS = 5000;
