"""The Chrome extension is plain files; these tests guard what it may do and what it shares with the web app."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "chrome-extension"
WEB = ROOT / "kaal" / "web"
OWN_SCRIPTS = sorted(EXT.glob("*.js"))
PAGES = sorted(EXT.glob("*.html"))
SHARED = ("api.js", "ui.js", "app.css", "views/review.js")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def manifest():
    return json.loads((EXT / "manifest.json").read_text())


def test_the_extension_asks_for_what_it_uses_and_nothing_from_the_old_design():
    data = manifest()
    assert data["manifest_version"] == 3
    assert sorted(data["permissions"]) == ["activeTab", "alarms", "contextMenus", "debugger", "identity", "sidePanel", "storage"]
    # No access to any website: pages are read through the tab, and the server names the extension.
    assert "host_permissions" not in data and "optional_permissions" not in data
    # One site at a time may be granted, by the person, when a file cannot be read through the tab.
    # Asked for one site at a time when a file needs it, and for this computer's files when one is saved.
    assert data["optional_host_permissions"] == ["*://*/*", "file:///*"]
    assert data["background"] == {"service_worker": "background.js", "type": "module"}
    assert data["action"]["default_popup"] == "popup.html" and data["options_ui"]["page"] == "options.html"
    assert set(data["commands"]) == {"_execute_action", "save"}
    assert "content_scripts" not in data and "externally_connectable" not in data and "content_security_policy" not in data
    everything = "\n".join(path.read_text() for path in [*OWN_SCRIPTS, *PAGES, EXT / "manifest.json"])
    for retired in ("nativeMessaging", "sendNativeMessage", "chrome.downloads", '"downloads"', "window.prompt", "inbox.html", "error.html"):
        assert retired not in everything, retired
    for gone in ("inbox.html", "inbox.js", "error.html", "error.js"):
        assert not (EXT / gone).exists(), gone
    assert not (ROOT / "bin" / "kaal-receipt-host.py").exists() and not (ROOT / "bin" / "install-chrome-receipt-capture.py").exists()


def test_the_side_panel_shares_the_web_apps_own_files():
    for name in SHARED:
        assert (EXT / "web" / name).read_bytes() == (WEB / name).read_bytes(), f"run bin/sync-extension-web.py: {name} differs"
    copied = sorted(str(path.relative_to(EXT / "web")) for path in (EXT / "web").rglob("*") if path.is_file())
    assert copied == sorted(SHARED)
    panel = (EXT / "panel.js").read_text()
    assert 'from "/web/views/review.js"' in panel and 'connect(server, token, state.vault || "")' in panel and "backLink: null" in panel


def test_shared_screens_never_point_a_picture_or_link_straight_at_the_server():
    # The extension has no sign-in cookie: a file must go through picture() or fileLink().
    review = (WEB / "views" / "review.js").read_text()
    assert "picture(previewUrl(" in review and "fileLink(original" in review
    assert not re.search(r"(src|href):\s*(previewUrl|originalUrl|original)\b", review)
    api = (WEB / "api.js").read_text()
    assert 'credentials: bearer ? "omit" : "same-origin"' in api


def test_pages_load_only_the_extensions_own_files_and_build_text_as_text():
    for page in PAGES:
        html = page.read_text()
        assert re.findall(r"<script(?![^>]*\bsrc=)", html) == [], page.name
        assert "<style" not in html and " style=" not in html and not re.search(r"\son\w+=", html), page.name
        for address in re.findall(r"""(?:src|href)="([^"]+)\"""", html):
            assert not re.match(r"(?:[a-z]+:)?//", address), f"{page.name} loads {address}"
            assert (EXT / address).is_file(), f"{page.name} refers to missing {address}"
    for script in [*OWN_SCRIPTS, *(EXT / "web").rglob("*.js")]:
        text = script.read_text()
        for risky in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function", "importScripts", "executeScript"):
            assert risky not in text, f"{script.name} uses {risky}"
        for imported in re.findall(r"""from\s+["']([^"']+)["']""", text):
            target = EXT / imported.lstrip("/") if imported.startswith("/") else script.parent / imported
            assert target.is_file(), f"{script.name} imports {imported}"


def test_every_request_the_worker_makes_is_in_the_published_api():
    spec = json.loads((ROOT / "docs" / "openapi.json").read_text())["paths"]
    worker = (EXT / "background.js").read_text()
    calls = [(method, re.sub(r"\$\{into\.id\}", "{note_id}", path)) for method, path in re.findall(r"""call\("([A-Z]+)",\s*["`]([^"`?]+)""", worker)]
    assert len(calls) == len(re.findall(r"""(?<!function )\bcall\(""", worker)), "every request is written out where this test can read it"
    assert sorted(set(calls)) == [("GET", "/v1/medical/receipts"), ("GET", "/v1/medical/sources"), ("GET", "/v1/session"), ("POST", "/v1/captures"), ("POST", "/v1/captures/text"),
                                  ("POST", "/v1/library/notes/{note_id}/captures"), ("POST", "/v1/library/notes/{note_id}/captures/text"), ("POST", "/v1/medical/receipts")]
    for method, path in calls:
        assert method.lower() in spec[path], (method, path)
    # Only the worker and the shared request layer talk to the server.
    for script in OWN_SCRIPTS:
        if script.name not in ("background.js", "fresh.js"):
            assert "fetch(" not in script.read_text(), f"{script.name} makes requests itself"
    # fresh.js only reads the extension's own manifest from its folder.
    fresh = (EXT / "fresh.js").read_text()
    assert fresh.count("fetch(") == 1 and 'fetch(chrome.runtime.getURL("manifest.json")' in fresh
    assert "Authorization: `Bearer ${token}`" in worker and 'credentials: "omit"' in worker
    # The worker's only requests are to Kaal; a site's file is read through the tab, not fetched with the person's sign-in.
    assert "Network.loadNetworkResource" in worker and "sender.id !== chrome.runtime.id" in worker
    # The only other request, a file fetched with the person's sign-in, happens after a check that they gave access to that site.
    # Two worker fetches plus the fixed, same-document blob read inside the selected tab.
    assert worker.count("fetch(") == 3 and "fetch(location.href," in worker and worker.count('credentials: "include"') == 1
    direct = worker[worker.index("async function fileFrom("):worker.index("function pageAsFile")]
    assert direct.index("chrome.permissions.contains({ origins: [`${site}/*`] })") < direct.index("fetchDirectly(address, title)")
    # A file on this computer cannot be read through a tab at all: the worker reads it itself, after
    # the same two checks, that Chrome allows this extension files and that the person let it.
    local = worker[worker.index("async function fileFromComputer("):worker.index("async function fileFrom(")]
    assert local.index("chrome.extension.isAllowedFileSchemeAccess()") < local.index("chrome.permissions.contains({ origins: [`${THIS_COMPUTER}/*`] })") < local.index("fetchDirectly(address, title)")
    assert worker.count("fetchDirectly(") == 3  # its definition and those two guarded calls
    assert "return fileFromComputer(page.url, page.title);" in worker
    # Access is asked for by the person pressing a button, for the one site named in the failure;
    # the popup also asks for this computer's files in the click that saves one.
    for page in ("panel.js", "popup.js"):
        assert "chrome.permissions.request({ origins: [`${state.site}/*`] })" in (EXT / page).read_text()
    assert "chrome.permissions.request({ origins: [`${THIS_COMPUTER}/*`] })" in (EXT / "popup.js").read_text()
    assert "permissions.request" not in worker
    # A grant covering every site, left over from an older version, is given up when the worker starts.
    assert "origins.filter(isBlanketAccess)" in worker and "chrome.permissions.remove({ origins: blanket })" in worker
    assert re.search(r"^dropBlanketAccess\(\);$", worker, flags=re.M)


def test_an_update_waiting_in_the_folder_is_offered_and_never_applied_by_itself():
    # Reloading is something the person does, by pressing the button the popup or settings page shows.
    fresh = (EXT / "fresh.js").read_text()
    assert fresh.count("chrome.runtime.reload()") == 1 and "export const finishUpdate = () => chrome.runtime.reload();" in fresh
    for name in ("popup.js", "options.js"):
        page = (EXT / name).read_text()
        assert "Finish updating" in page and "finishUpdate" in page and "runtime.reload" not in page, name
        assert not re.search(r"^\s*finishUpdate\(\)", page, flags=re.M), name
    for name in ("background.js", "panel.js"):
        text = (EXT / name).read_text()
        assert "runtime.reload" not in text and "finishUpdate" not in text, name
    # The one thing loaded again is a tab, by the debugger, when the person presses the button for it.
    assert (EXT / "background.js").read_text().count('command("Page.reload"') == 1 and 'await command("Page.reload");' in (EXT / "background.js").read_text()


def test_right_click_has_two_entries_and_the_panel_opens_with_the_click():
    worker = (EXT / "background.js").read_text()
    assert re.findall(r"contextMenus\.create\(\{[^}]*title: \"([^\"]+)\"", worker) == ["Save to Kaal…", "Save as medical receipt"]
    # Chrome only opens the side panel in the same turn as the click, so it must come before the save or the question.
    handler = worker[worker.index("chrome.contextMenus.onClicked"):worker.index("chrome.commands.onCommand")]
    assert handler.index("openPanel(tab)") < handler.index('save(tab, "medical"') and handler.index("openPanelAfresh(tab)") < handler.index("ask(tab")
    opener = worker[worker.index("function openPanel"):worker.index("// --- menus")]
    assert "await" not in opener


def test_a_note_is_named_before_it_is_saved_and_a_receipt_never_asks():
    worker, popup, panel, asking = ((EXT / name).read_text() for name in ("background.js", "popup.js", "panel.js", "ask.js"))
    menus = worker[worker.index("chrome.contextMenus.onClicked"):worker.index("chrome.commands.onCommand")]
    shortcut = worker[worker.index("chrome.commands.onCommand"):worker.index("chrome.tabs.onRemoved")]
    # The keyboard focus stays on the page when the panel is already open, so the panel is opened afresh, first.
    assert shortcut.index("openPanelAfresh(tab)") < shortcut.index('save(tab, "medical")') < shortcut.index("ask(tab)")
    assert menus.count("ask(tab") == 1 and "MENU_MEDICAL" in menus
    asks = worker[worker.index("async function ask("):worker.index("// Earlier versions held access")]
    # Asking reads nothing from the page and sends nothing to Kaal.
    for busy in ("withDebugger", "pageAsFile", "linkAsFile", "chrome.debugger", 'call("'):
        assert busy not in asks, busy
    # Both screens show the one form, and both know the stage at which a name is being asked for.
    assert 'from "./ask.js"' in popup and 'from "/ask.js"' in panel
    assert 'state.stage === "asking"' in popup and 'state.stage === "asking"' in panel
    for risky in ("fetch(", "chrome.", "sendMessage"):
        assert risky not in asking, f"ask.js only asks: {risky}"
    # The name and the selected text are let go of once the save is done.
    done = worker[worker.index('stage: mode === "medical" ? "review" : "saved"'):]
    assert "selectionText" not in done[:done.index("\n")] and "name" not in done[:done.index("\n")]


@needs_node
@pytest.mark.parametrize("script", OWN_SCRIPTS, ids=lambda path: path.name)
def test_scripts_parse(script, tmp_path):
    module = tmp_path / (script.stem + ".mjs")
    module.write_text(script.read_text())
    done = subprocess.run(["node", "--check", str(module)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def run_node(tmp_path, source):
    shutil.copyfile(EXT / "lib.js", tmp_path / "lib.mjs")
    shutil.copyfile(WEB / "api.js", tmp_path / "api.mjs")
    (tmp_path / "case.mjs").write_text(source)
    done = subprocess.run(["node", str(tmp_path / "case.mjs")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@needs_node
def test_the_main_button_follows_the_site_and_addresses_are_checked(tmp_path):
    out = run_node(tmp_path, """
import * as lib from "./lib.mjs";
const sites = lib.rememberSite("https://www.portal.example.org/pay?x=1", ["old.example.com"]);
console.log(JSON.stringify({
  sites,
  again: lib.rememberSite("https://portal.example.org/other", sites),
  ignored: lib.rememberSite("chrome://settings", sites),
  modes: ["https://portal.example.org/receipt/9", "https://news.example.com/", "chrome://extensions", ""].map((address) => lib.chooseMode(address, sites)),
  servers: ["kaal.example.ts.net", " https://kaal.example.ts.net/web/ ", "http://localhost:8765/", "localhost:8765", "http://kaal.example.ts.net",
            "ftp://kaal.example.ts.net", "https://user:pw@kaal.example.ts.net", "javascript:alert(1)", ""].map(lib.normaliseServer),
  pdf: ["https://a.example/x/Bill.PDF?download=1", "https://a.example/bill", "not an address"].map(lib.looksLikePdf),
  blocked: ["chrome://extensions", "about:blank", "https://chromewebstore.google.com/detail/x", "https://a.example/", "file:///Users/x/a.pdf", ""].map(lib.isProtectedPage),
  names: [lib.fileNameFor("Payment: receipt / March", "", "application/pdf"), lib.fileNameFor("", "https://a.example/files/statement%202.pdf", "application/pdf"),
          lib.fileNameFor("photo.JPG", "https://a.example/p", "image/jpeg; q=1"), lib.fileNameFor("", "https://a.example/data.csv", ""), lib.fileNameFor("", "", "")],
  told: [0, 401, 403, 413, 500].map((status) => lib.explain(status, "from the server")),
  blanket: ["<all_urls>", "*://*/*", "https://*/*", "http://*/*", "https://portal.example.org/*", "https://*.example.org/*", "http://127.0.0.1:8080/*", "", "nonsense"].map(lib.isBlanketAccess),
  origins: ["https://portal.example.org/files/a.pdf?x=1", "http://localhost:8080/x", "file:///Users/x/a.pdf", "chrome://settings", "nonsense"].map(lib.siteOf),
  merged: [lib.mergeSites(["mine.example"], ["theirs.example", "mine.example", "", 7]), lib.mergeSites(undefined, ["a.example"]), lib.mergeSites(["a", "b", "c"], ["d"], 3)],
}));
""")
    assert out["sites"] == ["portal.example.org", "old.example.com"] and out["again"] == out["sites"] and out["ignored"] == out["sites"]
    assert out["modes"] == ["medical", "general", "general", "general"]
    assert out["servers"] == ["https://kaal.example.ts.net", "https://kaal.example.ts.net", "http://localhost:8765", "http://localhost:8765", "", "", "", "", ""]
    assert out["pdf"] == [True, False, False]
    assert out["blocked"] == [True, True, True, False, False, True]
    assert out["names"] == ["Payment receipt March.pdf", "statement 2.pdf", "photo.JPG", "data.csv", "Saved page.bin"]
    assert out["merged"] == [["mine.example", "theirs.example"], ["a.example"], ["a", "b", "c"]]
    assert out["origins"] == ["https://portal.example.org", "http://localhost:8080", "", "", ""]
    assert out["blanket"] == [True, True, True, True, False, False, False, False, False]
    assert out["told"][1]["settings"] is True and "token" in out["told"][1]["message"]
    assert out["told"][4]["message"] == "from the server" and out["told"][0]["message"] == "Can't reach Kaal."


@needs_node
def test_the_name_offered_is_the_one_kaal_would_have_given(tmp_path):
    out = run_node(tmp_path, """
import * as lib from "./lib.mjs";
const page = "https://a.example/files/my_tax-return%202025.pdf";
const emoji = "x".repeat(499) + "\\u{1F600}";
console.log(JSON.stringify({
  names: [
    { title: "  A page\\n title ", url: "https://a.example/" },
    { title: "", url: page },
    { title: "", url: "https://a.example/" },
    { title: "The page", url: "https://a.example/", linkUrl: page },
    { title: "", url: "https://a.example/", linkUrl: page },
    { title: "The page", url: "https://a.example/", selectionText: "words" },
    { title: "", url: "https://a.example/", selectionText: "words" },
    { title: "blob:https://a.example/123", url: "blob:https://a.example/123" },
    { title: "Statement", url: "blob:https://a.example/123" },
    { title: "Statement", url: "" },
    { title: "", url: "file:///Users/x/On%20this%20computer.pdf" },
    {},
  ].map((about) => lib.defaultName(about)),
  long: lib.defaultName({ title: "y".repeat(900), url: "https://a.example/" }).length,
  whole: [lib.cleanName(emoji).length, lib.cleanName(emoji).isWellFormed()],
  clean: [lib.cleanName("  Two\\u0000 words \\t here "), lib.cleanName("   "), lib.cleanName(undefined), lib.cleanName(7)],
  limit: lib.NAME_LIMIT,
}));
""")
    assert out["names"] == ["A page title", "my tax return 2025", "Saved page", "The page", "my tax return 2025", "The page", "Browser selection",
                            "Original PDF", "Original PDF", "Original PDF", "On this computer", "Original PDF"]
    # A title longer than Kaal takes is cut, never through the middle of a character.
    assert out["limit"] == out["long"] == 500 and out["whole"] == [499, True]
    assert out["clean"] == ["Two words here", "", "", ""]


@needs_node
def test_trying_again_repeats_the_save_with_everything_that_was_chosen(tmp_path):
    out = run_node(tmp_path, """
import { saveMessage } from "./lib.mjs";
const state = { stage: "error", mode: "general", url: "https://a.example/", title: "A page", linkUrl: "", selectionText: "the words", name: "My name", message: "x", at: 1 };
console.log(JSON.stringify({
  again: saveMessage(state, 7),
  reload: saveMessage(state, 7, { again: true }),
  renamed: saveMessage(state, 7, { name: "Another" }),
  added: saveMessage({ ...state, into: { id: "0123456789ab", title: "Boiler", vault: "v2", vaultName: "Theirs" } }, 7),
  receipt: saveMessage({ stage: "error", mode: "medical", url: "https://a.example/", title: "A page", linkUrl: "https://a.example/x.pdf" }, 8),
}));
""")
    same = {"action": "save", "mode": "general", "tabId": 7, "url": "https://a.example/", "title": "A page", "linkUrl": "", "selectionText": "the words", "name": "My name", "into": None}
    assert out["again"] == same and out["reload"] == same | {"again": True} and out["renamed"] == same | {"name": "Another"}
    assert out["receipt"] == {"action": "save", "mode": "medical", "tabId": 8, "url": "https://a.example/", "title": "A page", "linkUrl": "https://a.example/x.pdf", "selectionText": "", "name": "", "into": None}
    # A note picked to add to stays picked.
    assert out["added"]["into"] == {"id": "0123456789ab", "title": "Boiler", "vault": "v2", "vaultName": "Theirs"}
    for name in ("popup.js", "panel.js"):
        page = (EXT / name).read_text()
        assert page.count('action: "save"') == 0 and page.count("saveMessage(") >= 3, f"{name} builds its own save message"


@needs_node
def test_what_is_known_and_said_about_adding_to_a_note(tmp_path):
    out = run_node(tmp_path, """
import * as lib from "./lib.mjs";
const good = { id: "0123456789ab", title: "Boiler", vault: "v2", vaultName: "Theirs" };
const note = (more) => lib.noteLine({ updated: "2026-12-30T12:00:00+00:00", attachments: [], ...more });
console.log(JSON.stringify({
  into: [good, { ...good, more: 1 }, { id: "0123456789ab" }, { ...good, id: "../../medical/receipts" }, { ...good, id: 7 }, null, undefined, "0123456789ab"].map(lib.noteInto),
  dropped: lib.explainAdding(0), proxy: lib.explainAdding(502), rolledBack: lib.explainAdding(500, "Kaal could not finish."), full: lib.explainAdding(503, "No key."),
  old: lib.explainAdding(404, "Not Found"), gone: lib.explainAdding(404, "Library note not found."), long: lib.explainAdding(400, "That note is too long."), token: lib.explainAdding(401),
  lines: [note({}), note({ attachments: [1] }), note({ attachments: [1, 2], match: { where: "note", before: "secret" } }), note({ match: { where: "file" } }), note({ match: { where: "title" } }), lib.noteLine({ id: "x" })],
  said: [lib.savedLine("general", "", "Boiler"), lib.savedLine("general", "Theirs", "Boiler")],
}));
""")
    good = {"id": "0123456789ab", "title": "Boiler", "vault": "v2", "vaultName": "Theirs"}
    assert out["into"] == [good, good, {"id": "0123456789ab", "title": "", "vault": "", "vaultName": ""}, None, None, None, None, None]
    # No answer: Kaal may have done it. That is said, and the note is offered to look at.
    for unsure in (out["dropped"], out["proxy"]):
        assert unsure["message"] == "Kaal may already have added this." and "before trying again" in unsure["hint"] and unsure["unsure"] is True
    assert out["old"]["message"] == "This Kaal needs updating before it can add to a note." and out["old"]["noRetry"] is True
    assert "no longer" in out["gone"]["message"] and out["gone"]["noRetry"] is True
    # Everything else is an answer like any other.
    assert out["rolledBack"] is out["full"] is out["long"] is out["token"] is None
    assert out["lines"] == ["Dec 30, 2026", "Dec 30, 2026 · 1 file", "Dec 30, 2026 · 2 files · found in the text", "Dec 30, 2026 · found in a file", "Dec 30, 2026", ""]
    assert out["said"] == ["Added to “Boiler”.", "Added to “Boiler”, in “Theirs”."]


def test_notes_are_looked_for_only_when_adding_to_one_and_the_words_stay_out_of_addresses():
    find, asking, worker = ((EXT / name).read_text() for name in ("find.js", "ask.js", "background.js"))
    # The one place that looks for notes does so through the shared request layer, whose search sends the words in the body.
    assert "api.searchNotes({ query, limit: SHOWN })" in find and "api.notes({ limit: SHOWN })" in find and "chrome.storage.local.set" not in find
    assert 'searchNotes: (search) => request("POST", "/v1/library/search", { json: search })' in (WEB / "api.js").read_text()
    # The form is given the finder, and starts on a new note.
    assert asking.count("find(") == 1 and "match.before" not in asking + find
    # A note picked and then misread is an error, never a new note in its place.
    listener = worker[worker.index("chrome.runtime.onMessage"):]
    assert "message.into && !into" in listener
    for script in ("popup.js", "panel.js"):
        text = (EXT / script).read_text()
        assert 'from "./find.js"' in text or 'from "/find.js"' in text
        assert "vaultChanged()" in text, f"{script} keeps a note picked in another vault"


@needs_node
def test_the_shared_request_layer_signs_in_with_a_cookie_or_a_token(tmp_path):
    out = run_node(tmp_path, """
import { api, connect, fileAddress, holdsToken } from "./api.mjs";
const seen = [];
globalThis.fetch = async (url, options) => {
  seen.push({ url, auth: (options.headers || {}).Authorization || "", credentials: options.credentials });
  return { ok: true, status: 200, headers: { get: () => null }, json: async () => ({ result: { name: "x", scopes: [] } }), blob: async () => new Blob(["x"]) };
};
URL.createObjectURL = () => "blob:made-here";
await api.session();
const cookieFile = await fileAddress("/v1/medical/receipts/a/attachments/b/preview?page=1");
const before = holdsToken();
connect("https://kaal.example.ts.net/", "kaal_made_up");
await api.session();
const tokenFile = await fileAddress("/v1/medical/receipts/a/attachments/b/preview?page=1");
console.log(JSON.stringify({ seen, cookieFile, tokenFile, before, after: holdsToken() }));
""")
    assert out["seen"][0] == {"url": "/v1/session", "auth": "", "credentials": "same-origin"}
    assert out["seen"][1] == {"url": "https://kaal.example.ts.net/v1/session", "auth": "Bearer kaal_made_up", "credentials": "omit"}
    assert out["seen"][2] == {"url": "https://kaal.example.ts.net/v1/medical/receipts/a/attachments/b/preview?page=1", "auth": "Bearer kaal_made_up", "credentials": "omit"}
    assert len(out["seen"]) == 3  # the web app's own file needed no request of its own
    assert out["cookieFile"].startswith("/v1/") and out["tokenFile"] == "blob:made-here"
    assert (out["before"], out["after"]) == (False, True)


@needs_node
def test_a_page_is_printed_on_paper_as_wide_as_it_is_and_access_is_asked_for_in_plain_words(tmp_path):
    out = run_node(tmp_path, """
import * as lib from "./lib.mjs";
console.log(JSON.stringify({
  paper: [1500, 1200, 400, 0, undefined, 9000].map(lib.paperFor),
  asks: ["https://portal.example.org", lib.THIS_COMPUTER].map((site) => lib.accessAsk(site).label),
  files: `${lib.THIS_COMPUTER}/*`,
}));
""")
    wide, window, narrow, unknown, missing, huge = out["paper"]
    assert (wide["paperWidth"], wide["paperHeight"]) == (16.13, 20.87), "1500 pixels and a quarter inch each side, with a letter page's proportions"
    assert window["paperWidth"] == 13.0 and {wide[side] for side in ("marginTop", "marginBottom", "marginLeft", "marginRight")} == {0.25}
    assert narrow["paperWidth"] == unknown["paperWidth"] == missing["paperWidth"] == 8.5 and narrow["paperHeight"] == 11.0, "never narrower than a letter page"
    assert huge["paperWidth"] == 30, "nor wider than Chrome will print"
    assert out["asks"] == ["Let Kaal fetch from portal.example.org", "Let Kaal read files on this computer"] and out["files"] == "file:///*"
    # The print keeps the screen's styles, and the paper is sized before it is made.
    worker = (EXT / "background.js").read_text()
    printing = worker[worker.index("async function printPage("):worker.index("// A PDF shown in a tab")]
    assert printing.index('"Page.getLayoutMetrics"') < printing.index('"Emulation.setEmulatedMedia", { media: "screen" }') < printing.index('"Page.printToPDF"')
    assert "...paperFor(wide)" in printing and "preferCSSPageSize: false" in printing


def test_what_was_read_for_a_tab_is_checked_before_it_is_kept():
    worker = (EXT / "background.js").read_text()
    whole = worker[worker.index("async function tabAsFile("):worker.index("function pageAsFile(")]
    shown = whole[:whole.index("// An address that ends in .pdf")]
    # A tab that shows a PDF is kept only if what its site answers with is a PDF; otherwise nothing is.
    assert shown.index("await showsPdf(command)") < shown.index("fileFrom(command, page.url, page.title)") < shown.index("if (await isPdf(file)) return file;") < shown.index("throw problem;")
    # Loading the tab again happens only when asked for by name, and what arrives is checked like anything else.
    assert whole.index("if (again) return loadAgainAndKeep(command, page);") < whole.index("await showsPdf(command)")
    assert "again: message.again === true" in worker and "problem.again = true;" in shown
    keep = worker[worker.index("async function loadAgainAndKeep("):worker.index("// Whether what was read is a PDF")]
    assert keep.index('"Fetch.enable"') < keep.index('"Page.reload"') < keep.index("if (!(await isPdf(file)))") < keep.index('"Fetch.disable"')
    assert 'resourceType: "Document", requestStage: "Response"' in keep and keep.count('"Fetch.continueRequest"') == 1
    for name in ("popup.js", "panel.js"):
        page = (EXT / name).read_text()
        assert "state.again ?" in page and "again: true" in page and "LOAD_AGAIN.hint" in page, name
    # A PDF inside a web page is tried before the page is printed, and a wrong answer falls back to the print.
    rest = whole[len(shown):]
    assert "return await isPdf(file) ? file : printPage(command, page);" in rest, "an address ending in .pdf that answers with a web page"
    inside = rest[rest.index("await pdfInside(command)"):]
    assert inside.index("if (file && await isPdf(file)) return file;") < inside.index("return printPage(command, page);")
    assert 'child.frame.mimeType === "application/pdf"' in worker and "inside.length === 1 ? inside[0]" in worker
    assert "isBlob(frame.url) ? await originalBlobPdf(command, frame, mode) : await tabAsFile(command, page, again)" in worker



@needs_node
def test_someone_with_several_vaults_chooses_where_a_save_goes(tmp_path):
    out = run_node(tmp_path, """
import * as lib from "./lib.mjs";
import { api, connect, fileAddress } from "./api.mjs";
const two = [{ id: "v1", name: "Mine", role: "owner" }, { id: "v2", name: "Theirs", role: "viewer" }];
const seen = [];
globalThis.fetch = async (url, options) => {
  seen.push((options.headers || {})["X-Kaal-Vault"] || "");
  return { ok: true, status: 200, headers: { get: () => null }, json: async () => ({ result: {} }), blob: async () => new Blob(["x"]) };
};
URL.createObjectURL = () => "blob:made-here";
connect("https://kaal.example.ts.net", "kaal_made_up");
await api.session();
connect("https://kaal.example.ts.net", "kaal_made_up", "v2");
await api.session();
await fileAddress("/v1/medical/receipts/a/attachments/b/preview?page=1");
connect("", "", "v2");   // the web app itself, signed in with a cookie, never names a vault
await api.session();
console.log(JSON.stringify({
  into: [lib.savingInto(two, "v2"), lib.savingInto(two, "gone"), lib.savingInto(two.slice(0, 1), "v1"), lib.savingInto(undefined, "v1"), lib.savingInto([], "")],
  may: two.map(lib.canSaveInto),
  links: [lib.inKaal("https://k.example", "note/abc"), lib.inKaal("https://k.example", "note/abc", "v 2"), lib.inKaal("https://k.example", "receipts", "v2")],
  said: [lib.savedLine("general"), lib.savedLine("general", "Theirs"), lib.savedLine("medical"), lib.savedLine("medical", "Theirs")],
  seen,
}));
""")
    assert out["into"] == [{"id": "v2", "name": "Theirs", "role": "viewer"}, None, None, None, None], "one vault, or none known, is no choice and names nothing"
    assert out["may"] == [True, False]
    assert out["links"] == ["https://k.example/#/note/abc", "https://k.example/#/note/abc?vault=v%202", "https://k.example/#/receipts?vault=v2"]
    assert out["said"] == ["Saved to Kaal.", "Saved to Kaal, in “Theirs”.", "Receipt saved. It still needs checking.", "Receipt saved in “Theirs”. It still needs checking."]
    assert out["seen"] == ["", "v2", "v2", ""]
    worker = (EXT / "background.js").read_text()
    # A save settles its vault once, at the start, and every request of it names that one.
    saving = worker[worker.index("async function saveNow("):worker.index("// Earlier versions held access")]
    # A note picked to add to is in the vault it was found in, whatever is chosen since.
    assert saving.index("const { vault, vaultName } = into || await connection();") < saving.index("await setState(page.id, { stage: \"saving\"")
    assert saving.count('call("POST"') == 5 == saving.count(", { vault, ") and 'headers["X-Kaal-Vault"] = named' in worker
    # The list of vaults is asked for without naming one, so a vault that is gone cannot hide it.
    assert 'call("GET", "/v1/session", { vault: "" })' in worker and "who.every_vault === true" in worker
    # A refusal in the chosen vault is said as that; nothing is tried anywhere else.
    assert "response.status === 403 && named" in worker
    # Connecting asks for every vault, and Kaal's own page is where the person is told.
    assert "&vaults=all" in (EXT / "options.js").read_text()
    assert 'params.vaults === "all"' in (WEB / "app.js").read_text() and "every vault you belong to" in (WEB / "views" / "signin.js").read_text()
    popup = (EXT / "popup.js").read_text()
    assert "option.disabled = !canSaveInto(entry)" in popup and 'chrome.storage.local.set({ vault: pick.value })' in popup


def test_the_web_app_shows_which_vault_is_open_and_is_not_moved_by_a_link():
    app = (WEB / "app.js").read_text()
    picker = app[app.index("function vaultPicker("):app.index("function shell(")]
    assert "vaults.length < 2" in picker and "session.account" in picker, "only for a person, and only with more than one vault"
    assert "vaultPicker())" in app[app.index("function shell("):app.index("function inAnotherVault(")]
    # A link naming another vault is answered with a card and a button; the browser moves only when it is pressed.
    card = app[app.index("function inAnotherVault("):app.index("// An app on this device asked")]
    assert "api.chooseVault(vault.id)" in card and "onClick" in card
    arriving = app[app.index("const elsewhere ="):app.index('const content = h("div", { class: "view" });')]
    assert "chooseVault" not in arriving and "inAnotherVault(elsewhere)" in arriving
