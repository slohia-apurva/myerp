import { useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { pageZoom } from "./Zoom";

/** A field's fixed help text, shown from a small green "i" after the field's name instead of a line
 * under the field (Sidharth, 2026-12-22: "for all help lines we can do a hover on, this will reduce
 * spacing"). On a computer, resting the mouse on the "i" (or tabbing to it) shows the help in a dark
 * bubble; on a phone or tablet a tap opens it in a light green strip under the field, and a second tap
 * closes it. Put it inside the field's `<label>`, where the help line used to be. Only for text that
 * never changes: live notes (outstanding, stock, warnings) stay as `<span className="small">`. */
export function Hint({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);
  const [open, setOpen] = useState(false);

  // The "i" sits just after the field's name, the label's first piece of text (or the name of a row of
  // ticks, `FieldTicks`, which is a div so that each tick keeps its own label).
  useLayoutEffect(() => {
    const label = ref.current?.closest<HTMLElement>("label, div.lf");
    if (!label) return;
    const place = () => {
      const head = headingOf(label);
      if (!head) return setAt(null);
      // An element's own box takes in its "*" (drawn by .req::after); a bare text node needs a range.
      let r: DOMRect;
      if (head instanceof Element) r = head.getBoundingClientRect();
      else {
        const range = document.createRange();
        range.selectNodeContents(head);
        r = range.getBoundingClientRect();
      }
      const l = label.getBoundingClientRect();
      const z = pageZoom();
      setAt({ left: (r.right - l.left) / z + 6, top: (r.top - l.top + r.height / 2) / z });
    };
    place();
    const watch = new ResizeObserver(place);
    watch.observe(label);
    return () => watch.disconnect();
  }, []);

  return (
    <span ref={ref} className={`field-hint${open ? " open" : ""}${at ? "" : " unplaced"}`} style={at ? ({ "--hint-x": `${at.left}px`, "--hint-y": `${at.top}px` } as CSSProperties) : undefined}>
      <button
        type="button"
        className="hint-i"
        aria-label="Help"
        aria-expanded={open}
        onClick={(e) => {
          e.preventDefault();
          setOpen((o) => !o);
        }}
        onBlur={() => setOpen(false)}
      >
        i
      </button>
      <span className="hint-text" role="tooltip">
        {children}
      </span>
    </span>
  );
}

/** The label's name: its first text or element before the field itself. */
function headingOf(label: HTMLElement): Node | null {
  for (const node of Array.from(label.childNodes)) {
    if (node.nodeType === Node.TEXT_NODE) {
      if (node.textContent?.trim()) return node;
      continue;
    }
    if (!(node instanceof HTMLElement)) continue;
    if (node.matches("input, select, textarea, button, .combo, .field-hint, .small") || node.querySelector("input, select, textarea")) return null;
    return node;
  }
  return null;
}
