// Exercise the popup in Chrome; the ordinary-page test also exercises both save buttons.
import { execFileSync } from "node:child_process";
import { Browser, Page, until } from "./cdp.mjs";
const { E2E_KAAL: KAAL, E2E_SITE: SITE, E2E_TOKEN: token, E2E_DEBUG_PORT: port, E2E_EXTENSION_ID: id } = process.env;
const browser = new Browser(Number(port));
const ext = `chrome-extension://${id}`;
const headers = { Authorization: `Bearer ${token}` };
const total = async (path) => (await (await fetch(KAAL + path, { headers })).json()).meta.total;
const counts = () => Promise.all([total("/v1/library/notes?limit=1"), total("/v1/medical/receipts?limit=1")]);
const before = await counts();
const setup = await browser.newTab(`${ext}/options.html`);
await setup.page.run(`chrome.storage.local.set({ server: ${JSON.stringify(KAAL)}, token: ${JSON.stringify(token)}, receiptSites: ['127.0.0.1'] })`);
const address = `${SITE}/receipt.html`;
await browser.newTab(address);
const tabId = await setup.page.run("chrome.tabs.query({}).then(tabs => Math.max(...tabs.map(t => t.id)))");
await browser.closeTab(setup.target.id);
let popup;
if (process.env.KAAL_E2E_ACTION === "1") {
  // Under Xvfb send the real shortcut to the isolated Chrome window. This opens the
  // browser's action popup (no test URL or injected tab metadata).
  const win = execFileSync("xdotool", ["search", "--onlyvisible", "--name", "Lakeside Dental"], { encoding: "utf8" }).trim().split("\n")[0];
  execFileSync("xdotool", ["windowfocus", "--sync", win, "key", "--clearmodifiers", "alt+shift+k"]);
  const target = await until(async () => (await browser.targets()).find(t => t.url === `${ext}/popup.html`), "real action popup");
  popup = { target, page: await new Page(target.webSocketDebuggerUrl).open() };
} else {
  popup = await browser.newTab(`${ext}/popup.html?tab=${tabId}&url=${encodeURIComponent(address)}`);
}
await until(() => popup.page.run("!document.querySelector('#regular').hidden"), "both popup choices");
const buttons = await popup.page.run(`(() => {
  const a = document.querySelector('#medical'), b = document.querySelector('#regular');
  return { labels: [a.textContent, b.textContent], sameStyle: a.className === b.className,
    bothVisible: [a, b].every(el => el.getBoundingClientRect().width > 0 && !el.disabled),
    hasAutofocus: [a, b].some(el => el.autofocus || document.activeElement === el) };
})()`);
const hasState = await popup.page.run(`chrome.storage.session.get('tab:${tabId}').then(s => Boolean(s['tab:${tabId}']))`);
const [notes, receipts] = (await counts()).map((value, i) => value - before[i]);
console.log(JSON.stringify({ ...buttons, beforeChoice: { notes, receipts, hasState } }));
process.exit(0);
