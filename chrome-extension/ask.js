// The question asked before a page is saved as a note: what to call it. The popup and the side
// panel show this same form. It only asks: the answer is handed to whoever showed it, and
// nothing has been read from the page or sent anywhere until then.

import { NAME_LIMIT, cleanName } from "./lib.js";

const element = (tag, attributes = {}, ...children) => {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
  made.append(...children);
  return made;
};

// `name` is the name offered. An emptied box means that one.
export function askForm({ name, onSave, onCancel }) {
  const box = element("input", { id: "ask-name", type: "text", maxlength: NAME_LIMIT, autocomplete: "off" });
  box.value = name;
  const save = element("button", { type: "submit", class: "button primary" }, "Save");
  const cancel = element("button", { type: "button", class: "button" }, "Cancel");
  const form = element("form", { class: "ask" }, element("label", { for: "ask-name" }, "Name of the note"), box, element("div", { class: "actions" }, save, cancel));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (save.disabled) return;   // Enter pressed twice is one save
    save.disabled = true;
    cancel.disabled = true;
    onSave({ name: cleanName(box.value) || name });
  });
  cancel.addEventListener("click", onCancel);
  // Selected, so that Enter keeps the name and typing replaces it. A long one is shown from its start.
  return { form, focus: () => { box.focus(); box.select(); box.scrollLeft = 0; } };
}
