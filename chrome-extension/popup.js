// The toolbar only opens the chooser; a separate click selects what to save, and a note is named first.

import { MODES, isProtectedPage, stateKey, accessAsk, THIS_COMPUTER, LOAD_AGAIN, savingInto, canSaveInto, inKaal, savedLine, defaultName, saveMessage } from "./lib.js";
import { updateWaiting, finishUpdate } from "./fresh.js";
import { askForm } from "./ask.js";
import { findNotes } from "./find.js";

const primary = document.getElementById("primary");
const choices = { medical: document.getElementById("medical"), general: document.getElementById("regular") };
const disableChoices = (disabled) => Object.values(choices).forEach((button) => { button.disabled = disabled; });
const status = document.getElementById("status");
const waiting = document.getElementById("waiting");

const element = (tag, className, text) => {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text) made.textContent = text;
  return made;
};
const say = (...nodes) => status.replaceChildren(...nodes.filter(Boolean));

async function currentTab() {
  // Opened as an ordinary page (for a check or a test), the popup is told which tab it is
  // about. Opened from the toolbar, Chrome says which tab is in front and what it shows.
  const named = new URLSearchParams(location.search);
  if (named.get("tab")) return { id: Number(named.get("tab")), url: named.get("url") || "", title: named.get("title") || "" };
  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  return tab;
}

function openPanel(tab) {
  chrome.sidePanel.setOptions({ tabId: tab.id, path: `panel.html?tab=${tab.id}`, enabled: true });
  return chrome.sidePanel.open({ tabId: tab.id });
}

function openInKaal(state, server) {
  const open = element("a", "button small", "Open in Kaal");
  open.href = inKaal(server, `note/${encodeURIComponent(state.noteId)}`, state.vault);
  open.target = "_blank";
  open.rel = "noopener";
  return open;
}

function show(state, tab, server) {
  // A name asked for in the side panel is answered there; the choices here are open all the same.
  if (!state || state.stage === "asking") return say();
  if (state.stage === "saving") return say(element("p", "notice", MODES[state.mode].saving));
  if (state.stage === "error") {
    const fix = state.settings ? element("button", "button small", "Open settings") : null;
    if (fix) fix.addEventListener("click", () => chrome.runtime.openOptionsPage());
    // The file could not be read: offer to ask Chrome for access to its one site, or to this computer's files.
    const ask = state.site ? accessAsk(state.site) : null;
    const allow = ask ? element("button", "button small", ask.label) : null;
    if (allow) {
      allow.addEventListener("click", async () => {
        const granted = await chrome.permissions.request({ origins: [`${state.site}/*`] }).catch(() => false);
        if (granted) chrome.runtime.sendMessage(saveMessage(state, tab.id)).catch(() => {});
      });
    }
    // A PDF its site will not send twice: offer to load the tab again and keep it as it arrives.
    const loadAgain = state.again ? element("button", "button small", LOAD_AGAIN.label) : null;
    if (loadAgain) loadAgain.addEventListener("click", () => chrome.runtime.sendMessage(saveMessage(state, tab.id, { again: true })).catch(() => {}));
    return say(element("p", "notice error", state.message), state.hint ? element("p", "hint", state.hint) : null,
      state.noteId ? openInKaal(state, server) : null, allow ? element("p", "hint", ask.hint) : null, fix, allow, loadAgain, loadAgain ? element("p", "hint", LOAD_AGAIN.hint) : null);
  }
  if (state.stage === "review") {
    const review = element("button", "button small", "Check it now");
    review.addEventListener("click", () => openPanel(tab).then(() => window.close(), () => say(element("p", "notice error", "Chrome wouldn't open the side panel."))));
    return say(element("p", "notice", savedLine("medical", state.vaultName)), review);
  }
  return say(element("p", "notice", savedLine("general", state.vaultName, state.addedTo)), openInKaal(state, server));
}

// Where saves go, for someone who belongs to more than one vault: said above the button, with
// the way to change it. Saving into a vault one may only view is not offered.
function showWhere(server, { vault = "", vaults = [], home = "", elsewhere = 0 }) {
  const where = document.getElementById("where");
  const into = savingInto(vaults, vault);
  if (!into) {
    // A token for one vault, made before vaults could be chosen here, or pasted by hand.
    where.hidden = !(elsewhere > 0 && home);
    where.className = "where told";
    where.replaceChildren(where.hidden ? "" : element("p", "hint", `Saving into “${home}”. To choose another of your vaults here, connect again in the settings.`));
    return;
  }
  const pick = element("select");
  pick.id = "vault";
  for (const entry of vaults) {
    const option = element("option", "", canSaveInto(entry) ? entry.name : `${entry.name} (view only)`);
    option.value = entry.id;
    option.disabled = !canSaveInto(entry);
    option.selected = entry.id === into.id;
    pick.append(option);
  }
  pick.addEventListener("change", async () => {
    await chrome.storage.local.set({ vault: pick.value });
    // The receipts waiting, and the sites receipts come from, are those of the vault chosen.
    showWaiting(server, pick.value, 0);
    await chrome.runtime.sendMessage({ action: "count" }).catch(() => {});
    showWaiting(server, pick.value, (await chrome.storage.session.get("waiting")).waiting || 0);
  });
  const label = element("label", "", "Saving into");
  label.htmlFor = "vault";
  where.className = "where";
  where.replaceChildren(label, pick);
  where.hidden = false;
}

function showWaiting(server, vault, count) {
  const notes = document.getElementById("open-notes");
  notes.href = inKaal(server, "notes", vault);
  notes.hidden = false;
  waiting.hidden = !count;
  if (!count) return;
  waiting.textContent = `${count} receipt${count === 1 ? "" : "s"} to check ›`;
  waiting.href = inKaal(server, "receipts", vault);
}

// The folder holds a newer copy than the one Chrome is running: offer to switch to it.
async function offerUpdate() {
  const waiting = await updateWaiting();
  if (!waiting) return;
  const finish = element("button", "button small", "Finish updating");
  finish.addEventListener("click", finishUpdate);
  const box = document.getElementById("update");
  box.replaceChildren(element("p", "notice warn", `Kaal was updated on this computer (${waiting.running} to ${waiting.onDisk}), and Chrome is still running the older copy.`), finish);
  box.hidden = false;
}

async function start() {
  offerUpdate();
  document.getElementById("settings").addEventListener("click", () => chrome.runtime.openOptionsPage());
  const [{ server = "", token = "", ...chosen }, tab] = await Promise.all([
    chrome.storage.local.get(["server", "token", "vault", "vaults", "home", "elsewhere"]), currentTab()]);

  if (!server || !token) {
    primary.textContent = "Connect to Kaal";
    primary.hidden = false;
    primary.addEventListener("click", () => chrome.runtime.openOptionsPage());
    say(element("p", "hint", "Enter Kaal's address and sign in once, in the settings."));
    return;
  }

  const session = await chrome.storage.session.get(["waiting", tab ? stateKey(tab.id) : "none"]);
  const vaultNow = () => chrome.storage.local.get(["vault", "vaults", "home", "elsewhere"]).then((now) => ({ now, into: savingInto(now.vaults, now.vault) }));
  showWhere(server, chosen);
  showWaiting(server, (savingInto(chosen.vaults, chosen.vault) || {}).id || "", session.waiting || 0);
  // The worker asks Kaal again while the popup is open: someone may have been let into a vault since.
  chrome.storage.onChanged.addListener(async (changes, area) => {
    if (area === "local" && (changes.vaults || changes.vault || changes.home || changes.elsewhere)) showWhere(server, (await vaultNow()).now);
    if (area === "session" && changes.waiting) showWaiting(server, ((await vaultNow()).into || {}).id || "", changes.waiting.newValue || 0);
  });
  chrome.runtime.sendMessage({ action: "count" }).catch(() => {});

  if (!tab || (tab.url && !tab.url.startsWith("blob:") && isProtectedPage(tab.url))) {
    say(element("p", "hint", "Chrome doesn't let extensions save this kind of page. Open the page you want to keep."));
    return;
  }

  const chooser = document.getElementById("choices");
  const asking = document.getElementById("ask");
  let asked = null;
  const closeAsk = () => {
    asked = null;
    asking.replaceChildren();
    asking.hidden = true;
    chooser.hidden = false;
  };
  // A note is named before it is saved. Closing the popup instead saves nothing.
  const askName = () => {
    asked = askForm({
      name: defaultName(tab),
      find: findNotes,
      onSave: (answer) => { closeAsk(); run("general", answer); },
      onCancel: () => { closeAsk(); choices.general.focus(); },
    });
    say();
    asking.replaceChildren(asked.form);
    asking.hidden = false;
    chooser.hidden = true;
    asked.focus();
  };
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area === "local" && changes.vault && asked) asked.vaultChanged();
  });
  const run = async (mode, answer = {}) => {
    disableChoices(true);
    // The existing file access prompt is only for a downloaded file. A live blob needs no grant.
    const files = tab.url?.startsWith(THIS_COMPUTER) ? chrome.permissions.request({ origins: [`${THIS_COMPUTER}/*`] }).catch(() => false) : null;
    const opened = mode === "medical" ? openPanel(tab).then(() => true, () => false) : null;
    await files;
    chrome.runtime.sendMessage(saveMessage({ mode, url: tab.url, title: tab.title }, tab.id, answer)).catch(() => {
      disableChoices(false);
      say(element("p", "notice error", "Kaal couldn't start the save. Open the toolbar menu again and try again."));
    });
    if (opened && await opened) window.close();
  };
  choices.medical.addEventListener("click", () => run("medical"));
  choices.general.addEventListener("click", askName);
  for (const button of Object.values(choices)) button.hidden = false;

  const key = stateKey(tab.id);
  show(session[key], tab, server);
  disableChoices(session[key]?.stage === "saving");
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "session" || !changes[key]) return;
    const state = changes[key].newValue;
    show(state, tab, server);
    disableChoices(state?.stage === "saving");
  });
}

start().catch(() => say(element("p", "notice error", "The extension couldn't start. Reload it on Chrome's extensions page.")));
