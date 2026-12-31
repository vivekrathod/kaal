// The notes a page can be added to: the ones changed last, or those that match some words. Asked
// for only once the person chooses "Add to existing". Kaal leaves out receipts and the Trash.

import { api, connect } from "./web/api.js";
import { savingInto } from "./lib.js";

const SHOWN = 8;

// They are the notes of the vault saves go into, and each says so: once picked, that is where it is.
export async function findNotes(query) {
  const { server = "", token = "", vault = "", vaults = [] } = await chrome.storage.local.get(["server", "token", "vault", "vaults"]);
  const into = savingInto(vaults, vault);
  connect(server, token, into ? into.id : "");
  const { result, meta } = query ? await api.searchNotes({ query, limit: SHOWN }) : await api.notes({ limit: SHOWN });
  return { notes: result, total: (meta || {}).total || result.length, vault: into ? into.id : "", vaultName: into ? into.name : "" };
}
