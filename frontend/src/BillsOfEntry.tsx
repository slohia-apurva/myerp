import { ItemLink } from "./ItemLink";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, creatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList } from "./EntryList";
import { useItemSearch } from "./ItemSearch";
import { Pager } from "./Pager";
import { LedgerPosting } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { CostFollowed, StockEntries } from "./StockEntries";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Purchase › Bill of Entry (Sidharth, 2026-12-04, previews mockups/bill-of-entry/1-2): the customs
 * bill of entry of an import goods receipt. Its duties (BCD, SWS, other) go onto the cost of the batches still
 * in stock (the rest to "Purchase Price Difference"); import IGST is input credit; "Customs Duty Payable" (we
 * paid the challan) or the CHA's ledger is credited. Served by buying/bills_of_entry.py.
 * Bonded warehouse (Sidharth, 2026-12-04, mockups/bonded-warehouse/1-3): an Into-Bond bill (no duty, posts
 * nothing) for goods received into "In Customs Bond", then Ex-Bond bills made from it that clear part of the
 * goods into a bin, each with its share of the assessable value and its own duty.
 * Imported fixed asset (Sidharth, 2026-12-07, mockups/fixed-assets/2): no goods receipt; the bill of entry is
 * made from the import bill (?bill=ID) and its duty goes to the asset's Asset Group ledger. */

type Line = {
  receipt_line: number | null;
  /** A fixed asset line of an import bill (no goods receipt), and the duty debited to the asset. */
  bill_line?: number | null;
  asset_cost?: string;
  /** Ex-bond: the into-bond line, what it still has in bond, and the bin the goods go to. */
  source?: number;
  in_bond?: string;
  cleared?: string;
  source_qty?: string;
  source_assessable?: string;
  move_to?: number | null;
  move_to_name?: string;
  moved_value?: string;
  batches?: string;
  receipt_number: string;
  item_name: string;
  item_number?: string;
  hsn: string;
  unit_name: string;
  to_clear: string;
  qty: string;
  fc_value: string;
  fc_rate?: string;
  /** A new bill's line: the order's unit price, shown under "Unit Price". */
  order_rate?: string;
  assessable?: string;
  bcd_rate: string;
  bcd?: string;
  sws?: string;
  other_duty: string;
  igst_rate: string;
  igst?: string;
  stock_difference?: string;
  price_difference?: string;
  item?: number;
  /** The advance licence import line it is debited to: no duty paid (preview 9). */
  licence_line?: number | null;
  licence_label?: string;
  /** A fixed asset line's EPCG licence S.No: no duty paid (epcg preview 5). */
  epcg_line?: number | null;
  epcg_label?: string;
};
/** Under an advance or EPCG licence: no duty is paid on the line. */
const exempt = (l: { licence_line?: number | null; epcg_line?: number | null }) => !!(l.licence_line || l.epcg_line);
/** What the bill takes from each advance licence item it uses (preview 9). */
type LicenceUse = {
  licence: number;
  number: string;
  import_valid_till: string;
  serial: number;
  description: string;
  currency: string;
  unit_name: string;
  before_qty: string;
  before_fc: string;
  this_qty: string;
  this_fc: string;
  after_qty: string;
  after_fc: string;
  duty_saved: string;
};
type EpcgPick = { id: number; label: string; hint: string; port_code: string };
type LicencePick = { id: number; number: string; serial: number; description: string; label: string; items: number[]; currency: string; import_valid_till: string };
type Entry = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  supplier: number;
  supplier_name: string;
  branch: number;
  branch_name: string;
  boe_no: string;
  boe_date: string | null;
  port_code: string;
  boe_type: string;
  boe_type_label: string;
  currency: string;
  customs_rate: string | null;
  freight_pct?: string;
  insurance_pct?: string;
  freight_amount?: string;
  insurance_amount?: string;
  misc_amount?: string;
  round_off?: string;
  paid_by: string;
  paid_by_label: string;
  cha: number | null;
  cha_name: string;
  challan_no: string;
  challan_date: string | null;
  bonded_warehouse: string;
  bond_ends: string | null;
  into_bond: number | null;
  into_bond_number: string;
  into_bond_boe: string;
  still_in_bond?: string;
  /** Into bond: the duty customs assessed in advance, for reference only. */
  reference_duty?: string;
  ex_bonds?: { id: number; number: string; status: string; boe_no: string; boe_date: string | null; qty: string; duty_total: string; igst_total: string; moved_to: string }[];
  notes: string;
  assessable_total: string;
  duty_total: string;
  igst_total: string;
  total: string;
  duty_saved?: string;
  licences?: LicenceUse[];
  receipts: { id: number; number: string }[];
  bills?: { id: number; number: string }[];
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  lines?: Line[];
};
type DraftFrom = {
  boe_type: string;
  supplier: number;
  supplier_name: string;
  branch: number;
  branch_name: string;
  currency: string;
  receipt_rate?: string;
  into_bond?: number;
  into_bond_number?: string;
  into_bond_boe?: string;
  customs_rate?: string;
  port_code?: string;
  bonded_warehouse?: string;
  lines: Line[];
};

const base = (companyId: number) => `#/companies/${companyId}/bills-of-entry`;
const crumb = "Entry › Purchase › Bill of Entry";
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const num = (v: string | number | null | undefined) => {
  const n = Number(String(v ?? "").replace(/,/g, ""));
  return Number.isFinite(n) ? n : 0;
};
const r2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
/** A duty as customs work it out: to 10 paise (BE 8774919: BCD 57,609.0, IGST 17,570.7). */
const r1 = (n: number) => Math.round((n + Number.EPSILON) * 10) / 10;
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const TYPES = [
  { value: "home", label: "Home Consumption" },
  { value: "into_bond", label: "Into-Bond (Warehousing)" },
];
const typeLabel = (t: string) => (t === "ex_bond" ? "Ex-Bond" : (TYPES.find((x) => x.value === t)?.label ?? t));
const PAID_BY = [
  { value: "us", label: "Us, by ICEGATE challan" },
  { value: "cha", label: "Our CHA" },
];
/** "Print ▾": the bill of entry as a PDF made on the server, in the one print tab or downloaded. */
const pdf = (id: number, download = false) => openTab(`/api/v1/bills-of-entry/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Bill of Entry", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function BillsOfEntryPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const can = (p: string) => session.user.is_owner || session.permissions.includes(`purchase.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} canSubmit={can("submit")} mayAddMasters={session.user.is_owner || session.permissions.includes("masters.edit")} />;
  if (view > 0) return <EntryView companyId={companyId} id={view} can={can} />;
  return <EntryList companyId={companyId} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "in_bond", label: "In Bond" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Entry>[] = [
  { key: "number", label: "BOE Entry No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "boe_no", label: "Bill of Entry No", standard: true, nowrap: true, text: (r) => r.boe_no, cell: (r) => r.boe_no },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.boe_date)} ${showDate(r.boe_date)}`, cell: (r) => dmy(r.boe_date) },
  { key: "type", label: "Type", standard: true, nowrap: true, text: (r) => r.boe_type_label, cell: (r) => r.boe_type_label },
  { key: "port", label: "Port", standard: true, nowrap: true, text: (r) => r.port_code, cell: (r) => r.port_code },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  {
    key: "receipts",
    label: "Goods Receipts / Bills",
    standard: true,
    text: (r) => [...r.receipts, ...(r.bills ?? [])].map((x) => x.number).join(", "),
    cell: (r) => [...r.receipts, ...(r.bills ?? [])].map((x) => x.number).join(", "),
  },
  { key: "duty", label: "BCD + SWS ₹", standard: true, num: true, total: (r) => num(r.duty_total), text: (r) => `${r.duty_total} ${money(r.duty_total)}`, cell: (r) => money(r.duty_total) },
  { key: "igst", label: "IGST ₹", standard: true, num: true, total: (r) => num(r.igst_total), text: (r) => `${r.igst_total} ${money(r.igst_total)}`, cell: (r) => money(r.igst_total) },
  { key: "total", label: "Total Duty ₹", standard: true, num: true, total: (r) => num(r.total), text: (r) => `${r.total} ${money(r.total)}`, cell: (r) =>
    r.boe_type === "into_bond" && num(r.reference_duty) ? <i className="small-inline" title="Assessed in advance, for reference: paid on the ex-bond bills">{money(r.reference_duty ?? "0")} (reference)</i> : money(r.total) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function EntryList({ companyId }: { companyId: number }) {
  const [view, setView] = useKept("BillsOfEntry.view", () => listStart("submitted").view);
  const list = useEntryList<Entry>({ name: "BillsOfEntry", list: "bills-of-entry", url: `v1/companies/${companyId}/bills-of-entry/?view=${view}`, all: COLUMNS, start: listStart("").search });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("BillsOfEntry.selectedId", null);
  useCreated("bill_of_entry_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Bills of entry: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Bill of Entry"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "bill of entry" : "bills of entry"}. New ones are made from an import Goods Receipt's "Create ▾" (an imported fixed asset: its import bill's).`}
        actions={printing.menu([...printing.items, columns.item])}
      />
      <ErrorNote error={list.error} />
      {printing.panel}
      {columns.panel}
      <div className={selected ? "side-layout" : "full-list"}>
        <div className="side-main">
          <div className="row filters no-print">
            <span className="po-view">
              <Combobox
                value={view}
                onChange={(v) => {
                  setView(v);
                  list.setPage(1);
                }}
                ariaLabel="Show"
                options={VIEWS}
              />
            </span>
            {list.filtered && (
              <button type="button" className="link" onClick={() => list.setSearch({})}>
                Clear searches
              </button>
            )}
          </div>
          <table className="pick po-list">
            <thead>
              <ListHeads shown={columns.shown} search={list.search} setSearch={list.setSearch} heading={columns.heading} />
            </thead>
            <tbody>
              {list.data && shown.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length} className="small">
                    No bills of entry match.
                  </td>
                </tr>
              )}
              {shown.map((r) => (
                <tr
                  key={r.id}
                  tabIndex={0}
                  className={selected?.id === r.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === r.id ? null : r.id)}
                  onDoubleClick={() => openTab(`${base(companyId)}?view=${r.id}`)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") openTab(`${base(companyId)}?view=${r.id}`);
                  }}
                >
                  <Cells shown={columns.shown} row={r} />
                </tr>
              ))}
            </tbody>
            <PagedTotalRow shown={columns.shown} data={list.data} show={money} />
          </table>
          <Pager data={list.data} noun="bills of entry" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a bill of entry to see it at the right; double-click or press Enter to open it.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Bill of entry details">
            <SidePanel title={selected.number || "Draft bill of entry"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Bill of Entry", `${selected.boe_no} · ${selected.port_code}`],
                  ["Date", showDate(selected.boe_date)],
                  ["Supplier", selected.supplier_name],
                  ["Duty", `₹${money(selected.duty_total)}`],
                  ["IGST", `₹${money(selected.igst_total)}`],
                  ["Paid By", selected.paid_by_label + (selected.cha_name ? ` (${selected.cha_name})` : "")],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pdf(selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="bill_of_entry" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The duties table ------------------------------------------------------------------------------

type Draft = Line & { fixed: { bcd: boolean; sws: boolean; igst: boolean; assessable: boolean }; rest?: { assessable: number; fc: number } };

const fcRateOf = (l: Line) => (l.fc_rate ? num(l.fc_rate) : num(l.qty) ? num(l.fc_value) / num(l.qty) : 0);
/** Customs multiply the unit price out unrounded (BE 6841648: 6.276918 x 2,346 x 85.35 = 12,56,834.20). */
const exactOf = (l: Line) => fcRateOf(l) * num(l.qty);
const fcOf = (l: Line) => r2(exactOf(l));

/** Freight, insurance and misc charges, each "" when not given. */
type Charges = { freight: string; freightAmt: string; insurance: string; insuranceAmt: string; misc: string };
/** What customs assess in the invoice currency, and the invoice value it is shared over: the invoice plus misc
 * charges, freight and insurance, each a % of (invoice + misc) or an amount (BE 4354027: 486 + 419.30 + 97.20
 * + 1.125% of 905.30). */
type Load = [number, number];
function landed(ls: Line[], c: Charges): Load {
  const total = ls.reduce((n, l) => n + exactOf(l), 0);
  if (!total) return [1, 1];
  const base = total + num(c.misc);
  const freight = num(c.freightAmt) || (base * num(c.freight)) / 100;
  const insurance = num(c.insuranceAmt) || (base * num(c.insurance)) / 100;
  return [base + freight + insurance, total];
}

/** "Freight 97.2 USD, insurance 1.125%, misc charges 419.3 USD" as entered. */
function chargesText(e: Entry) {
  const part = (name: string, pct?: string, amt?: string) =>
    num(amt) ? `${name} ${Number(amt)} ${e.currency}` : num(pct) ? `${name} ${Number(pct)}%` : "";
  const parts = [part("Freight", e.freight_pct, e.freight_amount), part("insurance", e.insurance_pct, e.insurance_amount), part("misc charges", undefined, e.misc_amount)];
  return parts.filter(Boolean).join(", ");
}

/** Each line's duties as the server works them out, unless an amount was typed as assessed. */
function worked(l: Draft, rate: string, ex = false, load: Load = [1, 1]) {
  const fcRate = fcRateOf(l);
  let fc = fcOf(l);
  // On FOB terms customs add freight, insurance and misc charges; each line takes its share by value.
  let share = r2((exactOf(l) * num(rate) * load[0]) / load[1]);
  if (ex) {
    // An ex-bond line takes its share of the into-bond value; all that is left when it clears the rest.
    const all = num(l.qty) >= num(l.in_bond);
    share = all && l.rest ? l.rest.assessable : num(l.source_qty) ? r2((num(l.source_assessable) * num(l.qty)) / num(l.source_qty)) : 0;
    fc = all && l.rest ? l.rest.fc : r2(fcRate * num(l.qty));
  }
  const assessable = l.fixed.assessable ? num(l.assessable) : share;
  const bcd = l.fixed.bcd ? num(l.bcd) : r1((assessable * num(l.bcd_rate)) / 100);
  const sws = l.fixed.sws ? num(l.sws) : r1(bcd * 0.1);
  const other = num(l.other_duty);
  const igst = l.fixed.igst ? num(l.igst) : r1(((assessable + bcd + sws + other) * num(l.igst_rate)) / 100);
  // What the rates give for each amount, from the amounts before it: shown beside a typed amount that differs.
  const auto = {
    assessable: share,
    bcd: r1((assessable * num(l.bcd_rate)) / 100),
    sws: r1(bcd * 0.1),
    igst: r1(((assessable + bcd + sws + other) * num(l.igst_rate)) / 100),
  };
  return { fc, assessable, bcd, sws, other, igst, auto };
}

const AMOUNTS = ["assessable", "bcd", "sws", "igst"] as const;
type Amount = (typeof AMOUNTS)[number];
/** Each amount is worked out from the ones before it, so a change sets the ones after it back to the rates
 * (Sidharth, 2026-12-04: a changed assessable value and BCD left the IGST of the first save). */
const freed = (fixed: Draft["fixed"], keys: readonly Amount[]) => ({ ...fixed, ...Object.fromEntries(keys.map((k) => [k, false])) });
const after = (key: Amount) => AMOUNTS.slice(AMOUNTS.indexOf(key) + 1);
/** A saved line keeps as typed only the amounts that differ from what the rates give. */
function savedFixed(l: Draft, rate: string, ex: boolean, load: Load): Draft["fixed"] {
  let fixed = { assessable: false, bcd: false, sws: false, igst: false };
  for (const key of AMOUNTS) {
    const c = worked({ ...l, fixed }, rate, ex, load);
    if (Math.abs(num(l[key]) - c[key]) >= 0.005) fixed = { ...fixed, [key]: true };
  }
  return fixed;
}

function BondTable({ lines, currency }: { lines: Line[]; currency: string }) {
  const sum = (k: keyof Line) => r2(lines.reduce((n, l) => n + num(l[k] as string), 0));
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            <th>Item</th>
            <th className="num">Qty Into Bond</th>
            <th className="num">Value {currency}</th>
            <th className="num">Assessable ₹</th>
            <th className="num">Cleared</th>
            <th className="num">Still in Bond</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => (
            <tr key={l.receipt_line ?? `b${l.bill_line}`}>
              <td>{i + 1}</td>
              <td className="po-item">
                <ItemLink id={l.item} name={l.item_name} />
                <span className="small">
                  {l.item_number && `${l.item_number} · `}CTH {l.hsn} · {l.receipt_number}
                </span>
              </td>
              <td className="num nowrap">
                {Number(l.qty)} {l.unit_name}
              </td>
              <td className="num">{money(l.fc_value)}</td>
              <td className="num">{money(l.assessable ?? "0")}</td>
              <td className="num nowrap">
                {Number(l.cleared ?? 0)} {l.unit_name}
              </td>
              <td className="num nowrap">
                <b>
                  {Number(l.in_bond ?? 0)} {l.unit_name}
                </b>
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={3}>Total</td>
            <td className="num">{money(sum("fc_value"))}</td>
            <td className="num">{money(sum("assessable"))}</td>
            <td colSpan={2} />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function DutiesTable({ lines, currency, ex }: { lines: Line[]; currency: string; ex?: boolean }) {
  const sum = (k: keyof Line) => r2(lines.reduce((n, l) => n + num(l[k] as string), 0));
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            <th>Item</th>
            <th className="num">Qty</th>
            {ex && <th>Moved To</th>}
            {!ex && <th className="num">Unit Price {currency}</th>}
            <th className="num">Value {currency}</th>
            <th className="num">Assessable ₹</th>
            <th className="num">BCD %</th>
            <th className="num">BCD ₹</th>
            <th className="num">SWS ₹</th>
            <th className="num">Other Duty ₹</th>
            <th className="num">IGST %</th>
            <th className="num">IGST ₹</th>
            <th className="num">Total Duty ₹</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l, i) => (
            <tr key={l.receipt_line ?? `b${l.bill_line}`}>
              <td>{i + 1}</td>
              <td className="po-item">
                <ItemLink id={l.item} name={l.item_name} />
                <span className="small">
                  {l.item_number && `${l.item_number} · `}CTH {l.hsn} · {l.receipt_number}
                  {l.batches && ` · Batch ${l.batches}`}
                  {ex && num(l.moved_value) > 0 && ` · cost ₹${money(l.moved_value ?? "0")} + duty ₹${money(l.stock_difference ?? "0")}`}
                  {num(l.asset_cost) > 0 && ` · duty ₹${money(l.asset_cost ?? "0")} added to the asset's cost`}
                  {!ex && (num(l.stock_difference) || num(l.price_difference)) > 0 &&
                    ` · duty ₹${money(l.stock_difference ?? "0")} to stock on hand${num(l.price_difference) ? `, ₹${money(l.price_difference ?? "0")} to Purchase Price Difference` : ""}`}
                </span>
                {l.licence_label && (
                  <span className="small">
                    <b className="fact-label">Advance Licence · S.No</b> {l.licence_label}
                  </span>
                )}
                {l.epcg_label && (
                  <span className="small">
                    <b className="fact-label">EPCG Licence · S.No</b> {l.epcg_label}
                  </span>
                )}
              </td>
              <td className="num nowrap">
                {Number(l.qty)} {l.unit_name}
              </td>
              {ex && <td>{l.move_to_name}</td>}
              {!ex && <td className="num">{l.fc_rate ? Number(l.fc_rate) : ""}</td>}
              <td className="num">{money(l.fc_value)}</td>
              <td className="num">{money(l.assessable ?? "0")}</td>
              <td className="num">{Number(l.bcd_rate)}</td>
              <td className="num">{money(l.bcd ?? "0")}</td>
              <td className="num">{money(l.sws ?? "0")}</td>
              <td className="num">{money(l.other_duty)}</td>
              <td className="num">{Number(l.igst_rate)}</td>
              <td className="num">{money(l.igst ?? "0")}</td>
              <td className="num">
                {money(String(r2(num(l.bcd) + num(l.sws) + num(l.other_duty) + num(l.igst))))}
                {exempt(l) && <span className="small ok-note">saved</span>}
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={4}>Total</td>
            <td className="num">{money(sum("fc_value"))}</td>
            <td className="num">{money(sum("assessable"))}</td>
            <td />
            <td className="num">{money(sum("bcd"))}</td>
            <td className="num">{money(sum("sws"))}</td>
            <td className="num">{money(sum("other_duty"))}</td>
            <td />
            <td className="num">{money(sum("igst"))}</td>
            <td className="num">{money(String(r2(sum("bcd") + sum("sws") + sum("other_duty") + sum("igst"))))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

type Totals = { bcd: number; sws: number; other: number; igst: number };
const totalsOf = (ls: { bcd?: string | number | null; sws?: string | number | null; other_duty?: string | number | null; igst?: string | number | null }[]): Totals => ({
  bcd: r2(ls.reduce((n, l) => n + num(String(l.bcd ?? 0)), 0)),
  sws: r2(ls.reduce((n, l) => n + num(String(l.sws ?? 0)), 0)),
  other: r2(ls.reduce((n, l) => n + num(String(l.other_duty ?? 0)), 0)),
  igst: r2(ls.reduce((n, l) => n + num(String(l.igst ?? 0)), 0)),
});

/** The duty summary as the bill of entry prints it (section "C. Duty"): each duty, then "Total Duty" with IGST. */
function TotalsTable({ t, reference, saved }: { t: Totals; reference?: boolean; saved?: number }) {
  // The total is rounded to the rupee, as on the bill of entry (Customs Act s. 154A); into bond, as assessed.
  const exact = r2(t.bcd + t.sws + t.other + t.igst);
  const paid = reference ? exact : Math.round(exact);
  const off = r2(paid - exact);
  const rows: [string, number][] = [
    ["BCD", t.bcd],
    ["SWS", t.sws],
    ...(t.other ? ([["Other Duty", t.other]] as [string, number][]) : []),
    ["IGST", t.igst],
    ...(off !== 0 ? ([["Rounded Off", off]] as [string, number][]) : []),
  ];
  return (
    <table className="grid totals-box">
      <tbody>
        {rows.map(([label, v]) => (
          <tr key={label}>
            <td>{label}</td>
            <td className="num">{money(String(v))}</td>
          </tr>
        ))}
        <tr>
          <td>
            <b>{reference ? "Total Duty (paid when the goods are taken out of bond)" : "Total Duty (paid to customs)"}</b>
          </td>
          <td className="num">
            <b>{money(String(paid))}</b>
          </td>
        </tr>
        {!reference && saved ? (
          <tr>
            <td>Duty Saved (licence lines, not paid)</td>
            <td className="num ok-note">{money(String(saved))}</td>
          </tr>
        ) : null}
      </tbody>
    </table>
  );
}

/** "Advance Licences On This Bill" (preview 9): each licence item the bill uses, before, this bill, after. */
function LicenceBox({ companyId, rows, submitted }: { companyId: number; rows: LicenceUse[]; submitted?: boolean }) {
  if (rows.length === 0) return null;
  const q = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
  const total = rows.reduce((n, r) => n + num(r.duty_saved), 0);
  return (
    <Fold title="Advance Licences On This Bill" open summary={`₹${money(String(r2(total)))} saved`}>
      <table className="grid">
        <thead>
          <tr>
            <th>Licence</th>
            <th>S.No</th>
            <th className="num">Before</th>
            <th className="num">This Bill</th>
            <th className="num">After</th>
            <th className="num">Duty Saved ₹</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.licence}-${r.serial}`}>
              <td>
                <a href={`#/companies/${companyId}/advance-licences?form=${r.licence}`}>{r.number}</a>
                <div className="small">imports till {dmy(r.import_valid_till)}</div>
              </td>
              <td>
                {r.serial} {r.description}
              </td>
              {(["before", "this", "after"] as const).map((k) => (
                <td key={k} className={`num${k === "after" && num(r.after_qty) < 0 ? " error" : ""}`}>
                  {q(r[`${k}_qty`])} {r.unit_name}
                  <div className="small">
                    {r.currency} {money(r[`${k}_fc`])}
                  </div>
                </td>
              ))}
              <td className="num">{money(r.duty_saved)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="small">
        {submitted
          ? "Taken off the licences when the bill was submitted; cancelling the bill puts it back."
          : "Taken off the licences on Submit. The CIF value taken is the line's assessable value in the licence currency (invoice, freight and insurance)."}
      </p>
    </Fold>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab(props: { companyId: number; form: string; canSubmit: boolean; mayAddMasters: boolean }) {
  const { companyId, form } = props;
  const [entry, setEntry] = useState<Entry | null>(null);
  const [from, setFrom] = useState<DraftFrom | null>(null);
  const [error, setError] = useState<unknown>("");
  const receipt = hashParam("receipt");
  const bill = hashParam("bill");
  const intoBond = hashParam("into_bond");
  const kind = hashParam("type");
  useEffect(() => {
    if (form !== "new") {
      api<Entry>(`v1/bills-of-entry/${Number(form)}/`).then(setEntry, setError);
      return;
    }
    setFrom(null);
    setError("");
    if (intoBond) {
      api<DraftFrom>(`v1/companies/${companyId}/bills-of-entry/draft-from/?into_bond=${intoBond}`).then(setFrom, setError);
      return;
    }
    if (bill) {
      api<DraftFrom>(`v1/companies/${companyId}/bills-of-entry/draft-from/?bill=${bill}`).then(setFrom, setError);
      return;
    }
    if (!receipt) {
      setError('Make a bill of entry from an import Goods Receipt: open it and click "Create ▾ › Bill of Entry".');
      return;
    }
    api<DraftFrom>(`v1/companies/${companyId}/bills-of-entry/draft-from/?receipt=${receipt}${kind ? `&type=${kind}` : ""}`).then(setFrom, setError);
  }, [companyId, form, receipt, bill, intoBond, kind]);
  const title = form === "new" ? "New Bill of Entry" : "Edit Bill of Entry";
  const shell = (msg?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: crumb, href: base(companyId) }]} />
      <ErrorNote error={msg} />
    </section>
  );
  if (error) return shell(error);
  if (form === "new" ? !from : !entry) return shell();
  if (entry && entry.status !== "draft") return shell("A submitted bill of entry cannot be changed. Cancel it and make a new one.");
  const pickType = (t: string) => {
    window.location.hash = `${base(companyId)}?form=new&receipt=${receipt}&type=${t}`;
  };
  return <EntryForm key={from ? `${from.boe_type}-${from.lines.length}` : `e${entry?.id}`} {...props} title={title} entry={entry} from={from} pickType={receipt ? pickType : undefined} />;
}

function EntryForm(props: { companyId: number; title: string; entry: Entry | null; from: DraftFrom | null; canSubmit: boolean; mayAddMasters: boolean; pickType?: (t: string) => void }) {
  const { companyId, entry, from } = props;
  const currency = entry?.currency ?? from?.currency ?? "USD";
  const [boeNo, setBoeNo] = useState(entry?.boe_no ?? "");
  const [boeDate, setBoeDate] = useState(entry?.boe_date ?? "");
  const [port, setPort] = useState(entry?.port_code ?? from?.port_code ?? "");
  const type = entry?.boe_type ?? from?.boe_type ?? "home";
  const into = type === "into_bond";
  const ex = type === "ex_bond";
  const [rate, setRate] = useState(entry?.customs_rate ?? from?.customs_rate ?? "");
  const [warehouse, setWarehouse] = useState(entry?.bonded_warehouse ?? "");
  const [bondEnds, setBondEnds] = useState(entry?.bond_ends ?? "");
  const intoBondId = entry?.into_bond ?? from?.into_bond ?? null;
  const intoBondText = [entry?.into_bond_number ?? from?.into_bond_number, entry?.into_bond_boe ?? from?.into_bond_boe].filter(Boolean).join(" · ");
  const fixedWarehouse = entry?.bonded_warehouse ?? from?.bonded_warehouse ?? "";
  const [paidBy, setPaidBy] = useState(entry?.paid_by ?? "us");
  const [cha, setCha] = useState(entry?.cha ? String(entry.cha) : "");
  const [challanNo, setChallanNo] = useState(entry?.challan_no ?? "");
  const [challanDate, setChallanDate] = useState(entry?.challan_date ?? "");
  const [notes, setNotes] = useState(entry?.notes ?? "");
  const given = (v?: string) => (v && num(v) ? v : "");
  const [charges, setCharges] = useState<Charges>({
    freight: given(entry?.freight_pct),
    freightAmt: given(entry?.freight_amount),
    insurance: given(entry?.insurance_pct),
    insuranceAmt: given(entry?.insurance_amount),
    misc: given(entry?.misc_amount),
  });
  const firstLoad: Load = ex || !entry ? [1, 1] : landed(entry.lines ?? [], charges);
  const withFixed = (l: Draft) => (entry ? { ...l, fixed: savedFixed(l, entry.customs_rate ?? "", ex, firstLoad) } : l);
  const [lines, setLines] = useState<Draft[]>(() =>
    (entry?.lines ?? from?.lines ?? []).map((l) => withFixed({
      ...l,
      // An ex-bond draft starts with all that is in bond: its value is what is left, to the paisa.
      rest: !entry && l.source ? { assessable: num(l.assessable), fc: num(l.fc_value) } : undefined,
      fc_rate: l.fc_rate ?? (l.source && num(l.qty) ? String(num(l.fc_value) / num(l.qty)) : l.fc_rate),
      order_rate: !entry && !l.source ? l.fc_rate : undefined,
      fixed: { assessable: false, bcd: false, sws: false, igst: false },
    })),
  );
  const [again, setAgain] = useState(0);
  const { items: chas, onType: findChas } = useItemSearch<{ id: number; name: string }>(`v1/companies/${companyId}/bills-of-entry/setup/`, [cha], again, (a) => (a as { chas: { id: number; name: string }[] }).chas);
  // Ex-bond: the bins and areas of the store the cleared goods may go to.
  const branchId = entry?.branch ?? from?.branch;
  const [places, setPlaces] = useState<{ id: number; name: string; kind: string }[]>([]);
  useEffect(() => {
    if (!ex || !branchId) return;
    api<{ places: { id: number; name: string; kind: string }[] }>(`v1/companies/${companyId}/bills-of-entry/setup/?branch=${branchId}`).then((d) => setPlaces(d.places), setError);
  }, [ex, branchId, companyId]);
  // The open advance licences' import lines, for each line's "Advance Licence · S.No" (preview 9).
  const [picks, setPicks] = useState<LicencePick[]>([]);
  useEffect(() => {
    api<LicencePick[]>(`v1/companies/${companyId}/advance-licences/lines/`).then(setPicks, () => setPicks([]));
  }, [companyId]);
  // The open EPCG licences' lines, for a fixed asset line's "EPCG Licence · S.No" (epcg preview 5).
  const [epcgPicks, setEpcgPicks] = useState<EpcgPick[]>([]);
  useEffect(() => {
    api<EpcgPick[]>(`v1/companies/${companyId}/epcg-licences/lines/`).then(setEpcgPicks, () => setEpcgPicks([]));
  }, [companyId]);
  const [licenceUse, setLicenceUse] = useState<LicenceUse[]>(entry?.licences ?? []);
  const [draftId, setDraftId] = useState<number | null>(entry?.id ?? null);
  const [saved, setSaved] = useState(0);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  const load: Load = ex ? [1, 1] : landed(lines, charges);
  const calc = lines.map((l) => worked(l, rate, ex, load));
  // A changed charge works every line's amounts out again.
  const charge = (patch: Partial<Charges>) => {
    setCharges((c) => ({ ...c, ...patch }));
    setLines((ls) => ls.map((l) => ({ ...l, fixed: freed(l.fixed, AMOUNTS) })));
  };
  // Lines under an advance licence pay nothing: their duty is saved (preview 9).
  const paying = calc.filter((_, i) => into || !exempt(lines[i]));
  const savedDuty = into ? 0 : r2(calc.reduce((n, c, i) => n + (exempt(lines[i]) ? c.bcd + c.sws + c.other + c.igst : 0), 0));
  const duty = r2(paying.reduce((n, c) => n + c.bcd + c.sws + c.other, 0));
  const igst = r2(paying.reduce((n, c) => n + c.igst, 0));
  // A new quantity or rate works the amounts after it out again.
  const frees = (patch: Partial<Draft>): readonly Amount[] =>
    "qty" in patch || "fc_rate" in patch ? AMOUNTS : "bcd_rate" in patch ? after("assessable") : "other_duty" in patch || "igst_rate" in patch ? ["igst"] : [];
  const change = (i: number, patch: Partial<Draft>) =>
    setLines((ls) => ls.map((l, n) => (n === i ? { ...l, ...patch, fixed: freed(patch.fixed ?? l.fixed, frees(patch)) } : l)));
  const typed = (i: number, key: Amount, value: string) =>
    setLines((ls) => ls.map((l, n) => (n === i ? { ...l, [key]: value, fixed: freed({ ...l.fixed, [key]: true }, after(key)) } : l)));
  // "Work Out": the duties from the rates again; a typed assessable value (freight, insurance) stays.
  const reset = (i: number) => change(i, { fixed: freed(lines[i].fixed, after("assessable")) });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      supplier: entry?.supplier ?? from?.supplier,
      branch: entry?.branch ?? from?.branch,
      boe_no: boeNo,
      boe_date: boeDate || null,
      port_code: port,
      boe_type: type,
      customs_rate: rate || null,
      freight_pct: charges.freight || "0",
      insurance_pct: charges.insurance || "0",
      freight_amount: charges.freightAmt || "0",
      insurance_amount: charges.insuranceAmt || "0",
      misc_amount: charges.misc || "0",
      bonded_warehouse: warehouse,
      bond_ends: bondEnds || null,
      into_bond: intoBondId,
      paid_by: paidBy,
      cha: paidBy === "cha" && cha ? Number(cha) : null,
      challan_no: challanNo,
      challan_date: challanDate || null,
      notes,
      lines: lines.map((l, i) => ({
        receipt_line: l.receipt_line ?? null,
        bill_line: l.bill_line ?? null,
        source: l.source ?? null,
        licence_line: l.licence_line || null,
        epcg_line: l.epcg_line || null,
        move_to: l.move_to ?? null,
        qty: l.qty || "0",
        assessable: l.fixed.assessable ? l.assessable || "0" : null,
        fc_rate: l.source ? null : l.fc_rate || "0",
        // Typed from the bill of entry; blank is refused except into bond (Sidharth, 2026-12-07).
        bcd_rate: l.bcd_rate === "" ? null : l.bcd_rate,
        other_duty: l.other_duty || "0",
        igst_rate: l.igst_rate === "" ? null : l.igst_rate,
        bcd: l.fixed.bcd ? String(calc[i].bcd) : null,
        sws: l.fixed.sws ? String(calc[i].sws) : null,
        igst: l.fixed.igst ? String(calc[i].igst) : null,
      })),
      submit,
    };
    try {
      const done = draftId ? await api<Entry>(`v1/bills-of-entry/${draftId}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/bills-of-entry/`, body);
      announceSaved("bill_of_entry_saved", { id: done.id, name: done.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSaved((n) => n + 1);
      setLicenceUse(done.licences ?? []);
      setSavedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
    } catch (err) {
      const kept = keptDraft(err);
      if (kept && !draftId) {
        setDraftId(kept);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${kept}`);
      }
      setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    setBusy(false);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save(false);
  };
  const receipts = [...new Set(lines.map((l) => l.receipt_number))];
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !entry ? "Edit Bill of Entry" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Copy the figures from the customs bill of entry; the duties work themselves out and can be corrected to the paise as assessed."}
        crumbs={[{ label: crumb, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="boe-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy || lines.length === 0}>
              Save
            </button>
            {props.canSubmit && (
              <button type="button" disabled={busy || lines.length === 0} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="boe-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{entry?.supplier_name ?? from?.supplier_name}</p>
            <p className="item-sub">
              <b>{entry?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {receipts.map((n) => (
                <span key={n} className="tag">
                  {n}
                </span>
              ))}
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Bill of Entry" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Bill of Entry No</span>
                <input value={boeNo} maxLength={20} onChange={(e) => setBoeNo(e.target.value)} />
              </label>
              <label>
                <span className="req">Bill of Entry Date</span>
                <input type="date" value={boeDate} onChange={(e) => setBoeDate(e.target.value)} />
                <span className="small">The entries are dated on it</span>
              </label>
              <label>
                <span className="req">Port Code</span>
                <input value={port} maxLength={10} onChange={(e) => setPort(e.target.value.toUpperCase())} placeholder="e.g. INCCU1" />
              </label>
              <label>
                <span className="req">Type</span>
                {props.pickType ? (
                  <Combobox required value={type} onChange={props.pickType} options={TYPES} ariaLabel="Type" />
                ) : (
                  <input value={typeLabel(type)} disabled readOnly aria-label="Type" />
                )}
                <span className="small">{ex ? "Clears part of the goods in bond" : into ? "Goods kept in a customs bonded warehouse: no duty yet" : "Goods cleared straight out"}</span>
              </label>
              {ex && (
                <label>
                  Into-Bond Bill
                  <input value={intoBondText} disabled readOnly aria-label="Into-bond bill" />
                </label>
              )}
              {into ? (
                <>
                  <label>
                    <span className="req">Bonded Warehouse</span>
                    <input value={warehouse} maxLength={120} onChange={(e) => setWarehouse(e.target.value)} placeholder="Code and name, e.g. CCU-WH-017 Balmer Lawrie CFS" />
                    <span className="small">As on the bill of entry</span>
                  </label>
                  <label>
                    Warehousing Period Ends
                    <input type="date" value={bondEnds} onChange={(e) => setBondEnds(e.target.value)} />
                    <span className="small">Left blank: one year from the bill of entry date. Change it if customs extends the period</span>
                  </label>
                </>
              ) : (
                ex && (
                  <label>
                    Bonded Warehouse
                    <input value={fixedWarehouse} disabled readOnly aria-label="Bonded warehouse" />
                  </label>
                )
              )}
              <label>
                <span className="req">Customs Exchange Rate</span>
                <input inputMode="decimal" value={rate} disabled={ex} onChange={(e) => {
                    setRate(e.target.value);
                    setLines((ls) => ls.map((l) => ({ ...l, fixed: freed(l.fixed, AMOUNTS) })));
                  }} placeholder={`Rupees per ${currency}`} />
                <span className="small">
                  {ex
                    ? "Comes from the into-bond bill: it fixed the assessable value"
                    : `₹ per ${currency} as printed on the bill of entry${from?.receipt_rate ? ` (the receipt was at ${from.receipt_rate})` : ""}. Used only for the assessable value`}
                </span>
              </label>
              {!ex && (
                <>
                  <label>
                    Freight %
                    <input inputMode="decimal" value={charges.freight} onChange={(e) => charge({ freight: e.target.value, freightAmt: "" })} />
                    <span className="small">When the bill of entry gives freight as a % (customs take 20% when the actual freight is not known)</span>
                  </label>
                  <label>
                    Freight ({currency})
                    <input inputMode="decimal" value={charges.freightAmt} onChange={(e) => charge({ freightAmt: e.target.value, freight: "" })} />
                    <span className="small">Or as an amount, as printed under "2.FREIGHT"</span>
                  </label>
                  <label>
                    Insurance %
                    <input inputMode="decimal" value={charges.insurance} onChange={(e) => charge({ insurance: e.target.value, insuranceAmt: "" })} />
                    <span className="small">Of the invoice value and misc charges (customs take 1.125% when not known)</span>
                  </label>
                  <label>
                    Insurance ({currency})
                    <input inputMode="decimal" value={charges.insuranceAmt} onChange={(e) => charge({ insuranceAmt: e.target.value, insurance: "" })} />
                    <span className="small">Or as an amount</span>
                  </label>
                  <label>
                    Misc Charges ({currency})
                    <input inputMode="decimal" value={charges.misc} onChange={(e) => charge({ misc: e.target.value })} />
                    <span className="small">As printed under "13.MISC CHARGE": added to the invoice value</span>
                  </label>
                </>
              )}
              {!into && (
                <label>
                  <span className="req">Duty Paid By</span>
                  <Combobox required value={paidBy} onChange={setPaidBy} options={PAID_BY} ariaLabel="Duty paid by" />
                </label>
              )}
              {!into && paidBy === "cha" && (
                <label>
                  <span className="req">CHA</span>
                  <Combobox
                    required
                    value={cha}
                    onChange={setCha}
                    onType={findChas}
                    options={[...chas, ...(entry?.cha && !chas.some((c) => c.id === entry.cha) ? [{ id: entry.cha, name: entry.cha_name }] : [])].map((c) => ({ value: String(c.id), label: c.name }))}
                    create={props.mayAddMasters ? creatable("ledger", `companies/${companyId}/ledgers`, () => setAgain((n) => n + 1)) : undefined}
                    ariaLabel="CHA"
                  />
                  <span className="small">The CHA's ledger is credited with the duty and IGST</span>
                </label>
              )}
              {!into && (
                <>
                  <label>
                    Duty Challan No
                    <input value={challanNo} maxLength={30} onChange={(e) => setChallanNo(e.target.value)} />
                    <span className="small">The ICEGATE challan the duty was paid by: "Payment Details" on the bill of entry</span>
                  </label>
                  <label>
                    Duty Paid On
                    <input type="date" value={challanDate} onChange={(e) => setChallanDate(e.target.value)} />
                  </label>
                </>
              )}
            </div>
          </Fold>
          <Fold title={into ? "Items in Bond" : "Items and Duties"} open summary={`${lines.length} ${lines.length === 1 ? "line" : "lines"}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th className="num">{ex ? "In Bond" : into ? "Put Into Bond" : "To Clear"}</th>
                    <th className="num">{ex ? "Qty to Clear" : into ? "Qty Into Bond" : "Qty"}</th>
                    {ex && (
                      <th>
                        <span className="req">Move To</span>
                      </th>
                    )}
                    {!ex && <th className="num">Unit Price {currency}</th>}
                    <th className="num">Value {currency}</th>
                    <th className="num">Assessable ₹</th>
                    <th className="num">{into ? "BCD %" : <span className="req">BCD %</span>}</th>
                    <th className="num">BCD ₹</th>
                    <th className="num">SWS ₹</th>
                    <th className="num">Other Duty ₹</th>
                    <th className="num">{into ? "IGST %" : <span className="req">IGST %</span>}</th>
                    <th className="num">IGST ₹</th>
                    <th className="num">Total Duty ₹</th>
                    <th className="no-print" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const c = calc[i];
                    const shown = (key: Amount) => (l.fixed[key] ? (l[key] ?? "") : c[key] ? c[key].toFixed(2) : "");
                    // A typed amount that is not what the rates give says what they give, so a stale one shows.
                    const note = (key: Amount) =>
                      key !== "assessable" && (key !== "bcd" || num(l.bcd_rate) > 0) && l.fixed[key] && Math.abs(num(l[key]) - c.auto[key]) >= 0.01 ? (
                        <span className="small" title="What the rates give; Work Out uses it">
                          Rates give {money(c.auto[key].toFixed(2))}
                        </span>
                      ) : null;
                    const options = into
                      ? []
                      : l.bill_line
                        ? epcgPicks.map((p) => ({ value: String(p.id), label: p.label, hint: `${p.hint} · port ${p.port_code}` }))
                        : picks
                            .filter((p) => p.currency === currency && (p.items.includes(l.item ?? 0) || p.id === l.licence_line))
                            .map((p) => ({ value: String(p.id), label: p.label, hint: `till ${dmy(p.import_valid_till)}` }));
                    const current = l.bill_line ? l.epcg_line : l.licence_line;
                    if (current && !options.some((o) => o.value === String(current)))
                      options.push({ value: String(current), label: (l.bill_line ? l.epcg_label : l.licence_label) ?? "", hint: "" });
                    const what = l.bill_line ? "EPCG Licence · S.No" : "Advance Licence · S.No";
                    const pick = (v: string) =>
                      l.bill_line
                        ? change(i, { epcg_line: v ? Number(v) : null, epcg_label: epcgPicks.find((p) => String(p.id) === v)?.label ?? "" })
                        : change(i, { licence_line: v ? Number(v) : null, licence_label: picks.find((p) => String(p.id) === v)?.label ?? "" });
                    const picker =
                      options.length > 0 ? (
                        <tr key={`${l.source ?? l.receipt_line ?? `b${l.bill_line}`}-licence`} className="sub-row">
                          <td />
                          <td colSpan={15}>
                            <span className="licence-line-extra">
                              <span className="fact-label">{what}</span>
                              <span style={{ display: "inline-block", width: "28em", verticalAlign: "middle" }}>
                                <Combobox value={current ? String(current) : ""} onChange={pick} empty="None, pay duty" options={options} ariaLabel={`${what} ${i + 1}`} />
                              </span>
                              <span className="small">
                                {!current
                                  ? "Duty is paid on this line"
                                  : l.bill_line
                                    ? "No duty paid: worked out from the BCD % and IGST % and shown as saved; on Submit the licence takes it, with 6 × it as export obligation"
                                    : "No duty paid: worked out and shown as saved; taken off the licence on Submit"}
                              </span>
                            </span>
                          </td>
                        </tr>
                      ) : null;
                    return [
                      <tr key={l.source ?? l.receipt_line ?? `b${l.bill_line}`}>
                        <td>{i + 1}</td>
                        <td className="po-item">
                          <ItemLink id={l.item} name={l.item_name} newTab />
                          <span className="small">
                            {l.item_number && `${l.item_number} · `}CTH {l.hsn} · {l.receipt_number}
                            {l.batches && ` · Batch ${l.batches}`}
                          </span>
                        </td>
                        <td className="num nowrap">
                          {Number(l.to_clear)} {l.unit_name}
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={l.qty} onChange={(e) => change(i, { qty: e.target.value })} aria-label="Quantity cleared" />
                        </td>
                        {ex && (
                          <td className="grn-bin">
                            <Combobox
                              value={l.move_to ? String(l.move_to) : ""}
                              onChange={(v) => change(i, { move_to: v ? Number(v) : null })}
                              options={places.map((p) => ({ value: String(p.id), label: p.name, hint: p.kind === "area" ? "Area" : "Bin" }))}
                              placeholder="Bin or area…"
                              ariaLabel={`Move to ${i + 1}`}
                            />
                          </td>
                        )}
                        {!ex && (
                          <td className="num">
                            <input className="num-in" inputMode="decimal" value={l.fc_rate ?? ""} onChange={(e) => change(i, { fc_rate: e.target.value })} aria-label="Unit price" />
                            {l.order_rate && num(l.order_rate) !== num(l.fc_rate) && <span className="small">Order: {Number(l.order_rate)}</span>}
                          </td>
                        )}
                        <td className="num">{money(String(c.fc))}</td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("assessable")} onChange={(e) => typed(i, "assessable", e.target.value)} aria-label="Assessable value" />
                        </td>
                        <td className="num">
                          <input className="num-in small-in" inputMode="decimal" value={l.bcd_rate} onChange={(e) => change(i, { bcd_rate: e.target.value })} aria-label="BCD %" />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("bcd")} onChange={(e) => typed(i, "bcd", e.target.value)} aria-label="BCD amount" />
                          {note("bcd")}
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("sws")} onChange={(e) => typed(i, "sws", e.target.value)} aria-label="SWS amount" />
                          {note("sws")}
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={l.other_duty} onChange={(e) => change(i, { other_duty: e.target.value })} aria-label="Other duty" />
                        </td>
                        <td className="num">
                          <input className="num-in small-in" inputMode="decimal" value={l.igst_rate} onChange={(e) => change(i, { igst_rate: e.target.value })} aria-label="IGST %" />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={shown("igst")} onChange={(e) => typed(i, "igst", e.target.value)} aria-label="IGST amount" />
                          {note("igst")}
                        </td>
                        <td className="num">
                          {money(String(r2(c.bcd + c.sws + c.other + c.igst)))}
                          {exempt(l) && !into && <span className="small ok-note">saved, not paid</span>}
                        </td>
                        <td className="no-print nowrap">
                          {(l.fixed.bcd || l.fixed.sws || l.fixed.igst) && (
                            <button type="button" className="link" onClick={() => reset(i)} title="Work the amounts out again from the rates">
                              Work Out
                            </button>
                          )}{" "}
                          <button type="button" className="link danger" onClick={() => setLines(lines.filter((_, n) => n !== i))}>
                            Remove
                          </button>
                        </td>
                      </tr>,
                      picker,
                    ];
                  })}
                </tbody>
              </table>
            </div>
            {into ? (
              <p className="small">
                The goods the receipt put into "In Customs Bond". Type "Unit Price" as printed on the bill of entry. "Assessable ₹" is the value times the customs rate: it is shared out over the ex-bond
                bills that clear the goods, each of which pays its own duty. The duties here are as customs assessed them in advance, for reference only: they are not posted or paid on this bill.
              </p>
            ) : ex ? (
              <p className="small">
                "Assessable ₹" is this quantity's share of the into-bond value; the bill that clears the last of it takes whatever is left, so the paise add up. SWS is 10% of BCD. IGST is on Assessable +
                BCD + SWS + Other Duty, at the rates on this bill's date. "Move To" is the bin the goods go to. Lower "Qty to Clear" to leave the rest in bond.
              </p>
            ) : (
            <p className="small">
              Type "Unit Price", "BCD %" and "IGST %" as printed on the bill of entry (the unit price starts at the order's). "Assessable ₹" is the value plus freight, insurance and misc charges, times the customs rate; correct it to the bill of entry if it differs. Each duty is worked out to 10 paise and the total paid is rounded to the rupee, as customs do. SWS is 10% of BCD. IGST is on Assessable + BCD + SWS +
              Other Duty. "Other Duty" is anti-dumping, safeguard duty or cess. Type an amount to set it as assessed; "Work Out" goes back to the rates. Lower "Qty" (or remove a line) to clear the rest on
              another bill of entry.
            </p>
            )}
          </Fold>
          <Fold title={into ? "Duty Assessed in Advance" : "Totals"} open summary={into ? "For reference, not posted" : `₹${money(String(Math.round(duty + igst)))}`}>
            <TotalsTable
              reference={into}
              saved={savedDuty}
              t={{ bcd: r2(paying.reduce((n, c) => n + c.bcd, 0)), sws: r2(paying.reduce((n, c) => n + c.sws, 0)), other: r2(paying.reduce((n, c) => n + c.other, 0)), igst }}
            />
            {into && <p className="small">As customs assessed it in advance ("Inv. Gross Total"), for reference only: nothing is posted or paid on an into-bond bill.</p>}
          </Fold>
          {!into && lines.some((l) => l.licence_line) && (licenceUse.length > 0 ? <LicenceBox companyId={companyId} rows={licenceUse} /> : <p className="small">Save to see what this bill takes from each advance licence.</p>)}
          {draftId && <LedgerPosting url={`v1/bills-of-entry/${draftId}/ledger-posting/`} stamp={saved} />}
          <Fold title="Notes" open={!!notes}>
            <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} aria-label="Notes" />
          </Fold>
        </div>
        <DocSide type="bill_of_entry" id={draftId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function EntryView({ companyId, id, can }: { companyId: number; id: number; can: (p: string) => boolean }) {
  const [entry, setEntry] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Entry>(`v1/bills-of-entry/${id}/`).then(setEntry, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("bill_of_entry_saved", (c) => {
    if (c.id === id) reload();
  });
  const drafts = useSavedDrafts(companyId, "bill_of_entry", entry?.boe_type === "into_bond" ? id : null, entry?.status);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Entry>(`v1/bills-of-entry/${id}/cancel/`, { reason });
      setEntry(done);
      setCancelling(false);
      announceSaved("bill_of_entry_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!entry)
    return (
      <section className="page">
        <PageHeader title="Bill of Entry" crumbs={[{ label: crumb, href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = entry.status === "draft";
  const into = entry.boe_type === "into_bond";
  const ex = entry.boe_type === "ex_bond";
  const createItems =
    into && entry.status === "submitted"
      ? [
          num(entry.still_in_bond) > 0
            ? draftOr(companyId, drafts, "bill_of_entry", { label: "Ex-Bond Bill of Entry (take goods out)", onClick: () => openTab(`${base(companyId)}?form=new&into_bond=${entry.id}`) })
            : { label: "Ex-Bond Bill of Entry", onClick: () => undefined, disabled: true, title: "Nothing is left in bond" },
        ]
      : [];
  return (
    <section className="page">
      <PageHeader
        title={entry.number ? `Bill of Entry ${entry.number}` : "Bill of Entry (draft)"}
        sub={
          entry.number && entry.submitted_at
            ? `Submitted as ${entry.number} on ${showDate(entry.submitted_at)} at ${new Date(entry.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: crumb, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${entry.id}`)}>
                Edit
              </button>
            )}
            {can("cancel") && entry.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel bill of entry
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(id)} />
            {createItems.length > 0 && can("create") && <ActionsMenu label="Create" main items={createItems} />}
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${entry.id}`)}>
                Open to Submit
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{entry.supplier_name}</p>
            <p className="item-sub">
              <b>{entry.number || "Number given on Submit"}</b>
              <span className={pillClass(entry.status)}>{entry.status_label}</span>
              {entry.receipts.map((r) => (
                <span key={r.id} className="tag">
                  {r.number}
                </span>
              ))}
              {(entry.bills ?? []).map((r) => (
                <span key={`b${r.id}`} className="tag">
                  {r.number}
                </span>
              ))}
            </p>
          </div>
          {entry.status === "cancelled" && <p className="use-note">Cancelled: {entry.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this bill of entry cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Wrong customs rate" />
              </label>
              <p className="small">
                {into
                  ? "Refused while it has ex-bond bills of entry: cancel those first."
                  : ex
                    ? "The goods go back into bond and the duty comes off their cost. Refused once they have been used since."
                    : "The entries are reversed and the duty comes off the batch cost. Refused once that stock has been used since."}
              </p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the bill of entry
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel bill of entry
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Bill of Entry" open>
            <dl className="kv">
              {(
                [
                  ["Bill of Entry No", entry.boe_no],
                  ["Bill of Entry Date", showDate(entry.boe_date)],
                  ["Port Code", entry.port_code],
                  ["Type", entry.boe_type_label],
                  ["Into-Bond Bill", ex ? [entry.into_bond_number, entry.into_bond_boe].filter(Boolean).join(" · ") : ""],
                  ["Bonded Warehouse", entry.bonded_warehouse],
                  ["Warehousing Period Ends", into ? showDate(entry.bond_ends) : ""],
                  ["Still in Bond", into && entry.status === "submitted" ? `${Number(entry.still_in_bond ?? 0)} ${entry.lines?.[0]?.unit_name ?? ""}`.trim() : ""],
                  ["Customs Exchange Rate", entry.customs_rate ? `₹${Number(entry.customs_rate)} per ${entry.currency}` : ""],
                  ["Freight and Insurance", chargesText(entry)],
                  ["Duty Paid By", into ? "" : entry.paid_by_label + (entry.cha_name ? ` (${entry.cha_name})` : "")],
                  ["Duty Challan", [entry.challan_no, entry.challan_date && `paid on ${dmy(entry.challan_date)}`].filter(Boolean).join(" · ")],
                  ["Branch", entry.branch_name],
                ] as [string, string][]
              )
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
          </Fold>
          {into ? (
            <>
              <Fold title="Items in Bond" open>
                <BondTable lines={entry.lines ?? []} currency={entry.currency} />
              </Fold>
              <Fold title="Duty Assessed in Advance" open summary="For reference, not posted">
                <DutiesTable lines={entry.lines ?? []} currency={entry.currency} />
                <TotalsTable reference t={totalsOf(entry.lines ?? [])} />
              </Fold>
              <Fold title="Ex-Bond Bills of Entry" open summary={`${entry.ex_bonds?.length ?? 0}`}>
                {(entry.ex_bonds ?? []).length === 0 ? (
                  <p className="small">None yet. Use "Create ▾ › Ex-Bond Bill of Entry" to take goods out of bond.</p>
                ) : (
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>Entry</th>
                        <th>BOE No</th>
                        <th>BOE Date</th>
                        <th className="num">Qty Cleared</th>
                        <th className="num">Duty ₹</th>
                        <th className="num">IGST ₹</th>
                        <th>Moved To</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(entry.ex_bonds ?? []).map((x) => (
                        <tr key={x.id}>
                          <td>
                            <a href={`${base(companyId)}?view=${x.id}`}>{x.number}</a>
                            {x.status === "draft" && <span className="pill">Draft</span>}
                          </td>
                          <td>{x.boe_no}</td>
                          <td>{dmy(x.boe_date)}</td>
                          <td className="num">{Number(x.qty)}</td>
                          <td className="num">{money(x.duty_total)}</td>
                          <td className="num">{money(x.igst_total)}</td>
                          <td>{x.moved_to}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </Fold>
            </>
          ) : (
            <>
              <Fold title="Items and Duties" open>
                <DutiesTable lines={entry.lines ?? []} currency={entry.currency} ex={ex} />
              </Fold>
              <Fold title="Totals" open summary={`₹${money(entry.total)}`}>
                <TotalsTable t={totalsOf((entry.lines ?? []).filter((l) => !exempt(l)))} saved={num(entry.duty_saved)} />
              </Fold>
              <LicenceBox companyId={companyId} rows={entry.licences ?? []} submitted={entry.status === "submitted"} />
            </>
          )}
          <LedgerPosting url={`v1/bills-of-entry/${entry.id}/ledger-posting/`} stamp={entry.status} />
          {ex && entry.status !== "draft" && <StockEntries companyId={companyId} kind="bill_of_entry" id={entry.id} stamp={entry.status} />}
          {entry.notes && (
            <Fold title="Notes" open>
              <p className="pre">{entry.notes}</p>
            </Fold>
          )}
          <CostFollowed companyId={companyId} kind="bill_of_entry" id={entry.id} stamp={entry.status} />
          <Connections companyId={companyId} kind="bill_of_entry" id={entry.id} stamp={entry.status} />
        </div>
        <DocSide type="bill_of_entry" id={entry.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="bill_of_entry" id={entry.id} stamp={JSON.stringify(entry) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
