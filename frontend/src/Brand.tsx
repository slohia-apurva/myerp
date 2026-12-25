import { type ReactNode, useEffect, useRef } from "react";
import { FOLD_ALL_SLOT_EVENT } from "./FoldAll";
import { Hint } from "./Hint";

/** The MyERP mark: a leaf-green rounded square with a white M. */
export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#2E9E62" />
      <path
        d="M8 22V10l8 7 8-7v12"
        fill="none"
        stroke="#FFFFFF"
        strokeWidth="2.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Logo({ size = 28 }: { size?: number }) {
  return (
    <span className="logo">
      <Mark size={size} />
      <span className="wordmark">
        My<span>ERP</span>
      </span>
    </span>
  );
}

/**
 * The light green band at the top of every page: breadcrumbs, title,
 * a line of key facts and the page's main buttons.
 */
export function PageHeader(props: {
  title: ReactNode;
  crumbs?: { label: string; href: string }[];
  sub?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
}) {
  const band = useRef<HTMLElement>(null);
  // The top menu and this band stay fixed while the page scrolls (Sidharth, 2026-11-14); the side
  // panels stick just below them, so the page tells the styles how tall the two are together.
  useEffect(() => {
    const root = document.documentElement;
    const top = document.querySelector<HTMLElement>(".topbar");
    const measure = () => {
      const menu = top?.offsetHeight ?? 0;
      root.style.setProperty("--topbar-h", `${menu}px`);
      root.style.setProperty("--stick-top", `${menu + (band.current?.offsetHeight ?? 0)}px`);
    };
    measure();
    const watch = new ResizeObserver(measure);
    if (band.current) watch.observe(band.current);
    if (top) watch.observe(top);
    // A list's column headings stick just under the search row above it, so the page also tells
    // the styles how tall that row is (Sidharth, 2026-11-15). The row can come and go as the
    // page changes, so look for it again whenever the page redraws.
    const page = band.current?.closest("section.page") ?? band.current?.parentElement;
    let bar: Element | null = null;
    const sizeBar = () => root.style.setProperty("--list-bar-h", `${(bar as HTMLElement | null)?.offsetHeight ?? 0}px`);
    const barWatch = new ResizeObserver(sizeBar);
    const findBar = () => {
      const now = page?.querySelector(
        ".side-main > .filters, .side-main > .page-head, .side-main > input[type='search']",
      ) ?? null;
      if (now === bar) return;
      if (bar) barWatch.unobserve(bar);
      bar = now;
      if (bar) barWatch.observe(bar);
      sizeBar();
    };
    findBar();
    const pageWatch = new MutationObserver(findBar);
    if (page) pageWatch.observe(page, { childList: true, subtree: true });
    return () => {
      watch.disconnect();
      barWatch.disconnect();
      pageWatch.disconnect();
      root.style.removeProperty("--stick-top");
      root.style.removeProperty("--list-bar-h");
    };
  }, []);
  // Tell any "Expand All" / "Collapse All" icons on the page that their place in the band is ready.
  useEffect(() => {
    window.dispatchEvent(new Event(FOLD_ALL_SLOT_EVENT));
  }, []);
  return (
    <header className="band" ref={band}>
      <div className="band-inner">
        <div className="band-row">
          <div className="band-title">
            {props.crumbs && props.crumbs.length > 0 && (
              <nav className="crumbs" aria-label="Breadcrumb">
                {props.crumbs.map((c, i) => (
                  <span key={c.href}>
                    {i > 0 && " › "}
                    <a href={c.href}>{c.label}</a>
                  </span>
                ))}
              </nav>
            )}
            <h1>{props.title}</h1>
            {props.sub && <p className="band-sub">{props.sub}</p>}
          </div>
          <div className="buttons">
            {/* "Expand All" / "Collapse All" icons are drawn here by FoldAll (FoldAll.tsx). */}
            <span className="fold-all-slot" />
            {props.actions}
          </div>
        </div>
        {props.children}
      </div>
    </header>
  );
}

/** A fold arrow: points right when closed, down when open. */
export function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      width="18"
      height="18"
      viewBox="0 0 16 16"
      aria-hidden="true"
      style={{ transform: open ? "rotate(90deg)" : "none" }}
    >
      <path d="M6 3.5 10.5 8 6 12.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * Open a tree to a chosen depth: "1" shows only the main groups, "All" shows everything.
 * `levels` is how many numbered levels to offer; `value` is the one last picked, if any.
 */
export function LevelPicker(props: { levels: number; value: number | null; onPick: (level: number) => void }) {
  const options = [...Array.from({ length: props.levels }, (_, i) => i + 1), Infinity];
  return (
    <span className="levels" role="group" aria-label="Show levels">
      <span className="small">Show levels</span>
      {options.map((n) => (
        <button
          key={n}
          type="button"
          className={props.value === n ? "active" : ""}
          aria-pressed={props.value === n}
          onClick={() => props.onPick(n)}
        >
          {n === Infinity ? "All" : n}
        </button>
      ))}
    </span>
  );
}

/** A titled box inside a form: the one way every screen groups its fields. */
/** "* Required" at the right of a form's first heading, so it takes no line of its own (Sidharth,
 * 2026-12-21: moved there on the item form first, then on every form). */
export function RequiredNote() {
  return (
    <span className="req-note">
      <span className="req-star">*</span> Required
    </span>
  );
}

/** Fields with their names on the left and boxes on the right, in columns that line up across every
 * box of a form (Sidharth, 2026-12-22, preview mockups/form-layout/5): three columns on a wide screen,
 * two on a narrow one, one on a phone (where the name goes back above its box). `one` makes a single
 * column, for a box that sits in a `FieldBoxes` row; `inset` lines a grid that is not inside such a box
 * up with one that is. */
export function Fields(props: { one?: boolean; inset?: boolean; children: ReactNode }) {
  return <div className={`lf-grid${props.one ? " lf-one" : ""}${props.inset ? " lf-inset" : ""}`}>{props.children}</div>;
}

/** Titled boxes (`Section`) side by side, each one column of `Fields one`, on the same columns as `Fields`. */
export function FieldBoxes(props: { children: ReactNode }) {
  return <div className="lf-boxes">{props.children}</div>;
}

/** One field in `Fields`: its name (with a red "*" when `required`, and the "i" of `hint`), then its box.
 * `span` widens it over 2 or 3 columns (names, notes, addresses); `place` puts it in the first or the last
 * column whatever comes before it (the rest flow left to right); `short` keeps a box for a code or a
 * number short; `top` puts the name level with the first line of a tall box. Anything in `note` (a live
 * line that changes with the data) shows under the box. */
export function Field(props: {
  name: ReactNode;
  required?: boolean;
  hint?: ReactNode;
  span?: 2 | 3;
  place?: "left" | "right";
  short?: boolean;
  top?: boolean;
  note?: ReactNode;
  children: ReactNode;
}) {
  const cls = ["lf", props.span && `lf-span${props.span}`, props.place && `lf-${props.place}`, props.top && "lf-top"]
    .filter(Boolean)
    .join(" ");
  return (
    <label className={cls}>
      <span className={props.required ? "lf-name req" : "lf-name"}>{props.name}</span>
      {props.hint && <Hint>{props.hint}</Hint>}
      <span className={props.short ? "lf-box lf-short" : "lf-box"}>{props.children}</span>
      {props.note}
    </label>
  );
}

/** Tick boxes in a row of `Fields`, under one name: each tick keeps its own label, so it is a `div`, not a `label`. */
export function FieldTicks(props: { name: ReactNode; required?: boolean; hint?: ReactNode; span?: 2 | 3; children: ReactNode }) {
  return (
    <div className={props.span ? `lf lf-span${props.span}` : "lf"}>
      <span className={props.required ? "lf-name req" : "lf-name"}>{props.name}</span>
      {props.hint && <Hint>{props.hint}</Hint>}
      <span className="lf-box lf-ticks">{props.children}</span>
    </div>
  );
}

/** Fields stacked in one column of `Fields`, e.g. City and State beside a tall Address box. */
export function FieldStack(props: { place?: "left" | "right"; children: ReactNode }) {
  return <div className={`lf-stack${props.place ? ` lf-${props.place}` : ""}`}>{props.children}</div>;
}

export function Section(props: { title?: string; required?: boolean; children: React.ReactNode }) {
  return (
    <div className="panel-card">
      {props.title && (
        <h4 className={props.required ? "with-note" : undefined}>
          {props.title}
          {props.required && <RequiredNote />}
        </h4>
      )}
      {props.children}
    </div>
  );
}
