// "Expand All" and "Collapse All" (Sidharth, 2026-12-14, previews mockups/collapse-all/1 and 2):
// one pair of buttons on every screen whose rows or boxes fold open with ▸ / ▾.
import { type ReactNode, type RefObject, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

/** Tells the icons that a page band (and its slot for them) has just been drawn. */
export const FOLD_ALL_SLOT_EVENT = "fold-all-slot";

/** Where the icons go: the slot at the left of the page band's buttons (`PageHeader`), so they sit
 * just before "Actions ▾" or "Print ▾" (Sidharth, 2026-12-21, mockups/collapse-all/5, option A).
 * Screens keep placing the icons where their rows or boxes are; they are drawn in the band. With no
 * band on the page they stay where they were placed. */
function useBandSlot(marker: RefObject<HTMLElement>) {
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const find = useCallback(() => {
    const at = marker.current;
    if (!at) return;
    const page = at.closest("section.page");
    const found =
      page?.querySelector<HTMLElement>("header.band .fold-all-slot") ??
      document.querySelector<HTMLElement>("header.band .fold-all-slot");
    setSlot((was) => (was === found ? was : found));
  }, [marker]);
  // Look again after every redraw: the band can be swapped (a loading band, then the real one).
  useLayoutEffect(() => {
    if (!slot || !slot.isConnected) find();
  });
  useEffect(() => {
    window.addEventListener(FOLD_ALL_SLOT_EVENT, find);
    return () => window.removeEventListener(FOLD_ALL_SLOT_EVENT, find);
  }, [find]);
  return slot && slot.isConnected ? slot : null;
}

/** Draws `children` in the page band's slot, leaving an invisible marker where it was placed. */
function InBand(props: { children: ReactNode; markerRef?: RefObject<HTMLSpanElement> }) {
  const own = useRef<HTMLSpanElement>(null);
  const marker = props.markerRef ?? own;
  const slot = useBandSlot(marker);
  return (
    <>
      <span ref={marker} className="fold-all-marker" hidden />
      {slot ? createPortal(props.children, slot) : props.children}
    </>
  );
}

/** The two buttons, as small icons named on hover (Sidharth, 2026-12-15, mockups/collapse-all/3),
 * drawn in the page band just left of "Actions ▾" / "Print ▾" (2026-12-21, mockups/collapse-all/5). */
export function FoldAll(props: { onExpand: () => void; onCollapse: () => void }) {
  return (
    <InBand>
      <FoldAllIcons onExpand={props.onExpand} onCollapse={props.onCollapse} />
    </InBand>
  );
}

function FoldAllIcons(props: { onExpand: () => void; onCollapse: () => void }) {
  return (
    <span className="fold-all no-print" role="group" aria-label="Open or close every row">
      <button type="button" className="link" title="Expand All" aria-label="Expand All" onClick={props.onExpand}>
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
          <path d="M4 3l4 4 4-4M4 9l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </button>
      <button type="button" className="link" title="Collapse All" aria-label="Collapse All" onClick={props.onCollapse}>
        <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true">
          <path d="M4 7l4-4 4 4M4 13l4-4 4 4" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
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
 * Posting, Stock Entries, Connections…) on the page where it is placed (drawn in the band). Greyed-out
 * boxes stay shut. Shows only while the page has two or more such boxes (they can arrive after the
 * page loads). */
export function FoldAllBoxes() {
  const ref = useRef<HTMLSpanElement>(null);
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
  if (count < 2) return <span ref={ref} className="fold-all-marker" hidden />;
  return (
    <InBand markerRef={ref}>
      <FoldAllIcons onExpand={() => set(true)} onCollapse={() => set(false)} />
    </InBand>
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
