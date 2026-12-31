"""The Chrome extension, end to end, in a real browser.

Off by default: it needs a Chrome that still loads an unpacked extension from
the command line (Chrome for Testing or Chromium; ordinary Google Chrome no
longer does), and Node 22 or later. Run it with

    KAAL_E2E=1 .venv/bin/python -m pytest -q tests/test_extension_e2e.py

and point KAAL_E2E_BROWSER at the browser if it is not found by itself.
Everything it touches is throwaway: a vault in a temp folder, a token made for
the run, a up receipteipt page, and a fresh browser profile.
"""
import base64
import functools
import glob
import hashlib
import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn

import kaal.core as core
from kaal import server, tokens
from tests.test_client import free_port

ROOT = Path(__file__).resolve().parents[1]
EXT = ROOT / "chrome-extension"
DRIVER = ROOT / "tests" / "extension_e2e" / "run.mjs"

RECEIPT_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Lakeside Dental - Payment receipt</title>
<style>body{font:16px sans-serif;margin:40px}h1{background:#234;color:#fff;padding:12px}td{padding:4px 16px 4px 0}</style></head>
<body><h1>LAKESIDE DENTAL GROUP</h1><h2>PAYMENT RECEIPT</h2>
<table><tr><td>Patient:</td><td>Jane Example</td></tr><tr><td>Date of Service:</td><td>10/02/2026</td></tr>
<tr><td>Payment Date:</td><td>10/05/2026</td></tr><tr><td>Insurance:</td><td>Acme Dental Plan</td></tr>
<tr><td>Amount paid:</td><td>$64.50</td></tr><tr><td>Paid by:</td><td>Visa ending 1234</td></tr></table>
<p>Thank you for your payment. This is a up receipteipt for testing.</p></body></html>"""

# A made-up statement that is wider than paper and has a print stylesheet of the usual kind: it
# hides part of the page, shows something else instead, and spells out every link's address.
WIDE_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Made-up statement</title>
<style>body{font:16px sans-serif;margin:20px}.onpaper{display:none}table{border-collapse:collapse;width:1500px}td{border:1px solid #999;padding:6px;white-space:nowrap}
@media print{.onscreen{display:none}.onpaper{display:block}a:after{content:" (" attr(href) ")"}}</style></head>
<body><p class="onscreen">SEEN-ON-THE-SCREEN</p><p class="onpaper">ONLY-ON-PAPER</p><p><a href="/glossary-made-up">Glossary</a></p>
<table><tr><td>FIRST-COLUMN</td>""" + "".join(f"<td>Column {number} of a made-up year</td>" for number in range(2, 9)) + """<td>LAST-COLUMN</td></tr></table>
</body></html>"""

# A made-up portal with one address for everything. Its home page is what a plain request gets;
# the statement, a PDF, is the answer to a form that is posted to the same address.
PORTAL_HOME = """<!doctype html><html><head><meta charset="utf-8"><title>Made-up portal</title></head>
<body><h1>MADE-UP PORTAL HOME</h1><form method="post" action="/portal.php" id="ask"><input type="hidden" name="module" value="statement"><button>View statement</button></form></body></html>"""


def made_up_pdf() -> bytes:
    """A one-page PDF with a line of text, written by hand so the test needs no PDF library."""
    stream = b"BT /F1 18 Tf 40 150 Td (Made-up statement - nothing real) Tj ET"
    objects = [b"<</Type/Catalog/Pages 2 0 R>>", b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
               b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 400 220]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
               b"<</Length %d>>\nstream\n%s\nendstream" % (len(stream), stream), b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + b"trailer\n<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def find_browser() -> str | None:
    named = os.environ.get("KAAL_E2E_BROWSER")
    if named:
        return named if Path(named).exists() else None
    home = Path.home()
    patterns = [
        home / "Library/Caches/ms-playwright/chromium-*/chrome-mac*/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing",
        home / "Library/Caches/ms-playwright/chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        home / ".cache/ms-playwright/chromium-*/chrome-linux*/chrome",
    ]
    found = sorted(path for pattern in patterns for path in glob.glob(str(pattern)))
    return found[-1] if found else shutil.which("chromium") or shutil.which("chromium-browser")


def extension_id() -> str:
    """Chrome derives an unpacked extension's id from the key in its manifest."""
    key = base64.b64decode(json.loads((EXT / "manifest.json").read_text())["key"])
    return "".join(chr(ord("a") + int(digit, 16)) for digit in hashlib.sha256(key).hexdigest()[:32])


BROWSER = find_browser()
pytestmark = [
    pytest.mark.skipif(os.environ.get("KAAL_E2E") != "1", reason="set KAAL_E2E=1 to run the browser test"),
    pytest.mark.skipif(not shutil.which("node"), reason="needs node"),
    pytest.mark.skipif(not BROWSER, reason="needs Chrome for Testing or Chromium (set KAAL_E2E_BROWSER)"),
]


@pytest.fixture()
def stage(tmp_path, request):
    # "granted": the extension is loaded already holding access to the made-up site, which
    # is what it holds after the person agrees to Chrome's question for that site.
    # "asks": the browser is started with a window, and the test waits while a person
    # answers Chrome's question in it. No switch answers it, so this one needs someone there.
    variant = getattr(request, "param", "")
    granted = variant == "granted"
    saved = core.VAULT
    settings = server.Settings(home=tmp_path, vault=tmp_path / "data", tokens_file=tmp_path / "tokens.json", tmp_dir=tmp_path / "tmp", rate_per_minute=10_000)
    core.configure_vault(settings.vault)
    core.call_captured(core.init_vault, SimpleNamespace())
    _record, token = tokens.TokenStore(settings.tokens_file).create("e2e-extension", ["read", "reveal", "write"])
    # A receipt saved earlier from a made-up portal, for the extension to learn that site from the server.
    receipt = tmp_path / "earlier-receipt.txt"
    receipt.write_text("Amount paid: $12.50\nService date: 01/02/2026\n")
    core.call_captured(core.medical_capture, SimpleNamespace(file=str(receipt), title="", source_url="https://www.portal.example.org/pay/receipt?id=42", source_title="Paid", captured_at=""))
    kaal_port, site_port, debug_port = free_port(), free_port(), free_port()
    app = uvicorn.Server(uvicorn.Config(server.create_app(settings), host="127.0.0.1", port=kaal_port, log_level="error", access_log=False))
    threading.Thread(target=app.run, daemon=True).start()

    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "receipt.html").write_text(RECEIPT_PAGE)
    (site_dir / "wide.html").write_text(WIDE_PAGE)
    # Three ways a web page shows a PDF inside itself.
    for name, inside in (("framed", '<iframe src="/statement.pdf" width="600" height="400"></iframe>'),
                         ("embedded", '<embed src="/statement.pdf" type="application/pdf" width="600" height="400">'),
                         ("objected", '<object data="/statement.pdf" type="application/pdf" width="600" height="400"></object>')):
        (site_dir / f"{name}.html").write_text(f'<!doctype html><html><head><meta charset="utf-8"><title>Made-up statement viewer</title></head><body><h1>YOUR STATEMENT</h1>{inside}</body></html>')
    (site_dir / "statement.pdf").write_bytes(made_up_pdf())
    class Site(http.server.SimpleHTTPRequestHandler):
        """A made-up portal. One file always refuses, one refuses twice and then gives in,
        and one refuses a read through the tab but allows an ordinary fetch."""

        asked = []
        seen = []

        def do_GET(self):
            Site.asked.append(self.path)
            Site.seen.append((self.path, {name: self.headers.get(name) for name in ("Sec-Fetch-Site", "Sec-Fetch-Mode", "Sec-Fetch-Dest", "Origin", "Referer")}))
            through_the_tab = self.headers.get("Sec-Fetch-Mode") in ("navigate", "no-cors")
            if (self.path.startswith("/locked.pdf") or (self.path.startswith("/stubborn.pdf") and Site.asked.count(self.path) <= 2)
                    or (self.path.startswith("/tab-refuses.pdf") and through_the_tab)):
                self.send_error(403)
            elif self.path.startswith(("/stubborn.pdf", "/tab-refuses.pdf")):
                self.path = "/statement.pdf"
                super().do_GET()
            elif self.path.startswith("/portal.php"):
                # A portal's one address: asked for plainly, it answers with its home page.
                self.answer(PORTAL_HOME.encode(), "text/html; charset=utf-8")
            else:
                super().do_GET()

        def do_POST(self):
            # The same address hands out a statement only to the form that asks for one.
            Site.asked.append(f"POST {self.path}")
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path.startswith("/portal.php"):
                self.answer(made_up_pdf(), "application/pdf")
            else:
                self.send_error(404)

        def answer(self, body, kind):
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    handler = functools.partial(Site, directory=str(site_dir))
    site = http.server.ThreadingHTTPServer(("127.0.0.1", site_port), handler)
    threading.Thread(target=site.serve_forever, daemon=True).start()

    extension = EXT
    if variant == "packaged":
        # What the Chrome Web Store is given: the zip from bin/package-extension.py, unpacked.
        spec = importlib.util.spec_from_file_location("package_extension", ROOT / "bin" / "package-extension.py")
        package = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(package)
        package.build(tmp_path / "kaal.zip")
        extension = tmp_path / "extension"
        with zipfile.ZipFile(tmp_path / "kaal.zip") as archive:
            archive.extractall(extension)
    if variant in ("granted", "updated"):
        extension = tmp_path / "extension"
        shutil.copytree(EXT, extension)
        manifest = json.loads((extension / "manifest.json").read_text())
        if granted:
            manifest["host_permissions"] = [f"http://127.0.0.1:{site_port}/*"]
        (extension / "manifest.json").write_text(json.dumps(manifest))

    # --use-mock-keychain: without it every web request waits on a hidden macOS Keychain prompt.
    profile = tempfile.mkdtemp(prefix="kaal-e2e-profile-")
    visible = variant == "asks" or os.environ.get("KAAL_E2E_ACTION") == "1"
    browser = subprocess.Popen(
        [BROWSER, f"--user-data-dir={profile}", f"--remote-debugging-port={debug_port}", *([] if visible else ["--headless=new"]), "--use-mock-keychain", "--password-store=basic",
         f"--load-extension={extension}", "--no-first-run", "--no-default-browser-check", "--window-size=1200,900", "about:blank"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/version", timeout=1).read()
                if app.started:
                    break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            pytest.fail("the browser or the server did not start")
        yield SimpleNamespace(kaal=f"http://localhost:{kaal_port}", site=f"http://127.0.0.1:{site_port}", token=token, debug_port=debug_port, asked=Site.asked, seen=Site.seen, pdf_bytes=len(made_up_pdf()), extension=extension)
    finally:
        browser.terminate()
        try:
            browser.wait(10)
        except subprocess.TimeoutExpired:
            browser.kill()
        shutil.rmtree(profile, ignore_errors=True)
        site.shutdown()
        app.should_exit = True
        core.configure_vault(saved)


def drive(stage, script, **more):
    env = {**os.environ, "E2E_KAAL": stage.kaal, "E2E_SITE": stage.site, "E2E_TOKEN": stage.token, "E2E_DEBUG_PORT": str(stage.debug_port), "E2E_EXTENSION_ID": extension_id(), **more}
    done = subprocess.run(["node", str(DRIVER.with_name(script))], env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    return json.loads(done.stdout)


@pytest.mark.parametrize("stage", ["packaged"], indirect=True)
def test_the_zip_for_the_web_store_loads_and_runs_in_a_real_browser(stage):
    out = drive(stage, "packaged.mjs")
    manifest = json.loads((EXT / "manifest.json").read_text())
    # It is this version, without the key, so Chrome gives it an id of its own.
    assert out["version"] == manifest["version"] and out["hasKey"] is False and out["id"] != extension_id()
    assert out["permissions"] == manifest["permissions"]
    assert out["icons"] == [True] * 6 and out["storeFiles"] == [False, False]
    # The worker started, and every page ran its own script with nothing missing.
    assert out["pages"] == {"popup.html": {"text": "Connect to Kaal", "missing": []},
                            "options.html": {"text": "kaal_…", "missing": []},
                            "panel.html": {"text": "Kaal isn't connected yet.Open settings", "missing": []}}


@pytest.mark.parametrize("stage", ["updated"], indirect=True)
def test_an_update_waiting_in_the_folder_is_offered_in_the_popup_and_settings(stage):
    manifest = json.loads((stage.extension / "manifest.json").read_text())
    loaded = manifest["version"]
    out = drive(stage, "updated.mjs")
    assert out["sameVersion"] == {"popup": None, "settings": None}  # nothing to offer while the folder matches
    manifest["version"] = "9.9.9"
    (stage.extension / "manifest.json").write_text(json.dumps(manifest))
    out = drive(stage, "updated.mjs")
    said = f"Kaal was updated on this computer ({loaded} to 9.9.9), and Chrome is still running the older copy."
    assert out["sameVersion"] == {"popup": f"{said}Finish updating", "settings": f"{said}Finish updating"}
    assert out["stillRunning"] == loaded  # offered, not applied


@pytest.mark.skipif(os.environ.get("KAAL_E2E_ASK") != "1", reason="set KAAL_E2E_ASK=1 and be ready to press Allow in the test browser")
@pytest.mark.parametrize("stage", ["asks"], indirect=True)
def test_asking_for_one_site_grants_only_that_site_and_then_fetches_from_it(stage):
    out = drive(stage, "asks.mjs")
    assert out["before"] == {"held": False, "all": []}
    # Read through the tab first: refused, nothing saved, and the one site is named in the offer.
    assert out["refused"]["stage"] == "error" and out["refused"]["site"] == stage.site
    assert out["offer"] == f"Let Kaal fetch from {stage.site.removeprefix('http://')}"
    # Pressing the offer asks Chrome; with the answer yes, exactly that site is granted and the save is repeated.
    assert out["after"] == {"held": True, "all": [f"{stage.site}/*"]}
    assert out["saved"]["stage"] == "saved" and out["file"]["size"] == stage.pdf_bytes
    modes = [headers["Sec-Fetch-Mode"] for path, headers in stage.seen if path.startswith("/tab-refuses.pdf")]
    assert modes == ["navigate", "no-cors", "no-cors", "cors"]  # the tab is still tried first; the direct fetch only after it fails


@pytest.mark.parametrize("stage", ["granted"], indirect=True)
def test_a_site_the_person_allowed_is_fetched_directly_when_the_tab_cannot_read_it(stage):
    out = drive(stage, "granted.mjs")
    assert out["accessHeld"] is True and out["connected"] == "Connected as “e2e-extension”."
    # The tab's own load was refused, then the read through the tab, and only then the direct fetch succeeded.
    assert [path for path in stage.asked if path.startswith("/stubborn.pdf")] == ["/stubborn.pdf"] * 3
    assert out["state"] == {"stage": "saved", "mode": "general", "site": None, "message": None}
    assert out["file"]["size"] == stage.pdf_bytes and out["file"]["name"].endswith(".pdf")
    assert out["source"] == f"{stage.site}/stubborn.pdf"


def test_toolbar_popup_requires_an_explicit_choice_in_a_real_browser(stage):
    out = drive(stage, "capture-choice.mjs")
    assert out["labels"] == ["Save as medical receipt", "Save as regular note"]
    assert out["sameStyle"] and out["bothVisible"] and not out["hasAutofocus"]
    assert out["beforeChoice"] == {"notes": 0, "receipts": 0, "hasState": False}


def test_a_note_is_named_before_it_is_saved_and_a_receipt_never_asks(stage):
    out = drive(stage, "ask.mjs")
    # The name box holds the default, selected, so that Enter keeps it and typing replaces it.
    asked = {"value": "Made-up statement", "focused": True, "selected": True, "limit": 500}
    assert out["popupAsks"] == asked | {"buttonsHidden": True} and out["panelAsks"] == asked
    assert out["whileAsking"] == {"state": None, "written": [0, 0]}, "nothing is read or sent before Save"
    assert out["popupCancelled"] == {"state": None, "written": [0, 0], "asking": False, "buttonsBack": True}
    assert out["panelCancelled"] == {"state": None, "written": [0, 0]}
    assert out["enter"] == {"title": "Made-up statement", "source": "Made-up statement", "file": "Made-up statement.pdf", "kept": []}
    assert out["typed"] == {"title": "Boiler guide, 2026", "source": "Made-up statement", "file": "Made-up statement.pdf"}
    assert out["blank"]["title"] == "Made-up statement"
    # A failed save of selected text is repeated as it was asked for, not as a save of the whole page.
    assert (out["failed"]["name"], out["failed"]["selectionText"]) == ("Only these words", "MADE-UP SELECTED WORDS")
    assert out["again"] == {"title": "Only these words", "files": 0, "holdsTheWords": True, "kept": []}
    # A page that has changed in the meantime is not saved in the other's place, whatever its address.
    for moved in (out["moved"], out["blobMoved"]):
        assert moved["stage"] == "error" and "tab changed" in moved["message"] and moved["written"] == [0, 0], out
    assert out["blobAsked"] == {"name": "Original PDF", "keepsTheAddress": False} and out["blobTold"] is False
    assert out["blobSaved"] == {"stage": "saved", "message": None, "title": "Original PDF"}
    assert out["receipts"] == {"asked": False, "written": [0, 2]}
    assert out["refused"] == "error"


def test_a_page_is_added_to_a_note_that_was_picked(stage):
    out = drive(stage, "add.mjs")
    assert out["startsWithNew"] == {"pressed": ["New note:true", "Add to existing:false"], "finding": False}
    # The notes changed last, newest first; no receipt, nothing from the Trash.
    titles = [row["title"] for row in out["recent"]]
    assert len(titles) == 8 and set(titles[:2]) == {"Made-up boiler", "Household papers"} and all(title.startswith("Made-up note") for title in titles[2:])
    assert out["opened"] == {"focus": "ask-find", "canSave": False, "naming": False}, "there is nothing to save into until a note is picked"
    assert [row["title"] for row in out["byText"]] == ["Household papers"] and out["byText"][0]["about"].endswith("found in the text") and out["quotes"] is False
    assert out["byTitle"] == ["Made-up boiler"] and "No notes" in out["none"]
    assert out["searching"].startswith("Searching") and out["pickedNothing"] is True and out["latestWins"] is True
    picked = out["picked"]
    assert picked["arrows"] == 1 and "Made-up boiler" in picked["text"] and (picked["focus"], picked["heading"], picked["label"]) == ("ask-name", "Made-up statement", "Heading in the note")
    assert out["beforeSave"] == {"state": None, "body": "First line.\n"}

    added = out["added"]
    assert (added["stage"], added["same"], added["kept"], added["title"], added["files"], added["made"]) == ("saved", True, [], "Made-up boiler", ["Made-up statement.pdf"], 0)
    assert re.fullmatch(r"First line\.\n\n---\n\n## Made-up statement\n\nCaptured at: \S+\nSource URL: " + re.escape(stage.site) + r"/wide\.html\n\n\[Made-up statement\.pdf\]\(attachment:" + added["fileId"] + r"\)\n", added["body"]), added["body"]
    assert out["said"] == out["panelSaid"] == "Added to “Made-up boiler”." and out["isPdf"] is True
    # The note added to is offered first, and changing one's mind makes a new note after all.
    assert out["firstNow"]["title"] == "Made-up boiler" and "1 file" in out["firstNow"]["about"]
    assert out["changed"] == {"focus": "ask-find", "picked": False, "canSave": False}
    assert out["newAfterAll"] == {"stage": "saved", "other": True, "made": 1}

    # A failed save is repeated into the same note, once.
    assert out["refused"] == {"message": "Made-up trouble.", "into": "Made-up boiler", "text": "CHOSEN WORDS"}
    assert out["again"] == {"stage": "saved", "same": True, "times": 1, "last": True, "files": 1}
    # When the answer was lost, Kaal is not asked again by itself.
    assert out["lost"]["message"] == "Kaal may already have added this." and "before trying again" in out["lost"]["hint"]
    assert (out["lost"]["asked"], out["lost"]["times"], out["lostLink"]) == (1, 1, True)
    assert out["old"]["message"] == "This Kaal needs updating before it can add to a note." and "Try again" not in out["old"]["retry"] and out["old"]["made"] == 0
    assert out["late"] == {"stage": "error", "times": 0, "made": 0}


@pytest.mark.skipif(os.environ.get("KAAL_E2E_ACTION") != "1" or not shutil.which("xdotool"), reason="set KAAL_E2E_ACTION=1 with a display and xdotool to press the real shortcuts")
def test_the_real_shortcuts_put_the_keyboard_on_the_name_and_enter_accepts_it(stage):
    out = drive(stage, "keys.mjs")
    ready = {"focused": True, "selected": True}
    assert out["closed"] == ready and out["beforeEnter"] == [0, 0]
    assert out["closedSaved"] == {"stage": "saved", "title": "Made-up statement", "written": [1, 0]}
    # With the panel already open and the page holding the keyboard, the shortcut moves it to the name.
    assert out["open"] == ready
    assert out["openSaved"] == {"stage": "saved", "title": "Made-up statement", "written": [1, 0], "pageHeardEnter": False}
    assert out["popup"] == ready and out["popupSaved"] == {"stage": "saved", "title": "Made-up statement", "written": [1, 0]}
    assert out["blob"] == {"stage": "saved", "message": None, "title": "Original PDF"}
    # A note is found, picked and added to without the mouse.
    assert out["picked"] == {"stage": "saved", "same": True, "written": [0, 0], "added": True}
    assert out["receipt"] == {"stage": "review", "written": [0, 1]}


@pytest.mark.parametrize("visibility", ["hidden", "known"])
def test_native_blob_pdf_saves_original_bytes_without_blob_provenance(stage, visibility):
    out = drive(stage, "blob.mjs", E2E_VISIBILITY=visibility)
    assert out["viewer"] == {"navigation": True, "mime": "application/pdf"}
    assert out["exposedWithoutGesture"] is False
    assert out["reply"]["stage"] == "review" and out["reply"]["mode"] == "medical", out
    assert not out["reply"]["persistedBlob"]
    assert out["attachment"] == {"exact": True, "hasBlobProvenance": False, "name": "Original PDF.pdf"}, out
    assert out["delta"] == [0, 1] and not out["reissued"] and out["hostAccess"] == []


@pytest.mark.parametrize("visibility", ["revoked", "stale"])
def test_unavailable_or_changed_blob_never_writes_a_substitute(stage, visibility):
    out = drive(stage, "blob.mjs", E2E_VISIBILITY=visibility)
    assert out["viewer"] == {"navigation": True, "mime": "application/pdf"}
    assert out["reply"]["stage"] == "error" and not out["reply"]["persistedBlob"], out
    assert out["delta"] == [0, 0] and not out["reissued"] and out["hostAccess"] == []
    if visibility == "revoked":
        assert out["reply"]["fallback"] == "download" and not out["reply"]["again"] and not out["reply"]["site"], out
        assert "Download" in out["panel"] and "Medical receipt" in out["panel"] and not out["retry"]
    else:
        assert "changed" in out["reply"]["message"] and not out["retry"], out


def test_connect_save_review_and_close_in_a_real_browser(stage):
    out = drive(stage, "run.mjs")

    # The extension holds no access to any website; the server lets its pages call the API.
    assert out["hostAccess"] == []

    # Settings: refuses what is wrong, accepts what is right.
    assert out["popupUnconnected"] == "Connect to Kaal"
    assert "https://" in out["settingsBadAddress"] and "didn't accept that token" in out["settingsBadToken"]
    assert out["settingsGood"] == "Connected as “e2e-extension”." and out["storedServer"] == stage.kaal
    assert out["sitesLearnt"] == ["portal.example.org"]  # from the server, host name only

    # An ordinary page is saved as a note, from the one main button.
    assert out["popupFirst"] == ["Save as medical receipt", "Save as regular note"]
    assert out["generalSaved"].startswith("Saved to Kaal.") and out["notesAdded"] == 1 and out["badgeAfterGeneral"] == "OK"
    assert out["generalLink"] == f"{stage.kaal}/#/note/ID"

    # A receipt opens the side panel with the web app's review screen.
    assert out["receiptState"] == {"stage": "review", "mode": "medical", "hasId": True} and out["receiptsAdded"] == 1
    assert out["panelTargets"], "the side panel did not open on a real click"
    review = out["review"]
    assert review["picture"] == [True] and review["backLink"] is False and review["buttons"] == ["Looks right", "Save for later"]
    assert review["openInKaal"] == f"{stage.kaal}/#/receipt/ID" and set(review["fields"]) == {"amount", "service_date", "paid_date", "patient_name", "provider", "insurer"}
    if shutil.which("pdftotext"):
        assert review["fields"]["amount"] == "64.50" and review["fields"]["service_date"] == "2026-10-02"

    # "Looks right" marks it reviewed and the panel lets go of the tab.
    assert out["afterLooksRight"] == "reviewed" and out["stateCleared"] is True
    assert out["badgeAfterClose"]["tab"] == out["badgeAfterClose"]["all"]

    # The site is remembered, and a PDF tab is kept as the file it is.
    assert out["rememberedSites"] == ["127.0.0.1", "portal.example.org"] and out["popupSecond"][:2] == out["popupFirst"]
    assert out["pdf"]["stage"] == "review" and out["pdf"]["source"] == f"{stage.site}/statement.pdf" and out["pdf"]["fileName"].endswith(".pdf")
    assert out["pdf"]["size"] == out["pdf"]["sizeOnTheSite"] > 0  # fetched through the tab, byte for byte

    # A file the tab cannot read: nothing is saved, and the panel offers to ask for that one site.
    locked = out["locked"]
    assert locked["stage"] == "error" and locked["site"] == stage.site and "403" in locked["message"]
    assert locked["offer"] == f"Let Kaal fetch from {stage.site.removeprefix('http://')}" and locked["retry"] == "Try again"
    assert locked["accessHeld"] is False and locked["receiptsAdded"] == 0 and out["hostAccessAtTheEnd"] == []


def test_connecting_by_signing_in_hands_the_extension_a_token_of_its_own(stage, tmp_path):
    # A made-up person with a vault of their own and a made-up password, as the installer and a setup link would leave them.
    store = server.open_store(server.Settings(home=tmp_path, vault=tmp_path / "data", tokens_file=tmp_path / "tokens.json", tmp_dir=tmp_path / "tmp"))
    person = store.add_account("sam")
    server.create_vault(store, "Made-up notes", person["id"])
    password = "a made-up password for the test"
    setup = urllib.request.Request(f"{stage.kaal}/v1/setup", data=json.dumps({"code": store.new_setup_code("sam"), "password": password}).encode(),
                                   headers={"Content-Type": "application/json", "X-Kaal-Request": "1"})
    assert urllib.request.urlopen(setup, timeout=10).status == 200

    out = drive(stage, "connect.mjs", E2E_LOGIN="sam", E2E_PASSWORD=password)

    assert out["noAddress"].startswith("Enter Kaal's address first")
    # Kaal's own page, in a window of its own, asked for this extension by its id.
    assert out["opened"] == f"{stage.kaal}/#/app-sign-in/CHALLENGE?for=extension&id={extension_id()}&vaults=all"
    assert out["waiting"].startswith("Waiting for you to sign in")
    assert out["question"] == "Connect the Kaal extension?" and out["cancelOffered"] is True
    # Cancelling saves nothing.
    assert "cancelled" in out["cancelled"] and out["afterCancel"] == []
    # Allowing hands the extension a token of its own, for that person's vault, and closes the window.
    assert out["connected"] == "Connected as “sam”, saving into “Made-up notes”."
    assert out["storedServer"] == stage.kaal and out["tokenShape"] is True and out["tokenFieldEmpty"] is True and out["windowsLeft"] == 0
    assert out["session"] == {"name": "Chrome extension", "scopes": ["read", "reveal", "write"]}
    made = [record for record in tokens.TokenStore(tmp_path / "tokens.json").list() if record["name"] == "Chrome extension"]
    assert len(made) == 1 and made[0].get("account") == person["id"] and not made[0].get("revoked_at")


def test_someone_with_several_vaults_chooses_where_a_save_goes(stage, tmp_path):
    # A made-up person with two vaults of their own, let into a third, someone else's, only to look.
    store = server.open_store(server.Settings(home=tmp_path, vault=tmp_path / "data", tokens_file=tmp_path / "tokens.json", tmp_dir=tmp_path / "tmp"))
    person, other = store.add_account("sam"), store.add_account("pat")
    server.create_vault(store, "Made-up notes", person["id"])
    server.create_vault(store, "Made-up household", person["id"])
    looking = server.create_vault(store, "Only to look at", other["id"])
    store.grant(person["id"], looking["id"], "viewer")
    password = "a made-up password for the test"
    setup = urllib.request.Request(f"{stage.kaal}/v1/setup", data=json.dumps({"code": store.new_setup_code("sam"), "password": password}).encode(),
                                   headers={"Content-Type": "application/json", "X-Kaal-Request": "1"})
    assert urllib.request.urlopen(setup, timeout=10).status == 200

    out = drive(stage, "vaults.mjs", E2E_LOGIN="sam", E2E_PASSWORD=password)

    # The extension asks for every vault, and Kaal's own page says so before the person allows it.
    assert out["asked"] is True and "every vault you belong to" in out["told"] and "It starts in “Made-up notes”" in out["told"]
    assert out["connected"] == "Connected as “sam”, saving into “Made-up notes”. You can choose another of your vaults from the Kaal button."
    assert out["vaults"] == ["Made-up notes:owner", "Made-up household:owner", "Only to look at:viewer"] and out["startsInTheOpenOne"] is True
    made = [record for record in tokens.TokenStore(tmp_path / "tokens.json").list() if record["name"] == "Chrome extension"]
    assert len(made) == 1 and made[0].get("every_vault") is True and made[0].get("account") == person["id"]
    # The popup says where a save goes; a vault one may only look at is not offered for saving.
    assert out["where"] == {"label": "Saving into", "options": ["Made-up notes [chosen]", "Made-up household", "Only to look at (view only) [off]"]}
    # A save goes into the vault chosen, and nowhere else.
    assert out["firstSave"]["stage"] == "saved" and out["firstSave"]["text"] == "Saved to Kaal, in “Made-up notes”."
    assert (out["firstSave"]["here"], out["firstSave"]["there"], out["firstSave"]["unnamed"]) == (200, 404, 200)
    assert out["secondSave"]["stage"] == "saved" and out["secondSave"]["text"] == "Saved to Kaal, in “Made-up household”."
    assert (out["secondSave"]["here"], out["secondSave"]["there"]) == (200, 404)
    assert out["notesLink"], "the popup opens the notes of the vault it saves into"
    assert out["linkNamesTheVault"] is True and out["remembered"] is True
    # Notes are looked for in the vault saved into. Another vault means another list, and a note picked in the first is let go of.
    assert out["pickedIn"] == {"here": True, "after": {"picked": False, "canSave": False, "titles": ["Made-up statement"]}}
    assert out["addedThere"] == {"stage": "saved", "same": True, "vault": True, "text": "Added to “Made-up statement”, in “Made-up household”."}
    # Kaal's web app shows which vault is open. A link into another vault changes nothing by itself:
    # the person is told where the note is, and opens that vault with a button.
    assert out["picker"] == ["Made-up notes", "Made-up household", "Only to look at (view only)"]
    assert out["arrived"] == {"open": "Made-up notes", "heading": "This is in “Made-up household”", "offer": "Open “Made-up household”"}
    assert out["afterOpening"]["open"] == "Made-up household" and out["afterOpening"]["note"]
    assert out["afterPicking"] == {"open": "Made-up notes", "hash": "#/notes"}


def test_the_web_app_opens_on_notes_and_shows_receipts_once_there_is_one(stage, tmp_path):
    # A made-up person with an empty vault of their own, as someone who was just invited has.
    store = server.open_store(server.Settings(home=tmp_path, vault=tmp_path / "data", tokens_file=tmp_path / "tokens.json", tmp_dir=tmp_path / "tmp"))
    person = store.add_account("sam")
    server.create_vault(store, "Made-up notes", person["id"])
    password = "a made-up password for the test"
    setup = urllib.request.Request(f"{stage.kaal}/v1/setup", data=json.dumps({"code": store.new_setup_code("sam"), "password": password}).encode(),
                                   headers={"Content-Type": "application/json", "X-Kaal-Request": "1"})
    assert urllib.request.urlopen(setup, timeout=10).status == 200

    keep = io.BytesIO()
    with zipfile.ZipFile(keep, "w") as archive:
        archive.writestr("Takeout/Keep/Made-up.json", json.dumps({"title": "Made-up Keep note", "textContent": "from Keep", "createdTimestampUsec": 1709287200000000}))
    out = drive(stage, "notesfirst.mjs", E2E_LOGIN="sam", E2E_PASSWORD=password, E2E_KEEP_ZIP=base64.b64encode(keep.getvalue()).decode())

    # Notes are the first screen, and a vault without receipts shows no receipts section at all.
    assert out["first"]["hash"] in ("", "#/notes") and out["first"]["tabs"] == ["Notes*", "Settings"]
    assert out["first"]["empty"].startswith("No notes yet") and out["first"]["button"] == "New note"
    assert out["menu"] == {"open": True, "choices": ["Files as a note", "Medical receipt"]} and out["menuClosed"] is True
    assert out["arrows"] == ["Files as a note", "Medical receipt", "Files as a note", "Medical receipt"]
    # Files chosen there become one note, named after the first, each placed in its text.
    assert out["editor"] == {"title": "Made-up lease", "lines": 2}
    assert out["afterNote"] == {"rows": ["Made-up lease"], "files": "2 files", "tabs": ["Notes*", "Settings"]}
    assert out["keep"]["said"] == "Imported 1 note from Google Keep." and out["keep"]["rows"] == ["Made-up Keep note", "Made-up lease"]
    assert out["origins"] == ["From anywhere", "Written in Kaal (1)", "From Google Keep (1)"]
    assert out["origin"] == "From Google Keep · written Mar 1, 2024"
    assert out["keep"]["seen"][0].startswith("Sending your Google Keep export") and "Importing note 1 of 1…" in out["keep"]["seen"], out["keep"]["seen"]
    # The first receipt makes its section appear, with the number waiting to be checked.
    assert out["afterReceipt"]["tabs"] == ["Notes", "Receipts1*", "Settings"]
    assert out["totals"] == {"tabs": ["Notes", "Receipts1*", "Settings"], "views": ["To review 1", "Reviewed 0", "Totals*"], "paid": "$85.00"}
    # The receipt is not a note, and the notes are still home.
    assert out["home"] == {"tabs": ["Notes*", "Receipts1", "Settings"], "rows": ["Made-up lease"]}
    assert out["firstSteps"] == ["Write your first note", "Add files"] and out["noWayYet"] is True
    # A search among the notes does not find a receipt, but leads to it, with what was typed.
    assert out["search"]["offer"] == "Search your medical receipts for “up receipt” ›" and out["search"]["notesFound"] == 0
    assert out["search"]["arrived"] == {"hash": "#/receipts", "box": "up receipt"}, "the words are handed over, not put in the address"
    assert out["search"]["otherList"] == {"box": "up receipt", "views": ["To review 1", "Reviewed 0", "Totals"]}
    assert out["trash"] == "Medical receipts have a Trash of their own › #/trash"
    assert out["settings"][0] == "Your account" and out["settings"][-4:] == ["Import notes", "# Medical receipts", "Family", "Provider names"]
    assert out["reopened"][:2] in (["Notes*", "Receipts1"], ["Notes*", "Receipts"])


def someone_who_signs_in(stage, tmp_path) -> dict[str, str]:
    """A made-up person with a vault, and what a script needs to sign in as them."""
    store = server.open_store(server.Settings(home=tmp_path, vault=tmp_path / "data", tokens_file=tmp_path / "tokens.json", tmp_dir=tmp_path / "tmp"))
    person = store.add_account("sam")
    server.create_vault(store, "Made-up notes", person["id"])
    password = "a made-up password for the test"
    setup = urllib.request.Request(f"{stage.kaal}/v1/setup", data=json.dumps({"code": store.new_setup_code("sam"), "password": password}).encode(),
                                   headers={"Content-Type": "application/json", "X-Kaal-Request": "1"})
    assert urllib.request.urlopen(setup, timeout=10).status == 200
    return {"E2E_LOGIN": "sam", "E2E_PASSWORD": password}


def test_the_web_editor_does_not_write_over_what_was_added_while_it_was_open(stage, tmp_path):
    out = drive(stage, "editor.mjs", **someone_who_signs_in(stage, tmp_path))
    typed = "First line.\nTyped once.\nTyped later.\n"
    assert out["plain"] == "First line.\nTyped once.\n"
    # The save is refused, what was typed stays, and both ways on are offered.
    assert "changed somewhere else" in out["told"] and out["typedKept"] == typed
    assert out["offers"] == ["Open the current version", "Save mine anyway"]
    assert out["current"]["href"].startswith("#/note/") and out["current"]["target"] == "_blank", "in a tab of its own, so the typing is not lost"
    assert "ADDED MEANWHILE" in out["notOverwritten"] and "Typed later" not in out["notOverwritten"] and out["stillThere"] is True
    assert out["mine"] == typed, "written over only because the person said so"


def test_pages_saved_from_chrome_are_together_under_files_oldest_first(stage, tmp_path):
    out = drive(stage, "files.mjs", E2E_PDF=base64.b64encode(made_up_pdf()).decode(), **someone_who_signs_in(stage, tmp_path))
    # The page that was added keeps a link in the text; its card is with the first page's, after it.
    assert out["captured"] == {"inText": [], "links": ["Second page.pdf"], "heading": "Files", "under": ["First page.pdf", "Second page.pdf"]}
    assert out["placed"] == {"inText": ["Manual.pdf"], "links": [], "heading": "", "under": []}, "a PDF placed by hand stays in its place"


def test_a_pdf_opened_from_this_computer_is_saved_as_the_file_it_is(stage, tmp_path):
    local = tmp_path / "On this computer.pdf"
    local.write_bytes(made_up_pdf())
    out = drive(stage, "local.mjs", E2E_LOCAL_FILE=str(local))
    assert out["fileAccess"] is True, "a copy loaded from a folder may read files; one from the store needs the switch turned on"
    assert out["heldBefore"] is False and out["heldAfter"] is True, "access to files is asked for when a file is first saved, not before"
    assert out["first"]["stage"] == "saved", out
    assert out["state"]["stage"] == "saved", out
    assert out["file"]["size"] == stage.pdf_bytes and out["file"]["name"].endswith(".pdf"), "the file itself, byte for byte, not a print of it"


def test_a_web_page_is_kept_as_it_looks_on_the_screen_and_nothing_is_cut_off(stage):
    out = drive(stage, "wide.mjs")
    assert out["state"] == {"stage": "saved", "message": None}
    pdf = out["pdf"]
    assert pdf["startsAsPdf"] and pdf["name"].endswith(".pdf") and pdf["pages"] >= 1
    # The table is 1500 pixels wide, which is 1125 points: the paper is as wide as that and its margins, not a letter page's 612.
    assert pdf["widthInPoints"] > 1125 and round(pdf["heightInPoints"] / pdf["widthInPoints"], 2) == round(11 / 8.5, 2)
    assert out["tabStillOnScreen"] is True
    if shutil.which("pdftotext"):
        text = out["text"]
        assert "SEEN-ON-THE-SCREEN" in text and "FIRST-COLUMN" in text and "LAST-COLUMN" in text, "the whole width of the page"
        assert "ONLY-ON-PAPER" not in text and "glossary-made-up" not in text, "the site's print stylesheet is not what is kept"


@pytest.mark.parametrize("page", ["framed.html", "embedded.html", "objected.html"])
def test_a_pdf_shown_inside_a_web_page_is_saved_as_that_pdf(stage, page):
    out = drive(stage, "shown.mjs", E2E_PAGE=page)
    assert out["state"]["stage"] == "saved", out
    # Printing the page would leave a blank where the PDF is: the PDF itself is kept, byte for byte.
    assert out["file"] == {"name": out["file"]["name"], "size": stage.pdf_bytes, "startsAsPdf": True} and out["file"]["name"].endswith(".pdf")
    assert out["source"] == f"{stage.site}/{page}", "saved from the page the person was on"
    assert out["notesAfter"] == out["notesBefore"] + 1


def test_a_pdf_the_site_will_not_hand_out_twice_is_never_replaced_by_a_web_page(stage):
    out = drive(stage, "shown.mjs", E2E_PAGE="portal.php", E2E_SUBMIT="1")
    # The tab shows the statement the form was answered with. Asked again, the portal answers with its home page.
    assert "POST /portal.php" in stage.asked and stage.asked.count("/portal.php") >= 2
    assert out["state"]["stage"] == "error" and out["state"]["message"] == "This PDF can't be fetched a second time."
    assert "Download it with the arrow" in out["state"]["hint"] and out["state"]["site"] is None
    assert out["notesAfter"] == out["notesBefore"], "nothing is saved in place of the PDF"


def test_a_one_time_pdf_is_kept_as_the_tab_loads_it_again_when_the_person_asks(stage):
    out = drive(stage, "shown.mjs", E2E_PAGE="portal.php", E2E_SUBMIT="1", E2E_AGAIN="1")
    assert out["state"]["stage"] == "error" and out["state"]["again"] is True and out["notesAfter"] == out["notesBefore"]
    assert "as if you pressed Reload" in out["warning"] and "payment" in out["warning"], "the person is told the site is asked again"
    # Loading the tab again sends the form again; the statement it is answered with is kept, byte for byte.
    assert stage.asked.count("POST /portal.php") == 2
    assert out["second"] == {"stage": "saved", "message": None}, out
    assert out["file"] == {"name": out["file"]["name"], "size": stage.pdf_bytes, "startsAsPdf": True} and out["file"]["name"].endswith(".pdf")
    assert out["notesAtTheEnd"] == out["notesBefore"] + 1
    assert out["tabShowsAfter"] == "application/pdf", "the tab is given the same statement, unaltered"

