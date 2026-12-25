/* "Create …" from a dropdown (Sidharth, 2026-11-11).
 *
 * When what you type in a master's dropdown is not in its list, the list
 * offers 'Create "<what you typed>"'. That opens the master's own screen in a
 * new browser tab, with the Add form open and the name filled in, so nothing
 * on the screen you were on is lost. Saving there runs the master's full
 * checks (and the server's permission check); the new tab tells the first one
 * over a BroadcastChannel, closes itself, and the dropdown reloads its list and
 * picks the new record.
 */
import { type ReactNode, useEffect, useRef, useState } from "react";
import { showSaved } from "./Saved";

/** What a Combobox needs to offer "Create …" for its master. */
export type Creatable = {
  kind: string; // the master, as in existingHref (ErrorNote.tsx): "unit", "brand", ...
  href: (name: string) => string; // its screen with ?new=<name>
  reload: () => unknown; // reload the dropdown's list (may return a promise)
};

const CHANNEL = "myerp-created";

export type Created = { kind: string; id: number; name: string; fromTab?: boolean };

/* A form saved in THIS tab goes back to its list in the same tab (Sidharth, 2026-11-25), so the
 * list was not on screen to hear the message and showed the old rows until a refresh
 * (Sidharth, 2026-12-10). The last record saved here is kept for a short while, and a list
 * that opens in that time takes it as if it had just been told. */
const REPLAY_MS = 30_000;
let lastHere: { record: Created; at: number } | null = null;

function tell(record: Created, keep: boolean) {
  // Only list messages ("…_saved") are kept: a dropdown opened later must not pick a record
  // by itself.
  if (keep) lastHere = { record, at: Date.now() };
  try {
    const channel = new BroadcastChannel(CHANNEL);
    channel.postMessage(record);
    channel.close();
  } catch {
    // Very old browsers: the person picks the new record by hand.
  }
}

/** The name to start an Add form with when this tab was opened by "Create …"
 * (#/units?new=Kilogram), or null. */
export function newName(): string | null {
  const query = window.location.hash.split("?")[1] ?? "";
  const name = new URLSearchParams(query).get("new");
  return name && name.trim() ? name.trim() : null;
}

/** `?new=<name>` for this page, read once when it opens. */
export function useNewName(): string | null {
  const [name] = useState(newName);
  return name;
}

/** Call after a master's Add form saves. Tells the tab that asked for it,
 * and closes this tab if it was opened for that. */
export function announceCreated(kind: string, record: { id: number; name: string }) {
  const opened = newName() !== null;
  tell({ kind, id: record.id, name: record.name, fromTab: opened }, false);
  if (opened) window.close(); // allowed: the tab was opened by script
}

/** Listen for records of `kind` saved in another tab, or saved in this tab just before this
 * screen opened (a form's Save, then "Close" back to the list). */
export function useCreated(kind: string | undefined, onCreated: (c: Created) => void) {
  const handler = useRef(onCreated);
  handler.current = onCreated;
  useEffect(() => {
    if (!kind) return;
    const kept = lastHere;
    if (kept && kept.record.kind === kind && Date.now() - kept.at < REPLAY_MS) {
      handler.current(kept.record);
    }
    if (typeof BroadcastChannel === "undefined") return;
    const channel = new BroadcastChannel(CHANNEL);
    channel.onmessage = (e: MessageEvent<Created>) => {
      if (e.data?.kind !== kind) return;
      // The "Create …" tab closed as it saved: say so here, in the form that asked for it.
      if (e.data.fromTab) showSaved("Record Saved", e.data.name);
      handler.current(e.data);
    };
    return () => channel.close();
  }, [kind]);
}

/** Open the master's screen in a new tab, with the Add form filled in. */
export function openCreate(create: Creatable, name: string) {
  window.open(create.href(name), "_blank");
}

/** "Create …" for the master whose screen is at #/<page> (for example
 * "units" or "companies/3/branches"). */
export function creatable(kind: string, page: string, reload: () => unknown, extra = ""): Creatable {
  return {
    kind,
    href: (name) => `${window.location.pathname}${window.location.search}#/${page}?new=${encodeURIComponent(name)}${extra ? `&${extra}` : ""}`,
    reload,
  };
}

/** Tell the other tabs a record of `kind` was saved (for a list to refresh and select it). */
export function announceSaved(kind: string, record: { id: number; name: string }) {
  tell({ kind, id: record.id, name: record.name }, true);
}

/** "Close" / "Cancel" on a page: back to the screen it was opened from in this tab
 * (Sidharth, 2026-11-25). A tab opened by the page itself ("Create …", print, Ctrl+click) is
 * closed; a tab the person opened by hand cannot be closed by script, so after a moment `stay`
 * runs instead (show the list there). */
export function closeThisTab(stay: () => void) {
  if (window.history.state?.myerpBack) {
    window.history.back();
    return;
  }
  window.close();
  setTimeout(() => {
    if (!window.closed) stay();
  }, 300);
}

/** "Save" on a master form only saves and stays on the form (Sidharth, 2026-12-18: going back to
 * the list after Save was irritating); "Close" goes back. After a Save the address becomes the
 * saved record's own form (`?form=<id>`, so a new record continues as "Edit") with a `saved` mark,
 * and the screen opens it afresh with what the server now holds. A tab opened by "Create …" in a
 * dropdown (`?new=`) still closes on Save, as the form it came from is waiting for the record.
 * Without `saved` (Cancel, Close) it is `closeThisTab`. */
export function closeOrStay(saved: { id: number; name?: string } | undefined, stay: () => void) {
  const [path, query = ""] = window.location.hash.split("?");
  const params = new URLSearchParams(query);
  const andNew = saveAndNewAsked && offersSaveAndNew();
  saveAndNewAsked = false;
  if (!saved || params.has("new")) {
    closeThisTab(stay);
    return;
  }
  // "Save & New": a blank Add form again (the same `?form=new…`, so a warehouse or group chosen
  // with it stays), naming the record just saved in the band.
  const form = params.get("form") ?? "";
  params.set("form", andNew ? (form.startsWith("copy-") ? "new" : form) : String(saved.id));
  params.delete("savedname");
  if (andNew && saved.name) params.set("savedname", saved.name);
  params.set("saved", String(Date.now()));
  window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${path}?${params}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

let saveAndNewAsked = false;

/** "Save & New" (Sidharth, 2026-12-20) is offered on a master's Add form (`?form=new…`, or a
 * Duplicate's `?form=copy-…` or a new sub-group's `?form=sub-…`), never on an Edit form nor in a tab opened by "Create …" from a
 * dropdown (`?new=`), which closes on Save. */
export function offersSaveAndNew(): boolean {
  const params = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  const form = params.get("form") ?? "";
  return !params.has("new") && ["new", "copy-", "sub-"].some((start) => form.startsWith(start));
}

/** Save and, on an Add form, "Save & New" for the band of a master form `formId`. "Save & New"
 * saves like Save, then `closeOrStay` opens a blank Add form instead of the saved record. Save
 * comes first in the page so that Enter in a field means Save; the styles put it last. */
export function SaveButtons(props: { formId: string; busy?: boolean }) {
  return (
    <>
      <button type="submit" form={props.formId} disabled={props.busy} className="save-last" onClick={() => (saveAndNewAsked = false)}>
        Save
      </button>
      {offersSaveAndNew() && (
        <button type="submit" form={props.formId} disabled={props.busy} className="link" onClick={() => (saveAndNewAsked = true)}>
          Save &amp; New
        </button>
      )}
    </>
  );
}

/** When the form on screen was last saved (`?saved=`), as "Saved at 3:15 PM", or after "Save &
 * New" as '"Packing Material" saved at 3:15 PM'; empty otherwise. */
export function savedNote(): string {
  const params = new URLSearchParams(window.location.hash.split("?")[1] ?? "");
  const at = Number(params.get("saved"));
  if (!(at > 0)) return "";
  const time = new Date(at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  const name = params.get("savedname");
  return name ? `"${name}" saved at ${time}` : `Saved at ${time}`;
}

/** The green band's line under the title, with "Saved at …" after a Save. */
export function withSavedNote(sub: ReactNode): ReactNode {
  const note = savedNote();
  if (!note) return sub;
  return sub ? (
    <>
      {sub} · {note}
    </>
  ) : (
    note
  );
}

/** "Create …" in an item picker: the Add item form, name filled in (Items.tsx reads `?new=`). */
export function itemCreatable(reload: () => unknown): Creatable {
  return creatable("item", "items", reload, "form=new");
}

/** "Create …" in a picker of one company's customers or suppliers (their ledgers): the
 * company's Add ledger form under Sundry Debtors or Creditors. */
export function ledgerPartyCreatable(side: "customer" | "supplier", companyId: number, reload: () => unknown): Creatable {
  return creatable("ledger", `companies/${companyId}/ledgers`, reload, `form=new-${side}`);
}

/** "Create …" in a picker of customers or suppliers shared by all companies (their parties,
 * such as an item's customer): added as a ledger of `companyId`, the company being worked in;
 * the picker takes the party the ledger was made for. */
export function partyCreatable(side: "customer" | "supplier", companyId: number, reload: () => unknown): Creatable {
  return creatable("party", `companies/${companyId}/ledgers`, reload, `form=new-${side}`);
}

// Whether the signed-in person may add masters ("masters.edit"), set by the Shell (App.tsx) as it
// draws, for forms deep in a screen that have no session at hand: "Create …" shows only then.
let addsMasters = false;
export function setCanAddMasters(may: boolean) {
  addsMasters = may;
}
export function canAddMasters(): boolean {
  return addsMasters;
}

// The company being worked in (the Shell's company picker), for "Create …" in a picker of customers or
// suppliers shared by all companies: the new one is added as that company's ledger.
let workingCompany: number | undefined;
export function setWorkingCompany(id: number | undefined) {
  workingCompany = id;
}
export function getWorkingCompany(): number | undefined {
  return workingCompany;
}

/** "Create …" for a shared customer or supplier picker, when the person may add masters and a company
 * is chosen; otherwise undefined (no "Create …"). */
export function sharedPartyCreatable(side: "customer" | "supplier", reload: () => unknown): Creatable | undefined {
  return addsMasters && workingCompany ? partyCreatable(side, workingCompany, reload) : undefined;
}
