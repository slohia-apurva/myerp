import { ItemLink } from "./ItemLink";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { MadeBy, MadeByNote } from "./InPlace";
import { HoldBanner, useHold } from "./HoldBanner";
import { BatchLink } from "./BatchLink";
import { TransitInsuranceView, type OrderInsurance } from "./Insurance";
import { useTransporterSearch } from "./Shipments";
import { StockEntries } from "./StockEntries";
import { api, type SignedIn } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { BillCheckBox, BillCheckPopup, billCheckOf, CHALLAN_WORDS } from "./BillCheck";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, canAddMasters, closeThisTab, creatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { GrnPrint, PRINT_KINDS, type PrintKind } from "./GrnPrint";
import { LedgerPosting, MissingLedgersPopup, missingLedgersOf, type MissingLedgers } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useOnReturn, useReturns } from "./Refresh";
import { usePeopleSearch } from "./SalesPeople";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts, type SavedDraft } from "./Connections";
import { answersOf, ChecksTable, type CheckAnswer, type CheckRow } from "./QualityInspections";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Purchase > Goods Receipt: what arrived against a supplier's purchase orders, and
 * which bins and batches it went into. Submit posts the stock (Dr Stock, Cr Goods Received
 * but Bills not Received) at the order rates plus the order's charges to stock. */

export type Putaway = {
  location: number | null;
  location_name: string;
  batch: number | null;
  batch_number: string;
  new_batch: boolean;
  mfg_date: string | null;
  expiry_date: string | null;
  qty: string;
  packages: number | null;
  package_type: string;
  package_type_label: string;
  package_qty: string | null;
};
export type PackageRow = {
  id: number;
  seq: number;
  number: string;
  kind_label: string;
  item_name: string;
  item_number: string;
  /** Bill and Hold: the customer's own item code and whose it is (both blank otherwise). */
  customer_item_number?: string;
  customer_item_for?: string;
  /** Bill and Hold, on a customer's Stock Receipt: our item code the bag came in as. */
  our_item_number?: string;
  batch: string;
  expiry_date: string | null;
  location: number;
  location_name: string;
  qty: string;
  left_qty: string;
  unit_name: string;
  status: string;
  status_label: string;
  position: number;
  of_count: number;
};
export type LineInfo = {
  order_line: number;
  order: number;
  order_number: string;
  order_position: number;
  item: number;
  item_name: string;
  item_number: string;
  /** Bill and Hold: "Customer Item IT-009001 (…)" for an item bought for one customer, else empty. */
  held_as?: string;
  batch_tracked: boolean;
  qc_required: boolean;
  unit: number;
  unit_name: string;
  rate: string;
  ordered: string;
  earlier: string;
};
export type ReceiptLine = LineInfo & {
  received_qty: string;
  rejected_qty: string;
  accepted_qty: string;
  value: string;
  charges_value: string;
  putaways: Putaway[];
};
/** A charge on the receipt's orders and what it added to each line's stock value (2026-12-04). */
type ReceiptCharge = {
  item: number;
  item_name: string;
  sac: string;
  order_number: string;
  order_amount: string;
  add_to_stock: string;
  add_to_stock_label: string;
  amount: string;
  lines: { position: number; item_name: string; amount: string }[];
};
export type GoodsReceipt = {
  /** Goods Stay in Place: the group company's Sales Invoice that made it. */
  made_by?: MadeBy | null;
  id: number;
  company: number;
  number: string;
  status: string;
  status_label: string;
  supplier: number;
  supplier_name: string;
  branch: number;
  branch_name: string;
  receipt_date: string;
  orders: number[];
  order_numbers: string[];
  /** The transit insurance of its orders (Sidharth, 2026-11-18). */
  insurance?: (OrderInsurance & { order: string })[];
  challan_no: string;
  challan_date: string | null;
  transporter: number | null;
  transporter_name: string;
  lr_no: string;
  vehicle_no: string;
  eway_bill_no: string;
  received_by: number | null;
  received_by_name: string;
  currency: string;
  exchange_rate: string | null;
  qc_cartons: string;
  qc_batch_print: string;
  qc_by: number | null;
  qc_by_name: string;
  /** Quality inspections of its batches: Waiting, Passed, Failed or "" (list; 2026-12-12). */
  qc?: string;
  /** The company's Receipt Checks as answered on this receipt (Admin › Quality Settings). */
  receipt_checks?: CheckRow[];
  inspections?: { id: number; number: string; status: string; status_label: string; result: string; result_label: string; item_name: string; batch_number: string }[];
  notes: string;
  stock_value: string;
  accepted_total: string;
  cancel_reason: string;
  /** What Submit did for Bill and Hold sales orders (Sidharth, 2026-12-01), one row per order. */
  bill_and_hold?: HeldRow[];
  submitted_at: string | null;
  submitted_by_name: string;
  /** What suppliers have still to bill (submitted receipts; Sidharth, 2026-11-28). */
  bill_pending_value: string;
  billed_state: "" | "none" | "part" | "billed";
  bill_lines: BillLine[];
  /** Supplier bills saved as drafts against it, not yet submitted (list only). */
  draft_bills?: { id: number; bill_no: string }[];
  lines?: ReceiptLine[];
  packages?: PackageRow[];
  charges?: ReceiptCharge[];
};
type BillLine = { item_name: string; item_number: string; unit_name: string; accepted_qty: string; billed_qty: string; pending_qty: string };
/** batch_number: the batch asked for on the order; batch: the item's batch of that number, if any. */
type PendingLine = LineInfo & { pending: string; batch_number?: string; batch?: number | null };
type PendingOrder = {
  id: number;
  number: string;
  order_date: string;
  supplier: number;
  branch: number;
  branch_name: string;
  state_code: string;
  currency: string;
  transporter: number | null;
  lines: PendingLine[];
};
type Place = { id: number; branch: number; kind: string; name: string; is_default: boolean; purpose: string };
type Setup = {
  branches: { id: number; name: string; state_code: string }[];
  locations: Place[];
  /** Each branch's In Customs Bond place, offered on import receipts only. */
  bond_places?: Record<string, { id: number; name: string }>;
  /** Masters › People ticked "Stores": for Received By and QC By. */
  suppliers: { id: number; name: string }[];
  package_types: [string, string][];
  can_submit: boolean;
  can_cancel: boolean;
  can_create: boolean;
  today: string;
  /** Admin › Quality Settings "Receipt Checks", unanswered, for a new receipt. */
  receipt_checks?: CheckRow[];
};
type BatchRow = { id: number; number: string; mfg_date: string | null; expiry_date: string | null; status_label: string };

const base = (companyId: number) => `#/companies/${companyId}/goods-receipts`;

type HeldRow = {
  order: number;
  order_number: string;
  delivery_note?: number;
  delivery_note_number?: string;
  stock_receipt?: number;
  stock_receipt_number?: string;
  invoice?: number;
  error: string;
};

/** Bill and Hold: the goods this receipt brought for a customer's order were billed
 * and kept here as theirs at once, or why that could not be done. */
function HeldNote({ companyId, rows }: { companyId: number; rows: HeldRow[] }) {
  const at = (page: string, id?: number) => `#/companies/${companyId}/${page}?view=${id}`;
  return (
    <>
      {rows.map((h) =>
        h.error ? (
          <p key={h.order} className="use-note">
            <b>Bill and Hold not done</b> for Sales Order <a href={at("sales-orders", h.order)}>{h.order_number}</a>: {h.error} Put it right, then press "Bill and
            Hold Now" on the order.
          </p>
        ) : (
          <p key={h.order} className="ok-note">
            <b>Bill and Hold</b> for Sales Order <a href={at("sales-orders", h.order)}>{h.order_number}</a>: Delivery Note{" "}
            <a href={at("delivery-notes", h.delivery_note)}>{h.delivery_note_number}</a> and the customer's Stock Receipt{" "}
            <a href={at("stock-receipts", h.stock_receipt)}>{h.stock_receipt_number}</a> made and submitted; the{" "}
            <a href={at("sales-invoices", h.invoice)}>Sales Invoice</a> is a draft for you to check and submit.
          </p>
        ),
      )}
    </>
  );
}
const showDate = (iso: string | null) => (iso ? longDate(iso) : "");
const shortDate = (iso: string | null) => (iso ? iso.split("-").reverse().join("-") : "");
/** 600.000000 -> 600, 12.500000 -> 12.5 */
const qty = (v: string | number) => String(Number(v));
const CARTONS = [
  { value: "ok", label: "OK" },
  { value: "damaged", label: "Damaged" },
];
const PRINTS = [
  { value: "matches", label: "Matches" },
  { value: "wrong", label: "Wrong / Missing" },
];
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");

/** "Create ▾" on a submitted receipt: the documents that follow from it. */
const createFromReceipt = (companyId: number, id: number, drafts: Record<string, SavedDraft>, imported = false, billed = false) => [
  // Made by Submit for batches held in Quarantine: only ever opened, never started here.
  ...(drafts.quality_inspection ? [draftOr(companyId, drafts, "quality_inspection", { label: "Quality Inspection", onClick: () => undefined })] : []),
  ...(imported ? [draftOr(companyId, drafts, "bill_of_entry", { label: "Bill of Entry (customs duty)", onClick: () => openTab(`#/companies/${companyId}/bills-of-entry?form=new&receipt=${id}`) })] : []),
  draftOr(companyId, drafts, "purchase_invoice", { label: "Purchase Invoice (supplier's bill)", onClick: () => openTab(`#/companies/${companyId}/purchase-invoices?form=new&receipt=${id}`) }),
  draftOr(companyId, drafts, "purchase_return", { label: "Purchase Return (goods sent back)", onClick: () => openTab(`#/companies/${companyId}/purchase-returns?form=new&receipt=${id}`) }),
  draftOr(companyId, drafts, "supplier_complaint", {
    label: "Supplier Complaint (against its bill)",
    disabled: !billed,
    title: billed ? undefined : "Bill the receipt first: a complaint is made against the supplier's bill",
    onClick: () => openTab(`#/companies/${companyId}/supplier-complaints?form=new&receipt=${id}`),
  }),
];

function useSetup(companyId: number) {
  const [setup, setSetup] = useState<Setup | null>(null);
  // refresh returns the request, so "Create …" can wait for the new person.
  const refresh = useCallback(
    () => api<Setup>(`v1/companies/${companyId}/goods-receipts/setup/?search=1`).then(setSetup, () => setSetup(null)),
    [companyId],
  );
  useEffect(() => {
    refresh();
  }, [refresh]);
  useOnReturn(refresh);
  return { setup, refresh };
}

/** Each item's batches, fetched once per item. */
function useBatches(itemIds: number[]) {
  const [batches, setBatches] = useState<Record<number, BatchRow[]>>({});
  const key = [...new Set(itemIds)].sort().join(",");
  useEffect(() => {
    key
      .split(",")
      .filter(Boolean)
      .map(Number)
      .filter((id) => !(id in batches))
      .forEach((id) =>
        api<BatchRow[]>(`v1/batches/?item=${id}`).then(
          (rows) => setBatches((b) => ({ ...b, [id]: rows })),
          () => setBatches((b) => ({ ...b, [id]: [] })),
        ),
      );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return batches;
}

export function GoodsReceiptsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  const can = (p: string) => session.permissions.includes(`purchase.${p}`) || session.permissions.includes(`stock.${p}`);
  if (form && can("create"))
    return <ReceiptFormTab companyId={companyId} form={form} mayAddPeople={session.permissions.includes("masters.edit")} />;
  const print = Number(hashParam("print"));
  if (print > 0) {
    const layout = (hashParam("layout") ?? "note") as PrintKind;
    const only = (hashParam("only") ?? "").split(",").map(Number).filter(Boolean);
    return <GrnPrint id={print} kind={PRINT_KINDS.includes(layout) ? layout : "note"} only={only} />;
  }
  if (view > 0) return <ReceiptView companyId={companyId} id={view} />;
  return <ReceiptList companyId={companyId} canCreate={can("create")} canBill={session.permissions.includes("purchase.create")} />;
}

/** "Print ▾": the receipt's layouts (Sidharth, 2026-11-15). Labels print the ticked bags,
 * else all of them. */
function printMenu(companyId: number, id: number | null, opts: { submitted?: boolean; bags?: number[] } = {}) {
  const open = (layout: PrintKind) => () => {
    if (!id) return;
    const only = layout === "labels" || layout === "small" || layout === "sheet" ? (opts.bags ?? []) : [];
    openTab(`${base(companyId)}?print=${id}&layout=${layout}${only.length ? `&only=${only.join(",")}` : ""}`);
  };
  const noBags = opts.submitted ? undefined : "Bags get their numbers on Submit";
  const noSubmit = opts.submitted ? undefined : "Samples are labelled once the receipt is submitted";
  return [
    { label: "Goods Receipt Note", onClick: open("note") },
    { label: "Office Copy (with postings)", onClick: open("office") },
    { label: "Bin Sheets (A4)", onClick: open("bins") },
    { label: "Bag Labels (label printer, 100 × 50 mm)", onClick: open("labels"), disabled: !opts.submitted, title: noBags },
    { label: "Bag Labels (small label printer, 38 × 25 mm)", onClick: open("small"), disabled: !opts.submitted, title: noBags },
    { label: "Bag Labels (A4 sheet, 24 per page)", onClick: open("sheet"), disabled: !opts.submitted, title: noBags },
    { label: "Retention Sample Labels (label printer, 100 × 50 mm)", onClick: open("samples"), disabled: !opts.submitted, title: noSubmit },
    { label: "Retention Sample Labels (small label printer, 38 × 25 mm)", onClick: open("samplesmall"), disabled: !opts.submitted, title: noSubmit },
    { label: "Retention Sample Labels (A4 sheet, 24 per page)", onClick: open("samplesheet"), disabled: !opts.submitted, title: noSubmit },
    { label: "Download PDF", onClick: open("note") },
  ];
}

// The list ----------------------------------------------------------------------

const VIEWS = [
  { value: "all", label: "All" },
  { value: "draft", label: "Drafts" },
  { value: "submitted", label: "Submitted" },
  { value: "unbilled", label: "Bills Pending" },
  { value: "cancelled", label: "Cancelled" },
];
/** Whole days from the receipt date to today. */
const daysSince = (date: string) => Math.max(0, Math.floor((Date.now() - new Date(`${date}T00:00:00`).getTime()) / 86400000));
const BILLED_LABELS: Record<string, string> = { none: "Not billed", part: "Part billed", billed: "Billed" };
const draftBillsText = (r: GoodsReceipt) => (r.draft_bills ?? []).map((b) => `Draft bill ${b.bill_no || "(no bill no)"}`).join(", ");
/** A draft bill's goods still wait for a submitted bill; the tag names the draft and opens it
 * (Sidharth, 2026-11-28). */
function BilledTag({ r }: { r: GoodsReceipt }) {
  const drafts = r.draft_bills ?? [];
  if (!drafts.length) return <span className="pill warn">{BILLED_LABELS[r.billed_state] ?? ""}</span>;
  return (
    <>
      {drafts.map((b) => (
        <a
          key={b.id}
          className="pill warn"
          href={`#/companies/${r.company}/purchase-invoices?view=${b.id}`}
          title="Saved but not submitted: open it and Submit to bill these goods"
          onClick={(e) => {
            e.stopPropagation();
            if (e.ctrlKey || e.metaKey) return;
            e.preventDefault();
            openTab(`#/companies/${r.company}/purchase-invoices?view=${b.id}`);
          }}
        >
          {`Draft bill ${b.bill_no || "(no bill no)"}`}
        </a>
      ))}
    </>
  );
}
const COLUMNS: Column<GoodsReceipt>[] = [
  { key: "number", label: "GRN No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${shortDate(r.receipt_date)} ${showDate(r.receipt_date)}`, cell: (r) => shortDate(r.receipt_date) },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "branch", label: "Warehouse", standard: true, text: (r) => r.branch_name, cell: (r) => r.branch_name },
  { key: "orders", label: "Purchase Orders", standard: true, sort: false, text: (r) => r.order_numbers.join(" "), cell: (r) => r.order_numbers.join(", ") },
  { key: "challan", label: "Challan No", standard: true, text: (r) => r.challan_no, cell: (r) => r.challan_no },
  {
    key: "value",
    label: "Stock Value ₹",
    standard: true,
    num: true,
    text: (r) => `${r.stock_value} ${money(r.stock_value)}`,
    total: (r) => Number(r.stock_value),
    cell: (r) => (r.status === "submitted" ? money(r.stock_value) : ""),
  },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
  { key: "qc", label: "Quality", sort: false, text: (r) => r.qc ?? "", cell: (r) => (r.qc ? <span className={r.qc === "Passed" ? "pill on" : r.qc === "Failed" ? "pill bad" : "pill warn"}>{r.qc}</span> : "") },
];
/** "Bills Pending": submitted receipts the supplier has still to bill, with how long they have
 * waited and what is pending (Sidharth, 2026-11-28, preview grn-pending-bills/2). */
const UNBILLED_COLUMNS: Column<GoodsReceipt>[] = [
  ...COLUMNS.filter((c) => c.key !== "value" && c.key !== "status"),
  {
    key: "days",
    label: "Days Waiting",
    standard: true,
    num: true,
    text: (r) => String(daysSince(r.receipt_date)),
    cell: (r) => {
      const days = daysSince(r.receipt_date);
      return days > 30 ? <span className="late" title="Waiting over 30 days for the bill">{days}</span> : days;
    },
  },
  { ...COLUMNS.find((c) => c.key === "value")!, cell: (r) => money(r.stock_value) },
  {
    key: "pending",
    label: "Bill Pending ₹",
    standard: true,
    num: true,
    sort: false,
    total: (r) => Number(r.bill_pending_value),
    cell: (r) => money(r.bill_pending_value),
  },
  {
    key: "billed",
    label: "Billed",
    standard: true,
    nowrap: true,
    sort: false,
    cell: (r) => <BilledTag r={r} />,
  },
];

function ReceiptList({ companyId, canCreate, canBill }: { companyId: number; canCreate: boolean; canBill: boolean }) {
  const [view, setView] = useKept("GoodsReceipts.view", () => listStart("all").view);
  const unbilled = view === "unbilled";
  // 25 receipts a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<GoodsReceipt>({
    name: "GoodsReceipts",
    list: unbilled ? "goods-receipts-unbilled" : "goods-receipts",
    url: `v1/companies/${companyId}/goods-receipts/?view=${view}`,
    all: unbilled ? UNBILLED_COLUMNS : COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("GoodsReceipts.selectedId", null);
  useCreated("goods_receipt_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  useEffect(() => {
    const open = Number(hashParam("open"));
    if (open && shown.some((r) => r.id === open)) setSelectedId(open);
  }, [shown]);
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Goods receipts: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Goods Receipt"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "receipt" : "receipts"}`}
        actions={
          <>
            {canCreate && (
              <button
                type="button"
                className="secondary"
                disabled={selected?.status !== "draft"}
                title={selected ? (selected.status === "draft" ? "" : "Only a draft can be changed") : "Click a draft receipt first"}
                onClick={() => selected && openTab(`${base(companyId)}?form=${selected.id}`)}
              >
                Edit
              </button>
            )}
            {canCreate && <button onClick={() => openTab(`${base(companyId)}?form=new`)}>New goods receipt</button>}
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
                    No goods receipts match.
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
          <Pager data={list.data} noun="receipts" onPage={list.setPage} />
          {shown.length > 0 && (
            <p className="small no-print">Click a receipt to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>
          )}
        </div>
        {selected && (
          <div className="side-col" aria-label="Receipt details">
            <SidePanel title={selected.number || "Draft receipt"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Supplier", selected.supplier_name],
                  ["Receipt Date", showDate(selected.receipt_date)],
                  ["Warehouse", selected.branch_name],
                  ["Purchase Orders", selected.order_numbers.join(", ")],
                  ["Challan No", selected.challan_no],
                  ["Vehicle No", selected.vehicle_no],
                  ["Received By", selected.received_by_name],
                  ["Stock Value", selected.status === "submitted" ? `₹${money(selected.stock_value)}` : ""],
                  ["Bill Pending", selected.billed_state === "none" || selected.billed_state === "part" ? `₹${money(selected.bill_pending_value)}` : ""],
                  ["Draft Bill", draftBillsText(selected).replace(/Draft bill /g, "")],
                ]}
              />
              {unbilled && selected.bill_lines.length > 0 && (
                <table className="side-lines">
                  <thead>
                    <tr>
                      <th>Item</th>
                      <th className="num">Accepted</th>
                      <th className="num">Billed</th>
                      <th className="num">Pending</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selected.bill_lines.map((l, i) => (
                      <tr key={i}>
                        <td>
                          {l.item_name} <span className="small-inline">{l.item_number}</span>
                        </td>
                        <td className="num">{`${qty(l.accepted_qty)} ${l.unit_name}`}</td>
                        <td className="num">{qty(l.billed_qty)}</td>
                        <td className="num">
                          <b>{`${qty(l.pending_qty)} ${l.unit_name}`}</b>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
                {(selected.draft_bills ?? []).length > 0 && (
                  <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/purchase-invoices?view=${selected.draft_bills![0].id}`)}>
                    Open Saved Draft
                  </button>
                )}
                {(selected.billed_state === "none" || selected.billed_state === "part") && !(selected.draft_bills ?? []).length && canBill && (
                  <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/purchase-invoices?form=new&receipt=${selected.id}`)}>
                    Make Purchase Invoice
                  </button>
                )}
                <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?print=${selected.id}&layout=note`)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="goods_receipt" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------

/** A part of a line's accepted quantity: its bin or area and batch. `batch` is
 * "b<id>" for a batch in the master, "n<number>" for a new one typed here, "" for none. */
type PutDraft = { key: number; location: string; batch: string; mfg: string; expiry: string; qty: string; pkgs: string; pkgType: string; pkgQty: string };
/** Packages × Qty per Package gives the quantity (5 bags of 20 = 100). */
const packed = (p: PutDraft) => !!(num(p.pkgs) && num(p.pkgQty));
const withPack = (p: PutDraft, patch: Partial<PutDraft>): PutDraft => {
  const next = { ...p, ...patch };
  return packed(next) ? { ...next, qty: qty(round6(num(next.pkgs) * num(next.pkgQty))) } : next;
};
/** A quantity in whole packages of the usual size, else no package count. */
const fitPacks = (p: PutDraft, total: number): PutDraft => {
  const each = num(p.pkgQty);
  const n = each ? total / each : 0;
  return { ...p, qty: total ? qty(round6(total)) : "", pkgs: n && Number.isInteger(round6(n)) ? String(round6(n)) : "" };
};
type LineDraft = { key: number; info: LineInfo; received: string; rejected: string; puts: PutDraft[] };
let nextKey = 1;
const num = (v: string) => Number(v) || 0;
const accepted = (l: LineDraft) => Math.max(num(l.received) - num(l.rejected), 0);
const putTotal = (l: LineDraft) => l.puts.reduce((s, p) => s + num(p.qty), 0);
/** "40 kg short" / "20 kg over" when a line's bins do not add up to its accepted quantity
 * (Sidharth, 2026-11-17: Submit is refused until they do). Empty when they match. */
const putGap = (l: LineDraft) => {
  const gap = round6(accepted(l) - putTotal(l));
  if (Math.abs(gap) < 1e-9) return "";
  return `${qty(Math.abs(gap))} ${l.info.unit_name} ${gap > 0 ? "short" : "over"}`;
};
/** What stops a line from being submitted: bins that do not add up, or a batch-tracked bin with no batch. */
const binProblem = (l: LineDraft) => {
  if (accepted(l) <= 0) return "";
  const gap = putGap(l);
  if (gap) return gap;
  if (l.puts.some((p) => num(p.qty) && !p.location)) return "Bin missing";
  if (l.info.batch_tracked && l.puts.some((p) => num(p.qty) && !p.batch)) return "Batch No missing";
  return "";
};
const overBy = (l: LineDraft) => num(l.info.earlier) + accepted(l) - num(l.info.ordered);
const round6 = (n: number) => Math.round(n * 1e6) / 1e6;

function ReceiptFormTab({ companyId, form, mayAddPeople }: { companyId: number; form: string; mayAddPeople: boolean }) {
  const [receipt, setReceipt] = useState<GoodsReceipt | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form === "new") return;
    api<GoodsReceipt>(`v1/goods-receipts/${Number(form)}/`).then(setReceipt, setError);
  }, [form]);
  const title = form === "new" ? "New Goods Receipt" : "Edit Goods Receipt";
  const shell = (note?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: "Entry › Purchase › Goods Receipt", href: base(companyId) }]} />
      <ErrorNote error={note} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && !receipt) return shell();
  if (receipt && receipt.status !== "draft") return shell("A submitted receipt cannot be changed. Cancel it and make a new one.");
  return (
    <ReceiptForm
      companyId={companyId}
      title={title}
      receipt={receipt}
      fromOrder={Number(hashParam("order")) || null}
      mayAddPeople={mayAddPeople}
    />
  );
}

function ReceiptForm(props: {
  companyId: number;
  title: string;
  receipt: GoodsReceipt | null;
  fromOrder: number | null;
  mayAddPeople: boolean;
}) {
  const { companyId, receipt: r } = props;
  const { setup, refresh: refreshSetup } = useSetup(companyId);
  const [supplier, setSupplier] = useState(r ? String(r.supplier) : "");
  const hold = useHold(companyId, supplier);
  const [branch, setBranch] = useState(r ? String(r.branch) : "");
  const [date, setDate] = useState(r?.receipt_date ?? new Date().toISOString().slice(0, 10));
  const [orders, setOrders] = useState<number[]>(r?.orders ?? []);
  const [challanNo, setChallanNo] = useState(r?.challan_no ?? "");
  const [challanDate, setChallanDate] = useState(r?.challan_date ?? "");
  const [transporter, setTransporter] = useState(r?.transporter ? String(r.transporter) : "");
  // Transporters come from the server as the person types (useTransporterSearch), never all at once.
  const { transporters, onType: findTransporters } = useTransporterSearch(companyId, [transporter]);
  const [lr, setLr] = useState(r?.lr_no ?? "");
  const [vehicle, setVehicle] = useState(r?.vehicle_no ?? "");
  const [eway, setEway] = useState(r?.eway_bill_no ?? "");
  const [receivedBy, setReceivedBy] = useState(r?.received_by ? String(r.received_by) : "");
  const [rate, setRate] = useState(r?.exchange_rate ?? "");
  const [qcCartons, setQcCartons] = useState(r?.qc_cartons ?? "");
  const [qcPrint, setQcPrint] = useState(r?.qc_batch_print ?? "");
  const [qcBy, setQcBy] = useState(r?.qc_by ? String(r.qc_by) : "");
  const [notes, setNotes] = useState(r?.notes ?? "");
  // Receipt Checks (Admin › Quality Settings): a saved draft keeps its own copy; a new one shows the company's.
  const receiptChecks = r?.receipt_checks?.length ? r.receipt_checks : (setup?.receipt_checks ?? []);
  const [checkAnswers, setCheckAnswers] = useState<CheckAnswer[]>(() => answersOf(r?.receipt_checks ?? []));
  useEffect(() => {
    if (receiptChecks.length && !checkAnswers.length) setCheckAnswers(answersOf(receiptChecks));
  }, [receiptChecks, checkAnswers.length]);
  const [lines, setLines] = useState<LineDraft[]>(() =>
    (r?.lines ?? []).map((l) => ({
      key: nextKey++,
      info: l,
      received: qty(l.received_qty),
      rejected: num(l.rejected_qty) ? qty(l.rejected_qty) : "",
      puts: l.putaways.map((p) => ({
        key: nextKey++,
        location: p.location ? String(p.location) : "",
        batch: p.batch ? `b${p.batch}` : p.batch_number ? `n${p.batch_number}` : "",
        mfg: p.new_batch ? (p.mfg_date ?? "") : "",
        expiry: p.new_batch ? (p.expiry_date ?? "") : "",
        qty: qty(p.qty),
        pkgs: p.packages ? String(p.packages) : "",
        pkgType: p.package_type,
        pkgQty: p.package_qty ? qty(p.package_qty) : "",
      })),
    })),
  );
  const [pending, setPending] = useState<PendingOrder[]>([]);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [draftId, setDraftId] = useState<number | null>(r?.id ?? null);
  const [savedAt, setSavedAt] = useState("");
  const batches = useBatches(lines.map((l) => l.info.item));
  // Each line's bins fold to one line; "Edit bins" opens just that one (Sidharth, 2026-11-17).
  const [openBins, setOpenBins] = useState<number | null>(null);
  const [binCheck, setBinCheck] = useState<LineDraft[] | null>(null);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [saves, setSaves] = useState(0); // reads the Ledger Posting again after each save
  const [files, setFiles] = useState(0); // reads the Challan Check again after a file is added
  const [challanCheck, setChallanCheck] = useState<ReturnType<typeof billCheckOf>>(null);

  // The supplier's open orders (with what is still to come), once a supplier is picked.
  const visits = useReturns(); // lists load again on coming back to this tab (Refresh.ts)
  // Stores people come from the server as the person types (usePeopleSearch), never all at once.
  const { people: storesPeople, onType: findPeople } = usePeopleSearch("stores", [receivedBy, qcBy], visits);
  useEffect(() => {
    if (!supplier) return setPending([]);
    api<PendingOrder[]>(`v1/companies/${companyId}/goods-receipts/pending/?supplier=${supplier}`).then(setPending, () => setPending([]));
  }, [companyId, supplier, visits]);
  // Opened from a purchase order's "Create ▾": that order's supplier, warehouse and items.
  const [fromOrder, setFromOrder] = useState(props.fromOrder);
  useEffect(() => {
    if (!fromOrder || !setup) return;
    api<PendingOrder[]>(`v1/companies/${companyId}/goods-receipts/pending/`).then((all) => {
      const o = all.find((x) => x.id === fromOrder);
      setFromOrder(null);
      if (!o) return;
      setSupplier(String(o.supplier));
      // The order's own branch, if it holds stock; else the person picks where the goods came in.
      if (setup.branches.some((b) => b.id === o.branch)) setBranch(String(o.branch));
      setTransporter(o.transporter ? String(o.transporter) : "");
      setOrders([o.id]);
      setLines(o.lines.map((l) => newLine(l)));
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fromOrder, setup, companyId]);

  // An import may go into a customs bonded warehouse: the store's "In Customs Bond" place (Sidharth, 2026-12-04).
  const importing = (pending.find((o) => orders.includes(o.id))?.currency ?? r?.currency ?? "INR") !== "INR";
  const bond = setup?.bond_places?.[branch];
  const places = [
    ...(setup?.locations ?? []).filter((p) => String(p.branch) === branch),
    ...(importing && bond ? [{ id: bond.id, branch: Number(branch), kind: "area", name: bond.name, is_default: false, purpose: "bonded" }] : []),
  ];
  const defaultPlace = places.find((p) => p.purpose === "receiving") ?? places.find((p) => p.is_default);
  // The batch asked for on the order starts the line's bins (a batch-tracked item only).
  const fromOrderBatch = (l: PendingLine) =>
    l.batch_tracked && l.batch_number ? (l.batch ? `b${l.batch}` : `n${l.batch_number}`) : "";
  const newLine = (l: PendingLine): LineDraft => {
    const open = Math.max(num(l.pending), 0);
    return {
      key: nextKey++,
      info: l,
      received: open ? qty(open) : "",
      rejected: "",
      puts: [
        fitPacks(
          { key: nextKey++, location: defaultPlace ? String(defaultPlace.id) : "", batch: fromOrderBatch(l), mfg: "", expiry: "", qty: "", pkgs: "", pkgType: "", pkgQty: "" },
          open,
        ),
      ],
    };
  };
  const br = setup?.branches.find((b) => String(b.id) === branch);
  // Goods ordered for one branch may come into another in the same state (Sidharth, 2026-11-27).
  const offered = pending.filter((o) => !br || o.state_code === br.state_code);
  const pickSupplier = (v: string) => {
    setSupplier(v);
    setOrders([]);
    setLines([]);
  };
  // One warehouse for all the supplier's open orders: take it.
  useEffect(() => {
    if (branch || !pending.length) return;
    const all = new Set(pending.map((o) => o.branch));
    const only = setup?.branches.find((b) => b.id === pending[0].branch);
    if (all.size === 1 && only) setBranch(String(only.id));
  }, [pending, branch, setup]);
  const tickOrder = (id: number, on: boolean) => {
    setOrders((os) => (on ? [...os, id] : os.filter((x) => x !== id)));
    if (!on) setLines((ls) => ls.filter((l) => l.info.order !== id));
    else {
      const o = pending.find((x) => x.id === id);
      if (o && o.transporter && !transporter) setTransporter(String(o.transporter));
    }
  };
  const getItems = () => {
    const have = new Set(lines.map((l) => l.info.order_line));
    const add = pending
      .filter((o) => orders.includes(o.id))
      .flatMap((o) => o.lines)
      .filter((l) => !have.has(l.order_line) && num(l.pending) > 0)
      .map(newLine);
    setLines([...lines, ...add]);
  };
  const changeLine = (key: number, patch: Partial<LineDraft>) => setLines((ls) => ls.map((l) => (l.key === key ? { ...l, ...patch } : l)));
  const changePut = (line: LineDraft, key: number, patch: Partial<PutDraft>) =>
    changeLine(line.key, { puts: line.puts.map((p) => (p.key === key ? withPack(p, patch) : p)) });
  const setReceived = (l: LineDraft, received: string) => {
    // A single bin follows the accepted quantity until the person splits it.
    const acc = Math.max(num(received) - num(l.rejected), 0);
    changeLine(l.key, { received, puts: l.puts.length === 1 ? [fitPacks(l.puts[0], round6(acc))] : l.puts });
  };
  const setRejected = (l: LineDraft, rejected: string) => {
    const acc = Math.max(num(l.received) - num(rejected), 0);
    changeLine(l.key, { rejected, puts: l.puts.length === 1 ? [fitPacks(l.puts[0], round6(acc))] : l.puts });
  };
  const addPut = (l: LineDraft) => {
    const rest = round6(accepted(l) - putTotal(l));
    const last = l.puts[l.puts.length - 1];
    changeLine(l.key, {
      puts: [
        ...l.puts,
        fitPacks(
          { key: nextKey++, location: "", batch: last?.batch ?? "", mfg: last?.mfg ?? "", expiry: last?.expiry ?? "", qty: "", pkgs: "", pkgType: last?.pkgType ?? "", pkgQty: last?.pkgQty ?? "" },
          rest > 0 ? rest : 0,
        ),
      ],
    });
  };

  const sup = setup?.suppliers.find((s) => String(s.id) === supplier);
  const currency = pending.find((o) => orders.includes(o.id))?.currency ?? r?.currency ?? "INR";
  const toInr = currency === "INR" ? 1 : num(rate);
  const overs = lines.filter((l) => overBy(l) > 0);
  const anyQc = lines.some((l) => l.info.qc_required);
  const value = lines.reduce((s, l) => s + accepted(l) * num(l.info.rate) * toInr, 0);
  const acceptedTotal = lines.reduce((s, l) => s + accepted(l), 0);
  const allPut = lines.every((l) => Math.abs(putTotal(l) - accepted(l)) < 1e-9);
  const notReady = lines.filter((l) => binProblem(l)).length;

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean, billCheckReason = "") => {
    setError("");
    setBusy(true);
    const body = {
      bill_check_reason: billCheckReason,
      supplier: Number(supplier) || null,
      branch: Number(branch) || null,
      receipt_date: date,
      orders,
      challan_no: challanNo,
      challan_date: challanDate || null,
      transporter: transporter ? Number(transporter) : null,
      lr_no: lr,
      vehicle_no: vehicle,
      eway_bill_no: eway,
      received_by: receivedBy ? Number(receivedBy) : null,
      exchange_rate: currency !== "INR" && rate ? rate : null,
      qc_cartons: qcCartons,
      qc_batch_print: qcPrint,
      qc_by: qcBy ? Number(qcBy) : null,
      receipt_checks: checkAnswers,
      notes,
      lines: lines.map((l) => ({
        order_line: l.info.order_line,
        received_qty: l.received || "0",
        rejected_qty: l.rejected || "0",
        putaways: l.puts
          .filter((p) => p.location || num(p.qty))
          .map((p) => ({
            location: Number(p.location) || null,
            batch: p.batch.startsWith("b") ? Number(p.batch.slice(1)) : null,
            batch_number: p.batch.startsWith("n") ? p.batch.slice(1) : "",
            mfg_date: p.batch.startsWith("n") && p.mfg ? p.mfg : null,
            expiry_date: p.batch.startsWith("n") && p.expiry ? p.expiry : null,
            qty: p.qty || "0",
            packages: packed(p) ? Number(p.pkgs) : null,
            package_type: packed(p) ? p.pkgType : "",
            package_qty: packed(p) ? p.pkgQty : null,
          })),
      })),
      submit,
    };
    try {
      const saved = draftId
        ? await api<GoodsReceipt>(`v1/goods-receipts/${draftId}/`, body, "PATCH")
        : await api<GoodsReceipt>(`v1/companies/${companyId}/goods-receipts/`, body);
      announceSaved("goods_receipt_saved", { id: saved.id, name: saved.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${saved.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(saved.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${saved.id}`);
      }
      setSavedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
      setSaves((n) => n + 1);
      setBusy(false);
    } catch (err) {
      const kept = keptDraft(err);
      if (kept && !draftId) {
        setDraftId(kept);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${kept}`);
      }
      setSaves((n) => n + 1);
      // The supplier's challan differs (buying/challan_check.py): show the differences, ask for a reason.
      const differs = billCheckOf(err);
      // Missing item group ledgers: all of them in a popup, not an error at the top (Sidharth, 2026-11-17).
      const noLedgersNow = missingLedgersOf(err);
      if (differs) {
        setChallanCheck(differs);
        setFiles((n) => n + 1);
      } else if (noLedgersNow) setNoLedgers(noLedgersNow);
      else {
        setError(err);
        window.scrollTo({ top: 0, behavior: "smooth" });
      }
      setBusy(false);
    }
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save(false);
  };
  /** Bins must add up to the accepted quantity before Submit; the server refuses it too. */
  const submit = () => {
    const wrong = lines.filter((l) => binProblem(l));
    if (wrong.length) return setBinCheck(wrong);
    save(true);
  };
  // Masters › People ticked "Stores"; a disabled one stays only where already picked.
  const peopleFor = (picked: string) =>
    storesPeople
      .filter((p) => p.is_active || String(p.id) === picked)
      .map((p) => ({ value: String(p.id), label: p.name }));
  const newPerson = props.mayAddPeople ? creatable("sales_person", "sales-people", refreshSetup, "as=stores") : undefined;
  const noPeople = setup !== null && storesPeople.length === 0;
  const goToLine = (l: LineDraft) => {
    setBinCheck(null);
    setOpenBins(l.key);
    window.setTimeout(() => document.getElementById(`grn-line-${l.key}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 50);
  };

  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !r ? "Edit Goods Receipt" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : undefined}
        crumbs={[{ label: "Entry › Purchase › Goods Receipt", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printMenu(companyId, draftId)} disabled={!draftId} title={draftId ? undefined : "Save the receipt first"} />
            <button type="submit" form="grn-form" className={setup?.can_submit ? "secondary" : undefined} disabled={busy}>
              Save
            </button>
            {setup?.can_submit && (
              <button type="button" disabled={busy || !!hold.hold} onClick={submit}>
                Submit
              </button>
            )}
          </>
        }
      />
      {binCheck && <BinCheckPopup lines={binCheck} all={lines} onGo={goToLine} onClose={() => setBinCheck(null)} />}
      {noLedgers && <MissingLedgersPopup refusal={noLedgers} document={`the goods receipt from ${sup?.name ?? "a supplier"}`} onClose={() => setNoLedgers(null)} />}
      {challanCheck && (
        <BillCheckPopup
          check={challanCheck}
          busy={busy}
          words={CHALLAN_WORDS}
          onClose={() => setChallanCheck(null)}
          onSubmit={(reason) => {
            setChallanCheck(null);
            save(true, reason);
          }}
        />
      )}
      <form id="grn-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{sup?.name ?? "Pick a supplier"}</p>
            <p className="item-sub">
              <b>{r?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {br && <span className="tag">{br.name}</span>}
              {orders.length > 0 && <span className="tag">Against {pending.filter((o) => orders.includes(o.id)).map((o) => o.number).join(", ") || r?.order_numbers.join(", ")}</span>}
            </p>
          </div>
          {draftId && <BillCheckBox invoiceId={draftId} path={`v1/goods-receipts/${draftId}/challan-check/`} words={CHALLAN_WORDS} stamp={`${files}-${saves}`} canSeen={!!setup?.can_submit} />}
          <HoldBanner companyId={companyId} {...hold} entry="goods receipt" />
          <ErrorNote error={error} />
          <Fold title="Supplier and Receipt" open summary={sup ? `${showDate(date)} · ${br?.name ?? ""}` : ""}>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Supplier</span>
                <Combobox
                  required
                  value={supplier}
                  onChange={pickSupplier}
                  placeholder="Suppliers with open orders…"
                  options={[...(setup?.suppliers ?? []), ...(r && !setup?.suppliers.some((s) => s.id === r.supplier) ? [{ id: r.supplier, name: r.supplier_name }] : [])].map((s) => ({
                    value: String(s.id),
                    label: s.name,
                  }))}
                />
              </label>
              <label>
                <span className="req">Receipt Date</span>
                <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
              </label>
              <label>
                <span className="req">Receiving Warehouse</span>
                <Combobox required value={branch} onChange={setBranch} options={(setup?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} />
                <span className="small">Our branch the goods came into; bins are chosen on each line</span>
              </label>
              <label>
                Supplier's Challan / Invoice No
                <input value={challanNo} maxLength={40} onChange={(e) => setChallanNo(e.target.value)} />
              </label>
              <label>
                Challan / Invoice Date
                <input type="date" value={challanDate} max={date} onChange={(e) => setChallanDate(e.target.value)} />
              </label>
              <label>
                Transporter
                <Combobox create={canAddMasters() ? creatable("courier_account", `companies/${companyId}/couriers`, () => undefined) : undefined}
                  value={transporter}
                  onChange={setTransporter}
                  empty="By Supplier"
                  onType={findTransporters} options={transporters.filter((t) => t.is_active || String(t.id) === transporter).map((t) => ({ value: String(t.id), label: t.name }))}
                />
              </label>
              <label>
                LR / Docket No
                <input value={lr} maxLength={40} onChange={(e) => setLr(e.target.value)} />
              </label>
              <label>
                Vehicle No
                <input value={vehicle} maxLength={20} onChange={(e) => setVehicle(e.target.value.toUpperCase())} />
              </label>
              <label>
                E-way Bill No
                <input value={eway} maxLength={20} onChange={(e) => setEway(e.target.value)} />
              </label>
              <label>
                Received By
                <Combobox value={receivedBy} onChange={setReceivedBy} empty="Not given" options={peopleFor(receivedBy)} onType={findPeople} create={newPerson} />
                {noPeople && <span className="small">No Stores people yet. Add them in Masters › People.</span>}
              </label>
              {currency !== "INR" && (
                <label>
                  <span className="req">Exchange Rate</span>
                  <input inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} placeholder={`Rupees per ${currency}`} />
                  <span className="small">The orders are in {currency}; the stock is valued in rupees at this rate</span>
                </label>
              )}
            </div>
            <div className="grn-orders">
              <div className="fact-label">Purchase Orders</div>
              {!supplier && <p className="small">Pick the supplier: its open orders are listed here.</p>}
              {supplier && offered.length === 0 && <p className="small">This supplier has no open orders{br ? ` for a branch in the state of ${br.name}` : ""}.</p>}
              {offered.map((o) => {
                const left = o.lines.filter((l) => num(l.pending) > 0).length;
                return (
                  <label key={o.id} className="tick">
                    <input type="checkbox" checked={orders.includes(o.id)} onChange={(e) => tickOrder(o.id, e.target.checked)} />
                    <b>{o.number}</b> <span className="small">{`${shortDate(o.order_date)} · ${left} ${left === 1 ? "item" : "items"} pending · ${o.branch_name}`}</span>
                  </label>
                );
              })}
              {orders.length > 0 && (
                <button type="button" className="secondary" onClick={getItems}>
                  Get items
                </button>
              )}
              <p className="small">"Get items" brings in what is still pending on the ticked orders.</p>
            </div>
          </Fold>
          <Fold
            title="Items"
            open
            summary={
              lines.length
                ? `${lines.length} ${lines.length === 1 ? "item" : "items"} · ${qty(round6(acceptedTotal))} accepted${
                    notReady ? ` · ${notReady} ${notReady === 1 ? "line doesn't" : "lines don't"} add up` : allPut ? " · all put away" : ""
                  }`
                : ""
            }
          >
            {lines.length === 0 && <p className="small">Tick the purchase orders above and click "Get items".</p>}
            {lines.length > 0 && (
              <div className="table-scroll">
                <table className="grid po-lines grn-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th className="num">Ordered</th>
                      <th className="num">Earlier</th>
                      <th className="num">Pending</th>
                      <th className="num">Received</th>
                      <th className="num">Rejected</th>
                      <th className="num">Accepted</th>
                      <th>Unit</th>
                      <th />
                    </tr>
                  </thead>
                  {lines.map((l, i) => (
                    <tbody key={l.key} id={`grn-line-${l.key}`} className={overBy(l) > 0 ? "grn-over" : undefined}>
                      <tr>
                        <td>{i + 1}</td>
                        <td className="po-item">
                          <b>{l.info.item_name}</b> <span className="small-inline">{l.info.item_number}</span>
                          <span className="small">
                            {[`${l.info.order_number} line ${l.info.order_position}`, `Rate ${currency === "INR" ? "₹" : `${currency} `}${money(l.info.rate)}`, l.info.batch_tracked && "batch-tracked", l.info.qc_required && "QC required"]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </td>
                        <td className="num">{qty(l.info.ordered)}</td>
                        <td className="num">{qty(l.info.earlier)}</td>
                        <td className="num">{qty(Math.max(num(l.info.ordered) - num(l.info.earlier), 0))}</td>
                        <td className="num">
                          <input inputMode="decimal" aria-label={`Received ${i + 1}`} value={l.received} onChange={(e) => setReceived(l, e.target.value)} />
                        </td>
                        <td className="num">
                          <input inputMode="decimal" aria-label={`Rejected ${i + 1}`} value={l.rejected} placeholder="0" onChange={(e) => setRejected(l, e.target.value)} />
                        </td>
                        <td className="num">
                          <b>{qty(round6(accepted(l)))}</b>
                        </td>
                        <td>{l.info.unit_name}</td>
                        <td>
                          <button type="button" className="link danger" title="Leave this item out" onClick={() => setLines(lines.filter((x) => x.key !== l.key))}>
                            ×
                          </button>
                        </td>
                      </tr>
                      {accepted(l) > 0 && (
                        <tr className="grn-put-row">
                          <td />
                          <td colSpan={9}>
                            {openBins !== l.key ? (
                              <BinsLine line={l} batches={batches[l.info.item] ?? []} packageTypes={setup?.package_types ?? []} onEdit={() => setOpenBins(l.key)} />
                            ) : (
                            <PutawayBox
                              onDone={() => setOpenBins(null)}
                              line={l}
                              places={places}
                              batches={batches[l.info.item] ?? []}
                              packageTypes={setup?.package_types ?? []}
                              onChange={(key, patch) => changePut(l, key, patch)}
                              onAdd={() => addPut(l)}
                              onRemove={(key) => changeLine(l.key, { puts: l.puts.filter((p) => p.key !== key) })}
                            />
                            )}
                          </td>
                        </tr>
                      )}
                    </tbody>
                  ))}
                </table>
              </div>
            )}
            {overs.map((l) => (
              <p key={l.key} className="use-note">
                ⚠ <b>{l.info.item_name}</b>: {qty(round6(overBy(l)))} {l.info.unit_name} more than ordered on {l.info.order_number} ({qty(round6(num(l.info.earlier) + accepted(l)))} against{" "}
                {qty(l.info.ordered)}). It is accepted; on Submit the Purchase team and the Owner get an alert, and the order's activity notes it.
              </p>
            ))}
            <p className="small">
              Put all of each line's accepted quantity away before Submit: click "Edit bins" on a line, then "Done" to fold it again. "Bin" lists the bins and areas of the receiving warehouse (Masters › Warehouses). "Batch No" lists the item's batches; type a
              new number and pick 'New batch "…"' to make it here, with its Mfg Date and Expiry (Expiry fills from the item's best-before when left blank). New batches go into the Batches master on
              Submit.
            </p>
            {importing && bond && (
              <p className="small">
                Goods kept in a customs bonded warehouse go to "{bond.name}": they are yours but cannot be used until an ex-bond bill of entry clears them into a bin.
              </p>
            )}
          </Fold>
          {receiptChecks.length > 0 && (
            <Fold title="Receipt Checks" open summary={`${receiptChecks.length} checks on every receipt`}>
              <ChecksTable checks={receiptChecks} answers={checkAnswers} onChange={setCheckAnswers} />
              <p className="small">
                Every check must be answered before Submit (a failed one is kept on record and does not stop the receipt). New batches of items marked "QC required" go into Quarantine and wait for a Quality Inspection.
              </p>
            </Fold>
          )}
          {!receiptChecks.length && (
          <Fold title="Quality Check" open={anyQc || !!(qcCartons || qcPrint)} summary={anyQc ? 'For items marked "QC required"' : "Optional"}>
            <div className="item-fields">
              <label>
                Cartons (CFC) Condition
                <Combobox value={qcCartons} onChange={setQcCartons} empty="Not checked" options={CARTONS} />
              </label>
              <label>
                Batch Code Printed on Packs
                <Combobox value={qcPrint} onChange={setQcPrint} empty="Not checked" options={PRINTS} />
              </label>
              <label>
                Checked By
                <Combobox value={qcBy} onChange={setQcBy} empty="Not given" options={peopleFor(qcBy)} onType={findPeople} create={newPerson} />
              </label>
            </div>
            <p className="small">New batches of items marked "QC required" go into stock as "Quarantine" and wait for a Quality Inspection (Entry › Quality).</p>
          </Fold>
          )}
          <Fold title="Notes" open={!!notes}>
            <label>
              Internal Note
              <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </label>
          </Fold>
          <LedgerPosting url={draftId ? `v1/goods-receipts/${draftId}/ledger-posting/` : null} stamp={saves} />
        </div>
        <DocSide type="goods_receipt" id={draftId} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Against Purchase Order">
            {lines.length ? (
              <SideRows rows={lines.map((l) => [l.info.item_name, `${qty(round6(num(l.info.earlier) + accepted(l)))} of ${qty(l.info.ordered)} ${l.info.unit_name}`])} />
            ) : (
              <p className="small">Nothing received yet.</p>
            )}
          </SidePanel>
          <SidePanel title="Stock Value (at order rates)">
            <SideRows rows={[...lines.map((l): [string, string] => [l.info.item_name, money(accepted(l) * num(l.info.rate) * toInr)]), ["Total ₹", money(value)]]} />
            <p className="small">The order's charges marked "Add to Stock Cost" (freight, packing…) are added on Submit, by quantity or value. The supplier's bill (Purchase Invoice) settles the final cost.</p>
          </SidePanel>
        </DocSide>
      </form>
    </section>
  );
}

function PutawayBox(props: {
  onDone: () => void;
  line: LineDraft;
  places: Place[];
  batches: BatchRow[];
  packageTypes: [string, string][];
  onChange: (key: number, patch: Partial<PutDraft>) => void;
  onAdd: () => void;
  onRemove: (key: number) => void;
}) {
  const { line: l } = props;
  const acc = accepted(l);
  const done = putTotal(l);
  const unit = l.info.unit_name;
  const typedNew = [...new Set(l.puts.filter((p) => p.batch.startsWith("n")).map((p) => p.batch.slice(1)))];
  const batchOptions = [
    ...props.batches.map((b) => ({ value: `b${b.id}`, label: b.number, hint: [b.expiry_date && `exp ${shortDate(b.expiry_date)}`, b.status_label].filter(Boolean).join(" · ") })),
    ...typedNew.filter((n) => !props.batches.some((b) => b.number.toLowerCase() === n.toLowerCase())).map((n) => ({ value: `n${n}`, label: n, hint: "New batch" })),
  ];
  const placeOptions = props.places.map((p) => ({ value: String(p.id), label: p.name, hint: p.purpose === "bonded" ? "Not yet cleared by customs" : p.kind === "area" ? "Area" : "Bin" }));
  const ok = Math.abs(done - acc) < 1e-9;
  const typeOptions = props.packageTypes.map(([value, label]) => ({ value, label }));
  const count = l.puts.reduce((s, p) => s + (packed(p) ? num(p.pkgs) : 0), 0);
  const kinds = new Set(l.puts.filter(packed).map((p) => p.pkgType));
  const kindName = kinds.size === 1 ? (props.packageTypes.find(([v]) => kinds.has(v))?.[1] ?? "package").toLowerCase() : "package";
  return (
    <div className="grn-put">
      <div className="grn-put-head">
        <b>Put away into bins</b> <span className="small-inline">· split the accepted quantity across bins{l.info.batch_tracked ? ", batches" : ""} and packages</span>
      </div>
      <div className="grn-put-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Bin</th>
              {l.info.batch_tracked && (
                <>
                  <th>Batch No</th>
                  <th>Mfg Date / Expiry</th>
                </>
              )}
              <th className="num">Packages</th>
              <th>Package Type</th>
              <th className="num">Qty per Package</th>
              <th className="num">Qty ({unit})</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {l.puts.map((p, n) => {
              const existing = p.batch.startsWith("b") ? props.batches.find((b) => `b${b.id}` === p.batch) : undefined;
              const isNew = p.batch.startsWith("n");
              return (
                <tr key={p.key}>
                  <td className="grn-bin">
                    <Combobox value={p.location} onChange={(v) => props.onChange(p.key, { location: v })} ariaLabel={`Bin ${n + 1}`} placeholder="Bin or area…" options={placeOptions} />
                  </td>
                  {l.info.batch_tracked && (
                    <>
                      <td className="grn-batch">
                        <Combobox
                          value={p.batch}
                          onChange={(v) => props.onChange(p.key, { batch: v })}
                          ariaLabel={`Batch ${n + 1}`}
                          placeholder="Pick or type a new one…"
                          options={batchOptions}
                          createHere={{ label: "New batch", pick: (typed) => props.onChange(p.key, { batch: `n${typed}` }) }}
                        />
                        {isNew && <span className="tag">New batch</span>}
                      </td>
                      {/* Both dates in one column, one under the other, so the bins fit beside the files. */}
                      <td>
                        <div className="grn-dates">
                          {isNew ? (
                            <>
                              <input type="date" aria-label={`Mfg date ${n + 1}`} title="Mfg Date" value={p.mfg} onChange={(e) => props.onChange(p.key, { mfg: e.target.value })} />
                              <input type="date" aria-label={`Expiry ${n + 1}`} title="Expiry" value={p.expiry} min={p.mfg || undefined} onChange={(e) => props.onChange(p.key, { expiry: e.target.value })} />
                            </>
                          ) : (
                            <>
                              <span>{shortDate(existing?.mfg_date ?? null)}</span>
                              <span>{shortDate(existing?.expiry_date ?? null)}</span>
                            </>
                          )}
                        </div>
                      </td>
                    </>
                  )}
                  <td className="num grn-pk-n">
                    <input inputMode="numeric" aria-label={`Packages ${n + 1}`} value={p.pkgs} placeholder="Loose" onChange={(e) => props.onChange(p.key, { pkgs: e.target.value.replace(/\D/g, "") })} />
                  </td>
                  <td className="grn-pk-type">
                    <Combobox value={p.pkgType} onChange={(v) => props.onChange(p.key, { pkgType: v })} ariaLabel={`Package type ${n + 1}`} empty="None" options={typeOptions} />
                  </td>
                  <td className="num">
                    <input inputMode="decimal" aria-label={`Qty per package ${n + 1}`} value={p.pkgQty} onChange={(e) => props.onChange(p.key, { pkgQty: e.target.value })} />
                  </td>
                  <td className="num">
                    {packed(p) ? (
                      <b>{p.qty}</b>
                    ) : (
                      <input inputMode="decimal" aria-label={`Qty ${n + 1}`} value={p.qty} onChange={(e) => props.onChange(p.key, { qty: e.target.value })} />
                    )}
                  </td>
                  <td>
                    {l.puts.length > 1 && (
                      <button type="button" className="link danger" title="Remove this bin" onClick={() => props.onRemove(p.key)}>
                        ×
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="grn-put-foot">
        <button type="button" className="link" onClick={props.onAdd}>
          + Add bin
        </button>
        <span className={ok ? "ok-note" : "bad-note"}>
          {ok ? "✓ " : ""}
          {qty(round6(done))} of {qty(round6(acc))} {unit} put away
          {!ok && ` · ${putGap(l)}`}
          {count > 0 && ` · ${count} ${kindName}${count === 1 ? "" : "s"}`}
          <button type="button" className="grn-done" onClick={props.onDone}>
            Done
          </button>
        </span>
      </div>
    </div>
  );
}

/** A line's bins folded to one line: how much is put away, and where (Sidharth, 2026-11-17). */
function BinsLine(props: { line: LineDraft; batches: BatchRow[]; packageTypes: [string, string][]; onEdit: () => void }) {
  const { line: l } = props;
  const unit = l.info.unit_name;
  const puts = l.puts.filter((p) => num(p.qty));
  const problem = binProblem(l);
  const done = putTotal(l);
  const of = `${qty(round6(done))} of ${qty(round6(accepted(l)))} ${unit}`;
  const bins = new Set(puts.map((p) => p.location).filter(Boolean)).size;
  const batchNames = [...new Set(puts.map((p) => (p.batch.startsWith("b") ? props.batches.find((b) => `b${b.id}` === p.batch)?.number : p.batch.slice(1))).filter(Boolean))];
  const packs = puts.filter(packed);
  const count = packs.reduce((s, p) => s + num(p.pkgs), 0);
  const kinds = new Set(packs.map((p) => p.pkgType));
  const kind = kinds.size === 1 ? (props.packageTypes.find(([v]) => kinds.has(v))?.[1] ?? "package").toLowerCase() : "package";
  const sizes = new Set(packs.map((p) => num(p.pkgQty)));
  const facts = [
    bins && `${bins} ${bins === 1 ? "bin" : "bins"}`,
    batchNames.length && (batchNames.length > 2 ? `${batchNames.length} batches` : batchNames.join(", ")),
    count && `${count} ${kind}${count === 1 ? "" : "s"}${sizes.size === 1 ? ` × ${qty([...sizes][0])}` : ""}`,
  ].filter(Boolean);
  const status = !done ? `Bins: none yet · ${qty(round6(accepted(l)))} ${unit} to put away` : problem ? `Bins: ${of} · ${problem}` : `✓ Bins: ${of}`;
  return (
    <div className={problem ? "grn-bins-line bad" : "grn-bins-line"}>
      <span className={problem ? "bad-note" : "ok-note"}>{status}</span>
      <span className="small-inline">
        {facts.join(" · ")}
        <button type="button" className="link" onClick={props.onEdit}>
          Edit bins
        </button>
      </span>
    </div>
  );
}

/** Submit with bins that do not add up: one row per line, with a way to get to it (Sidharth, 2026-11-17). */
function BinCheckPopup(props: { lines: LineDraft[]; all: LineDraft[]; onGo: (l: LineDraft) => void; onClose: () => void }) {
  const noBatch = props.lines.some((l) => binProblem(l) === "Batch No missing");
  const noBin = props.lines.some((l) => binProblem(l) === "Bin missing");
  return (
    <div className="popup-back" role="presentation">
      <div className="popup grn-check" role="dialog" aria-modal="true" aria-label="The bins don't add up">
        <h3>Can't submit yet: the bins don't add up</h3>
        <p>
          Each line's bins must hold exactly its "Accepted" quantity{noBin ? ", each part needs its bin or area" : ""}{noBatch ? ', and each bin of a batch-tracked item needs its "Batch No"' : ""}.
        </p>
        <table className="grid">
          <thead>
            <tr>
              <th>Line</th>
              <th>Item</th>
              <th className="num">Accepted</th>
              <th className="num">In Bins</th>
              <th className="num">Difference</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {props.lines.map((l) => (
              <tr key={l.key}>
                <td>{props.all.indexOf(l) + 1}</td>
                <td>{l.info.item_name}</td>
                <td className="num">
                  {qty(round6(accepted(l)))} {l.info.unit_name}
                </td>
                <td className="num">
                  {qty(round6(putTotal(l)))} {l.info.unit_name}
                </td>
                <td className="num bad-note">{binProblem(l)}</td>
                <td>
                  <button type="button" className="link" onClick={() => props.onGo(l)}>
                    Go to line
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small">Fix the bin quantities, or the "Received" or "Rejected" quantity if that was wrong, then Submit again. Nothing has been submitted; "Save" keeps the draft.</p>
        <div className="popup-actions">
          <button type="button" onClick={props.onClose}>
            OK
          </button>
        </div>
      </div>
    </div>
  );
}

/** After Submit every bag or box has its own number, for stickers and tracing (Sidharth, 2026-11-15). */
export function PackagesBox({ rows, ticked, onTick }: { rows: PackageRow[]; ticked: number[]; onTick: (ids: number[]) => void }) {
  const kinds = new Set(rows.map((k) => k.kind_label));
  const name = kinds.size === 1 ? [...kinds][0].toLowerCase() : "package";
  const units = new Set(rows.map((k) => k.unit_name));
  const total = rows.reduce((s, k) => s + Number(k.qty), 0);
  return (
    <Fold title="Packages" open summary={`${rows.length} ${name}${rows.length === 1 ? "" : "s"}${units.size === 1 ? ` · ${qty(round6(total))} ${[...units][0]}` : ""}`}>
      <div className="table-scroll">
        <table className="grid grn-packages">
          <thead>
            <tr>
              <th className="no-print">
                <input type="checkbox" aria-label="Tick all bags" checked={ticked.length === rows.length} onChange={(e) => onTick(e.target.checked ? rows.map((k) => k.id) : [])} />
              </th>
              <th>Package No</th>
              <th>Type</th>
              <th>Item</th>
              <th>Batch</th>
              <th>Bin</th>
              <th className="num">Received</th>
              <th className="num">Left</th>
              <th>Unit</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((k) => (
              <tr key={k.id}>
                <td className="no-print">
                  <input
                    type="checkbox"
                    aria-label={`Tick ${k.number}`}
                    checked={ticked.includes(k.id)}
                    onChange={(e) => onTick(e.target.checked ? [...ticked, k.id] : ticked.filter((x) => x !== k.id))}
                  />
                </td>
                <td>
                  <b>{k.number}</b> <span className="small-inline">{k.position} of {k.of_count}</span>
                </td>
                <td>{k.kind_label}</td>
                <td>{k.item_name}</td>
                <td>{k.batch}</td>
                <td>{k.location_name}</td>
                <td className="num">{qty(k.qty)}</td>
                <td className="num">{qty(k.left_qty)}</td>
                <td>{k.unit_name}</td>
                <td>
                  <span className={k.status === "in_stock" ? "pill on" : k.status === "quality_held" ? "pill bad" : "pill"}>{k.status_label}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small">
        Each bag or box has its own number, printed with a barcode on its label ("Print ▾", then "Bag Labels"). Tick bags to print only their labels, for example to replace a torn one{ticked.length ? ` (${ticked.length} ticked)` : ""}. When stock is issued, the bags taken will be picked by these numbers.
      </p>
    </Fold>
  );
}

// The receipt's own page (read only) -------------------------------------------------

function ReceiptView({ companyId, id }: { companyId: number; id: number }) {
  const { setup } = useSetup(companyId);
  const [r, setR] = useState<GoodsReceipt | null>(null);
  const hold = useHold(companyId, r?.status === "draft" ? r.supplier : null);
  const drafts = useSavedDrafts(companyId, "goods_receipt", r?.status === "submitted" ? r.id : null, r);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0); // bumps the Activity after a file is added or removed
  const [ticked, setTicked] = useState<number[]>([]); // bags picked for labels
  const [challanCheck, setChallanCheck] = useState<ReturnType<typeof billCheckOf>>(null);
  const reload = useCallback(() => {
    api<GoodsReceipt>(`v1/goods-receipts/${id}/`).then(setR, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("goods_receipt_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const act = async (path: string, body: object = {}) => {
    setError("");
    try {
      const done = await api<GoodsReceipt>(`v1/goods-receipts/${id}/${path}/`, body);
      setR(done);
      setCancelling(false);
      announceSaved("goods_receipt_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      const missing = missingLedgersOf(err);
      const differs = billCheckOf(err);
      if (differs) {
        setChallanCheck(differs);
        setFiles((n) => n + 1);
      } else if (missing) setNoLedgers(missing);
      else setError(err);
    }
  };
  if (!r)
    return (
      <section className="page">
        <PageHeader title="Goods Receipt" crumbs={[{ label: "Entry › Purchase › Goods Receipt", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = r.status === "draft";
  const sym = r.currency === "INR" ? "₹" : `${r.currency} `;
  return (
    <section className="page">
      <PageHeader
        title={r.number ? `Goods Receipt ${r.number}` : "Goods Receipt (draft)"}
        sub={
          r.number && r.submitted_at
            ? `Submitted as ${r.number} on ${showDate(r.submitted_at.slice(0, 10))} at ${new Date(r.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Purchase › Goods Receipt", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && setup?.can_create && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${r.id}`)}>
                Edit
              </button>
            )}
            {setup?.can_cancel && r.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel receipt
              </button>
            )}
            <ActionsMenu label="Print" items={printMenu(companyId, r.id, { submitted: r.status === "submitted", bags: ticked })} />
            {draft && setup?.can_submit && (
              <button type="button" disabled={!!hold.hold} onClick={() => act("submit")}>
                Submit
              </button>
            )}
            {r.status === "submitted" && <ActionsMenu label="Create" main items={createFromReceipt(companyId, r.id, drafts, r.currency !== "INR", r.billed_state === "part" || r.billed_state === "billed")} />}
          </>
        }
      />
      {noLedgers && <MissingLedgersPopup refusal={noLedgers} document={`the goods receipt from ${r.supplier_name}`} onClose={() => setNoLedgers(null)} />}
      {challanCheck && (
        <BillCheckPopup
          check={challanCheck}
          busy={false}
          words={CHALLAN_WORDS}
          onClose={() => setChallanCheck(null)}
          onSubmit={(reason) => {
            setChallanCheck(null);
            act("submit", { bill_check_reason: reason });
          }}
        />
      )}
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{r.supplier_name}</p>
            <p className="item-sub">
              <b>{r.number || "Number given on Submit"}</b>
              <span className={pillClass(r.status)}>{r.status_label}</span>
              <span className="tag">{r.branch_name}</span>
              {r.order_numbers.length > 0 && <span className="tag">Against {r.order_numbers.join(", ")}</span>}
            </p>
          </div>
          {r.status === "cancelled" && <p className="use-note">Cancelled: {r.cancel_reason}</p>}
          {r.status === "submitted" && (r.bill_and_hold ?? []).length > 0 && <HeldNote companyId={companyId} rows={r.bill_and_hold ?? []} />}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this receipt cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Entered against the wrong supplier" />
              </label>
              <p className="small">The stock and the books entries are reversed, and the orders show the goods as pending again.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the receipt
                </button>
                <button type="button" className="link danger" onClick={() => act("cancel", { reason })}>
                  Cancel receipt
                </button>
              </div>
            </div>
          )}
          <HoldBanner companyId={companyId} {...hold} entry="goods receipt" />
          <MadeByNote made={r.made_by} />
          <ErrorNote error={error} />
          {r.status !== "cancelled" && <BillCheckBox invoiceId={r.id} path={`v1/goods-receipts/${r.id}/challan-check/`} words={CHALLAN_WORDS} stamp={String(files)} canSeen={!!setup?.can_submit} />}
          <Fold title="Supplier and Receipt" open>
            <dl className="kv">
              {(
                [
                  ["Supplier", r.supplier_name],
                  ["Receipt Date", showDate(r.receipt_date)],
                  ["Receiving Warehouse", r.branch_name],
                  ["Purchase Orders", r.order_numbers.join(", ")],
                  ["Supplier's Challan / Invoice No", r.challan_no],
                  ["Challan / Invoice Date", showDate(r.challan_date)],
                  ["Transporter", r.transporter_name],
                  ["LR / Docket No", r.lr_no],
                  ["Vehicle No", r.vehicle_no],
                  ["E-way Bill No", r.eway_bill_no],
                  ["Received By", r.received_by_name],
                  ["Exchange Rate", r.currency !== "INR" && r.exchange_rate ? `₹${Number(r.exchange_rate)} per ${r.currency}` : ""],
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
          <Fold title="Items" open>
            <div className="table-scroll">
              <table className="grid po-lines grn-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th className="num">Ordered</th>
                    <th className="num">Earlier</th>
                    <th className="num">Received</th>
                    <th className="num">Rejected</th>
                    <th className="num">Accepted</th>
                    <th>Unit</th>
                    <th className="num">Stock Value ₹</th>
                  </tr>
                </thead>
                {(r.lines ?? []).map((l, i) => (
                  <tbody key={l.order_line}>
                    <tr>
                      <td>{i + 1}</td>
                      <td className="po-item">
                        <ItemLink id={l.item} name={l.item_name} /> <span className="small-inline">{l.item_number}</span>
                        <span className="small">
                          {`${l.order_number} line ${l.order_position} · Rate ${sym}${money(l.rate)}`}
                          {Number(l.charges_value) ? ` · charges ₹${money(l.charges_value)}` : ""}
                        </span>
                      </td>
                      <td className="num">{qty(l.ordered)}</td>
                      <td className="num">{qty(l.earlier)}</td>
                      <td className="num">{qty(l.received_qty)}</td>
                      <td className="num">{qty(l.rejected_qty)}</td>
                      <td className="num">
                        <b>{qty(l.accepted_qty)}</b>
                      </td>
                      <td>{l.unit_name}</td>
                      <td className="num">{r.status === "draft" ? "" : money(l.value)}</td>
                    </tr>
                    {l.putaways.length > 0 && (
                      <tr className="grn-put-row">
                        <td />
                        <td colSpan={8}>
                          <div className="grn-put">
                            <table className="grid">
                              <thead>
                                <tr>
                                  <th>Bin</th>
                                  {l.batch_tracked && (
                                    <>
                                      <th>Batch No</th>
                                      <th>Mfg Date</th>
                                      <th>Expiry</th>
                                    </>
                                  )}
                                  <th>Packages</th>
                                  <th className="num">Qty ({l.unit_name})</th>
                                </tr>
                              </thead>
                              <tbody>
                                {l.putaways.map((p, n) => (
                                  <tr key={n}>
                                    <td>{p.location_name}</td>
                                    {l.batch_tracked && (
                                      <>
                                        <td>
                                          <BatchLink id={p.batch} number={p.batch_number} /> {p.new_batch && <span className="tag">New batch</span>}
                                        </td>
                                        <td>{shortDate(p.mfg_date)}</td>
                                        <td>{shortDate(p.expiry_date)}</td>
                                      </>
                                    )}
                                    <td>{p.packages ? `${p.packages} ${p.package_type_label}${p.packages === 1 ? "" : "s"} of ${qty(p.package_qty ?? 0)} ${l.unit_name}` : "Loose"}</td>
                                    <td className="num">{qty(p.qty)}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </td>
                      </tr>
                    )}
                  </tbody>
                ))}
                {r.status !== "draft" && (
                  <tfoot>
                    <tr>
                      <td colSpan={8}>Total</td>
                      <td className="num">{money(r.stock_value)}</td>
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          </Fold>
          {!!r.charges?.length && <ChargesBox charges={r.charges} draft={r.status === "draft"} />}
          {!!r.packages?.length && <PackagesBox rows={r.packages} ticked={ticked} onTick={setTicked} />}
          {!!r.receipt_checks?.length && (
            <Fold title="Receipt Checks" open summary={`${r.receipt_checks.filter((c) => c.passed === false).length} failed`}>
              <ChecksTable checks={r.receipt_checks} />
            </Fold>
          )}
          {!!r.inspections?.length && (
            <Fold title="Quality Inspections" open summary={r.qc ?? ""}>
              <table className="grid">
                <thead>
                  <tr>
                    <th>Inspection</th>
                    <th>Item</th>
                    <th>Batch</th>
                    <th>Result</th>
                  </tr>
                </thead>
                <tbody>
                  {r.inspections.map((qi) => (
                    <tr key={qi.id}>
                      <td>
                        <a href={`#/companies/${companyId}/quality-inspections?view=${qi.id}`}>{qi.number || "Waiting"}</a>
                      </td>
                      <td>{qi.item_name}</td>
                      <td>{qi.batch_number}</td>
                      <td>{qi.status === "draft" ? <span className="pill warn">Waiting</span> : <span className={qi.result === "reject" ? "pill bad" : "pill on"}>{qi.result_label}</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="small">Batches stay in Quarantine (not picked or issued) until their inspection passes them.</p>
            </Fold>
          )}
          {(r.qc_cartons || r.qc_batch_print || r.qc_by_name) && (
            <Fold title="Quality Check" open>
              <dl className="kv">
                {(
                  [
                    ["Cartons (CFC) Condition", CARTONS.find((c) => c.value === r.qc_cartons)?.label ?? ""],
                    ["Batch Code Printed on Packs", PRINTS.find((c) => c.value === r.qc_batch_print)?.label ?? ""],
                    ["Checked By", r.qc_by_name],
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
          )}
          {r.notes && (
            <Fold title="Notes" open>
              <p className="pre">{r.notes}</p>
            </Fold>
          )}
          <TransitInsuranceView rows={r.insurance ?? []} />
          <LedgerPosting url={`v1/goods-receipts/${r.id}/ledger-posting/`} stamp={r.status} />
          <StockEntries companyId={companyId} kind="goods_receipt" id={r.id} stamp={r.status} />
          <Connections companyId={companyId} kind="goods_receipt" id={r.id} stamp={r.status} create={r.status === "submitted" ? { purchase_invoice: () => openTab(`#/companies/${companyId}/purchase-invoices?form=new&receipt=${r.id}`), purchase_return: () => openTab(`#/companies/${companyId}/purchase-returns?form=new&receipt=${r.id}`) } : undefined} />
        </div>
        <DocSide type="goods_receipt" id={r.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="goods_receipt" id={r.id} stamp={JSON.stringify(r) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}

/** "Charges" (Sidharth, 2026-12-04): the order charges this receipt put into the goods' stock
 * value, how each was spread and each line's share. Read-only: charges are entered on the
 * Purchase Order, and the supplier's bill settles them under "Charges on the Bill". */
function ChargesBox({ charges, draft }: { charges: ReceiptCharge[]; draft: boolean }) {
  const added = charges.filter((c) => c.add_to_stock !== "no");
  const total = added.reduce((s, c) => s + Number(c.amount), 0);
  const summary =
    charges.length === 1
      ? `${charges[0].item_name} ₹${money(added.length ? charges[0].amount : charges[0].order_amount)} · ${added.length ? (draft ? "added on Submit" : "in stock cost") : "not in stock cost"}`
      : `${charges.length} charges · ₹${money(String(total))} in stock cost`;
  return (
    <Fold title="Charges" summary={summary}>
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Charge</th>
              <th>SAC</th>
              <th>Order</th>
              <th className="num">On the Order ₹</th>
              <th>Added to Stock Cost</th>
              <th className="num">{draft ? "Will Add ₹" : "Added Here ₹"}</th>
            </tr>
          </thead>
          {charges.map((c, i) => (
            <tbody key={i}>
              <tr>
                <td>
                  <ItemLink id={c.item} name={c.item_name} />
                </td>
                <td>{c.sac}</td>
                <td className="nowrap">{c.order_number}</td>
                <td className="num">{money(c.order_amount)}</td>
                <td>{c.add_to_stock === "no" ? "No (booked on the bill)" : c.add_to_stock_label}</td>
                <td className="num">{c.add_to_stock === "no" ? "" : money(c.amount)}</td>
              </tr>
              {c.lines.map((l) => (
                <tr key={l.position}>
                  <td colSpan={5} className="small">
                    Line {l.position}: {l.item_name}
                  </td>
                  <td className="num small">{money(l.amount)}</td>
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
      <p className="small">
        Charges come from the Purchase Order. Those marked "Add to Stock Cost" are spread over the goods by quantity or by value and added to their stock value on Submit. The supplier's bill (Purchase
        Invoice) settles them under "Charges on the Bill".
      </p>
    </Fold>
  );
}
