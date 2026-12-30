import { ItemLink } from "./ItemLink";
import { useCallback, useEffect, useRef, useState } from "react";
import { HoldBanner, useHold } from "./HoldBanner";
import { useTransporterSearch } from "./Shipments";
import { StockEntries } from "./StockEntries";
import { api, type SignedIn, API_ROOT } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { money, rateText } from "./Companies";
import { announceSaved, canAddMasters, closeThisTab, creatable, useCreated } from "./Create";
import { ErrorNote, SaveErrorPopup } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { LedgerPosting, MissingLedgersPopup, missingLedgersOf, type MissingLedgers } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { makeCreditNote } from "./CreditNotes";
import { TotalsPanel } from "./PurchaseOrders";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { HeldMail } from "./SupplierMail";
import { ExportCountedBox, LineLicenceNote, type ExportCountedRow, type LineLicences } from "./ExportLicences";
import { FoldAllBoxes } from "./FoldAll";
import { GoodsGoingOut, goodsBody, goodsValueOf, ProblemsPopup, type GoodsValue, type Note, type Problem } from "./DeliveryNotes";
import { ApiError } from "./api";
import { InvoicePalletLoad, type InvoiceLoad } from "./PalletLoad";
import { useItemSearch } from "./ItemSearch";
import { Hint } from "./Hint";
import { OrderAdvancesBox, advancesBody, type AdvanceBox } from "./OrderAdvances";

/** Entry > Sales > Sales Invoice: the tax invoice for one or more submitted delivery notes of a
 * customer (Sidharth, 2026-11-20, previews 14a/14b in mockups/sales). Quantities are what the notes
 * sent; rates, charges and the credit term are the orders' and cannot change here. Submit books the
 * sale and moves the notes' cost to Cost of Goods Sold. The e-invoice and e-way bill numbers come
 * from the portal for now (typed in, or read from the portal's file). The shipment (transporter,
 * docket, dispatch date, freight) is entered here too and its tracking shows here and on the list
 * (Sidharth, 2026-12-01, previews mockups/shipment-tracking; the Shipments screen is gone). */

type Line = {
  id: number;
  position: number;
  item: number;
  item_name: string;
  item_number?: string;
  /** Billed but never sent: an item kept out of stock, e.g. a printing cylinder (Sidharth, 2026-12-10). */
  not_sent?: boolean;
  hsn: string;
  unit_name: string;
  qty: string;
  rate: string;
  note_number: string;
  rate_source: string;
  /** The order line's Invoice Discount and its amount; taxable is after it. */
  discount_pct?: string;
  discount?: string;
  taxable: string;
  gst_rate: string;
  amount: string;
  cost: string;
} & LineLicences;
/** Export Details of an overseas customer's invoice (Sidharth, 2026-12-09, preview
 * mockups/so-export-licence/6): they post nothing; the shipping bill, typed after
 * Submit, makes the export count on the licences. */
type ExportDetails = {
  currency: string;
  rate: string;
  terms: string;
  port_of_loading: string;
  port_of_discharge: string;
  freight: string;
  insurance: string;
  shipping_bill_no: string;
  shipping_bill_date: string | null;
  value_fc: string | null;
  fob_fc: string | null;
  fob_inr: string | null;
  country: string;
  /** The "Shipment" box (Sidharth, 2026-12-17, mockups/export-docs/3), printed on the
   * Export and Commercial invoices. */
  shipment?: ExportShipment;
  /** D/P, D/A or LC: the bank letter and bill of exchange print. */
  collection?: boolean;
  declarations?: { id: number; name: string }[];
};
type ExportShipment = {
  pre_carriage?: string;
  place_of_receipt?: string;
  vessel?: string;
  voyage?: string;
  container_no?: string;
  container_size?: string;
  seal_no?: string;
  stuffing?: string;
  bl_no?: string;
  bl_date?: string;
  booking_no?: string;
  /** Step 5 (mockups/export-docs/5-6): who files the shipping bill and books the ship,
   * the vessel's cut-off, the advance the bank sets off, and an LC's number. */
  customs_agent?: number | null;
  customs_agent_name?: string;
  forwarder?: number | null;
  forwarder_name?: string;
  cut_off?: string;
  advance_received?: string;
  advance_date?: string;
  advance_ref?: string;
  lc_no?: string;
};
const SIZES = [
  { value: "20", label: "20'" },
  { value: "40", label: "40'" },
  { value: "40hc", label: "40' HC" },
  { value: "lcl", label: "LCL" },
  { value: "air", label: "Air" },
];
const STUFFING = [
  { value: "factory", label: "Factory stuffing" },
  { value: "cfs", label: "CFS / dock stuffing" },
];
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
type Place = {
  label?: string;
  address?: string;
  city?: string;
  pincode?: string;
  state?: string;
};
/** Job work (2026-12-19): the goods sent back on the Delivery Challan, with their
 * Delivery HSN and our charge as the value; their own e-way bill uses that code (selling/job_work_eway.py). */
type JobWork = {
  needed: boolean;
  sub_type: string;
  sub_type_label: string;
  doc_type: string;
  sub_types: { value: string; label: string }[];
  challans: { id: number; number: string; status: string }[];
  lines: { position: number; item: number; item_name: string; item_number: string; hsn: string; qty: string; unit_name: string; value: string }[];
  total: string;
};
type Invoice = {
  id: number;
  company: number;
  number: string;
  status: string;
  status_label: string;
  customer: number;
  customer_name: string;
  customer_gstin: string;
  delivery_notes: {
    id: number;
    number: string;
    note_date: string;
    status?: string;
    pick_list?: number;
    pick_list_number?: string;
    order: number;
    order_number: string;
    cost_total: string;
  }[];
  delivery_note_number: string;
  /** Made from picked lists (2026-12-17): the delivery notes behind it are its own. */
  made_by_invoice?: boolean;
  pick_lists?: { id: number; number: string }[];
  pick_list_number?: string;
  /** "Goods Going Out": the draft notes this invoice made, with their bins and bags. */
  goods?: Note[];
  orders: { id: number; number: string }[];
  order_number: string;
  customer_po_no: string;
  // Bill and Hold: the goods stay with us as the customer's; "Email Customer" tells them.
  bill_and_hold?: boolean;
  export?: ExportDetails;
  /** Pallet Load: rows by pallet or loading line, carton numbers, kg (selling/invoice_pallets.py). */
  pallet_load?: InvoiceLoad;
  export_rows?: ExportCountedRow[];
  /** Goods Stay in Place (Sidharth, 2026-12-04): what the invoice made in the buying group company. */
  in_place?: boolean;
  in_place_made?: {
    company: number;
    company_name: string;
    purchase_order: number;
    purchase_order_number: string;
    goods_receipt: number;
    goods_receipt_number: string;
    purchase_invoice: number;
    purchase_invoice_number: string;
    cancelled: boolean;
  } | null;
  hold_mail?: { at: string; by: string; text: string } | null;
  salesman_name: string;
  invoice_date: string;
  bill_from_name: string;
  bill_from_gstin: string;
  bill_address: Place;
  ship_address: Place;
  place_of_supply_name: string;
  credit_term: number | null;
  credit_term_name: string;
  credit_term_summary: string;
  dues: { due_date: string; amount: string }[];
  first_due: string | null;
  transporter: number | null;
  transporter_name: string;
  mode: string;
  mode_label: string;
  vehicle_no: string;
  distance_km: number | null;
  lr_no: string;
  lr_date: string | null;
  dispatched_on: string | null;
  freight_terms: string;
  freight_terms_label: string;
  freight_amount: string | null;
  shipment: Shipment | null;
  packages: number | null;
  gross_weight: string;
  notes: string;
  interstate: boolean;
  /** The customer's Invoice Discount: items before it, what it took off, the % (one each). */
  items_gross?: string;
  discount_total?: string;
  discount_pcts?: string[];
  taxable_total: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  round_off: string;
  total: string;
  cost_total: string;
  irn: string;
  ack_no: string;
  ack_date: string | null;
  has_signed_qr: boolean;
  eway_bill_no: string;
  eway_bill_date: string | null;
  eway_valid_until: string | null;
  needs_einvoice: boolean;
  eway_with_einvoice: boolean;
  job_work?: JobWork | null;
  /** The GST portal can be reached for this invoice (GSP set up and a login for its GSTIN). */
  portal_ready?: boolean;
  /** After a portal call: a PDF that could not be had yet. */
  portal_note?: string;
  eway_cancelled_at?: string | null;
  irn_cancelled_at?: string | null;
  cancel_reason: string;
  created_at: string;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  lines?: Line[];
  charges?: Charge[];
  /** Advances received against the invoice's sales orders (preview order-advances/2). */
  order_advances?: AdvanceBox | null;
  credit_notes?: { id: number; number: string; status: string; status_label: string; kind_label: string; note_date: string; total: string }[];
};
/** The docket's tracking behind the invoice (shipping/tracking.py); `events` and the
 * links come with one invoice, not on the list. */
type Shipment = {
  id: number;
  awb: string;
  status: string;
  status_label: string;
  last_place: string;
  last_event_at: string | null;
  expected_on: string | null;
  delivered_at: string | null;
  received_by: string;
  checked_at: string | null;
  alerts: string[];
  tracking_link?: string;
  connected?: boolean;
  other_invoices?: string[];
  events?: { id: number; at: string; status: string; status_label: string; place: string; carrier_text: string; received_by: string; source: string; by: string }[];
};
type TrackingHead = {
  last_run: { at: string; scheduled: boolean; checked: number; added: number; failed: string } | null;
  connected: string[];
};
type MoreNote = {
  kind?: "pick_list" | "delivery_note";
  id: number;
  number: string;
  note_date: string;
  order_number: string;
  customer_po_no: string;
};

const VIEWS: [string, string][] = [
  ["all", "All"],
  ["draft", "Draft"],
  ["submitted", "Submitted"],
  ["cancelled", "Cancelled"],
  // Despatch (Sidharth, 2026-12-01): submitted invoices by where their goods are.
  ["not_shipped", "Not Shipped"],
  ["in_transit", "Shipped, Not Delivered"],
  ["attention", "Needs Attention"],
  ["delivered", "Delivered"],
];
const FREIGHT_TERMS: [string, string][] = [
  ["prepaid", "Prepaid"],
  ["to_pay", "To Pay"],
];
// The statuses a person can type for a transporter with no API, in the order a parcel goes.
const TRACK_STATUSES: [string, string][] = [
  ["picked_up", "Picked up"],
  ["in_transit", "In transit"],
  ["out_for_delivery", "Out for delivery"],
  ["delivered", "Delivered"],
  ["delivery_failed", "Delivery failed"],
  ["held", "Held"],
  ["rto", "Returning to us (RTO)"],
  ["rto_delivered", "Returned to us"],
  ["lost", "Lost or damaged"],
  ["cancelled", "Booking cancelled"],
  ["booked", "Booked"],
];
const DONE = ["delivered", "rto_delivered"];
const PROBLEM = ["delivery_failed", "held", "rto", "lost", "unknown"];
const trackClass = (s: string) => (DONE.includes(s) ? "pill on" : PROBLEM.includes(s) ? "pill bad" : "pill warn");
const trackCell = (i: Invoice) =>
  i.shipment ? (
    <>
      <span className={trackClass(i.shipment.status)}>{i.shipment.status_label}</span> {i.shipment.last_place && <span className="small">{i.shipment.last_place}</span>}
    </>
  ) : i.dispatched_on ? (
    <span className="small">Dispatched</span>
  ) : (
    ""
  );
const MODES: [string, string][] = [
  ["road", "Road"],
  ["rail", "Rail"],
  ["air", "Air"],
  ["ship", "Ship"],
];
export const invoiceBase = (companyId: number) => `#/companies/${companyId}/sales-invoices`;
const CRUMB = "Entry › Sales › Sales Invoice";
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
const time = (iso: string) =>
  new Date(iso).toLocaleTimeString("en-IN", {
    hour: "numeric",
    minute: "2-digit",
  });
const at = (iso: string) => `${shortDate(iso)} at ${time(iso)}`;
const when = (iso: string | null) => (iso ? at(iso) : "");
const pillClass = (s: string) => (s === "submitted" ? "pill on" : s === "draft" ? "pill warn" : "pill");
const can = (session: SignedIn, action: string) => session.permissions.includes(`sales.${action}`);
const pdf = (id: number, layout: string, download = false) => openTab(`${API_ROOT}/v1/sales-invoices/${id}/pdf/?layout=${layout}${download ? "&download=1" : ""}`);
const printItems = (id: number, held = false, exported = false, loaded = 0, collection = false, declarations: { id: number; name: string }[] = [], challans: { id: number; number: string }[] = []) => {
  const notLoaded = loaded === 0 ? 'Fill "Pallet Load" and save it first' : undefined;
  return [
    // An overseas customer's invoice: the aligned Export Invoice and the buyer's Commercial Invoice.
    ...(exported
      ? [
          { label: "Export Invoice", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/export-print/`) },
          { label: "Commercial Invoice (for the buyer)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/export-print/?kind=commercial`) },
          { label: "Packing List (by pallet)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/packing-list/`), disabled: !loaded, title: notLoaded },
          { label: "Shipping Instructions (to the customs agent)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/shipping-instructions/`) },
          ...(collection ? [{ label: "Bank Letter and Bill of Exchange", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/bank-letter/`) }] : []),
          { label: "Unloading Sheet (for the buyer)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/unloading-sheet/`), disabled: !loaded, title: notLoaded },
          // Declarations from Masters › ImExp › Export Declarations that apply to this shipment.
          ...(declarations.length > 1
            ? [{ label: `Declarations (all ${declarations.length})`, onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/declarations/`) }]
            : []),
          ...declarations.map((d) => ({
            label: `Declaration: ${d.name}`,
            onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/declarations/?only=${d.id}`),
          })),
        ]
      : []),
    { label: "Pallet Labels (A5, one per pallet)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/pallet-labels/`), disabled: !loaded, title: notLoaded },
    {
      label: "Tax Invoice (Original for Recipient)",
      onClick: () => pdf(id, "invoice"),
    },
    {
      label: "Tax Invoice (3 copies: Original, Duplicate, Triplicate)",
      onClick: () => pdf(id, "copies"),
    },
    // Job work: the goods' challan, under their Delivery HSN with no tax.
    ...challans.map((c) => ({
      label: challans.length > 1 ? `Delivery Challan ${c.number} (goods, job work)` : "Delivery Challan (goods, job work)",
      onClick: () => openTab(`${API_ROOT}/v1/delivery-notes/${c.id}/pdf/?layout=challan`),
    })),
    { label: "e-Way Bill", onClick: () => pdf(id, "eway") },
    { label: "Office Copy (with postings)", onClick: () => pdf(id, "office") },
    // A 100 × 50 mm sticker for the envelope the invoice is posted in (Sidharth, 2026-12-29).
    { label: "Envelope Label (billing address)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/envelope-label/?address=billing`) },
    { label: "Envelope Label (despatch address)", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/envelope-label/?address=despatch`) },
    ...(held ? [{ label: "Held Stock Statement", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${id}/held-stock/`) }] : []),
    { label: "Download PDF", onClick: () => pdf(id, "invoice", true) },
  ];
};
/** "Create ▾" on a submitted invoice: the documents that follow from it, built one by one. */
const next = (companyId: number, id: number, onError: (e: unknown) => void) => [
  { label: "Credit Note (sales return or rate difference)", onClick: () => makeCreditNote(companyId, id).catch(onError) },
  { label: "Receipt (later)", disabled: true },
];
const placeText = (p: Place | null | undefined) => [p?.label, p?.address?.split("\n")[0], p?.city, p?.pincode].filter(Boolean).join(", ");
/** "2026-11-20T21:12:00+05:30" -> "2026-11-20T21:12" for a datetime-local box. */
const localInput = (iso: string | null) => {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

/** "Create ▾ › Sales Invoice" on a picked pick list (Sidharth, 2026-12-17): its draft invoice (made
 * if new, with the delivery note behind it), opened in the same tab. */
export async function makeInvoiceFromPick(companyId: number, pickId: number): Promise<void> {
  const inv = await api<Invoice>(`v1/pick-lists/${pickId}/sales-invoice/`, {});
  openTab(`${invoiceBase(companyId)}?view=${inv.id}`);
}

/** "Create ▾ › Sales Invoice" on a submitted delivery note: the note's draft invoice (made if new),
 * opened in a new tab. */
export async function makeSalesInvoice(companyId: number, noteId: number): Promise<void> {
  const inv = await api<Invoice>(`v1/delivery-notes/${noteId}/invoice/`, {});
  openTab(`${invoiceBase(companyId)}?view=${inv.id}`);
}

export function SalesInvoicesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <InvoiceView companyId={companyId} id={view} session={session} />;
  return <InvoiceList companyId={companyId} session={session} />;
}

const einvoice = (i: Invoice) => (i.irn ? "Made" : i.status === "submitted" && i.needs_einvoice ? "Pending" : "");
const COLUMNS: Column<Invoice>[] = [
  { key: "number", label: "Invoice No", fixed: true, text: (i) => i.number || "Draft", cell: (i) => <b>{i.number || "Draft"}</b> },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (i) => shortDate(i.invoice_date), cell: (i) => shortDate(i.invoice_date) },
  { key: "customer", label: "Customer", standard: true, text: (i) => i.customer_name, cell: (i) => i.customer_name },
  { key: "note", label: "Delivery Note", sort: false, standard: true, text: (i) => i.delivery_note_number, cell: (i) => i.delivery_note_number },
  { key: "due", label: "Due", standard: true, nowrap: true, text: (i) => shortDate(i.first_due), cell: (i) => shortDate(i.first_due) },
  { key: "einvoice", label: "e-Invoice", standard: true, text: einvoice, cell: einvoice },
  { key: "total", label: "Total ₹", standard: true, num: true, text: (i) => money(i.total), total: (i) => Number(i.total), cell: (i) => money(i.total) },
  { key: "status", label: "Status", standard: true, text: (i) => i.status_label, cell: (i) => <span className={pillClass(i.status)}>{i.status_label}</span> },
  { key: "taxable", label: "Taxable ₹", num: true, text: (i) => money(i.taxable_total), total: (i) => Number(i.taxable_total), cell: (i) => money(i.taxable_total) },
  { key: "order", label: "Sales Order", sort: false, text: (i) => i.order_number, cell: (i) => i.order_number },
  { key: "po", label: "Customer PO", sort: false, text: (i) => i.customer_po_no, cell: (i) => i.customer_po_no },
  { key: "salesman", label: "Salesman", sort: false, text: (i) => i.salesman_name, cell: (i) => i.salesman_name },
  { key: "term", label: "Credit Term", text: (i) => i.credit_term_name, cell: (i) => i.credit_term_name },
  { key: "transporter", label: "Transporter", text: (i) => i.transporter_name, cell: (i) => i.transporter_name },
  { key: "vehicle", label: "Vehicle No", text: (i) => i.vehicle_no, cell: (i) => i.vehicle_no },
  { key: "docket", label: "Docket No", standard: true, text: (i) => i.lr_no, cell: (i) => i.lr_no },
  { key: "dispatched", label: "Dispatched", nowrap: true, text: (i) => shortDate(i.dispatched_on), cell: (i) => shortDate(i.dispatched_on) },
  { key: "tracking", label: "Tracking", standard: true, text: (i) => [i.shipment?.status_label, i.shipment?.last_place].filter(Boolean).join(" "), cell: trackCell },
  { key: "updated", label: "Last Update", nowrap: true, text: (i) => when(i.shipment?.last_event_at ?? null), cell: (i) => when(i.shipment?.last_event_at ?? null) },
  { key: "freight", label: "Freight ₹", num: true, text: (i) => (i.freight_amount == null ? "" : money(i.freight_amount)), cell: (i) => (i.freight_amount == null ? "" : money(i.freight_amount)) },
  { key: "gstin", label: "Customer GSTIN", text: (i) => i.customer_gstin, cell: (i) => i.customer_gstin },
];

/** When tracking was last refreshed, for the list's header; "Refresh Tracking Now" asks again. */
function useTrackingHead(companyId: number) {
  const [head, setHead] = useState<TrackingHead | null>(null);
  useEffect(() => {
    api<TrackingHead>(`v1/companies/${companyId}/sales-invoices/tracking/`).then(setHead, () => undefined);
  }, [companyId]);
  const refresh = () => api<TrackingHead>(`v1/companies/${companyId}/sales-invoices/tracking/`, {}).then(setHead);
  return { head, refresh };
}

const headText = (head: TrackingHead | null) => {
  if (!head) return "";
  if (!head.connected.length) return "Tracking: no transporter connected yet, statuses are typed on each invoice";
  const run = head.last_run;
  const last = run ? `last updated ${when(run.at)}, ${run.checked} ${run.checked === 1 ? "shipment" : "shipments"}` : "updates daily from 7 am";
  return `Tracking ${last} (${head.connected.join(", ")})${run?.failed ? ` · ${run.failed} did not answer` : ""}`;
};

function InvoiceList({ companyId, session }: { companyId: number; session: SignedIn }) {
  const [view, setView] = useKept("SalesInvoices.view", () => listStart("all").view);
  // 25 a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<Invoice>({
    name: "SalesInvoices",
    list: "sales-invoices",
    url: `v1/companies/${companyId}/sales-invoices/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("SalesInvoices.selectedId", null);
  useCreated("sales_invoice_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Sales invoices: ${VIEWS.find(([v]) => v === view)?.[1] ?? ""}`, scope: "", load: list.load });
  const open = (id: number, ship = false) => openTab(`${invoiceBase(companyId)}?view=${id}${ship ? "&ship=1" : ""}`);
  const tracking = useTrackingHead(companyId);
  const [trackError, setTrackError] = useState<unknown>("");
  const refreshNow = {
    label: "Refresh Tracking Now",
    onClick: () => {
      setTrackError("");
      tracking.refresh().then(reload, setTrackError);
    },
  };
  return (
    <section className="page">
      <PageHeader
        title="Sales Invoice"
        crumbs={[{ label: "Entry › Sales", href: invoiceBase(companyId) }]}
        sub={[`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "invoice" : "invoices"}`, headText(tracking.head)].filter(Boolean).join(" · ")}
        actions={printing.menu([...(can(session, "create") ? [refreshNow] : []), ...printing.items, columns.item])}
      />
      <ErrorNote error={trackError} />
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
                    No sales invoices match.
                  </td>
                </tr>
              )}
              {shown.map((i) => (
                <tr
                  key={i.id}
                  tabIndex={0}
                  className={selected?.id === i.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === i.id ? null : i.id)}
                  onDoubleClick={() => open(i.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") open(i.id);
                  }}
                >
                  <Cells shown={columns.shown} row={i} />
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={list.data} noun="invoices" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click an invoice to see it at the right; double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Sales invoice details">
            <SidePanel title={selected.number || "Draft"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Customer", selected.customer_name],
                  ["Delivery Note", selected.delivery_note_number],
                  ["Due", shortDate(selected.first_due)],
                  ["IRN", selected.irn ? "Made" : ""],
                  ["e-Way Bill", selected.eway_bill_no],
                  ["Transporter", selected.transporter_name],
                  ["Docket No", selected.lr_no],
                  ["Dispatched", shortDate(selected.dispatched_on)],
                  ["Tracking", [selected.shipment?.status_label, selected.shipment?.last_place].filter(Boolean).join(" · ")],
                  ["Total", `₹${money(selected.total)}`],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pdf(selected.id, "invoice")}>
                  Print
                </button>
                {selected.status === "submitted" && can(session, "create") && (
                  <button type="button" className="link" onClick={() => open(selected.id, true)}>
                    Update Shipment
                  </button>
                )}
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="sales_invoice" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One invoice ---------------------------------------------------------------------

type Transport = {
  transporter: string;
  mode: string;
  vehicle_no: string;
  distance_km: string;
  lr_no: string;
  lr_date: string;
  dispatched_on: string;
  freight_terms: string;
  freight_amount: string;
};
type Portal = {
  irn: string;
  ack_no: string;
  ack_date: string;
  signed_qr: string;
  eway_bill_no: string;
  eway_bill_date: string;
  eway_valid_until: string;
};
const transportOf = (i: Invoice): Transport => ({
  transporter: i.transporter ? String(i.transporter) : "",
  mode: i.mode,
  vehicle_no: i.vehicle_no,
  distance_km: i.distance_km == null ? "" : String(i.distance_km),
  lr_no: i.lr_no,
  lr_date: i.lr_date ?? "",
  dispatched_on: i.dispatched_on ?? "",
  freight_terms: i.freight_terms,
  freight_amount: i.freight_amount ?? "",
});
const transportBody = (t: Transport) => ({
  ...t,
  transporter: t.transporter ? Number(t.transporter) : null,
  distance_km: t.distance_km ? Number(t.distance_km) : null,
  lr_date: t.lr_date || null,
  dispatched_on: t.dispatched_on || null,
  freight_amount: t.freight_amount === "" ? null : t.freight_amount,
});

/** What the e-invoice portal gives back (its JSON file, any shape it nests it in): IRN, Ack,
 * signed QR and the e-way bill, by the portal's own names. */
export function portalNumbers(text: string): Partial<Portal> {
  const found: Record<string, string> = {};
  const walk = (x: unknown) => {
    if (Array.isArray(x)) x.forEach(walk);
    else if (x && typeof x === "object")
      for (const [k, v] of Object.entries(x)) {
        if (v && typeof v === "object") walk(v);
        else if (v != null && v !== "" && !(k.toLowerCase() in found)) found[k.toLowerCase()] = String(v);
      }
  };
  walk(JSON.parse(text));
  const stamp = (v?: string) => {
    if (!v) return "";
    const m = v.match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2})/) || v.match(/^(\d{2})\/(\d{2})\/(\d{4}) (\d{2}):(\d{2})/);
    if (!m) return "";
    return m[1].length === 4 ? `${m[1]}-${m[2]}-${m[3]}T${m[4]}:${m[5]}` : `${m[3]}-${m[2]}-${m[1]}T${m[4]}:${m[5]}`;
  };
  const out: Partial<Portal> = {};
  if (found.irn) out.irn = found.irn.toLowerCase();
  if (found.ackno) out.ack_no = found.ackno;
  if (found.ackdt) out.ack_date = stamp(found.ackdt);
  if (found.signedqrcode) out.signed_qr = found.signedqrcode;
  // The e-invoice portal's names, else the e-way bill portal's (a job work challan's own bill).
  const ewb = found.ewbno || found.ewaybillno;
  if (ewb) out.eway_bill_no = ewb;
  if (found.ewbdt || found.ewaybilldate) out.eway_bill_date = stamp(found.ewbdt || found.ewaybilldate);
  if (found.ewbvalidtill || found.validupto) out.eway_valid_until = stamp(found.ewbvalidtill || found.validupto);
  return out;
}

function InvoiceView({ companyId, id, session }: { companyId: number; id: number; session: SignedIn }) {
  const [inv, setInv] = useState<Invoice | null>(null);
  const hold = useHold(companyId, inv?.status === "draft" ? inv.customer : null);
  const drafts = useSavedDrafts(companyId, "sales_invoice", inv && inv.status !== "draft" ? inv.id : null, inv);
  const [error, setError] = useState<unknown>("");
  const [date, setDate] = useState("");
  const [notes, setNotes] = useState("");
  const [more, setMore] = useState<MoreNote[] | null>(null);
  const [goods, setGoods] = useState<Record<number, GoodsValue>>({});
  // "Adjust Now" figures typed on a draft (null = untouched: Submit takes all that is left).
  const [advTyped, setAdvTyped] = useState<Record<string, string> | null>(null);
  const [openLine, setOpenLine] = useState<number | null>(null);
  const [problems, setProblems] = useState<Problem[] | null>(null);
  const portalFile = useRef<HTMLInputElement>(null);
  const [transport, setTransport] = useState<Transport | null>(null);
  // Transporters come from the server as the person types (useTransporterSearch), never all at once.
  const { transporters, onType: findTransporters } = useTransporterSearch(companyId, [transport?.transporter]);
  const [editTransport, setEditTransport] = useState(false);
  // "Update Shipment" on the list opens the invoice with its shipment box ready to edit.
  const shipParam = useRef(hashParam("ship") === "1");
  const shipBox = useRef<HTMLDivElement>(null);
  const [addStatus, setAddStatus] = useState(false);
  const [jump, setJump] = useState(false);
  const [portal, setPortal] = useState<Portal | null>(null);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [mailing, setMailing] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [saved, setSaved] = useState(0);
  const [busy, setBusy] = useState(false);
  // Bumped after a portal call so the Attachments box shows the portal's PDFs.
  const [portalRuns, setPortalRuns] = useState(0);
  const [portalBusy, setPortalBusy] = useState("");
  const [portalNote, setPortalNote] = useState("");
  // The small form for a change on the portal: more days, or a cancel.
  const [portalForm, setPortalForm] = useState<PortalForm | null>(null);
  // "Update Shipment" also sends the new vehicle to the e-way bill (Part B).
  const [partB, setPartB] = useState<{ send: boolean; reason_code: string; remark: string; from_place: string }>({ send: true, reason_code: "", remark: "", from_place: "" });
  const take = useCallback((i: Invoice) => {
    setInv(i);
    setDate(i.invoice_date);
    setNotes(i.notes);
    setMore(null);
    setAdvTyped(null);
    setGoods(Object.fromEntries((i.goods ?? []).map((n) => [n.id, goodsValueOf(n)])));
    setTransport(transportOf(i));
    setEditTransport(shipParam.current && i.status === "submitted");
    setJump(shipParam.current);
    shipParam.current = false;
    setAddStatus(false);
    setPortal(null);
  }, []);
  useEffect(() => {
    api<Invoice>(`v1/sales-invoices/${id}/`).then(take, (err) => setError(err));
  }, [id, take]);
  /** "Make e-Invoice…" and "Fetch from Portal": through the GST portal's API (selling/einvoice_api.py). */
  const toPortal = async (what: "make" | "make-eway" | "fetch" | "vehicle" | "extend" | "cancel", withEway = false, body: object = {}) => {
    setPortalBusy(what === "make" && withEway ? "make-eway" : what === "make-eway" ? "challan-eway" : what);
    setError("");
    setPortalNote("");
    try {
      const got = await api<Invoice>(`v1/sales-invoices/${id}/portal/${what}/`, what === "make" ? { with_eway: withEway } : body, "POST");
      take(got);
      setPortalForm(null);
      const said: Record<string, string> = {
        make: "Made on the GST portal; its PDFs are in Attachments.",
        "make-eway": "The e-way bill for the goods is made; its PDF is in Attachments.",
        fetch: "Read from the GST portal; its PDFs are in Attachments.",
        vehicle: "The e-way bill is changed on the portal; its new PDF is in Attachments.",
        extend: "The e-way bill has more days; its new PDF is in Attachments.",
        cancel: "Cancelled on the GST portal.",
      };
      setPortalNote(got.portal_note || said[what]);
      setFiles((n) => n + 1);
    } catch (err) {
      setError(err);
    }
    setPortalRuns((n) => n + 1);
    setPortalBusy("");
  };
  useEffect(() => {
    if (jump && shipBox.current) {
      shipBox.current.scrollIntoView({ block: "start" });
      setJump(false);
    }
  }, [jump, inv]);
  const draft = inv?.status === "draft";
  const submitted = inv?.status === "submitted";
  // Job work: the goods' e-way bill is made on its own under their Delivery HSN, not with the e-invoice.
  const challanEway = !!inv?.job_work?.needed && !!inv.job_work.sub_type && (!inv.eway_bill_no || !!inv.eway_cancelled_at);
  const mayEdit = draft && can(session, "create");
  const close = () =>
    closeThisTab(() => {
      window.location.hash = invoiceBase(companyId);
    });
  const done = (i: Invoice) => {
    take(i);
    setCancelling(false);
    setSaved((k) => k + 1);
    announceSaved("sales_invoice_saved", {
      id: i.id,
      name: i.number || "Draft",
    });
  };
  const refusal = (err: unknown) => {
    const missing = missingLedgersOf(err);
    if (missing) return setNoLedgers(missing);
    const data = err instanceof ApiError ? (err.data as { problems?: Problem[] } | undefined) : undefined;
    if (data?.problems?.length) return setProblems(data.problems);
    setError(err);
  };
  const save = async (submit: boolean, noteIds?: number[], pickIds?: number[]) => {
    if (!inv || !transport) return;
    setError("");
    setBusy(true);
    try {
      const body = {
        invoice_date: date,
        notes,
        ...transportBody(transport),
        delivery_notes: noteIds ?? inv.delivery_notes.map((n) => n.id),
        ...(pickIds ? { pick_lists: pickIds } : {}),
        goods: (inv.goods ?? []).filter((n) => goods[n.id]).map((n) => goodsBody(n, goods[n.id])),
        ...advancesBody(inv.order_advances, advTyped),
        submit,
      };
      const got = await api<Invoice>(`v1/sales-invoices/${id}/`, body, "PATCH");
      done(got);
      // Bill and Hold: the mail to the customer is formed now, and goes only on "Send".
      if (submit && got.status === "submitted" && got.bill_and_hold) setMailing(true);
    } catch (err) {
      // A refused Submit still saved the draft: read it again.
      if (submit) api<Invoice>(`v1/sales-invoices/${id}/`).then(take, () => undefined);
      refusal(err);
    }
    setBusy(false);
  };
  const act = async (path: string, body: object = {}) => {
    setError("");
    setBusy(true);
    let ok = false;
    try {
      done(await api<Invoice>(`v1/sales-invoices/${id}/${path}/`, body));
      ok = true;
    } catch (err) {
      refusal(err);
    }
    setBusy(false);
    return ok;
  };
  if (!inv || !transport)
    return (
      <section className="page">
        <PageHeader title="Sales Invoice" crumbs={[{ label: CRUMB, href: invoiceBase(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const lines = inv.lines ?? [];
  const charges = inv.charges ?? [];
  const lineTax = (l: Line) => Number(l.amount) - Number(l.taxable);
  const itemsValue = lines.reduce((s, l) => s + Number(l.taxable), 0);
  const chargesValue = charges.reduce((s, c) => s + Number(c.amount), 0);
  const several = inv.delivery_notes.length > 1;
  const fob = inv.export?.fob_fc ? Number(inv.export.fob_fc) : null;
  const lineFob = fob !== null && itemsValue > 0 ? (l: Line) => (fob * Number(l.taxable)) / itemsValue : null;
  const noteIds = inv.delivery_notes.map((n) => n.id);
  const findMore = () => api<MoreNote[]>(`v1/sales-invoices/${inv.id}/more-notes/`).then(setMore, (err) => setError(err));
  const setT = (patch: Partial<Transport>) => setTransport({ ...transport, ...patch });
  const transportEditable = mayEdit || (submitted && editTransport);
  const shipText = placeText(inv.ship_address);
  return (
    <section className="page">
      <PageHeader
        title={inv.number ? `Sales Invoice ${inv.number}` : "New Sales Invoice"}
        sub={
          inv.submitted_at
            ? `Submitted as ${inv.number} on ${at(inv.submitted_at)}`
            : draft
              ? inv.made_by_invoice
                ? `Draft made from ${several ? "Pick Lists" : "Pick List"} ${inv.pick_list_number} on ${at(inv.created_at)} · nothing posted yet`
                : `Draft made from ${several ? "Delivery Notes" : "Delivery Note"} ${inv.delivery_note_number} on ${at(inv.created_at)} · nothing posted yet`
              : undefined
        }
        crumbs={[{ label: CRUMB, href: invoiceBase(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {inv.status !== "cancelled" && can(session, "cancel") && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel Invoice
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(inv.id, inv.bill_and_hold, !!inv.export, inv.pallet_load?.rows.length ?? 0, !!inv.export?.collection, inv.export?.declarations, submitted ? inv.job_work?.challans : [])} />
            {mayEdit && (
              <button type="button" className="link" disabled={busy} onClick={() => save(false)}>
                Save
              </button>
            )}
            {mayEdit && can(session, "submit") && (
              <button type="button" disabled={busy || !!hold.hold} onClick={() => save(true)}>
                Submit
              </button>
            )}
            {submitted && <ActionsMenu label="Create" main items={next(companyId, inv.id, setError).map((item, i) => (i === 0 ? draftOr(companyId, drafts, "credit_note", item) : item))} />}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{inv.customer_name}</p>
            <p className="item-sub">
              {inv.number && <b>{inv.number}</b>}
              <span className={pillClass(inv.status)}>{inv.status_label}</span>
              {submitted && inv.needs_einvoice && <span className="tag">{inv.irn ? "e-Invoice made" : "e-Invoice pending"}</span>}
              {submitted && inv.eway_bill_no && <span className="tag">e-Way Bill made</span>}
              {inv.shipment && (
                <span className={trackClass(inv.shipment.status)}>
                  {inv.shipment.status_label} · {inv.transporter_name}
                </span>
              )}
              {submitted && inv.first_due && <span className="tag">Due {shortDate(inv.first_due)}</span>}
              {inv.made_by_invoice && (
                <span className="tag">
                  From Pick List{" "}
                  {(inv.pick_lists ?? []).map((pl, k) => (
                    <span key={pl.id}>
                      {k > 0 && ", "}
                      <a href={`#/companies/${companyId}/pick-lists?view=${pl.id}`}>{pl.number}</a>
                    </span>
                  ))}
                </span>
              )}
              {(!inv.made_by_invoice || !draft) && (
              <span className="tag">
                {inv.made_by_invoice ? "Goods Sent On" : "From"}{" "}
                {inv.delivery_notes.map((n, k) => (
                  <span key={n.id}>
                    {k > 0 && ", "}
                    <a href={`#/companies/${companyId}/delivery-notes?view=${n.id}`}>
                      {n.number}
                    </a>
                  </span>
                ))}
              </span>
              )}
              <span className="tag">
                Against{" "}
                {inv.orders.map((o, k) => (
                  <span key={o.id}>
                    {k > 0 && ", "}
                    <a href={`#/companies/${companyId}/sales-orders?view=${o.id}`}>
                      {o.number}
                    </a>
                  </span>
                ))}
              </span>
              <span className="tag">{inv.interstate ? "Interstate · IGST" : "Same state · CGST + SGST"}</span>
            </p>
          </div>
          {draft && inv.made_by_invoice && (
            <p className="ok-note">
              Filled from the picked {several ? "lists" : "list"}: every bin, batch and bag, at the order's rates, with the order's charges and credit term. In "Goods Going Out", lower a
              quantity to send less (say why); "Save" brings it to the items. "Submit" sends the goods and books the sale together, on the invoice date. To bill more of this customer's
              picked lists on this one invoice, use "Add Pick Lists".
            </p>
          )}
          {draft && !inv.made_by_invoice && (
            <p className="ok-note">
              Filled from the delivery {several ? "notes: the quantities they" : "note: the quantities it"} sent, at the order's rates, with the order's charges and credit term. To bill more of this
              customer's delivery notes on this one invoice, use "Add Pick Lists".
            </p>
          )}
          {inv.status === "cancelled" && <p className="use-note">Cancelled: {inv.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this invoice cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Wrong rate" />
              </label>
              <p className="small">
                {inv.made_by_invoice
                  ? submitted
                    ? `The entries are reversed, the goods go back into their bins and bags on the pick list, and its Delivery Note ${inv.delivery_note_number} is cancelled with it.${inv.irn && !inv.irn_cancelled_at ? (inv.portal_ready ? ' Cancel the e-way bill and e-invoice first with the buttons in "e-Invoice and e-Way Bill" (allowed within 24 hours).' : " Cancel the e-invoice on the portal too (allowed within 24 hours).") : ""}`
                    : "The draft is set aside; the pick list stays picked, ready for a new invoice."
                  : submitted
                  ? `The entries are reversed and ${several ? "Delivery Notes" : "Delivery Note"} ${inv.delivery_note_number} can be billed again.${inv.irn && !inv.irn_cancelled_at ? (inv.portal_ready ? ' Cancel the e-way bill and e-invoice first with the buttons in "e-Invoice and e-Way Bill" (allowed within 24 hours).' : " Cancel the e-invoice on the portal too (allowed within 24 hours).") : ""}`
                  : "The draft is set aside; the delivery note stays unbilled."}
              </p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" onClick={() => act("cancel", { reason })}>
                  Cancel Invoice
                </button>
              </div>
            </div>
          )}
          <HoldBanner companyId={companyId} {...hold} entry="sales invoice" />
          <ErrorNote error={error} />
          {inv.in_place && <InPlaceNote inv={inv} />}
          {submitted && inv.bill_and_hold && (
            <div className={inv.hold_mail ? "ok-note" : "use-note"}>
              {inv.hold_mail ? (
                <>
                  Customer mailed: {inv.hold_mail.text} ({inv.hold_mail.by}, {at(inv.hold_mail.at)}).
                </>
              ) : (
                <>Bill and Hold: the goods stay with us as the customer's own stock. Not mailed yet.</>
              )}
              {can(session, "submit") && !mailing && (
                <>
                  {" "}
                  <button type="button" className="link" onClick={() => setMailing(true)}>
                    Email Customer
                  </button>
                </>
              )}
            </div>
          )}
          {mailing && (
            <HeldMail
              invoiceId={inv.id}
              onClose={() => setMailing(false)}
              onSent={() => {
                setMailing(false);
                api<Invoice>(`v1/sales-invoices/${inv.id}/`).then(take, setError);
              }}
            />
          )}
          {inv.job_work && (
            <Fold
              title="Job Work Goods and e-Way Bill"
              open
              summary={inv.job_work.challans.map((c) => c.number || "made on Submit").join(", ")}
            >
              {inv.job_work.needed && (
                <Fields>
                  <Field name="Sub-type" required hint="The e-way bill sub-type">
                    {can(session, "create") && (draft || (submitted && !inv.job_work.sub_type && !inv.eway_bill_no)) ? (
                      <Combobox
                        required
                        placeholder="Pick one…"
                        value={inv.job_work.sub_type}
                        onChange={(v) => {
                          if (!v || v === inv.job_work?.sub_type) return;
                          setError("");
                          api<Invoice>(`v1/sales-invoices/${inv.id}/eway-sub-type/`, { sub_type: v }, "POST").then(take, (err) => setError(err));
                        }}
                        options={inv.job_work.sub_types}
                      />
                    ) : (
                      <span>
                        {inv.job_work.sub_type_label ? `${inv.job_work.sub_type_label} · on the ${inv.job_work.doc_type}` : "Not picked"}
                      </span>
                    )}
                  </Field>
                </Fields>
              )}
              <div className="table-scroll">
                <table className="grid">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Goods</th>
                      <th>Delivery HSN</th>
                      <th className="num">Qty</th>
                      <th className="num">Value ₹</th>
                      <th>Tax</th>
                    </tr>
                  </thead>
                  <tbody>
                    {inv.job_work.lines.map((ln) => (
                      <tr key={ln.position}>
                        <td>{ln.position}</td>
                        <td>
                          {ln.item_name}
                          <div className="small">{ln.item_number}</div>
                        </td>
                        <td>{ln.hsn}</td>
                        <td className="num">
                          {ln.qty} {ln.unit_name}
                        </td>
                        <td className="num">{money(ln.value)}</td>
                        <td>Nil (job work)</td>
                      </tr>
                    ))}
                    <tr>
                      <td />
                      <td colSpan={3}>
                        <b>Total</b>
                      </td>
                      <td className="num">
                        <b>{money(inv.job_work.total)}</b>
                      </td>
                      <td />
                    </tr>
                  </tbody>
                </table>
              </div>
              <p className="small">
                The invoice and e-invoice carry the SAC code and the GST on our charge. The goods go back on the Delivery Challan under the item&apos;s &quot;Delivery HSN&quot;, valued at our charge, with no tax
                {inv.job_work.needed
                  ? inv.job_work.sub_type
                    ? `; their e-way bill is made under that code (Outward, ${inv.job_work.sub_type_label}, on the ${inv.job_work.doc_type}) in "e-Invoice and e-Way Bill".`
                    : '. Pick the "e-Way Bill Sub-type" before Submit; the e-way bill is made with it.'
                  : "."}
              </p>
            </Fold>
          )}
          {submitted && (
            <Fold
              title="e-Invoice and e-Way Bill"
              open
              summary={
                [inv.irn ? "e-Invoice made" : inv.needs_einvoice ? "e-Invoice pending" : "", inv.eway_bill_no ? `e-Way Bill ${inv.eway_bill_no}` : ""].filter(Boolean).join(" · ") || "Not made yet"
              }
            >
              {portal ? (
                <>
                  <p>
                    <button type="button" className="link" onClick={() => portalFile.current?.click()}>
                      Read Portal File
                    </button>
                    <input
                      ref={portalFile}
                      type="file"
                      accept=".json,application/json"
                      hidden
                      onChange={async (e) => {
                        const file = e.target.files?.[0];
                        e.target.value = "";
                        if (!file) return;
                        try {
                          const got = portalNumbers(await file.text());
                          if (!Object.keys(got).length) throw new Error("No IRN or e-way bill number found in that file.");
                          setPortal({ ...portal, ...got });
                        } catch (err) {
                          setError(err instanceof SyntaxError ? "That file is not the portal's JSON." : err);
                        }
                      }}
                    />
                    <span className="small"> The JSON the portal gives back after the upload; it fills the numbers and the signed QR below.</span>
                  </p>
                  <Fields>
                    <Field name="IRN" span={3}>
                      <input value={portal.irn} maxLength={64} placeholder="64 letters and digits, from the portal" onChange={(e) => setPortal({ ...portal, irn: e.target.value.trim() })} />
                    </Field>
                    <Field name="Ack No">
                      <input
                        value={portal.ack_no}
                        maxLength={20}
                        inputMode="numeric"
                        onChange={(e) =>
                          setPortal({
                            ...portal,
                            ack_no: e.target.value.trim(),
                          })
                        }
                      />
                    </Field>
                    <Field name="Ack Date">
                      <input type="datetime-local" value={portal.ack_date} onChange={(e) => setPortal({ ...portal, ack_date: e.target.value })} />
                    </Field>
                    <label className="wide">
                      Signed QR Code
                      <textarea
                        rows={2}
                        value={portal.signed_qr}
                        placeholder="Paste the signed QR text from the portal; it prints on the invoice"
                        onChange={(e) => setPortal({ ...portal, signed_qr: e.target.value })}
                      />
                    </label>
                    <Field name="e-Way Bill No">
                      <input value={portal.eway_bill_no} maxLength={14} inputMode="numeric" placeholder="12 digits" onChange={(e) => setPortal({ ...portal, eway_bill_no: e.target.value })} />
                    </Field>
                    <Field name="e-Way Bill Date">
                      <input
                        type="datetime-local"
                        value={portal.eway_bill_date}
                        onChange={(e) =>
                          setPortal({
                            ...portal,
                            eway_bill_date: e.target.value,
                          })
                        }
                      />
                    </Field>
                    <Field name="Valid Until">
                      <input
                        type="datetime-local"
                        value={portal.eway_valid_until}
                        onChange={(e) =>
                          setPortal({
                            ...portal,
                            eway_valid_until: e.target.value,
                          })
                        }
                      />
                    </Field>
                  </Fields>
                  <div className="buttons">
                    <button type="button" className="link" onClick={() => setPortal(null)}>
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        act("e-invoice", {
                          ...portal,
                          ack_date: portal.ack_date || null,
                          eway_bill_date: portal.eway_bill_date || null,
                          eway_valid_until: portal.eway_valid_until || null,
                        })
                      }
                    >
                      Save
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <Facts
                    rows={[
                      ["IRN", inv.irn],
                      ["Ack No", inv.ack_no],
                      ["Ack Date", when(inv.ack_date)],
                      ["Signed QR", inv.has_signed_qr ? "Given · prints on the invoice" : ""],
                      ["e-Way Bill No", inv.eway_bill_no],
                      ["e-Way Bill Date", when(inv.eway_bill_date)],
                      ["Valid Until", when(inv.eway_valid_until)],
                      ["e-Way Bill Cancelled", when(inv.eway_cancelled_at ?? null)],
                      ["e-Invoice Cancelled", when(inv.irn_cancelled_at ?? null)],
                    ]}
                  />
                  {!inv.irn && !inv.eway_bill_no && !inv.portal_ready && <p className="small">Not made yet.</p>}
                  {portalNote && <p className="use-note">{portalNote}</p>}
                  {portalForm && (
                    <PortalChange
                      form={portalForm}
                      busy={!!portalBusy}
                      onChange={setPortalForm}
                      onClose={() => setPortalForm(null)}
                      onSend={() =>
                        portalForm.what === "extend"
                          ? toPortal("extend", false, { ...portalForm, remaining_km: Number(portalForm.remaining_km) || 0 })
                          : toPortal("cancel", false, portalForm)
                      }
                    />
                  )}
                  <div className="buttons">
                    {inv.portal_ready && can(session, "submit") && (
                      <>
                        {inv.needs_einvoice && !inv.irn && inv.eway_with_einvoice && (
                          <button type="button" disabled={!!portalBusy} onClick={() => toPortal("make", true)}>
                            {portalBusy === "make-eway" ? "Making…" : "Make e-Invoice and e-Way Bill"}
                          </button>
                        )}
                        {inv.needs_einvoice && !inv.irn && (
                          <button type="button" className={inv.eway_with_einvoice ? "link" : undefined} disabled={!!portalBusy} onClick={() => toPortal("make", false)}>
                            {portalBusy === "make" ? "Making…" : "Make e-Invoice Only"}
                          </button>
                        )}
                        {challanEway && (
                          <button type="button" disabled={!!portalBusy} onClick={() => toPortal("make-eway")}>
                            {portalBusy === "challan-eway" ? "Making…" : "Make e-Way Bill"}
                          </button>
                        )}
                        <button type="button" className="link" disabled={!!portalBusy} onClick={() => toPortal("fetch")}>
                          {portalBusy === "fetch" ? "Reading…" : inv.irn || inv.eway_bill_no ? "Refresh from Portal" : "Fetch from Portal"}
                        </button>
                        {inv.eway_bill_no && !inv.eway_cancelled_at && (
                          <button type="button" className="link" disabled={!!portalBusy} onClick={() => setPortalForm({ what: "extend", reason_code: "", remark: "", from_place: "", from_pincode: "", remaining_km: "", in_transit: false })}>
                            Extend Validity
                          </button>
                        )}
                        {inv.eway_bill_no && !inv.eway_cancelled_at && within24(inv.eway_bill_date) && (
                          <button type="button" className="link danger" disabled={!!portalBusy} onClick={() => setPortalForm({ what: "eway", reason_code: "", remark: "" })}>
                            Cancel e-Way Bill
                          </button>
                        )}
                        {inv.irn && !inv.irn_cancelled_at && within24(inv.ack_date) && (
                          <button type="button" className="link danger" disabled={!!portalBusy} onClick={() => setPortalForm({ what: "einvoice", reason_code: "", remark: "" })}>
                            Cancel e-Invoice
                          </button>
                        )}
                      </>
                    )}
                    {inv.needs_einvoice && !inv.portal_ready && (
                      <button type="button" className="link" onClick={() => openTab(`${API_ROOT}/v1/sales-invoices/${inv.id}/json/`)}>
                        Download e-Invoice JSON
                      </button>
                    )}
                    {challanEway && !inv.portal_ready && (
                      <button type="button" className="link" onClick={() => openTab(`${API_ROOT}/v1/sales-invoices/${inv.id}/eway-json/`)}>
                        Download e-Way Bill JSON
                      </button>
                    )}
                    {can(session, "submit") && !inv.portal_ready && (
                      <button
                        type="button"
                        className="link"
                        onClick={() =>
                          setPortal({
                            irn: inv.irn,
                            ack_no: inv.ack_no,
                            ack_date: localInput(inv.ack_date),
                            signed_qr: "",
                            eway_bill_no: inv.eway_bill_no,
                            eway_bill_date: localInput(inv.eway_bill_date),
                            eway_valid_until: localInput(inv.eway_valid_until),
                          })
                        }
                      >
                        Enter Portal Numbers
                      </button>
                    )}
                    {can(session, "create") && !editTransport && (
                      <button
                        type="button"
                        className="link"
                        onClick={() => {
                          setEditTransport(true);
                          setJump(true);
                        }}
                      >
                        Update Shipment
                      </button>
                    )}
                    {inv.portal_ready && can(session, "submit") && (
                      <ActionsMenu
                        label="More"
                        title="For when the portal or its connection is down"
                        items={[
                          ...(inv.needs_einvoice ? [{ label: "Download e-Invoice JSON", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${inv.id}/json/`) }] : []),
                          ...(challanEway ? [{ label: "Download e-Way Bill JSON", onClick: () => openTab(`${API_ROOT}/v1/sales-invoices/${inv.id}/eway-json/`) }] : []),
                          {
                            label: "Enter Portal Numbers",
                            onClick: () =>
                              setPortal({
                                irn: inv.irn,
                                ack_no: inv.ack_no,
                                ack_date: localInput(inv.ack_date),
                                signed_qr: "",
                                eway_bill_no: inv.eway_bill_no,
                                eway_bill_date: localInput(inv.eway_bill_date),
                                eway_valid_until: localInput(inv.eway_valid_until),
                              }),
                          },
                        ]}
                      />
                    )}
                  </div>
                  <p className="small">
                    {inv.portal_ready
                      ? (inv.needs_einvoice
                          ? '"Make e-Invoice and e-Way Bill" sends this invoice and its transport to the GST portal; the numbers fill in here and the portal\'s PDFs are kept in Attachments. Made it on the portal yourself? "Fetch from Portal" reads it back (the portal allows this for about 2 days; an e-way bill by its number at any time). '
                          : 'The e-way bill made on its portal can be read back with "Fetch from Portal" once its number is entered. ')
                      : ""}
                    {inv.portal_ready ? "" : inv.needs_einvoice
                      ? 'Upload the JSON on the e-invoice portal: it makes the e-invoice and, with the transport details, the e-way bill. Then type the numbers it gives here with "Enter Portal Numbers". '
                      : "This customer needs no e-invoice; make the e-way bill on its portal if the goods need one. "}
                    {inv.needs_einvoice && !inv.eway_with_einvoice
                      ? "This invoice has services only (job work), so the portal makes no e-way bill with the e-invoice: make it on the e-way bill portal under the goods' Delivery HSN, as on the \"e-Way Bill\" print. "
                      : ""}
                    {inv.has_signed_qr ? "Paste the signed QR again only to change it." : ""}
                  </p>
                </>
              )}
            </Fold>
          )}
          <Fold title="Customer and Billing" open={!submitted} summary={`${inv.customer_name} · ${shortDate(mayEdit ? date : inv.invoice_date)}`}>
            {mayEdit && (
              <Fields>
                <Field name="Invoice Date" required>
                  <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
                </Field>
              </Fields>
            )}
            <Facts
              rows={[
                ["Customer", [inv.customer_name, inv.customer_gstin && `GSTIN ${inv.customer_gstin}`].filter(Boolean).join(" · ")],
                ["Invoice Date", mayEdit ? "" : shortDate(inv.invoice_date)],
                ["Bill From", [inv.bill_from_name, inv.bill_from_gstin && `GSTIN ${inv.bill_from_gstin}`].filter(Boolean).join(" · ")],
                ["Place of Supply", inv.place_of_supply_name],
                ["Bill To", placeText(inv.bill_address)],
                ["Ship To", shipText && shipText !== placeText(inv.bill_address) ? shipText : "As billed"],
                ["Customer's PO", inv.customer_po_no],
                ["Salesman", inv.salesman_name],
              ]}
            />
          </Fold>
          <Fold title={inv.made_by_invoice ? "Pick Lists" : "Delivery Notes"} open={!submitted} summary={inv.made_by_invoice ? inv.pick_list_number : inv.delivery_note_number}>
            <div className="table-scroll">
              <table className="grid">
                <thead>
                  <tr>
                    {inv.made_by_invoice && <th>Pick List</th>}
                    <th>Delivery Note</th>
                    <th>Date</th>
                    <th>Sales Order</th>
                    <th className="num">Cost ₹</th>
                    {mayEdit && several && <th />}
                  </tr>
                </thead>
                <tbody>
                  {inv.delivery_notes.map((n) => (
                    <tr key={n.id}>
                      {inv.made_by_invoice && (
                        <td>
                          <a href={`#/companies/${companyId}/pick-lists?view=${n.pick_list}`}>{n.pick_list_number}</a>
                        </td>
                      )}
                      <td>
                        {n.status === "draft" ? (
                          <span className="small">Made on Submit</span>
                        ) : (
                          <a href={`#/companies/${companyId}/delivery-notes?view=${n.id}`}>
                            {n.number}
                          </a>
                        )}
                      </td>
                      <td>{shortDate(n.note_date)}</td>
                      <td>{n.order_number}</td>
                      <td className="num">{money(n.cost_total)}</td>
                      {mayEdit && several && (
                        <td>
                          <button
                            type="button"
                            className="link danger"
                            disabled={busy}
                            onClick={() =>
                              save(
                                false,
                                noteIds.filter((x) => x !== n.id),
                              )
                            }
                          >
                            Remove
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {mayEdit && more && (
              <>
                <p className="small">
                  {more.length
                    ? "This customer's other picked lists (and older delivery notes) not billed yet, from the same place to the same address on the same credit term:"
                    : "No other picked list of this customer can go on this invoice (not billed, from the same place to the same address, on the same credit term)."}
                </p>
                {more.length > 0 && (
                  <table className="grid">
                    <thead>
                      <tr>
                        <th>Pick List or Note</th>
                        <th>Date</th>
                        <th>Sales Order</th>
                        <th>Customer's PO</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {more.map((n) => (
                        <tr key={`${n.kind}-${n.id}`}>
                          <td>{n.number}</td>
                          <td>{shortDate(n.note_date)}</td>
                          <td>{n.order_number}</td>
                          <td>{n.customer_po_no}</td>
                          <td>
                            <button type="button" className="link" disabled={busy} onClick={() => (n.kind === "pick_list" ? save(false, noteIds, [n.id]) : save(false, [...noteIds, n.id]))}>
                              Add
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </>
            )}
            {mayEdit && (
              <div className="buttons">
                {more ? (
                  <button type="button" className="link" onClick={() => setMore(null)}>
                    Done
                  </button>
                ) : (
                  <button type="button" className="link" onClick={findMore}>
                    Add Pick Lists
                  </button>
                )}
              </div>
            )}
            <p className="small">Several pick lists on one invoice make one e-invoice and one e-way bill. Adding or removing one saves the draft.</p>
          </Fold>
          {(inv.goods ?? []).length > 0 && (
            <Fold title="Goods Going Out" open summary={`${(inv.goods ?? []).length} ${(inv.goods ?? []).length === 1 ? "pick list" : "pick lists"}`}>
              {(inv.goods ?? []).map((n) =>
                goods[n.id] ? (
                  <GoodsGoingOut
                    key={n.id}
                    companyId={companyId}
                    note={n}
                    edit={!!mayEdit && !n.in_place}
                    value={goods[n.id]}
                    onChange={(v) => setGoods((all) => ({ ...all, [n.id]: v }))}
                    openLine={openLine}
                    setOpenLine={setOpenLine}
                  />
                ) : null,
              )}
              {mayEdit && <p className="small">Open a line's bins to send less, or to send from another bin or batch that has the stock free. "Save" brings the quantities to "Items" below.</p>}
            </Fold>
          )}
          {inv.pallet_load && lines.length > 0 && (
            <InvoicePalletLoad
              load={inv.pallet_load}
              edit={can(session, "create") && inv.status !== "cancelled"}
              onSave={async (body) => {
                setError("");
                try {
                  done(await api<Invoice>(`v1/sales-invoices/${inv.id}/pallets/`, body, "POST"));
                  return true;
                } catch (err) {
                  setError(err);
                  return false;
                }
              }}
            />
          )}
          <Fold title="Payment" open={!submitted} summary={[inv.credit_term_name, inv.first_due && `due ${shortDate(inv.first_due)}`].filter(Boolean).join(" · ") || "Due on the invoice date"}>
            <Facts rows={[["Credit Term", [inv.credit_term_name || "None (due on the invoice date)", inv.credit_term_summary && `(${inv.credit_term_summary})`].filter(Boolean).join(" ")]]} />
            <table className="grid">
              <thead>
                <tr>
                  <th>Due On</th>
                  <th className="num">Amount ₹</th>
                </tr>
              </thead>
              <tbody>
                {inv.dues.map((d) => (
                  <tr key={d.due_date}>
                    <td>{shortDate(d.due_date)}</td>
                    <td className="num">{money(d.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">The credit term is the sales order's and cannot be changed here. Due dates are counted from the invoice date.</p>
          </Fold>
          {inv.export && (
            <ExportDetailsBox
              inv={inv}
              details={inv.export}
              mayChange={can(session, "create") && inv.status !== "cancelled"}
              onSaved={done}
            />
          )}
          <Fold title="Items" open summary={`${lines.length} ${lines.length === 1 ? "item" : "items"} · ₹${money(itemsValue)}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th className="num">Qty</th>
                    <th>Unit</th>
                    <th className="num">Rate ₹</th>
                    <th className="num">Taxable ₹</th>
                    <th className="num">GST %</th>
                    <th className="num">GST ₹</th>
                    <th className="num">Amount ₹</th>
                    {lineFob && <th className="num">FOB {inv.export?.currency}</th>}
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l) => (
                    <tr key={l.id}>
                      <td>{l.position}</td>
                      <td>
                        <ItemLink id={l.item} name={l.item_name} />
                        <div className="small">{[l.item_number, `HSN ${l.hsn}`, several && l.note_number, l.rate_source].filter(Boolean).join(" · ")}</div>
                        {l.not_sent && <span className="tag">Not Sent</span>}
                        {inv.export && <LineLicenceNote line={l} unitName={l.unit_name} />}
                      </td>
                      <td className="num">{l.qty}</td>
                      <td>{l.unit_name}</td>
                      <td className="num">{rateText(l.rate)}</td>
                      <td className="num">
                        {money(l.taxable)}
                        {Number(l.discount) > 0 && <div className="small">less {l.discount_pct}%</div>}
                      </td>
                      <td className="num">{l.gst_rate}</td>
                      <td className="num">{money(lineTax(l))}</td>
                      <td className="num">{money(l.amount)}</td>
                      {lineFob && <td className="num">{money(lineFob(l))}</td>}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="small">
              Quantities are what the delivery {several ? "notes" : "note"} sent, at the sales order's rates; neither can be changed here.
              {lineFob && " Each line's FOB is its share of the invoice FOB by value."}
            </p>
          </Fold>
          <Fold title="Charges" open={charges.length > 0} summary={charges.length ? `${charges.length} · ₹${money(chargesValue)}` : "None"}>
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
                      <th>GST %</th>
                      <th className="num">GST ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {charges.map((c, i) => (
                      <tr key={c.id}>
                        <td>{i + 1}</td>
                        <td>
                          <ItemLink id={c.item} name={c.item_name} />
                          <div className="small">SAC {c.sac}</div>
                        </td>
                        <td>{c.basis_label}</td>
                        <td className="num">{c.basis === "fixed" ? "–" : c.rate}</td>
                        <td className="num">{money(c.amount)}</td>
                        <td>{c.gst_rate}</td>
                        <td className="num">{money(Number(c.cgst) + Number(c.sgst) + Number(c.igst))}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="small">{charges.length ? "The sales order's charges, on its first invoice." : "No charges."}</p>
          </Fold>
          {inv.export && (
            <ExportCountedBox
              rows={inv.export_rows ?? []}
              currency={inv.export.currency}
              shippingBill={[inv.export.shipping_bill_no, inv.export.shipping_bill_date && dmy(inv.export.shipping_bill_date)].filter(Boolean).join(" · ")}
            />
          )}
          <div ref={shipBox}>
            <Fold
              title="Transport and Shipment"
              open={!submitted || editTransport || !!inv.shipment}
              summary={[inv.transporter_name, inv.lr_no && `Docket ${inv.lr_no}`, inv.shipment?.status_label, inv.vehicle_no].filter(Boolean).join(" · ")}
            >
              {transportEditable ? (
                <>
                  <Fields>
                    <Field name="Transporter" hint={'From the delivery note; "By Customer" if the customer collects'}>
                      <Combobox create={canAddMasters() ? creatable("courier_account", `companies/${companyId}/couriers`, () => undefined) : undefined}
                        value={transport.transporter}
                        onChange={(v) => setT({ transporter: v })}
                        empty="By Customer"
                        onType={findTransporters}
                        options={transporters.filter((t) => t.is_active || String(t.id) === transport.transporter).map((t) => ({ value: String(t.id), label: t.name }))}
                      />
                    </Field>
                    <Field name="Mode">
                      <Combobox
                        value={transport.mode}
                        onChange={(v) => setT({ mode: v || "road" })}
                        options={MODES.map(([value, label]) => ({
                          value,
                          label,
                        }))}
                      />
                    </Field>
                    <Field name="Vehicle No">
                      <input value={transport.vehicle_no} maxLength={20} placeholder="e.g. WB11D2290" onChange={(e) => setT({ vehicle_no: e.target.value })} />
                    </Field>
                    <Field name="Distance (km)">
                      <input className="num" inputMode="numeric" value={transport.distance_km} onChange={(e) => setT({ distance_km: e.target.value.replace(/\D/g, "") })} />
                    </Field>
                    <Field name="LR No" hint="The LR or docket number. With a transporter, this is the number its tracking follows">
                      <input value={transport.lr_no} maxLength={40} onChange={(e) => setT({ lr_no: e.target.value })} />
                    </Field>
                    <Field name="LR Date">
                      <input type="date" value={transport.lr_date} onChange={(e) => setT({ lr_date: e.target.value })} />
                    </Field>
                    <Field name="Sent On" hint="The day the goods left (dispatched on)">
                      <input type="date" value={transport.dispatched_on} onChange={(e) => setT({ dispatched_on: e.target.value })} />
                    </Field>
                    <Field name="Freight">
                      <Combobox value={transport.freight_terms} onChange={(v) => setT({ freight_terms: v })} empty="Not Said" options={FREIGHT_TERMS.map(([value, label]) => ({ value, label }))} />
                    </Field>
                    <Field name="Charged ₹" hint="The freight amount: what the transporter charges; filled from its API where it gives it">
                      <input className="num" inputMode="decimal" value={transport.freight_amount} placeholder="0.00" onChange={(e) => setT({ freight_amount: e.target.value.replace(/[^\d.]/g, "") })} />
                    </Field>
                  </Fields>
                  {submitted && (
                    <>
                      {inv.portal_ready && inv.eway_bill_no && !inv.eway_cancelled_at && can(session, "submit") ? (
                        <fieldset className="portal-part-b">
                          <legend>e-Way Bill on the Portal (Part B)</legend>
                          <label className="check">
                            <input type="checkbox" checked={partB.send} onChange={(e) => setPartB({ ...partB, send: e.target.checked })} />
                            Also change the vehicle, LR and transporter on e-way bill {inv.eway_bill_no}
                          </label>
                          {partB.send && (
                            <p className="small">
                              A new transporter goes to the portal by its GSTIN (Transporter ID), after the vehicle; once a transporter is set, only that transporter can change the vehicle on the portal. The reason, remark and place are needed only for a new vehicle or LR.
                            </p>
                          )}
                          {partB.send && (
                            <Fields>
                              <Field name="Reason" required>
                                <Combobox value={partB.reason_code} onChange={(v) => setPartB({ ...partB, reason_code: v })} options={VEHICLE_REASONS.map(([value, label]) => ({ value, label }))} />
                              </Field>
                              <Field name="Remark" required>
                                <input value={partB.remark} maxLength={50} onChange={(e) => setPartB({ ...partB, remark: e.target.value })} />
                              </Field>
                              <Field name="Goods At" required hint="The place the goods are at now">
                                <input value={partB.from_place} maxLength={50} placeholder="Town where the new vehicle takes over" onChange={(e) => setPartB({ ...partB, from_place: e.target.value })} />
                              </Field>
                            </Fields>
                          )}
                        </fieldset>
                      ) : (
                        <p className="small">These touch no ledger, so they can change after Submit. Until the portal is connected, make a transport change on the e-way bill portal too.</p>
                      )}
                      <div className="buttons">
                        <button
                          type="button"
                          className="link"
                          onClick={() => {
                            setTransport(transportOf(inv));
                            setEditTransport(false);
                          }}
                        >
                          Cancel
                        </button>
                        <button
                          type="button"
                          disabled={busy || !!portalBusy}
                          onClick={async () => {
                            const toPartB = inv.portal_ready && inv.eway_bill_no && !inv.eway_cancelled_at && can(session, "submit") && partB.send;
                            const moved = transport.vehicle_no !== inv.vehicle_no || transport.lr_no !== inv.lr_no || transport.mode !== inv.mode;
                            const newTransporter = transport.transporter !== (inv.transporter ? String(inv.transporter) : "") && !!transport.transporter;
                            if (toPartB && moved && (!partB.reason_code || !partB.remark.trim() || !partB.from_place.trim())) {
                              setError(new Error("Give the reason, remark and place for the e-way bill, or untick it."));
                              return;
                            }
                            const saved = await act("transport", transportBody(transport));
                            if (saved && toPartB && (moved || newTransporter)) await toPortal("vehicle", false, { ...partB, vehicle: moved, transporter: newTransporter });
                          }}
                        >
                          Save Shipment
                        </button>
                      </div>
                    </>
                  )}
                </>
              ) : (
                <>
                  <Facts
                    rows={[
                      ["Transporter", inv.transporter_name],
                      ["Mode", inv.mode_label],
                      ["Vehicle No", inv.vehicle_no],
                      ["LR / Docket No", inv.lr_no],
                      ["LR Date", shortDate(inv.lr_date)],
                      ["Dispatched On", shortDate(inv.dispatched_on)],
                      ["Distance (km)", inv.distance_km == null ? "" : String(inv.distance_km)],
                      ["Packages", inv.packages == null ? "" : String(inv.packages)],
                      ["Gross Weight (kg)", inv.gross_weight],
                      ["Freight", inv.freight_terms_label],
                      ["Freight Amount", inv.freight_amount == null ? "" : `₹${money(inv.freight_amount)}`],
                    ]}
                  />
                  {inv.shipment?.tracking_link && (
                    <p className="small">
                      <a href={inv.shipment.tracking_link} target="_blank" rel="noreferrer">
                        Track on the transporter's website ↗
                      </a>
                    </p>
                  )}
                </>
              )}
              {inv.shipment && <Tracking shipment={inv.shipment} />}
              {submitted && can(session, "create") && !editTransport && !addStatus && (
                <p className="buttons">
                  <button type="button" className="link" onClick={() => setEditTransport(true)}>
                    Update Shipment
                  </button>
                  {inv.shipment && (
                    <button type="button" className="link" onClick={() => setAddStatus(true)}>
                      Add Status
                    </button>
                  )}
                </p>
              )}
              {addStatus && inv.shipment && (
                <AddStatus
                  shipment={inv.shipment}
                  onCancel={() => setAddStatus(false)}
                  onDone={() => api<Invoice>(`v1/sales-invoices/${inv.id}/`).then(take, (err) => setError(err))}
                />
              )}
            </Fold>
          </div>
          {mayEdit && (
            <Fold title="Notes" summary={notes ? "Internal note" : "None"} open={!!notes}>
              <Fields>
                <Field name="Note" span={3} top hint="An internal note for your own people; not printed.">
                  <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="For your own people; not printed" />
                </Field>
              </Fields>
            </Fold>
          )}
          <OrderAdvancesBox
            companyId={companyId}
            side="customer"
            box={inv.order_advances}
            typed={mayEdit ? advTyped : undefined}
            onType={mayEdit ? setAdvTyped : undefined}
            submitted={submitted}
            cancelUrl={session.user.is_owner && submitted ? `v1/sales-invoices/${inv.id}/advances/cancel/` : undefined}
            onCancelled={(x) => {
              take(x as Invoice);
              setSaved((k) => k + 1);
            }}
          />
          <LedgerPosting url={`v1/sales-invoices/${inv.id}/ledger-posting/`} stamp={`${saved}-${inv.status}`} />
          <StockEntries companyId={companyId} kind="sales_invoice" id={inv.id} stamp={`${saved}-${inv.status}`} />
          <Connections companyId={companyId} kind="sales_invoice" id={inv.id} stamp={`${saved}-${inv.status}`} create={inv.status === "submitted" ? { credit_note: () => void makeCreditNote(companyId, inv.id).catch(setError) } : undefined} />
        </div>
        <DocSide key={portalRuns} type="sales_invoice" id={inv.id} onChange={() => setFiles((n) => n + 1)}>
          <TotalsPanel
            items={charges.length ? itemsValue : undefined}
            charges={charges.length ? chargesValue : undefined}
            discount={{
              gross: Number(inv.items_gross || 0),
              amount: Number(inv.discount_total || 0),
              label: `Invoice Discount${inv.discount_pcts?.length === 1 ? ` ${inv.discount_pcts[0]}%` : ""}`,
            }}
            taxable={Number(inv.taxable_total)}
            cgst={Number(inv.cgst_total)}
            sgst={Number(inv.sgst_total)}
            igst={Number(inv.igst_total)}
            roundOff={Number(inv.round_off)}
            total={Number(inv.total)}
            note={inv.interstate ? "Customer in another state, so IGST." : Number(inv.igst_total) + Number(inv.cgst_total) ? "Same state as the customer, so CGST + SGST." : "No GST: an export."}
          />
          {(inv.credit_notes ?? []).length > 0 && (
            <SidePanel title="Credit Notes">
              {(inv.credit_notes ?? []).map((c) => (
                <div key={c.id} className="side-row">
                  <span>
                    <a href={`#/companies/${companyId}/credit-notes?view=${c.id}`}>
                      {c.number || "Draft"}
                    </a>
                    <span className="small"> · {c.kind_label.replace("Sales Return – ", "Return, ")}</span>
                  </span>
                  <span>₹{money(c.total)}</span>
                </div>
              ))}
            </SidePanel>
          )}
          <SidePanel title="Details">
            <SideRows
              rows={[
                [several ? "Delivery Notes" : "Delivery Note", `${inv.delivery_note_number}${submitted ? " (Billed)" : ""}`],
                [inv.orders.length > 1 ? "Sales Orders" : "Sales Order", inv.order_number],
                ["Number", inv.number || "Given on Submit"],
                ["Made By", inv.created_by_name],
                ...(inv.submitted_at ? ([["Submitted By", inv.submitted_by_name]] as [string, string][]) : []),
              ]}
            />
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="sales_invoice" id={inv.id} stamp={JSON.stringify(inv) + files} />
          </SidePanel>
        </DocSide>
      </div>
      <SaveErrorPopup error={error} fields={{ eway_sub_type: { label: "e-Way Bill Sub-type" } }} />
      {noLedgers && <MissingLedgersPopup refusal={noLedgers} document={`the sales invoice to ${inv.customer_name}`} onClose={() => setNoLedgers(null)} />}
      {problems && (
        <ProblemsPopup
          what="This invoice"
          problems={problems}
          onGo={(position) => {
            setProblems(null);
            const line = (inv.goods ?? []).flatMap((n) => n.lines ?? []).find((l) => l.position === position);
            if (line) setOpenLine(line.id);
            window.setTimeout(() => document.getElementById(`dn-line-${position}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 50);
          }}
          onClose={() => setProblems(null)}
        />
      )}
    </section>
  );
}

/** The docket's tracking: where it is now and its history, newest first. Filled once a day
 * by the transporter's API where it is connected, else typed with "Add Status". */
function Tracking({ shipment: s }: { shipment: Shipment }) {
  const others = s.other_invoices ?? [];
  return (
    <fieldset>
      <legend>Tracking</legend>
      <Facts
        rows={[
          ["Status", s.status_label],
          ["Last Place", s.last_place],
          ["Expected Delivery", shortDate(s.expected_on)],
          ["Last Update", when(s.last_event_at)],
          ["Updated By", s.connected ? `Transporter's API, daily from 7 am${s.checked_at ? ` (last asked ${when(s.checked_at)})` : ""}` : 'Typed here ("Add Status"): this transporter is not connected'],
          ["Delivered On", when(s.delivered_at)],
          ["Received By", s.received_by],
          ["Same Docket On", others.join(", ")],
        ]}
      />
      {s.alerts.length > 0 && <p className="error">Needs attention: {s.alerts.join("; ")}</p>}
      {(s.events ?? []).length > 0 && (
        <table className="pick">
          <thead>
            <tr>
              <th>When</th>
              <th>Status</th>
              <th>Place</th>
              <th>Remarks</th>
              <th>From</th>
            </tr>
          </thead>
          <tbody>
            {(s.events ?? []).map((e) => (
              <tr key={e.id}>
                <td>{when(e.at)}</td>
                <td>
                  <b>{e.status_label}</b>
                  {e.received_by && ` (received by ${e.received_by})`}
                </td>
                <td>{e.place}</td>
                <td>{e.carrier_text}</td>
                <td>{e.source === "Typed" ? e.by || "Typed" : "Transporter"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </fieldset>
  );
}

/** "Add Status": what the transporter said, typed by despatch for a transporter with no API. */
function AddStatus({ shipment, onDone, onCancel }: { shipment: Shipment; onDone: () => void; onCancel: () => void }) {
  const [status, setStatus] = useState("");
  const [stamp, setStamp] = useState(() => localInput(new Date().toISOString()));
  const [place, setPlace] = useState("");
  const [remarks, setRemarks] = useState("");
  const [receivedBy, setReceivedBy] = useState("");
  const [error, setError] = useState<unknown>("");
  const save = async () => {
    setError("");
    try {
      await api(`v1/shipments/${shipment.id}/events/`, {
        status,
        at: new Date(stamp).toISOString(),
        place,
        carrier_text: remarks,
        received_by: status === "delivered" ? receivedBy : "",
      });
      onDone();
    } catch (err) {
      setError(err);
    }
  };
  return (
    <fieldset>
      <legend>Add Status</legend>
      <Fields>
        <Field name="Status">
          <Combobox value={status} onChange={setStatus} empty="Pick a status" options={TRACK_STATUSES.map(([value, label]) => ({ value, label }))} />
        </Field>
        <Field name="When">
          <input type="datetime-local" value={stamp} onChange={(e) => setStamp(e.target.value)} />
        </Field>
        <Field name="Place">
          <input value={place} placeholder="e.g. Nagpur hub" onChange={(e) => setPlace(e.target.value)} />
        </Field>
        {status === "delivered" && (
          <Field name="Received By">
            <input value={receivedBy} onChange={(e) => setReceivedBy(e.target.value)} />
          </Field>
        )}
        <label className="wide">
          Remarks
          <input value={remarks} placeholder="What the transporter said" onChange={(e) => setRemarks(e.target.value)} />
        </label>
      </Fields>
      <ErrorNote error={error} />
      <div className="buttons">
        <button type="button" className="link" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" disabled={!status || !stamp} onClick={save}>
          Save Status
        </button>
      </div>
    </fieldset>
  );
}

/** Read-only facts in the one look (label over value); empty ones are left out. */
function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="kv">
      {rows
        .filter(([, v]) => v)
        .map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
    </dl>
  );
}

const VEHICLE_REASONS: [string, string][] = [
  ["1", "Due to Break Down"],
  ["2", "Due to Transshipment"],
  ["3", "Others"],
  ["4", "First Time"],
];
const EXTEND_REASONS: [string, string][] = [
  ["1", "Natural Calamity"],
  ["2", "Law and Order Situation"],
  ["4", "Transshipment"],
  ["5", "Accident"],
  ["99", "Others"],
];
const EWAY_CANCEL_REASONS: [string, string][] = [
  ["1", "Duplicate"],
  ["2", "Order Cancelled"],
  ["3", "Data Entry Mistake"],
  ["4", "Others"],
];
// The e-invoice portal numbers its reasons in another order than the e-way bill portal.
const EINVOICE_CANCEL_REASONS: [string, string][] = [
  ["1", "Duplicate"],
  ["2", "Data Entry Mistake"],
  ["3", "Order Cancelled"],
  ["4", "Others"],
];

type PortalForm = {
  what: "extend" | "eway" | "einvoice";
  reason_code: string;
  remark: string;
  from_place?: string;
  from_pincode?: string;
  remaining_km?: string;
  in_transit?: boolean;
};

/** The portal allows a cancel only within 24 hours of making. */
const within24 = (iso: string | null) => !!iso && Date.now() - new Date(iso).getTime() < 24 * 3600 * 1000;

/** "Extend Validity", "Cancel e-Way Bill" and "Cancel e-Invoice": what the portal asks for. */
function PortalChange(props: { form: PortalForm; busy: boolean; onChange: (f: PortalForm) => void; onClose: () => void; onSend: () => void }) {
  const f = props.form;
  const set = (patch: Partial<PortalForm>) => props.onChange({ ...f, ...patch });
  const reasons = f.what === "extend" ? EXTEND_REASONS : f.what === "eway" ? EWAY_CANCEL_REASONS : EINVOICE_CANCEL_REASONS;
  const title = f.what === "extend" ? "Extend Validity" : f.what === "eway" ? "Cancel e-Way Bill" : "Cancel e-Invoice";
  return (
    <fieldset className="portal-change">
      <legend>{title}</legend>
      <Fields>
        <Field name="Reason" required>
          <Combobox value={f.reason_code} onChange={(v) => set({ reason_code: v })} options={reasons.map(([value, label]) => ({ value, label }))} />
        </Field>
        <Field name="Remark" required>
          <input value={f.remark} maxLength={f.what === "einvoice" ? 100 : 50} onChange={(e) => set({ remark: e.target.value })} />
        </Field>
        {f.what === "extend" && (
          <>
            <Field name="Goods At" required hint="The place the goods are at now">
              <input value={f.from_place} maxLength={50} onChange={(e) => set({ from_place: e.target.value })} />
            </Field>
            <Field name="PIN Code" required hint="The PIN code of the place the goods are at">
              <input value={f.from_pincode} inputMode="numeric" maxLength={6} onChange={(e) => set({ from_pincode: e.target.value.replace(/\D/g, "") })} />
            </Field>
            <Field name="Km to Go" required hint="The distance still to go, in km">
              <input className="num" inputMode="numeric" value={f.remaining_km} onChange={(e) => set({ remaining_km: e.target.value.replace(/\D/g, "") })} />
            </Field>
            <label className="check">
              <input type="checkbox" checked={!!f.in_transit} onChange={(e) => set({ in_transit: e.target.checked })} />
              Goods are standing (in a warehouse or yard), not moving
            </label>
          </>
        )}
      </Fields>
      <p className="small">
        {f.what === "extend"
          ? "The portal gives more days only in the 8 hours before or after the e-way bill runs out."
          : f.what === "eway"
            ? "The portal allows this only within 24 hours of making the e-way bill, and only if the receiver has not accepted it."
            : "The portal allows this only within 24 hours of making it, and only after the e-way bill is cancelled. Then cancel the invoice here with \"Cancel Invoice\"."}
      </p>
      <div className="buttons">
        <button type="button" className="link" onClick={props.onClose}>
          Close
        </button>
        <button
          type="button"
          className={f.what === "extend" ? undefined : "link danger"}
          disabled={props.busy || !f.reason_code || !f.remark.trim() || (f.what === "extend" && (!f.from_place?.trim() || (f.from_pincode ?? "").length !== 6 || !Number(f.remaining_km)))}
          onClick={props.onSend}
        >
          {props.busy ? "Sending…" : title}
        </button>
      </div>
    </fieldset>
  );
}

/** Goods Stay in Place (Sidharth, 2026-12-04, preview mockups/inter-company/2): what this invoice made in
 * the buying group company, or will make on Submit. */
function InPlaceNote({ inv }: { inv: Invoice }) {
  const m = inv.in_place_made;
  if (!m) {
    return (
      <p className="use-note">
        <b>Goods Stay in Place:</b> {inv.customer_name} is our group company at the same premises. Submit (Owner only) also makes and submits its
        Purchase Order, Goods Receipt (same bins, batches and bags) and Purchase Invoice, with this invoice's PDF attached.
      </p>
    );
  }
  const at = (page: string, id: number) => `#/companies/${m.company}/${page}?view=${id}`;
  return (
    <p className={m.cancelled ? "use-note" : "ok-note"}>
      <b>Goods Stay in Place:</b> {m.cancelled ? "was transferred to" : "transferred to"} <b>{m.company_name}</b> without moving. Made and
      submitted there: Purchase Order <a href={at("purchase-orders", m.purchase_order)}>{m.purchase_order_number}</a>, Goods Receipt{" "}
      <a href={at("goods-receipts", m.goods_receipt)}>{m.goods_receipt_number}</a> and Purchase Invoice{" "}
      <a href={at("purchase-invoices", m.purchase_invoice)}>{m.purchase_invoice_number}</a>
      {m.cancelled ? ", all cancelled with this invoice." : ". Cancelling this invoice cancels them too."}
    </p>
  );
}

const TERMS = ["FOB", "CIF", "CFR", "EXW"].map((t) => ({ value: t, label: t }));
const dmy = (d: string) => d.split("-").reverse().join("-");

/** "Export Details" on an overseas customer's Sales Invoice. Open to change on a
 * draft and after Submit (they post nothing); the shipping bill only after Submit. */
function ExportDetailsBox({
  inv,
  details,
  mayChange,
  onSaved,
}: {
  inv: Invoice;
  details: ExportDetails;
  mayChange: boolean;
  onSaved: (i: Invoice) => void;
}) {
  const submitted = inv.status === "submitted";
  const fresh = (d: ExportDetails) => ({ ...d, shipping_bill_date: d.shipping_bill_date ?? "", shipment: { ...(d.shipment ?? {}) } as ExportShipment });
  const [f, setF] = useState(fresh(details));
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>("");
  useEffect(() => setF(fresh(details)), [details]);
  const set = (patch: Partial<typeof f>) => setF({ ...f, ...patch });
  // A draft is filled in place; after Submit "Change" opens the fields (like the shipment box).
  const open = mayChange && (!submitted || editing);
  const missing = !details.currency || !details.rate || !details.port_of_loading;
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      const got = await api<Invoice>(
        `v1/sales-invoices/${inv.id}/export/`,
        {
          currency: f.currency,
          rate: f.rate || null,
          terms: f.terms,
          port_of_loading: f.port_of_loading,
          port_of_discharge: f.port_of_discharge,
          freight: f.freight || null,
          insurance: f.insurance || null,
          shipping_bill_no: submitted ? f.shipping_bill_no : "",
          shipping_bill_date: submitted && f.shipping_bill_date ? f.shipping_bill_date : null,
          shipment: Object.fromEntries(Object.entries(f.shipment).filter(([k, v]) => v !== "" && !k.endsWith("_name"))),
        },
        "POST",
      );
      setEditing(false);
      onSaved(got);
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const cur = details.currency || "FC";
  const summary = [
    details.currency && details.rate ? `${details.currency} at ₹${details.rate}` : "Currency and rate needed",
    details.fob_fc && `FOB ${details.currency} ${money(details.fob_fc)}`,
    details.shipping_bill_no ? `Shipping Bill ${details.shipping_bill_no}` : submitted ? "Shipping bill awaited" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const shown = (v: string | null | undefined) => v || "–";
  return (
    <Fold title="Export Details" open={!submitted || missing || !details.shipping_bill_no || editing} summary={summary}>
      {open ? (
        <Fields>
          <Field name="Export Type" hint={"An overseas customer's invoice carries no GST"}>
            <input value="Under LUT (no IGST)" readOnly />
          </Field>
          <Field name="Currency" required>
            <input value={f.currency} maxLength={3} placeholder="USD" onChange={(e) => set({ currency: e.target.value.toUpperCase() })} />
          </Field>
          <Field name="Rate ₹" required hint="The exchange rate: the customs notified rate on the invoice date">
            <input value={f.rate} inputMode="decimal" onChange={(e) => set({ rate: e.target.value })} />
          </Field>
          <Field name="Terms">
            <Combobox value={f.terms} onChange={(v) => set({ terms: v })} empty="Not given" options={TERMS} />
          </Field>
          <Field name="Loading Port" required>
            <input value={f.port_of_loading} maxLength={6} placeholder="INCCU1" onChange={(e) => set({ port_of_loading: e.target.value.toUpperCase() })} />
          </Field>
          <Field name="Discharge Port">
            <input value={f.port_of_discharge} maxLength={60} placeholder="DEHAM Hamburg" onChange={(e) => set({ port_of_discharge: e.target.value })} />
          </Field>
          <Field name={<>Freight {cur}</>}>
            <input value={f.freight} inputMode="decimal" onChange={(e) => set({ freight: e.target.value })} />
          </Field>
          <Field name={<>Insurance {cur}</>}>
            <input value={f.insurance} inputMode="decimal" onChange={(e) => set({ insurance: e.target.value })} />
          </Field>
          <ShipmentFields value={f.shipment} onChange={(patch) => set({ shipment: { ...f.shipment, ...patch } })} />
          {submitted && (
            <>
              <Field name="SB No" hint="The shipping bill number. With it the export counts on its licences">
                <input value={f.shipping_bill_no} maxLength={20} inputMode="numeric" onChange={(e) => set({ shipping_bill_no: e.target.value })} />
              </Field>
              <Field name="SB Date" hint="The shipping bill date">
                <input type="date" value={f.shipping_bill_date} onChange={(e) => set({ shipping_bill_date: e.target.value })} />
              </Field>
            </>
          )}
        </Fields>
      ) : (
        <SideRows
          rows={[
            ["Export Type", "Under LUT (no IGST)"],
            ["Currency · Exchange Rate", details.currency ? `${details.currency} · ₹${shown(details.rate)}` : "–"],
            ["Terms", shown(details.terms)],
            ["Port Of Loading", shown(details.port_of_loading)],
            ["Port Of Discharge", shown(details.port_of_discharge)],
            [`Freight ${cur}`, details.freight ? money(details.freight) : "–"],
            [`Insurance ${cur}`, details.insurance ? money(details.insurance) : "–"],
            ["Shipping Bill", details.shipping_bill_no ? `${details.shipping_bill_no} · ${dmy(details.shipping_bill_date ?? "")}` : "Not typed yet"],
            ...shipmentRows(details.shipment ?? {}),
          ]}
        />
      )}
      <SideRows
        rows={[
          [`Invoice Value ${cur}`, details.value_fc ? money(details.value_fc) : "–"],
          [`FOB ${cur}`, details.fob_fc ? `${money(details.fob_fc)} (₹${money(details.fob_inr ?? 0)})` : "–"],
          ["Country Of Destination", shown(details.country)],
        ]}
      />
      <p className="small">
        FOB is the invoice value at the exchange rate, less freight and insurance. "Currency", "Exchange Rate" and "Port Of Loading" are
        needed before Submit. {submitted ? "" : 'The "Shipping Bill No" is typed after Submit.'}
      </p>
      <ErrorNote error={error} />
      {mayChange && (
        <p>
          {open ? (
            <>
              <button type="button" disabled={busy} onClick={() => void save()}>
                {busy ? "Saving…" : "Save Export Details"}
              </button>
              {submitted && (
                <button
                  type="button"
                  className="link"
                  onClick={() => {
                    setEditing(false);
                    setF(fresh(details));
                  }}
                >
                  Cancel
                </button>
              )}
            </>
          ) : (
            <button type="button" className="link" onClick={() => setEditing(true)}>
              {details.shipping_bill_no ? "Change" : "Type Shipping Bill"}
            </button>
          )}
        </p>
      )}
    </Fold>
  );
}

/** The "Shipment" fields of an export invoice: carriage, vessel, container and bill of lading. */
function ShipmentFields({ value: v, onChange: set }: { value: ExportShipment; onChange: (patch: ExportShipment) => void }) {
  const agents = useItemSearch<PartyPick>("v1/parties/?side=customs_agent", [v.customs_agent]);
  const forwarders = useItemSearch<PartyPick>("v1/parties/?side=freight_forwarder", [v.forwarder]);
  return (
    <>
      <label>
        Pre-Carriage By
        <input value={v.pre_carriage ?? ""} maxLength={40} placeholder="Road" onChange={(e) => set({ pre_carriage: e.target.value })} />
      </label>
      <label>
        Place Of Receipt
        <input value={v.place_of_receipt ?? ""} maxLength={60} placeholder="Maheshtala, Kolkata" onChange={(e) => set({ place_of_receipt: e.target.value })} />
      </label>
      <label>
        Vessel / Flight
        <input value={v.vessel ?? ""} maxLength={60} placeholder="MSC Kalina" onChange={(e) => set({ vessel: e.target.value })} />
      </label>
      <label>
        Voyage
        <input value={v.voyage ?? ""} maxLength={20} placeholder="247W" onChange={(e) => set({ voyage: e.target.value })} />
      </label>
      <label>
        Container No
        <input value={v.container_no ?? ""} maxLength={60} placeholder="MSKU4417820" onChange={(e) => set({ container_no: e.target.value.toUpperCase() })} />
      </label>
      <label>
        Container Size
        <Combobox value={v.container_size ?? ""} empty="Not given" options={SIZES} onChange={(x) => set({ container_size: x })} />
      </label>
      <label>
        Seal No
        <input value={v.seal_no ?? ""} maxLength={40} onChange={(e) => set({ seal_no: e.target.value })} />
      </label>
      <label>
        Stuffing
        <Combobox value={v.stuffing ?? ""} empty="Not given" options={STUFFING} onChange={(x) => set({ stuffing: x })} />
      </label>
      <label>
        Booking No
        <input value={v.booking_no ?? ""} maxLength={40} onChange={(e) => set({ booking_no: e.target.value })} />
      </label>
      <label>
        Bill Of Lading No
        <input value={v.bl_no ?? ""} maxLength={40} onChange={(e) => set({ bl_no: e.target.value })} />
      </label>
      <label>
        Bill Of Lading Date
        <input type="date" value={v.bl_date ?? ""} onChange={(e) => set({ bl_date: e.target.value })} />
      </label>
      <label>
        Customs Agent
        <Combobox
          value={v.customs_agent ? String(v.customs_agent) : ""}
          empty="Not picked"
          placeholder="Type to search agents…"
          onType={agents.onType}
          options={partyOptions(agents.items, v.customs_agent, v.customs_agent_name)}
          onChange={(x) => set({ customs_agent: x ? Number(x) : null, customs_agent_name: agents.items.find((p) => String(p.id) === x)?.name ?? "" })}
        />
        <Hint>Suppliers ticked "Customs Agent" under Exports</Hint>
      </label>
      <label>
        Freight Forwarder
        <Combobox
          value={v.forwarder ? String(v.forwarder) : ""}
          empty="Not picked"
          placeholder="Type to search forwarders…"
          onType={forwarders.onType}
          options={partyOptions(forwarders.items, v.forwarder, v.forwarder_name)}
          onChange={(x) => set({ forwarder: x ? Number(x) : null, forwarder_name: forwarders.items.find((p) => String(p.id) === x)?.name ?? "" })}
        />
      </label>
      <label>
        Cut-Off
        <input value={v.cut_off ?? ""} maxLength={30} placeholder="13-01-2027 18:00" onChange={(e) => set({ cut_off: e.target.value })} />
      </label>
      <label>
        Advance Received
        <input className="num" inputMode="decimal" value={v.advance_received ?? ""} onChange={(e) => set({ advance_received: e.target.value })} />
        <Hint>In the invoice's currency; the bank letter asks for the rest</Hint>
      </label>
      <label>
        Advance Date
        <input type="date" value={v.advance_date ?? ""} onChange={(e) => set({ advance_date: e.target.value })} />
      </label>
      <label>
        Advance Bank Reference
        <input value={v.advance_ref ?? ""} maxLength={40} placeholder="IRM number" onChange={(e) => set({ advance_ref: e.target.value })} />
      </label>
      <label>
        LC No
        <input value={v.lc_no ?? ""} maxLength={40} placeholder="Only for a letter of credit" onChange={(e) => set({ lc_no: e.target.value })} />
      </label>
    </>
  );
}

type PartyPick = { id: number; name: string };
/** Picker options, keeping the saved party even before its search has run. */
const partyOptions = (found: PartyPick[], id: number | null | undefined, name: string | undefined) => {
  const opts = found.map((p) => ({ value: String(p.id), label: p.name }));
  if (id && !opts.some((o) => o.value === String(id))) opts.unshift({ value: String(id), label: name || `#${id}` });
  return opts;
};

function shipmentRows(v: ExportShipment): [string, string][] {
  const rows: [string, string][] = [
    ["Pre-Carriage · Place Of Receipt", [v.pre_carriage, v.place_of_receipt].filter(Boolean).join(" · ")],
    ["Vessel · Voyage", [v.vessel, v.voyage].filter(Boolean).join(" · ")],
    ["Container · Seal", [v.container_no, SIZES.find((x) => x.value === v.container_size)?.label, v.seal_no && `Seal ${v.seal_no}`].filter(Boolean).join(" · ")],
    ["Stuffing", STUFFING.find((x) => x.value === v.stuffing)?.label ?? ""],
    ["Booking No", v.booking_no ?? ""],
    ["Bill Of Lading", [v.bl_no, v.bl_date && dmy(v.bl_date)].filter(Boolean).join(" · ")],
    ["Customs Agent", v.customs_agent_name ?? ""],
    ["Freight Forwarder", [v.forwarder_name, v.cut_off && `cut-off ${v.cut_off}`].filter(Boolean).join(" · ")],
    ["Advance Received", [v.advance_received, v.advance_date && dmy(v.advance_date), v.advance_ref].filter(Boolean).join(" · ")],
    ["LC No", v.lc_no ?? ""],
  ];
  return rows.filter(([, x]) => x);
}
