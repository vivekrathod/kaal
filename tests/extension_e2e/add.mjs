// Adding a page to a note that exists: finding the note, picking it, and what Kaal then holds; and
// what is said when it goes wrong. tests/test_extension_e2e.py checks what this prints.
import { Browser, Page, wait, until } from "./cdp.mjs";

const { E2E_KAAL: KAAL, E2E_SITE: SITE, E2E_TOKEN: token, E2E_DEBUG_PORT: debugPort, E2E_EXTENSION_ID: extensionId } = process.env;
const browser = new Browser(Number(debugPort));
const EXT = `chrome-extension://${extensionId}`;
const headers = { Authorization: `Bearer ${token}` };
const out = {};
let looking = null;
const failed = async (error) => {
  console.log(JSON.stringify(out, null, 2));
  console.log("FAILED:", error.message);
  try { console.log("window:", await looking.run("document.body.innerText.slice(0, 600)")); } catch {}
  try { console.log("state:", JSON.stringify(await sw.run("chrome.storage.session.get(null)"))); } catch {}
  process.exit(1);
};
process.on("unhandledRejection", failed);
process.on("uncaughtException", failed);
const api = async (path, json) => (await fetch(KAAL + path, json ? { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify(json) } : { headers })).json();
const make = async (title, body) => (await api("/v1/library/notes", { title, body })).result.note.id;
const noteOf = async (id) => (await api(`/v1/library/notes/${id}`)).result.note;
const total = async () => (await api("/v1/library/notes?limit=1")).meta.total;

const settings = await browser.newTab(`${EXT}/options.html`);
await until(() => settings.page.run("typeof chrome !== 'undefined' && Boolean(chrome.runtime && chrome.runtime.id)"), "an extension page");
await settings.page.run(`chrome.storage.local.set({ server: ${JSON.stringify(KAAL)}, token: ${JSON.stringify(token)} }).then(() => chrome.runtime.sendMessage({ action: 'count' })).then(() => 1, () => 1)`);
const worker = await until(async () => (await browser.targets()).find((t) => t.type === "service_worker" && t.url === `${EXT}/background.js`), "the worker");
const sw = await new Page(worker.webSocketDebuggerUrl).open();
await browser.closeTab(settings.target.id);

// Notes to choose among. Kaal keeps times to the second, so the one wanted last is made last.
for (let i = 1; i <= 8; i++) await make(`Made-up note ${i}`, "Nothing much.\n");
const hidden = await make("Made-up boiler, thrown away", "x\n");
await api(`/v1/library/notes/${hidden}/trash`, {});
await wait(1100);
const inText = await make("Household papers", "The zebra is on the second line.\n");
const boiler = await make("Made-up boiler", "First line.\n");
const before = await total();

const shown = await browser.newTab(`${SITE}/wide.html`);
await wait(400);
const tabId = await sw.run("chrome.tabs.query({}).then(tabs => Math.max(...tabs.map(tab => tab.id)))");
const url = `${SITE}/wide.html`;
const stateOf = () => sw.run(`chrome.storage.session.get("tab:${tabId}").then(s => s["tab:${tabId}"] || null)`);
const reached = (after, ...stages) => until(async () => { const state = await stateOf(); return state && state.at > after && stages.includes(state.stage) ? state : null; }, stages.join(" or "), 60000);
const now = () => sw.run("Date.now()");
const rows = (page) => page.run("[...document.querySelectorAll('#ask-found [role=option]')].map((row) => ({ title: row.querySelector('.row-title').textContent, about: row.querySelector('.row-sub').textContent, active: row.getAttribute('aria-selected') === 'true' }))");
const told = (page) => page.run("document.getElementById('ask-told').textContent");
const showing = (page, selector) => page.run(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); return Boolean(e && e.getBoundingClientRect().width); })()`);
const focused = (page) => page.run("document.activeElement.id");
const press = (page, label) => page.run(`[...document.querySelectorAll('button')].find((b) => b.textContent === ${JSON.stringify(label)}).click(); 1`);
const type = async (page, text) => { await page.run("document.getElementById('ask-find').select(); 1"); await page.send("Input.insertText", { text }); };
const listed = (page, check, what) => until(async () => { const found = await rows(page); return check(found) ? found : null; }, what);

const openPopup = async () => {
  const popup = await browser.newTab(`${EXT}/popup.html?tab=${tabId}&url=${encodeURIComponent(url)}&title=${encodeURIComponent("Made-up statement")}`);
  looking = popup.page;
  await until(() => popup.page.run("!document.getElementById('regular').hidden && !document.getElementById('regular').disabled"), "popup buttons");
  await popup.page.click("#regular");
  await until(async () => await focused(popup.page) === "ask-name", "the name to be asked for");
  return popup;
};

// --- the popup: a new note unless told otherwise, then the notes changed last
let popup = await openPopup();
let page = popup.page;
out.startsWithNew = { pressed: await page.run("[...document.querySelectorAll('.ask .segment')].map((b) => `${b.textContent}:${b.getAttribute('aria-pressed')}`)"), finding: await showing(page, "#ask-find") };
await page.click("#ask-add");
out.recent = await listed(page, (found) => found.length > 0, "the notes changed last");
out.opened = { focus: await focused(page), canSave: await page.run("!document.querySelector('.ask button[type=submit]').disabled"), naming: await showing(page, "#ask-name") };

// Words in the text find a note too, and the list says so without quoting them.
await type(page, "zebra");
out.byText = await listed(page, (found) => found.length === 1, "the note found by its text");
out.quotes = await page.run("document.body.innerText.includes('second line')");
await type(page, "made-up boiler");
out.byTitle = (await listed(page, (found) => found.length === 1 && found[0].title === "Made-up boiler", "the boiler note")).map((row) => row.title);
await type(page, "no such words");
out.none = await until(async () => (await rows(page)).length === 0 && !(await told(page)).startsWith("Searching") ? told(page) : "", "nothing found");

// An answer that comes late does not replace a newer one, and Enter picks nothing while waiting.
await page.run(`window.realFetch = window.fetch; window.fetch = async (...args) => { if (String(args[1] && args[1].body).includes("zebra")) await new Promise((r) => setTimeout(r, 1500)); return window.realFetch(...args); }; 1`);
await type(page, "zebra");
await wait(500);
out.searching = await told(page);
await page.press("Enter");
out.pickedNothing = await focused(page) === "ask-find" && !(await showing(page, "#ask-picked"));
await type(page, "made-up note");
await listed(page, (found) => found.length === 8, "the newer answer");
await wait(1600);
out.latestWins = (await rows(page)).every((row) => row.title.startsWith("Made-up note"));

// Arrow keys and Enter pick; Enter again saves, under the page's title as its heading.
await type(page, "boiler");
await listed(page, (found) => found.length === 1, "the boiler note");
await type(page, "made-up");
await listed(page, (found) => found.length === 8 && found[0].active, "the first of several");
await page.press("ArrowDown");
await page.press("ArrowDown");
await page.press("ArrowUp");
const second = (await rows(page)).findIndex((row) => row.active);
await type(page, "boiler");
await listed(page, (found) => found.length === 1 && found[0].active, "the boiler note again");
await page.press("Enter");
out.picked = { arrows: second, text: await page.run("document.getElementById('ask-picked').textContent"), focus: await focused(page), heading: await page.run("document.getElementById('ask-name').value"), label: await page.run("document.querySelector('label[for=ask-name]').textContent") };
out.beforeSave = { state: await stateOf(), body: (await noteOf(boiler)).body };
let since = await now();
await page.press("Enter");
const first = await reached(since, "saved", "error");
let note = await noteOf(boiler);
out.added = { stage: first.stage, same: first.noteId === boiler, kept: Object.keys(first).filter((key) => ["name", "into", "selectionText"].includes(key)), body: note.body, title: note.title, files: note.attachments.map((file) => file.name), fileId: note.attachments[0].id, made: await total() - before };
out.said = await until(() => page.run("(() => { const n = document.querySelector('#status .notice'); return n && n.textContent.startsWith('Added') ? n.textContent : ''; })()"), "what the popup says");
const pdf = new Uint8Array(await (await fetch(`${KAAL}/v1/notes/${boiler}/attachments/${note.attachments[0].id}/content`, { headers })).arrayBuffer());
out.isPdf = new TextDecoder("latin1").decode(pdf.slice(0, 5)) === "%PDF-";
await browser.closeTab(popup.target.id);

// The note just added to is first; changing one's mind goes back to a new note.
popup = await openPopup();
page = popup.page;
await page.click("#ask-add");
out.firstNow = (await listed(page, (found) => found.length === 8, "the notes changed last"))[0];
await page.press("Enter");
await press(page, "Change");
out.changed = { focus: await focused(page), picked: await showing(page, "#ask-picked"), canSave: await page.run("!document.querySelector('.ask button[type=submit]').disabled") };
await page.click("#ask-new");
since = await now();
await page.press("Enter");
const fresh = await reached(since, "saved", "error");
out.newAfterAll = { stage: fresh.stage, other: fresh.noteId !== boiler, made: await total() - before };
await browser.closeTab(popup.target.id);

// --- the side panel: selected text goes in too, and a failed save is repeated into the same note
const select = async (text) => {
  await sw.run(`chrome.contextMenus.onClicked.dispatch({ menuItemId: "kaal-save", selectionText: ${JSON.stringify(text)} }, ${JSON.stringify({ id: tabId, url, title: "Made-up statement" })}); 1`);
  await until(async () => (await stateOf())?.stage === "asking", "the question");
  const panel = await browser.newTab(`${EXT}/panel.html?tab=${tabId}`);
  looking = panel.page;
  await until(() => showing(panel.page, "#ask-add"), "the question in the panel");
  await panel.page.click("#ask-add");
  await type(panel.page, "boiler");
  await listed(panel.page, (found) => found.length === 1 && found[0].active, "the boiler note in the panel");
  await panel.page.press("Enter");
  await until(async () => await focused(panel.page) === "ask-name", "the heading");
  return panel;
};
// `kind`: "refused" never reaches Kaal and is answered as given; "dropped" reaches it, and the answer is lost.
const meddle = (code) => sw.run(`self.realFetch ||= self.fetch; self.asked = 0; self.fetch = async (...args) => { if (!/\\/library\\/notes\\/.*\\/captures/.test(String(args[0]))) return self.realFetch(...args); self.asked += 1; ${code} }; 1`);
const mend = () => sw.run("self.fetch = self.realFetch; 1");
const count = async (text) => (await noteOf(boiler)).body.split(text).length - 1;
const saveIt = async (panel) => { const at = await now(); await panel.page.press("Enter"); return reached(at, "saved", "error"); };

let panel = await select("CHOSEN WORDS");
await meddle(`return new Response(JSON.stringify({ error: "Made-up trouble.", kind: "invalid" }), { status: 400 });`);
const refused = await saveIt(panel);
out.refused = { message: refused.message, into: refused.into && refused.into.title, text: refused.selectionText };
await mend();
await until(() => panel.page.run("[...document.querySelectorAll('button')].some((b) => b.textContent === 'Try again')"), "Try again");
since = await now();
await press(panel.page, "Try again");
const again = await reached(since, "saved", "error");
note = await noteOf(boiler);
out.again = { stage: again.stage, same: again.noteId === boiler, times: await count("CHOSEN WORDS"), last: note.body.trimEnd().endsWith("CHOSEN WORDS"), files: note.attachments.length };
out.panelSaid = await until(() => panel.page.run("(() => { const n = document.querySelector('.notice'); return n && n.textContent.startsWith('Added') ? n.textContent : ''; })()"), "what the panel says");
await browser.closeTab(panel.target.id);

// The answer is lost on the way back: Kaal has added it, and it is not sent a second time.
panel = await select("LOST ANSWER");
await meddle(`await self.realFetch(...args); throw new TypeError("made-up dropped connection");`);
const lost = await saveIt(panel);
await wait(1000);
out.lost = { message: lost.message, hint: lost.hint, asked: await sw.run("self.asked"), times: await count("LOST ANSWER") };
out.lostLink = await until(() => panel.page.run("(() => { const a = [...document.querySelectorAll('a')].find((a) => a.textContent === 'Open in Kaal'); return a ? a.href : ''; })()"), "a link to the note") === `${KAAL}/#/note/${boiler}`;
await browser.closeTab(panel.target.id);

// A Kaal from before this was possible. Nothing is saved, and no new note is made instead.
panel = await select("OLD SERVER");
const made = await total();
await meddle(`return new Response(JSON.stringify({ error: "Not Found", kind: "not_found" }), { status: 404 });`);
const old = await saveIt(panel);
out.old = { message: old.message, retry: await until(() => panel.page.run("document.querySelector('.notice.error') ? [...document.querySelectorAll('button')].map((b) => b.textContent) : null"), "the old server's answer"), made: await total() - made };
await mend();
await browser.closeTab(panel.target.id);

// The note is thrown away between picking it and saving.
panel = await select("TOO LATE");
await api(`/v1/library/notes/${boiler}/trash`, {});
const left = await total();
const late = await saveIt(panel);
out.late = { stage: late.stage, times: await count("TOO LATE"), made: await total() - left };
out.inText = inText.length === 12;
process.stdout.write(JSON.stringify(out, null, 2), () => process.exit(0));
