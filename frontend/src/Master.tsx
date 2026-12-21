import { SaveButtons, withSavedNote } from "./Create";
import { pageZoom } from "./Zoom";
import type { FormEvent, ReactNode } from "react";
import { useEffect, useRef } from "react";
import { PageHeader, RequiredNote } from "./Brand";
import { ErrorNote, type FieldPlace, SaveErrorPopup } from "./ErrorNote";
import { ShareWith } from "./ShareWith";

/** Pieces every master screen shares in the new layout (Sidharth, 2026-11-13):
 * a right-hand column of panels, folding sections, and pages that open in the same tab. */

/** A panel in the right-hand column: a light green title strip over a white body. */
export function SidePanel(props: { title: string; tag?: string; children: ReactNode }) {
  return (
    <section className="side-panel">
      <h3>
        {props.title}
        {props.tag && <em>{props.tag}</em>}
      </h3>
      <div className="side-body">{props.children}</div>
    </section>
  );
}

/** Label on the left, value against the right edge; empty values are left out. */
export function SideRows({ rows }: { rows: [string, string][] }) {
  return (
    <>
      {rows
        .filter(([, v]) => v)
        .map(([k, v], n) => (
          // By place: an entry may list the same item on several lines.
          <div key={n} className="side-row">
            <span>{k}</span>
            <span>{v}</span>
          </div>
        ))}
    </>
  );
}

/** For a folding section that closes the others when it opens (item and party forms): once it
 * opens, scroll the page so its title strip sits at the top, just under the menu and the green
 * band, so the section reads from its start. Without this the section above folding away pulls the
 * page up and leaves the view near the end of the newly opened section (Sidharth, 2026-12-10).
 * Not on first show, so a page opening with a section open stays at its top. */
export function useFoldTop<T extends HTMLElement>(open: boolean) {
  const ref = useRef<T>(null);
  const was = useRef(open);
  useEffect(() => {
    const opened = open && !was.current;
    was.current = open;
    const el = ref.current;
    if (!opened || !el) return;
    const stick = parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--stick-top")) || 0;
    // --stick-top is in page pixels; the page is drawn smaller on a computer (Zoom.ts).
    window.scrollTo({ top: Math.max(0, el.getBoundingClientRect().top + window.scrollY - (stick + 8) * pageZoom()) });
  }, [open]);
  return ref;
}

/** A folding section: the title strip always shows a one-line summary of what is inside. */
export function Fold(props: { title: string; summary?: string; open?: boolean; off?: boolean; required?: boolean; children?: ReactNode }) {
  // `off`: a section not used here, a grey bar saying why (the item's page, Sidharth 2026-12-08).
  return (
    <details className={props.off ? "fold off" : "fold"} open={props.open}>
      <summary>
        <span className="fold-title">{props.title}</span>
        {props.summary && <span className="fold-summary">{props.summary}</span>}
        {props.required && <RequiredNote />}
      </summary>
      {props.children && <div className="fold-body">{props.children}</div>}
    </details>
  );
}

/** A value from the query part of the page address, for example `form` in #/items?form=3. */
export function hashParam(name: string): string | null {
  const query = window.location.hash.split("?")[1] ?? "";
  return new URLSearchParams(query).get(name);
}

/** How a list starts when opened from a party's "Connections" ("All n →"): with the
 * view in `?show=` (such as "all") and one column search, `?col=supplier&q=<name>`.
 * Opened from the menu, it starts as before. */
export function listStart(view: string): { view: string; search: Record<string, string> } {
  const col = hashParam("col");
  const q = hashParam("q");
  return { view: hashParam("show") ?? view, search: col && q ? { [col]: q } : {} };
}

/** Screens open in the same tab (Sidharth, 2026-11-25: too many tabs; was a new tab for
 * everything since 2026-11-13). Takes a page address ("#/…") or a server path ("/api/…", a PDF):
 * - a page opens here, and its "Close" or "Cancel" comes back (see `closeThisTab`);
 * - a print page ("?print=") or a server file opens in the one shared print tab;
 * - a download ("download=1") just downloads, with no tab;
 * - Ctrl+click (or Cmd+click) on the button still opens a new tab, for two side by side.
 * A server path is opened as it is: put after the page's own path it would read "//api/…",
 * which the browser takes for a web site called "api". */
export function openTab(target: string) {
  const url = target.startsWith("/") ? target : `${window.location.pathname}${window.location.search}${target}`;
  if (target.startsWith("/") && /[?&]download=1/.test(target)) {
    const a = document.createElement("a");
    a.href = url;
    a.download = "";
    document.body.appendChild(a);
    a.click();
    a.remove();
  } else if (wantsNewTab()) window.open(url, "_blank");
  else if (target.startsWith("/") || /[?&]print=/.test(target)) window.open(url, PRINT_TAB);
  else goTo(target);
}

/** Only where the person must come back to a half-filled form ("Set ledgers", "Request
 * Addition"; "Create …" in a dropdown has its own, Create.tsx): a new tab. */
export function openNewTab(target: string) {
  window.open(target.startsWith("/") ? target : `${window.location.pathname}${window.location.search}${target}`, "_blank");
}

/** The one tab every print and PDF shares, so printing never piles up tabs. */
const PRINT_TAB = "myerp-print";

/** Go to a page address in this tab, as a step "Close" can come back from. */
export function goTo(hash: string) {
  if (hash === window.location.hash) return;
  window.history.pushState({ myerpBack: true }, "", `${window.location.pathname}${window.location.search}${hash}`);
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

/** Was this page reached from another screen in this tab (so "Close" goes back to it)? */
export const cameFromAnotherScreen = () => Boolean(window.history.state?.myerpBack);

/** Ctrl / Cmd / Shift held on the click being handled now (cleared once it is done). */
let newTabClick = false;
const wantsNewTab = () => newTabClick;

/** Once, at start: remember Ctrl / Cmd clicks (for `openTab`), and let plain links to other
 * screens ("#/…") open here as a step "Close" comes back from. */
export function followLinksHere() {
  window.addEventListener(
    "click",
    (e) => {
      newTabClick = e.ctrlKey || e.metaKey || e.shiftKey;
      if (newTabClick) setTimeout(() => (newTabClick = false));
    },
    true,
  );
  window.addEventListener("click", (e) => {
    if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    const a = (e.target as Element | null)?.closest?.("a");
    const href = a?.getAttribute("href") ?? "";
    if (!a || !href.startsWith("#/") || (a.target && a.target !== "_self") || a.hasAttribute("download")) return;
    e.preventDefault();
    goTo(href);
  });
}

/** The add / change / view page of a master, alone in its own tab (Sidharth, 2026-11-13):
 * Close and Save in the green band (Save stays on the form, Close goes back: `closeOrStay`), the fields in boxes on the left, and Switches (the
 * "Disabled" tick), Tips and Activity on the right. */
export function FormPage(props: {
  title: string;
  sub?: string;
  formId: string;
  onSubmit: (event: FormEvent) => void;
  onCancel: () => void;
  busy?: boolean;
  error?: unknown;
  /** Only for a record being changed: the "Disabled" tick. */
  disabled?: { value: boolean; set: (v: boolean) => void };
  /** More ticks for the Switches box (beside "Disabled"). */
  switches?: ReactNode;
  /** Only people who may look, not change: no Save, and the fields stay as shown. */
  readOnly?: boolean;
  tips?: ReactNode;
  activity?: ReactNode;
  /** A saved record: the "Share With" box (ShareWith.tsx). `master` for one shared by every company. */
  share?: { type: string; id: number; master?: boolean };
  /** For "Go to field" in the save error popup: fields whose label is not their name in words. */
  fields?: Record<string, FieldPlace>;
  /** Opens a folding section or tab (its "data-fold" / "data-tab" code) for "Go to field". */
  onSection?: (section: string) => void;
  children: ReactNode;
}) {
  return (
    <section className="page item-edit">
      <PageHeader
        title={props.title}
        sub={withSavedNote(props.sub)}
        actions={
          <>
            <button type="button" className="link" onClick={props.onCancel}>
              Close
            </button>
            {!props.readOnly && <SaveButtons formId={props.formId} busy={props.busy} />}
          </>
        }
      />
      <form id={props.formId} className="side-layout master-form" onSubmit={props.onSubmit}>
        <div className="side-main">
          <fieldset className="plain" disabled={props.readOnly}>
            {props.children}
          </fieldset>
          <ErrorNote error={props.error} />
          <SaveErrorPopup error={props.error} fields={props.fields} onSection={props.onSection} />
        </div>
        <div className="side-col">
          {(props.disabled || props.switches) && (
            <SidePanel title="Switches">
              <div className="item-switches">
                {props.disabled && (
                  <label className="check">
                    <input
                      type="checkbox"
                      disabled={props.readOnly}
                      checked={props.disabled.value}
                      onChange={(e) => props.disabled!.set(e.target.checked)}
                    />
                    Disabled
                  </label>
                )}
                {props.switches}
              </div>
            </SidePanel>
          )}
          {props.share && <ShareWith type={props.share.type} id={props.share.id} master={props.share.master} />}
          <SidePanel title="Tips">
            <p className="small">A red * marks a field that must be filled in.</p>
            {props.tips}
          </SidePanel>
          {props.activity && <SidePanel title="Activity">{props.activity}</SidePanel>}
        </div>
      </form>
    </section>
  );
}
