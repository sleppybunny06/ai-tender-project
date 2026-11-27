// The backend API, as the extension uses it. Same login as the web app: a short-lived access
// token, refreshed once with the refresh token when it expires.

export const UNREACHABLE = "The server is waking up or unreachable.";
export const NOT_SIGNED_IN = "Not signed in to Send to Tender App.";
export const SIGNED_OUT = "Signed out. Sign in again from the extension.";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function errorFrom(response) {
  const body = await response.json().catch(() => null);
  const detail = body && typeof body.detail === "string" ? body.detail : `Request failed (${response.status})`;
  return new ApiError(response.status, detail);
}

/**
 * storage: { getSession(), setSession(session), clearSession() }
 * session: { baseUrl, email, accessToken, refreshToken }
 */
// Chrome stops an extension's service worker when a fetch takes over 30 s to answer, and a
// sleeping free-tier backend can hold a request that long. Give up first, so the caller's retry runs.
const REQUEST_TIMEOUT_MS = 25_000;

export function createClient({ storage, fetchFn = fetch, timeoutMs = REQUEST_TIMEOUT_MS }) {
  async function send(url, init) {
    try {
      return await fetchFn(url, { ...init, signal: AbortSignal.timeout(timeoutMs) });
    } catch {
      throw new ApiError(0, UNREACHABLE);
    }
  }

  async function refresh(session) {
    const response = await send(`${session.baseUrl}/auth/refresh`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ refresh_token: session.refreshToken }),
    });
    if (!response.ok) {
      if (response.status === 401) {
        await storage.clearSession();
        throw new ApiError(401, SIGNED_OUT);
      }
      throw await errorFrom(response);
    }
    const tokens = await response.json();
    const updated = { ...session, accessToken: tokens.access_token, refreshToken: tokens.refresh_token };
    await storage.setSession(updated);
    return updated;
  }

  async function authed(path, init = {}) {
    let session = await storage.getSession();
    if (!session) throw new ApiError(401, NOT_SIGNED_IN);
    const call = (s) => send(`${s.baseUrl}${path}`, { ...init, headers: { ...init.headers, authorization: `Bearer ${s.accessToken}` } });
    let response = await call(session);
    if (response.status === 401) {
      session = await refresh(session);
      response = await call(session);
    }
    if (!response.ok) throw await errorFrom(response);
    return response.status === 204 ? null : response.json();
  }

  return {
    async login(baseUrl, email, password) {
      const base = baseUrl.trim().replace(/\/+$/, "");
      const response = await send(`${base}/auth/login`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!response.ok) throw await errorFrom(response);
      const tokens = await response.json();
      await storage.setSession({ baseUrl: base, email, accessToken: tokens.access_token, refreshToken: tokens.refresh_token });
    },
    signOut: () => storage.clearSession(),
    getActiveTender: () => authed("/active-tender"),
    clearActiveTender: () => authed("/active-tender", { method: "DELETE" }),
    tenderFiles: (tenderId) => authed(`/tenders/${encodeURIComponent(tenderId)}/files`),
    uploadToActive(tenderId, filename, blob) {
      const form = new FormData();
      form.append("tender_id", tenderId);
      form.append("file", blob, filename);
      return authed("/active-tender/files", { method: "POST", body: form });
    },
  };
}
