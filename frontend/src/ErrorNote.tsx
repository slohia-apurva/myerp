import { useCallback, useEffect, useState } from "react";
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
 * (or a plain message). */
export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const message = error instanceof Error ? error.message : String(error);
  const existing = error instanceof ApiError ? error.existing : undefined;
  const href = existing && existingHref(existing);
  return (
    <p className="error">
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

type Problem = { field?: string; label?: string; messages: string[] };

// Keys of a refusal that are not fields (api.ts keeps them for screens that show them their own way).
const SKIP = new Set(["existing", "missing_accounts", "expired_prices", "id", "attachments", "bill_check"]);
const NOT_FIELDS = new Set(["detail", "non_field_errors"]);

function texts(v: unknown): string[] {
  return typeof v === "string"
    ? [v]
    : Array.isArray(v)
      ? v.flatMap(texts)
      : v && typeof v === "object"
        ? Object.values(v).flatMap(texts)
        : [];
}

/** One problem per field the server named; anything else as one problem without a field. */
function problemsOf(error: unknown): Problem[] {
  const data = error instanceof ApiError ? error.data : undefined;
  if (data && typeof data === "object" && !Array.isArray(data)) {
    const out: Problem[] = [];
    const add = (entries: [string, unknown][]) => {
      for (const [key, value] of entries) {
        if (SKIP.has(key)) continue;
        // A nested record ({"party": {"gstin": [...]}}) names its own fields; a numbered list of rows does not.
        if (value && typeof value === "object" && !Array.isArray(value) && !NOT_FIELDS.has(key)) {
          const inner = Object.entries(value as Record<string, unknown>);
          if (inner.length && inner.every(([k]) => !/^\d+$/.test(k))) {
            add(inner);
            continue;
          }
        }
        const messages = texts(value);
        if (messages.length) out.push(NOT_FIELDS.has(key) ? { messages } : { field: key, messages });
      }
    };
    add(Object.entries(data as Record<string, unknown>));
    if (out.length) return out;
  }
  const message = error instanceof Error ? error.message : String(error);
  return [{ messages: [message] }];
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

/** The label, box heading or section head on the page whose words are `words`. */
function findField(words: string): HTMLElement | null {
  const want = tidy(words);
  if (!want) return null;
  const root = document.querySelector("main") ?? document.body;
  for (const label of Array.from(root.querySelectorAll("label"))) if (tidy(labelWords(label)) === want) return label as HTMLElement;
  for (const head of Array.from(root.querySelectorAll("legend, h4, .fold-title")))
    if (tidy(head.textContent ?? "") === want) return (head.closest("fieldset, .panel-card, .fold") as HTMLElement | null) ?? (head as HTMLElement);
  return null;
}

/** The folding section or tab ("data-fold" / "data-tab") a field sits in, if it is hidden now. */
function hiddenSection(at: HTMLElement): string | undefined {
  if (at.offsetParent !== null) return undefined;
  const box = at.closest<HTMLElement>("[data-fold], [data-tab]");
  return box?.dataset.fold ?? box?.dataset.tab;
}

function showField(words: string, section?: string) {
  const at =
    findField(words) ?? (section ? document.querySelector<HTMLElement>(`[data-fold="${section}"], [data-tab="${section}"]`) : null);
  if (!at || at.offsetParent === null) return;
  at.scrollIntoView({ block: "center", behavior: "smooth" });
  const input = at.querySelector<HTMLElement>("input:not([type=hidden]):not(:disabled), select:not(:disabled), textarea:not(:disabled)");
  input?.focus({ preventScroll: true });
  at.classList.remove("field-flash");
  void at.offsetWidth;
  at.classList.add("field-flash");
  window.setTimeout(() => at.classList.remove("field-flash"), 2500);
}

/** A refused Save, in a popup over the form (Sidharth, 2026-12-10): "Can't save yet", one row per
 * problem with "Go to field" (opens the field's section and puts the cursor in it), "Open “…”" for a
 * duplicate, and "Close" (or Esc). It opens each time a new error arrives; the red line under the
 * form (ErrorNote) stays. `fields` names the label and section of fields whose label is not the
 * field's name in words; `onSection` opens a folding section. */
export function SaveErrorPopup(props: { error: unknown; fields?: Record<string, FieldPlace>; onSection?: (section: string) => void }) {
  const { error } = props;
  const [shown, setShown] = useState<unknown>(null);
  useEffect(() => setShown(error || null), [error]);
  useEffect(() => {
    if (!shown) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setShown(null);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [shown]);
  if (!shown || shown !== error) return null;
  const problems = problemsOf(error).map((p) => {
    if (!p.field) return p;
    const place = props.fields?.[p.field];
    const words = place?.label ?? wordsOf(p.field);
    const at = place?.section ? null : findField(words);
    const section = place?.section ?? (at ? hiddenSection(at) : undefined);
    const found = Boolean(place?.section) || Boolean(at && (at.offsetParent !== null || (section && props.onSection)));
    return { ...p, label: words, section, found };
  });
  const existing = error instanceof ApiError ? error.existing : undefined;
  const href = existing && existingHref(existing);
  const anyField = problems.some((p) => p.field);
  const close = () => setShown(null);
  const go = (p: (typeof problems)[number]) => {
    close();
    if ("section" in p && p.section) props.onSection?.(p.section);
    // Let the section open before looking for the field in it.
    window.setTimeout(() => showField(p.label ?? "", "section" in p ? p.section : undefined), 60);
  };
  return (
    <div className="popup-back" role="presentation" onClick={(e) => e.target === e.currentTarget && close()}>
      <div className="popup save-error" role="alertdialog" aria-modal="true" aria-label="Can't save yet">
        <h3>Can't save yet</h3>
        <p>Fix {problems.length === 1 ? "this" : "these"} and press "Save" again. Nothing has been saved; what you typed is kept.</p>
        {!anyField && !href ? (
          problems.flatMap((p) => p.messages).map((m, i) => (
            <p key={i} className="error">
              {m}
            </p>
          ))
        ) : (
        <table className="grid">
          {anyField && (
            <thead>
              <tr>
                <th>Field</th>
                <th>Problem</th>
                <th />
              </tr>
            </thead>
          )}
          <tbody>
            {problems.map((p, i) => (
              <tr key={i}>
                {anyField && <td className="save-error-field">{p.label ?? ""}</td>}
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
                      onClick={close}
                      {...(existing.kind === "purchase_invoice" || existing.new_tab ? { target: "_blank", rel: "noopener" } : {})}
                    >
                      Open “{existing.name}”
                    </a>
                  )}
                  {"found" in p && p.found && (
                    <button type="button" className="link" onClick={() => go(p)}>
                      Go to field
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        )}
        <div className="popup-actions">
          <button type="button" autoFocus onClick={close}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
