// Everything the extension keeps, in chrome.storage.local: the sign-in, the server address, the
// portal domains and the log of files sent.

import { DEFAULT_BACKEND_URL, DEFAULT_PORTAL_DOMAINS } from "./config.js";
import { recoverInterrupted } from "./handler.js";

const LOG_LIMIT = 50;
const area = () => chrome.storage.local;

async function read(key, fallback) {
  const stored = await area().get(key);
  return stored[key] ?? fallback;
}

// Several downloads can finish at once; run read-modify-write updates one at a time.
let chain = Promise.resolve();
function serial(fn) {
  const run = chain.then(fn, fn);
  chain = run.catch(() => {});
  return run;
}

export const sessionStore = {
  getSession: () => read("session", null),
  setSession: (session) => area().set({ session, serverUrl: session.baseUrl }),
  clearSession: () => area().remove("session"),
};

export const getServerUrl = () => read("serverUrl", DEFAULT_BACKEND_URL);
export const getDomains = () => read("domains", DEFAULT_PORTAL_DOMAINS);
export const setDomains = (domains) => area().set({ domains });

export const log = {
  list: () => read("log", []),
  add: (entry) => serial(async () => area().set({ log: [entry, ...(await read("log", []))].slice(0, LOG_LIMIT) })),
  update: (id, patch) =>
    serial(async () => area().set({ log: (await read("log", [])).map((e) => (e.id === id ? { ...e, ...patch } : e)) })),
  clear: () => serial(() => area().remove("log")),
  recover: (now, olderThanMs) =>
    serial(async () => {
      const recovered = recoverInterrupted(await read("log", []), now, olderThanMs);
      if (recovered) await area().set({ log: recovered });
    }),
};
