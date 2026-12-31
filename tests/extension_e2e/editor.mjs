// Kaal's own web editor, open on a note while something else adds to that note: what was added is
// not written over, and what was typed is not lost. tests/test_extension_e2e.py checks what this prints.
import { Browser, until } from "./cdp.mjs";

const { E2E_KAAL: KAAL, E2E_TOKEN: token, E2E_DEBUG_PORT: debugPort, E2E_LOGIN: login, E2E_PASSWORD: password } = process.env;
const browser = new Browser(Number(debugPort));
const out = {};
let page = null;
const failed = async (error) => {
  console.log(JSON.stringify(out, null, 2));
  console.log("FAILED:", error.message);
  try { console.log("window:", await page.run("location.href + ' | ' + document.body.innerText.slice(0, 600)")); } catch {}
  process.exit(1);
};
process.on("unhandledRejection", failed);
process.on("uncaughtException", failed);

({ page } = await browser.newTab(`${KAAL}/`));
await until(() => page.run("Boolean(document.getElementById('password'))"), "the sign-in form");
await page.run(`document.getElementById('login').value = ${JSON.stringify(login)}; document.getElementById('password').value = ${JSON.stringify(password)}; document.querySelector('form').requestSubmit(); 1`);
await until(() => page.run("Boolean(document.querySelector('.bar'))"), "the web app");
// Requests of the page's own, as another tab signed in as the same person would make them.
const api = (method, path, json) => page.run(`fetch(${JSON.stringify(path)}, { method: ${JSON.stringify(method)}, headers: { "Content-Type": "application/json", "X-Kaal-Request": "1" }, body: ${json ? JSON.stringify(JSON.stringify(json)) : "undefined"} }).then((r) => r.json()).then((d) => d.result)`);
const note = (await api("POST", "/v1/library/notes", { title: "Made-up boiler", body: "First line.\n" })).note.id;
const append = (text) => api("POST", `/v1/library/notes/${note}/captures/text`, { text, title: "From Chrome" });
const body = async () => (await api("GET", `/v1/library/notes/${note}`)).note.body;
const edit = async () => {
  await page.run(`location.hash = "#/note/${note}"; 1`);
  await until(() => page.run("document.querySelector('main h1') && document.querySelector('main h1').textContent === 'Made-up boiler'"), "the note");
  await page.run(`location.hash = "#/note/${note}/edit"; 1`);
  await until(() => page.run("Boolean(document.getElementById('note-body')) && document.getElementById('note-body').value !== ''"), "the editor");
};
const type = (text) => page.run(`document.getElementById("note-body").value += ${JSON.stringify(text)}; 1`);
const save = () => page.run("document.querySelector('form.card').requestSubmit(); 1");
const saved = () => until(() => page.run(`location.hash === "#/note/${note}"`), "the note after saving");
const refused = () => until(() => page.run("(() => { const n = document.querySelector('form .notice.error'); return n && !document.querySelector('form.card button[type=submit]').disabled ? n.textContent : ''; })()"), "the refusal");

// Nothing else touched the note: it saves as ever, twice in a row.
await edit();
await type("Typed once.\n");
await save();
await saved();
out.plain = await body();

// Something was added after the note was opened.
await edit();
await append("ADDED MEANWHILE");
await type("Typed later.\n");
await save();
out.told = await refused();
out.offers = await page.run("[...document.querySelectorAll('form .stale .button')].map((b) => b.textContent)");
out.current = await page.run("(() => { const a = document.querySelector('form .stale a'); return { href: a.getAttribute('href'), target: a.target }; })()");
out.typedKept = await page.run("document.getElementById('note-body').value");
out.notOverwritten = await body();
// Saving again asks again: only the button that says so writes over the other version.
await save();
await refused();
out.stillThere = (await body()).includes("ADDED MEANWHILE");
await page.run("[...document.querySelectorAll('form .stale button')].find((b) => b.textContent === 'Save mine anyway').click(); 1");
await saved();
out.mine = await body();
process.stdout.write(JSON.stringify(out, null, 2), () => process.exit(0));
