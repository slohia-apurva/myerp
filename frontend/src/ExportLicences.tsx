import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";
import { money } from "./Companies";
import { Section } from "./Brand";
import { Fold } from "./Master";

/** Export sales orders under advance and EPCG licences (Sidharth, 2026-12-09, preview
 * mockups/so-export-licence/2). An overseas customer's line is split over advance
 * licences by quantity: the licence whose export obligation ends first takes what it
 * still has left, the next the rest, and what no licence has room for is a plain
 * export. Each line also picks the EPCG licence its export counts for. */

/** One export line (Export S.No) of an open advance licence. */
export type ExportPick = {
  id: number;
  licence: number;
  number: string;
  serial: number;
  description: string;
  label: string;
  items: number[];
  export_valid_till: string;
  unit: number;
  unit_name: string;
  left_qty: string;
};
/** An open EPCG licence and the HSNs on its "Products That Count". */
export type EpcgPick = {
  id: number;
  number: string;
  label: string;
  hsns: string[];
  obligation_till: string;
};
export type Part = { key: number; export_line: string; qty: string };
type Fill = {
  parts: { export_line: number; qty: string }[];
  epcg: number | null;
};
export type AdvanceRow = {
  licence: number;
  number: string;
  serial: number;
  description: string;
  export_valid_till: string;
  unit_name: string;
  obligation_qty: string;
  obligation_fc: string;
  currency: string;
  exported_qty: string;
  other_qty: string;
  this_qty: string;
  after_qty: string;
  over: boolean;
  done_share: string;
};
export type EpcgRow = {
  licence: number;
  number: string;
  machine: string;
  block_till: string;
  obligation: string;
  counted: string;
  other: string;
  this: string;
  after: string;
  done_share: string;
};
export type ExportSummary = { advance: AdvanceRow[]; epcg: EpcgRow[] };
/** What a saved line carries. */
export type LineLicences = {
  licence_parts?: {
    export_line: number;
    licence: number;
    number: string;
    serial: number;
    description: string;
    qty: string;
  }[];
  epcg_licence?: number | null;
  epcg_number?: string;
};

let partKey = 1;
export const newPart = (export_line = "", qty = ""): Part => ({
  key: partKey++,
  export_line,
  qty,
});
export const partsOf = (l: LineLicences): Part[] =>
  (l.licence_parts ?? []).map((p) => newPart(String(p.export_line), p.qty));

type FormLine = {
  key: number;
  item: string;
  unit: string;
  qty: string;
  rate: string;
  parts: Part[];
  epcg: string;
  licenceTyped: boolean;
};

/** The pickers' lists, each line's own split, and the boxes for the form as it stands,
 * asked of the server a moment after the lines change. Lines the person has not touched
 * take the split worked out for them. */
export function useExportLicences<L extends FormLine>(props: {
  companyId: number;
  active: boolean;
  orderDate: string;
  orderId: number | null;
  lines: L[];
  setLines: (fn: (ls: L[]) => L[]) => void;
}) {
  const { companyId, active, orderDate, orderId, lines, setLines } = props;
  const [advance, setAdvance] = useState<ExportPick[]>([]);
  const [epcg, setEpcg] = useState<EpcgPick[]>([]);
  const [summary, setSummary] = useState<ExportSummary>({
    advance: [],
    epcg: [],
  });
  const filled = lines.filter((l) => l.item && l.unit);
  const body = {
    order_date: orderDate,
    order: orderId,
    lines: filled.map((l) => ({
      item: Number(l.item),
      unit: Number(l.unit),
      qty: l.qty || "0",
      rate: l.rate || "0",
      licence_parts: l.parts
        .filter((p) => p.export_line && Number(p.qty) > 0)
        .map((p) => ({ export_line: Number(p.export_line), qty: p.qty })),
      epcg_licence: l.epcg ? Number(l.epcg) : null,
    })),
  };
  const sent = JSON.stringify(body);
  const keys = useRef<number[]>([]);
  keys.current = filled.map((l) => l.key);
  useEffect(() => {
    if (!active) {
      setSummary({ advance: [], epcg: [] });
      return;
    }
    const wanted = [...keys.current];
    const t = setTimeout(() => {
      api<{
        advance: ExportPick[];
        epcg: EpcgPick[];
        fills: Fill[];
        summary: ExportSummary;
      }>(
        `v1/companies/${companyId}/sales-orders/export-licences/`,
        JSON.parse(sent),
        "POST",
      ).then(
        (r) => {
          setAdvance(r.advance);
          setEpcg(r.epcg);
          setSummary(r.summary);
          setLines((ls) =>
            ls.map((l) => {
              const n = wanted.indexOf(l.key);
              if (n < 0 || l.licenceTyped) return l;
              const f = r.fills[n];
              const parts = f.parts.map((p) => ({
                export_line: String(p.export_line),
                qty: p.qty,
              }));
              const same =
                parts.length === l.parts.length &&
                parts.every(
                  (p, k) =>
                    p.export_line === l.parts[k].export_line &&
                    p.qty === l.parts[k].qty,
                ) &&
                String(f.epcg ?? "") === l.epcg;
              return same
                ? l
                : {
                    ...l,
                    parts: parts.map((p) => newPart(p.export_line, p.qty)),
                    epcg: String(f.epcg ?? ""),
                  };
            }),
          );
        },
        () => undefined,
      );
    }, 400);
    return () => clearTimeout(t);
  }, [companyId, active, sent, setLines]);
  return { advance, epcg, summary };
}

const qtyText = (v: string | number) =>
  Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const day = (d: string) => d.split("-").reverse().join("-");

/** Under an export line's item: its advance licence parts, "+ Add Licence", and its EPCG licence. */
export function ExportLicencePicker(props: {
  n: number;
  itemId: string;
  hsn: string;
  qty: string;
  unitName: string;
  parts: Part[];
  epcg: string;
  advance: ExportPick[];
  epcgs: EpcgPick[];
  onChange: (parts: Part[], epcg: string) => void;
}) {
  const { n, parts, advance } = props;
  const fits = advance.filter((p) => p.items.includes(Number(props.itemId)));
  const optionsFor = (current: string) =>
    [
      ...fits,
      ...advance.filter((p) => String(p.id) === current && !fits.includes(p)),
    ].map((p) => ({
      value: String(p.id),
      label: `${p.number} · ${p.serial}`,
      hint: `${p.description} · exports till ${day(p.export_valid_till)} · ${qtyText(p.left_qty)} ${p.unit_name} left`,
    }));
  const epcgFits = props.epcgs.filter(
    (e) => !!props.hsn && e.hsns.includes(props.hsn),
  );
  const epcgOptions = [
    ...epcgFits,
    ...props.epcgs.filter(
      (e) => String(e.id) === props.epcg && !epcgFits.includes(e),
    ),
  ].map((e) => ({
    value: String(e.id),
    label: e.number,
    hint: e.label.slice(e.number.length + 3),
  }));
  const set = (key: number, patch: Partial<Part>) =>
    props.onChange(
      parts.map((p) => (p.key === key ? { ...p, ...patch } : p)),
      props.epcg,
    );
  const under = parts.reduce(
    (t, p) => t + (p.export_line ? Number(p.qty) || 0 : 0),
    0,
  );
  const rest = (Number(props.qty) || 0) - under;
  return (
    <div className="export-licences">
      <span className="small-head">Advance Licence · Export S.No</span>
      {parts.map((p, k) => (
        <div className="export-part" key={p.key}>
          <Combobox
            value={p.export_line}
            onChange={(v) => set(p.key, { export_line: v })}
            empty="None (plain export)"
            ariaLabel={`Advance Licence ${n}.${k + 1}`}
            options={optionsFor(p.export_line)}
          />
          <input
            className="num"
            inputMode="decimal"
            aria-label={`Licence Qty ${n}.${k + 1}`}
            value={p.qty}
            onChange={(e) => set(p.key, { qty: e.target.value })}
          />
          <button
            type="button"
            className="link danger"
            aria-label={`Remove licence ${n}.${k + 1}`}
            onClick={() =>
              props.onChange(
                parts.filter((x) => x.key !== p.key),
                props.epcg,
              )
            }
          >
            ✕
          </button>
        </div>
      ))}
      <span className="small">
        {fits.length > 0 && (
          <button
            type="button"
            className="link"
            onClick={() =>
              props.onChange(
                [...parts, newPart("", rest > 0 ? String(rest) : "")],
                props.epcg,
              )
            }
          >
            + Add Licence
          </button>
        )}
        {fits.length === 0 &&
          !parts.length &&
          "Not an export product on any open advance licence"}
        {rest < 0 ? (
          <span className="error">
            {" "}
            · the licences take more than the line's {qtyText(props.qty || 0)}
          </span>
        ) : rest > 0 && (parts.length > 0 || fits.length > 0) ? (
          ` · ${qtyText(rest)} ${props.unitName} plain export`
        ) : parts.length ? (
          ` · adds up to ${qtyText(props.qty || 0)} ${props.unitName} ✓`
        ) : (
          ""
        )}
      </span>
      <span className="small-head">EPCG Licence</span>
      <Combobox
        value={props.epcg}
        onChange={(v) => props.onChange(parts, v)}
        empty="None"
        ariaLabel={`EPCG Licence ${n}`}
        options={epcgOptions}
      />
      {epcgFits.length === 0 && (
        <span className="small">
          {props.hsn
            ? `HSN ${props.hsn} is not on an open EPCG licence`
            : "The item has no HSN"}
        </span>
      )}
    </div>
  );
}

/** A saved line's licences, under its item. */
export function LineLicenceNote({
  line,
  unitName,
}: {
  line: LineLicences;
  unitName: string;
}) {
  const parts = line.licence_parts ?? [];
  if (!parts.length && !line.epcg_number) return null;
  return (
    <div className="small">
      {parts.length > 0 && (
        <>
          Advance Licence:{" "}
          {parts
            .map(
              (p) =>
                `${p.number} · ${p.serial} (${qtyText(p.qty)} ${unitName})`,
            )
            .join(", ")}
        </>
      )}
      {parts.length > 0 && line.epcg_number && " · "}
      {line.epcg_number && <>EPCG: {line.epcg_number}</>}
    </div>
  );
}

const licenceHref = (page: string, id: number) =>
  `#/companies/${window.location.hash.split("/")[2]}/${page}?form=${id}`;

/** "Advance Licences On This Order" and "EPCG Licences On This Order". */
export function ExportLicenceBoxes({ summary }: { summary: ExportSummary }) {
  return (
    <>
      {summary.advance.length > 0 && (
        <Fold
          title="Advance Licences On This Order"
          open
          summary={[...new Set(summary.advance.map((r) => r.number))].join(
            ", ",
          )}
        >
          <div className="table-scroll">
            <table className="grid">
              <thead>
                <tr>
                  <th>Licence</th>
                  <th>Export S.No · Product</th>
                  <th>Exports Till</th>
                  <th className="num">Obligation</th>
                  <th className="num">Exported</th>
                  <th className="num">On Other Orders</th>
                  <th className="num">This Order</th>
                  <th className="num">Still To Export After</th>
                </tr>
              </thead>
              <tbody>
                {summary.advance.map((r) => (
                  <tr key={`${r.licence}-${r.serial}`}>
                    <td>
                      <a href={licenceHref("advance-licences", r.licence)}>
                        {r.number}
                      </a>
                    </td>
                    <td>
                      {r.serial} · {r.description}
                    </td>
                    <td>{day(r.export_valid_till)}</td>
                    <td className="num">
                      {qtyText(r.obligation_qty)} {r.unit_name}
                      <div className="small">
                        FOB {r.currency} {money(r.obligation_fc)}
                      </div>
                    </td>
                    <td className="num">
                      {qtyText(r.exported_qty)} {r.unit_name}
                    </td>
                    <td className="num">
                      {qtyText(r.other_qty)} {r.unit_name}
                    </td>
                    <td className="num">
                      {qtyText(r.this_qty)} {r.unit_name}
                    </td>
                    <td className="num">
                      {r.over ? (
                        <span className="error">over the obligation</span>
                      ) : Number(r.after_qty) <= 0 ? (
                        <span className="pill">met</span>
                      ) : (
                        `${qtyText(r.after_qty)} ${r.unit_name}`
                      )}
                      <div className="progress slim">
                        <i
                          style={{
                            width: `${Math.round(Number(r.done_share) * 100)}%`,
                          }}
                        />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small">
            "Exported": submitted export invoices under that licence. "On Other
            Orders": submitted export orders under it. The FOB actually earned
            comes from the export invoice and shipping bill.
          </p>
        </Fold>
      )}
      {summary.epcg.length > 0 && (
        <Fold
          title="EPCG Licences On This Order"
          open
          summary={summary.epcg.map((r) => r.number).join(", ")}
        >
          <div className="table-scroll">
            <table className="grid">
              <thead>
                <tr>
                  <th>Licence</th>
                  <th>Machine</th>
                  <th>Block 1 Till</th>
                  <th className="num">Obligation (FOB ₹)</th>
                  <th className="num">Counted So Far</th>
                  <th className="num">On Other Orders</th>
                  <th className="num">This Order</th>
                  <th className="num">Still To Export After</th>
                </tr>
              </thead>
              <tbody>
                {summary.epcg.map((r) => (
                  <tr key={r.licence}>
                    <td>
                      <a href={licenceHref("epcg-licences", r.licence)}>
                        {r.number}
                      </a>
                    </td>
                    <td>{r.machine}</td>
                    <td>{day(r.block_till)}</td>
                    <td className="num">{money(r.obligation)}</td>
                    <td className="num">{money(r.counted)}</td>
                    <td className="num">{money(r.other)}</td>
                    <td className="num">{money(r.this)}</td>
                    <td className="num">
                      {money(r.after)}
                      <div className="progress slim">
                        <i
                          style={{
                            width: `${Math.round(Number(r.done_share) * 100)}%`,
                          }}
                        />
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small">
            "This Order" is the order value of the lines picked for it; what
            really counts is the FOB on the shipping bill of the export invoice.
          </p>
        </Fold>
      )}
    </>
  );
}

/** A submitted export sales order line under a licence, on the licence page. */
export type ExportOrderRow = {
  order: number;
  number: string;
  order_date: string;
  customer_name: string;
  serial?: number;
  item_name: string;
  hsn?: string;
  qty: string;
  unit_name: string;
  pending_qty?: string;
  pending_unit?: string;
  value?: string;
};

/** "Export Orders Under This Licence" on the advance and EPCG licence pages. */
export function ExportOrdersBox({
  companyId,
  rows,
  epcg,
}: {
  companyId: number;
  rows: ExportOrderRow[];
  epcg?: boolean;
}) {
  const held = new Map<string, number>();
  for (const r of rows)
    if (!epcg)
      held.set(
        `${r.serial} ${r.pending_unit}`,
        (held.get(`${r.serial} ${r.pending_unit}`) ?? 0) +
          Number(r.pending_qty),
      );
  return (
    <Section title="Export Orders Under This Licence">
      {rows.length === 0 ? (
        <p className="small">
          None yet. A submitted sales order for an overseas customer shows here
          when its line is put under this licence (
          {epcg ? '"EPCG Licence"' : '"Advance Licence · Export S.No"'} under
          the item).
        </p>
      ) : (
        <>
          {!epcg && (
            <p className="small">
              On order:{" "}
              {[...held.entries()]
                .map(
                  ([k, v]) =>
                    `S.No ${k.split(" ")[0]}: ${qtyText(v)} ${k.split(" ").slice(1).join(" ")}`,
                )
                .join(" · ")}
            </p>
          )}
          <table className="grid">
            <thead>
              <tr>
                <th>Sales Order</th>
                <th>Date</th>
                <th>Customer</th>
                {!epcg && <th>Export S.No</th>}
                <th>Item</th>
                <th className="num">Qty</th>
                <th className="num">
                  {epcg ? "Order Value ₹" : "Still On Order"}
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td>
                    <a
                      href={`#/companies/${companyId}/sales-orders?view=${r.order}`}
                    >
                      {r.number}
                    </a>
                  </td>
                  <td>{day(r.order_date)}</td>
                  <td>{r.customer_name}</td>
                  {!epcg && <td>{r.serial}</td>}
                  <td>
                    {r.item_name}
                    {r.hsn && <div className="small">HSN {r.hsn}</div>}
                  </td>
                  <td className="num">
                    {qtyText(r.qty)} {r.unit_name}
                  </td>
                  <td className="num">
                    {epcg
                      ? money(r.value ?? 0)
                      : `${qtyText(r.pending_qty ?? 0)} ${r.pending_unit}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Section>
  );
}

/** An invoice's "Exports Counted On Licences" row (selling/export_licences.invoice_rows). */
export type ExportCountedRow = {
  kind: "advance" | "epcg";
  licence: number;
  number: string;
  what: string;
  qty: string | null;
  unit_name: string;
  fob_fc: string | null;
  fob_inr: string | null;
  counted: boolean;
};

/** "Exports Counted On Licences" on an overseas customer's Sales Invoice
 * (preview mockups/so-export-licence/6): what the invoice exports under each
 * licence; it counts there once the shipping bill is typed. */
export function ExportCountedBox({
  rows,
  currency,
  shippingBill,
}: {
  rows: ExportCountedRow[];
  currency: string;
  shippingBill: string;
}) {
  if (!rows.length) return null;
  const counted = rows.some((r) => r.counted);
  return (
    <Fold
      title="Exports Counted On Licences"
      open
      summary={counted ? `Counted · shipping bill ${shippingBill}` : "Shipping bill awaited"}
    >
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Licence</th>
              <th>Export S.No / Product</th>
              <th className="num">Qty</th>
              <th className="num">FOB {currency || "FC"}</th>
              <th className="num">FOB ₹</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={`${r.kind}-${r.licence}-${r.what}`}>
                <td>
                  <a href={licenceHref(r.kind === "epcg" ? "epcg-licences" : "advance-licences", r.licence)}>{r.number}</a>{" "}
                  <span className="tag">{r.kind === "epcg" ? "EPCG" : "Advance"}</span>
                </td>
                <td>{r.what}</td>
                <td className="num">{r.qty == null ? "–" : `${qtyText(r.qty)} ${r.unit_name}`}</td>
                <td className="num">{r.fob_fc == null ? "–" : money(r.fob_fc)}</td>
                <td className="num">{r.fob_inr == null ? "–" : money(r.fob_inr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small">
        {counted
          ? "Counted on these licences as exported. Cancelling the invoice takes them off again."
          : 'Not counted yet: on Submit and once the "Shipping Bill No" is typed in "Export Details", these count on the licences as exported. Until then the licence pages show them as still on order.'}
      </p>
    </Fold>
  );
}

/** An exported invoice line on a licence page (selling/export_licences.exports_under_*). */
export type ExportInvoiceRow = {
  invoice: number;
  number: string;
  invoice_date: string;
  shipping_bill: string;
  customer_name: string;
  serial?: number;
  item_name: string;
  hsn?: string;
  qty: string;
  unit_name: string;
  currency?: string;
  fob_fc: string;
  fob_inr: string;
};

/** "Exports Under This Licence" (advance) / "Exports Against This Licence" (EPCG):
 * each submitted export invoice line with its shipping bill. */
export function ExportInvoicesBox({
  companyId,
  rows,
  epcg,
  currency,
}: {
  companyId: number;
  rows: ExportInvoiceRow[];
  epcg?: boolean;
  currency?: string;
}) {
  const fcTotal = rows.reduce((s, r) => s + Number(r.fob_fc), 0);
  const inrTotal = rows.reduce((s, r) => s + Number(r.fob_inr), 0);
  return (
    <Section title={epcg ? "Exports Against This Licence" : "Exports Under This Licence"}>
      {rows.length === 0 ? (
        <p className="small">
          None yet. A submitted export sales invoice shows here once its "Shipping Bill No" is typed, for lines whose sales order put
          them under this licence.
        </p>
      ) : (
        <div className="table-scroll">
          <table className="grid">
            <thead>
              <tr>
                <th>Sales Invoice</th>
                <th>Shipping Bill</th>
                <th>Customer</th>
                {!epcg && <th>Export S.No</th>}
                <th>Item</th>
                <th className="num">Qty</th>
                <th className="num">FOB {epcg ? "" : currency ?? ""}</th>
                <th className="num">FOB ₹</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td>
                    <a href={`#/companies/${companyId}/sales-invoices?view=${r.invoice}`}>{r.number}</a>
                    <div className="small">{day(r.invoice_date)}</div>
                  </td>
                  <td>{r.shipping_bill}</td>
                  <td>{r.customer_name}</td>
                  {!epcg && <td>{r.serial}</td>}
                  <td>
                    {r.item_name}
                    {r.hsn && <div className="small">HSN {r.hsn}</div>}
                  </td>
                  <td className="num">
                    {qtyText(r.qty)} {r.unit_name}
                  </td>
                  <td className="num">
                    {epcg && r.currency ? `${r.currency} ` : ""}
                    {money(r.fob_fc)}
                  </td>
                  <td className="num">{money(r.fob_inr)}</td>
                </tr>
              ))}
              <tr className="total">
                <td colSpan={epcg ? 5 : 6}>Total</td>
                <td className="num">{epcg ? "" : money(fcTotal)}</td>
                <td className="num">{money(inrTotal)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </Section>
  );
}
