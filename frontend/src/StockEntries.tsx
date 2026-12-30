// The "Stock Entries" section (Sidharth, 2026-12-02: "with ledger entries can we also have stock
// entries shown ... with value"): beside "Ledger Posting" on every entry that moves stock, each
// line it put into or took out of the stock ledger, with the bin, batch, rate and value. An
// invoice moves no stock itself, so it names the goods receipts or delivery notes that did.
import { useEffect, useState } from "react";
import { api } from "./api";
import { BatchLink } from "./BatchLink";
import { money, rateText } from "./Companies";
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
type Link = { type_label: string; id: number; number: string; page: string };
type Recost = {
  id: number;
  number: string;
  date: string;
  item_name: string;
  qty: string;
  unit: string;
  issue: Link;
  cause: Link;
  cost_was: string;
  cost_now: string;
  difference: string;
  cancelled: boolean;
  posting: { ledger_name: string; debit: string; credit: string }[];
};
type Data = { posted: boolean; reversed: boolean; rows: Row[]; moved_by: MovedBy[]; recosts: Recost[] };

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
  return (
    <>
      <Moves data={data} />
      {data.recosts.length > 0 && <Recosts companyId={companyId} rows={data.recosts} />}
    </>
  );
}

const day = (d: string) => d.split("-").reverse().join("-");

/** "Costed Again" (Sidharth, 2026-12-11, preview mockups/cost-follows-goods/2): a receipt entered
 * with an earlier date made later issues take its older stock first; each such issue's cost is
 * corrected by a Stock Re-cost entry dated the issue's own date. */
function Recosts({ companyId, rows }: { companyId: number; rows: Recost[] }) {
  const link = (l: Link) =>
    l.page ? <a href={`#/companies/${companyId}/${l.page}?view=${l.id}`}>{l.number}</a> : <span>{l.number}</span>;
  const live = rows.filter((r) => !r.cancelled);
  const total = live.reduce((s, r) => s + Number(r.difference), 0);
  return (
    <Fold title="Costed Again" open summary={`${rows.length} ${rows.length === 1 ? "issue" : "issues"} · cost ${total > 0 ? "up" : "down"} ₹${money(String(Math.abs(total)))}`}>
      <p className="small">
        A receipt was entered with a date before these issues. Oldest stock goes out first, so each issue's cost is
        corrected by a Stock Re-cost entry on the issue's own date.
      </p>
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Re-cost</th>
              <th>Issue</th>
              <th>Receipt Entered Late</th>
              <th>Item</th>
              <th className="num">Qty</th>
              <th className="num">Cost Was ₹</th>
              <th className="num">Cost Now ₹</th>
              <th className="num">Difference ₹</th>
              <th>Ledger Posting</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td>
                  {r.number}
                  <div className="small">{day(r.date)}{r.cancelled ? " · Cancelled" : ""}</div>
                </td>
                <td>
                  {link(r.issue)}
                  <div className="small">{r.issue.type_label}</div>
                </td>
                <td>
                  {link(r.cause)}
                  <div className="small">{r.cause.type_label}</div>
                </td>
                <td>{r.item_name}</td>
                <td className="num">
                  {qty(r.qty)} {r.unit}
                </td>
                <td className="num">{money(r.cost_was)}</td>
                <td className="num">{money(r.cost_now)}</td>
                <td className="num">{money(r.difference)}</td>
                <td className="small">
                  {r.posting.map((p, i) => (
                    <div key={i}>
                      {Number(p.debit) ? `Dr ${p.ledger_name} ${money(p.debit)}` : `Cr ${p.ledger_name} ${money(p.credit)}`}
                    </div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Fold>
  );
}

function Moves({ data }: { data: Data }) {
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
                    <td className="num">{rateText(r.rate)}</td>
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

type Followed = { where: string; entry: Link; date: string; qty: string; unit: string; value: string; ledger_name: string };

/** "Where The Extra Cost Went" (Sidharth, 2026-12-11, preview mockups/cost-follows-goods/1): a bill,
 * customs duty or debit note that changes what received goods are worth follows each part to where
 * the goods are now: stock still held is revalued, goods used take it into the ledger that booked
 * their use. Shows nothing when the entry changed no value. */
export function CostFollowed({ companyId, kind, id, stamp }: { companyId: number; kind: string; id: number; stamp?: unknown }) {
  const [rows, setRows] = useState<Followed[] | null>(null);
  useEffect(() => {
    api<{ rows: Followed[] }>(`v1/companies/${companyId}/cost-follow/?kind=${kind}&id=${id}`).then(
      (d) => setRows(d.rows),
      () => setRows(null),
    );
  }, [companyId, kind, id, stamp]);
  if (!rows || !rows.length) return null;
  const total = rows.reduce((s, r) => s + Number(r.value), 0);
  return (
    <Fold title="Where The Extra Cost Went" open summary={`₹${money(String(Math.abs(total)))} ${total < 0 ? "under" : "over"} the receipt value`}>
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Where The Goods Are</th>
              <th>Entry</th>
              <th className="num">Qty</th>
              <th className="num">Extra Cost ₹</th>
              <th>Booked To</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                <td>{r.where}</td>
                <td>
                  {r.entry.page ? (
                    <a href={`#/companies/${companyId}/${r.entry.page}?view=${r.entry.id}`}>{r.entry.number}</a>
                  ) : (
                    r.entry.number
                  )}
                  <div className="small">
                    {r.entry.type_label} · {day(r.date)}
                  </div>
                </td>
                <td className="num">
                  {qty(r.qty)} {r.unit}
                </td>
                <td className="num">{money(r.value)}</td>
                <td>{r.ledger_name}</td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr>
              <td colSpan={3}>Total</td>
              <td className="num">{money(String(total))}</td>
              <td></td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="small">
        Goods still held are revalued wherever they are; goods already used take their share into the ledger that
        booked their use. Goods sent back to the supplier take none: the debit note settles them.
      </p>
    </Fold>
  );
}
