// A note is named before it is saved: from the popup, and in the side panel for the keyboard
// shortcut and the right-click entry. A headless browser takes neither of those two, so their
// events are handed to the worker as Chrome would; keys.mjs presses the real shortcut.
// tests/test_extension_e2e.py checks what this prints.
import { Browser, Page, wait, until, saveAsNote } from "./cdp.mjs";

const { E2E_KAAL: KAAL, E2E_SITE: SITE, E2E_TOKEN: token, E2E_DEBUG_PORT: debugPort, E2E_EXTENSION_ID: extensionId } = process.env;
const browser = new Browser(Number(debugPort));
const EXT = `chrome-extension://${extensionId}`;
const headers = { Authorization: `Bearer ${token}` };
const out = {};
process.on("unhandledRejection", (error) => { console.log(JSON.stringify(out, null, 2)); console.log("FAILED:", error.message); process.exit(1); });
const api = async (path) => (await fetch(KAAL + path, { headers })).json();
const counts = async () => [(await api("/v1/library/notes?limit=1")).meta.total, (await api("/v1/medical/receipts?limit=1")).meta.total];
const noteOf = async (id) => (await api(`/v1/library/notes/${id}`)).result.note;

const settings = await browser.newTab(`${EXT}/options.html`);
await until(() => settings.page.run("typeof chrome !== 'undefined' && Boolean(chrome.runtime && chrome.runtime.id)"), "an extension page");
await settings.page.run(`chrome.storage.local.set({ server: ${JSON.stringify(KAAL)}, token: ${JSON.stringify(token)} }).then(() => chrome.runtime.sendMessage({ action: 'count' })).then(() => 1, () => 1)`);
const worker = await until(async () => (await browser.targets()).find((t) => t.type === "service_worker" && t.url === `${EXT}/background.js`), "the worker");
const sw = await new Page(worker.webSocketDebuggerUrl).open();
await browser.closeTab(settings.target.id);

const newestTab = () => sw.run("chrome.tabs.query({}).then(tabs => Math.max(...tabs.map(tab => tab.id)))");
const openPage = async (path) => { const shown = await browser.newTab(`${SITE}/${path}`); await wait(400); return { ...shown, id: await newestTab(), url: `${SITE}/${path}` }; };
const stateOf = (id) => sw.run(`chrome.storage.session.get("tab:${id}").then(s => s["tab:${id}"] || null)`);
const reached = (id, ...stages) => until(async () => { const state = await stateOf(id); return state && stages.includes(state.stage) ? state : null; }, stages.join(" or "), 60000);
const field = `(() => { const box = document.getElementById("ask-name"); return box && { value: box.value, focused: document.activeElement === box, selected: box.selectionStart === 0 && box.selectionEnd === box.value.length, limit: box.maxLength }; })()`;
const press = (page, label) => page.run(`[...document.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(label)} && !b.closest('[hidden]')).click(); 1`);

// --- the popup
const guide = await openPage("wide.html");
const popup = await browser.newTab(`${EXT}/popup.html?tab=${guide.id}&url=${encodeURIComponent(guide.url)}&title=${encodeURIComponent("Made-up statement")}`);
await until(() => popup.page.run("!document.getElementById('regular').hidden"), "popup buttons");
const start = await counts();
await popup.page.click("#regular");
await until(() => popup.page.run(`Boolean(${field})`), "the question");
out.popupAsks = { ...(await popup.page.run(field)), buttonsHidden: await popup.page.run("document.getElementById('regular').getBoundingClientRect().width === 0") };
await wait(500);
out.whileAsking = { state: await stateOf(guide.id), written: (await counts()).map((value, i) => value - start[i]) };

await press(popup.page, "Cancel");
await wait(500);
out.popupCancelled = { state: await stateOf(guide.id), written: (await counts()).map((value, i) => value - start[i]), asking: Boolean(await popup.page.run(field)),
  buttonsBack: await popup.page.run("document.getElementById('regular').getBoundingClientRect().width > 0 && !document.getElementById('regular').disabled") };

// Enter keeps the default. Only the note's name is the person's to change here: the page's title and the file's name stay the page's.
const seen = async (id) => { const note = await noteOf(id); return { title: note.title, source: note.source.title, file: (note.attachments[0] || {}).name || null }; };
await saveAsNote(popup.page);
const first = await reached(guide.id, "saved", "error");
out.enter = { ...(await seen(first.noteId)), kept: Object.keys(first).filter((key) => ["name", "selectionText"].includes(key)) };
await until(() => popup.page.run("!document.getElementById('regular').disabled && !document.getElementById('ask-name')"), "the buttons again");
await saveAsNote(popup.page, "Boiler guide, 2026");
out.typed = await seen((await until(async () => { const state = await stateOf(guide.id); return state.stage === "saved" && state.noteId !== first.noteId ? state : null; }, "the second save", 60000)).noteId);
await browser.closeTab(popup.target.id);

// --- the side panel, for the shortcut and the right-click entry
const tabOf = (shown, title) => JSON.stringify({ id: shown.id, url: shown.url, title });
const shortcut = (shown, title) => sw.run(`chrome.commands.onCommand.dispatch("save", ${tabOf(shown, title)}); 1`);
const rightClick = (shown, title, info) => sw.run(`chrome.contextMenus.onClicked.dispatch(${JSON.stringify(info)}, ${tabOf(shown, title)}); 1`);
const panelFor = async (shown) => { const panel = await browser.newTab(`${EXT}/panel.html?tab=${shown.id}`); return panel; };

await shortcut(guide, "Made-up statement");
await reached(guide.id, "asking");
let panel = await panelFor(guide);
await until(() => panel.page.run(`Boolean(${field})`), "the question in the panel");
out.panelAsks = await panel.page.run(field);
const beforeCancel = await counts();
await press(panel.page, "Cancel");
await wait(500);
out.panelCancelled = { state: await stateOf(guide.id), written: (await counts()).map((value, i) => value - beforeCancel[i]) };
await browser.closeTab(panel.target.id);

// Emptying the box means the default.
await shortcut(guide, "Made-up statement");
await reached(guide.id, "asking");
panel = await panelFor(guide);
await until(() => panel.page.run(`Boolean(${field})`), "the question in the panel");
await panel.page.run("document.getElementById('ask-name').value = '   '; 1");
await panel.page.press("Enter");
out.blank = await seen((await reached(guide.id, "saved", "error")).noteId);
await browser.closeTab(panel.target.id);

// Selected text whose first save fails: trying again sends the same text under the same name.
await rightClick(guide, "Made-up statement", { menuItemId: "kaal-save", selectionText: "MADE-UP SELECTED WORDS" });
await reached(guide.id, "asking");
await sw.run(`chrome.storage.local.set({ token: "kaal_made_up_token" })`);
panel = await panelFor(guide);
await until(() => panel.page.run(`Boolean(${field})`), "the question in the panel");
await panel.page.send("Input.insertText", { text: "Only these words" });
await panel.page.press("Enter");
const failed = await reached(guide.id, "error");
await sw.run(`chrome.storage.local.set({ token: ${JSON.stringify(token)} })`);
out.failed = { name: failed.name, selectionText: failed.selectionText, message: failed.message };
// A token Kaal refuses is mended in the settings; another failure offers "Try again" itself.
await sw.run(`chrome.storage.session.set({ "tab:${guide.id}": ${JSON.stringify({ ...failed, settings: false, at: Date.now() })} })`);
await until(() => panel.page.run("[...document.querySelectorAll('button')].some((b) => b.textContent === 'Try again')"), "Try again");
await press(panel.page, "Try again");
const again = await reached(guide.id, "saved");
const words = await noteOf(again.noteId);
out.again = { title: words.title, files: words.attachments.length, holdsTheWords: words.body.includes("MADE-UP SELECTED WORDS"), kept: Object.keys(again).filter((key) => ["name", "selectionText"].includes(key)) };
await browser.closeTab(panel.target.id);

// The page goes elsewhere while its name is being typed: nothing else is saved in its place.
const moving = await openPage("wide.html");
await shortcut(moving, "Made-up statement");
await reached(moving.id, "asking");
panel = await panelFor(moving);
await until(() => panel.page.run(`Boolean(${field})`), "the question in the panel");
await moving.page.run(`location.href = ${JSON.stringify(`${SITE}/framed.html`)}; 1`);
await wait(1000);
const beforeMoved = await counts();
await panel.page.press("Enter");
const moved = await reached(moving.id, "saved", "error");
out.moved = { stage: moved.stage, message: moved.message, written: (await counts()).map((value, i) => value - beforeMoved[i]) };
await browser.closeTab(panel.target.id);

// A temporary PDF whose tab turns to another one: its address is never kept, and the change is still noticed.
const maker = await openPage("wide.html");
const makeBlob = () => maker.page.run("fetch('/statement.pdf').then(r => r.blob()).then(b => URL.createObjectURL(b))");
const [one, two] = [await makeBlob(), await makeBlob()];
const viewer = { ...(await browser.newTab(one)), url: one };
await wait(800);
viewer.id = await newestTab();
// Chrome withholds such a tab's address and title from the extension, even from the shortcut.
viewer.url = undefined;
await shortcut(viewer);
const held = await reached(viewer.id, "asking");
out.blobAsked = { name: held.name, keepsTheAddress: JSON.stringify(held).includes(one.split("/").pop()) };
panel = await panelFor(viewer);
await until(() => panel.page.run(`Boolean(${field})`), "the question in the panel");
const beforeBlob = await counts();
await viewer.page.send("Page.navigate", { url: two });
const swapped = await reached(viewer.id, "saved", "error");
await panel.page.press("Enter");
await wait(500);
out.blobMoved = { stage: swapped.stage, message: swapped.message, written: (await counts()).map((value, i) => value - beforeBlob[i]) };
await browser.closeTab(panel.target.id);
await shortcut({ ...viewer, url: two }, two);   // nor is it kept where Chrome does tell it
const told = await reached(viewer.id, "asking");
out.blobTold = JSON.stringify(told).includes(two.split("/").pop());
panel = await panelFor(viewer);
await until(() => panel.page.run(`Boolean(${field})`), "the question in the panel");
await panel.page.press("Enter");
const pdf = await reached(viewer.id, "saved", "error");
out.blobSaved = { stage: pdf.stage, message: pdf.message || null, ...(pdf.noteId ? { title: (await noteOf(pdf.noteId)).title } : {}) };
await browser.closeTab(panel.target.id);

// --- receipts never ask: not from the right-click entry, nor from the shortcut on a site receipts were saved from
const clinic = await openPage("receipt.html");
const beforeReceipts = await counts();
await rightClick(clinic, "Lakeside Dental", { menuItemId: "kaal-save-receipt" });
const stages = new Set();
const receipt = await until(async () => { const state = await stateOf(clinic.id); if (state) stages.add(state.stage); return state && ["review", "error"].includes(state.stage) ? state : null; }, "the receipt", 60000);
await until(() => sw.run("chrome.storage.local.get('receiptSites').then(s => (s.receiptSites || []).includes('127.0.0.1'))"), "the site to be remembered");
await shortcut(clinic, "Lakeside Dental");
await until(async () => { const state = await stateOf(clinic.id); stages.add(state.stage); return state.stage === "review" && state.noteId !== receipt.noteId; }, "the second receipt", 60000);
out.receipts = { asked: stages.has("asking"), written: (await counts()).map((value, i) => value - beforeReceipts[i]) };

// A page Chrome will not let anyone save is refused at once, without a question.
await sw.run(`chrome.commands.onCommand.dispatch("save", { id: ${clinic.id}, url: "chrome://settings/", title: "Settings" }); 1`);
out.refused = (await reached(clinic.id, "error", "asking")).stage;
process.stdout.write(JSON.stringify(out, null, 2), () => process.exit(0));
