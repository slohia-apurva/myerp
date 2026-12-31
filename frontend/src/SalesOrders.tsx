import { ItemLink } from "./ItemLink";
import { deliveryBase } from "./DeliveryNotes";
import { makeInvoiceFromPick } from "./SalesInvoices";
import { HoldBanner, useHold } from "./HoldBanner";
import { FormEvent, useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useTransporterSearch } from "./Shipments";
import { api, type SignedIn, API_ROOT } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader } from "./Brand";
import { TermsText } from "./Terms";
import { useItemSearch } from "./ItemSearch";
import { usePeopleSearch } from "./SalesPeople";
import { Combobox } from "./Combobox";
import { longDate, money, rateText } from "./Companies";
import { announceSaved, closeThisTab, creatable, itemCreatable, useCreated, type Creatable } from "./Create";
import { useCreditTerms } from "./CreditTerms";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type MenuItem } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openNewTab, openTab, SidePanel, SideRows, listStart } from "./Master";
import { AddressBlock, ContactTicks, PaymentPanel, TotalsPanel, type Contact, type Place } from "./PurchaseOrders";
import { OrderMail } from "./SupplierMail";
import { type PickBrief } from "./PickLists";
import { useOnReturn, useReturns } from "./Refresh";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { priceExpired, RateBox, RateSource, useExpiredPrices } from "./RateLock";
import { ExportLicenceBoxes, ExportLicencePicker, LineLicenceNote, partsOf, useExportLicences, type ExportSummary, type LineLicences, type Part } from "./ExportLicences";
import { FoldAllBoxes } from "./FoldAll";
import { OrderExportBox, orderExportRows, type OrderExport } from "./ExportMasters";
import { Hint } from "./Hint";

/** Entry > Sales > Sales Order: what a customer asked the company for. A draft can be
 * changed; Submit gives it its number and fixes it. Nothing here posts to the books.
 * Goods go out from a branch, or from one area of it ("Despatch From"); the "In Stock"
 * column counts only there (Sidharth, 2026-11-19). */

type Line = LineLicences & {
  id: number;
  item: number;
  item_name: string;
  item_number: string;
  hsn: string;
  description: string;
  unit: number;
  unit_name: string;
  qty: string;
  rate: string;
  rate_source: string;
  rate_locked?: boolean;
  /** The customer's Invoice Discount on this line ("0" for an item ticked "No Invoice Discount") and its amount. */
  discount_pct?: string;
  discount?: string;
  taxable: string;
  gst_rate: string;
  amount: string;
  /** An order in the customer's currency: the rate typed and the value in it. */
  fc_rate?: string | null;
  fc_amount?: string | null;
  delivered_qty: string;
  pending_qty: string;
  stock: boolean;
  in_stock?: string;
  /** While the order waits for stock: what the pick rule could take now, in the line's unit. */
  free_now?: string;
  /** After Submit: In Stock - Reserved + Incoming at the branch, in the line's unit. */
  expected?: string;
  /** What covers a shortage: a draft PO made on Submit, "To make", or "In stock". */
  cover?: { kind: string; text: string; order: number | null; supplier?: string; transfer?: number; mo?: number };
  customer_code?: string;
  closed_at: string | null;
  closed_by_name: string;
  close_reason: string;
  /** "Not sent on <note>: <reason>" for each note that sent less than was picked. */
  not_sent_notes?: string[];
};
type Charge = {
  id: number;
  item: number;
  item_name: string;
  sac: string;
  basis: string;
  basis_label: string;
  rate: string;
  amount: string;
  gst_rate: string;
  cgst: string;
  sgst: string;
  igst: string;
};
type OrderAdvances = {
  rows: { receipt: number; number: string; draft: boolean; date: string; currency: string; received: string; adjusted: string; invoices: string[]; left: string }[];
  received: string;
  left: string;
  currency: string;
  advance_percent: string | null;
  advance_due: string | null;
  advance_received: boolean;
  released: boolean;
};

/** The "Advances" box (preview order-advances/2): receipts taken against the order, what its invoices
 * adjusted and what is left (selling/order_advances.py). */
function AdvancesPanel({ companyId, a }: { companyId: number; a: OrderAdvances }) {
  const href = (id: number) => `#/companies/${companyId}/receipts?view=${id}`;
  const symbol = a.currency && a.currency !== "INR" ? `${a.currency} ` : "₹";
  return (
    <SidePanel title="Advances" tag={a.advance_received ? "Advance Received" : undefined}>
      {a.rows.length === 0 && <p className="small">No advance received against this order.</p>}
      {a.rows.map((r) => (
        <div key={r.receipt} className="side-row">
          <span>
            <a href={href(r.receipt)} onClick={(e) => (e.preventDefault(), openTab(href(r.receipt)))}>
              {r.number || "Draft receipt"}
            </a>
            <span className="small">{` ${r.date.split("-").reverse().join("-")}${r.invoices.length ? ` · adjusted on ${r.invoices.join(", ")}` : ""}`}</span>
          </span>
          <span>
            {r.currency !== "INR" ? `${r.currency} ` : "₹"}
            {money(r.received)}
            {Number(r.adjusted) > 0 && <span className="small">{` · left ${money(r.left)}`}</span>}
          </span>
        </div>
      ))}
      <SideRows
        rows={[
          ["Advance Due", a.advance_due ? `${a.advance_percent}% · ${symbol}${money(a.advance_due)}` : ""],
          ["Received", a.rows.length ? money(a.received) : ""],
          ["Left To Adjust", Number(a.left) ? money(a.left) : ""],
        ]}
      />
      {a.released && Number(a.received) > 0 && <p className="small">The order is closed: what is left is On Account again.</p>}
    </SidePanel>
  );
}

type SalesOrder = {
  /** Advances received against the order (selling/order_advances.py, preview order-advances/2). */
  advances?: OrderAdvances;
  /** Export orders: what the lines take from advance and EPCG licences. */
  export_licences?: ExportSummary;
  /** Sold in the customer's currency (USD …); the other amounts are rupees at the booking rate. */
  order_currency?: string;
  exchange_rate?: string | null;
  fc_total?: string;
  export_details?: OrderExport;
  id: number;
  number: string;
  status: string;
  status_label: string;
  submitted_at: string | null;
  customer: number;
  customer_name: string;
  customer_gstin: string;
  branch: number;
  branch_name: string;
  area: number | null;
  area_name: string;
  despatch_from: string;
  bill_from: number | null;
  bill_from_name: string;
  bill_address: Partial<Place>;
  ship_address: Partial<Place>;
  /** An export order's notify party; empty = "Same as consignee". */
  notify_address?: Partial<Place>;
  order_date: string;
  delivery_date: string | null;
  credit_term: number | null;
  credit_term_name: string;
  transporter: number | null;
  transporter_name: string;
  salesman: number | null;
  salesman_name: string;
  mail_to: number[];
  customer_po_no: string;
  customer_po_date: string | null;
  terms_set: number | null;
  terms_set_name: string;
  terms: string;
  notes: string;
  interstate: boolean;
  taxable_total: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  round_off: string;
  total: string;
  cancel_reason: string;
  created_by_name: string;
  line_count: number;
  /** Lines still to send and their value before GST (list rows only, 2026-12-14). */
  pending_lines?: number | null;
  pending_value?: string | null;
  lines?: Line[];
  charges?: Charge[];
  mail_contacts?: Contact[];
  addresses?: { bill_from: Place | null; customer: Place & { name: string }; ship_to: (Place & { name: string }) | null };
  credit_warning?: string;
  /** Why Submit put it On Hold, below the customer's Minimum Order Value (Sidharth, 2026-11-25). */
  hold?: Hold | null;
  /** Bill and Hold (Sidharth, 2026-12-01): billed and kept at our factory as the customer's own item. */
  bill_and_hold?: boolean;
  /** Goods Stay in Place (Sidharth, 2026-12-04): sold to a group company at shared premises; nothing moves. */
  in_place?: boolean;
  /** Submit found a line short, so no pick list yet; it is made when goods come in (Sidharth, 2026-12-08). */
  waiting_for_stock?: boolean;
  /** Only "Not Sent" lines left (kept out of stock, e.g. printing cylinders): Create ▾ › Sales Invoice bills them (2026-12-10). */
  bill_not_sent?: boolean;
  not_sent_draft?: number | null;
  /** While waiting: items that could be picked in full now, of all stock items. */
  stock_cover?: { in_stock: number; items: number };
  min_order_value?: string;
  /** The customer's Invoice Discount on this order and what it came to. */
  discount_pct?: string;
  discount_total?: string;
  discount_pcts?: string[];
  /** Made on Submit (Sidharth, 2026-11-19): the newest is the one that counts. */
  pick_lists?: PickBrief[];
  delivery_notes?: { id: number; number: string; status: string; status_label: string }[];
  /** Draft purchase orders made for its shortages (Sidharth, 2026-11-21). */
  purchase_orders?: {
    id: number;
    number: string;
    status: string;
    status_label: string;
    supplier_name: string;
    expected_date: string | null;
    /** Items at rate 0 on this draft (no supplier price); it cannot be submitted so (2026-12-30). */
    no_rate?: string[];
  }[];
  shortages?: Shortage[];
  /** Draft stock transfers made for its shortages (Sidharth, 2026-11-22, preview 9b). */
  stock_transfers?: { id: number; number: string; status: string; status_label: string; from_branch_name: string; expected_date: string | null }[];
};
type Shortage = {
  item: number;
  item_name: string;
  stock_unit: string;
  expected: string;
  short: string;
  safety?: string;
  action: string;
  order: number | null;
  message: string;
  qty?: string;
  unit_name?: string;
  /** A draft manufacturing order made for it (Sidharth, 2026-12-08). */
  mo?: number;
  /** Added to a draft manufacturing order already there (preview 9): its new total. */
  joined?: boolean;
  mo_qty?: string;
  mo_unit_name?: string;
  mo_orders?: number;
  /** A material of a manufacturing order made for the order: the item it goes into. */
  used_by?: string;
  level?: number;
  supplier_name?: string;
  by?: string;
  transfer?: number;
  /** Bill and Hold: what free stock gives, in stock units, held with "Bill and Hold Now" (Sidharth, 2026-12-08). */
  from_stock?: string;
  /** Kept out of stock and never received (printing cylinders with the printer): ordered in full (Sidharth, 2026-12-10). */
  not_received?: boolean;
  from_name?: string;
  /** A Customer Provided material: the draft Material Request to its customer (Sidharth, 2026-12-09). */
  request?: number;
  customer_name?: string;
};
/** Indian-style number for the shortage table: "10,90,800", "-23.76". */
const indian = (v: string | undefined) => (v === undefined || v === "" ? "" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 6 }));

/** One row of the shortage table: what was made, from whom, how much and by when, or why nothing was made. */
function shortageMade(
  n: Shortage,
  links: { poHref: (id: number) => string; moHref: (id: number) => string; mrHref: (id: number) => string; stHref: (id: number) => string },
): { made?: ReactNode; from?: string; qty?: string; due?: string; problem?: string } {
  const draftTag = <span className="tag">Draft</span>;
  const qty = n.qty ? `${indian(n.qty)} ${n.unit_name ?? ""}`.trim() : "";
  const due = n.by ? showDate(n.by) : "";
  if (n.action === "ok") return { problem: "", made: `${indian(n.from_stock)} ${n.stock_unit} from our stock` };
  if (n.action === "po" && n.order)
    return { made: <><a href={links.poHref(n.order)}>Purchase Order</a> {draftTag}</>, from: n.supplier_name, qty, due };
  if (n.action === "mo" && n.mo)
    return n.joined
      ? {
          made: <><a href={links.moHref(n.mo)}>Manufacturing Order</a> {draftTag}</>,
          from: `Added to it: now ${indian(n.mo_qty)} ${n.mo_unit_name ?? ""} for ${n.mo_orders} sales orders`,
          qty,
          due,
        }
      : { made: <><a href={links.moHref(n.mo)}>Manufacturing Order</a> {draftTag}</>, qty, due };
  if (n.action === "ask" && n.request)
    return { made: <><a href={links.mrHref(n.request)}>Material Request</a> {draftTag}</>, from: n.customer_name, qty };
  if (n.action === "st" && n.transfer)
    return { made: <><a href={links.stHref(n.transfer)}>Stock Transfer</a> {draftTag}</>, from: n.from_name, qty, due };
  if (n.action === "ask" || n.action === "ask_failed") return { problem: `Customer's own goods, no request made: ${n.message}` };
  if (n.action === "make_failed") return { problem: `No Manufacturing Order made: ${n.message}` };
  if (n.action === "make") return { problem: "Nothing made: the company does not use the Production module" };
  if (n.action === "transfer") return { problem: `Transfer from another branch: ${n.message || "no transfer made"}` };
  if (n.action === "unplanned") return { problem: "Nothing made: set Stock Planning or Main Fulfilment on the item" };
  return { problem: `No Purchase Order made: ${n.message}` };
}

/** Shortages planned on Submit, as a table (Sidharth 2026-12-19, mockups/so-shortage-tidy/1). */
function ShortageTable(props: {
  shortages: Shortage[];
  poHref: (id: number) => string;
  moHref: (id: number) => string;
  mrHref: (id: number) => string;
  stHref: (id: number) => string;
}) {
  const rows = props.shortages.map((n) => ({ n, r: shortageMade(n, props) }));
  const made = rows.filter((x) => x.r.made && x.n.action !== "ok").length;
  const problems = rows.filter((x) => x.r.problem).length;
  const summary = [made && `${made} ${made === 1 ? "draft" : "drafts"} made`, problems && `${problems} ${problems === 1 ? "item needs" : "items need"} a setting`]
    .filter(Boolean)
    .join(" · ");
  return (
    <Fold title="Shortages Planned on Submit" summary={summary} open>
      <table className="grid shortage-table">
        <thead>
          <tr>
            <th>Item</th>
            <th className="num">Expected Stock</th>
            <th className="num">Safety Stock</th>
            <th>What Was Made</th>
            <th>From</th>
            <th className="num">Qty</th>
            <th className="num">Due</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ n, r }, k) => (
            <tr key={k}>
              <td className={n.used_by ? "" : "main-item"} style={n.used_by ? { paddingLeft: `${8 + (n.level ?? 1) * 22}px` } : undefined}>
                {n.used_by && <span className="sub-arrow">↳ </span>}
                {n.item_name}
                {n.not_received && <span className="tag">Not Received</span>}
              </td>
              <td className={Number(n.expected) < 0 ? "num short-neg" : "num"}>
                {n.not_received ? `Needed ${indian(n.short)}` : indian(n.expected)} {n.stock_unit}
              </td>
              <td className="num">{Number(n.safety) > 0 ? indian(n.safety) : "–"}</td>
              {n.action === "ok" ? (
                <td colSpan={4}>
                  {n.not_received ? n.message : <>{r.made}, nothing to buy. Hold it with "Bill and Hold Now".</>}
                </td>
              ) : r.problem ? (
                <td colSpan={4} className="short-problem">
                  {r.problem}
                </td>
              ) : (
                <>
                  <td className="made">{r.made}</td>
                  <td>
                    {r.from}
                    {Number(n.from_stock ?? 0) > 0 && (
                      <div className="small">
                        {indian(n.from_stock)} {n.stock_unit} from our stock: hold it with "Bill and Hold Now"
                      </div>
                    )}
                  </td>
                  <td className="num">{r.qty}</td>
                  <td className="num">{r.due}</td>
                </>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </Fold>
  );
}

type Customer = {
  id: number;
  name: string;
  is_active: boolean;
  customer_number: string;
  /** On Hold till its details are verified: orders for it cannot be submitted. */
  on_hold?: boolean;
  /** Another company of our group: only then may the order be "Goods Stay in Place". */
  group_company?: boolean;
  gstin: string;
  gst_type_label: string;
  state_code: string;
  credit_term: number | null;
  transporter: number | null;
  salesman: number | null;
  credit_limit: string;
  /** Before GST; "0.00" = no minimum. Below it, Submit puts the order On Hold. */
  min_order_value: string;
  /** Off the items before GST; "0" = none. */
  invoice_discount_pct?: string;
  outstanding: string;
  terms_set: number | null;
  charges_gst: boolean;
  contacts: Contact[];
  addresses: (Place & { is_shipping: boolean; is_notify?: boolean })[];
};
type Despatch = { value: string; branch: number; area: number | null; label: string; hint: string; is_active: boolean };
type Named = { id: number; name: string; is_active: boolean };
type BranchRow = Named & { state_code: string; no_stock: boolean; address_block: Place };
type Setup = {
  company_name: string;
  customers: Customer[];
  despatch: Despatch[];
  branches: BranchRow[];
  terms_sets: (Named & { text: string })[];
  default_terms: number | null;
  charge_items: { id: number; name: string; sac: string; gst_rate: string | null }[];
  gst_rates: string[];
  customer_group: number | null;
};
type SellItem = {
  id: number;
  name: string;
  item_number: string;
  hsn: string;
  description: string;
  maintain_stock: boolean;
  /** Left out of the customer's Invoice Discount. */
  no_invoice_discount?: boolean;
  sales_unit: number;
  units: { unit: number; name: string; whole_numbers: boolean; factor: string }[];
  gst_rate: string | null;
  /** In the item's stock unit, at the "Despatch From" place; null for an item kept out of stock. */
  in_stock: string | null;
  customer_name: string;
  customer_code: string;
  /** Bought for this customer and kept as their own item (this code): the order is Bill and Hold (Sidharth, 2026-12-10). */
  held_as: string;
};

/** What Submit found below the customer's minimum, and whether it was mailed. */
type Hold = {
  value: string;
  minimum: string;
  at: string;
  by: string;
  mailed_to: string[];
  mail_error: string;
  ended?: string;
  ended_by?: string;
  ended_at?: string;
};

const VIEWS: [string, string][] = [
  ["open", "Open (drafts, on hold and ordered)"],
  ["draft", "Drafts"],
  ["hold", "On Hold"],
  ["waiting", "Waiting for Stock"],
  ["pending", "Pending to send (ordered or part delivered)"],
  ["done", "Delivered or closed"],
  ["cancelled", "Cancelled"],
  ["all", "All"],
];
const today = () => new Date().toISOString().slice(0, 10);
const showDate = (iso: string | null) => (iso ? longDate(iso) : "");
const shortDate = (iso: string | null) => (iso ? iso.split("-").reverse().join("-") : "");
const pillClass = (status: string) =>
  status === "ordered" || status === "part_delivered" ? "pill on" : status === "on_hold" ? "pill warn" : "pill";
/** A draft, or an order On Hold below the customer's minimum, can still be changed. */
const changeable = (status: string) => status === "draft" || status === "on_hold";
const round2 = (n: number) => Math.round((n + Number.EPSILON) * 100) / 100;
const plainQty = (n: number) => String(Number(n.toFixed(3)));
const base = (companyId: number) => `#/companies/${companyId}/sales-orders`;
const CRUMB = "Entry › Sales › Sales Order";
/** Who gets the order by mail unless changed: the main contact and sales contacts with an email. */
const mailedFirst = (contacts: Contact[]) => contacts.filter((c) => c.email && (c.is_primary || c.kinds.includes("sales"))).map((c) => c.id);

function useSetup(companyId: number) {
  const [setup, setSetup] = useState<Setup | null>(null);
  const refresh = useCallback(
    () => api<Setup>(`v1/companies/${companyId}/sales-orders/setup/?search=1`).then(setSetup, () => setSetup(null)),
    [companyId],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  useOnReturn(refresh);
  return { setup, refresh };
}

/** 'Create "<typed>"' in the customer picker: the Add ledger form under Sundry Debtors. */
function newCustomer(companyId: number, setup: Setup | null, refresh: () => unknown): Creatable | undefined {
  if (!setup?.customer_group) return undefined;
  return {
    kind: "ledger",
    href: (name) =>
      `${window.location.pathname}${window.location.search}#/companies/${companyId}/ledgers?form=new-in-${setup.customer_group}&new=${encodeURIComponent(name)}`,
    reload: refresh,
  };
}

export function SalesOrdersPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  const can = (p: string) => session.permissions.includes(`sales.${p}`);
  if (form && can("create")) return <OrderFormTab companyId={companyId} form={form} session={session} />;
  if (view > 0) return <OrderView companyId={companyId} id={view} session={session} />;
  return <OrderList companyId={companyId} session={session} />;
}

/** "Print ▾": the order's layouts (each in its own tab), then the PDF to save. */
const printMenu = (id: number | null, foreign = false) => [
  { label: "Sales order", onClick: () => id && openTab(`${API_ROOT}/v1/sales-orders/${id}/pdf/`) },
  // An order in the customer's currency prints a Proforma Invoice for their advance (Sidharth, 2026-12-17).
  ...(foreign ? [{ label: "Proforma Invoice", onClick: () => id && openTab(`${API_ROOT}/v1/sales-orders/${id}/proforma/`) }] : []),
  { label: "Download PDF", onClick: () => id && openTab(`${API_ROOT}/v1/sales-orders/${id}/pdf/?download=1`) },
];

/** "Create ▾" on a submitted order: the documents that follow from it, built one by one.
 * "Pick List" makes a new one only when the order has no open or picked list. */
const nextDocs = (makePick: (() => void) | null, makeNote: (() => void) | null, planShort: (() => void) | null, billNotSent: (() => void) | null) => [
  {
    label: "Pick List",
    onClick: () => makePick?.(),
    disabled: !makePick,
    title: makePick ? undefined : "The order already has a pick list (cancel it to make a new one)",
  },
  {
    label: "Purchase Orders for Shortages",
    onClick: () => planShort?.(),
    disabled: !planShort,
    title: "Runs the check again, e.g. after a line is added; goods already on order are not ordered twice",
  },
  {
    label: "Sales Invoice",
    onClick: () => (makeNote ?? billNotSent)?.(),
    disabled: !makeNote && !billNotSent,
    title: makeNote ? "Bills the picked list; its Submit sends the goods" : billNotSent ? "Bills the lines that are not sent (no pick list or delivery for them)" : "Made from a picked pick list: submit the pick list first",
  },
];

// The list ----------------------------------------------------------------------

const COLUMNS: Column<SalesOrder>[] = [
  { key: "number", label: "SO No", fixed: true, text: (o) => o.number || "Draft", cell: (o) => (o.number ? <b>{o.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (o) => `${shortDate(o.order_date)} ${showDate(o.order_date)}`, cell: (o) => shortDate(o.order_date) },
  { key: "customer", label: "Customer", standard: true, text: (o) => o.customer_name, cell: (o) => o.customer_name },
  { key: "salesman", label: "Salesman", standard: true, text: (o) => o.salesman_name, cell: (o) => o.salesman_name },
  { key: "despatch", label: "Despatch From", standard: true, text: (o) => o.despatch_from, cell: (o) => o.despatch_from },
  { key: "delivery", label: "Delivery Date", standard: true, nowrap: true, text: (o) => `${shortDate(o.delivery_date)} ${showDate(o.delivery_date)}`, cell: (o) => shortDate(o.delivery_date) },
  { key: "po", label: "Customer PO", standard: true, text: (o) => o.customer_po_no, cell: (o) => o.customer_po_no },
  { key: "total", label: "Amount ₹", standard: true, num: true, text: (o) => `${o.total} ${money(o.total)}`, total: (o) => Number(o.total), cell: (o) => money(o.total) },
  { key: "status", label: "Status", standard: true, text: (o) => o.status_label, cell: (o) => (
      <>
        <span className={pillClass(o.status)}>{o.status_label}</span>
        {o.waiting_for_stock && <span className="pill warn">Waiting for Stock</span>}
      </>
    ) },
  {
    key: "pending",
    label: "Pending",
    standard: true,
    num: true,
    nowrap: true,
    text: (o) => (o.pending_lines ? `${o.pending_lines} ${o.pending_lines === 1 ? "line" : "lines"} ${money(o.pending_value ?? "0")}` : ""),
    cell: (o) =>
      o.pending_lines ? (
        <b>
          {o.pending_lines} {o.pending_lines === 1 ? "line" : "lines"} · ₹{money(o.pending_value ?? "0")}
        </b>
      ) : (
        ""
      ),
  },
  { key: "taxable", label: "Taxable ₹", num: true, text: (o) => money(o.taxable_total), total: (o) => Number(o.taxable_total), cell: (o) => money(o.taxable_total) },
  { key: "items", label: "Items", num: true, text: (o) => String(o.line_count), cell: (o) => o.line_count },
  { key: "area", label: "Area", text: (o) => o.area_name, cell: (o) => o.area_name },
  { key: "term", label: "Credit Term", text: (o) => o.credit_term_name, cell: (o) => o.credit_term_name },
  { key: "transporter", label: "Transporter", text: (o) => o.transporter_name, cell: (o) => o.transporter_name },
  { key: "gstin", label: "Customer GSTIN", text: (o) => o.customer_gstin, cell: (o) => o.customer_gstin },
  { key: "made_by", label: "Made By", text: (o) => o.created_by_name, cell: (o) => o.created_by_name },
];

function OrderList({ companyId, session }: { companyId: number; session: SignedIn }) {
  const canCreate = session.permissions.includes("sales.create");
  const { setup } = useSetup(companyId);
  const [view, setView] = useKept("SalesOrders.view", () => listStart("open").view);
  // 25 a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<SalesOrder>({
    name: "SalesOrders",
    list: "sales-orders",
    url: `v1/companies/${companyId}/sales-orders/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("SalesOrders.selectedId", null);
  useCreated("sales_order_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const viewLabel = VIEWS.find(([v]) => v === view)?.[1] ?? "";
  const printing = usePrintMenu({ title: `Sales orders: ${viewLabel}`, scope: setup?.company_name ?? "", load: list.load });

  return (
    <section className="page">
      <PageHeader
        title="Sales Order"
        crumbs={[{ label: "Entry › Sales", href: base(companyId) }]}
        sub={`${setup?.company_name ?? ""} · ${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "order" : "orders"}`}
        actions={
          <>
            {canCreate && <button onClick={() => openTab(`${base(companyId)}?form=new`)}>New sales order</button>}
            {printing.menu([...printing.items, columns.item])}
          </>
        }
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
                options={VIEWS.map(([value, label]) => ({ value, label }))}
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
                    No sales orders match.
                  </td>
                </tr>
              )}
              {shown.map((o) => (
                <tr
                  key={o.id}
                  tabIndex={0}
                  className={selected?.id === o.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === o.id ? null : o.id)}
                  onDoubleClick={() => openTab(`${base(companyId)}?view=${o.id}`)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") openTab(`${base(companyId)}?view=${o.id}`);
                  }}
                >
                  <Cells shown={columns.shown} row={o} />
                </tr>
              ))}
            </tbody>
            <PagedTotalRow shown={columns.shown} data={list.data} show={money} />
          </table>
          <Pager data={list.data} noun="orders" onPage={list.setPage} />
          {shown.length > 0 && (
            <p className="small no-print">Click an order to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>
          )}
        </div>
        {selected && (
          <div className="side-col" aria-label="Order details">
            <SidePanel title={selected.number || "Draft order"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Customer", selected.customer_name],
                  ["Order Date", showDate(selected.order_date)],
                  ["Despatch From", selected.despatch_from],
                  ["Delivery Date", showDate(selected.delivery_date)],
                  ["Salesman", selected.salesman_name],
                  ["Credit Term", selected.credit_term_name],
                  ["Transporter", selected.transporter_name],
                  ["Items", String(selected.line_count)],
                  ["Total", `₹${money(selected.total)}`],
                  ["Made By", selected.created_by_name],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
                {canCreate && changeable(selected.status) && (
                  <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${selected.id}`)}>
                    Edit
                  </button>
                )}
                {canCreate && (
                  <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=copy-${selected.id}`)}>
                    Duplicate
                  </button>
                )}
                <button type="button" className="link" onClick={() => openTab(`${API_ROOT}/v1/sales-orders/${selected.id}/pdf/`)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="sales_order" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------

type Draft = {
  key: number;
  item: string;
  description: string;
  unit: string;
  qty: string;
  rate: string;
  /** Typed by the person: a new item, unit or quantity no longer fetches a rate. */
  rateTyped: boolean;
  /** Where the rate came from, in words ("Customer's price", "Price list: …"). */
  source: string;
  /** The rate comes from the customer's own price or price list and cannot be typed
   * over (Sidharth, 2026-11-26: never from MRP). */
  locked: boolean;
  /** Export orders: the line's quantity under advance licences (the rest is a plain export). */
  parts: Part[];
  /** Export orders: the EPCG licence the line's export counts for ("" none). */
  epcg: string;
  /** Changed by the person: the split no longer fills in by itself. */
  licenceTyped: boolean;
};
type ChargeDraft = { key: number; item: string; basis: string; rate: string; gst: string };
let nextKey = 1;
const blankLine = (): Draft => ({ key: nextKey++, item: "", description: "", unit: "", qty: "", rate: "", rateTyped: false, source: "", locked: false, parts: [], epcg: "", licenceTyped: false });
const blankCharge = (): ChargeDraft => ({ key: nextKey++, item: "", basis: "fixed", rate: "", gst: "" });
const BASES: [string, string][] = [
  ["fixed", "Fixed"],
  ["percent", "% of items"],
  ["per_unit", "Per unit"],
];

function OrderFormTab({ companyId, form, session }: { companyId: number; form: string; session: SignedIn }) {
  const copy = form.startsWith("copy-");
  const id = Number(form.replace("copy-", ""));
  const [order, setOrder] = useState<SalesOrder | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (form === "new") return;
    api<SalesOrder>(`v1/sales-orders/${id}/`)
      .then(setOrder)
      .catch((err: Error) => setError(err.message));
  }, [form, id]);
  const title = form === "new" ? "New Sales Order" : copy ? "Duplicate Sales Order" : "Edit Sales Order";
  const shell = (msg?: string) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: CRUMB, href: base(companyId) }]} />
      <ErrorNote error={msg} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && !order) return shell();
  if (order && !copy && !changeable(order.status)) return shell("A submitted order cannot be changed. Cancel it and make a new one (Duplicate).");
  return <OrderForm companyId={companyId} title={title} order={copy ? null : order} copyOf={copy ? order : null} session={session} />;
}

function OrderForm(props: { companyId: number; title: string; order: SalesOrder | null; copyOf: SalesOrder | null; session: SignedIn }) {
  const { companyId, order } = props;
  const from = order ?? props.copyOf;
  const canSubmit = props.session.permissions.includes("sales.submit");
  const { setup, refresh: refreshSetup } = useSetup(companyId);
  const { terms, refresh: refreshTerms } = useCreditTerms();
  const mayAddMasters = props.session.permissions.includes("masters.edit");
  const addCustomer = mayAddMasters ? newCustomer(companyId, setup, refreshSetup) : undefined;
  const newTerm = mayAddMasters ? creatable("credit_term", "credit-terms", refreshTerms) : undefined;
  const newTransporter = mayAddMasters ? creatable("courier_account", `companies/${companyId}/couriers`, refreshSetup) : undefined;
  const newTerms = mayAddMasters ? creatable("terms", "terms", refreshSetup) : undefined;
  const newSalesman = mayAddMasters ? creatable("sales_person", "sales-people", refreshSetup, "as=salesman") : undefined;
  const newCharge = mayAddMasters ? itemCreatable(refreshSetup) : undefined;

  const [customer, setCustomerId] = useState(from ? String(from.customer) : "");
  const partyHold = useHold(companyId, customer);
  const [despatch, setDespatch] = useState(from ? (from.area ? `a${from.area}` : `b${from.branch}`) : "");
  const [orderDate, setOrderDate] = useState(order?.order_date ?? today());
  const [delivery, setDelivery] = useState(order?.delivery_date ?? "");
  const [term, setTerm] = useState(from?.credit_term ? String(from.credit_term) : "");
  const [transporter, setTransporter] = useState(from?.transporter ? String(from.transporter) : "");
  // Transporters come from the server as the person types (useTransporterSearch), never all at once.
  const { transporters, onType: findTransporters } = useTransporterSearch(companyId, [transporter]);
  const [salesman, setSalesman] = useState(from?.salesman ? String(from.salesman) : "");
  const [billFrom, setBillFrom] = useState(from?.bill_from ? String(from.bill_from) : "");
  const [billAddr, setBillAddr] = useState(from?.bill_address?.label ?? "");
  const [shipAddr, setShipAddr] = useState(from?.ship_address?.label ?? "");
  const [notifyAddr, setNotifyAddr] = useState(from?.notify_address?.label ?? "");
  const [mailTo, setMailTo] = useState<number[]>(from?.mail_to ?? []);
  const [poNo, setPoNo] = useState(order?.customer_po_no ?? "");
  const [inPlace, setInPlace] = useState(from?.in_place ?? false);
  const [poDate, setPoDate] = useState(order?.customer_po_date ?? "");
  const [termsSet, setTermsSet] = useState(from?.terms_set ? String(from.terms_set) : "");
  const [termsText, setTermsText] = useState(from?.terms ?? "");
  const [termsEdited, setTermsEdited] = useState(!!from);
  const [fillTerms, setFillTerms] = useState(!from);
  const [notes, setNotes] = useState(from?.notes ?? "");
  // An overseas customer sold to in their currency (Sidharth, 2026-12-17): its code, the
  // booking rate and the Export Details for the Proforma Invoice.
  const [currency, setCurrency] = useState(from?.order_currency ?? "INR");
  const [bookRate, setBookRate] = useState(from?.exchange_rate ?? "");
  const [exportDetails, setExportDetails] = useState<OrderExport>(from?.export_details ?? {});
  const foreign = currency !== "INR";
  const [lines, setLines] = useState<Draft[]>(() => [
    ...(from?.lines ?? []).map((l) => ({
      key: nextKey++,
      item: String(l.item),
      description: l.description ?? "",
      unit: String(l.unit),
      qty: l.qty,
      rate: l.fc_rate ?? l.rate,
      rateTyped: true,
      source: l.rate_locked ? l.rate_source : "",
      locked: !!l.rate_locked,
      // A draft keeps its split; a duplicate works it out again.
      parts: order ? partsOf(l) : [],
      epcg: order && l.epcg_licence ? String(l.epcg_licence) : "",
      licenceTyped: !!order,
    })),
    blankLine(),
  ]);
  const [charges, setCharges] = useState<ChargeDraft[]>(() =>
    (from?.charges ?? []).map((c) => ({ key: nextKey++, item: String(c.item), basis: c.basis, rate: c.rate, gst: c.gst_rate })),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>("");
  const [warning, setWarning] = useState("");

  const place = setup?.despatch.find((d) => d.value === despatch);
  const br = setup?.branches.find((b) => b.id === place?.branch);
  // Customers come from the server as the person types (ItemSearch.ts), never all at once:
  // the setup is read without them, and the order's customer is always fetched.
  const visits = useReturns();
  // Salesmen come from the server as the person types (usePeopleSearch), never all at once.
  const { people: salesmen, onType: findSalesmen } = usePeopleSearch("salesman", [salesman], visits);
  const { items: customers, onType: findCustomers } = useItemSearch<Customer>(
    `v1/companies/${companyId}/sales-orders/setup/`,
    [customer],
    visits,
    (a) => (a as Setup).customers,
  );
  const cust = customers.find((c) => String(c.id) === customer);

  // The first branch that keeps stock is where goods go out from unless changed.
  useEffect(() => {
    if (despatch || !setup) return;
    const first = setup.branches.find((b) => b.is_active && !b.no_stock);
    if (first) setDespatch(`b${first.id}`);
  }, [setup, despatch]);
  // Bill From starts as the despatch branch.
  useEffect(() => {
    if (!billFrom && br) setBillFrom(String(br.id));
  }, [br, billFrom]);
  useEffect(() => {
    if (!fillTerms || !setup) return;
    const id = termsSet || (from ? "" : String(setup.default_terms ?? ""));
    const set = setup.terms_sets.find((t) => String(t.id) === id);
    if (id && !set) return;
    setTermsSet(id);
    if (set) setTermsText(set.text);
    setFillTerms(false);
  }, [fillTerms, setup, termsSet, from]);
  const pickTerms = (value: string) => {
    setTermsSet(value);
    setTermsEdited(false);
    if (value) setFillTerms(true);
  };

  // Items come from the server as the person types (ItemSearch.ts), never all at once.
  const itemQuery =
    customer && place
      ? new URLSearchParams({ customer, date: orderDate, branch: String(place.branch), ...(place.area ? { area: String(place.area) } : {}) }).toString()
      : "";
  const { items, onType: findItems } = useItemSearch<SellItem>(
    itemQuery ? `v1/companies/${companyId}/sales-orders/items/?${itemQuery}` : null,
    lines.map((l) => l.item),
    visits,
  );

  // A customer just made with 'Create "…"' is filled in once the list has it.
  const [pending, setPending] = useState("");
  useEffect(() => {
    if (pending && customers.some((x) => String(x.id) === pending)) {
      setPending("");
      takeCustomer(pending);
    }
  });
  const pickCustomer = (value: string) => {
    if (value && !customers.some((x) => String(x.id) === value)) {
      setCustomerId(value);
      setPending(value);
      return;
    }
    takeCustomer(value);
  };
  const takeCustomer = (value: string) => {
    setCustomerId(value);
    const c = customers.find((x) => String(x.id) === value);
    if (!c) return;
    // The customer's credit term, transporter and salesman come with it; all can be changed here.
    setTerm(c.credit_term ? String(c.credit_term) : "");
    setTransporter(c.transporter ? String(c.transporter) : "");
    setSalesman(c.salesman ? String(c.salesman) : "");
    // "Goods Stay in Place" is only for our own group companies.
    if (!c.group_company) setInPlace(false);
    setBillAddr((c.addresses.find((a) => a.is_billing) ?? c.addresses[0])?.label ?? "");
    setShipAddr((c.addresses.find((a) => a.is_shipping) ?? c.addresses[0])?.label ?? "");
    setNotifyAddr(c.addresses.find((a) => a.is_notify)?.label ?? "");
    setMailTo(mailedFirst(c.contacts));
    const sets = String(c.terms_set ?? setup?.default_terms ?? "");
    if (!termsEdited && sets !== termsSet) {
      setTermsSet(sets);
      if (sets) setFillTerms(true);
      else setTermsText("");
    }
    setLines((ls) => ls.map((l) => (l.rateTyped && !l.locked ? l : { ...l, rate: "", source: "", locked: false })));
    // The currency the customer is sold in, and their Export box for a new order's terms.
    api<{ currency: string; export_details: OrderExport }>(`v1/companies/${companyId}/sales-orders/export-start/?customer=${value}`).then(
      (r) => {
        setCurrency(r.currency);
        setExportDetails(r.currency === "INR" ? {} : r.export_details);
      },
      () => setCurrency("INR"),
    );
  };

  // A rate from the customer's own price or price list is locked; with none, the line
  // keeps a typed rate (Sidharth, 2026-11-26). Asked for every line whatever was typed.
  const fetchRate = (line: Draft) => {
    if (!customer || !line.item || !line.unit) return;
    const q = new URLSearchParams({ customer, item: line.item, unit: line.unit, qty: line.qty || "1", date: orderDate });
    api<{ rate: string | null; source_label: string; locked: boolean }>(`v1/companies/${companyId}/sales-orders/rate/?${q}`).then((r) =>
      setLines((ls) =>
        ls.map((l) => {
          if (l.key !== line.key) return l;
          if (r.locked && r.rate) return { ...l, rate: r.rate, source: r.source_label, locked: true, rateTyped: false };
          return l.locked ? { ...l, rate: "", source: "", locked: false, rateTyped: false } : l;
        }),
      ),
    );
  };
  // Opening a draft or a duplicate, and changing the customer or the date, reads the
  // rates again, so the order follows today's prices.
  useEffect(() => {
    lines.forEach((l) => l.item && fetchRate(l));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [customer, orderDate]);
  // Back from adding a new price in another tab: lines whose price had expired read
  // their rate again (Sidharth, 2026-12-08).
  useOnReturn(() => lines.forEach((l) => l.item && l.locked && priceExpired(l.source) && fetchRate(l)));
  const change = (key: number, patch: Partial<Draft>) => {
    setLines((ls) => {
      let next = ls.map((l) => (l.key === key ? { ...l, ...patch } : l));
      if ("item" in patch) {
        const it = items.find((i) => String(i.id) === patch.item);
        // The line starts in the item's Sales Unit; only the item's own units are offered.
        const unit = it ? String(it.units.some((u) => u.unit === it.sales_unit) ? it.sales_unit : (it.units[0]?.unit ?? "")) : "";
        next = next.map((l) => (l.key === key ? { ...l, unit, description: it?.description ?? "", rateTyped: false, source: "", parts: [], epcg: "", licenceTyped: false } : l));
      }
      if (next[next.length - 1].item) next = [...next, blankLine()];
      const now = next.find((l) => l.key === key)!;
      if ("item" in patch || "unit" in patch || "qty" in patch) setTimeout(() => fetchRate(now), 0);
      return next;
    });
  };
  const remove = (key: number) => setLines((ls) => (ls.length > 1 ? ls.filter((l) => l.key !== key) : ls));

  const withGst = !!cust?.charges_gst;
  // An overseas customer: the lines go under advance and EPCG licences (Sidharth, 2026-12-09).
  const exporting = !!cust && !cust.charges_gst;
  const licences = useExportLicences({ companyId, active: exporting, orderDate, orderId: order?.id ?? null, lines, setLines });
  // Items bought for the customer and kept as their own: the order is Bill and Hold by them, with no tick.
  const heldLines = [...new Map(lines.map((l) => items.find((x) => String(x.id) === l.item)).filter((x): x is SellItem => !!x?.held_as).map((x) => [x.id, x])).values()];
  const gstOf = (line: Draft) => (withGst ? Number(items.find((i) => String(i.id) === line.item)?.gst_rate ?? 0) : 0);
  const filled = lines.filter((l) => l.item);
  // The customer's Invoice Discount: an order keeps the one it was first saved with.
  const orderPct = foreign ? 0 : Number(order && String(order.customer) === customer ? order.discount_pct : cust?.invoice_discount_pct) || 0;
  const pctOf = (line: Draft) => (items.find((i) => String(i.id) === line.item)?.no_invoice_discount ? 0 : orderPct);
  const worked = filled.map((l) => {
    const gross = round2((Number(l.qty) || 0) * (Number(l.rate) || 0));
    const pct = pctOf(l);
    const discount = round2((gross * pct) / 100);
    const taxable = round2(gross - discount);
    const tax = round2((taxable * gstOf(l)) / 100);
    return { line: l, gross, pct, discount, taxable, tax };
  });
  const itemsValue = worked.reduce((s, w) => s + w.taxable, 0);
  const itemsGross = worked.reduce((s, w) => s + w.gross, 0);
  const discountTotal = round2(worked.reduce((s, w) => s + w.discount, 0));
  const itemsTax = worked.reduce((s, w) => s + w.tax, 0);
  const lineUnits = new Set(filled.map((l) => l.unit));
  const totalQty = filled.reduce((s, l) => s + (Number(l.qty) || 0), 0);
  const chargeItem = (c: ChargeDraft) => setup?.charge_items.find((x) => String(x.id) === c.item);
  const chargeRows = charges
    .filter((c) => c.item && !foreign)
    .map((c) => {
      const r = Number(c.rate) || 0;
      const amount = c.basis === "fixed" ? round2(r) : c.basis === "percent" ? round2((itemsValue * r) / 100) : lineUnits.size > 1 ? 0 : round2(totalQty * r);
      const tax = withGst ? round2((amount * Number(c.gst || chargeItem(c)?.gst_rate || 0)) / 100) : 0;
      return { c, amount, tax };
    });
  const chargesValue = chargeRows.reduce((s, r) => s + r.amount, 0);
  const taxable = itemsValue + chargesValue;
  const tax = itemsTax + chargeRows.reduce((s, r) => s + r.tax, 0);
  const exact = round2(taxable + tax);
  // An order in the customer's currency is not rounded; its rupees are at the booking rate.
  const rounded = foreign ? exact : Math.round(exact);
  const inRupees = (v: number) => (foreign ? round2(v * (Number(bookRate) || 0)) : v);
  const billBranch = setup?.branches.find((b) => String(b.id) === billFrom);
  const billPlace = cust?.addresses.find((a) => a.label === billAddr);
  const supplyState = billPlace?.state_code || cust?.state_code || "";
  const interstate = withGst && !!billBranch && supplyState !== billBranch.state_code;
  const half = worked.reduce((s, w) => s + round2(w.tax / 2), 0) + chargeRows.reduce((s, r) => s + round2(r.tax / 2), 0);
  const chosenTerm = terms.find((t) => String(t.id) === term);

  // The credit limit warning, for this order's total (Sidharth, 2026-11-19: a warning only).
  useEffect(() => {
    if (!customer || !cust) return setWarning("");
    const t = setTimeout(() => {
      api<{ warning: string }>(`v1/companies/${companyId}/sales-orders/credit/?customer=${customer}&total=${Math.round(inRupees(rounded))}`).then(
        (r) => setWarning(r.warning),
        () => setWarning(""),
      );
    }, 400);
    return () => clearTimeout(t);
  }, [companyId, customer, cust, rounded]);

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const [draftId, setDraftId] = useState<number | null>(order?.id ?? null);
  const [savedAt, setSavedAt] = useState("");
  const keepAt = (id: number) => window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${id}`);
  const expired = useExpiredPrices(); // Submit stopped by a price past its Valid Upto
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      customer: Number(customer) || null,
      branch: place?.branch ?? null,
      area: place?.area ?? null,
      order_date: orderDate,
      delivery_date: delivery || null,
      credit_term: term ? Number(term) : null,
      transporter: transporter ? Number(transporter) : null,
      salesman: salesman ? Number(salesman) : null,
      bill_from: billFrom ? Number(billFrom) : null,
      bill_address: billAddr,
      ship_address: shipAddr,
      notify_address: exporting ? notifyAddr : "",
      mail_to: mailTo,
      customer_po_no: poNo,
      customer_po_date: poDate || null,
      in_place: inPlace,
      terms_set: termsSet ? Number(termsSet) : null,
      terms: termsText,
      notes,
      ...(foreign ? { exchange_rate: bookRate || null, export_details: exportDetails } : {}),
      lines: filled.map((l) => ({
        item: Number(l.item),
        description: l.description,
        unit: Number(l.unit),
        qty: l.qty || "0",
        rate: l.rate || "0",
        ...(exporting
          ? {
              licence_parts: l.parts.filter((p) => p.export_line && Number(p.qty) > 0).map((p) => ({ export_line: Number(p.export_line), qty: p.qty })),
              epcg_licence: l.epcg ? Number(l.epcg) : null,
            }
          : {}),
      })),
      charges: chargeRows.map(({ c }) => ({ item: Number(c.item), basis: c.basis, rate: c.rate || "0", ...(withGst && c.gst !== "" ? { gst_rate: c.gst } : {}) })),
      submit,
    };
    try {
      const saved = draftId
        ? await api<SalesOrder>(`v1/sales-orders/${draftId}/`, body, "PATCH")
        : await api<SalesOrder>(`v1/companies/${companyId}/sales-orders/`, body);
      announceSaved("sales_order_saved", { id: saved.id, name: saved.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${saved.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(saved.id);
        keepAt(saved.id);
      }
      setSavedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
      setBusy(false);
    } catch (err) {
      const kept = keptDraft(err);
      if (kept && !draftId) {
        setDraftId(kept);
        keepAt(kept);
      }
      if (!expired.caught(err)) setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
      setBusy(false);
    }
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save(false);
  };
  const itemOptions = items.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }));
  const owing = cust ? Number(cust.outstanding) : 0;

  return (
    <section className="page item-edit">
      {expired.popup}
      <PageHeader
        title={draftId && !order ? "Edit Sales Order" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : undefined}
        crumbs={[{ label: CRUMB, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printMenu(draftId, foreign)} disabled={!draftId} title={draftId ? undefined : "Save the order first; a draft prints with the DRAFT mark"} />
            <button type="submit" form="so-form" className={canSubmit ? "secondary" : undefined} disabled={busy}>
              Save
            </button>
            {canSubmit && (
              <button type="button" disabled={busy || !!partyHold.hold} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="so-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{cust?.name ?? "Pick a customer"}</p>
            <p className="item-sub">
              <b>{order?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {place && <span className="tag">{place.label}</span>}
            </p>
          </div>
          <HoldBanner companyId={companyId} {...partyHold} entry="sales order" />
          <ErrorNote error={error} />
          {warning && <p className="use-note">{warning}</p>}
          <Fold title="Customer and Dates" open summary={cust ? `${cust.name} · ${showDate(orderDate)}` : ""} required>
            <Fields>
              {/* Rows (Sidharth 2026-12-25 preview): Customer | Order Date; Salesman | Transporter | Delivery Date; Credit Term | Despatch From | PO No; PO Date on the right. */}
              <Field
                name="Customer"
                required
                span={2}
                note={
                  cust && (
                    <span className="small">
                      {[
                        cust.gstin ? `GSTIN ${cust.gstin}` : cust.gst_type_label,
                        `Outstanding ₹${money(owing)}`,
                        Number(cust.credit_limit) ? `limit ₹${money(cust.credit_limit)}` : "no credit limit",
                        ...(Number(cust.min_order_value) ? [`minimum order ₹${money(cust.min_order_value)} before GST`] : []),
                      ].join(" · ")}
                    </span>
                  )
                }
              >
                <Combobox
                  required
                  value={customer}
                  onChange={pickCustomer}
                  create={addCustomer}
                  placeholder="Type to search customers…"
                  options={customers
                    .filter((c) => c.is_active || String(c.id) === customer)
                    .map((c) => ({ value: String(c.id), label: c.name, hint: c.customer_number, mark: c.on_hold ? "On Hold" : undefined }))}
                  onType={findCustomers}
                />
              </Field>
              <Field name="Order Date" required>
                <input type="date" required value={orderDate} onChange={(e) => setOrderDate(e.target.value)} />
              </Field>
              <Field name="Salesman" hint={"From the customer; you can change it here"}>
                <Combobox
                  value={salesman}
                  onChange={setSalesman}
                  empty="None"
                  create={newSalesman}
                  onType={findSalesmen}
                  options={salesmen.filter((s) => s.is_active || String(s.id) === salesman).map((s) => ({ value: String(s.id), label: s.name }))}
                />
              </Field>
              <Field name="Transporter" hint={'From the customer; "By Customer" if the customer collects'}>
                <Combobox
                  value={transporter}
                  onChange={setTransporter}
                  empty="By Customer"
                  create={newTransporter}
                  onType={findTransporters}
                  options={transporters
                    .filter((t) => t.is_active || String(t.id) === transporter)
                    .map((t) => ({ value: String(t.id), label: t.name }))}
                />
              </Field>
              <Field name="Delivery Date" required>
                <input type="date" required value={delivery} min={orderDate} onChange={(e) => setDelivery(e.target.value)} />
              </Field>
              <Field name="Credit Term" hint={"From the customer; you can change it here"}>
                <Combobox
                  value={term}
                  onChange={setTerm}
                  empty="None"
                  create={newTerm}
                  options={terms.filter((t) => t.is_active || String(t.id) === term).map((t) => ({ value: String(t.id), label: t.name }))}
                />
              </Field>
              <Field name="Despatch" required hint={'Despatch from: a branch, or one area of it. "In Stock" counts only there.'}>
                <Combobox
                  required
                  value={despatch}
                  onChange={setDespatch}
                  options={(setup?.despatch ?? [])
                    .filter((d) => d.is_active || d.value === despatch)
                    .filter((d) => !setup?.branches.find((b) => b.id === d.branch)?.no_stock)
                    .map((d) => ({ value: d.value, label: d.label, hint: d.hint }))}
                />
              </Field>
              <Field name="PO No" hint="The customer's purchase order number">
                <input value={poNo} maxLength={60} onChange={(e) => setPoNo(e.target.value)} />
              </Field>
              <Field name="PO Date" place="right" hint="The date of the customer's purchase order">
                <input type="date" value={poDate} onChange={(e) => setPoDate(e.target.value)} />
              </Field>
            </Fields>
              {heldLines.length > 0 && (
                <div className="hold-note wide">
                  <span className="tag">Bill and Hold</span> <b>Set by the items</b>:{" "}
                  {heldLines.map((it) => `${it.name} (${it.item_number})`).join(", ")} {heldLines.length > 1 ? "are" : "is"} "Purchase for Customer (Bill
                  and Hold)", so this order is billed to the customer and kept at our factory as their own item (CA{" "}
                  {heldLines.map((it) => it.held_as).join(", ")}). No pick list; each Purchase Receipt makes the Delivery Note, the customer's Stock Receipt
                  and a draft Sales Invoice.
                </div>
              )}
              {((props.session.user.is_owner && cust?.group_company) || inPlace) && (
                <label className="check wide">
                  <input type="checkbox" checked={inPlace} onChange={(e) => setInPlace(e.target.checked)} />
                  <span>
                    <b>Goods Stay in Place</b>: sold to another company of our group at the same premises; nothing moves. Submit (Owner only) picks
                    the goods and makes the Delivery Note; the Sales Invoice's Submit makes and submits the other company's Purchase Order, Goods
                    Receipt (same bins, batches and bags) and Purchase Invoice.
                  </span>
                </label>
              )}

          </Fold>
          <Fold title="Addresses" open summary={[billBranch && `Bill from ${billBranch.name}`, shipAddr && `ship to ${shipAddr}`].filter(Boolean).join(" · ")}>
            <div className="address-cols">
              <div>
                <label>
                  Bill From
                  <Combobox
                    value={billFrom}
                    onChange={setBillFrom}
                    options={(setup?.branches ?? []).filter((b) => b.is_active || String(b.id) === billFrom).map((b) => ({ value: String(b.id), label: b.name }))}
                  />
                </label>
                <AddressBlock place={billBranch?.address_block} title={billBranch?.address_block?.title ?? setup?.company_name} />
              </div>
              <div>
                <label>
                  Customer Billing Address
                  <Combobox
                    value={billAddr}
                    onChange={setBillAddr}
                    empty={cust && cust.addresses.length ? undefined : "No address on the customer"}
                    options={(cust?.addresses ?? []).map((a) => ({ value: a.label, label: a.label }))}
                  />
                </label>
                {cust && <AddressBlock place={billPlace} title={cust.name} />}
              </div>
              <div>
                <label>
                  Ship To
                  <Combobox
                    value={shipAddr}
                    onChange={setShipAddr}
                    empty={cust && cust.addresses.length ? undefined : "No address on the customer"}
                    options={(cust?.addresses ?? []).map((a) => ({ value: a.label, label: a.label }))}
                  />
                </label>
                {cust && <AddressBlock place={cust.addresses.find((a) => a.label === shipAddr)} title={cust.name} />}
              </div>
              {exporting && (
                <div>
                  <label>
                    Notify Party
                    <Hint>The customer's address ticked "Notify" comes first; pick another of its addresses, or none to print "Same as consignee".</Hint>
                    <Combobox
                      value={notifyAddr}
                      onChange={setNotifyAddr}
                      empty="Same as consignee"
                      options={(cust?.addresses ?? []).map((a) => ({ value: a.label, label: a.label }))}
                    />
                  </label>
                  {notifyAddr && <AddressBlock place={cust?.addresses.find((a) => a.label === notifyAddr)} title={notifyAddr} />}
                </div>
              )}
            </div>
          </Fold>
          <Fold title="Customer Contacts" open summary={`${mailTo.length} to mail`}>
            <p className="small">Tick who gets the order confirmation by mail ("Email Customer" after Submit). Contacts are kept on the customer.</p>
            <ContactTicks
              title="Customer Contacts"
              contacts={cust?.contacts ?? []}
              ticked={mailTo}
              onTick={(id, on) => setMailTo((m) => (on ? [...m, id] : m.filter((x) => x !== id)))}
              empty={cust ? "This customer has no contacts yet." : "Pick the customer first."}
            />
          </Fold>
          <Fold title="Items" open summary={`${filled.length} ${filled.length === 1 ? "item" : "items"}`}>
            {!customer && <p className="small">Pick the customer first: the items sold to it are offered here.</p>}
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th className="num">Qty</th>
                    <th>Unit</th>
                    <th className="num">Rate {foreign ? currency : "₹"}</th>
                    <th className="num">Taxable {foreign ? currency : "₹"}</th>
                    <th className="num">GST %</th>
                    <th className="num">Amount {foreign ? currency : "₹"}</th>
                    <th className="num">In Stock</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => {
                    const it = items.find((x) => String(x.id) === l.item);
                    const w = worked.find((x) => x.line.key === l.key);
                    const u = it?.units.find((x) => String(x.unit) === l.unit);
                    const have = it && it.in_stock !== null && u ? Number(it.in_stock) / (Number(u.factor) || 1) : null;
                    const short = have !== null && Number(l.qty) > have;
                    const theirs = [it?.item_number, it?.customer_name && `Customer calls it "${it.customer_name}"`, it?.customer_code && `code ${it.customer_code}`, it?.hsn && `HSN ${it.hsn}`]
                      .filter(Boolean)
                      .join(" · ");
                    return (
                      <tr key={l.key}>
                        <td>{i + 1}</td>
                        <td className="po-item">
                          <Combobox value={l.item} onChange={(v) => change(l.key, { item: v })} placeholder="Type to search items…" ariaLabel={`Item ${i + 1}`} options={itemOptions} onType={findItems} create={mayAddMasters ? itemCreatable(() => undefined) : undefined} />
                          {theirs && <span className="small">{theirs}</span>}
                          {it && !it.maintain_stock && (
                            <>
                              <span className="tag">Not Sent</span>
                              <span className="small">Billed with the order's first invoice; kept by the supplier, so no pick list, delivery or e-way bill for it.</span>
                            </>
                          )}
                          {it?.held_as && <span className="tag">Bill and Hold</span>}
                          {l.item && (
                            <textarea
                              className="po-desc"
                              rows={Math.min(4, Math.max(1, l.description.split("\n").length))}
                              maxLength={5000}
                              aria-label={`Description ${i + 1}`}
                              placeholder="Description for the customer"
                              value={l.description}
                              onChange={(e) => change(l.key, { description: e.target.value })}
                            />
                          )}
                          {l.item && exporting && (
                            <ExportLicencePicker
                              n={i + 1}
                              itemId={l.item}
                              hsn={it?.hsn ?? ""}
                              qty={l.qty}
                              unitName={u?.name ?? ""}
                              parts={l.parts}
                              epcg={l.epcg}
                              advance={licences.advance}
                              epcgs={licences.epcg}
                              onChange={(parts, epcg) => change(l.key, { parts, epcg, licenceTyped: true })}
                            />
                          )}
                        </td>
                        <td className="num">
                          <input className="num" inputMode="decimal" aria-label={`Qty ${i + 1}`} value={l.qty} onChange={(e) => change(l.key, { qty: e.target.value })} />
                        </td>
                        <td className="po-unit">
                          {it && (
                            <Combobox
                              value={l.unit}
                              onChange={(v) => change(l.key, { unit: v })}
                              ariaLabel={`Unit ${i + 1}`}
                              options={it.units.map((x) => ({ value: String(x.unit), label: x.name }))}
                            />
                          )}
                        </td>
                        <td className="num">
                          <RateBox
                            label={`Rate ${i + 1}`}
                            value={l.rate}
                            locked={l.locked}
                            expired={l.locked && priceExpired(l.source)}
                            onChange={(v) => change(l.key, { rate: v, rateTyped: true, source: "" })}
                            why="This rate comes from the customer's own price or its price list. To change it, change the price list (Masters › Price Lists) or the customer's Item Prices."
                          />
                          <RateSource line={l} />
                        </td>
                        <td className="num">
                          {l.item ? money(w?.taxable ?? 0) : ""}
                          {l.item && w && w.discount > 0 && <div className="small">less {w.pct}%</div>}
                        </td>
                        <td className="num">{l.item ? gstOf(l) : ""}</td>
                        <td className="num">{l.item ? money((w?.taxable ?? 0) + (w?.tax ?? 0)) : ""}</td>
                        <td className={short ? "num error" : "num"} title={short ? "Not enough in stock at the Despatch From place" : undefined}>
                          {have === null ? (l.item && it && !it.maintain_stock ? "–" : "") : `${plainQty(have)} ${u?.name ?? ""}`}
                        </td>
                        <td>
                          {l.item && (
                            <button type="button" className="link danger" aria-label={`Remove line ${i + 1}`} onClick={() => remove(l.key)}>
                              ✕
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
                {filled.length > 0 && (
                  <tfoot>
                    <tr>
                      <td />
                      <td>
                        <b>Total</b>
                      </td>
                      <td colSpan={3} />
                      <td className="num">
                        <b>{money(itemsValue)}</b>
                      </td>
                      <td />
                      <td className="num">
                        <b>{money(round2(itemsValue + itemsTax))}</b>
                      </td>
                      <td colSpan={2} />
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          </Fold>
          {exporting && <ExportLicenceBoxes summary={licences.summary} />}
          {foreign && (
            <Fold title="Export Details" open summary={[currency, exportDetails.incoterm, exportDetails.port_of_discharge].filter(Boolean).join(" · ")}>
              <OrderExportBox
                currency={currency}
                rate={bookRate}
                onRate={setBookRate}
                details={exportDetails}
                onChange={(change) => setExportDetails((d) => ({ ...d, ...change }))}
              />
            </Fold>
          )}
          {!foreign && <Fold title="Charges" open={charges.length > 0} summary={chargeRows.length ? `${chargeRows.length} · ₹${money(chargesValue)}${withGst ? " + GST" : ""}` : "None"}>
            <p className="small">Freight, packing and other charges billed to the customer: service items ticked "Use as Sales Charge" in the Items master.</p>
            {charges.length > 0 && (
              <div className="table-scroll">
                <table className="grid po-lines po-charges">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Charge</th>
                      <th>Basis</th>
                      <th className="num">Rate</th>
                      <th className="num">Amount ₹</th>
                      {withGst && <th>GST %</th>}
                      {withGst && <th className="num">GST ₹</th>}
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {charges.map((c, i) => {
                      const row = chargeRows.find((r) => r.c.key === c.key);
                      const set = (patch: Partial<ChargeDraft>) =>
                        setCharges((cs) =>
                          cs.map((x) => {
                            if (x.key !== c.key) return x;
                            const next = { ...x, ...patch };
                            if ("item" in patch) next.gst = setup?.charge_items.find((k) => String(k.id) === patch.item)?.gst_rate ?? "";
                            return next;
                          }),
                        );
                      return (
                        <tr key={c.key}>
                          <td>{i + 1}</td>
                          <td className="po-item">
                            <Combobox
                              value={c.item}
                              onChange={(v) => set({ item: v })}
                              placeholder="Type to search charges…"
                              ariaLabel={`Charge ${i + 1}`}
                              create={newCharge}
                              options={(setup?.charge_items ?? []).map((k) => ({ value: String(k.id), label: k.name, hint: k.sac }))}
                            />
                          </td>
                          <td className="po-basis">
                            <Combobox value={c.basis} onChange={(v) => set({ basis: v })} ariaLabel={`Basis ${i + 1}`} options={BASES.map(([value, label]) => ({ value, label }))} />
                            {c.basis === "per_unit" && lineUnits.size > 1 && <span className="small error">Items are in different units.</span>}
                          </td>
                          <td className="num">
                            {c.basis === "fixed" ? (
                              "–"
                            ) : (
                              <input className="num" inputMode="decimal" aria-label={`Rate ${i + 1}`} value={c.rate} onChange={(e) => set({ rate: e.target.value })} />
                            )}
                          </td>
                          <td className="num">
                            {c.basis === "fixed" ? (
                              <input className="num" inputMode="decimal" aria-label={`Amount ${i + 1}`} value={c.rate} onChange={(e) => set({ rate: e.target.value })} />
                            ) : (
                              money(row?.amount ?? 0)
                            )}
                          </td>
                          {withGst && (
                            <td className="po-gst">
                              <Combobox
                                value={c.gst}
                                onChange={(v) => set({ gst: v })}
                                ariaLabel={`GST rate ${i + 1}`}
                                options={(setup?.gst_rates ?? []).map((r) => ({ value: r, label: r }))}
                              />
                            </td>
                          )}
                          {withGst && <td className="num">{money(row?.tax ?? 0)}</td>}
                          <td>
                            <button type="button" className="link danger" aria-label={`Remove charge ${i + 1}`} onClick={() => setCharges((cs) => cs.filter((x) => x.key !== c.key))}>
                              ✕
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <p>
              <button type="button" className="link" onClick={() => setCharges((cs) => [...cs, blankCharge()])}>
                + Add charge
              </button>
            </p>
          </Fold>}
          <Fold title="Terms and Notes" summary="Terms for the customer, internal note" open={!!(termsText || notes)}>
            <Fields>
              <Field name="Terms Set" span={2} hint={"The set of terms and conditions: from the customer (its own set), else the company's default. Picking a set brings its text."}>
                <Combobox
                  value={termsSet}
                  onChange={pickTerms}
                  empty="None"
                  placeholder="Type to search…"
                  create={newTerms}
                  options={(setup?.terms_sets ?? []).filter((t) => t.is_active || String(t.id) === termsSet).map((t) => ({ value: String(t.id), label: t.name }))}
                />
              </Field>
              <Field name="Terms" span={3} top hint={'The terms for the customer, printed on the order. Change them for this order if needed; a line ending in ":" prints as a heading.'}>
                <textarea
                  rows={8}
                  value={termsText}
                  onChange={(e) => {
                    setTermsText(e.target.value);
                    setTermsEdited(true);
                  }}
                  placeholder="Delivery, payment and other terms printed on the order"
                />
              </Field>
              <Field name="Note" span={3} top hint="An internal note for your own people; not printed.">
                <textarea rows={4} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="For your own people; not printed" />
              </Field>
            </Fields>
          </Fold>
        </div>
        <DocSide type="sales_order" id={draftId}>
          <TotalsPanel
            items={chargeRows.length ? itemsValue : undefined}
            charges={chargeRows.length ? chargesValue : undefined}
            discount={{ gross: itemsGross, amount: discountTotal, label: `Invoice Discount ${orderPct}%` }}
            taxable={taxable}
            cgst={interstate ? 0 : half}
            sgst={interstate ? 0 : tax - half}
            igst={interstate ? tax : 0}
            roundOff={rounded - exact}
            total={rounded}
            symbol={foreign ? `${currency} ` : undefined}
            note={!cust ? "" : !withGst ? "No GST: an export." : interstate ? "Customer in another state, so IGST." : "Same state as the customer, so CGST + SGST."}
            more={[
              ...(foreign && Number(bookRate) ? ([["In Rupees", `₹${money(inRupees(rounded))} at ${bookRate}`, ""]] as [string, string, string][]) : []),
              ...(cust && Number(cust.min_order_value)
                ? ([["Minimum Order", `₹${money(cust.min_order_value)}`, inRupees(itemsGross) < Number(cust.min_order_value) ? "error" : ""]] as [string, string, string][])
                : []),
            ]}
            warning={
              cust && Number(cust.min_order_value) && inRupees(itemsGross) < Number(cust.min_order_value)
                ? `Items come to ₹${money(inRupees(itemsGross))} before GST, below the customer's minimum. Submit will put the order On Hold and mail the customer and the salesman.`
                : ""
            }
          />
          <PaymentPanel term={chosenTerm} on="sales invoice" />
          {order && (
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="sales_order" id={order.id} stamp={JSON.stringify(order)} />
            </SidePanel>
          )}
        </DocSide>
      </form>
    </section>
  );
}

// The order's own page (read only) ------------------------------------------------------

function OrderView({ companyId, id, session }: { companyId: number; id: number; session: SignedIn }) {
  const can = (p: string) => session.permissions.includes(`sales.${p}`);
  const [order, setOrder] = useState<SalesOrder | null>(null);
  const partyHold = useHold(companyId, order?.status === "draft" ? order.customer : null);
  // Follow-on drafts already saved ("Open Saved Draft"): an advance receipt against the order.
  const drafts = useSavedDrafts(companyId, "sales_order", order && order.status !== "draft" ? order.id : null, order);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [closingAll, setClosingAll] = useState(false);
  const [pickAsk, setPickAsk] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [mailing, setMailing] = useState(false);
  const [mailed, setMailed] = useState("");
  const { terms } = useCreditTerms();
  const reload = useCallback(() => {
    api<SalesOrder>(`v1/sales-orders/${id}/`)
      .then(setOrder)
      .catch((err) => setError(err));
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("sales_order_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const expired = useExpiredPrices();
  const act = async (path: string, body: object = {}) => {
    setError("");
    try {
      const done = await api<SalesOrder>(`v1/sales-orders/${id}/${path}/`, body);
      setOrder(done);
      setCancelling(false);
      announceSaved("sales_order_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      if (!expired.caught(err)) setError(err);
    }
  };
  if (!order)
    return (
      <section className="page">
        <PageHeader title="Sales Order" crumbs={[{ label: CRUMB, href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = order.status === "draft";
  const viewFc = (order.order_currency ?? "INR") !== "INR";
  const held = order.status === "on_hold";
  const open = order.status === "ordered" || order.status === "part_delivered";
  const picks = order.pick_lists ?? [];
  // The list still holding stock for the order (open or picked); a delivered one is done.
  const livePick = [...picks].reverse().find((p) => p.status === "open" || p.status === "picked");
  const notes = (order.delivery_notes ?? []).filter((n) => n.status !== "cancelled");
  const lastNote = notes[notes.length - 1];
  const makeNote =
    livePick?.status === "picked" && can("create")
      ? () => makeInvoiceFromPick(companyId, livePick.id).catch((err) => setError(err))
      : null;
  const pickHref = (pid: number) => `#/companies/${companyId}/pick-lists?view=${pid}`;
  const poHref = (pid: number) => `#/companies/${companyId}/purchase-orders?view=${pid}`;
  const pos = (order.purchase_orders ?? []).filter((p) => p.status !== "cancelled");
  const stHref = (tid: number) => `#/companies/${companyId}/stock-transfers?view=${tid}`;
  const moHref = (mid: number) => `#/companies/${companyId}/manufacturing-orders?view=${mid}`;
  const mrHref = (rid: number) => `#/companies/${companyId}/material-requests?view=${rid}`;
  const sts = (order.stock_transfers ?? []).filter((t) => t.status !== "cancelled");
  const shortages = (order.shortages ?? []).filter((n) => n.action !== "ok" || Number(n.from_stock ?? 0) > 0);
  const planned = (order.shortages ?? []).length > 0;
  // Only "Not Sent" lines left: the note (nothing moves) and the draft invoice at once (2026-12-10).
  const billNotSent = async () => {
    setError("");
    try {
      const made = await api<{ invoice: number }>(`v1/sales-orders/${order.id}/bill-not-sent/`, {});
      openTab(`#/companies/${companyId}/sales-invoices?view=${made.invoice}`);
    } catch (err) {
      setError(err);
    }
  };
  const planShort = async () => {
    setError("");
    try {
      await api(`v1/sales-orders/${order.id}/plan/`, {});
      reload();
    } catch (err) {
      setError(err);
    }
  };
  const makePick = async () => {
    setError("");
    // Short lines: ask first, e.g. the customer agreed to a part despatch (Sidharth, 2026-12-08).
    if (order.waiting_for_stock && !pickAsk) {
      setPickAsk(true);
      return;
    }
    setPickAsk(false);
    try {
      const made = await api<PickBrief>(`v1/sales-orders/${order.id}/pick-list/`, {});
      openTab(pickHref(made.id));
      reload();
    } catch (err) {
      setError(err);
    }
  };
  const canCancel = can("cancel") && (draft || held || order.status === "ordered");
  const sumOf = (rows: { taxable?: string; amount: string }[] | undefined, key: "taxable" | "amount") =>
    round2((rows ?? []).reduce((s, r) => s + Number(r[key] ?? 0), 0));
  const facts: [string, string][] = [
    ["Customer", order.customer_name],
    ["Customer GSTIN", order.customer_gstin],
    ["Order Date", showDate(order.order_date)],
    ["Delivery Date", showDate(order.delivery_date)],
    ["Despatch From", order.despatch_from],
    ["Salesman", order.salesman_name],
    ["Credit Term", order.credit_term_name],
    ["Transporter", order.transporter_name],
    ["Customer's PO No", order.customer_po_no],
    ["Customer's PO Date", showDate(order.customer_po_date)],
    ["Bill and Hold", order.bill_and_hold ? "Yes: kept at our factory as the customer's own item" : ""],
    ["Goods Stay in Place", order.in_place ? "Yes: sold to our group company at the same premises; nothing moves" : ""],
    ["Made By", order.created_by_name],
  ];
  return (
    <section className="page">
      {expired.popup}
      <PageHeader
        title={order.number ? `Sales Order ${order.number}` : "Sales Order (draft)"}
        sub={
          order.number && order.submitted_at
            ? `Submitted as ${order.number} on ${showDate(order.submitted_at.slice(0, 10))} at ${new Date(order.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: CRUMB, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${order.id}`)}>
                Edit
              </button>
            )}
            {can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=copy-${order.id}`)}>
                Duplicate
              </button>
            )}
            {canCancel && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel order
              </button>
            )}
            {can("submit") && open && !closingAll && (order.lines ?? []).some((l) => l.stock && Number(l.pending_qty) > 0) && (
              <button type="button" className="link danger" onClick={() => setClosingAll(true)} title="Close every line still to go, with one reason">
                Close Order…
              </button>
            )}
            {can("submit") && (open || held) && !mailing && (
              <button type="button" className="link" onClick={() => setMailing(true)}>
                Email Customer
              </button>
            )}
            <ActionsMenu label="Print" items={printMenu(order.id, viewFc)} />
            {held && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${order.id}`)}>
                Edit Order
              </button>
            )}
            {held && can("cancel") && (
              <button type="button" onClick={() => act("release")} title="Accept the order as it is, below the minimum">
                Release Hold
              </button>
            )}
            {draft && can("submit") && (
              <button type="button" disabled={!!partyHold.hold} onClick={() => act("submit")}>
                Submit
              </button>
            )}
            {open && order.bill_and_hold && can("submit") && (
              <button
                type="button"
                className="link"
                onClick={() => act("bill-and-hold")}
                title="Bill and hold what we have of the order's items now, if a Purchase Receipt could not"
              >
                Bill and Hold Now
              </button>
            )}
            {open && !order.bill_and_hold && (
              <ActionsMenu
                label="Create"
                main
                items={([] as MenuItem[]).concat(nextDocs(livePick || !can("create") ? null : makePick, makeNote, can("submit") ? planShort : null, can("submit") && (order.bill_not_sent || order.not_sent_draft) ? billNotSent : null).map((item) => {
                  // A pick list still being picked, or a delivery note saved as a draft, is opened
                  // rather than a second one started (Sidharth, 2026-11-28).
                  const draftNote = notes.find((n) => n.status === "draft");
                  if (item.label === "Pick List" && livePick?.status === "open")
                    return { label: "Open Saved Draft: Pick List", onClick: () => openTab(pickHref(livePick.id)) };
                  if (item.label === "Sales Invoice" && draftNote && makeNote)
                    return { label: "Open Saved Draft: Sales Invoice", onClick: makeNote };
                  if (item.label === "Sales Invoice" && order.not_sent_draft)
                    return { label: "Open Saved Draft: Sales Invoice", onClick: () => openTab(`#/companies/${companyId}/sales-invoices?view=${order.not_sent_draft}`) };
                  return item;
                }),
                  // An advance against the order (preview order-advances/2): for those who make receipts.
                  session.user.is_owner || session.permissions.includes("accounts.create")
                    ? [
                        draftOr(companyId, drafts, "receipt", {
                          label: "Advance Receipt",
                          onClick: () => openTab(`#/companies/${companyId}/receipts?form=new&customer=${order.customer}&order=${order.id}`),
                        }),
                      ]
                    : [],
                )}
              />
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{order.customer_name}</p>
            <p className="item-sub">
              <b>{order.number || "Number given on Submit"}</b>
              <span className={pillClass(order.status)}>{order.status_label}</span>
              {order.waiting_for_stock && <span className="pill warn">Waiting for Stock</span>}
              <span className="tag">{order.despatch_from}</span>
              {order.bill_and_hold && <span className="tag">Bill and Hold</span>}
              {order.in_place && <span className="tag">Goods Stay in Place</span>}
            </p>
          </div>
          {order.status === "cancelled" && <p className="use-note">Cancelled: {order.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this order cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Customer withdrew the order" />
              </label>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the order
                </button>
                <button type="button" className="link danger" onClick={() => act("cancel", { reason })}>
                  Cancel order
                </button>
              </div>
            </div>
          )}
          <HoldBanner companyId={companyId} {...partyHold} entry="sales order" />
          <ErrorNote error={error} />
          {held && order.hold && <HoldNote order={order} hold={order.hold} />}
          {!held && order.hold?.ended && (
            <p className="use-note">
              Was on hold below the minimum order value of ₹{money(order.hold.minimum)}. {order.hold.ended}
              {order.hold.ended_at ? ` on ${showDate(order.hold.ended_at.slice(0, 10))}.` : "."}
            </p>
          )}
          {order.waiting_for_stock && !livePick && (
            <div className="use-note pick-note waiting-note">
              <span>
                <b>Waiting for Stock</b>
                <span className="waiting-sub">
                  No pick list yet. It is made by itself when a Goods Receipt or Stock Transfer brings in the rest.
                </span>
              </span>
              {order.stock_cover && (
                <span className="cover-pill">
                  {order.stock_cover.in_stock} of {order.stock_cover.items} items in stock
                </span>
              )}
            </div>
          )}
          {pickAsk && (
            <div className="use-note no-print">
              <span>
                <b>
                  {order.stock_cover ? `${order.stock_cover.in_stock} of ${order.stock_cover.items} items in stock. ` : ""}Make a pick list for
                  what is in stock?
                </b>{" "}
                The rest waits and gets its own pick list when it comes in.
              </span>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setPickAsk(false)}>
                  Keep Waiting
                </button>
                <button type="button" onClick={makePick}>
                  Make Pick List
                </button>
              </div>
            </div>
          )}
          {livePick && (
            <div className={livePick.all_in ? "use-note pick-note all-in" : "use-note pick-note"}>
              <span>
                <b>
                  Pick List{" "}
                  <a href={pickHref(livePick.id)}>
                    {livePick.number}
                  </a>{" "}
                  {livePick.status === "picked" ? "picked." : "to be picked."}
                </b>{" "}
                {livePick.despatch_from !== order.despatch_from && `From ${livePick.despatch_from}. `}
                {livePick.all_in ? "All items in stock." : livePick.text.replace(/^Not all in stock: /, "")}
              </span>
              <button type="button" className="link" onClick={() => openTab(pickHref(livePick.id))}>
                Open Pick List
              </button>
            </div>
          )}
          {pos
            .filter((p) => (p.no_rate ?? []).length > 0)
            .map((p) => (
              <div key={`no-rate-${p.id}`} className="use-note pick-note no-rate-note">
                <span>
                  <b>Rate Missing on Purchase Order</b>
                  <span className="waiting-sub">
                    The draft order to {p.supplier_name} has no rate for {(p.no_rate ?? []).join(", ")}. It cannot be
                    submitted until the rate is put in, or the supplier's price is set for{" "}
                    {(p.no_rate ?? []).length === 1 ? "it" : "them"}.
                  </span>
                </span>
                <button type="button" className="link" onClick={() => openTab(poHref(p.id))}>
                  Open Purchase Order
                </button>
              </div>
            ))}
          {!draft && order.status !== "cancelled" && shortages.length > 0 && (
            <ShortageTable shortages={shortages} poHref={poHref} moHref={moHref} mrHref={mrHref} stHref={stHref} />
          )}
          {!draft && order.status !== "cancelled" && (
            <div className="doc-counts no-print" aria-label="Documents made from this order">
              <a className={picks.length ? "" : "none"} href={livePick ? pickHref(livePick.id) : `#/companies/${companyId}/pick-lists`}>
                <b>{picks.filter((p) => p.status !== "cancelled").length}</b> Pick List
              </a>
              <a
                className={notes.length ? "" : "none"}
                href={notes.length === 1 && lastNote ? `${deliveryBase(companyId)}?view=${lastNote.id}` : deliveryBase(companyId)}
              >
                <b>{notes.length}</b> {notes.length === 1 ? "Delivery Note" : "Delivery Notes"}
              </a>
              <a
                className={pos.length ? "" : "none"}
                href={pos.length === 1 ? poHref(pos[0].id) : `#/companies/${companyId}/purchase-orders`}
                title={pos.map((p) => `${p.number || "Draft"} · ${p.supplier_name} · ${p.status_label}`).join("\n")}
              >
                <b>{pos.length}</b> {pos.length === 1 ? "Purchase Order" : "Purchase Orders"}
              </a>
              <a
                className={sts.length ? "" : "none"}
                href={sts.length === 1 ? stHref(sts[0].id) : `#/companies/${companyId}/stock-transfers`}
                title={sts.map((t) => `${t.number || "Draft"} · from ${t.from_branch_name} · ${t.status_label}`).join("\n")}
              >
                <b>{sts.length}</b> {sts.length === 1 ? "Stock Transfer" : "Stock Transfers"}
              </a>
              <span className="none">
                <b>0</b> Mfg Orders
              </span>
              <span className="none">
                <b>0</b> Invoices
              </span>
            </div>
          )}
          {order.credit_warning && <p className="use-note">{order.credit_warning}</p>}
          {mailed && <p className="use-note">{mailed}</p>}
          {mailing && (
            <OrderMail
              orderId={order.id}
              path="sales-orders"
              title="Email Customer"
              onClose={() => setMailing(false)}
              onSent={(to) => {
                setMailing(false);
                setMailed(`Order mailed to ${to.join(", ")}. A copy is in the order's Activity.`);
                setFiles((n) => n + 1);
              }}
            />
          )}
          <Fold title="Customer and Dates" open>
            <dl className="kv">
              {facts
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
          </Fold>
          <Fold title="Addresses" open>
            <div className="address-cols">
              <div>
                <div className="fact-label">Bill From</div>
                <AddressBlock place={order.addresses?.bill_from} title={order.addresses?.bill_from?.title ?? order.addresses?.bill_from?.name} />
              </div>
              <div>
                <div className="fact-label">Customer Billing Address</div>
                <AddressBlock place={order.addresses?.customer.address ? order.addresses.customer : null} title={order.customer_name} />
              </div>
              <div>
                <div className="fact-label">Ship To</div>
                <AddressBlock place={order.addresses?.ship_to} title={order.customer_name} />
              </div>
              {order.notify_address?.label && (
                <div>
                  <div className="fact-label">Notify Party</div>
                  <AddressBlock place={order.notify_address as Place} title={order.notify_address.label} />
                </div>
              )}
            </div>
          </Fold>
          <Fold title="Customer Contacts" open>
            {(order.mail_contacts ?? []).length === 0 ? (
              <p className="small">Nobody is ticked to get this order by mail.</p>
            ) : (
              <table className="grid">
                <thead>
                  <tr>
                    <th>Send To</th>
                    <th>Designation</th>
                    <th>Email</th>
                    <th>Phone</th>
                  </tr>
                </thead>
                <tbody>
                  {(order.mail_contacts ?? []).map((c) => (
                    <tr key={c.id}>
                      <td>{c.name}</td>
                      <td>{c.designation}</td>
                      <td>{c.email}</td>
                      <td>{c.phone}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Fold>
          <Fold title="Items" open>
            <div className="table-scroll">
              <table className="grid">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th>HSN</th>
                    <th className="num">Qty</th>
                    <th>Unit</th>
                    <th className="num">Rate {viewFc ? order.order_currency : "₹"}</th>
                    <th className="num">Taxable ₹</th>
                    <th className="num">GST %</th>
                    <th className="num">Amount ₹</th>
                    {order.status !== "cancelled" && <th className="num">In Stock</th>}
                    {order.waiting_for_stock && <th className="num">Free Now</th>}
                    {planned && order.status !== "cancelled" && <th className="num">Expected</th>}
                    {planned && order.status !== "cancelled" && <th>Covered By</th>}
                  </tr>
                </thead>
                <tbody>
                  {(order.lines ?? []).map((l, i) => {
                    const short = l.in_stock !== undefined && l.stock && Number(l.pending_qty) > Number(l.in_stock);
                    return (
                      <tr key={l.id}>
                        <td>{i + 1}</td>
                        <td>
                          <ItemLink id={l.item} name={l.item_name} />
                          {l.closed_at && <span className="pill closed-mark">Closed</span>}
                          {!l.stock && <span className="tag" title="Billed with the order's first invoice; never picked or sent">Not Sent</span>}
                          <div className="small">{[l.item_number, l.customer_code && `code ${l.customer_code}`].filter(Boolean).join(" · ")}</div>
                          {l.description && <div className="line-desc">{l.description}</div>}
                          <LineLicenceNote line={l} unitName={l.unit_name} />
                        </td>
                        <td>{l.hsn}</td>
                        <td className="num">{l.qty}</td>
                        <td>{l.unit_name}</td>
                        <td className="num">
                          {viewFc ? l.fc_rate : rateText(l.rate)}
                          {viewFc && <div className="small">₹{rateText(l.rate)} at {order.exchange_rate}</div>}
                          {l.rate_source && <div className={priceExpired(l.rate_source) ? "small rate-from expired" : "small"}>{l.rate_source}</div>}
                        </td>
                        <td className="num">
                          {money(l.taxable)}
                          {Number(l.discount) > 0 && <div className="small">less {l.discount_pct}%</div>}
                        </td>
                        <td className="num">{l.gst_rate}</td>
                        <td className="num">{money(l.amount)}</td>
                        {order.status !== "cancelled" && <td className={short ? "num error" : "num"}>{l.stock ? `${l.in_stock ?? ""} ${l.unit_name}` : "–"}</td>}
                        {order.waiting_for_stock && (
                          <td className={l.free_now !== undefined && Number(l.free_now) < Number(l.pending_qty) ? "num error" : "num"}>
                            {l.free_now !== undefined ? `${l.free_now} ${l.unit_name}` : "–"}
                          </td>
                        )}
                        {planned && order.status !== "cancelled" && (
                          <td className={l.cover && l.cover.kind !== "ok" ? "num error" : "num"}>{l.expected ?? "–"}</td>
                        )}
                        {planned && order.status !== "cancelled" && (
                          <td>
                            {l.cover &&
                              (l.cover.transfer ? (
                                <a className="pill on" href={stHref(l.cover.transfer)} title={l.cover.supplier}>
                                  {l.cover.text}
                                </a>
                              ) : l.cover.mo ? (
                                <a className="pill on" href={moHref(l.cover.mo)}>
                                  {l.cover.text}
                                </a>
                              ) : l.cover.order ? (
                                <a className="pill on" href={poHref(l.cover.order)} title={l.cover.supplier}>
                                  {l.cover.text}
                                </a>
                              ) : (
                                <span className={l.cover.kind === "ok" ? "pill" : "pill warn"}>{l.cover.text}</span>
                              ))}
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <td />
                    <td>
                      <b>Total</b>
                    </td>
                    <td colSpan={4} />
                    <td className="num">
                      <b>{money(sumOf(order.lines, "taxable"))}</b>
                    </td>
                    <td />
                    <td className="num">
                      <b>{money(sumOf(order.lines, "amount"))}</b>
                    </td>
                    {order.status !== "cancelled" && <td />}
                    {planned && order.status !== "cancelled" && <td colSpan={2} />}
                  </tr>
                </tfoot>
              </table>
            </div>
          </Fold>
          {order.export_licences && <ExportLicenceBoxes summary={order.export_licences} />}
          {viewFc && (
            <Fold title="Export Details" open>
              <SideRows rows={[...orderExportRows(order.order_currency ?? "", order.exchange_rate ?? null, order.export_details ?? {}), ["Total", `${order.order_currency} ${money(order.fc_total ?? 0)}`]]} />
            </Fold>
          )}
          {!draft && order.status !== "cancelled" && (order.lines ?? []).some((l) => l.stock) && (
            <DeliveredBox
              order={order}
              companyId={companyId}
              canClose={can("submit")}
              closingAll={closingAll}
              onStopAll={() => setClosingAll(false)}
              onDone={setOrder}
            />
          )}
          {!!order.charges?.length && (
            <Fold title="Charges" open>
              <div className="table-scroll">
                <table className="grid">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Charge</th>
                      <th>SAC</th>
                      <th>Basis</th>
                      <th className="num">Rate</th>
                      <th className="num">Amount ₹</th>
                      <th className="num">GST %</th>
                      <th className="num">GST ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {order.charges.map((c, i) => (
                      <tr key={c.id}>
                        <td>{i + 1}</td>
                        <td>
                          <ItemLink id={c.item} name={c.item_name} />
                        </td>
                        <td>{c.sac}</td>
                        <td>{c.basis_label}</td>
                        <td className="num">{c.basis === "fixed" ? "" : c.basis === "percent" ? `${c.rate}%` : c.rate}</td>
                        <td className="num">{money(c.amount)}</td>
                        <td className="num">{c.gst_rate}</td>
                        <td className="num">{money(Number(c.cgst) + Number(c.sgst) + Number(c.igst))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Fold>
          )}
          {(order.terms || order.notes) && (
            <Fold title="Terms and Notes" open>
              {order.terms && (
                <div>
                  <b className="fact-label">Terms for the Customer{order.terms_set_name ? ` (from "${order.terms_set_name}")` : ""}</b>
                  <TermsText text={order.terms} />
                </div>
              )}
              {order.notes && (
                <div className="no-print">
                  <b className="fact-label">Internal Note</b>
                  <p className="pre">{order.notes}</p>
                </div>
              )}
            </Fold>
          )}
          <Connections companyId={companyId} kind="sales_order" id={order.id} stamp={order.status} />
        </div>
        <DocSide type="sales_order" id={order.id} onChange={() => setFiles((n) => n + 1)}>
          <TotalsPanel
            items={order.charges?.length ? sumOf(order.lines, "taxable") : undefined}
            charges={order.charges?.length ? sumOf(order.charges, "amount") : undefined}
            discount={{
              gross: sumOf(order.lines, "taxable") + Number(order.discount_total || 0),
              amount: Number(order.discount_total || 0),
              label: `Invoice Discount${order.discount_pcts?.length === 1 ? ` ${order.discount_pcts[0]}%` : ""}`,
            }}
            taxable={Number(order.taxable_total)}
            cgst={Number(order.cgst_total)}
            sgst={Number(order.sgst_total)}
            igst={Number(order.igst_total)}
            roundOff={Number(order.round_off)}
            total={Number(order.total)}
            note=""
            more={
              held && order.hold
                ? [["Minimum Order", `₹${money(order.hold.minimum)}`, "error"]]
                : undefined
            }
          />
          <PaymentPanel term={terms.find((t) => t.id === order.credit_term)} on="sales invoice" />
          {order.advances && (order.advances.rows.length > 0 || order.advances.advance_due) && <AdvancesPanel companyId={companyId} a={order.advances} />}
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="sales_order" id={order.id} stamp={JSON.stringify(order) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}

/** Why the order is On Hold, who was mailed, and how the hold ends (Sidharth,
 * 2026-11-25, preview mockups/sales/20b). */
function HoldNote({ order, hold }: { order: SalesOrder; hold: Hold }) {
  const short = Number(hold.minimum) - Number(hold.value);
  return (
    <div className="use-note hold-note">
      <p>
        <b>On Hold: below the minimum order value.</b> The order value before GST is ₹{money(hold.value)}; {order.customer_name}'s minimum is ₹
        {money(hold.minimum)} (short by ₹{money(short)}).
      </p>
      {hold.mailed_to.length ? (
        <p>Mailed on Submit to {hold.mailed_to.join(", ")}, with this order's PDF.</p>
      ) : (
        <p className="error">Not mailed: {hold.mail_error} Use "Email Customer" to send the hold mail by hand.</p>
      )}
      <p>
        No pick list or purchase orders are made, and the order is left out of the Stock Check, until the hold ends: change the order with "Edit Order" and
        submit again once it reaches ₹{money(hold.minimum)}, or "Release Hold" to accept it as it is.
      </p>
    </div>
  );
}

type CloseEffects = {
  lines: { id: number; position: number; item_name: string; pending: string; unit_name: string }[];
  pick_lists: { id: number; number: string; status: string; page: string; rows: { item_name: string; qty: string; unit_name: string; place: string }[] }[];
  drafts: { kind: string; kind_label: string; id: number; number: string; page: string }[];
};

/** Asks why the rest will not be sent and shows first what closing does
 * (Sidharth, 2026-12-08, preview mockups/so-line-close/1): the balance stops
 * counting as wanted, pick lists let go of its stock, and drafts made from the
 * order are listed with links to cut or cancel by hand (never changed here). */
function ClosePanel({ companyId, path, label, onClose, onCancel }: { companyId: number; path: string; label: string; onClose: (reason: string) => void; onCancel: () => void }) {
  const [reason, setReason] = useState("");
  const [effects, setEffects] = useState<CloseEffects | null>(null);
  const [error, setError] = useState<unknown>("");
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => box.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }), []);
  useEffect(() => {
    api<CloseEffects>(path)
      .then(setEffects)
      .catch(setError);
  }, [path]);
  const href = (page: string, id: number) => `#/companies/${companyId}/${page}?view=${id}`;
  const link = (page: string, id: number, text: string) => (
    <a
      href={href(page, id)}
      onClick={(e) => {
        if (e.ctrlKey || e.metaKey) return;
        e.preventDefault();
        openNewTab(href(page, id));
      }}
    >
      {text}
    </a>
  );
  return (
    <div className="close-line no-print" ref={box}>
      <ErrorNote error={error} />
      <label>
        <b>Why will the rest not be sent?</b>
        <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Customer reduced the order" />
      </label>
      {effects && (
        <div className="use-note">
          <b>What closing does</b>
          <ul>
            {effects.lines.map((l) => (
              <li key={l.id}>
                Line {l.position} {l.item_name}: {l.pending} {l.unit_name} stops counting as wanted (Stock Check, reorder and picking leave it out).
              </li>
            ))}
            {effects.pick_lists.map((p) => (
              <li key={p.id}>
                Pick list {link(p.page, p.id, p.number)} ({p.status === "picked" ? "picked: put the goods back" : "open"}) drops{" "}
                {p.rows.map((r) => `${r.qty} ${r.unit_name} ${r.item_name} in ${r.place}`).join(", ")}, so that stock is free again. A list left with nothing to
                pick for the order is cancelled.
              </li>
            ))}
            {effects.drafts.map((d) => (
              <li key={`${d.kind}-${d.id}`}>
                Draft {d.kind_label} {link(d.page, d.id, d.number)} was made from this order for this item. It is not changed; check it and cut or cancel it.
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="buttons">
        <button type="button" className="link" onClick={onCancel}>
          Keep It Open
        </button>
        <button type="button" className="link danger" disabled={!effects} onClick={() => onClose(reason)}>
          {label}
        </button>
      </div>
    </div>
  );
}

/** "Delivered" box on a submitted order: ordered, delivered and pending per stock
 * line, with "Close Line" for a balance that will not be sent (with a reason) and
 * "Reopen Line"; "Close Order…" closes every pending line at once. Deliveries come
 * with the Delivery Note. */
function DeliveredBox({
  order,
  companyId,
  canClose,
  closingAll,
  onStopAll,
  onDone,
}: {
  order: SalesOrder;
  companyId: number;
  canClose: boolean;
  closingAll: boolean;
  onStopAll: () => void;
  onDone: (o: SalesOrder) => void;
}) {
  const [closing, setClosing] = useState<number | null>(null);
  const [error, setError] = useState<unknown>("");
  const lines = (order.lines ?? []).filter((l) => l.stock);
  const act = async (path: string, body: object) => {
    setError("");
    try {
      const done = await api<SalesOrder>(path, body);
      setClosing(null);
      onStopAll();
      onDone(done);
      announceSaved("sales_order_saved", { id: order.id, name: done.number });
    } catch (err) {
      setError(err);
    }
  };
  const linePath = (line: number) => `v1/sales-orders/${order.id}/lines/${line}/close/`;
  const state = (l: Line): [string, string] => {
    const sent = Number(l.delivered_qty);
    const want = Number(l.qty);
    if (l.closed_at) return [`Closed · ${plainQty(Math.max(want - sent, 0))} ${l.unit_name} not going`, "pill"];
    if (sent >= want) return ["Delivered", "pill on"];
    if (sent === 0) return ["Not delivered", "pill bad"];
    return [`${plainQty(want - sent)} ${l.unit_name} to go`, "pill warn"];
  };
  const pending = lines.filter((l) => Number(l.pending_qty) > 0).length;
  return (
    <Fold title="Delivered" open summary={pending ? `${pending} line${pending > 1 ? "s" : ""} still to go` : "Nothing pending"}>
      <ErrorNote error={error} />
      {closingAll && (
        <ClosePanel
          companyId={companyId}
          path={`v1/sales-orders/${order.id}/close/`}
          label="Close Order"
          onCancel={onStopAll}
          onClose={(reason) => act(`v1/sales-orders/${order.id}/close/`, { reason })}
        />
      )}
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>#</th>
              <th>Item</th>
              <th className="num">Ordered</th>
              <th className="num">Delivered</th>
              <th className="num">Pending</th>
              <th>Status</th>
              <th className="no-print" />
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => {
              const [label, look] = state(l);
              return (
                <tr key={l.id}>
                  <td>{order.lines!.indexOf(l) + 1}</td>
                  <td>
                    <ItemLink id={l.item} name={l.item_name} />
                    {(l.not_sent_notes ?? []).map((t) => (
                      <div key={t} className="line-desc">
                        {t}
                      </div>
                    ))}
                    {l.closed_at && (
                      <div className="line-desc">
                        Closed by {l.closed_by_name} on {shortDate(l.closed_at.slice(0, 10))}: {l.close_reason}
                      </div>
                    )}
                    {closing === l.id && (
                      <ClosePanel
                        companyId={companyId}
                        path={linePath(l.id)}
                        label="Close Line"
                        onCancel={() => setClosing(null)}
                        onClose={(reason) => act(linePath(l.id), { reason })}
                      />
                    )}
                  </td>
                  <td className="num">
                    {l.qty} {l.unit_name}
                  </td>
                  <td className="num">
                    {l.delivered_qty} {l.unit_name}
                  </td>
                  <td className="num">{l.pending_qty === "0" ? "0" : `${l.pending_qty} ${l.unit_name}`}</td>
                  <td>
                    <span className={look}>{label}</span>
                  </td>
                  <td className="num no-print">
                    {canClose && Number(l.pending_qty) > 0 && closing !== l.id && (
                      <button type="button" className="link danger" onClick={() => setClosing(l.id)}>
                        Close Line
                      </button>
                    )}
                    {canClose && l.closed_at && (
                      <button type="button" className="link" onClick={() => act(linePath(l.id), { reopen: true })}>
                        Reopen Line
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Fold>
  );
}
