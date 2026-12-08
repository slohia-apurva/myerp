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
