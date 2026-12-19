// A first-party blob created in the fixture tab, then shown by Chrome's native PDF viewer.
import { execFileSync } from "node:child_process";
import { Browser, Page, until } from "./cdp.mjs";
const { E2E_KAAL: KAAL, E2E_SITE: SITE, E2E_TOKEN: token, E2E_DEBUG_PORT: port, E2E_EXTENSION_ID: id, E2E_VISIBILITY: visibility } = process.env;
const browser = new Browser(Number(port));
const ext = `chrome-extension://${id}`;
const headers = { Authorization: `Bearer ${token}` };
const total = async (path) => (await (await fetch(KAAL + path, { headers })).json()).meta.total;
const counts = () => Promise.all([total("/v1/library/notes?limit=1"), total("/v1/medical/receipts?limit=1")]);
const before = await counts();
const setup = await browser.newTab(`${ext}/options.html`);
await setup.page.run(`chrome.storage.local.set({ server: ${JSON.stringify(KAAL)}, token: ${JSON.stringify(token)} })`);
await setup.page.run("chrome.runtime.sendMessage({action:'count'})");
const worker = await until(async () => (await browser.targets()).find(t => t.type === "service_worker" && t.url === `${ext}/background.js`), "extension worker");
const sw = await new Page(worker.webSocketDebuggerUrl).open();
const creator = await browser.newTab(`${SITE}/receipt.html`);
const blob = await creator.page.run("fetch('/statement.pdf').then(r => r.blob()).then(b => URL.createObjectURL(b))");
const native = await browser.newTab(blob);
const mime = await until(() => native.page.run("document.contentType === 'application/pdf' && document.contentType"), "native PDF document");
const documentLoader = async () => (await native.page.send("Page.getFrameTree")).frameTree.frame.loaderId;
const originalLoader = await documentLoader();
const tabId = await sw.run("chrome.tabs.query({}).then(tabs => Math.max(...tabs.map(t => t.id)))");
const exposedWithoutGesture = await sw.run(`chrome.tabs.get(${tabId}).then(t => Boolean(t.url))`);
const expected = Buffer.from(await (await fetch(`${SITE}/statement.pdf`)).arrayBuffer());
let urlAtAction = null;
if (process.env.KAAL_E2E_ACTION === "1") {
  const win = execFileSync("xdotool", ["search", "--onlyvisible", "--name", "Chrome"], { encoding: "utf8" }).trim().split("\n")[0];
  await native.page.send("Page.bringToFront");
  execFileSync("xdotool", ["windowfocus", "--sync", win, "key", "--clearmodifiers", "alt+shift+k"]);
  const target = await until(async () => (await browser.targets()).find(t => t.url === `${ext}/popup.html`), "real action popup on the blob PDF");
  const popup = await new Page(target.webSocketDebuggerUrl).open();
  urlAtAction = await popup.run("chrome.tabs.query({active:true,lastFocusedWindow:true}).then(([tab]) => Boolean(tab?.url))");
  await until(() => popup.run("!document.querySelector('#medical').hidden"), "real blob capture choices");
  await popup.click("#medical").catch(() => {});   // a successful panel open closes the popup
  await until(() => sw.run(`chrome.storage.session.get('tab:${tabId}').then(s => ['review','error'].includes(s['tab:${tabId}']?.stage))`), "the toolbar capture to settle");
} else {
  if (visibility === "revoked") await creator.page.run(`URL.revokeObjectURL(${JSON.stringify(blob)})`);
  // Make another tab active: the save must still use the native viewer’s tab ID.
  await browser.newTab(`${SITE}/wide.html`);
  const address = visibility === "hidden" ? "" : visibility === "stale" ? `${SITE}/receipt.html` : blob;
  await setup.page.run(`chrome.runtime.sendMessage({action:'save', mode:'medical', tabId:${tabId}, url:${JSON.stringify(address)}, title:${JSON.stringify(blob)}})`);
}
const panel = await browser.newTab(`${ext}/panel.html?tab=${tabId}`);
const text = await until(() => panel.page.run("document.querySelector('#panel .notice, #panel .review-fields')?.textContent"), "capture result in the panel");
const status = await sw.run(`chrome.storage.session.get('tab:${tabId}').then(s => s['tab:${tabId}'])`);
const reply = { stage: status.stage, mode: status.mode, fallback: status.fallback || null, site: Boolean(status.site),
  again: Boolean(status.again), persistedBlob: JSON.stringify(status).includes(blob), message: status.message };
const delta = (await counts()).map((value, i) => value - before[i]);
const hostAccess = await sw.run("chrome.permissions.getAll().then(all => all.origins)");
const body = await panel.page.run("document.getElementById('panel').innerText");
const retry = /Try again|Load it again|Let Kaal fetch/.test(body);
const reissued = (await browser.targets()).find(t => t.id === native.target.id)?.url !== blob || (await documentLoader()) !== originalLoader;
let attachment = null;
if (status.noteId) {
  const record = await (await fetch(`${KAAL}/v1/medical/receipts/${status.noteId}`, { headers })).json();
  const file = record.result.note.attachments[0];
  const original = await fetch(`${KAAL}/v1/medical/receipts/${status.noteId}/attachments/${file.id}/content`, { headers });
  attachment = {exact: original.ok && Buffer.from(await original.arrayBuffer()).equals(expected),
    hasBlobProvenance: JSON.stringify(record.result.note).includes(blob), name: file.name};
}
console.log(JSON.stringify({ viewer: { navigation: native.target.url === blob, mime }, exposedWithoutGesture, urlAtAction,
  reply, panel: body || text, retry, reissued, delta, hostAccess, attachment }));
process.exit(0);
