// Decisions that need no browser, kept apart so they can be tested on their own.

export const MODES = Object.freeze({
  general: Object.freeze({ saving: "Saving to Kaal…" }),
  medical: Object.freeze({ saving: "Saving the receipt…" }),
});

// Where Kaal is: https anywhere, plain http only on this computer.
export function normaliseServer(text) {
  const typed = String(text || "").trim();
  if (!typed) return "";
  const LOCAL = ["localhost", "127.0.0.1", "[::1]"];
  let address;
  try {
    // An address typed without http:// or https:// is taken as https, except on this computer.
    const bare = !/^[a-z][a-z0-9+.-]*:\/\//i.test(typed);
    address = new URL(bare ? `https://${typed}` : typed);
    if (bare && LOCAL.includes(address.hostname)) address = new URL(`http://${typed}`);
  } catch {
    return "";
  }
  const local = LOCAL.includes(address.hostname);
  if (address.protocol !== "https:" && !(address.protocol === "http:" && local)) return "";
  if (address.username || address.password) return "";
  return address.origin;
}

export function hostOf(address) {
  try {
    const parsed = new URL(address);
    return /^https?:$/.test(parsed.protocol) ? parsed.hostname.replace(/^www\./, "") : "";
  } catch {
    return "";
  }
}

// The separate direct-save keyboard shortcut still uses the last known receipt sites.
export function chooseMode(address, receiptSites) {
  const host = hostOf(address);
  return host && (receiptSites || []).includes(host) ? "medical" : "general";
}

export function rememberSite(address, receiptSites, limit = 200) {
  const host = hostOf(address);
  const known = (receiptSites || []).filter((site) => site !== host);
  return host ? [host, ...known].slice(0, limit) : known;
}

// The sites this browser has saved receipts from, then any others the server knows of.
export function mergeSites(local, server, limit = 200) {
  const mine = (local || []).filter((site) => typeof site === "string" && site);
  const theirs = (server || []).filter((site) => typeof site === "string" && site && !mine.includes(site));
  return [...mine, ...theirs].slice(0, limit);
}

// The one site a file comes from, as Chrome names it when access is asked for.
export function siteOf(address) {
  try {
    const parsed = new URL(address);
    return /^https?:$/.test(parsed.protocol) ? parsed.origin : "";
  } catch {
    return "";
  }
}

// Files on this computer stand where a site would, when access to them is what is missing.
export const THIS_COMPUTER = "file://";

// How to ask the person for the access a save turned out to need: one site, or this computer's files.
export function accessAsk(site) {
  if (site === THIS_COMPUTER) {
    return { label: "Let Kaal read files on this computer", hint: "Kaal reads a file on this computer only when you save it, and only the one you are saving." };
  }
  return { label: `Let Kaal fetch from ${new URL(site).host}`, hint: "Kaal has no access to websites. You can give it access to this one site, then save again." };
}

// Offered when a tab's PDF cannot be asked for a second time: keep it as the tab loads it again.
export const LOAD_AGAIN = {
  label: "Load it again and save",
  hint: "Kaal loads this tab again and keeps the PDF as it arrives. The site is asked again, exactly as if you pressed Reload: don't use this on a page that followed a payment or an order.",
};

// Access that covers every site, in whatever way Chrome writes it down.
export function isBlanketAccess(pattern) {
  if (pattern === "<all_urls>") return true;
  const parts = /^([a-z*]+):\/\/([^/]*)\//i.exec(String(pattern || ""));
  return Boolean(parts) && parts[2] === "*";
}

// The paper a page is printed on: as wide as the page is on the screen, so that nothing is cut
// off at the right edge and the layout is the one the person was looking at, and never narrower
// than a letter page. Sizes are in inches, as Chrome takes them; a CSS pixel is 1/96 of one.
export const PAPER_MARGIN = 0.25;
export function paperFor(widthInPixels) {
  const asked = Number(widthInPixels) > 0 ? Number(widthInPixels) / 96 + 2 * PAPER_MARGIN : 0;
  const width = Math.round(Math.min(30, Math.max(8.5, asked)) * 100) / 100;
  return { paperWidth: width, paperHeight: Math.round(width * (11 / 8.5) * 100) / 100,
    marginTop: PAPER_MARGIN, marginBottom: PAPER_MARGIN, marginLeft: PAPER_MARGIN, marginRight: PAPER_MARGIN };
}

export function looksLikePdf(address) {
  try {
    return new URL(address).pathname.toLowerCase().endsWith(".pdf");
  } catch {
    return false;
  }
}

// Pages the browser will not let an extension read or print.
export function isProtectedPage(address) {
  return !/^(https?|file):/i.test(address || "") || /^https:\/\/(chrome\.google\.com\/webstore|chromewebstore\.google\.com)/i.test(address || "");
}

const EXTENSIONS = {
  "application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp",
  "text/plain": "txt", "text/csv": "csv", "text/html": "html",
};

// A name for the file Kaal will keep: the page's title, with the right ending.
export function fileNameFor(title, address, type = "") {
  const kind = String(type).split(";")[0].trim().toLowerCase();
  let ending = EXTENSIONS[kind] || "";
  let fromAddress = "";
  try {
    fromAddress = decodeURIComponent(new URL(address).pathname.split("/").pop() || "");
  } catch {
    fromAddress = "";
  }
  const addressEnding = (/\.([a-z0-9]{1,8})$/i.exec(fromAddress) || [])[1];
  if (!ending) ending = addressEnding ? addressEnding.toLowerCase() : "bin";
  const base = String(title || "").trim() || fromAddress.replace(/\.[a-z0-9]{1,8}$/i, "") || "Saved page";
  const clean = base.replace(/[\u0000-\u001f\\/:*?"<>|]+/g, " ").replace(/\s+/g, " ").trim().slice(0, 80) || "Saved page";
  return clean.toLowerCase().endsWith(`.${ending}`) ? clean : `${clean}.${ending}`;
}

// A temporary address a page made for itself. It is of no use to anyone later, and is never kept.
export const isBlob = (address) => /^blob:/i.test(address || "");
export const blobFree = (value) => /blob:/i.test(value || "") ? "" : value || "";

// --- naming a note

// The longest name Kaal takes for a note.
export const NAME_LIMIT = 500;

// A name on one line and no longer than that, not cut through the middle of a character.
export function cleanName(text) {
  const line = typeof text === "string" ? text.replace(/[\u0000-\u001f\u007f\s]+/g, " ").trim() : "";
  return line.slice(0, NAME_LIMIT).replace(/[\ud800-\udbff]$/, "").trim();
}

// The name offered for a note, which is the one Kaal gives a note that arrives without any: the
// page's title, else the file's name without its ending. A temporary PDF has neither to go by.
export function defaultName({ title = "", url = "", linkUrl = "", selectionText = "" } = {}) {
  if (!url || isBlob(url)) return "Original PDF";
  const titled = cleanName(blobFree(title));
  if (titled) return titled;
  if (selectionText.trim()) return "Browser selection";
  return cleanName(fileNameFor("", linkUrl || url).replace(/\.[a-z0-9]{1,8}$/i, "").replace(/[_-]+/g, " "));
}

// What the worker is sent to save a tab, from what is known of the save (see stateKey): the answer
// to the question above, or a save that failed, repeated with everything that was chosen for it.
export function saveMessage(state, tabId, more = {}) {
  const { mode, url = "", title = "", linkUrl = "", selectionText = "", name = "", into = null } = state;
  return { action: "save", mode, tabId, url, title, linkUrl, selectionText, name, into, ...more };
}

// --- adding to a note that exists

// The note picked to add to, if that is what this is. Its id becomes part of an address.
export function noteInto(value) {
  if (!value || typeof value !== "object" || typeof value.id !== "string" || !/^[0-9a-f]{12}$/.test(value.id)) return null;
  const text = (name) => typeof value[name] === "string" ? value[name] : "";
  return { id: value.id, title: text("title"), vault: text("vault"), vaultName: text("vaultName") };
}

// What is said about a note under its title in the list: when it changed, its files, and where the
// words looked for were found if not in the title. What the note says is not shown.
export function noteLine({ updated = "", attachments = [], match = null }) {
  const day = new Date(updated);
  const files = attachments.length;
  const where = { note: "found in the text", file: "found in a file" }[(match || {}).where];
  return [Number.isNaN(day.getTime()) ? "" : day.toLocaleDateString("en-US", { year: "numeric", month: "short", day: "numeric" }),
    files ? `${files} file${files === 1 ? "" : "s"}` : "", where].filter(Boolean).join(" · ");
}

// What adding to a note can run into that saving a new one cannot. Null for everything else.
export function explainAdding(status, serverMessage = "") {
  // No answer from Kaal itself, only a dropped connection or whatever stands in front of it.
  if (status === 0 || (status >= 502 && !serverMessage)) {
    return { message: "Kaal may already have added this.", hint: "The connection was lost before Kaal answered. Look at the note before trying again.", unsure: true };
  }
  // A Kaal that does not know the request at all, as against one that does not have the note.
  if (status === 404 && serverMessage === "Not Found") {
    return { message: "This Kaal needs updating before it can add to a note.", hint: "Nothing was saved. You can save the page as a new note.", noRetry: true };
  }
  if (status === 404) return { message: "That note is no longer in Kaal.", hint: "Nothing was saved. Start again and pick another note.", noRetry: true };
  return null;
}

// Said when the tab shows something else by the time it is to be saved. Nothing is saved then.
export const TAB_CHANGED = { message: "The tab changed before Kaal could save it.", hint: "Open the Kaal toolbar menu again on the page you want to save." };

// What to tell the person when Kaal or Chrome says no, and what they can do.
export function explain(status, serverMessage = "") {
  if (status === 0) return { message: "Can't reach Kaal.", hint: "Check that this computer is on your network, then try again." };
  if (status === 401) return { message: "Kaal didn't accept this extension's token.", hint: "Open the extension's settings and connect again.", settings: true };
  if (status === 403) return { message: "This extension's token isn't allowed to do that.", hint: "It needs the read, reveal and write permissions." };
  if (status === 413) return { message: "This is too large for Kaal to accept.", hint: "" };
  if (status === 429) return { message: "Kaal is busy.", hint: "Wait a minute and try again." };
  return { message: serverMessage || `Kaal answered with an error (${status}).`, hint: "" };
}

export const stateKey = (tabId) => `tab:${tabId}`;

// --- vaults: someone who belongs to more than one chooses where a save goes

// The vault saves go into, out of those the extension's token works in. Null when there is no
// choice to speak of (one vault, or a Kaal that knows nothing of this), and then nothing is said
// about vaults and no request names one.
export function savingInto(vaults, chosen) {
  const list = (Array.isArray(vaults) ? vaults : []).filter((vault) => vault && typeof vault.id === "string" && vault.id);
  if (list.length < 2) return null;
  return list.find((vault) => vault.id === chosen) || null;
}

// A viewer of a vault reads it and saves nothing into it.
export const canSaveInto = (vault) => Boolean(vault) && vault.role !== "viewer";

// A page of Kaal's web app, saying which vault it is in when that needs saying: the browser may
// have another one open, and Kaal then offers to open the right one.
export function inKaal(server, path, vaultId = "") {
  return `${server}/#/${path}${vaultId ? `?vault=${encodeURIComponent(vaultId)}` : ""}`;
}

// What is said once something is saved, naming the vault when there was a choice of them, and the note it was added to.
export function savedLine(mode, vaultName = "", addedTo = "") {
  if (mode === "medical") return vaultName ? `Receipt saved in “${vaultName}”. It still needs checking.` : "Receipt saved. It still needs checking.";
  if (addedTo) return vaultName ? `Added to “${addedTo}”, in “${vaultName}”.` : `Added to “${addedTo}”.`;
  return vaultName ? `Saved to Kaal, in “${vaultName}”.` : "Saved to Kaal.";
}
