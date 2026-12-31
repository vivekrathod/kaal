// The side panel: what is happening to the save from this tab, and for a
// receipt, the same review screen the web app shows.

import { connect } from "/web/api.js";
import { h, replace, notice } from "/web/ui.js";
import { reviewView } from "/web/views/review.js";
import { MODES, stateKey, accessAsk, LOAD_AGAIN, inKaal, savingInto, savedLine, saveMessage, TAB_CHANGED } from "/lib.js";
import { askForm } from "/ask.js";
import { findNotes } from "/find.js";

const tabId = Number(new URLSearchParams(location.search).get("tab"));
const key = stateKey(tabId);
const head = document.getElementById("head");
const root = document.getElementById("panel");
let leave = null;
let shown = "";
let closing = null;
let closed = false;
let asked = null;

function close() {
  closed = true;
  // The worker switches the panel off for this tab, which closes it.
  chrome.runtime.sendMessage({ action: "close-panel", tabId }).catch(() => {});
  replace(root, h("p", { class: "empty" }, "Done. You can close this panel."));
}

function heading(server, state) {
  const link = state && state.noteId
    ? h("a", { href: inKaal(server, `${state.stage === "review" ? "receipt" : "note"}/${encodeURIComponent(state.noteId)}`, state.vault), target: "_blank", rel: "noopener", class: "button small" }, "Open in Kaal")
    : null;
  replace(head, h("div", { class: "panel-head" }, h("span", { class: "brand" }, "Kaal"),
    h("div", { class: "panel-links" }, link, h("button", { type: "button", class: "button small", onClick: close }, "Close"))));
}

// Where the save goes, for someone who has a choice of vaults. It is made in the popup.
const where = h("p", { class: "hint" });
async function showWhere() {
  const { vault = "", vaults = [] } = await chrome.storage.local.get(["vault", "vaults"]);
  const into = savingInto(vaults, vault);
  where.hidden = !into;
  where.textContent = into ? `Saving into “${into.name}”.` : "";
}

async function render() {
  if (closed) return;
  const [{ server = "", token = "" }, session] = await Promise.all([chrome.storage.local.get(["server", "token"]), chrome.storage.session.get(key)]);
  const state = session[key];
  const now = state ? `${state.stage}:${state.noteId || ""}:${state.at}` : "none";
  if (now === shown) return;
  shown = now;
  if (leave) leave();
  leave = null;
  asked = null;
  clearTimeout(closing);
  heading(server, state);

  if (!server || !token) {
    replace(root, notice("Kaal isn't connected yet.", "warn"),
      h("button", { type: "button", class: "button primary", onClick: () => chrome.runtime.openOptionsPage() }, "Open settings"));
    return;
  }
  if (!state) {
    replace(root, h("p", { class: "empty" }, "Nothing has been saved from this tab."));
    return;
  }
  if (state.stage === "asking") {
    // The shortcut or the right-click entry: the note is named here, and only then saved.
    asked = askForm({
      name: state.name,
      find: findNotes,
      onSave: (answer) => chrome.runtime.sendMessage(saveMessage(state, tabId, answer)).catch(() => {
        replace(root, notice("Kaal couldn't start the save. Try again from the page.", "error"));
      }),
      onCancel: close,
    });
    replace(root, where, asked.form);
    showWhere();
    asked.focus();
    // The worker compares addresses to see that the tab still shows the page asked about. Chrome
    // does not tell the address of a temporary PDF, so there a page loading in the tab ends it.
    if (!state.url) {
      const loading = (id, change) => {
        if (id === tabId && change.status === "loading") chrome.storage.session.set({ [key]: { ...state, ...TAB_CHANGED, stage: "error", noRetry: true, at: Date.now() } });
      };
      chrome.tabs.onUpdated.addListener(loading);
      leave = () => chrome.tabs.onUpdated.removeListener(loading);
    }
    return;
  }
  if (state.stage === "saving") {
    replace(root, notice(MODES[state.mode].saving), h("p", { class: "hint" }, "Chrome shows a “debugging” bar for a moment while the page is turned into a PDF."));
    return;
  }
  if (state.stage === "error") {
    const again = () => chrome.runtime.sendMessage(saveMessage(state, tabId)).catch(() => {});
    // The file could not be read. Chrome can be asked for access to its one site, or to this computer's files.
    const ask = state.site ? accessAsk(state.site) : null;
    const allow = ask ? h("button", { type: "button", class: "button", onClick: async () => {
      if (await chrome.permissions.request({ origins: [`${state.site}/*`] }).catch(() => false)) again();
    } }, ask.label) : null;
    // A PDF its site will not send twice: offer to load the tab again and keep it as it arrives.
    const loadAgain = state.again ? h("button", { type: "button", class: "button", onClick: () => {
      chrome.runtime.sendMessage(saveMessage(state, tabId, { again: true })).catch(() => {});
    } }, LOAD_AGAIN.label) : null;
    replace(root, notice(state.message, "error"), state.hint ? h("p", { class: "hint" }, state.hint) : null,
      allow ? h("p", { class: "hint" }, ask.hint) : null,
      loadAgain, loadAgain ? h("p", { class: "hint" }, LOAD_AGAIN.hint) : null,
      h("div", { class: "actions" },
        state.settings
          ? h("button", { type: "button", class: "button primary", onClick: () => chrome.runtime.openOptionsPage() }, "Open settings")
          : !state.noRetry ? h("button", { type: "button", class: "button primary", onClick: again }, "Try again") : null,
        allow));
    return;
  }
  if (state.stage === "saved") {
    replace(root, notice(savedLine("general", state.vaultName, state.addedTo)), h("p", { class: "hint" }, "This panel closes by itself."));
    closing = setTimeout(close, 5000);
    return;
  }
  // A receipt: check it here, beside the page it came from, in the vault it was saved into.
  connect(server, token, state.vault || "");
  const view = h("div", { class: "view" });
  replace(root, state.vaultName ? h("p", { class: "hint" }, `In “${state.vaultName}”.`) : null, view);
  leave = reviewView(view, state.noteId, {
    go: close,
    backLink: null,
    expired: () => replace(root, notice("Kaal didn't accept this extension's token.", "error"),
      h("button", { type: "button", class: "button primary", onClick: () => chrome.runtime.openOptionsPage() }, "Open settings")),
  });
}

chrome.storage.onChanged.addListener((changes, area) => {
  if ((area === "session" && changes[key]) || (area === "local" && (changes.server || changes.token))) render();
  if (area === "local" && changes.vault && asked) {
    showWhere();
    asked.vaultChanged();
  }
});
render();
