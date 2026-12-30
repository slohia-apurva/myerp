import { Combobox } from "./Combobox";
import { money, rateText } from "./Companies";

/** Debit Note lines on a bill without goods receipt (Sidharth, 2026-12-11, preview
 * service-po/2): goods not kept in stock. Each line claims a lower "Rate" (agreed rate on
 * a quantity) or pieces "Sent Back" (at the bill's rate). Served by buying/bill_only_notes.py. */
export type BillOnlyLine = {
  id?: number;
  expense_line?: number | null;
  claim?: string;
  /** Goods kept in stock billed before they came: only "Not Received" (2026-12-12). */
  to_come?: boolean;
  item_name: string;
  item_number?: string;
  hsn: string;
  unit_name: string;
  billed_qty: string;
  left_qty: string;
  qty: string;
  rate: string;
  new_rate: string | null;
  gst_rate: string;
  taxable?: string;
  amount?: string;
};

const CLAIMS = [
  { value: "rate", label: "Rate" },
  { value: "sent_back", label: "Sent Back" },
];
const num = (v: string | null | undefined) => Number(v) || 0;
const r2 = (n: number) => Math.round(n * 100) / 100;

/** The line's taxable as the server works it out. */
export const billOnlyTaxable = (l: BillOnlyLine) =>
  (l.claim ?? "rate") === "rate" ? (l.new_rate == null || l.new_rate === "" ? 0 : r2(num(l.qty) * (num(l.rate) - num(l.new_rate)))) : r2(num(l.qty) * num(l.rate));

export function BillOnlyLinesTable(props: { lines: BillOnlyLine[]; interstate: boolean; onChange?: (i: number, patch: Partial<BillOnlyLine>) => void }) {
  const { lines, onChange } = props;
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            <th>Item</th>
            <th className="num">Billed</th>
            <th>Claim</th>
            <th className="num">Qty</th>
            <th className="num">Agreed Rate</th>
            <th className="num">Taxable ₹</th>
            <th className="num">GST %</th>
            <th className="num">Amount ₹</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => {
            const claim = l.claim ?? "rate";
            const taxable = billOnlyTaxable(l);
            const amount = r2(taxable + r2((taxable * num(l.gst_rate)) / 100));
            return (
              <tr key={l.id ?? `${l.expense_line}-${i}`}>
                <td>{i + 1}</td>
                <td className="po-item">
                  <b>{l.item_name}</b>
                  <span className="small">
                    {l.item_number && `${l.item_number} · `}HSN {l.hsn}
                  </span>
                </td>
                <td className="num nowrap">
                  {Number(l.billed_qty)} {l.unit_name} × {rateText(l.rate)}
                </td>
                <td>
                  {l.to_come ? (
                    "Not Received"
                  ) : onChange ? (
                    <Combobox
                      required
                      value={claim}
                      onChange={(v) => onChange(i, { claim: v || "rate", new_rate: v === "sent_back" ? null : l.rate, qty: v === "sent_back" ? "0" : l.billed_qty })}
                      options={CLAIMS}
                    />
                  ) : claim === "rate" ? (
                    "Rate"
                  ) : (
                    "Sent Back"
                  )}
                </td>
                <td className="num">
                  {onChange ? <input className="num-in" inputMode="decimal" value={l.qty} onChange={(e) => onChange(i, { qty: e.target.value })} aria-label="Quantity" /> : Number(l.qty)}
                  {claim === "sent_back" && <span className="small">of {Number(l.left_qty)} {l.to_come ? "not received" : "left"}</span>}
                </td>
                <td className="num">
                  {claim === "sent_back" ? (
                    "—"
                  ) : onChange ? (
                    <input className="num-in" inputMode="decimal" value={l.new_rate ?? ""} onChange={(e) => onChange(i, { new_rate: e.target.value })} aria-label="Agreed rate" />
                  ) : (
                    money(l.new_rate ?? "0")
                  )}
                </td>
                <td className="num">{money(String(l.taxable ?? taxable))}</td>
                <td className="num">{Number(l.gst_rate)}</td>
                <td className="num">{money(String(l.amount ?? amount))}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
