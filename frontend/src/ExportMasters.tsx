import { useEffect, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";
import { RequestAdditionLink } from "./RequestAddition";
import { Field, Fields } from "./Brand";
import { Hint } from "./Hint";

/** Export fields in the masters (Sidharth, 2026-12-17, mockups/export-docs/1). */

/** A port in the central list (Masters › ImExp › Ports). */
export type Port = { code: string; name: string; country: string; kind: string; kind_label: string };
let ports: Promise<Port[]> | null = null;

/** The central ports list, loaded once (it is short). */
export function usePorts(): Port[] {
  const [list, setList] = useState<Port[]>([]);
  useEffect(() => {
    ports ??= api<Port[]>("v1/ports/");
    ports.then(setList, () => (ports = null));
  }, []);
  return list;
}

export const portLabel = (p: Port) => `${p.code} · ${p.name}, ${p.country}`;

/** Type-to-search picker over the central ports list; only a listed port can be picked. */
export function PortPicker(props: { value: string; onChange: (code: string) => void; ariaLabel?: string }) {
  const list = usePorts();
  const options = list.map((p) => ({ value: p.code, label: portLabel(p) }));
  return <Combobox options={options} value={props.value} empty="None" onChange={props.onChange} ariaLabel={props.ariaLabel} />;
}

/** Incoterms 2020; keep in step with Party.INCOTERMS (core/models.py). */
export const INCOTERMS: { value: string; label: string }[] = [
  ["EXW", "Ex Works"],
  ["FCA", "Free Carrier"],
  ["CPT", "Carriage Paid To"],
  ["CIP", "Carriage And Insurance Paid To"],
  ["DAP", "Delivered At Place"],
  ["DPU", "Delivered At Place Unloaded"],
  ["DDP", "Delivered Duty Paid"],
  ["FAS", "Free Alongside Ship"],
  ["FOB", "Free On Board"],
  ["CFR", "Cost And Freight"],
  ["CIF", "Cost, Insurance And Freight"],
].map(([value, name]) => ({ value, label: `${value} · ${name}` }));

/** How an export buyer pays; keep in step with Party.EXPORT_PAYMENTS. */
export const EXPORT_PAYMENTS = [
  { value: "advance", label: "Full advance" },
  { value: "dp", label: "D/P · documents against payment" },
  { value: "da", label: "D/A · documents against acceptance" },
  { value: "lc", label: "Letter of credit" },
  { value: "open", label: "Open account" },
];
const WITH_DAYS = ["da", "lc", "open"];

/** Papers the buyer asks for besides invoice and packing list; keep in step with Party.EXPORT_DOCUMENTS. */
export const EXPORT_DOCUMENTS: [string, string][] = [
  ["origin", "Certificate Of Origin"],
  ["phyto", "Phytosanitary Certificate"],
  ["health", "Health Certificate"],
  ["insurance", "Insurance Certificate"],
];

/** The Export box's fields on a party. */
export type PartyExport = {
  export_currency?: string | null;
  incoterm?: string;
  incoterm_place?: string;
  advance_percent?: string | null;
  export_payment?: string;
  export_payment_days?: number | null;
  port_of_discharge?: string;
  final_destination?: string;
  bl_consignee?: string;
  bl_originals?: number;
  buyer_bank?: string;
  buyer_bank_swift?: string;
  shipping_marks?: string;
  export_documents?: string[];
  export_declarations?: number[];
};

/** An export declaration as the customer's ticks need it (Masters › ImExp › Export Declarations). */
export type DeclarationName = { id: number; name: string; print_with: string; is_active: boolean };
let declarations: Promise<DeclarationName[]> | null = null;

/** The export declarations, loaded once. */
export function useDeclarations(): DeclarationName[] {
  const [list, setList] = useState<DeclarationName[]>([]);
  useEffect(() => {
    declarations ??= api<{ declarations: DeclarationName[] }>("v1/export-declarations/").then((r) => r.declarations);
    declarations.then(setList, () => (declarations = null));
  }, []);
  return list;
}

const RULE_NOTE: Record<string, string> = {
  always: "printed with every export invoice",
  factory: "printed when factory stuffed",
  licence: "printed when a line is under a licence",
  countries: "printed for its countries",
};

type Currency = { code: string; name: string };

/** "30% advance, balance D/P at sight", as the documents say it. */
export function paymentTerms(p: PartyExport): string {
  if (!p.export_payment) return "";
  if (p.export_payment === "advance") return "100% advance";
  const days = p.export_payment_days ? `${p.export_payment_days} days` : "";
  const rest = {
    dp: "D/P at sight",
    da: `D/A ${days || "… days"}`,
    lc: days ? `LC ${days}` : "LC at sight",
    open: `open account${days ? `, ${days}` : ""}`,
  }[p.export_payment];
  const advance = Number(p.advance_percent ?? 0);
  return advance > 0 ? `${Number(advance)}% advance, balance ${rest}` : rest ?? "";
}

/** An overseas customer's "Export" box: filled once, it fills each order and prints on the
 * export documents. */
/** An address as the Export box shows it: the one ticked "Notify" is the default notify party. */
export type NotifyPlace = { label: string; address: string; city: string; pincode: string; country: string };

export function ExportBox(props: { party: PartyExport; onChange: (change: PartyExport) => void; notify?: NotifyPlace }) {
  const p = props.party;
  const notify = props.notify;
  const set = props.onChange;
  const [currencies, setCurrencies] = useState<Currency[]>([]);
  useEffect(() => {
    api<Currency[]>("v1/currencies/").then(setCurrencies, () => setCurrencies([]));
  }, []);
  const docs = p.export_documents ?? [];
  const ticked = p.export_declarations ?? [];
  const decls = useDeclarations().filter((d) => d.is_active || ticked.includes(d.id));
  return (
    <div className="panel-card">
      <h4>Export</h4>
      <p className="small">Filled once for this buyer: new orders take these, and the export documents print them.</p>
      <Fields inset>
        <Field name="Currency">
          <Combobox
            value={p.export_currency ?? ""}
            empty="None"
            options={currencies.filter((c) => c.code !== "INR").map((c) => ({ value: c.code, label: `${c.code} · ${c.name}` }))}
            onChange={(v) => set({ export_currency: v || null })}
          />
        </Field>
        <Field name="Terms Of Delivery">
          <Combobox value={p.incoterm ?? ""} empty="None" options={INCOTERMS} onChange={(v) => set({ incoterm: v })} />
        </Field>
        <Field name="Place" hint={'Printed after the term: "CIF Hamburg".'}>
          <input value={p.incoterm_place ?? ""} placeholder="Hamburg" maxLength={60} onChange={(e) => set({ incoterm_place: e.target.value })} />
        </Field>
        <Field name="Advance %" short>
          <input
            type="number"
            min={0}
            max={100}
            value={p.advance_percent ?? ""}
            disabled={p.export_payment === "advance"}
            onChange={(e) => set({ advance_percent: e.target.value || null })}
          />
        </Field>
        <Field
          name={Number(p.advance_percent ?? 0) > 0 && p.export_payment !== "advance" ? "Balance Paid By" : "Payment"}
          note={!!paymentTerms(p) && <span className="small">Prints as "{paymentTerms(p)}".</span>}
        >
          <Combobox
            value={p.export_payment ?? ""}
            empty="None"
            options={EXPORT_PAYMENTS}
            onChange={(v) => set({ export_payment: v, ...(v === "advance" ? { advance_percent: "100" } : {}), ...(WITH_DAYS.includes(v) ? {} : { export_payment_days: null }) })}
          />
        </Field>
        {WITH_DAYS.includes(p.export_payment ?? "") ? (
          <Field name="Days" short>
            <input
              type="number"
              min={0}
              value={p.export_payment_days ?? ""}
              onChange={(e) => set({ export_payment_days: e.target.value ? Number(e.target.value) : null })}
            />
          </Field>
        ) : null}
        <Field name="Port Of Discharge" place="left" note={<RequestAdditionLink kind="port" />}>
          <PortPicker value={p.port_of_discharge ?? ""} onChange={(v) => set({ port_of_discharge: v })} />
        </Field>
        <Field name="Final Destination">
          <input value={p.final_destination ?? ""} placeholder="Hamburg, Germany" maxLength={60} onChange={(e) => set({ final_destination: e.target.value })} />
        </Field>
        <Field name="Original Bills Of Lading" short>
          <input type="number" min={1} max={9} value={p.bl_originals ?? 3} onChange={(e) => set({ bl_originals: Number(e.target.value) || 3 })} />
        </Field>
        <Field name="Notify Party" top>
          <span className="lf-read">
            {notify ? (
              <>
                <b>{notify.label}</b>
                <br />
                {notifyLine(notify)}
              </>
            ) : (
              "Same as consignee"
            )}
            <span className="small">From the address ticked "Notify" (Addresses). An export order can pick another.</span>
          </span>
        </Field>
        <Field name="Consignee On Bill Of Lading" hint={'Blank: the buyer. For D/P or LC often "To Order of" the buyer\'s bank.'}>
          <input value={p.bl_consignee ?? ""} placeholder="The buyer" maxLength={150} onChange={(e) => set({ bl_consignee: e.target.value })} />
        </Field>
        <Field name="Buyer's Bank SWIFT" short>
          <input value={p.buyer_bank_swift ?? ""} maxLength={11} onChange={(e) => set({ buyer_bank_swift: e.target.value.toUpperCase() })} />
        </Field>
        <Field name="Buyer's Bank" top hint="Where our bank sends the documents for D/P or D/A.">
          <textarea rows={3} value={p.buyer_bank ?? ""} placeholder="Name and address" onChange={(e) => set({ buyer_bank: e.target.value })} />
        </Field>
        <Field
          name="Shipping Marks"
          span={2}
          top
          hint={'Printed on cartons and documents. {order} becomes the buyer\'s order number, {cartons} the carton numbers.'}
        >
          <textarea
            rows={4}
            value={p.shipping_marks ?? ""}
            placeholder={"HTI / HAMBURG / PO {order}\nC/No {cartons} / MADE IN INDIA"}
            onChange={(e) => set({ shipping_marks: e.target.value })}
          />
        </Field>
      </Fields>
      <div className="row">
        <fieldset className="item-checks">
          <legend>Documents The Buyer Needs</legend>
          {EXPORT_DOCUMENTS.map(([code, label]) => (
            <label key={code} className="check">
              <input
                type="checkbox"
                checked={docs.includes(code)}
                onChange={(e) => set({ export_documents: e.target.checked ? [...docs, code] : docs.filter((d) => d !== code) })}
              />
              {label}
            </label>
          ))}
        </fieldset>
      </div>
      {decls.length > 0 && (
        <fieldset className="item-checks">
          <legend>Declarations This Buyer Needs</legend>
          {decls.map((d) => (
            <label key={d.id} className="check">
              <input
                type="checkbox"
                checked={ticked.includes(d.id)}
                onChange={(e) =>
                  set({ export_declarations: e.target.checked ? [...ticked, d.id] : ticked.filter((x) => x !== d.id) })
                }
              />
              {d.name}
              {RULE_NOTE[d.print_with] && <span className="small"> ({RULE_NOTE[d.print_with]} anyway)</span>}
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}

function notifyLine(a: NotifyPlace) {
  return [a.address.replace(/\s*\n\s*/g, ", "), [a.pincode, a.city].filter(Boolean).join(" "), a.country].filter(Boolean).join(", ");
}

/** The Export box as rows for the side panel. */
export function exportRows(p: PartyExport, decls: DeclarationName[] = [], notify?: NotifyPlace): [string, string][] {
  const term = INCOTERMS.find((t) => t.value === p.incoterm)?.value ?? "";
  const docs = (p.export_documents ?? []).map((d) => EXPORT_DOCUMENTS.find(([c]) => c === d)?.[1] ?? d);
  const rows: [string, string][] = [
    ["Currency", p.export_currency ?? ""],
    ["Terms Of Delivery", [term, p.incoterm_place].filter(Boolean).join(" ")],
    ["Payment", paymentTerms(p)],
    ["Port Of Discharge", p.port_of_discharge ?? ""],
    ["Final Destination", p.final_destination ?? ""],
    ["Notify Party", notify?.label ?? "Same as consignee"],
    ["Consignee On Bill Of Lading", p.bl_consignee || "The buyer"],
    ["Buyer's Bank", [(p.buyer_bank ?? "").split("\n")[0], p.buyer_bank_swift].filter(Boolean).join(" · ")],
    ["Documents Needed", docs.join(", ")],
    [
      "Declarations",
      (p.export_declarations ?? []).map((id) => decls.find((d) => d.id === id)?.name ?? "").filter(Boolean).join(", "),
    ],
  ];
  return rows.filter(([, v]) => v);
}

/** How goods go; keep in step with MODES (selling/order_currency.py). */
export const SHIP_MODES = [
  { value: "sea_fcl", label: "Sea (FCL)" },
  { value: "sea_lcl", label: "Sea (LCL)" },
  { value: "air", label: "Air" },
  { value: "road", label: "Road" },
  { value: "courier", label: "Courier" },
];

/** A sales order's Export Details (Sidharth, 2026-12-17, mockups/export-docs/2): shipment
 * and payment terms for the Proforma Invoice, filled from the customer's Export box. */
export type OrderExport = {
  incoterm?: string;
  incoterm_place?: string;
  port_of_loading?: string;
  port_of_discharge?: string;
  final_destination?: string;
  mode?: string;
  containers?: string;
  shipment_by?: string;
  valid_till?: string;
  advance_percent?: string | null;
  payment?: string;
  payment_days?: number | null;
  freight?: string;
  insurance?: string;
};

/** The order's Export Details as the party's Export box names them, for paymentTerms(). */
const asParty = (d: OrderExport): PartyExport => ({ export_payment: d.payment, export_payment_days: d.payment_days, advance_percent: d.advance_percent });

/** "Export Details" on an overseas customer's order sold in their currency. */
export function OrderExportBox(props: {
  currency: string;
  rate: string;
  onRate: (rate: string) => void;
  details: OrderExport;
  onChange: (change: OrderExport) => void;
}) {
  const d = props.details;
  const set = props.onChange;
  const terms = paymentTerms(asParty(d));
  return (
    <>
      <div className="row">
        <label>
          Currency
          <input value={props.currency} disabled />
          <Hint>The customer's currency (Export box). Rates on the lines are typed in it.</Hint>
        </label>
        <label>
          Booking Rate ₹ <span className="req-star">*</span>
          <input className="num" inputMode="decimal" value={props.rate} placeholder="88.25" onChange={(e) => props.onRate(e.target.value)} />
          <span className="small">Rupees for one {props.currency}, as expected now. Reports value the order at it; the invoice uses the customs rate.</span>
        </label>
        <label>
          Valid Till
          <input type="date" value={d.valid_till ?? ""} onChange={(e) => set({ valid_till: e.target.value })} />
        </label>
      </div>
      <div className="row">
        <label>
          Terms Of Delivery
          <Combobox value={d.incoterm ?? ""} empty="None" options={INCOTERMS} onChange={(v) => set({ incoterm: v })} />
        </label>
        <label>
          Place
          <input value={d.incoterm_place ?? ""} placeholder="Hamburg" maxLength={60} onChange={(e) => set({ incoterm_place: e.target.value })} />
        </label>
        <label>
          Advance %
          <input
            type="number"
            min={0}
            max={100}
            value={d.advance_percent ?? ""}
            disabled={d.payment === "advance"}
            onChange={(e) => set({ advance_percent: e.target.value || null })}
          />
        </label>
        <label>
          {Number(d.advance_percent ?? 0) > 0 && d.payment !== "advance" ? "Balance Paid By" : "Payment"}
          <Combobox
            value={d.payment ?? ""}
            empty="None"
            options={EXPORT_PAYMENTS}
            onChange={(v) => set({ payment: v, ...(v === "advance" ? { advance_percent: "100" } : {}), ...(WITH_DAYS.includes(v) ? {} : { payment_days: null }) })}
          />
          {!!terms && <span className="small">Prints as "{terms}".</span>}
        </label>
        {WITH_DAYS.includes(d.payment ?? "") && (
          <label>
            Days
            <input type="number" min={0} value={d.payment_days ?? ""} onChange={(e) => set({ payment_days: e.target.value ? Number(e.target.value) : null })} />
          </label>
        )}
      </div>
      <div className="row">
        <label>
          Port Of Loading
          <PortPicker value={d.port_of_loading ?? ""} onChange={(v) => set({ port_of_loading: v })} />
        </label>
        <label>
          Port Of Discharge
          <PortPicker value={d.port_of_discharge ?? ""} onChange={(v) => set({ port_of_discharge: v })} />
          <RequestAdditionLink kind="port" />
        </label>
        <label>
          Final Destination
          <input value={d.final_destination ?? ""} placeholder="Hamburg, Germany" maxLength={60} onChange={(e) => set({ final_destination: e.target.value })} />
        </label>
      </div>
      <div className="row">
        <label>
          Shipment By
          <input type="date" value={d.shipment_by ?? ""} onChange={(e) => set({ shipment_by: e.target.value })} />
          <Hint>Blank: the delivery date.</Hint>
        </label>
        <label>
          Mode
          <Combobox value={d.mode ?? ""} empty="None" options={SHIP_MODES} onChange={(v) => set({ mode: v })} />
        </label>
        <label>
          Containers
          <input value={d.containers ?? ""} placeholder="1 × 40' HC" maxLength={60} onChange={(e) => set({ containers: e.target.value })} />
        </label>
      </div>
      <div className="row">
        <label>
          Freight (est.) {props.currency}
          <input className="num" inputMode="decimal" value={d.freight ?? ""} onChange={(e) => set({ freight: e.target.value })} />
          <Hint>Part of the price on CIF or CFR; printed "of which".</Hint>
        </label>
        <label>
          Insurance (est.) {props.currency}
          <input className="num" inputMode="decimal" value={d.insurance ?? ""} onChange={(e) => set({ insurance: e.target.value })} />
        </label>
      </div>
    </>
  );
}

/** The order's Export Details as rows, for the order's view. */
export function orderExportRows(currency: string, rate: string | null, d: OrderExport): [string, string][] {
  const port = (code?: string) => code ?? "";
  const rows: [string, string][] = [
    ["Currency", currency],
    ["Booking Rate", rate ? `₹${rate} a ${currency}` : ""],
    ["Terms Of Delivery", [d.incoterm, d.incoterm_place].filter(Boolean).join(" ")],
    ["Payment Terms", paymentTerms(asParty(d))],
    ["Port Of Loading", port(d.port_of_loading)],
    ["Port Of Discharge", port(d.port_of_discharge)],
    ["Final Destination", d.final_destination ?? ""],
    ["Shipment By", [d.shipment_by, SHIP_MODES.find((m) => m.value === d.mode)?.label, d.containers].filter(Boolean).join(" · ")],
    ["Valid Till", d.valid_till ?? ""],
    ["Freight (est.)", d.freight ? `${currency} ${d.freight}` : ""],
    ["Insurance (est.)", d.insurance ? `${currency} ${d.insurance}` : ""],
  ];
  return rows.filter(([, v]) => v);
}
