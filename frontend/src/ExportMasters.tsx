import { useEffect, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";
import { RequestAdditionLink } from "./RequestAddition";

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
  notify_party?: string;
  bl_consignee?: string;
  bl_originals?: number;
  buyer_bank?: string;
  buyer_bank_swift?: string;
  shipping_marks?: string;
  export_documents?: string[];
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
export function ExportBox(props: { party: PartyExport; onChange: (change: PartyExport) => void }) {
  const p = props.party;
  const set = props.onChange;
  const [currencies, setCurrencies] = useState<Currency[]>([]);
  useEffect(() => {
    api<Currency[]>("v1/currencies/").then(setCurrencies, () => setCurrencies([]));
  }, []);
  const docs = p.export_documents ?? [];
  return (
    <div className="panel-card">
      <h4>Export</h4>
      <p className="small">Filled once for this buyer: new orders take these, and the export documents print them.</p>
      <div className="row">
        <label>
          Currency
          <Combobox
            value={p.export_currency ?? ""}
            empty="None"
            options={currencies.filter((c) => c.code !== "INR").map((c) => ({ value: c.code, label: `${c.code} · ${c.name}` }))}
            onChange={(v) => set({ export_currency: v || null })}
          />
        </label>
        <label>
          Terms Of Delivery
          <Combobox value={p.incoterm ?? ""} empty="None" options={INCOTERMS} onChange={(v) => set({ incoterm: v })} />
        </label>
        <label>
          Place
          <input value={p.incoterm_place ?? ""} placeholder="Hamburg" maxLength={60} onChange={(e) => set({ incoterm_place: e.target.value })} />
          <span className="small">Printed after the term: "CIF Hamburg".</span>
        </label>
      </div>
      <div className="row">
        <label>
          Advance %
          <input
            type="number"
            min={0}
            max={100}
            value={p.advance_percent ?? ""}
            disabled={p.export_payment === "advance"}
            onChange={(e) => set({ advance_percent: e.target.value || null })}
          />
        </label>
        <label>
          {Number(p.advance_percent ?? 0) > 0 && p.export_payment !== "advance" ? "Balance Paid By" : "Payment"}
          <Combobox
            value={p.export_payment ?? ""}
            empty="None"
            options={EXPORT_PAYMENTS}
            onChange={(v) => set({ export_payment: v, ...(v === "advance" ? { advance_percent: "100" } : {}), ...(WITH_DAYS.includes(v) ? {} : { export_payment_days: null }) })}
          />
          {!!paymentTerms(p) && <span className="small">Prints as "{paymentTerms(p)}".</span>}
        </label>
        {WITH_DAYS.includes(p.export_payment ?? "") && (
          <label>
            Days
            <input
              type="number"
              min={0}
              value={p.export_payment_days ?? ""}
              onChange={(e) => set({ export_payment_days: e.target.value ? Number(e.target.value) : null })}
            />
          </label>
        )}
      </div>
      <div className="row">
        <label>
          Port Of Discharge
          <PortPicker value={p.port_of_discharge ?? ""} onChange={(v) => set({ port_of_discharge: v })} />
          <RequestAdditionLink kind="port" />
        </label>
        <label>
          Final Destination
          <input value={p.final_destination ?? ""} placeholder="Hamburg, Germany" maxLength={60} onChange={(e) => set({ final_destination: e.target.value })} />
        </label>
      </div>
      <div className="row">
        <label>
          Notify Party
          <textarea rows={3} value={p.notify_party ?? ""} placeholder="Name and address" onChange={(e) => set({ notify_party: e.target.value })} />
        </label>
        <label>
          Consignee On Bill Of Lading
          <input value={p.bl_consignee ?? ""} placeholder="The buyer" maxLength={150} onChange={(e) => set({ bl_consignee: e.target.value })} />
          <span className="small">Blank: the buyer. For D/P or LC often "To Order of" the buyer's bank.</span>
        </label>
        <label>
          Original Bills Of Lading
          <input type="number" min={1} max={9} value={p.bl_originals ?? 3} onChange={(e) => set({ bl_originals: Number(e.target.value) || 3 })} />
        </label>
      </div>
      <div className="row">
        <label>
          Buyer's Bank
          <textarea rows={3} value={p.buyer_bank ?? ""} placeholder="Name and address" onChange={(e) => set({ buyer_bank: e.target.value })} />
          <span className="small">Where our bank sends the documents for D/P or D/A.</span>
        </label>
        <label>
          Buyer's Bank SWIFT
          <input value={p.buyer_bank_swift ?? ""} maxLength={11} onChange={(e) => set({ buyer_bank_swift: e.target.value.toUpperCase() })} />
        </label>
      </div>
      <div className="row">
        <label>
          Shipping Marks
          <textarea
            rows={4}
            value={p.shipping_marks ?? ""}
            placeholder={"HTI / HAMBURG / PO {order}\nC/No {cartons} / MADE IN INDIA"}
            onChange={(e) => set({ shipping_marks: e.target.value })}
          />
          <span className="small">Printed on cartons and documents. {"{order}"} becomes the buyer's order number, {"{cartons}"} the carton numbers.</span>
        </label>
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
    </div>
  );
}

/** The Export box as rows for the side panel. */
export function exportRows(p: PartyExport): [string, string][] {
  const term = INCOTERMS.find((t) => t.value === p.incoterm)?.value ?? "";
  const docs = (p.export_documents ?? []).map((d) => EXPORT_DOCUMENTS.find(([c]) => c === d)?.[1] ?? d);
  const rows: [string, string][] = [
    ["Currency", p.export_currency ?? ""],
    ["Terms Of Delivery", [term, p.incoterm_place].filter(Boolean).join(" ")],
    ["Payment", paymentTerms(p)],
    ["Port Of Discharge", p.port_of_discharge ?? ""],
    ["Final Destination", p.final_destination ?? ""],
    ["Notify Party", (p.notify_party ?? "").split("\n")[0]],
    ["Consignee On Bill Of Lading", p.bl_consignee || "The buyer"],
    ["Buyer's Bank", [(p.buyer_bank ?? "").split("\n")[0], p.buyer_bank_swift].filter(Boolean).join(" · ")],
    ["Documents Needed", docs.join(", ")],
  ];
  return rows.filter(([, v]) => v);
}
