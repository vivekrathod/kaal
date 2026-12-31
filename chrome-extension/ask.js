// The question asked before a page is saved as a note: what to call it, or which note to add it
// to. The popup and the side panel show this same form. It only asks: the answer is handed to
// whoever showed it, and nothing has been read from the page or sent anywhere until then. Notes
// are looked for with the function it is given, once "Add to existing" is chosen.

import { NAME_LIMIT, cleanName, noteLine } from "./lib.js";

const PAUSE = 250;   // after the last key, before Kaal is asked

const element = (tag, attributes = {}, ...children) => {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
  made.append(...children);
  return made;
};

// `name` is the name offered. An emptied box means that one.
export function askForm({ name, find, onSave, onCancel }) {
  const choice = (id, text) => element("button", { id, type: "button", class: "segment" }, text);
  const fresh = choice("ask-new", "New note");
  const existing = choice("ask-add", "Add to existing");
  const words = element("input", { id: "ask-find", type: "search", role: "combobox", "aria-autocomplete": "list", "aria-controls": "ask-found", "aria-expanded": "false", maxlength: 200, autocomplete: "off", placeholder: "Search your notes" });
  const found = element("div", { id: "ask-found", role: "listbox", "aria-label": "Notes", class: "list" });
  const told = element("p", { id: "ask-told", class: "hint", role: "status" });
  const finding = element("div", { class: "ask-part" }, element("label", { for: "ask-find" }, "Add to which note?"), words, found, told);
  const target = element("strong", {});
  const change = element("button", { type: "button", class: "button small" }, "Change");
  const picked = element("div", { id: "ask-picked" }, element("span", {}, "Adding to ", target), change);
  const label = element("label", { for: "ask-name" });
  const box = element("input", { id: "ask-name", type: "text", maxlength: NAME_LIMIT, autocomplete: "off" });
  box.value = name;
  const naming = element("div", { class: "ask-part" }, label, box);
  const save = element("button", { type: "submit", class: "button primary" }, "Save");
  const cancel = element("button", { type: "button", class: "button" }, "Cancel");
  const form = element("form", { class: "ask" }, element("div", { class: "segments compact", role: "group", "aria-label": "Where the page goes" }, fresh, existing),
    finding, picked, naming, element("div", { class: "actions" }, save, cancel));

  let adding = false;   // to a note that exists
  let into = null;      // the note picked: { id, title, vault, vaultName }
  let sent = false;
  let offers = [];      // the notes listed
  let active = -1;      // the one Enter picks
  let asked = 0;        // counts the searches, so that only the latest is shown
  let pause = 0;

  const show = () => {
    for (const [button, on] of [[fresh, !adding], [existing, adding]]) {
      button.classList.toggle("active", on);
      button.setAttribute("aria-pressed", String(on));
    }
    finding.hidden = !adding || Boolean(into);
    picked.hidden = !into;
    target.textContent = into ? `“${into.title}”` : "";
    naming.hidden = adding && !into;
    label.textContent = adding ? "Heading in the note" : "Name of the note";
    save.disabled = sent || (adding && !into);
  };
  // Selected, so that Enter keeps the name and typing replaces it. A long one is shown from its start.
  const focus = () => { box.focus(); box.select(); box.scrollLeft = 0; };

  const point = (position) => {
    active = position;
    [...found.children].forEach((row, i) => row.setAttribute("aria-selected", String(i === active)));
    if (active >= 0) {
      words.setAttribute("aria-activedescendant", `ask-note-${active}`);
      found.children[active].scrollIntoView({ block: "nearest" });
    } else words.removeAttribute("aria-activedescendant");
  };
  const list = (notes) => {
    offers = notes;
    found.replaceChildren(...notes.map((note, i) => {
      const row = element("div", { id: `ask-note-${i}`, role: "option", class: "row" }, element("span", { class: "row-main" },
        element("span", { class: "row-title" }, note.title), element("span", { class: "row-sub" }, noteLine(note))));
      row.addEventListener("mousedown", (event) => event.preventDefault());   // the keyboard stays with the search box
      row.addEventListener("click", () => pick(note));
      return row;
    }));
    found.hidden = !notes.length;
    words.setAttribute("aria-expanded", String(Boolean(notes.length)));
    point(notes.length ? 0 : -1);
  };
  const look = async () => {
    const mine = ++asked;
    const query = words.value.trim();
    clearTimeout(pause);
    list([]);   // Enter picks nothing that was found for other words
    told.textContent = "Searching…";
    try {
      const answer = await find(query);
      if (mine !== asked) return;
      list(answer.notes.map((note) => ({ ...note, vault: answer.vault, vaultName: answer.vaultName })));
      if (!answer.notes.length) told.textContent = query ? "No notes match that." : "There are no notes here yet.";
      else told.textContent = query && answer.total > answer.notes.length ? `The first ${answer.notes.length} of ${answer.total}. Type more to narrow it down.` : "";
    } catch (error) {
      if (mine === asked) told.textContent = error.message;
    }
  };
  const stopLooking = () => { asked += 1; clearTimeout(pause); };
  const pick = (note) => {
    stopLooking();
    into = { id: note.id, title: note.title, vault: note.vault, vaultName: note.vaultName };
    show();
    focus();
  };
  const unpick = () => {
    into = null;
    show();
    look();
  };

  fresh.addEventListener("click", () => {
    stopLooking();
    adding = false;
    into = null;
    show();
    focus();
  });
  existing.addEventListener("click", () => {
    if (!adding) {
      adding = true;
      unpick();
    }
    if (!into) words.focus();
  });
  change.addEventListener("click", () => { unpick(); words.focus(); words.select(); });
  words.addEventListener("input", () => {
    stopLooking();
    list([]);
    told.textContent = "Searching…";
    pause = setTimeout(look, PAUSE);
  });
  words.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      if (active >= 0) pick(offers[active]);
    } else if ((event.key === "ArrowDown" || event.key === "ArrowUp") && offers.length) {
      event.preventDefault();
      point((active + (event.key === "ArrowDown" ? 1 : -1) + offers.length) % offers.length);
    }
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (sent || (adding && !into)) return;   // Enter pressed twice is one save
    sent = true;
    stopLooking();
    for (const control of form.querySelectorAll("button, input")) control.disabled = true;
    onSave({ name: cleanName(box.value) || name, into });
  });
  cancel.addEventListener("click", () => { stopLooking(); onCancel(); });
  show();
  // Saves go into another vault now: a note picked in the one before is let go of, and its notes are not offered.
  return { form, focus, vaultChanged: () => { if (adding && !sent) unpick(); } };
}
