import { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ApiError, type Existing } from "./api";

/** Where the screen for a master record lives, for the "Open" link shown
 * when a save is refused as a duplicate (core/duplicates.py). */
export function existingHref(e: Existing): string | null {
  const company = e.company ? `#/companies/${e.company}` : "";
  switch (e.kind) {
    case "unit":
      return `#/units?open=${e.id}`;
    case "item":
      return `#/items?open=${e.id}`;
    case "batch":
      return `#/batches?open=${e.id}`;
    case "brand":
      return `#/brands?open=${e.id}`;
    case "origin":
      return `#/origins?open=${e.id}`;
    case "certification":
      return `#/certifications?open=${e.id}`;
    case "certification_body":
      return `#/certification-bodies?open=${e.id}`;
    case "transaction_certificate":
      return company && `${company}/transaction-certificates?view=${e.id}`;
    case "export_declaration":
      return `#/export-declarations?open=${e.id}`;
    case "quality_check_list":
      return `#/quality-check-lists?open=${e.id}`;
    case "sales_person":
      return `#/sales-people?open=${e.id}`;
    case "contact":
      return `#/contacts?open=${e.id}`;
    case "item_group":
      return `#/item-groups?open=${e.id}`;
    case "credit_term":
      return `#/credit-terms?open=${e.id}`;
    case "price_list":
      return `#/price-lists?open=${e.id}`;
    case "bom":
      return `#/boms?view=${e.id}`;
    case "terms":
      return `#/terms?open=${e.id}`;
    case "mail_template":
      return `#/mail-templates?open=${e.id}`;
    case "role":
      return `#/roles?open=${e.id}`;
    case "user":
      return `#/users?open=${e.id}`;
    case "company":
      return `#/companies/${e.id}`;
    case "branch":
      return company && `${company}/branches?open=${e.id}`;
    case "ledger_group":
      return company && `${company}/groups?open=${e.id}`;
    case "ledger":
      return company && `${company}/ledgers?open=${e.id}`;
    case "fiscal_year":
      return company && `${company}/years?open=${e.id}`;
    case "warehouse_location":
      return company && `${company}/warehouses?open=${e.id}`;
    case "courier_account":
      return company && `${company}/couriers?open=${e.id}`;
    case "purchase_invoice":
      return company && `${company}/purchase-invoices?view=${e.id}`;
    case "advance_licence":
      return company && `${company}/advance-licences?open=${e.id}`;
    case "epcg_licence":
      return company && `${company}/epcg-licences?open=${e.id}`;
    case "fixed_asset":
      return company && `${company}/fixed-assets?open=${e.id}`;
    case "insurance_policy":
      return company && `${company}/insurance?open=${e.id}`;
    default:
      return null;
  }
}

/** A form's error line. When the save was refused because the record
 * already exists, it also links to that record. Takes the caught error
 * (or a plain message).
 *
 * A refused Save, Submit or other action also opens the "Can't save yet" popup (Sidharth,
 * 2026-12-14: "the error is not coming as a popup … check all screens"), so the line under the
 * form is never the only place it shows: a change the server refused (POST, PATCH…), or a
 * message the screen set right after an action button was pressed. A failed load (GET) stays a
 * line only, and so does an error inside a popup of the screen's own. */
export function ErrorNote({ error }: { error: unknown }) {
  const ref = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (error && !ref.current?.closest(".popup")) offerPopup(error, {}, false);
  }, [error]);
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  const existing = error instanceof ApiError ? error.existing : undefined;
  const href = existing && existingHref(existing);
  return (
    <p className="error" ref={ref}>
      {message}
      {href && (
        <>
          {" "}
          {/* An entry refused on Save keeps its unsaved form: the other entry opens in a new tab. */}
          <a href={href} {...(existing.kind === "purchase_invoice" || existing.new_tab ? { target: "_blank", rel: "noopener" } : {})}>
            Open “{existing.name}”
          </a>
        </>
      )}
    </p>
  );
}

/** The record named by `?open=ID` in the address (#/units?open=5), which
 * the page should open. Call `opened()` once it has: that takes `?open=`
 * off the address so the same link works again later. */
export function useOpenParam(): [number | null, () => void] {
  const [id, setId] = useState(readOpen);
  useEffect(() => {
    const onHash = () => setId(readOpen());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const opened = useCallback(() => {
    setId(null);
    const [path, query] = window.location.hash.split("?");
    if (!query) return;
    const params = new URLSearchParams(query);
    params.delete("open");
    const rest = params.toString();
    const url = `${window.location.pathname}${window.location.search}${path}${rest ? `?${rest}` : ""}`;
    window.history.replaceState(window.history.state, "", url);
  }, []);
  return [id, opened];
}

function readOpen(): number | null {
  const query = window.location.hash.split("?")[1] ?? "";
  const id = Number(new URLSearchParams(query).get("open"));
  return id > 0 ? id : null;
}

/** Where a field the server named lives on a form, for "Go to field": the words of its label
 * (or box heading) and, on a form of folding sections, the section to open first. */
export type FieldPlace = { label?: string; section?: string };

type Problem = { field?: string; line?: number; messages: string[] };

// Keys of a refusal that are not fields (api.ts keeps them for screens that show them their own way).
const SKIP = new Set(["existing", "missing_accounts", "expired_prices", "id", "attachments", "bill_check"]);
const NOT_FIELDS = new Set(["detail", "non_field_errors"]);
// Keys that hold an entry's lines: a message there names its line ("Line 2: …") or sits at the line's place.
const LINE_KEYS = new Set(["lines", "items", "rows", "bins"]);

function texts(v: unknown): string[] {
  return typeof v === "string"
    ? [v]
    : Array.isArray(v)
      ? v.flatMap(texts)
      : v && typeof v === "object"
        ? Object.values(v).flatMap(texts)
        : [];
}

const LINE_AT = /^Line (\d+)\s*[:,]\s*/;

/** "Line 1: give the rate … Line 2: give the rate …" → one problem per line, with its number. */
function splitLines(message: string): Problem[] {
  const parts = message.split(/\s+(?=Line \d+\s*:)/);
  return parts.map((part) => {
    const m = part.match(LINE_AT);
    if (!m) return { messages: [part] };
    const rest = part.slice(m[0].length);
    return { line: Number(m[1]), messages: [rest.charAt(0).toUpperCase() + rest.slice(1)] };
  });
}

/** One problem per field the server named, and one per line of an entry ("Line 2: …"); anything
 * else as one problem without a field. */
function problemsOf(error: unknown): Problem[] {
  const out: Problem[] = [];
  const push = (field: string | undefined, messages: string[]) => {
    const plain: string[] = [];
    for (const m of messages)
      for (const p of splitLines(m)) {
        if (p.line) out.push(p);
        else plain.push(...p.messages);
      }
    if (plain.length) out.push(field ? { field, messages: plain } : { messages: plain });
  };
  const data = error instanceof ApiError ? error.data : undefined;
  if (data && typeof data === "object" && !Array.isArray(data)) {
    const add = (entries: [string, unknown][]) => {
      for (const [key, value] of entries) {
        if (SKIP.has(key)) continue;
        // A list of rows, each with its own field errors ({"lines": [{}, {"rate": [...]}]}): line by line.
        if (LINE_KEYS.has(key) && Array.isArray(value) && value.some((v) => v && typeof v === "object" && !Array.isArray(v))) {
          value.forEach((row, i) => {
            const messages = texts(row);
            if (!messages.length) return;
            for (const m of messages) {
              const own = splitLines(m);
              out.push(...own.map((p) => (p.line ? p : { line: i + 1, messages: p.messages })));
            }
          });
          continue;
        }
        // A nested record ({"party": {"gstin": [...]}}) names its own fields; a numbered list of rows does not.
        if (value && typeof value === "object" && !Array.isArray(value) && !NOT_FIELDS.has(key)) {
          const inner = Object.entries(value as Record<string, unknown>);
          if (inner.length && inner.every(([k]) => !/^\d+$/.test(k))) {
            add(inner);
            continue;
          }
        }
        const messages = texts(value);
        if (messages.length) push(NOT_FIELDS.has(key) || LINE_KEYS.has(key) ? undefined : key, messages);
      }
    };
    add(Object.entries(data as Record<string, unknown>));
    if (out.length) return out;
  }
  push(undefined, [error instanceof Error ? error.message : String(error)]);
  return out;
}

/** "item_group" → "Item Group". */
function wordsOf(key: string): string {
  return key
    .split("_")
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(" ");
}

const tidy = (s: string) => s.replace(/\*/g, "").replace(/\s+/g, " ").trim().toLowerCase();

/** The words a label starts with: its first piece of text, leaving out its input and helper notes. */
function labelWords(label: Element): string {
  let control = false;
  for (const node of Array.from(label.childNodes)) {
    if (node.nodeType === Node.TEXT_NODE) {
      const t = node.textContent?.trim();
      if (t) return t;
    } else if (node instanceof HTMLElement) {
      if (node.matches("input, select, textarea, button, [role=combobox]") || node.querySelector("input, select, textarea")) {
        control = true;
        continue;
      }
      // A note under the box ("small" after the input) is not the label.
      if (control && node.matches(".small")) continue;
      const t = node.textContent?.trim();
      if (t) return t;
    }
  }
  return "";
}

const pageRoot = () => document.querySelector("main") ?? document.body;

/** The label, box heading or section head on the page whose words are `words`. */
function findField(words: string): HTMLElement | null {
  const want = tidy(words);
  if (!want) return null;
  const root = pageRoot();
  for (const label of Array.from(root.querySelectorAll("label"))) if (tidy(labelWords(label)) === want) return label as HTMLElement;
  for (const head of Array.from(root.querySelectorAll("legend, h4, .fold-title")))
    if (tidy(head.textContent ?? "") === want) return (head.closest("fieldset, .panel-card, .fold") as HTMLElement | null) ?? (head as HTMLElement);
  return null;
}

/** Row `n` of the entry's lines: the first table on the page whose first heading is "#" and that
 * has a row numbered `n` (the item lines come before any other numbered table on every entry). */
function findLine(n: number): HTMLElement | null {
  const want = String(n);
  for (const table of Array.from(pageRoot().querySelectorAll("table"))) {
    if (table.closest(".popup")) continue;
    const first = table.querySelector("thead tr:not(.col-search) th");
    if (!first || first.textContent?.trim() !== "#") continue;
    for (const row of Array.from(table.querySelectorAll<HTMLElement>(":scope > tbody > tr")))
      if (row.firstElementChild?.textContent?.trim() === want) return row;
  }
  return null;
}

/** The folding section or tab ("data-fold" / "data-tab") a field sits in, if it is hidden now. */
function hiddenSection(at: HTMLElement): string | undefined {
  if (at.offsetParent !== null) return undefined;
  const box = at.closest<HTMLElement>("[data-fold], [data-tab]");
  return box?.dataset.fold ?? box?.dataset.tab;
}

/** Opens the folding boxes (<details>) around `at`, scrolls to it, puts the cursor in its first box
 * and marks it for a moment. */
function bringUp(at: HTMLElement) {
  for (let d = at.closest("details"); d; d = d.parentElement?.closest("details") ?? null) d.open = true;
  if (at.offsetParent === null) return;
  at.scrollIntoView({ block: "center", behavior: "smooth" });
  const input = at.querySelector<HTMLElement>(
    "input:not([type=hidden]):not(:disabled):not([readonly]), select:not(:disabled), textarea:not(:disabled), [role=combobox]",
  );
  input?.focus({ preventScroll: true });
  at.classList.remove("field-flash");
  void at.offsetWidth;
  at.classList.add("field-flash");
  window.setTimeout(() => at.classList.remove("field-flash"), 2500);
}

function showField(words: string, section?: string) {
  const at =
    findField(words) ?? (section ? document.querySelector<HTMLElement>(`[data-fold="${section}"], [data-tab="${section}"]`) : null);
  if (at) bringUp(at);
}

/* ---- The one popup for every screen ----------------------------------------------------------- */

type Offer = { error: unknown; fields?: Record<string, FieldPlace>; onSection?: (section: string) => void; action: string };

let shown: Offer | null = null;
const listeners = new Set<() => void>();
// Refusals already offered, so a second error line showing the same refusal (or the line being
// drawn again) does not open the popup again once it is closed.
const offered = new WeakSet<object>();
// The last button pressed, and when: it names the popup ("Can't submit yet") and lets a message the
// screen set itself (not from the server) open the popup only right after an action.
let pressed: { text: string; at: number } | null = null;
let host: HTMLElement | null = null;

const ACTION = /^(save|submit|cancel|dispatch|receive|make|send|email|create|approve|reject|delete|remove|disable|enable|import|upload|add|set|mark|close|post|verify|apply|confirm|start|finish|merge|record|generate|fetch|ask|run|update|change|split|hold|release|return|reverse|amend|book|allocate|pick|issue|transfer|pay|settle|download|print|share|request|reopen|restore|duplicate)\b/i;

function watchPresses() {
  if (host) return;
  host = document.createElement("div");
  host.className = "error-popup-host";
  document.body.appendChild(host);
  createRoot(host).render(<ErrorPopupHost />);
  document.addEventListener(
    "click",
    (e) => {
      const button = (e.target as Element | null)?.closest?.("button, input[type=submit], a.button");
      if (!button || button.closest(".popup.save-error")) return;
      const text = (button.textContent || (button as HTMLInputElement).value || "").replace(/[▾▸…]/g, "").replace(/\s+/g, " ").trim();
      pressed = { text, at: Date.now() };
    },
    true,
  );
  // Enter in a form presses its Save.
  document.addEventListener(
    "submit",
    (e) => {
      const form = e.target as HTMLFormElement;
      const button = (e as SubmitEvent).submitter ?? form.querySelector("button[type=submit], button:not([type])");
      const text = button?.textContent?.replace(/\s+/g, " ").trim() || "Save";
      pressed = { text, at: Date.now() };
    },
    true,
  );
}
if (typeof document !== "undefined") {
  // Start listening for presses at once, so the first refusal on a screen is named after its button.
  queueMicrotask(watchPresses);
}

/** The button the person last pressed and when (Date.now()), or null: the "Record Saved" pop-up
 * (Saved.tsx) shows only after a "Save…" or "Submit…" press. */
export function lastPress(): { text: string; at: number } | null {
  watchPresses();
  return pressed;
}

/** The words of the action the person last pressed, when it was one ("Submit", "Make Payment"). */
function lastAction(within: number): string | null {
  if (!pressed || Date.now() - pressed.at > within) return null;
  return ACTION.test(pressed.text) && pressed.text.length <= 40 ? pressed.text : null;
}

/** Puts `error` in the popup. `force` (SaveErrorPopup) shows any new error; otherwise only a
 * change the server refused after an action was pressed, or a message the screen set within a few
 * seconds of pressing one. */
function offerPopup(error: unknown, extra: Pick<Offer, "fields" | "onSection">, force: boolean) {
  watchPresses();
  if (shown && shown.error === error) {
    // The same refusal again, now with where its fields are (FormPage, Items): keep those.
    if (extra.fields || extra.onSection) {
      shown = { ...shown, fields: extra.fields ?? shown.fields, onSection: extra.onSection ?? shown.onSection };
      listeners.forEach((f) => f());
    }
    return;
  }
  const isObject = typeof error === "object" && error !== null;
  if (isObject && offered.has(error)) return;
  let ok = force;
  // A refusal from the server: a change (not a load) soon after an action was pressed, so a
  // look-up the screen sends by itself while typing stays a line under its box.
  if (!ok && error instanceof ApiError) ok = Boolean(error.method && error.method !== "GET" && lastAction(120000));
  else if (!ok) ok = Boolean(lastAction(15000));
  if (!ok) return;
  if (isObject) offered.add(error);
  shown = { error, ...extra, action: lastAction(10 * 60 * 1000) ?? "Save" };
  listeners.forEach((f) => f());
  // A refusal never shows beside "Record Saved" (Saved.tsx).
  window.dispatchEvent(new Event("myerp-save-refused"));
}

function closePopup() {
  shown = null;
  listeners.forEach((f) => f());
}

/** "Save" → "Can't save yet"; "Make Payment" → "Can't make payment yet". */
function titleFor(action: string): string {
  return `Can't ${action.toLowerCase()} yet`;
}

function ErrorPopupHost() {
  const [, redraw] = useState(0);
  useEffect(() => {
    const f = () => redraw((n) => n + 1);
    listeners.add(f);
    return () => {
      listeners.delete(f);
    };
  }, []);
  // A new screen closes a popup left from the last one.
  useEffect(() => {
    const onHash = () => shown && closePopup();
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  useEffect(() => {
    if (!shown) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && closePopup();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  if (!shown) return null;
  return <ErrorPopup offer={shown} />;
}

function ErrorPopup({ offer }: { offer: Offer }) {
  const { error, action } = offer;
  const problems = problemsOf(error).map((p) => {
    if (!p.field) return { ...p, found: p.line ? Boolean(findLine(p.line)) : false };
    const place = offer.fields?.[p.field];
    const words = place?.label ?? wordsOf(p.field);
    const at = place?.section ? null : findField(words);
    const section = place?.section ?? (at ? hiddenSection(at) : undefined);
    const found = Boolean(place?.section) || Boolean(at && (at.offsetParent !== null || (section && offer.onSection)));
    return { ...p, label: words, section, found };
  });
  const existing = error instanceof ApiError ? error.existing : undefined;
  const href = existing && existingHref(existing);
  const anyPlace = problems.some((p) => p.field || p.line);
  const saving = /^save\b/i.test(action);
  const go = (p: (typeof problems)[number]) => {
    closePopup();
    if (p.line) {
      const n = p.line;
      window.setTimeout(() => {
        const row = findLine(n);
        if (row) bringUp(row);
      }, 60);
      return;
    }
    if ("section" in p && p.section) offer.onSection?.(p.section);
    // Let the section open before looking for the field in it.
    window.setTimeout(() => showField(("label" in p && p.label) || "", "section" in p ? p.section : undefined), 60);
  };
  const title = titleFor(action);
  return (
    <div className="popup-back" role="presentation" onClick={(e) => e.target === e.currentTarget && closePopup()}>
      <div className="popup save-error" role="alertdialog" aria-modal="true" aria-label={title}>
        <h3>{title}</h3>
        <p>
          Fix {problems.length === 1 ? "this" : "these"} and press "{action}" again.{" "}
          {saving ? "Nothing has been saved; what you typed is kept." : "What you typed is kept."}
        </p>
        {!anyPlace && !href ? (
          problems.flatMap((p) => p.messages).map((m, i) => (
            <p key={i} className="error">
              {m}
            </p>
          ))
        ) : (
          <table className="grid">
            {anyPlace && (
              <thead>
                <tr>
                  <th>{problems.some((p) => p.field) ? "Field" : "Line"}</th>
                  <th>Problem</th>
                  <th />
                </tr>
              </thead>
            )}
            <tbody>
              {problems.map((p, i) => (
                <tr key={i}>
                  {anyPlace && <td className="save-error-field">{p.line ? `Line ${p.line}` : "label" in p ? p.label : ""}</td>}
                  <td className="bad-note">
                    {p.messages.map((m, j) => (
                      <div key={j}>{m}</div>
                    ))}
                  </td>
                  <td className="save-error-actions">
                    {href && i === 0 && (
                      <a
                        className="button"
                        href={href}
                        onClick={closePopup}
                        {...(existing.kind === "purchase_invoice" || existing.new_tab ? { target: "_blank", rel: "noopener" } : {})}
                      >
                        Open “{existing.name}”
                      </a>
                    )}
                    {p.found && (
                      <button type="button" className="link" onClick={() => go(p)}>
                        {p.line ? "Go to line" : "Go to field"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="popup-actions">
          <button type="button" autoFocus onClick={closePopup}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

/** A refused Save on a master form, in the one popup (Sidharth, 2026-12-10): "Can't save yet", one
 * row per problem with "Go to field" (opens the field's section and puts the cursor in it), "Go to
 * line" for an entry's line, "Open “…”" for a duplicate, and "Close" (or Esc). It opens each time a
 * new error arrives; the red line under the form (ErrorNote) stays. `fields` names the label and
 * section of fields whose label is not the field's name in words; `onSection` opens a folding
 * section. Every ErrorNote opens the same popup for refused actions; this one also shows messages
 * the form set itself at any time, and knows where its fields are. */
export function SaveErrorPopup(props: { error: unknown; fields?: Record<string, FieldPlace>; onSection?: (section: string) => void }) {
  const { error, fields, onSection } = props;
  useEffect(() => {
    if (error) offerPopup(error, { fields, onSection }, true);
    // Only a new error opens it; the field map is read when it does.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [error]);
  return null;
}
