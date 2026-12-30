// The real keyboard shortcuts, pressed in a visible test browser with xdotool: Alt+Shift+S then
// Enter, with the side panel closed and again with it open and the page holding the keyboard.
// tests/test_extension_e2e.py checks what this prints.
import { execFileSync } from "node:child_process";
import { Browser, Page, wait, until } from "./cdp.mjs";

const { E2E_KAAL: KAAL, E2E_SITE: SITE, E2E_TOKEN: token, E2E_DEBUG_PORT: debugPort, E2E_EXTENSION_ID: extensionId } = process.env;
const browser = new Browser(Number(debugPort));
const EXT = `chrome-extension://${extensionId}`;
const headers = { Authorization: `Bearer ${token}` };
const out = {};
const failed = async (error) => {
  console.log(JSON.stringify(out, null, 2));
  console.log("FAILED:", error.message);
  try { console.log("session state:", JSON.stringify(await sw.run("chrome.storage.session.get(null)"))); } catch {}
  try { console.log("targets:", (await browser.targets()).map((t) => `${t.type} ${t.url}`).join("\n")); } catch {}
  process.exit(1);
};
process.on("unhandledRejection", failed);
process.on("uncaughtException", failed);
const api = async (path) => (await fetch(KAAL + path, { headers })).json();
const counts = async () => [(await api("/v1/library/notes?limit=1")).meta.total, (await api("/v1/medical/receipts?limit=1")).meta.total];
const added = (before, after) => after.map((value, i) => value - before[i]);

const settings = await browser.newTab(`${EXT}/options.html`);
await until(() => settings.page.run("typeof chrome !== 'undefined' && Boolean(chrome.runtime && chrome.runtime.id)"), "an extension page");
await settings.page.run(`chrome.storage.local.set({ server: ${JSON.stringify(KAAL)}, token: ${JSON.stringify(token)} }).then(() => chrome.runtime.sendMessage({ action: 'count' })).then(() => 1, () => 1)`);
const worker = await until(async () => (await browser.targets()).find((t) => t.type === "service_worker" && t.url === `${EXT}/background.js`), "the worker");
const sw = await new Page(worker.webSocketDebuggerUrl).open();

const xdotool = (...args) => execFileSync("xdotool", args, { encoding: "utf8" }).trim();
const openPage = async (path, title) => {
  const shown = await browser.newTab(`${SITE}/${path}`);
  // What the page itself is sent by the keyboard, to see that nothing meant for Kaal reaches it.
  await shown.page.run("window.heard = []; addEventListener('keydown', (event) => window.heard.push(event.key), true); 1");
  const id = await sw.run("chrome.tabs.query({}).then(tabs => Math.max(...tabs.map(tab => tab.id)))");
  await shown.page.send("Page.bringToFront");
  const win = await until(async () => xdotool("search", "--onlyvisible", "--name", title).split("\n")[0], "the window");
  xdotool("windowfocus", "--sync", win);
  await wait(400);
  return { ...shown, id, win };
};
// Clicked by the mouse, the page is what the keyboard goes to, as it is for a person reading it.
const clickPage = async (shown) => {
  xdotool("mousemove", "--window", shown.win, "150", "600", "click", "1");
  await until(() => shown.page.run("document.hasFocus()"), "the page to hold the keyboard");
};
const keys = (...names) => xdotool("key", "--clearmodifiers", ...names);
const stateOf = (id) => sw.run(`chrome.storage.session.get("tab:${id}").then(s => s["tab:${id}"] || null)`);
const reached = (id, stages, not = "") => until(async () => { const state = await stateOf(id); return state && stages.includes(state.stage) && state.noteId !== not ? state : null; }, stages.join(" or "), 60000);
const panelOf = async (id) => {
  const target = await until(async () => (await browser.targets()).find((t) => t.url === `${EXT}/panel.html?tab=${id}`), "the side panel");
  return new Page(target.webSocketDebuggerUrl).open();
};
const field = `(() => { const box = document.getElementById("ask-name"); return box && { focused: document.hasFocus() && document.activeElement === box, selected: box.selectionStart === 0 && box.selectionEnd === box.value.length }; })()`;
// Once seen, a panel is marked: the shortcut opens it afresh, and the one before must not be taken for it.
const asked = (id) => until(async () => {
  const panel = await panelOf(id);
  try {
    const found = await panel.run(`window.seen ? null : ${field}`);
    if (!found || !found.focused) return null;
    await panel.run("window.seen = true; 1");
    await wait(300);   // for its first tenth of a second Chrome sends a new panel no keys, and the page none either
    return found;
  } finally { panel.close(); }
}, "the question to hold the keyboard", 10000);
const titleOf = async (id) => (await api(`/v1/library/notes/${id}`)).result.note.title;

// 1. The panel is closed.
const guide = await openPage("wide.html", "Made-up statement");
await clickPage(guide);
const start = await counts();
keys("alt+shift+s");
out.closed = await asked(guide.id);
await wait(300);
out.beforeEnter = added(start, await counts());
keys("Return");
const first = await reached(guide.id, ["saved", "error"]);
out.closedSaved = { stage: first.stage, title: first.noteId && await titleOf(first.noteId), written: added(start, await counts()) };

// 2. The panel is open and the page has been clicked: the keyboard is the page's until the shortcut takes it.
keys("alt+shift+s");
await asked(guide.id);
await clickPage(guide);
await guide.page.run("window.heard = []; 1");
const second = await counts();
keys("alt+shift+s");
out.open = await asked(guide.id);
keys("Return");
const next = await reached(guide.id, ["saved", "error"], first.noteId);
out.openSaved = { stage: next.stage, title: next.noteId && await titleOf(next.noteId), written: added(second, await counts()), pageHeardEnter: (await guide.page.run("window.heard")).includes("Enter") };

// 3. The toolbar's popup: its shortcut, Tab to the note, Enter to choose it, Enter to accept the name.
await until(async () => !(await stateOf(guide.id)), "the panel to close by itself", 15000);
await clickPage(guide);
const third = await counts();
keys("alt+shift+k");
const popup = await new Page((await until(async () => (await browser.targets()).find((t) => t.url === `${EXT}/popup.html`), "the popup")).webSocketDebuggerUrl).open();
await until(() => popup.run("!document.getElementById('regular').hidden"), "the popup's buttons");
await popup.run("document.getElementById('regular').focus(); 1");
keys("Return");
out.popup = await until(async () => { const found = await popup.run(field); return found && found.focused ? found : null; }, "the popup's question");
keys("Return");
const last = await reached(guide.id, ["saved", "error"]);
out.popupSaved = { stage: last.stage, title: last.noteId && await titleOf(last.noteId), written: added(third, await counts()) };

// 3b. Adding to a note without the mouse: back to "Add to existing", the words, Enter to pick, Enter to save.
const existing = (await (await fetch(`${KAAL}/v1/library/notes`, { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify({ title: "Made-up boiler", body: "First line." }) })).json()).result.note.id;
await clickPage(guide);
const withNote = await counts();
keys("alt+shift+s");
await asked(guide.id);
keys("shift+Tab", "space");
const picker = await panelOf(guide.id);
await until(() => picker.run("document.hasFocus() && document.activeElement.id === 'ask-find'"), "the search box");
xdotool("type", "--delay", "40", "boiler");
await until(() => picker.run("(() => { const rows = document.querySelectorAll('#ask-found [role=option]'); return rows.length === 1 && rows[0].getAttribute('aria-selected') === 'true'; })()"), "the note to be found");
keys("Return");
await until(() => picker.run("document.activeElement.id === 'ask-name'"), "the heading");
keys("Return");
const joined = await until(async () => { const state = await stateOf(guide.id); return state && ["saved", "error"].includes(state.stage) && state.noteId !== last.noteId ? state : null; }, "the page to be added", 60000);
out.picked = { stage: joined.stage, same: joined.noteId === existing, written: added(withNote, await counts()), added: (await api(`/v1/library/notes/${existing}`)).result.note.body.includes("## Made-up statement") };

// 4. A temporary PDF, whose address Chrome withholds even from the shortcut: Enter keeps the original.
const address = await guide.page.run("fetch('/statement.pdf').then(r => r.blob()).then(b => URL.createObjectURL(b))");
const viewer = await browser.newTab(address);
await viewer.page.send("Page.bringToFront");
await wait(1200);
const viewerId = await sw.run("chrome.tabs.query({}).then(tabs => Math.max(...tabs.map(tab => tab.id)))");
xdotool("windowfocus", "--sync", guide.win);
keys("alt+shift+s");
await asked(viewerId);
keys("Return");
const kept = await reached(viewerId, ["saved", "error"]);
out.blob = { stage: kept.stage, message: kept.message || null, title: kept.noteId && await titleOf(kept.noteId) };

// 5. A site receipts were saved from: the shortcut saves the receipt at once, as before.
await sw.run("chrome.storage.local.set({ receiptSites: ['127.0.0.1'] })");
const clinic = await openPage("receipt.html", "Lakeside Dental");
const before = await counts();
keys("alt+shift+s");
const receipt = await reached(clinic.id, ["review", "error", "asking"]);
out.receipt = { stage: receipt.stage, written: added(before, await counts()) };
process.stdout.write(JSON.stringify(out, null, 2), () => process.exit(0));
