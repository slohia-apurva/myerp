import { useState } from "react";
import { ApiError } from "./api";
import { existingHref } from "./ErrorNote";

/** Locked rates on orders (Sidharth, 2026-11-26): a rate that comes from the
 * party's own Item Prices or its price list shows grey with a lock and cannot be
 * typed over; a line with no such price takes a typed rate, marked "Typed (no
 * price set)". The server refuses a changed locked rate too (core/price_lists.py). */

export function RateBox({
  label,
  value,
  locked,
  onChange,
  why,
  placeholder,
  expired,
}: {
  label: string;
  value: string;
  locked: boolean;
  onChange: (value: string) => void;
  why: string;
  placeholder?: string;
  /** The price is past its Valid Upto: rate 0, shown red. */
  expired?: boolean;
}) {
  if (locked) {
    return (
      <span className={expired ? "rate-locked expired" : "rate-locked"} title={expired ? "The price has expired, so the rate is 0. Add a new price to the price list or Item Prices, then open this order again." : why}>
        <span aria-hidden="true">🔒</span>
        <input className="num" aria-label={label} value={value} placeholder={placeholder} readOnly tabIndex={-1} />
      </span>
    );
  }
  return <input className="num" inputMode="decimal" aria-label={label} placeholder={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />;
}

/** Whether a rate's source words say its price is past its Valid Upto (Sidharth,
 * 2026-12-08: the rate is then 0 and the order cannot be submitted). */
export const priceExpired = (source: string | undefined) => !!source && source.includes("price expired");

/** The words under a rate: where a locked rate came from, or that it was typed. */
export function RateSource({ line }: { line: { item: string; rate: string; source: string; locked: boolean } }) {
  if (line.locked) return <span className={priceExpired(line.source) ? "small rate-from expired" : "small rate-from"}>{line.source}</span>;
  if (line.item && line.rate) return <span className="small rate-typed">Typed (no price set)</span>;
  return null;
}

type Expired = { line: number; text: string };
type ExpiredStop = { lines: Expired[]; href: string | null; name: string };

/** Submit refused because order lines have prices past their Valid Upto (Sidharth,
 * 2026-12-08): a popup listing them, each with "Go to line", and "Open Price List"
 * (or the party's ledger, for its own prices) in a new tab, keeping this form. */
export function useExpiredPrices() {
  const [stop, setStop] = useState<ExpiredStop | null>(null);
  /** True (and shows the popup) when `err` is such a refusal. */
  const caught = (err: unknown): boolean => {
    if (!(err instanceof ApiError) || !err.data || typeof err.data !== "object") return false;
    const rows = (err.data as { expired_prices?: { line: string | number; text: string }[] }).expired_prices;
    if (!rows?.length) return false;
    const link = err.existing;
    setStop({
      lines: rows.map((r) => ({ line: Number(r.line), text: r.text })),
      href: link ? existingHref(link) : null,
      name: link?.kind === "price_list" ? "Open Price List" : "Open Item Prices",
    });
    return true;
  };
  const goTo = (line: number) => {
    setStop(null);
    const box = document.querySelector<HTMLElement>(`[aria-label="Rate ${line}"]`);
    box?.closest("tr")?.scrollIntoView({ behavior: "smooth", block: "center" });
    box?.focus();
  };
  const popup = stop && (
    <div className="popup-back" role="presentation">
      <div className="popup grn-check" role="dialog" aria-modal="true" aria-label="This order cannot be submitted yet">
        <h3>Cannot submit: price expired ({stop.lines.length})</h3>
        <table className="grid">
          <tbody>
            {stop.lines.map((p) => (
              <tr key={p.line}>
                <td className="bad-note">✕</td>
                <td>
                  Line {p.line}: {p.text}
                </td>
                <td>
                  <button type="button" className="link" onClick={() => goTo(p.line)}>
                    Go to line
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small">
          Nothing has been submitted. Add a new price (a line with a later "From Date"), save it, and come back to this tab: the rate is read
          again by itself.
        </p>
        <div className="popup-actions">
          {stop.href && (
            <a className="button" href={stop.href} target="_blank" rel="noopener">
              {stop.name}
            </a>
          )}
          <button type="button" className="link" onClick={() => setStop(null)}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
  return { caught, popup };
}
