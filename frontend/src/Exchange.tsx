import { FormEvent, Fragment, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { pageZoom } from "./Zoom";
import { createPortal } from "react-dom";
import { api, download, upload, type SignedIn, API_ROOT } from "./api";
import { Section } from "./Brand";
import { ErrorNote } from "./ErrorNote";

/**
 * Import, Export and Print for a masters screen: one standard set for every
 * master. The columns come from the server, from the same fields the form
 * saves, so they follow the form when fields are added. Import checks every
 * row the way the form does and saves nothing unless every row is right.
 *
 * Usage: const io = useExchange({ master: "units", noun: "units", ... });
 * put {io.buttons} in the PageHeader actions and {io.panel} above the list.
 */
export function useExchange(props: {
  /** The master's key on the server, e.g. "units". */
  master: string;
  /** What the list holds, in words: "units". */
  noun: string;
  session: SignedIn;
  /** For masters kept per company. */
  company?: number;
  /** Called after an import has saved, to reload the list. */
  onImported: () => void;
  /** Print and PDF the screen's own table (a tree, say) instead of the
   * export's columns. */
  printScreen?: { title: string; scope?: string };
  /** More lines for the Actions menu, after the standard ones ("Choose Columns…"). */
  extra?: MenuItem[];
  /** A list searched on the server (paged): its column searches as it sends them
   * (with "inactive" when "Show Inactive" is ticked), how many rows they find, and
   * whether any search is typed. Lists searched on the screen leave this out: their
   * rows shown (`<tr data-id>`, not hidden by the column searches) are exported. */
  filter?: { search: Record<string, string>; count: number; active: boolean };
}): { buttons: ReactNode; panel: ReactNode } {
  const screen = usePrintMenu(props.printScreen ?? { title: "" });
  const perms = props.session.permissions;
  const canImport = perms.includes("masters.edit") && perms.includes("masters.import");
  const [open, setOpen] = useState(false);
  const [sheet, setSheet] = useState<PrintSheet | null>(null);
  const [error, setError] = useState("");
  const closeSheet = useCallback(() => setSheet(null), []);
  const base = `${API_ROOT}/v1/exchange/${props.master}/`;
  const query = (extra: Record<string, string>) => {
    const q = new URLSearchParams(extra);
    if (props.company) q.set("company", String(props.company));
    return `?${q}`;
  };

  const print = async () => {
    setError("");
    try {
      setSheet(await api<PrintSheet>(`v1/exchange/${props.master}/${query({ as: "json" })}`));
    } catch (err) {
      setError((err as Error).message);
    }
  };

  // "Export Filtered" (Sidharth 2026-12-02): only the rows the column searches find,
  // over all pages, as the same file as "Export All", so it imports straight back.
  const shownRows = () =>
    Array.from(document.querySelectorAll<HTMLTableRowElement>("section.page tbody tr[data-id]")).filter((tr) => !tr.hidden);
  const typedOnScreen = () =>
    Array.from(document.querySelectorAll<HTMLInputElement>("section.page tr.col-search input")).some((i) => i.value.trim() !== "");
  const filterNow = () =>
    props.filter
      ? { active: props.filter.active, count: props.filter.count }
      : { active: typedOnScreen(), count: shownRows().length };
  const exportFiltered = async () => {
    setError("");
    const body = props.filter
      ? { as: "xlsx", search: props.filter.search }
      : { as: "xlsx", ids: shownRows().map((tr) => Number(tr.dataset.id)) };
    try {
      await download(`v1/exchange/${props.master}/${query({})}`, body, `${props.master}-filtered-${new Date().toISOString().slice(0, 10)}.xlsx`);
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const filteredItem: MenuItem = {
    label: "Export Filtered",
    onClick: exportFiltered,
    live: () => {
      if (!props.filter && !document.querySelector("section.page tr.col-search"))
        return { disabled: true, title: "This list has no column searches: use Export All" };
      const now = filterNow();
      if (!now.active) return { disabled: true, detail: "type a search first", title: "Type in a column search first" };
      if (now.count === 0) return { disabled: true, detail: `0 ${props.noun}`, title: "Nothing matches the column searches" };
      return { detail: `${now.count.toLocaleString("en-IN")} ${props.noun}` };
    },
  };

  const buttons = screen.menu([
    { label: "Export All", href: `${base}${query({ as: "xlsx" })}` },
    filteredItem,
    ...(canImport ? [{ label: "Import from Excel…", onClick: () => setOpen(true) }] : []),
    ...(props.printScreen
      ? screen.items
      : [
          { label: "Print", onClick: print },
          { label: "Download PDF", href: `${base}${query({ as: "pdf" })}` },
        ]),
    ...(props.extra ?? []),
  ]);

  const panel = (
    <>
      <ErrorNote error={error} />
      {open && (
        <ImportForm
          {...props}
          template={`${base}${query({ as: "xlsx", blank: "1" })}`}
          onClose={() => setOpen(false)}
        />
      )}
      {sheet && <Printout sheet={sheet} onDone={closeSheet} />}
      {screen.panel}
    </>
  );
  return { buttons, panel };
}

/** A paged list's searches for `useExchange`'s `filter`: the boxes typed in, plus
 * the list's own picks (group) and "inactive" when "Show Inactive" is ticked. */
export function exportSearch(searches: Record<string, string>, more: Record<string, string | boolean> = {}): Record<string, string> {
  const out: Record<string, string> = {};
  Object.entries(searches).forEach(([k, v]) => {
    if (v.trim()) out[k] = v.trim();
  });
  Object.entries(more).forEach(([k, v]) => {
    if (v === true) out[k] = "1";
    else if (typeof v === "string" && v) out[k] = v;
  });
  return out;
}

/**
 * Print and PDF for any list screen that is not a master: the "Actions" button
 * with "Print" and "Download PDF". The report is the screen's own table(s),
 * read as they are shown, so it follows the screen when columns change.
 *
 * Tables inside the page (`section.page`) are read, except those inside a
 * form, an open card or anything marked `no-print`. Columns with no heading
 * (Edit, Duplicate) are left out, as are buttons and rows holding a form. A
 * table's `data-title` (or the box it sits in) names its sheet; `data-indent`
 * on a cell's part indents it (tree lists).
 *
 * Usage: const printing = usePrintMenu({ title: "Users" }); put
 * {printing.buttons} in the PageHeader actions and {printing.panel} below it.
 */
export function usePrintMenu(props: {
  title: string;
  scope?: string;
  /** For a screen whose table sits inside a form: give the sheets directly instead of reading the page. */
  read?: () => PrintSheet["sheets"];
  /** For a paged list or report: fetch every row from the server, not just the page shown. */
  load?: () => Promise<PrintSheet["sheets"]>;
}): {
  buttons: ReactNode;
  panel: ReactNode;
  /** "Print" and "Download PDF", to put in a menu with other actions. */
  items: MenuItem[];
  /** The Actions button with these items, able to find its page. */
  menu: (items: MenuItem[]) => ReactNode;
} {
  const [sheet, setSheet] = useState<PrintSheet | null>(null);
  const [error, setError] = useState("");
  const closeSheet = useCallback(() => setSheet(null), []);
  const here = useRef<HTMLSpanElement>(null);
  const read = async (): Promise<PrintSheet> => {
    if (props.load) return { title: props.title, scope: props.scope ?? "", sheets: await props.load() };
    if (props.read) return { title: props.title, scope: props.scope ?? "", sheets: props.read() };
    const page = here.current?.closest("section.page") ?? document.querySelector("section.page");
    return { title: props.title, scope: props.scope ?? "", sheets: page ? readTables(page, props.title) : [] };
  };
  const print = async () => {
    setError("");
    let s: PrintSheet;
    try {
      s = await read();
    } catch (err) {
      return setError((err as Error).message);
    }
    if (!s.sheets.length) return setError("There is nothing on this screen to print.");
    setSheet(s);
  };
  const pdf = async () => {
    setError("");
    let s: PrintSheet;
    try {
      s = await read();
    } catch (err) {
      return setError((err as Error).message);
    }
    if (!s.sheets.length) return setError("There is nothing on this screen to put in a PDF.");
    const stem = `${props.title}-${new Date().toISOString().slice(0, 10)}`;
    try {
      await download("v1/print/pdf/", s, `${stem.toLowerCase().replace(/[^a-z0-9]+/g, "-")}.pdf`);
    } catch (err) {
      setError((err as Error).message);
    }
  };
  const items: MenuItem[] = [
    { label: "Print", onClick: print },
    { label: "Download PDF", onClick: pdf },
  ];
  const menu = (list: MenuItem[]) => (
    <span ref={here} className="actions-holder">
      <ActionsMenu items={list} />
    </span>
  );
  const panel = (
    <>
      <ErrorNote error={error} />
      {sheet && <Printout sheet={sheet} onDone={closeSheet} />}
    </>
  );
  return { buttons: menu(items), panel, items, menu };
}

const NUMBER = /^-?₹?\s?[\d,]+(\.\d+)?( (Dr|Cr))?$/;

/** The tables shown in a page, as report sheets. */
export function readTables(page: Element, title: string): PrintSheet["sheets"] {
  const out: PrintSheet["sheets"] = [];
  for (const table of Array.from(page.querySelectorAll("table"))) {
    if (table.closest("form, .card, .no-print, .print-sheet, .actions-panel")) continue;
    // The headings row: the first row of the head that is not the search boxes over it.
    const headRow = table.querySelector(":scope > thead > tr:not(.col-search):not(.col-search-none)");
    const heads = Array.from(headRow?.querySelectorAll(":scope > th") ?? []);
    const keep = heads.map((th) => cellText(th) !== "");
    if (!keep.some(Boolean)) continue;
    const columns = heads.map(cellText).filter((_, i) => keep[i]);
    const rows: string[][] = [];
    for (const tr of Array.from(table.querySelectorAll(":scope > tbody > tr"))) {
      const cells = Array.from(tr.children);
      // Rows hidden by the search boxes over the headings are left out too.
      if (cells.length !== heads.length || tr.querySelector("form") || (tr as HTMLElement).hidden) continue;
      rows.push(cells.map(cellText).filter((_, i) => keep[i]));
    }
    const heading = table.closest(".panel-card")?.querySelector(":scope > h4")?.textContent;
    const right = columns.map((_, j) => {
      const values = rows.map((r) => r[j]).filter((v) => v && v !== "—");
      return values.length > 0 && values.every((v) => NUMBER.test(v));
    });
    out.push({ title: table.dataset.title || heading || title, columns, rows, right });
  }
  return out;
}

/** A cell's words: each part (a name, its note below, a tag) joined with " · ";
 * buttons, inputs and decorations left out. */
function cellText(cell: Element): string {
  const parts: string[] = [];
  let buf = "";
  const flush = () => {
    const t = buf
      .replace(/\s*\n\s*/g, ", ")
      .replace(/\s+/g, " ")
      .replace(/^[\s·,]+|[\s·,]+$/g, "");
    if (t) parts.push(t);
    buf = "";
  };
  const walk = (node: Node) => {
    for (const child of Array.from(node.childNodes)) {
      if (child.nodeType === Node.TEXT_NODE) {
        buf += child.textContent ?? "";
        continue;
      }
      if (!(child instanceof Element)) continue;
      if (["BUTTON", "INPUT", "SELECT", "TEXTAREA", "svg"].includes(child.tagName)) continue;
      if (child.getAttribute("aria-hidden") === "true" || child.classList.contains("no-print")) continue;
      flush();
      if (child.tagName === "BR") continue;
      const indent = Number((child as HTMLElement).dataset?.indent ?? 0);
      const before = parts.length;
      walk(child);
      flush();
      if (indent > 0 && parts.length > before) parts[before] = "   ".repeat(indent) + parts[before];
    }
  };
  walk(cell);
  flush();
  return parts.join(" · ");
}

export type MenuItem = {
  label: string;
  onClick?: () => void;
  href?: string;
  disabled?: boolean;
  title?: string;
  /** Grey text at the right of the line ("3,104 items"). */
  detail?: string;
  /** Worked out each time the menu opens (what the screen shows now). */
  live?: () => Partial<Omit<MenuItem, "live" | "label">>;
  /** Which part of the "Actions" list it sits in; worked out from the label when left out. */
  group?: MenuGroup;
};

/** The parts of every "Actions ▾" list, always in this order (Sidharth, 2026-12-12). */
export type MenuGroup = "print" | "excel" | "email" | "list";
const GROUPS: { key: MenuGroup; title: string }[] = [
  { key: "print", title: "Print" },
  { key: "excel", title: "Excel" },
  { key: "email", title: "Email" },
  { key: "list", title: "This List" },
];

function groupOf(item: MenuItem): MenuGroup {
  if (item.group) return item.group;
  const l = item.label;
  if (/mail/i.test(l)) return "email";
  if (/excel|import|export|blank sheet|csv/i.test(l)) return "excel";
  if (/print|pdf|summary with|statement/i.test(l)) return "print";
  return "list";
}

const ICON_PATHS: Record<string, ReactNode> = {
  print: (
    <>
      <path d="M6 9V3h12v6" />
      <rect x="3" y="9" width="18" height="8" rx="2" />
      <rect x="6" y="14" width="12" height="7" />
    </>
  ),
  pdf: (
    <>
      <path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" />
      <path d="M14 3v6h6M12 12v6M9 15l3 3 3-3" />
    </>
  ),
  report: (
    <>
      <path d="M8 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2h-2" />
      <rect x="8" y="2" width="8" height="4" rx="1" />
      <path d="M8 12h8M8 16h5" />
    </>
  ),
  export: <path d="M12 3v12M7 10l5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />,
  import: <path d="M12 15V3M7 8l5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />,
  mail: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="M3 7l9 6 9-6" />
    </>
  ),
  columns: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="2" />
      <path d="M9 4v16M15 4v16" />
    </>
  ),
  setting: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1 7 17M17 7l2.1-2.1" />
    </>
  ),
};

function iconOf(item: MenuItem, group: MenuGroup): ReactNode {
  const l = item.label;
  const name =
    group === "email"
      ? "mail"
      : group === "excel"
        ? /import/i.test(l)
          ? "import"
          : "export"
        : group === "print"
          ? /pdf/i.test(l)
            ? "pdf"
            : /^print( all| filtered)?$/i.test(l)
              ? "print"
              : "report"
          : /column/i.test(l)
            ? "columns"
            : "setting";
  return (
    <svg className="actions-icon" viewBox="0 0 24 24" aria-hidden="true">
      {ICON_PATHS[name]}
    </svg>
  );
}

/** One "Actions" button whose list holds a screen's Import, Export, Print
 * and PDF. The same button on every screen. Its lines sort themselves into
 * the groups Print, Excel, Email and This List, each with a heading and an icon. Entry screens use the same
 * dropdown as "Print ▾" and "Create ▾" (`label`, `main` for the solid
 * button, `disabled`, and a `note` under the list). */
export function ActionsMenu({
  items,
  label = "Actions",
  main = false,
  disabled = false,
  title,
  note,
}: {
  items: MenuItem[];
  label?: string;
  main?: boolean;
  disabled?: boolean;
  title?: string;
  note?: string;
}) {
  const [open, setOpen] = useState(false);
  // Only the screen's "Actions" list is grouped; "Print ▾" and "Create ▾" on entries stay a short plain list.
  const grouped = label === "Actions";
  const box = useRef<HTMLDivElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  // The list opens under the button, lined up with its right edge; where that would run past
  // either side of the window (a phone, where the button sits at the left of the band), it moves
  // sideways to stay on screen, and a long list scrolls inside rather than below the screen.
  useLayoutEffect(() => {
    const el = panel.current;
    if (!open || !el) return;
    const place = () => {
      const view = window.visualViewport;
      const left = view ? view.offsetLeft : 0;
      const width = view ? view.width : document.documentElement.clientWidth;
      const height = view ? view.offsetTop + view.height : window.innerHeight;
      const gap = 8;
      const z = pageZoom(); // screen pixels in, page pixels out (Zoom.ts)
      el.style.transform = "";
      el.style.maxWidth = `${(width - 2 * gap) / z}px`;
      const r = el.getBoundingClientRect();
      let shift = 0;
      if (r.right > left + width - gap) shift = left + width - gap - r.right;
      if (r.left + shift < left + gap) shift = left + gap - r.left;
      if (shift) el.style.transform = `translateX(${Math.round(shift / z)}px)`;
      el.style.maxHeight = `${Math.max(160, (height - r.top - gap) / z)}px`;
    };
    place();
    window.addEventListener("resize", place);
    window.visualViewport?.addEventListener("resize", place);
    return () => {
      window.removeEventListener("resize", place);
      window.visualViewport?.removeEventListener("resize", place);
    };
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <div className="actions-menu" ref={box}>
      <button
        type="button"
        className={main ? undefined : "link"}
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={disabled}
        title={title}
        onClick={() => setOpen(!open)}
      >
        {label} <span aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="actions-panel" role="menu" ref={panel}>
          {(grouped
            ? GROUPS.map((g) => ({ g, lines: items.filter((line) => groupOf(line) === g.key) })).filter((part) => part.lines.length)
            : [{ g: null, lines: items }]
          ).map(({ g, lines }, at) => (
            <Fragment key={g?.key ?? "all"}>
              {g && (
                <div className={`actions-group${at ? " divided" : ""}`} role="presentation">
                  {g.title}
                </div>
              )}
              {lines.map((line) => {
                const item = line.live ? { ...line, ...line.live() } : line;
                const text = (
                  <>
                    {g && iconOf(item, g.key)}
                    {item.label}
                    {item.detail && <span className="actions-detail">{item.detail}</span>}
                  </>
                );
                return item.href ? (
                  <a key={item.label} role="menuitem" href={item.href} download onClick={() => setOpen(false)}>
                    {text}
                  </a>
                ) : (
                  <button
                    key={item.label}
                    type="button"
                    role="menuitem"
                    disabled={item.disabled}
                    title={item.title}
                    onClick={() => {
                      setOpen(false);
                      item.onClick?.();
                    }}
                  >
                    {text}
                  </button>
                );
              })}
            </Fragment>
          ))}
          {note && <span className="actions-note">{note}</span>}
        </div>
      )}
    </div>
  );
}

export type PrintSheet = {
  title: string;
  scope: string;
  /** The list, then any rows kept inside its records (parts, units of measure). */
  /** `bold`: rows printed bold on a band (a group's total line); `outline`: rows Excel groups under the one above. */
  sheets: { title: string; columns: string[]; rows: string[][]; right?: boolean[]; text?: number[]; bold?: number[]; outline?: number[] }[];
};

type RowResult = {
  row: number;
  action: "new" | "changed" | "same";
  name: string;
  /** The record's code (item number, customer number), when it has one. */
  code: string;
  changes: { field: string; old: string; new: string }[];
};

type Outcome = {
  rows: number;
  new: number;
  changed: number;
  same: number;
  results: RowResult[];
  errors: { sheet: string; row: number; messages: string[] }[];
  saved: boolean;
  /** What the server says about a file from another program (columns left out, say). */
  notes?: string[];
};

/** The new and changed rows of a checked file, each changed field with its
 * old value struck through and the new one after it. */
function WhatChanges({ results }: { results: RowResult[] }) {
  const shown = (results ?? []).filter((r) => r.action !== "same");
  if (shown.length === 0) return null;
  return (
    <table className="what-changes">
      <thead>
        <tr>
          <th>Row</th>
          <th>Code</th>
          <th>Record</th>
          <th></th>
          <th>What Changes</th>
        </tr>
      </thead>
      <tbody>
        {shown.map((r) => (
          <tr key={r.row}>
            <td>{r.row}</td>
            <td>{r.code}</td>
            <td>{r.name}</td>
            <td>
              <span className={`tag ${r.action}`}>{r.action === "new" ? "New" : "Changed"}</span>
            </td>
            <td>
              {r.action === "new"
                ? "New record"
                : r.changes.map((c) => (
                    <div key={c.field}>
                      {c.field}:{" "}
                      {c.old !== "" && (
                        <>
                          <s className="old">{c.old}</s> →{" "}
                        </>
                      )}
                      {c.new === "" ? <i>(empty)</i> : c.new}
                    </div>
                  ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

type ImportProps = {
  master: string;
  noun: string;
  company?: number;
  template?: string;
  source?: string;
  title?: string;
  help?: ReactNode;
  onImported: () => void;
  onClose: () => void;
};

/** The import box: pick a file, "Check file", then "Import". A file from
 * MyERP goes in steps with a progress bar (SteppedImport); Migration Tools
 * passes `source` (another program's export, read as it is) and its own `help`. */
export function ImportForm(props: ImportProps) {
  return props.source ? <OneGoImport {...props} /> : <SteppedImport {...props} />;
}

type Progress = {
  job: number;
  rows: number;
  compared: number;
  new: number;
  changed: number;
  same: number;
  results: RowResult[];
  total: number;
  done: number;
  saved_new: number;
  saved_changed: number;
  errors: Outcome["errors"];
};

type Started = { job: number | null; errors: Outcome["errors"]; sheets: { title: string; rows: number }[] };

/** "about 2 min left" from how long the done part took. */
function timeLeft(started: number, done: number, total: number): string {
  if (done === 0 || done >= total) return "";
  const left = ((Date.now() - started) / done) * (total - done) / 1000;
  if (left < 60) return `about ${Math.max(5, Math.round(left / 5) * 5)} s left`;
  return `about ${Math.round(left / 60)} min left`;
}

function took(started: number): string {
  const s = Math.round((Date.now() - started) / 1000);
  return s < 60 ? `${s} s` : `${Math.floor(s / 60)} min ${s % 60} s`;
}

function Bar(props: { done: number; total: number; label: string; started: number }) {
  const share = props.total ? Math.min(100, (100 * props.done) / props.total) : 0;
  return (
    <>
      <div className="progress" role="progressbar" aria-valuenow={Math.round(share)} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${share}%` }} />
      </div>
      <div className="progress-text">
        <span>{props.label}</span>
        <span>{timeLeft(props.started, props.done, props.total)}</span>
      </div>
    </>
  );
}

function ProblemTable({ errors }: { errors: Outcome["errors"] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Sheet</th>
          <th>Row</th>
          <th>Problem</th>
        </tr>
      </thead>
      <tbody>
        {errors.map((e) => (
          <tr key={`${e.sheet}-${e.row}`}>
            <td>{e.sheet}</td>
            <td>{e.row.toLocaleString("en-IN")}</td>
            <td>
              {e.messages.map((m) => (
                <div key={m}>{m}</div>
              ))}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Sidharth, 2026-11-26 (preview 2-import-check-structure): "Check file" reads the
 * file, checks only its layout and compares it with MyERP (what changes); "Import"
 * checks each changed row the way the form does and saves it, a step at a time,
 * with a progress bar. A problem stops the import; the steps before stay saved. */
function SteppedImport(props: ImportProps) {
  const n = (x: number) => x.toLocaleString("en-IN");
  const [file, setFile] = useState<File | null>(null);
  const [stage, setStage] = useState<"pick" | "reading" | "comparing" | "ready" | "saving" | "stopped" | "done">("pick");
  const [progress, setProgress] = useState<Progress | null>(null);
  const [sheets, setSheets] = useState<Started["sheets"]>([]);
  const [errors, setErrors] = useState<Outcome["errors"]>([]);
  const [error, setError] = useState("");
  const [started, setStarted] = useState(0);
  const stop = useRef(false);
  const query = props.company ? `?company=${props.company}` : "";
  const base = `v1/exchange/${props.master}/import`;

  const check = async (event: FormEvent) => {
    event.preventDefault();
    if (!file) return;
    stop.current = false;
    setError("");
    setErrors([]);
    setProgress(null);
    setStage("reading");
    try {
      const form = new FormData();
      form.append("file", file);
      if (props.company) form.append("company", String(props.company));
      const begun = await upload<Started>(`${base}/start/${query}`, form);
      setSheets(begun.sheets ?? []);
      if (!begun.job) {
        setErrors(begun.errors);
        setStage("pick");
        return;
      }
      setStage("comparing");
      setStarted(Date.now());
      let p: Progress;
      do {
        if (stop.current) {
          setStage("pick");
          return;
        }
        p = await api<Progress>(`${base}/${begun.job}/compare/${query}`, {});
        setProgress(p);
      } while (p.compared < p.rows);
      setStage("ready");
    } catch (err) {
      setError((err as Error).message);
      setStage("pick");
    }
  };

  const save = async () => {
    if (!progress) return;
    stop.current = false;
    setError("");
    setErrors([]);
    setStage("saving");
    setStarted(Date.now());
    try {
      let p = progress;
      while (p.done < p.total) {
        if (stop.current) {
          setStage("stopped");
          return;
        }
        p = await api<Progress>(`${base}/${p.job}/save/${query}`, {});
        setProgress(p);
        if (p.errors.length) {
          setErrors(p.errors);
          setStage("stopped");
          if (p.done) props.onImported();
          return;
        }
      }
      setStage("done");
      props.onImported();
    } catch (err) {
      setError((err as Error).message);
      setStage("stopped");
    }
  };

  const busy = stage === "reading" || stage === "comparing" || stage === "saving";
  const more = progress ? progress.total - progress.results.length : 0;
  return (
    <form className="card" onSubmit={check}>
      <h4>{props.title ?? `Import ${props.noun} from a file`}</h4>
      <Section title="File">
        {props.help ? (
          <p className="small">{props.help}</p>
        ) : (
          <p className="small">
            Start from "Export All", change what you need in Excel, and import the same file. MyERP finds each
            row's record by its ID (or, for items, customers, suppliers and BOMs, by its code when the ID is empty)
            and changes it; a row with neither is a new one, as in the{" "}
            <a href={props.template} download>
              blank template
            </a>
            . Records not in the file are left as they are, and so are rows you did not change. Excel (.xlsx) or
            CSV. "Check file" checks the layout and shows what will change; "Import" checks each changed row the
            way the form does and saves it, with a progress bar.
          </p>
        )}
        <label>
          File to import
          <input
            type="file"
            required
            disabled={busy}
            accept=".xlsx,.csv"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setProgress(null);
              setErrors([]);
              setStage("pick");
            }}
          />
        </label>
      </Section>
      {stage === "reading" && (
        <Section title="Checking the file">
          <p>Reading the file…</p>
        </Section>
      )}
      {stage === "comparing" && progress === null && (
        <Section title="Checking the file">
          <p>✓ Sheets and columns are right. Comparing with MyERP…</p>
        </Section>
      )}
      {stage === "comparing" && progress && (
        <Section title="Checking the file">
          <p>✓ Sheets and columns are right: {sheets.map((s) => `${n(s.rows)} ${s.title.toLowerCase()}`).join(", ")}</p>
          <Bar done={progress.compared} total={progress.rows} started={started} label={`Comparing with MyERP: ${n(progress.compared)} of ${n(progress.rows)} rows`} />
          <p className="small">Keep this tab open. Other tabs can be used meanwhile.</p>
        </Section>
      )}
      {stage === "pick" && errors.length > 0 && (
        <Section title="Fix these rows, then check again">
          <ProblemTable errors={errors} />
        </Section>
      )}
      {stage === "ready" && progress && (
        <Section title={progress.total ? "Ready to import" : "Nothing to import"}>
          <p>✓ Sheets and columns are right: {sheets.map((s) => `${n(s.rows)} ${s.title.toLowerCase()}`).join(", ")}</p>
          <p>
            {n(progress.rows)} rows: {n(progress.new)} new, {n(progress.changed)} changed, {n(progress.same)} with no change.
          </p>
          <WhatChanges results={progress.results} />
          {more > 0 && <p className="small">… {n(more)} more</p>}
          <p className="small">
            {progress.total
              ? 'Nothing is saved yet. Each row is checked the way the form does when you press "Import".'
              : "Every row is as it is in MyERP."}
          </p>
        </Section>
      )}
      {stage === "saving" && progress && (
        <Section title="Importing">
          <Bar done={progress.done} total={progress.total} started={started} label={`${n(progress.done)} of ${n(progress.total)} ${props.noun} checked and saved · 0 problems`} />
          <p className="small">Keep this tab open. Other tabs can be used meanwhile.</p>
        </Section>
      )}
      {stage === "stopped" && progress && (
        <Section title={errors.length ? "Stopped at a problem" : "Stopped"}>
          <p>
            {n(progress.done)} {props.noun} saved.{" "}
            {errors.length
              ? "The step with these rows has problems and was not saved; the rows after it were not tried."
              : "The rest were not tried."}
          </p>
          {errors.length > 0 && <ProblemTable errors={errors} />}
          <p className="small">
            Fix the rows in your file and import the same file again: the {props.noun} already saved now match MyERP and
            are passed over.
          </p>
        </Section>
      )}
      {stage === "done" && progress && (
        <Section title="Imported">
          <p>
            ✓ {n(progress.saved_new)} new, {n(progress.saved_changed)} changed · {n(progress.same)} with no change · took {took(started)}
          </p>
        </Section>
      )}
      <ErrorNote error={error} />
      <div className="buttons">
        {stage === "ready" && progress && progress.total > 0 && (
          <button type="button" onClick={save}>
            Import
          </button>
        )}
        {(stage === "pick" || stage === "reading") && (
          <button disabled={busy || !file}>Check file</button>
        )}
        {(stage === "comparing" || stage === "saving") && (
          <button type="button" className="link" onClick={() => (stop.current = true)}>
            Stop
          </button>
        )}
        {!busy && (
          <button type="button" className="link" onClick={props.onClose}>
            {stage === "done" ? "Close" : "Cancel"}
          </button>
        )}
      </div>
    </form>
  );
}

function OneGoImport(props: ImportProps) {
  const [file, setFile] = useState<File | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const send = async (commit: boolean) => {
    if (!file) return;
    setBusy(true);
    setError("");
    const form = new FormData();
    form.append("file", file);
    form.append("commit", commit ? "1" : "0");
    if (props.source) form.append("source", props.source);
    if (props.company) form.append("company", String(props.company));
    try {
      const out = await upload<Outcome>(`v1/exchange/${props.master}/import/`, form);
      setOutcome(out);
      if (out.saved) props.onImported();
    } catch (err) {
      setOutcome(null);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const check = (event: FormEvent) => {
    event.preventDefault();
    send(false);
  };

  const summary = outcome && (
    <p>
      {plural(outcome.rows, "row")}: {outcome.new} new, {outcome.changed} changed, {outcome.same} with no change
      {outcome.errors.length > 0 && `, ${plural(outcome.errors.length, "row")} with problems`}.
    </p>
  );

  return (
    <form className="card" onSubmit={check}>
      <h4>{props.title ?? `Import ${props.noun} from a file`}</h4>
      <Section title="File">
        {props.help ? (
          <p className="small">{props.help}</p>
        ) : (
        <p className="small">
          Start from "Export All", change what you need in Excel, and import the same file. MyERP finds each
          row's record by its ID (or, for items, customers, suppliers and BOMs, by its code when the ID is empty)
          and changes it; a row with neither is a new one, as in the{" "}
          <a href={props.template} download>
            blank template
          </a>
          . Records not in the file are left as they are. Excel (.xlsx) or CSV. MyERP checks every row the way the
          form does, and saves nothing until every row is right.
        </p>
        )}
        <label>
          File to import
          <input
            type="file"
            required
            accept=".xlsx,.csv"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              setOutcome(null);
            }}
          />
        </label>
      </Section>
      {outcome && !outcome.saved && (
        <Section title={outcome.errors.length ? "Fix these rows, then check again" : "Ready to import"}>
          {summary}
          {outcome.errors.length > 0 ? (
            <table>
              <thead>
                <tr>
                  <th>Sheet</th>
                  <th>Row</th>
                  <th>Problem</th>
                </tr>
              </thead>
              <tbody>
                {outcome.errors.map((e) => (
                  <tr key={`${e.sheet}-${e.row}`}>
                    <td>{e.sheet}</td>
                    <td>{e.row}</td>
                    <td>
                      {e.messages.map((m) => (
                        <div key={m}>{m}</div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <>
              <WhatChanges results={outcome.results} />
              <p className="small">Nothing is saved yet. Press "Import" to save these changes.</p>
            </>
          )}
          {outcome.notes?.map((n) => (
            <p key={n} className="small warn">
              ⚠ {n}
            </p>
          ))}
        </Section>
      )}
      {outcome?.saved && (
        <Section title="Imported">
          {summary}
        </Section>
      )}
      <ErrorNote error={error} />
      <div className="buttons">
        {outcome && !outcome.saved && outcome.errors.length === 0 ? (
          <button type="button" disabled={busy} onClick={() => send(true)}>
            Import
          </button>
        ) : (
          !outcome?.saved && <button disabled={busy || !file}>Check file</button>
        )}
        <button type="button" className="link" onClick={props.onClose}>
          {outcome?.saved ? "Close" : "Cancel"}
        </button>
      </div>
    </form>
  );
}

/** The list as a plain printed table: rendered outside the app, printed,
 * then removed. */
/** The company's image for the top of page 1 (core/print_mark.py), fetched once. */
let markRequest: Promise<string> | null = null;
function printMark(): Promise<string> {
  markRequest ??= api<{ mark: string }>("v1/print/mark/")
    .then((r) => r.mark)
    .catch(() => {
      markRequest = null;
      return "";
    });
  return markRequest;
}

function Printout({ sheet, onDone }: { sheet: PrintSheet; onDone: () => void }) {
  const [mark, setMark] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    printMark().then((m) => live && setMark(m));
    return () => {
      live = false;
    };
  }, []);
  return mark === null ? null : <PrintoutSheet sheet={sheet} mark={mark} onDone={onDone} />;
}

function PrintoutSheet({ sheet, mark, onDone }: { sheet: PrintSheet; mark: string; onDone: () => void }) {
  useEffect(() => {
    document.body.classList.add("printing-sheet");
    const finish = () => {
      document.body.classList.remove("printing-sheet");
      onDone();
    };
    window.addEventListener("afterprint", finish, { once: true });
    const timer = window.setTimeout(() => window.print(), 50);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("afterprint", finish);
      document.body.classList.remove("printing-sheet");
    };
  }, [onDone]);
  const today = new Date().toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
  return createPortal(
    <div className="print-sheet">
      {mark && <img className="print-mark" src={mark} alt="" />}
      <h1>{sheet.title}</h1>
      <p className="small">
        {[sheet.scope, `printed ${today}`, plural(sheet.sheets[0].rows.length, "row")].filter(Boolean).join(" · ")}
      </p>
      {sheet.sheets.map((t, n) => (
        <section key={t.title}>
          {n > 0 && <h2>{t.title}</h2>}
          <table>
            <thead>
              <tr>
                {t.columns.map((c, j) => (
                  <th key={c} className={t.right?.[j] ? "num" : undefined}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {t.rows.map((r, i) => (
                <tr key={i} className={t.bold?.includes(i) ? "print-bold" : undefined}>
                  {r.map((v, j) => (
                    <td key={j} className={t.right?.[j] ? "num" : undefined}>
                      {v}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>,
    document.body,
  );
}
