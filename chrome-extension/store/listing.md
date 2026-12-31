# Chrome Web Store listing

What to enter in the Chrome Web Store Developer Dashboard for Kaal for Chrome.
Field limits are in the headings; `tests/test_store_material.py` checks that
the text fits them and that the pictures here are the sizes the store wants.

Published: version 1.2.0 was approved in November 2026 and is listed at
<https://chromewebstore.google.com/detail/kaal/jimjfomjjedakpipjfpagdmkecjiehll>.
For a new version, raise `version` in the manifest, build the zip, upload it on
the item's Package tab and submit again; the same test instructions and demo
server serve the new review.

## The package

```bash
bin/package-extension.py
```

writes `dist/kaal-chrome-VERSION.zip` from exactly the files the extension
uses (it follows them from `manifest.json`), leaving out the README and this
folder, and prints what went in. `bin/package-extension.py --check FILE.zip`
unpacks a zip and checks that every file its manifest, pages and scripts name
is in it, and that its version is the one in `manifest.json`. Upload that zip.

The zip's `manifest.json` has no `key` field: the store gives the extension an
id of its own and does not take a key from the package. Kaal's server only
answers an extension whose id it knows, both for saving and for "Connect with
my Kaal sign-in".

The store's copy has the id `jimjfomjjedakpipjfpagdmkecjiehll`. A Kaal server
from 1.0.0-rc2 on knows it, beside the id of the copy loaded from this folder
(`STORE_EXTENSION_ID` and `OFFICIAL_EXTENSION_ID` in `kaal/server.py`), so
nothing needs setting. An older server's operator lets the store's copy in by
naming both ids (the setting replaces the list):

```
KAAL_EXTENSION_IDS=ebmkcbpcihgiaoimcpncmadadogclmld,jimjfomjjedakpipjfpagdmkecjiehll
```

The demo server the reviewer uses must run 1.0.0-rc4 or later: from 1.5.0 on the
extension can add to a note, which an older server cannot.

## Store listing tab

### Name (75 characters)

Taken from the manifest's `name`.

```text
Kaal
```

### Summary (132 characters)

Taken from the manifest's `description`; change it there.

```text
Save the page in front of you to your own Kaal server as a regular note or a medical receipt.
```

### Description (16000 characters)

```text
Kaal for Chrome saves what you are looking at to your own Kaal server: a private vault for notes, documents and medical receipts that you, or someone you trust, run. It needs a Kaal server; Kaal is free, open-source software that installs with one command.

CHOOSE WHAT TO SAVE
Click the Kaal icon and choose "Save as medical receipt" or "Save as regular note". Opening the popup doesn't save anything.
• A note is named before it is saved: the page's title is filled in, so press Enter to keep it or type your own.
• Or add the page to a note you already have: find it by its title or its text, and the page goes at the end.
• A web page is kept as a PDF, printed by Chrome from the tab you are looking at, so a page behind a sign-in is saved as you see it.
• A PDF, or a file you link to, is kept exactly as it is.
• Right-click a page, a link or selected text for the same choices.
• Keyboard: Alt+Shift+K opens Kaal. Alt+Shift+S, then Enter, saves the page.

MEDICAL RECEIPTS, CHECKED ON THE SPOT
Saving a medical receipt opens Chrome's side panel beside the page, with the values Kaal read (amount, dates, patient, provider, insurer) and the line of the receipt each came from. "Looks right" marks it reviewed; "Save for later" leaves it to check another time. The number on the icon is how many receipts are waiting.

Your notes, and for receipts the totals per person and year and reimbursements, are in Kaal's web app and in Kaal for iPhone.

PRIVATE BY DESIGN
• What you save goes only to the Kaal server you connect. Nothing goes to Kaal's authors: no analytics, no ads, no tracking.
• You connect it by signing in on your Kaal's own page. The extension never sees your password, and gets a token of its own that you can revoke.
• If you share vaults with your household, the popup says which vault a save goes into and lets you choose.
• The extension asks for no access to websites of its own. It reads the page you save through that tab, at the moment you save, and nothing else. Chrome's warning when you install it is broad because of the debugger permission, which Chrome describes for everything a debugger could do; this extension uses it only on the tab you save, while it saves.
• If a file cannot be read that way, it offers to ask Chrome for access to that one site, and only if you press the button.

Setting up: in the extension's Settings, enter your Kaal's address and press "Connect with my Kaal sign-in". Kaal's own sign-in page opens; sign in as you usually do and press Allow. If that browser was already signed in for a while, Kaal asks for your password again before Allow. (Or paste a token made in the web app under Settings → Tokens.) Whoever runs your Kaal server may need to allow this extension first: see the support page.

Kaal is free and open source under the Apache License 2.0.
```

### Category

Productivity → Tools.

### Language

English.

### Pictures

| Field | File |
|---|---|
| Store icon (128 x 128) | `chrome-extension/icons/icon-128.png` |
| Screenshot 1 (1280 x 800) | `1-name-a-note.png`: the popup on an ordinary page, about to save it as a note, with its name filled in and the choice of adding to an existing one |
| Screenshot 2 | `2-web-notes.png`: the notes, the web app's first screen |
| Screenshot 3 | `3-web-note.png`: a note, with a table and a PDF, in the web app |
| Screenshot 4 | `4-check-a-receipt.png`: a medical receipt checked in the side panel beside the page it came from |
| Screenshot 5 | `5-web-totals.png`: receipts added up, and what is still to claim |
| Small promo tile (440 x 280) | `promo-tile-440x280.png` |

Every page in them is made up: the guide, the clinic, the people and the amounts.
`chrome-extension/store/make-screenshots.sh` takes them again after the
screens change, against a throwaway Kaal holding made-up data.

### Addresses

| Field | Address |
|---|---|
| Official URL / homepage | `https://OWNER.github.io/REPO/` |
| Support URL | `https://OWNER.github.io/REPO/support.html` |

`OWNER` and `REPO` are the repository's GitHub owner and name; see
`ios/AppStore/listing.md` for publishing these pages with GitHub Pages.

## Privacy practices tab

### Single purpose

```text
Save the web page, PDF or file in the current tab to the user's own Kaal server, and let the user check a saved medical receipt's values in the side panel beside the page it came from.
```

### Why each permission is needed

**activeTab**

```text
To know which page the user means when they click the toolbar button, a right-click entry or the keyboard shortcut, and to read that page's address and title, which are saved with it. The extension has no other access to tabs or pages.
```

**alarms**

```text
Every ten minutes, asks the user's own Kaal server how many receipts are waiting to be checked, to show that number on the toolbar icon, and for the host names of the sites that receipts in the user's vault were saved from, so that the Alt+Shift+S keyboard shortcut can tell those sites from others, and for the names of the user's vaults there, so that the popup can say where a save goes.
```

**contextMenus**

```text
Adds two right-click entries: "Save to Kaal…" for a page, a link or selected text, and "Save as medical receipt" for a page or a link.
```

**debugger**

```text
The extension attaches only to the chosen tab, only after Save. Runtime.evaluate uses two fixed expressions: "document.contentType" identifies the document; the other reads a blob PDF's own object URL (up to 16 MiB) without reloading or retaining the URL. Page.getFrameTree checks the selected document. For web pages: Page.getLayoutMetrics, Emulation.setEmulatedMedia and Page.printToPDF keep the screen styles and width. For ordinary PDFs and links: Network.loadNetworkResource, IO.read and IO.close read the file through that tab. Only when asked to "Load it again and save": Page.reload, Fetch.enable, Fetch.getResponseBody, Fetch.continueRequest and Fetch.disable copy the PDF as it arrives and leave the site's reply unaltered. Chrome shows its debugging bar until the extension detaches.
```

**identity**

```text
Used for one thing: the "Connect with my Kaal sign-in" button on the settings page calls chrome.identity.launchWebAuthFlow to open the sign-in page of the user's own Kaal server (the address they typed) in a window of its own, and to receive the single-use code that server sends back to the extension's own chromiumapp.org address. The extension exchanges the code, with a secret that never left it (PKCE), for a token for that server. It never calls getAuthToken or getProfileUserInfo, has no "oauth2" section and no "identity.email" permission, and gets no access to the user's Google account, Chrome profile or email address.
```

**sidePanel**

```text
After the user saves a medical receipt, shows Kaal's review screen in the side panel beside the page it came from, so the values read from it can be checked against the page. When a save is started with the keyboard shortcut or a right-click entry, the side panel asks for the note's name, or which existing note to add to, and says how the save went.
```

**storage**

```text
Keeps, on this computer, the address of the user's Kaal server, the token that server gave the extension (or one the user pasted), the names of the user's vaults on that server and the one they chose to save into, the host names of the sites that receipts in their vault were saved from (the ones saved here, and the list their server gives), and the progress of a save being asked about or under way: the page's address and title, the note's name, the title of the note it is added to and any text selected (session storage, cleared when Chrome closes).
```

**Host permission (optional_host_permissions)**

```text
Not requested at install: the extension asks for no access to websites of its own. Only when a file cannot be read through the tab, and the user presses "Let Kaal fetch from <that site>", does the extension ask Chrome for access to that one site, so it can fetch the file directly. The user answers Chrome's own prompt, and can take the access back on the extension's page. The second pattern, file:///*, is for a PDF or other file the user has opened from their own computer: Chrome gives neither a tab nor the debugger a way to read one, so when the user presses Save on such a tab the extension asks for access to file addresses and reads that one file. Chrome grants this only if the user has themselves turned on "Allow access to file URLs" for the extension, which is off when it is installed.
```

(The manifest names every site, `*://*/*`, and file addresses, `file:///*`, as
*optional*. That grants nothing by itself; it only lets the extension ask for
one site at a time, or for files on the computer when one is saved. Chrome's
install warning, "Read and change all your data on all websites", comes from
the debugger permission, not from this.)

### Remote code

No, I am not using remote code. Every script is in the package; the
extension loads nothing to run from anywhere else.

### Data usage

Tick these, because a save sends them to the user's own Kaal server (and to
nowhere else):

- **Personally identifiable information**: names and other details printed on
  saved pages and receipts.
- **Health information**: medical receipts.
- **Financial and payment information**: amounts paid, on receipts.
- **Authentication information**: the token for the user's Kaal server, sent
  only to that server. The user's password is typed into their server's own
  page and never reaches the extension.
- **Website content**: the pages, files and text the user saves, with each
  page's title and address.

Leave the rest unticked: the extension does not read browsing history,
messages, location or activity on pages; it sees a page only when the user
saves it.

Then certify all three statements: the data is not sold or transferred to
third parties, not used or transferred for anything unrelated to the single
purpose, and not used to decide creditworthiness or for lending.

### Privacy policy URL

```text
https://OWNER.github.io/REPO/privacy.html
```

## Test instructions (for the reviewer)

The dashboard has a field for these. They need the same demo server as the
iPhone app's review (see `ios/AppStore/review-notes.md`), running Kaal 1.0.0-rc4
or later: one before 1.0.0-rc2 answers "This Kaal does not know that extension",
and one before 1.0.0-rc4 cannot add to a note. Try the steps yourself before submitting, with a
copy that has the store's extension id: a draft cannot be installed from the
store, so unzip the uploaded package, put the store item's public key (the
dashboard's Package tab, "View public key", the text between the BEGIN and
END lines) in its manifest as `"key"`, and load that folder with "Load
unpacked" on `chrome://extensions`. Chrome then gives it the store's id.

In the text, DEMO-ADDRESS is the demo's https address and DEMO-PASSWORD the
reviewer's password: the `KAAL_DEMO_PASSWORD` line of
`deploy/demo/kaal-demo.env` on the demo's machine (not
`KAAL_DEMO_ADMIN_PASSWORD`, which is the administrator's).

```text
Kaal for Chrome needs a Kaal server. Use our demo server, which holds only made-up data.
1. Open the extension's Settings (the button in its popup). Type the address DEMO-ADDRESS and press "Connect with my Kaal sign-in". The demo server's sign-in page opens in a window: sign in with the name reviewer and the password DEMO-PASSWORD, then press Allow. (If the window shows Allow at once because this browser was signed in to the demo server earlier, it asks for the same password before Allow.) The settings page says "Connected as …". (The identity permission is used only for this window.)
2. Open any web page and click the Kaal icon, then "Save as regular note". The popup asks for the note's name, with the page's title filled in: press Enter. Chrome shows its debugging bar for a moment while the page is printed to a PDF. The popup says "Saved to Kaal." with a link to the note. To add the page to that note instead, click "Save as regular note" again, then "Add to existing", pick the note and press Save.
3. To try a receipt: open a page with a receipt or invoice on it (any page will do), click the Kaal icon, then "Save as medical receipt". The side panel opens with what Kaal read; press "Looks right" or "Save for later".
4. To see everything saved: open DEMO-ADDRESS in a tab and, if it asks, sign in with the same name and password.
```

## Distribution tab

Public, every region, free.
