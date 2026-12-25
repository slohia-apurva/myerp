import { useEffect, useState } from "react";
import { api } from "./api";
import { Barcode } from "./barcode";
import { closeThisTab } from "./Create";
import { ErrorNote } from "./ErrorNote";

/** The Manufacturing Order's "Production Order (Operator Copy)" (Sidharth, 2026-12-12, preview 10 in
 * mockups/manufacturing, approved): one A4 page for the floor, like a production order job card, with
 * no rates or values. What to make, the Pack Details to print on the pack, how it is packed (the item's
 * units), the Packing Notes as numbered steps with Done/By boxes, the materials to collect from the
 * pick list, and a daily output log and quality checks to fill in by hand. */

type Pick = {
  location_name: string;
  batch_number: string;
  package_number: string;
  qty: string;
  tc?: string;
};
/** A batch already sent to the floor, with its Transaction Certificate line. */
type Sent = { batch: number; batch_number: string; qty: string; tc: string };
type Line = {
  item: number;
  item_name: string;
  item_number: string;
  unit_name: string;
  per_unit: string;
  loss_pct: string;
  required: string;
  issued?: string;
  stock_unit_name?: string;
  picks?: Pick[];
  sent_batches?: Sent[];
};
type Order = {
  number: string;
  status: string;
  branch_name: string;
  item_name: string;
  item_number: string;
  qty: string;
  unit_name: string;
  stock_qty: string;
  stock_unit_name: string;
  bom_version: number;
  customer_name: string;
  start_date: string;
  due_date: string;
  sales_order_number: string;
  materials_from_name: string;
  goods_to_name: string;
  supervisor_name: string;
  mrp: string | null;
  usp: string;
  batch_no: string;
  pkd_date: string | null;
  best_before_value: number | null;
  best_before_unit: string;
  expiry_date: string | null;
  packing_notes: string;
  cleaning_checklist?: string;
  cleaning_standard?: string;
  lines: Line[];
  pack_levels?: {
    unit_name: string;
    contains_qty: string;
    contains_unit_name: string;
    stock_qty: string;
  }[];
  letterhead?: { mark?: string; name: string };
};

/** One check or step per line; "1." or bullets typed in front are dropped. */
const asLines = (text: string) =>
  text
    .split(/\n+/)
    .map((s) => s.replace(/^\s*(\d+[.)]|[-•*])\s*/, "").trim())
    .filter(Boolean);
const dmy = (iso: string | null) =>
  iso ? iso.slice(0, 10).split("-").reverse().join("-") : "";
const num = (v: string) =>
  Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

/** Packages of each bin and batch bundled: "PK-000870 to PK-000872" when the run is unbroken,
 * one group per line, with the batch's Transaction Certificate ("TC … dt …" or "TC pending")
 * under it for certified (organic) materials. */
function PicksText({ picks }: { picks: Pick[] }) {
  const byBin = new Map<string, { bags: string[]; tc: string }>();
  for (const p of picks) {
    const key = [p.location_name, p.batch_number].filter(Boolean).join(" · ");
    const g = byBin.get(key) ?? { bags: [], tc: p.tc ?? "" };
    g.bags.push(p.package_number || `${p.qty} loose`);
    byBin.set(key, g);
  }
  return (
    <>
      {[...byBin.entries()].map(([where, { bags, tc }]) => (
        <div key={where}>
          {where} · {bags.length > 3 ? `${bags[0]} to ${bags[bags.length - 1]} (${bags.length})` : bags.join(", ")}
          {tc && <div className="op-small">{tc}</div>}
        </div>
      ))}
    </>
  );
}

/** Batches already sent: "Batch GTE-DJ-2611 · 42.5", each with its TC line. */
function SentText({ sent, unit }: { sent: Sent[]; unit: string }) {
  return (
    <>
      {sent.map((b) => (
        <div key={b.batch}>
          Sent: {b.batch_number} · {num(b.qty)} {unit}
          {b.tc && <div className="op-small">{b.tc}</div>}
        </div>
      ))}
    </>
  );
}

/** What is still to come from the store: needed less what Material Issues sent (net of returns). */
const left = (l: Line) =>
  Math.max(Number(l.required) - Number(l.issued ?? 0), 0);

export function OperatorCopy({ id }: { id: number }) {
  const [o, setO] = useState<Order | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Order>(`v1/manufacturing-orders/${id}/`).then(setO, setError);
  }, [id]);
  useEffect(() => {
    document.body.classList.add("printing-doc");
    return () => document.body.classList.remove("printing-doc");
  }, []);
  useEffect(() => {
    if (!o) return;
    document.title = `Production order ${o.number || "draft"} (operator copy)`;
    const t = setTimeout(() => window.print(), 500);
    return () => clearTimeout(t);
  }, [o]);
  if (!o)
    return (
      <section className="page">
        <ErrorNote error={error} />
      </section>
    );
  const steps = asLines(o.packing_notes);
  const standard = new Set(asLines(o.cleaning_standard ?? ""));
  const cleaning = asLines(o.cleaning_checklist ?? "");
  const levels = o.pack_levels ?? [];
  const biggest = levels[levels.length - 1];
  const inBiggest = biggest
    ? Number(o.stock_qty) / Number(biggest.stock_qty)
    : 0;
  const blankRows = (n: number, cols: number) =>
    Array.from({ length: n }, (_, k) => (
      <tr key={k}>
        {Array.from({ length: cols }, (_, c) => (
          <td key={c} className="op-blank" />
        ))}
      </tr>
    ));
  return (
    <>
      <style>{`@page { size: A4; margin: 10mm 11mm 12mm; }`}</style>
      <div className="po-print-bar no-print">
        <p>
          The print window opens by itself. To keep a PDF, pick "Save as PDF" as
          the printer.
        </p>
        <button
          type="button"
          className="link"
          onClick={() => closeThisTab(() => history.back())}
        >
          Close
        </button>
        <button type="button" onClick={() => window.print()}>
          Print
        </button>
      </div>
      <div className="op-doc">
        {o.letterhead?.mark && (
          <img className="po-mark-img" src={o.letterhead.mark} alt="" />
        )}
        {o.status === "draft" && <div className="po-mark">DRAFT</div>}
        <div className="op-top">
          <div>
            <h1>PRODUCTION ORDER · Operator Copy</h1>
            <div>
              {o.letterhead?.name} · {o.branch_name}
            </div>
          </div>
          {o.number && (
            <div className="op-code">
              <Barcode className="op-bar" value={o.number} />
              <b>{o.number}</b>
            </div>
          )}
        </div>
        <h3>What To Make</h3>
        <div className="op-grid">
          <div className="op-span2">
            <small>Product</small>
            <span className="op-big">{o.item_name}</span>
            <br />
            {o.item_number} · BOM v{o.bom_version}
          </div>
          <div>
            <small>Quantity</small>
            <span className="op-big">
              {num(o.qty)} {o.unit_name}
            </span>
            <br />
            {o.stock_unit_name !== o.unit_name &&
              `= ${num(o.stock_qty)} ${o.stock_unit_name}`}
            {biggest &&
              inBiggest > 0 &&
              ` · ${num(String(inBiggest))} ${biggest.unit_name}`}
          </div>
          <div>
            <small>Due</small>
            <span className="op-big">{dmy(o.due_date)}</span>
            <br />
            Start {dmy(o.start_date)}
          </div>
          <div>
            <small>Supervisor</small>
            {o.supervisor_name}
          </div>
          <div>
            <small>For</small>
            {[
              o.sales_order_number,
              o.customer_name && `Job work: ${o.customer_name}`,
            ]
              .filter(Boolean)
              .join(" · ") || "Stock"}
          </div>
          <div>
            <small>Materials From</small>
            {o.materials_from_name || o.branch_name}
          </div>
          <div>
            <small>Goods To</small>
            {o.goods_to_name || o.branch_name}
          </div>
        </div>
        <h3>Pack Details (print on pack and carton)</h3>
        <div className="op-grid op-hl">
          <div>
            <small>Batch No</small>
            <span className="op-big">{o.batch_no || "—"}</span>
            <br />
            each day of a long order: a new batch
          </div>
          <div>
            <small>Pkd Date</small>
            <span className="op-big">
              {o.pkd_date ? dmy(o.pkd_date) : "Day of packing"}
            </span>
          </div>
          <div>
            <small>Best Before</small>
            <span className="op-big">
              {o.best_before_value
                ? `${o.best_before_value} ${o.best_before_unit}`
                : "—"}
            </span>
            <br />
            {o.expiry_date
              ? `Exp ${dmy(o.expiry_date)}`
              : "Exp = Pkd + Best Before − 1 day"}
          </div>
          <div>
            <small>MRP / USP</small>
            <span className="op-big">
              {o.mrp ? `₹ ${Number(o.mrp).toFixed(2)}` : "—"}
            </span>
            <br />
            {o.usp &&
              `USP ${o.usp}`}
          </div>
        </div>
        <h3>How To Pack</h3>
        <table className="op-table">
          <thead>
            <tr>
              <th>Level</th>
              <th>Packing</th>
              <th>Contains</th>
              <th className="op-num">Count / Weight Check</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>1</td>
              <td>{o.stock_unit_name}</td>
              <td>
                {o.lines
                  .map(
                    (l) => `${num(l.per_unit)} ${l.unit_name} ${l.item_name}`,
                  )
                  .join(" + ")}
              </td>
              <td />
            </tr>
            {levels.map((v, k) => (
              <tr key={v.unit_name}>
                <td>{k + 2}</td>
                <td>{v.unit_name}</td>
                <td>
                  {num(v.contains_qty)} {v.contains_unit_name}
                </td>
                <td className="op-num">{num(v.contains_qty)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="op-small">
          Materials per 1 {o.unit_name} as the BOM gives them.
        </p>
        {cleaning.length > 0 && (
          <>
            <h3>Pre-Production Cleaning (line clearance before starting)</h3>
            <table className="op-table">
              <thead>
                <tr>
                  <th style={{ width: 18 }}>#</th>
                  <th>Check</th>
                  <th style={{ width: 62 }}>From</th>
                  <th style={{ width: 40 }}>Done</th>
                  <th style={{ width: 70 }}>By</th>
                  <th style={{ width: 50 }}>Time</th>
                </tr>
              </thead>
              <tbody>
                {cleaning.map((s, k) => (
                  <tr key={k}>
                    <td>
                      <b>{k + 1}</b>
                    </td>
                    <td>{s}</td>
                    <td className="op-mut">{standard.has(s) ? "Standard" : "This product"}</td>
                    <td>
                      <span className="op-box" />
                    </td>
                    <td />
                    <td />
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="op-release">
              <div>Line cleared by: ______________ Time: ______</div>
              <div className="op-hl">
                <b>QC release to start:</b> ______________ Time: ______
              </div>
            </div>
            <p className="op-small">Packing starts only after QC release.</p>
          </>
        )}
        {steps.length > 0 && (
          <>
            <h3>Packing Instructions</h3>
            <table className="op-table">
              <thead>
                <tr>
                  <th style={{ width: 18 }}>#</th>
                  <th>Step</th>
                  <th style={{ width: 50 }}>Done</th>
                  <th style={{ width: 70 }}>By</th>
                </tr>
              </thead>
              <tbody>
                {steps.map((s, k) => (
                  <tr key={k}>
                    <td>
                      <b>{k + 1}</b>
                    </td>
                    <td>{s}</td>
                    <td>
                      <span className="op-box" />
                    </td>
                    <td />
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        <h3>Materials To Collect</h3>
        <p className="op-small">
          "Sent To Floor" is what the store has issued to this order so far
          (less anything returned), as on{" "}
          {dmy(new Date().toLocaleDateString("en-CA"))}.
        </p>
        <table className="op-table">
          <thead>
            <tr>
              <th>Material</th>
              <th className="op-num">Per {o.unit_name}</th>
              <th className="op-num">Loss</th>
              <th className="op-num">
                For {num(o.qty)} {o.unit_name}
              </th>
              <th className="op-num">Sent To Floor</th>
              <th className="op-num">Still To Send</th>
              <th>Bin · Batch · Package (pick list, still to send; batches sent)</th>
            </tr>
          </thead>
          <tbody>
            {o.lines.map((l) => (
              <tr key={`${l.item}-${l.item_name}`}>
                <td>{l.item_name}</td>
                <td className="op-num">
                  {num(l.per_unit)} {l.unit_name}
                </td>
                <td className="op-num">{num(l.loss_pct)}%</td>
                <td className="op-num">
                  {num(l.required)} {l.unit_name}
                </td>
                <td className="op-num">
                  <b>
                    {num(l.issued ?? "0")} {l.unit_name}
                  </b>
                </td>
                <td className="op-num">
                  {left(l) > 0 ? `${num(String(left(l)))} ${l.unit_name}` : "—"}
                </td>
                <td>
                  <PicksText picks={l.picks ?? []} />
                  <SentText sent={l.sent_batches ?? []} unit={l.stock_unit_name ?? ""} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <h3>
          Daily Output Log (enter each day in MyERP as a Production Entry)
        </h3>
        <table className="op-table">
          <thead>
            <tr>
              <th>Date</th>
              <th>Batch No</th>
              <th className="op-num">
                {biggest ? biggest.unit_name : "Packages"}
              </th>
              <th className="op-num">Loose</th>
              <th className="op-num">Total {o.stock_unit_name}</th>
              <th>By-Products / Sweepings</th>
              <th>Operator</th>
              <th>Checked By</th>
            </tr>
          </thead>
          <tbody>{blankRows(4, 8)}</tbody>
        </table>
        <h3>Quality Checks</h3>
        <table className="op-table">
          <thead>
            <tr>
              <th>Check</th>
              <th>Start</th>
              <th>Mid</th>
              <th>End</th>
              <th>Remarks</th>
            </tr>
          </thead>
          <tbody>
            {[
              "Weight of 10 packs (average)",
              "Seal / leak test",
              "Print on pack legible (Batch, Pkd, Exp, MRP)",
            ].map((c) => (
              <tr key={c}>
                <td>{c}</td>
                <td className="op-blank" />
                <td />
                <td />
                <td />
              </tr>
            ))}
          </tbody>
        </table>
        <div className="op-sign">
          <div>Issued By (Production Manager)</div>
          <div>Supervisor</div>
          <div>QC</div>
        </div>
        <div className="op-foot">
          {o.number || "Draft"} · Operator Copy · no rates or values printed
        </div>
      </div>
    </>
  );
}
