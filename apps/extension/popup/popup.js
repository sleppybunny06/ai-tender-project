// The popup: sign in, see the active tender and what is still to download, see every file sent,
// retry the ones that failed, stop collecting, and edit the portal sites.

import { ApiError, createClient } from "../src/api.js";
import { normaliseDomain } from "../src/portals.js";
import { getDomains, getServerUrl, log, sessionStore, setDomains } from "../src/store.js";

const app = document.getElementById("app");
const client = createClient({ storage: sessionStore });
const istTime = new Intl.DateTimeFormat("en-GB", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });
let portalSitesOpen = false; // keeps "Portal sites" open across re-renders after adding or removing one

/** Builds an element. Text is always set as text, never as HTML: titles and file names come from portals. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat()) {
    if (child !== null && child !== undefined && child !== false) node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const message = (text, cls = "muted") => el("p", { class: cls }, text);
const background = (msg) => chrome.runtime.sendMessage(msg).catch(() => null);

// ---- signed out -------------------------------------------------------------------------------

async function renderSignIn(error = null) {
  const server = el("input", { id: "server", type: "url", required: true, placeholder: "https://tender-api.onrender.com", value: await getServerUrl() });
  const email = el("input", { id: "email", type: "email", required: true, autocomplete: "username" });
  const password = el("input", { id: "password", type: "password", required: true, autocomplete: "current-password" });
  const status = message(error ?? "", "error");
  const submit = el("button", { type: "submit", class: "primary" }, "Sign in");
  const form = el(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        if (!/^https?:\/\//i.test(server.value.trim())) {
          status.textContent = "The server address starts with https://";
          return;
        }
        submit.disabled = true;
        status.textContent = "";
        try {
          await client.login(server.value, email.value.trim(), password.value);
          await background({ type: "refresh-badge" });
          await render();
        } catch (err) {
          status.textContent = err.message;
          submit.disabled = false;
        }
      },
    },
    el("label", { for: "server" }, "Server address"),
    server,
    el("label", { for: "email" }, "Email"),
    email,
    el("label", { for: "password" }, "Password"),
    password,
    el("div", { class: "row" }, submit),
    status,
  );
  app.replaceChildren(el("section", {}, message("Sign in with your Tender App account."), form));
}

// ---- signed in --------------------------------------------------------------------------------

function fileAccessWarning() {
  return el(
    "section",
    {},
    el(
      "div",
      { class: "card warn" },
      el("p", { class: "title" }, "Turn on file access"),
      message('To send downloads, this extension needs "Allow access to file URLs". Turn it on in the extension\'s settings, then come back.', ""),
      el("button", { onclick: () => chrome.tabs.create({ url: `chrome://extensions/?id=${chrome.runtime.id}` }) }, "Open extension settings"),
    ),
  );
}

async function activeSection() {
  const section = el("section", {}, el("h2", {}, "Collecting for"), message("Checking…"));
  let active;
  try {
    active = await client.getActiveTender();
  } catch (err) {
    if (err instanceof ApiError && err.status === 401) {
      await renderSignIn(err.message);
      return null;
    }
    section.lastChild.replaceWith(message(err.message, "error"));
    return section;
  }
  if (!active) {
    section.lastChild.replaceWith(message("No tender is collecting documents. Open a shortlisted tender in the app and click Get documents."));
    return section;
  }

  const stop = el("button", {}, "Stop");
  stop.addEventListener("click", async () => {
    stop.disabled = true;
    try {
      await client.clearActiveTender();
      await background({ type: "refresh-badge" });
      await render();
    } catch (err) {
      stop.disabled = false;
      card.append(message(err.message, "error"));
    }
  });
  const expected = el("ul", { class: "expected" });
  const card = el(
    "div",
    { class: "card active" },
    el("p", { class: "title" }, active.title),
    active.reference_no ? message(active.reference_no) : null,
    expected,
    el("div", { class: "row" }, el("span", { class: "muted" }, `Until ${istTime.format(new Date(active.expires_at))} IST`), stop),
  );
  section.lastChild.replaceWith(card);

  try {
    const files = await client.tenderFiles(active.tender_id);
    if (files.expected.length > 0) {
      expected.append(
        ...files.expected.map((doc) => el("li", {}, el("span", { class: "icon" }, doc.received ? "✓ " : "○ "), doc.name)),
      );
    } else {
      expected.append(el("li", { class: "muted" }, `${files.files.length} file(s) on this tender so far.`));
    }
  } catch {
    // The checklist is a convenience; the rest of the popup still works without it.
  }
  return section;
}

const STATUS = {
  sent: ["✓", "Sent"],
  failed: ["✗", "Not sent"],
  skipped: ["–", "Not sent"],
  sending: ["…", "Sending"],
};

async function logSection() {
  const entries = await log.list();
  const list = el("ul", { class: "log" });
  for (const entry of entries) {
    const [icon, label] = STATUS[entry.status] ?? STATUS.failed;
    const retry =
      entry.status === "failed" || entry.status === "skipped"
        ? el("button", { class: "link", onclick: () => background({ type: "retry", id: entry.id }) }, "Retry")
        : el("span");
    const detail = [entry.tenderTitle ? `${label} → ${entry.tenderTitle}` : label, entry.message].filter(Boolean).join(". ");
    list.append(el("li", { class: entry.status }, el("span", { class: "icon" }, icon), el("span", { class: "name" }, entry.filename), retry, el("span", { class: "detail" }, detail)));
  }
  return el(
    "section",
    { id: "log" },
    el("h2", {}, "Files"),
    entries.length ? list : message("Downloads from the portal will appear here."),
    entries.length ? el("div", { class: "row" }, el("span"), el("button", { class: "link", onclick: () => log.clear() }, "Clear list")) : null,
  );
}

async function settingsSection(session) {
  const domains = await getDomains();
  const input = el("input", { id: "domain", placeholder: "e.g. etenders.gov.in" });
  const status = message("", "error");
  const list = el(
    "ul",
    { class: "domains" },
    domains.map((domain) =>
      el(
        "li",
        {},
        domain,
        el("button", { class: "link", "aria-label": `Remove ${domain}`, onclick: async () => setDomains(domains.filter((d) => d !== domain)).then(render) }, "Remove"),
      ),
    ),
  );
  const add = el(
    "form",
    {
      onsubmit: async (event) => {
        event.preventDefault();
        const domain = normaliseDomain(input.value);
        if (!domain) {
          status.textContent = "Type a site address such as etenders.gov.in";
          return;
        }
        if (!domains.includes(domain)) await setDomains([...domains, domain]);
        await render();
      },
    },
    el("label", { for: "domain" }, "Add a portal site"),
    el("div", { class: "row" }, input, el("button", { type: "submit" }, "Add")),
    status,
  );
  const signOut = el(
    "button",
    {
      class: "link",
      onclick: async () => {
        await client.signOut();
        await background({ type: "refresh-badge" });
        await render();
      },
    },
    "Sign out",
  );
  return el(
    "section",
    {},
    el(
      "details",
      { open: portalSitesOpen, ontoggle: (event) => (portalSitesOpen = event.currentTarget.open) },
      el("summary", {}, "Portal sites"), message("Downloads from these sites are sent. Anything else is ignored."), list, add),
    el("div", { class: "row" }, el("span", { class: "muted" }, `${session.email} · ${new URL(session.baseUrl).host}`), signOut),
  );
}

async function render() {
  const session = await sessionStore.getSession();
  if (!session) return renderSignIn();
  const parts = [];
  if (!(await chrome.extension.isAllowedFileSchemeAccess())) parts.push(fileAccessWarning());
  const active = await activeSection();
  if (active === null) return; // signed out while loading
  parts.push(active, await logSection(), await settingsSection(session));
  app.replaceChildren(...parts);
}

// Keep the file list live while the popup is open.
chrome.storage.onChanged.addListener(async (changes, area) => {
  if (area !== "local" || !changes.log) return;
  const current = document.getElementById("log");
  if (current) current.replaceWith(await logSection());
});

render();
background({ type: "refresh-badge" });
