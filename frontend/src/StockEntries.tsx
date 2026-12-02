// The "Stock Entries" section (Sidharth, 2026-12-02: "with ledger entries can we also have stock
// entries shown ... with value"): beside "Ledger Posting" on every entry that moves stock, each
// line it put into or took out of the stock ledger, with the bin, batch, rate and value. An
// invoice moves no stock itself, so it names the goods receipts or delivery notes that did.
import { useEffect, useState } from "react";
import { api } from "./api";
import { BatchLink } from "./BatchLink";
import { money } from "./Companies";
import { Fold } from "./Master";

type Row = {
  item_name: string;
  item_number: string;
  hsn: string;
  place: string;
  batch: string;
  batch_id: number | null;
  qty_in: string;
  qty_out: string;
  unit: string;
  rate: string;
  value: string;
  valued: boolean;
};
type MovedBy = { id: number; number: string; kind: string; page: string; qty: string; value: string };
type Data = { posted: boolean; reversed: boolean; rows: Row[]; moved_by: MovedBy[] };

const qty = (v: string) =>
  v ? Number(v).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 6 }) : "";

/** `kind` is the entry's voucher type ("goods_receipt", "delivery_note", "purchase_invoice"…).
 * Shows nothing until the entry has moved stock (a draft, or a credit note with no goods back). */
export function StockEntries({ companyId, kind, id, stamp }: { companyId: number; kind: string; id: number; stamp?: unknown }) {
  const [data, setData] = useState<Data | null>(null);
  useEffect(() => {
    api<Data>(`v1/companies/${companyId}/stock-entries/?kind=${kind}&id=${id}`).then(setData, () => setData(null));
  }, [companyId, kind, id, stamp]);
  if (!data) return null;
  if (data.moved_by.length) {
    return (
      <Fold title="Stock Entries" open summary={`From the ${data.moved_by[0].kind}`}>
        <p className="small">
          This {kind === "sales_invoice" ? "invoice" : "bill"} moves no stock.{" "}
          {data.moved_by.map((d, i) => (
            <span key={d.id}>
              {i > 0 && "; "}
              The goods {kind === "sales_invoice" ? "went out" : "came in"} on{" "}
              <a href={`#/companies/${companyId}/${d.page}?view=${d.id}`}>{d.number}</a>
              {d.qty ? `: ${d.qty}` : ""}
              {Number(d.value) ? `, ₹${money(d.value)}` : ""}
            </span>
          ))}
          .
        </p>
      </Fold>
    );
  }
  if (!data.rows.length) return null;
  const sum = (key: "qty_in" | "qty_out" | "value") => data.rows.reduce((s, r) => s + Number(r[key] || 0), 0);
  const units = new Set(data.rows.map((r) => r.unit));
  const oneUnit = units.size === 1 ? [...units][0] : "";
  const totalIn = sum("qty_in");
  const totalOut = sum("qty_out");
  const valued = data.rows.some((r) => r.valued);
  const moved = [totalIn ? `${qty(String(totalIn))} ${oneUnit} in` : "", totalOut ? `${qty(String(totalOut))} ${oneUnit} out` : ""]
    .filter(Boolean)
    .join(", ");
  const summary = [data.reversed ? "Reversed on cancel" : "Posted", `${data.rows.length} ${data.rows.length === 1 ? "line" : "lines"}`, oneUnit ? moved : ""]
    .filter(Boolean)
    .join(" · ");
  return (
    <Fold title="Stock Entries" open summary={summary}>
      <div className="table-scroll">
        <table className="grid stock-entries">
          <thead>
            <tr>
              <th>Item</th>
              <th>Store / Bin</th>
              <th>Batch</th>
              <th className="num">In</th>
              <th className="num">Out</th>
              <th>Unit</th>
              <th className="num">Rate ₹</th>
              <th className="num">Value ₹</th>
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r, i) => (
              <tr key={i}>
                <td>
                  {r.item_name}
                  <div className="small">
                    {r.item_number}
                    {r.hsn ? ` · HSN ${r.hsn}` : ""}
                  </div>
                </td>
                <td>{r.place}</td>
                <td>
                  <BatchLink id={r.batch_id} number={r.batch} />
                </td>
                <td className="num ok-note">{qty(r.qty_in)}</td>
                <td className="num bad-note">{qty(r.qty_out)}</td>
                <td>{r.unit}</td>
                {r.valued ? (
                  <>
                    <td className="num">{money(r.rate)}</td>
                    <td className="num">{money(r.value)}</td>
                  </>
                ) : (
                  <td colSpan={2} className="small">
                    Not our stock
                  </td>
                )}
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={3}>Total</td>
              <td className="num">{oneUnit && totalIn ? qty(String(totalIn)) : ""}</td>
              <td className="num">{oneUnit && totalOut ? qty(String(totalOut)) : ""}</td>
              <td colSpan={2}></td>
              <td className="num">{valued ? money(sum("value")) : ""}</td>
            </tr>
          </tfoot>
        </table>
      </div>
      {data.reversed && <p className="small">These stock entries were reversed when the entry was cancelled.</p>}
    </Fold>
  );
}
