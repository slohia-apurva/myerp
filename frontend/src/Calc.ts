/**
 * Sums in number boxes (Sidharth, 2026-11-30, preview mockups/calculated-fields/1): in any
 * number box (an input with `inputMode="decimal"`: quantities, rates, amounts, discounts) a
 * person may type a sum such as "26-8.6", "19x26" or "(511.4-20)*2". While they type, the answer
 * shows in green under the box ("= 17.4"); when they leave the box (Tab, Enter or a click
 * elsewhere) the box takes the answer, through a normal input event, so the screen's own
 * onChange runs as if they had typed it. Commas ("1,02,280") are dropped.
 *
 * A sum that cannot be worked out ("26-", "5/0") is left as typed: the box turns red, the note
 * reads "Not a complete sum", and the browser refuses to submit a form holding it.
 *
 * Installed once for the whole app from main.tsx, so every screen, present and future, gets it.
 * Whole-number boxes (`inputMode="numeric"`: PIN codes, phone-like numbers, days) are left alone.
 */

import { pageZoom } from "./Zoom";

const BOX = 'input[inputmode="decimal"]';
const PLAIN = /^[-+]?(\d+\.?\d*|\.\d+)$/;
const BAD = "Not a complete sum";

/** The value of a sum, or null when it is not one. Only numbers, + - * / (also x × ÷ −) and
 * brackets; no `eval`. */
export function calculate(text: string): number | null {
  const s = text.replace(/[\s,]/g, "").replace(/[x×X]/g, "*").replace(/÷/g, "/").replace(/−/g, "-");
  if (!s) return null;
  let i = 0;
  const peek = () => s[i];
  function number(): number | null {
    const m = /^(\d+\.?\d*|\.\d+)/.exec(s.slice(i));
    if (!m) return null;
    i += m[0].length;
    return Number(m[0]);
  }
  function factor(): number | null {
    const c = peek();
    if (c === "-" || c === "+") {
      i++;
      const v = factor();
      return v === null ? null : c === "-" ? -v : v;
    }
    if (c === "(") {
      i++;
      const v = expr();
      if (v === null || peek() !== ")") return null;
      i++;
      return v;
    }
    return number();
  }
  function term(): number | null {
    let v = factor();
    while (v !== null && (peek() === "*" || peek() === "/")) {
      const op = s[i++];
      const r = factor();
      if (r === null) return null;
      if (op === "/" && r === 0) return null;
      v = op === "*" ? v * r : v / r;
    }
    return v;
  }
  function expr(): number | null {
    let v = term();
    while (v !== null && (peek() === "+" || peek() === "-")) {
      const op = s[i++];
      const r = term();
      if (r === null) return null;
      v = op === "+" ? v + r : v - r;
    }
    return v;
  }
  const v = expr();
  if (v === null || i !== s.length || !Number.isFinite(v)) return null;
  return v;
}

/** The answer as the box should hold it: at most 6 decimals, no trailing zeros. */
export function answer(v: number): string {
  const r = Number(v.toFixed(6));
  return String(Object.is(r, -0) ? 0 : r);
}

/** What a box holds: nothing to do, a sum with its answer, or a sum that cannot be worked out. */
function read(value: string): { kind: "plain" } | { kind: "sum"; result: string } | { kind: "bad" } {
  const t = value.trim();
  if (!t || PLAIN.test(t)) return { kind: "plain" };
  const noCommas = t.replace(/[\s,]/g, "");
  // Not a number and not even trying to be a sum (letters etc.): leave it to the screen.
  if (!/^[\d.,\s+\-*/xX×÷−()]+$/.test(t)) return { kind: "plain" };
  if (PLAIN.test(noCommas)) return { kind: "sum", result: answer(Number(noCommas)) };
  const v = calculate(t);
  return v === null ? { kind: "bad" } : { kind: "sum", result: answer(v) };
}

const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;

/** Puts the answer into the box the way typing would, so React's onChange sees it. */
function fill(input: HTMLInputElement, value: string) {
  setValue.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
}

const flagged = new Set<HTMLInputElement>();
function mark(input: HTMLInputElement, bad: boolean) {
  if (bad) {
    input.setCustomValidity(BAD);
    input.setAttribute("data-calc-bad", "");
    flagged.add(input);
  } else if (flagged.has(input)) {
    input.setCustomValidity("");
    input.removeAttribute("data-calc-bad");
    flagged.delete(input);
  }
}
/** A screen may change a red box's value itself (a reload, a recalculation): re-check before
 * a form is submitted so an old note never blocks it. */
function recheck() {
  for (const input of Array.from(flagged)) {
    if (!input.isConnected) flagged.delete(input);
    else mark(input, read(input.value).kind === "bad");
  }
}

let note: HTMLDivElement | null = null;
let noteFor: HTMLInputElement | null = null;
function showNote(input: HTMLInputElement) {
  const r = read(input.value);
  if (r.kind === "plain" || (r.kind === "sum" && !/[+\-*/xX×÷−()]/.test(input.value.trim().replace(/^[-+]/, "")))) {
    hideNote();
    return;
  }
  if (!note) {
    note = document.createElement("div");
    note.className = "calc-note";
    note.setAttribute("aria-live", "polite");
    document.body.appendChild(note);
  }
  noteFor = input;
  note.textContent = r.kind === "sum" ? `= ${r.result}` : BAD;
  note.classList.toggle("bad", r.kind === "bad");
  place();
}
function place() {
  if (!note || !noteFor) return;
  const box = noteFor.getBoundingClientRect();
  const z = pageZoom(); // screen pixels in, page pixels out (Zoom.ts)
  note.style.top = `${(box.bottom + 3) / z}px`;
  note.style.left = `${box.left / z}px`;
  note.style.width = `${box.width / z}px`;
}
function hideNote() {
  if (note) note.remove();
  note = null;
  noteFor = null;
}

function box(target: EventTarget | null): HTMLInputElement | null {
  return target instanceof HTMLInputElement && target.matches(BOX) && !target.readOnly && !target.disabled ? target : null;
}

/** Works out the sum in the box, if it holds one. */
function settle(input: HTMLInputElement) {
  const r = read(input.value);
  if (r.kind === "sum" && r.result !== input.value) fill(input, r.result);
  mark(input, r.kind === "bad");
}

export function sumsInNumberBoxes() {
  document.addEventListener(
    "input",
    (e) => {
      const input = box(e.target);
      if (!input) return;
      if (flagged.has(input) && read(input.value).kind !== "bad") mark(input, false);
      if (document.activeElement === input) showNote(input);
    },
    true,
  );
  document.addEventListener(
    "focusin",
    (e) => {
      const input = box(e.target);
      if (input) showNote(input);
    },
    true,
  );
  document.addEventListener(
    "focusout",
    (e) => {
      const input = box(e.target);
      if (!input) return;
      hideNote();
      settle(input);
    },
    true,
  );
  document.addEventListener(
    "keydown",
    (e) => {
      if (e.key !== "Enter") return;
      const input = box(e.target);
      if (input) {
        settle(input);
        hideNote();
      }
      recheck();
    },
    true,
  );
  document.addEventListener("click", recheck, true);
  window.addEventListener("scroll", place, true);
  window.addEventListener("resize", place);
}
