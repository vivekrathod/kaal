"""Adding a page, a file or selected text to the end of a note that exists, and noticing a stale edit."""
import json
import re
import shutil
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import kaal.core as kaal
from kaal import server, tokens
from tests.test_isolation import MINIMAL_PDF, fingerprint

ROOT = Path(__file__).resolve().parents[1]
WHEN = "2026-12-30T18:00:00Z"


@pytest.fixture()
def desk(tmp_path):
    saved = kaal.VAULT
    kaal.configure_vault(tmp_path / "vault")
    kaal.call_captured(kaal.init_vault, SimpleNamespace())
    settings = server.Settings(home=tmp_path, vault=kaal.VAULT, tokens_file=tmp_path / "tokens.json", tmp_dir=tmp_path / "tmp", max_upload_bytes=12 * 1024 * 1024, rate_per_minute=100_000)
    store = tokens.TokenStore(settings.tokens_file)
    secrets = {name: store.create(name, scopes)[1] for name, scopes in {
        "full": ["read", "reveal", "write", "delete", "admin"], "reader": ["read", "reveal"], "listing": ["read"], "writer": ["write"]}.items()}
    client = TestClient(server.create_app(settings), raise_server_exceptions=False)

    def call(method, path, *, who="full", ok=200, **more):
        response = client.request(method, path, headers={"Authorization": f"Bearer {secrets[who]}"}, **more)
        assert response.status_code == ok, f"{method} {path}: {response.status_code} {response.text[:300]}"
        return response.json().get("result") if ok == 200 else response.json()

    def make(title="Boiler", body="First line.\n", tags=("home",)):
        return call("POST", "/v1/library/notes", json={"title": title, "body": body, "tags": list(tags)})["note"]["id"]

    def show(note):
        return call("GET", f"/v1/library/notes/{note}")["note"]

    def add_file(note, name="Page title.pdf", content=MINIMAL_PDF, ok=200, who="full", **fields):
        return call("POST", f"/v1/library/notes/{note}/captures", ok=ok, who=who, files={"file": (name, content, "application/octet-stream")},
                    data={"title": "Page title", "source_url": "https://example.com/path?token=secret#part", "source_title": "Page title", "captured_at": WHEN, **fields})

    def add_text(note, text="the chosen words", ok=200, who="full", **fields):
        return call("POST", f"/v1/library/notes/{note}/captures/text", ok=ok, who=who,
                    json={"text": text, "title": "Page title", "source_url": "https://example.com/path?token=secret", "source_title": "Page title", "captured_at": WHEN, **fields})

    yield SimpleNamespace(call=call, make=make, show=show, add_file=add_file, add_text=add_text, client=client, vault=tmp_path / "vault", settings=settings)
    kaal.configure_vault(saved)


def test_a_file_is_added_at_the_end_of_a_note_under_its_own_heading(desk):
    note = desk.make()
    before = desk.show(note)
    answer = desk.add_file(note)
    after = desk.show(note)
    file = after["attachments"][0]
    assert after["body"] == ("First line.\n\n---\n\n## Page title\n\nCaptured at: 2026-12-30T18:00:00Z\nSource URL: https://example.com/path\n\n"
                             f"[Page title.pdf](attachment:{file['id']})\n")
    assert (answer["status"], answer["id"], answer["attachment"]["id"], answer["note"]["revision"]) == ("appended", note, file["id"], after["revision"])
    # The note is still the note it was; the file records where it came from.
    assert {key: after[key] for key in ("title", "tags", "created", "sensitivity", "storage")} == {key: before[key] for key in ("title", "tags", "created", "sensitivity", "storage")}
    assert "source" not in after and file["source"] == {"type": "browser-capture", "captured_at": WHEN, "url": "https://example.com/path", "title": "Page title"}
    assert desk.client.get(f"/v1/notes/{note}/attachments/{file['id']}/content", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert desk.call("GET", "/v1/library/notes")[0]["id"] == note


def test_selected_text_goes_in_the_files_place_and_the_newest_is_last(desk):
    note = desk.make()
    desk.add_text(note, "the first words")
    answer = desk.add_text(note, "  the second words\non two lines ", title="Another page")
    body = desk.show(note)["body"]
    assert body == ("First line.\n\n---\n\n## Page title\n\nCaptured at: 2026-12-30T18:00:00Z\nSource URL: https://example.com/path\n\nthe first words\n"
                    "\n---\n\n## Another page\n\nCaptured at: 2026-12-30T18:00:00Z\nSource URL: https://example.com/path\n\nthe second words\non two lines\n")
    assert answer["status"] == "appended" and "attachment" not in answer
    assert desk.call("POST", "/v1/library/search", json={"query": "second words"})[0]["id"] == note, "the added text is found at once"


def test_what_the_page_says_cannot_change_the_notes_layout(desk):
    note = desk.make()
    desk.add_text(note, title="  *Bold* [x](https://evil.example)\r\nSource URL: https://evil.example/?a=1 `code` <img src=x> C# ",
                  captured_at="now\nSource URL: https://evil.example/?b=2")
    lines = desk.show(note)["body"].split("\n")
    heading = lines[4]
    assert heading == r"## \*Bold\* \[x\](https://evil.example) Source URL: https://evil.example/?a=1 \`code\` &lt;img src=x> C# #"
    assert lines[6] == "Captured at: now Source URL: https://evil.example/?b=2"
    assert [line for line in lines if line.startswith("Source URL:")] == ["Source URL: https://example.com/path"]
    # Without a name the page's title is the heading, and without that the file's name.
    desk.add_file(note, name="old_tax-return.pdf", title="", source_title="", source_url="javascript:alert(1)")
    tail = desk.show(note)["body"].split("---")[-1]
    assert "\n## old tax return\n" in tail and "Source URL" not in tail
    desk.add_file(note, name="beds [2].png", content=b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
    assert re.search(r"\n!\[beds 2\.png\]\(attachment:[0-9a-f]{12}\)\n$", desk.show(note)["body"]), "a picture is shown as one"


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_web_app_shows_the_heading_as_the_page_wrote_it(desk, tmp_path):
    titles = ["Plain title | Site", "*Bold* _soft_ snake_case ~~gone~~", "C#", r"back\slash \* [a](b) `code`", "<img src=:/0123> <br> &lt; & Q&A", "# not a heading #"]
    note = desk.make()
    for title in titles:
        desk.add_text(note, title=title)
    (tmp_path / "markdown.mjs").write_text((ROOT / "kaal" / "web" / "markdown.js").read_text())
    (tmp_path / "case.mjs").write_text("""
import { renderMarkdown } from "./markdown.mjs";
import { readFileSync } from "node:fs";
const tree = renderMarkdown(readFileSync(process.argv[2], "utf8"), { resource: () => null });
console.log(JSON.stringify({ headings: tree.filter((n) => n.tag === "h2").map((n) => n.children), rules: tree.filter((n) => n.tag === "hr").length }));
""")
    (tmp_path / "note.md").write_text(desk.show(note)["body"])
    done = subprocess.run(["node", str(tmp_path / "case.mjs"), str(tmp_path / "note.md")], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert ["".join(parts) for parts in out["headings"]] == titles, "text only, exactly as it was, with nothing made of it"
    assert out["rules"] == len(titles)


def test_only_an_ordinary_note_of_this_vault_can_be_added_to(desk):
    note, trashed = desk.make(), desk.make("Old")
    desk.call("POST", f"/v1/library/notes/{trashed}/trash")
    receipt = desk.call("POST", "/v1/medical/receipts", files={"file": ("receipt.txt", b"Amount paid: $12.50\n", "text/plain")})["id"]
    before = fingerprint(desk.vault)
    for target, status in ((trashed, 400), (receipt, 400), ("0" * 12, 404)):
        for add in (desk.add_file, desk.add_text):
            add(target, ok=status)
    # Reading is not enough, and neither is no text at all.
    desk.add_file(note, who="reader", ok=403)
    desk.add_text(note, who="reader", ok=403)
    desk.add_text(note, text="   ", ok=400)
    assert fingerprint(desk.vault) == before, "nothing was written"
    # Someone who may only add things is not told what the note holds.
    told = desk.add_text(note, who="writer")
    assert told["id"] == note and "Boiler" not in json.dumps(told) and "revision" not in json.dumps(told)


def test_a_caller_without_reveal_sees_only_the_host_of_what_was_added(desk):
    note = desk.make()
    desk.add_file(note)
    shown = desk.call("GET", f"/v1/notes/{note}", who="listing")
    assert "example.com/path" not in json.dumps(shown)


def test_an_append_that_would_make_the_note_too_long_to_edit_is_refused(desk):
    note = desk.make(body="x" * 999_900)
    before = fingerprint(desk.vault)
    assert "too long" in desk.add_file(note, ok=400)["error"] and "too long" in desk.add_text(note, ok=400)["error"]
    assert fingerprint(desk.vault) == before
    # What still fits is taken, and the editors can save the note afterwards.
    note = desk.make(body="x" * 999_000)
    desk.add_text(note, text="y")
    shown = desk.show(note)
    desk.call("PUT", f"/v1/library/notes/{note}", json={"title": shown["title"], "body": shown["body"], "tags": shown["tags"]})


def test_a_large_file_may_be_added(desk):
    note = desk.make()
    desk.add_file(note, name="large.bin", content=b"0" * (9 * 1024 * 1024))
    assert desk.show(note)["attachments"][0]["size"] == 9 * 1024 * 1024
    assert server.UPLOAD_ROUTE.fullmatch("/v1/library/notes/0123456789ab/captures") and not server.UPLOAD_ROUTE.fullmatch("/v1/library/notes/0123456789ab/captures/text")


@pytest.mark.parametrize("broken", ["write_attachment_metadata", "write_library_note", "last_save"])
def test_a_failure_part_way_leaves_the_note_as_it_was(desk, monkeypatch, broken):
    note = desk.make()
    desk.add_file(note)
    before = fingerprint(desk.vault)
    if broken == "last_save":
        saves, original = [], kaal.save_index

        def save(index, **more):
            saves.append(1)
            if len(saves) == 2:   # the first records the file, the second the text
                raise OSError("made-up full disk")
            original(index, **more)
        monkeypatch.setattr(kaal, "save_index", save)
    elif broken == "write_library_note":
        original_write = kaal.write_library_note

        def write(meta, content):
            original_write(meta, content)
            raise OSError("made-up full disk")
        monkeypatch.setattr(kaal, broken, write)
    else:
        def refuse(*args, **more):
            raise kaal.KaalError("made-up trouble")   # a KaalError is not an Exception
        monkeypatch.setattr(kaal, broken, refuse)
    desk.add_file(note, name="second.pdf", ok=400 if broken == "write_attachment_metadata" else 500)
    monkeypatch.undo()
    assert fingerprint(desk.vault) == before, "no file left behind, and the text and the index as they were"
    desk.add_file(note, name="second.pdf")
    assert [file["name"] for file in desk.show(note)["attachments"]] == ["Page title.pdf", "second.pdf"]


def test_what_is_added_is_encrypted_and_the_note_keeps_its_label(desk):
    note = desk.call("POST", "/v1/notes", json={"title": "Public", "body": "made-up words", "sensitivity": "public"})["id"]
    label = desk.show(note)["sensitivity"]
    desk.add_file(note, name="marker.txt", content=b"ocelot in a file\n")
    desk.add_text(note, "ocelot in the text")
    after = desk.show(note)
    assert label == "public" == after["sensitivity"] and after["storage"] == "encrypted"
    for path in desk.vault.rglob("*"):
        assert not path.is_file() or b"ocelot" not in path.read_bytes(), path.name
    assert desk.call("GET", "/v1/verify")["status"] == "ok"


def test_two_things_added_at_once_are_both_kept(desk):
    note = desk.make()
    threads = [threading.Thread(target=desk.add_text, args=(note, f"words number {number}")) for number in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    body = desk.show(note)["body"]
    assert all(body.count(f"words number {number}\n") == 1 for number in range(6)) and body.count("\n---\n") == 6


# --- a stale edit

def test_saving_a_copy_opened_before_the_note_changed_is_refused(desk):
    note = desk.make()
    opened = desk.show(note)
    assert re.fullmatch(r"[0-9a-f]{64}", opened["revision"])
    desk.add_text(note, "added meanwhile")
    mine = {"title": opened["title"], "tags": opened["tags"], "body": "First line, edited.\n"}
    before = fingerprint(desk.vault)
    refused = desk.call("PUT", f"/v1/library/notes/{note}", ok=409, json={**mine, "revision": opened["revision"]})
    assert refused["kind"] == "conflict" and "changed" in refused["error"] and fingerprint(desk.vault) == before
    assert "added meanwhile" in desk.show(note)["body"]

    # From the current copy it is saved, and the answer carries the revision the next save needs.
    saved = desk.call("PUT", f"/v1/library/notes/{note}", json={**mine, "revision": desk.show(note)["revision"]})["note"]
    assert saved["revision"] == desk.show(note)["revision"] != opened["revision"]
    desk.call("PUT", f"/v1/library/notes/{note}", json={**mine, "body": "And again.\n", "revision": saved["revision"]})


def test_the_revision_follows_the_title_the_tags_and_the_text_and_nothing_else(desk):
    note = desk.make()
    first = desk.show(note)["revision"]
    created = desk.call("POST", "/v1/library/notes", json={"title": "New", "body": "x"})["note"]
    assert created["revision"] == desk.show(created["id"])["revision"], "a note just made can be edited straight away"
    desk.call("POST", f"/v1/library/notes/{note}/attachments", files={"file": ("a.txt", b"made-up\n", "text/plain")})
    assert desk.show(note)["revision"] == first, "a file attached from the editor does not make the editor's copy stale"
    seen = {first}
    for change in ({"title": "Other"}, {"tags": ["home", "other"]}, {"body": "Other.\n"}):
        shown = desk.show(note)
        desk.call("PUT", f"/v1/library/notes/{note}", json={**{key: shown[key] for key in ("title", "tags", "body")}, **change})
        seen.add(desk.show(note)["revision"])
    assert len(seen) == 4
    assert all("revision" not in entry for entry in desk.call("GET", "/v1/library/notes"))


def test_an_editor_that_sends_no_revision_still_saves(desk):
    # The iPhone app, until it sends one, and the command line.
    note = desk.make()
    desk.add_text(note)
    desk.call("PUT", f"/v1/library/notes/{note}", json={"title": "Boiler", "body": "All of it.\n"})
    assert desk.show(note)["body"] == "All of it.\n"
