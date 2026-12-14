// "Expand All" and "Collapse All" (Sidharth, 2026-12-14, previews mockups/collapse-all/1 and 2):
// one pair of buttons on every screen whose rows or boxes fold open with ▸ / ▾.
import { useCallback, useEffect, useRef, useState } from "react";

/** The two buttons. Report tables put them at the top left of the table; entry screens above
 * their folding boxes (`FoldAllBoxes`). */
export function FoldAll(props: { onExpand: () => void; onCollapse: () => void; className?: string }) {
  return (
    <span className={"fold-all no-print" + (props.className ? " " + props.className : "")} role="group" aria-label="Open or close every row">
      <button type="button" className="link" onClick={props.onExpand}>
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
          <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        Expand All
      </button>
      <button type="button" className="link" onClick={props.onCollapse}>
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
          <path d="M4 10l4-4 4 4" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
        Collapse All
      </button>
    </span>
  );
}

/** Which rows of a report are open: any number at once, so "Expand All" can open every row on
 * the page (they used to open one at a time). */
export type OpenRows = {
  is: (key: string) => boolean;
  toggle: (key: string) => void;
  all: (keys: string[]) => void;
  none: () => void;
};

export function useOpenRows(): OpenRows {
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set());
  const is = useCallback((key: string) => open.has(key), [open]);
  const toggle = useCallback(
    (key: string) =>
      setOpen((was) => {
        const now = new Set(was);
        if (now.has(key)) now.delete(key);
        else now.add(key);
        return now;
      }),
    [],
  );
  const all = useCallback((keys: string[]) => setOpen(new Set(keys)), []);
  const none = useCallback(() => setOpen(new Set()), []);
  return { is, toggle, all, none };
}

/** The pair for an entry or master screen: opens or closes every folding box (`Fold`, Ledger
 * Posting, Stock Entries, Connections…) on the page it sits in. Greyed-out boxes stay shut. Shows
 * only while the page has two or more such boxes (they can arrive after the page loads). */
export function FoldAllBoxes() {
  const ref = useRef<HTMLDivElement>(null);
  const [count, setCount] = useState(0);
  const page = () => ref.current?.closest(".doc-page, .side-layout, section") ?? null;
  const boxes = () => Array.from(page()?.querySelectorAll<HTMLDetailsElement>("details.fold:not(.off)") ?? []);
  useEffect(() => {
    const root = page();
    if (!root) return;
    const count = () => setCount(boxes().length);
    count();
    const watch = new MutationObserver(count);
    watch.observe(root, { childList: true, subtree: true });
    return () => watch.disconnect();
  }, []);
  const set = (open: boolean) =>
    boxes().forEach((d) => {
      d.open = open;
    });
  return (
    <div ref={ref} className="fold-all-bar no-print" hidden={count < 2}>
      <FoldAll onExpand={() => set(true)} onCollapse={() => set(false)} />
    </div>
  );
}

/** For forms whose sections open one at a time (item, ledger and party forms): "Expand All" opens
 * every section, and they then fold one by one until "Collapse All" or a section is picked from
 * elsewhere (a Save error's "Go to field", Setup Check's "Fix ›"), which goes back to one at a time. */
export function useSectionsOpen<K extends string>(tab: K, setTab: (k: K) => void, none: K) {
  const [many, setMany] = useState<ReadonlySet<K> | null>(null);
  const was = useRef(tab);
  if (was.current !== tab) {
    was.current = tab;
    if (many) setMany(null);
  }
  return {
    isOpen: (k: K) => (many ? many.has(k) : tab === k),
    toggle: (k: K) => {
      if (!many) return setTab(tab === k ? none : k);
      const next = new Set(many);
      if (next.has(k)) {
        next.delete(k);
        if (tab === k) {
          was.current = none;
          setTab(none);
        }
      } else next.add(k);
      setMany(next);
    },
    expand: (keys: K[]) => setMany(new Set(keys)),
    collapse: () => {
      setMany(null);
      setTab(none);
    },
  };
}
