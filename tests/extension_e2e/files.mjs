// Where a note's own page shows its PDFs: pages saved from Chrome are together under "Files", oldest
// first, whether they began the note or were added to it. tests/test_extension_e2e.py checks what this prints.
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
const send = (path, name, fields = {}) => page.run(`(() => {
  const form = new FormData();
  form.append("file", new File([Uint8Array.from(atob(${JSON.stringify(process.env.E2E_PDF)}), (c) => c.charCodeAt(0))], ${JSON.stringify(name)}, { type: "application/pdf" }));
  for (const [key, value] of Object.entries(${JSON.stringify(fields)})) form.append(key, value);
  return fetch(${JSON.stringify(path)}, { method: "POST", headers: { "X-Kaal-Request": "1" }, body: form }).then((r) => r.json()).then((d) => d.result);
})()`);
const look = async (id, title) => {
  await page.run(`location.hash = "#/note/${id}"; 1`);
  await until(() => page.run(`document.querySelector("main h1") && document.querySelector("main h1").textContent === ${JSON.stringify(title)}`), title);
  return page.run(`(() => {
    const names = (root) => [...root.querySelectorAll(".file-cards img.file-page")].map((i) => i.alt.replace("First page of ", ""));
    const text = document.querySelector("main .markdown");
    const heading = [...document.querySelectorAll("main article > div > h2")].find((h) => /^Files?$/.test(h.textContent) && !text.contains(h));
    return { inText: names(text), links: [...text.querySelectorAll("a.pdf-link")].map((a) => a.textContent),
      heading: heading ? heading.textContent : "", under: heading ? names(heading.parentNode) : [] };
  })()`);
};

const first = await send("/v1/captures", "First page.pdf", { title: "Made-up trip", source_url: "https://example.org/first" });
const trip = first.id || first.note.id;
await send(`/v1/library/notes/${trip}/captures`, "Second page.pdf", { title: "Second page", source_url: "https://example.org/second" });
out.captured = await look(trip, "Made-up trip");

// A PDF a person put in the text themselves stays where they put it.
const placed = (await api("POST", "/v1/library/notes", { title: "Made-up manual", body: "Text.\n" })).note.id;
const file = await send(`/v1/library/notes/${placed}/attachments`, "Manual.pdf");
await api("PUT", `/v1/library/notes/${placed}`, { title: "Made-up manual", body: `Text.\n\n[Manual.pdf](attachment:${file.attachment.id})\n` });
out.placed = await look(placed, "Made-up manual");
process.stdout.write(JSON.stringify(out, null, 2), () => process.exit(0));
