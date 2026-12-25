/* "Record Saved" pop-up (Sidharth, 2026-12-25, preview mockups/record-saved/1).
 *
 * After any "Save…" or "Submit…" button the server accepts, a green pop-up shows at the top of
 * the page for 3 seconds: "Record Saved" (masters and inline forms), "Draft Saved" (an entry kept
 * as a draft) or "Submitted", with the record's name or number. It is built once for the whole
 * site: api.ts tells every change it sends ("myerp-write"), ErrorNote.tsx knows the last button
 * pressed, so screens added later get it without code of their own. Where Save goes afterwards
 * is each screen's own business (stay, "Save & New", a "Create …" tab closing). A refused save
 * shows the "Can't save yet" popup instead, never both. "Done" on inline rows saves nothing, so
 * it shows nothing.
 */
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { lastPress } from "./ErrorNote";

type SavedNote = { title: string; detail: string; at: number };

const SAVE_OR_SUBMIT = /^(save|submit)\b(?! as pdf)/i;
// A save can take several requests (the record, then its mail account or lines): the pop-up waits
// this long after the last one, and a refusal in that time stops it.
const SETTLE_MS = 350;
const SHOW_MS = 3000;
// A press older than this is not the reason for a change (a slow save still counts).
const PRESS_WITHIN_MS = 120_000;

let note: SavedNote | null = null;
const listeners = new Set<() => void>();
let host: HTMLElement | null = null;
let hideTimer: number | undefined;

/** Show the pop-up now (also used by a form that got its record from a "Create …" tab). */
export function showSaved(title: string, detail = "") {
  mount();
  note = { title, detail, at: Date.now() };
  listeners.forEach((f) => f());
  window.clearTimeout(hideTimer);
  hideTimer = window.setTimeout(hideSaved, SHOW_MS);
}

function hideSaved() {
  window.clearTimeout(hideTimer);
  note = null;
  listeners.forEach((f) => f());
}

/** The record's name or number, from what the server sent back. */
function labelOf(data: unknown): string {
  if (!data || typeof data !== "object") return "";
  const r = data as Record<string, unknown>;
  for (const key of ["number", "name", "legal_name", "item_name", "title", "code"]) {
    const v = r[key];
    if (typeof v === "string" && v.trim()) return v.trim();
  }
  return "";
}

function titleFor(press: string, data: unknown): string {
  if (/^submit/i.test(press)) return "Submitted";
  const status = data && typeof data === "object" ? (data as { status?: unknown }).status : undefined;
  return status === "draft" ? "Draft Saved" : "Record Saved";
}

// The press already answered (its time): one pop-up per press.
let answered = 0;
let pending: { at: number; data: unknown; timer: number } | null = null;

function onWrite(event: Event) {
  const { ok, data } = (event as CustomEvent<{ ok: boolean; data: unknown }>).detail ?? { ok: false, data: null };
  const press = lastPress();
  if (!press || press.at === answered || Date.now() - press.at > PRESS_WITHIN_MS) return;
  if (!SAVE_OR_SUBMIT.test(press.text)) return;
  if (!ok) {
    cancel();
    return;
  }
  const submit = /^submit/i.test(press.text);
  // A Save names the record by the first answer that has a name (the record itself, not its side
  // lists that follow); a Submit by the entry's new number, which comes last.
  const same = pending && pending.at === press.at;
  const keep = same && !submit && labelOf(pending!.data) ? pending!.data : data;
  if (pending) window.clearTimeout(pending.timer);
  const at = press.at;
  const text = press.text;
  pending = {
    at,
    data: keep,
    timer: window.setTimeout(() => {
      const got = pending;
      pending = null;
      if (!got || answered === at) return;
      answered = at;
      const title = titleFor(text, got.data);
      showSaved(title, labelOf(got.data) || (title === "Draft Saved" ? "Draft" : ""));
    }, SETTLE_MS),
  };
}

/** A refusal for the last press: no pop-up for it. */
function cancel() {
  if (pending) window.clearTimeout(pending.timer);
  pending = null;
  answered = lastPress()?.at ?? answered;
}

function SavedHost() {
  const [, redraw] = useState(0);
  useEffect(() => {
    const f = () => redraw((n) => n + 1);
    listeners.add(f);
    return () => {
      listeners.delete(f);
    };
  }, []);
  if (!note) return null;
  const time = new Date(note.at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
  return (
    <div className="saved-toast" role="status" aria-live="polite" key={note.at}>
      <span className="saved-tick" aria-hidden="true">
        ✓
      </span>
      <span className="saved-words">
        <b>{note.title}</b>
        <small>{note.detail ? `${note.detail} · ${time}` : time}</small>
      </span>
      <button type="button" className="saved-x" aria-label="Close" onClick={hideSaved}>
        ✕
      </button>
    </div>
  );
}

function mount() {
  if (host || typeof document === "undefined") return;
  host = document.createElement("div");
  host.className = "saved-toast-host no-print";
  document.body.appendChild(host);
  createRoot(host).render(<SavedHost />);
}

if (typeof window !== "undefined") {
  window.addEventListener("myerp-write", onWrite);
  window.addEventListener("myerp-save-refused", cancel);
}
