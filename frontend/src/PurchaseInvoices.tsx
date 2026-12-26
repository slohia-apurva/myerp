import { ItemLink } from "./ItemLink";
import { FormEvent, ReactNode, useCallback, useEffect, useState } from "react";
import { MadeBy, MadeByNote } from "./InPlace";
import { HoldBanner, useHold } from "./HoldBanner";
import { TransitInsuranceView, type OrderInsurance } from "./Insurance";
import { CostFollowed, StockEntries } from "./StockEntries";
import { api, type SignedIn } from "./api";
import { BatchesLine } from "./BatchLink";
import { DocSide, keptDraft } from "./Attachments";
import { BillCheckBox, BillCheckPopup, billCheckOf } from "./BillCheck";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { longDate, money } from "./Companies";
import { announceSaved, canAddMasters, closeThisTab, creatable, itemCreatable, ledgerPartyCreatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { RateLinesTable, type RateLine } from "./RateLines";
import { SupplementaryFormTab, type SupplementaryBill } from "./SupplementaryBills";
import { TdsBox, type TdsInfo } from "./Tds";
import { OrderAdvancesBox, advancesBody, type AdvanceBox } from "./OrderAdvances";
import { AgainstViewBox, type AgainstRow } from "./ExpenseAgainst";
import { BillTypePicker, billPdf, billPrintItems, DirectFormTab, type DirectBill, type DirectLine } from "./DirectBills";
import { useOnReturn, useReturns } from "./Refresh";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Purchase > Purchase Invoice (Sidharth, 2026-11-15, preview 67): the supplier's
 * bill, entered against goods receipts. Submit clears "Goods Received but Bills not
 * Received", books input GST, puts a rate difference into the stock still on hand (else
 * "Purchase Price Difference") and credits the supplier with due dates from the credit term.
 * Served by buying/invoices.py. */

type Line = {
  id?: number;
  receipt_line: number;
  receipt: number;
  receipt_number: string;
  order_number: string;
  item: number;
  item_name: string;
  item_number?: string;
  /** The item's GST cannot be claimed back: it goes into the goods' cost (Sidharth, 2026-12-24). */
  gst_not_eligible?: boolean;
  hsn: string;
  /** The batches the goods went into on the GRN, for links to Batch Trace. */
  batches?: { id: number; number: string }[];
  unit: number;
  unit_name: string;
  unbilled_qty: string;
  qty: string;
  receipt_rate: string;
  /** The order's rate came from the supplier's own price or price list (locked there). */
  rate_locked?: boolean;
  rate_source?: string;
  rate: string;
  gst_rate: string;
  taxable?: string;
  cgst?: string;
  sgst?: string;
  igst?: string;
  amount?: string;
  receipt_value?: string;
  stock_difference?: string;
  price_difference?: string;
  /** An import bill's line in the supplier's currency (rate and taxable are in rupees). */
  fc_rate?: string | null;
  fc_amount?: string | null;
};
type Charge = { item: number; item_name: string; sac: string; amount: string; gst_rate: string; in_stock_cost: boolean; cgst?: string; sgst?: string; igst?: string; fc_amount?: string | null };
export type Entry = { ledger: string; why: string; debit: string; credit: string };
type Invoice = {
  /** Goods Stay in Place: the group company's Sales Invoice that made it. */
  made_by?: MadeBy | null;
  id: number;
  company: number;
  kind: string;
  kind_label: string;
  original: number | null;
  original_number: string;
  original_bill_no: string;
  original_bill_date: string | null;
  rate_lines?: RateLine[];
  expense_lines?: DirectLine[];
  against?: AgainstRow[];
  stock_cost?: string;
  later?: { id: number; number: string; kind: string; total: string }[];
  number: string;
  status: string;
  status_label: string;
  supplier: number;
  supplier_name: string;
  supplier_gstin: string;
  branch: number;
  branch_name: string;
  bill_no: string;
  bill_date: string | null;
  posting_date: string | null;
  credit_term: number | null;
  credit_term_name: string;
  credit_term_summary: string;
  bill_total: string | null;
  /** An import bill (Sidharth, 2026-12-03): the receipts' currency and rupees per unit of it. */
  currency?: string;
  exchange_rate?: string | null;
  fc_bill_total?: string | null;
  fc_total?: string;
  interstate: boolean;
  taxable_total: string;
  cgst_total: string;
  sgst_total: string;
  igst_total: string;
  round_off: string;
  total: string;
  notes: string;
  cancel_reason: string;
  receipts: { id: number; number: string }[];
  first_due: string | null;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  lines?: Line[];
  charges?: Charge[];
  dues?: Due[];
  orders?: string[];
  /** The transit insurance of the orders behind the bill (Sidharth, 2026-11-18). */
  insurance?: (OrderInsurance & { order: string })[];
  entries?: Entry[];
  tds_total?: string;
  tds?: TdsInfo;
  /** Advances against the bill's purchase orders (preview order-advances/1). */
  order_advances?: AdvanceBox | null;
  /** GST reverse charge (Sidharth, 2026-12-01): the GST is ours to pay, not on the supplier's bill. */
  reverse_charge?: boolean;
  reverse_charge_reason?: string;
  rcm_input_credit?: boolean;
  /** Our Self Invoice for a reverse charge bill of an unregistered or overseas supplier, numbered on Submit. */
  self_invoice_no?: string;
  needs_self_invoice?: boolean;
};
type Due = { due_date: string; amount: string; fc_amount?: string };
type DraftFrom = {
  currency?: string;
  exchange_rate?: string | null;
  supplier: number;
  supplier_name: string;
  branch: number;
  branch_name: string;
  credit_term: number | null;
  interstate: boolean;
  lines: Line[];
  charges: Charge[];
};
type Setup = {
  suppliers: { id: number; name: string; credit_term: number | null }[];
  branches: { id: number; name: string }[];
  charge_items: { id: number; name: string; sac: string; add_to_stock: string; gst_rate: string | null }[];
};
type Unbilled = { receipt: number; receipt_number: string; receipt_date: string; supplier_name: string; branch_name: string; orders: string; lines: number; value: string; draft_bills?: { id: number; bill_no: string }[] };

const base = (companyId: number) => `#/companies/${companyId}/purchase-invoices`;
const showDate = (iso: string | null) => (iso ? longDate(iso) : "");
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const num = (v: string | undefined) => Number(v) || 0;
const r2 = (n: number) => Math.round(n * 100) / 100;
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const today = () => new Date().toISOString().slice(0, 10);

function useSetup(companyId: number) {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [terms, setTerms] = useState<{ id: number; name: string }[]>([]);
  const visits = useReturns(); // lists load again on coming back to this tab (Refresh.ts)
  useEffect(() => {
    api<Setup>(`v1/companies/${companyId}/purchase-orders/setup/?search=1`).then(setSetup, () => setSetup(null));
    api<{ id: number; name: string }[]>("v1/credit-terms/").then(setTerms, () => setTerms([]));
  }, [companyId, visits]);
  return { setup, terms };
}

export function PurchaseInvoicesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const can = (p: string) => session.permissions.includes(`purchase.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <InvoiceFormTab companyId={companyId} form={form} canSubmit={can("submit")} />;
  if (view > 0) return <InvoiceView companyId={companyId} id={view} can={can} owner={session.user.is_owner} />;
  return <InvoiceList companyId={companyId} canCreate={can("create")} />;
}

// The list ----------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
  { value: "unbilled", label: "Goods received, not billed" },
];
const receiptsText = (r: Invoice) =>
  r.kind === "supplementary" ? `Supplementary against ${r.original_number}` : r.kind === "direct" ? "No GRN" : r.receipts.map((x) => x.number).join(" ");
const COLUMNS: Column<Invoice>[] = [
  { key: "number", label: "PI No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Posting Date", standard: true, nowrap: true, text: (r) => `${shortDate(r.posting_date)} ${showDate(r.posting_date)}`, cell: (r) => shortDate(r.posting_date) },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "bill", label: "Supplier Invoice No", standard: true, text: (r) => r.bill_no, cell: (r) => r.bill_no },
  { key: "bill_date", label: "Bill Date", standard: true, nowrap: true, text: (r) => shortDate(r.bill_date), cell: (r) => shortDate(r.bill_date) },
  {
    key: "receipts",
    label: "Goods Receipts",
    standard: true,
    sort: false,
    text: receiptsText,
    cell: (r) =>
      r.kind === "supplementary" ? (
        <>
          <span className="tag">Supplementary</span> <span className="small">against {r.original_number}</span>
        </>
      ) : r.kind === "direct" ? (
        <>
          <span className="tag">No GRN</span>
          {r.reverse_charge && (
            <>
              {" "}
              <span className="tag" title="Reverse charge: we pay the GST">
                RCM
              </span>
            </>
          )}
        </>
      ) : (
        r.receipts.map((x) => x.number).join(", ")
      ),
  },
  { key: "total", label: "Amount ₹", standard: true, num: true, text: (r) => `${r.total} ${money(r.total)}`, total: (r) => Number(r.total), cell: (r) => money(r.total) },
  {
    key: "due",
    label: "First Due",
    standard: true,
    nowrap: true,
    text: (r) => shortDate(r.first_due),
    cell: (r) => (r.status === "submitted" && r.first_due && r.first_due < today() ? <span className="pill bad">{shortDate(r.first_due)}</span> : shortDate(r.first_due)),
  },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
  { key: "taxable", label: "Taxable ₹", num: true, text: (r) => money(r.taxable_total), total: (r) => Number(r.taxable_total), cell: (r) => money(r.taxable_total) },
  { key: "kind", label: "Type", text: (r) => r.kind_label, cell: (r) => r.kind_label },
  { key: "term", label: "Credit Term", text: (r) => r.credit_term_name, cell: (r) => r.credit_term_name },
  { key: "gstin", label: "Supplier GSTIN", text: (r) => r.supplier_gstin, cell: (r) => r.supplier_gstin },
  { key: "branch", label: "Branch", text: (r) => r.branch_name, cell: (r) => r.branch_name },
  { key: "made_by", label: "Made By", text: (r) => r.created_by_name, cell: (r) => r.created_by_name },
];

function InvoiceList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("PurchaseInvoices.view", () => listStart("submitted").view);
  const [unbilled, setUnbilled] = useState<Unbilled[]>([]);
  // 25 invoices a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<Invoice>({
    name: "PurchaseInvoices",
    list: "purchase-invoices",
    url: `v1/companies/${companyId}/purchase-invoices/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
    off: view === "unbilled",
  });
  const { columns, rows: shown } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("PurchaseInvoices.selectedId", null);
  const [error, setError] = useState<unknown>("");
  const reloadUnbilled = useCallback(() => {
    if (view === "unbilled") api<Unbilled[]>(`v1/companies/${companyId}/purchase-invoices/unbilled/`).then(setUnbilled, setError);
  }, [companyId, view]);
  useEffect(reloadUnbilled, [reloadUnbilled]);
  useOnReturn(reloadUnbilled);
  useCreated("purchase_invoice_saved", (c) => {
    list.reload();
    reloadUnbilled();
    setSelectedId(c.id);
  });
  const selected = view === "unbilled" ? null : (shown.find((r) => r.id === selectedId) ?? null);
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({
    title: `Purchase invoices: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`,
    scope: "",
    load: view === "unbilled" ? undefined : list.load,
  });
  return (
    <section className="page">
      <PageHeader
        title="Purchase Invoice"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={view === "unbilled" ? `${unbilled.length} receipts waiting for a bill` : `${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "invoice" : "invoices"}`}
        actions={
          <>
            {canCreate && <button onClick={() => openTab(`${base(companyId)}?form=new`)}>New purchase invoice</button>}
            {printing.menu([...printing.items, columns.item])}
          </>
        }
      />
      <ErrorNote error={error || list.error} />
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
            {view !== "unbilled" && list.filtered && (
              <button type="button" className="link" onClick={() => list.setSearch({})}>
                Clear searches
              </button>
            )}
          </div>
          {view === "unbilled" ? (
            <table className="pick po-list">
              <thead>
                <tr>
                  <th>GRN No</th>
                  <th>Date</th>
                  <th>Supplier</th>
                  <th>Warehouse</th>
                  <th>Purchase Orders</th>
                  <th className="num">Lines</th>
                  <th className="num">Value to Bill ₹</th>
                  <th className="no-print" />
                </tr>
              </thead>
              <tbody>
                {unbilled.length === 0 && (
                  <tr>
                    <td colSpan={8} className="small">
                      Every goods receipt has been billed.
                    </td>
                  </tr>
                )}
                {unbilled.map((u) => (
                  <tr key={u.receipt}>
                    <td>
                      <b>{u.receipt_number}</b>
                    </td>
                    <td className="nowrap">{shortDate(u.receipt_date)}</td>
                    <td>{u.supplier_name}</td>
                    <td>{u.branch_name}</td>
                    <td>{u.orders}</td>
                    <td className="num">{u.lines}</td>
                    <td className="num">{money(u.value)}</td>
                    <td className="num no-print">
                      {(u.draft_bills ?? []).length > 0 ? (
                        <button
                          type="button"
                          className="link"
                          title={`Saved as a draft: bill ${u.draft_bills![0].bill_no || "(no bill no)"}. Open it to finish and Submit.`}
                          onClick={() => openTab(`${base(companyId)}?view=${u.draft_bills![0].id}`)}
                        >
                          Open Saved Draft
                        </button>
                      ) : (
                        canCreate && (
                          <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=new&receipt=${u.receipt}`)}>
                            Make Invoice
                          </button>
                        )
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="pick po-list">
              <thead>
              <ListHeads shown={columns.shown} search={list.search} setSearch={list.setSearch} heading={columns.heading} />
            </thead>
              <tbody>
                {list.data && shown.length === 0 && (
                  <tr>
                    <td colSpan={columns.shown.length} className="small">
                      No purchase invoices match.
                    </td>
                  </tr>
                )}
                {shown.map((r) => {
                  return (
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
                  );
                })}
              </tbody>
              <PagedTotalRow shown={columns.shown} data={list.data} show={money} />
            </table>
          )}
          {view !== "unbilled" && <Pager data={list.data} noun="invoices" onPage={list.setPage} />}
          {view !== "unbilled" && shown.length > 0 && (
            <p className="small no-print">Click an invoice to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>
          )}
        </div>
        {selected && (
          <div className="side-col" aria-label="Invoice details">
            <SidePanel title={selected.number || "Draft invoice"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Supplier", selected.supplier_name],
                  ["Supplier Invoice No", selected.bill_no],
                  ["Bill Date", showDate(selected.bill_date)],
                  ["Posting Date", showDate(selected.posting_date)],
                  ["Goods Receipts", selected.receipts.map((x) => x.number).join(", ")],
                  ["Total", `₹${money(selected.total)}`],
                  ["First Due", showDate(selected.first_due)],
                  ["Made By", selected.created_by_name],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
                {canCreate && selected.status === "draft" && (
                  <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${selected.id}`)}>
                    Edit
                  </button>
                )}
                <button type="button" className="link" onClick={() => billPdf(selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="purchase_invoice" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------

function InvoiceFormTab({ companyId, form, canSubmit }: { companyId: number; form: string; canSubmit: boolean }) {
  const [inv, setInv] = useState<Invoice | null>(null);
  const [from, setFrom] = useState<DraftFrom | null>(null);
  const [error, setError] = useState<unknown>("");
  const receipt = hashParam("receipt");
  const order = hashParam("order");
  const original = Number(hashParam("supplementary"));
  const direct = hashParam("type") === "direct";
  useEffect(() => {
    if (form === "new" && (original || direct)) return;
    if (form !== "new") {
      api<Invoice>(`v1/purchase-invoices/${Number(form)}/`).then(setInv, setError);
      return;
    }
    const q = receipt ? `receipt=${receipt}` : order ? `order=${order}` : "";
    if (q) api<DraftFrom>(`v1/companies/${companyId}/purchase-invoices/draft-from/?${q}`).then(setFrom, setError);
  }, [companyId, form, receipt, order, original, direct]);
  if (form === "new" && original) return <SupplementaryFormTab companyId={companyId} original={original} canSubmit={canSubmit} />;
  if (form === "new" && direct) return <DirectFormTab key="new-direct" companyId={companyId} canSubmit={canSubmit} />;
  const title = form === "new" ? "New Purchase Invoice" : "Edit Purchase Invoice";
  const shell = (note?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: "Entry › Purchase › Purchase Invoice", href: base(companyId) }]} />
      <ErrorNote error={note} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && !inv) return shell();
  if ((receipt || order) && !from) return shell();
  if (inv && inv.status !== "draft") return shell("A submitted invoice cannot be changed. Cancel it and make a new one.");
  if (inv?.kind === "direct") return <DirectFormTab companyId={companyId} bill={inv as unknown as DirectBill} canSubmit={canSubmit} />;
  if (inv?.kind === "supplementary") return <SupplementaryFormTab companyId={companyId} bill={inv as unknown as SupplementaryBill} canSubmit={canSubmit} />;
  return <InvoiceForm companyId={companyId} title={title} invoice={inv} from={from} canSubmit={canSubmit} />;
}

type ChargeDraft = { key: number; item: string; amount: string; gst_rate: string; in_stock_cost: boolean };
let nextKey = 1;

function InvoiceForm(props: { companyId: number; title: string; invoice: Invoice | null; from: DraftFrom | null; canSubmit: boolean }) {
  const { companyId, invoice: inv, from } = props;
  const { setup, terms } = useSetup(companyId);
  const [supplier, setSupplier] = useState(String(inv?.supplier ?? from?.supplier ?? ""));
  const hold = useHold(companyId, supplier);
  // Suppliers come from the server as the person types (ItemSearch.ts), never all at once.
  const { items: suppliers, onType: findSuppliers } = useItemSearch<Setup["suppliers"][number]>(
    `v1/companies/${companyId}/purchase-orders/setup/`,
    [supplier],
    undefined,
    (a) => (a as Setup).suppliers,
  );
  const [branch, setBranch] = useState(String(inv?.branch ?? from?.branch ?? ""));
  const [billNo, setBillNo] = useState(inv?.bill_no ?? "");
  const [billDate, setBillDate] = useState(inv?.bill_date ?? "");
  const [postingDate, setPostingDate] = useState(inv?.posting_date ?? "");
  const [term, setTerm] = useState(String(inv?.credit_term ?? from?.credit_term ?? ""));
  // An import bill: rates, charges and the bill total in the receipts' currency.
  const [currency, setCurrency] = useState(inv?.currency ?? from?.currency ?? "INR");
  const [xr, setXr] = useState(inv?.exchange_rate ?? from?.exchange_rate ?? "");
  const imp = currency !== "INR";
  const cur = imp ? currency : "₹";
  const [billTotal, setBillTotal] = useState((inv?.currency && inv.currency !== "INR" ? inv.fc_bill_total : inv?.bill_total) ?? "");
  const [notes, setNotes] = useState(inv?.notes ?? "");
  const [interstate, setInterstate] = useState(inv?.interstate ?? from?.interstate ?? false);
  const [lines, setLines] = useState<Line[]>(() => (inv?.lines ?? from?.lines ?? []).map((l) => (l.fc_rate != null ? { ...l, rate: l.fc_rate } : l)));
  const [charges, setCharges] = useState<ChargeDraft[]>(() =>
    (inv?.charges ?? from?.charges ?? []).map((c) => ({ key: nextKey++, item: String(c.item), amount: c.fc_amount ?? c.amount, gst_rate: c.gst_rate, in_stock_cost: c.in_stock_cost })),
  );
  const [advTyped, setAdvTyped] = useState<Record<string, string> | null>(null);
  const [saved, setSaved] = useState<Invoice | null>(inv);
  const [draftId, setDraftId] = useState<number | null>(inv?.id ?? null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [savedAt, setSavedAt] = useState("");
  const [files, setFiles] = useState(0);
  const [billCheck, setBillCheck] = useState<ReturnType<typeof billCheckOf>>(null);

  // Posting Date follows the bill date until it is changed (Sidharth, 2026-11-15).
  const [postingTouched, setPostingTouched] = useState(!!inv?.posting_date && inv.posting_date !== inv.bill_date);
  const changeBillDate = (v: string) => {
    setBillDate(v);
    if (!postingTouched) setPostingDate(v);
  };
  const getItems = async () => {
    setError("");
    try {
      const got = await api<DraftFrom>(`v1/companies/${companyId}/purchase-invoices/draft-from/?supplier=${supplier}${branch ? `&branch=${branch}` : ""}`);
      const have = new Set(lines.map((l) => l.receipt_line));
      setLines([...lines, ...got.lines.filter((l) => !have.has(l.receipt_line))]);
      if (!branch) setBranch(String(got.branch));
      if (!lines.length) {
        setCurrency(got.currency ?? "INR");
        if (!xr) setXr(got.exchange_rate ?? "");
      }
      if (!term && got.credit_term) setTerm(String(got.credit_term));
      setInterstate(got.interstate);
      if (!charges.length) setCharges(got.charges.map((c) => ({ key: nextKey++, item: String(c.item), amount: c.amount, gst_rate: c.gst_rate, in_stock_cost: c.in_stock_cost })));
    } catch (err) {
      setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  };
  const pickSupplier = (v: string) => {
    setSupplier(v);
    setLines([]);
    setCharges([]);
    const s = suppliers.find((x) => String(x.id) === v);
    if (s?.credit_term) setTerm(String(s.credit_term));
  };
  const changeLine = (i: number, patch: Partial<Line>) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, ...patch } : l)));
  const changeCharge = (key: number, patch: Partial<ChargeDraft>) => setCharges((cs) => cs.map((c) => (c.key === key ? { ...c, ...patch } : c)));

  // Totals as the server works them out: GST per line, the total to the rupee.
  const tax = (taxable: number, rate: number) => {
    const t = imp ? 0 : r2((taxable * rate) / 100);
    return interstate ? { c: 0, s: 0, i: t } : { c: r2(t / 2), s: r2(t - r2(t / 2)), i: 0 };
  };
  const calc = lines.map((l) => {
    const taxable = r2(num(l.qty) * num(l.rate));
    const t = tax(taxable, num(l.gst_rate));
    return { taxable, ...t, amount: r2(taxable + t.c + t.s + t.i) };
  });
  const ccalc = charges.map((c) => {
    const t = tax(num(c.amount), num(c.gst_rate));
    return { taxable: num(c.amount), ...t };
  });
  const all = [...calc, ...ccalc];
  const taxable = r2(all.reduce((s, x) => s + x.taxable, 0));
  const cgst = r2(all.reduce((s, x) => s + x.c, 0));
  const sgst = r2(all.reduce((s, x) => s + x.s, 0));
  const igst = r2(all.reduce((s, x) => s + x.i, 0));
  const exact = r2(taxable + cgst + sgst + igst);
  // An import bill's total is not rounded: it is the bill's, in its currency.
  const ours = imp ? exact : billTotal && Math.abs(num(billTotal) - exact) < 1 ? num(billTotal) : Math.round(exact);
  const inr = (v: number) => r2(v * num(xr));
  const matches = billTotal !== "" && Math.abs(num(billTotal) - ours) < 0.005;

  const sup = suppliers.find((s) => String(s.id) === supplier);
  const chargeItems = setup?.charge_items ?? [];
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean, billCheckReason = "") => {
    setError("");
    setBusy(true);
    const body = {
      supplier: Number(supplier) || 0,
      branch: Number(branch) || 0,
      bill_no: billNo,
      bill_date: billDate || null,
      posting_date: postingDate || billDate || null,
      credit_term: term ? Number(term) : null,
      bill_total: billTotal === "" ? null : billTotal,
      exchange_rate: imp && xr ? xr : null,
      notes,
      lines: lines.map((l) => ({ receipt_line: l.receipt_line, qty: l.qty || "0", rate: l.rate || "0", gst_rate: l.gst_rate || "0" })),
      charges: charges.filter((c) => c.item).map((c) => ({ item: Number(c.item), amount: c.amount || "0", gst_rate: c.gst_rate || "0", in_stock_cost: c.in_stock_cost })),
      submit,
      bill_check_reason: billCheckReason,
      ...advancesBody(saved?.order_advances, advTyped),
    };
    try {
      const done = draftId
        ? await api<Invoice>(`v1/purchase-invoices/${draftId}/`, body, "PATCH")
        : await api<Invoice>(`v1/companies/${companyId}/purchase-invoices/`, body);
      announceSaved("purchase_invoice_saved", { id: done.id, name: done.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSaved(done);
      setSavedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
    } catch (err) {
      const kept = keptDraft(err);
      if (kept && !draftId) {
        setDraftId(kept);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${kept}`);
      }
      // The supplier's bill differs (buying/bill_check.py): show the differences, ask for a reason.
      const differs = billCheckOf(err);
      if (differs) {
        setBillCheck(differs);
        setFiles((n) => n + 1);
        setBusy(false);
        return;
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

  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !inv ? "Edit Purchase Invoice" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : undefined}
        crumbs={[{ label: "Entry › Purchase › Purchase Invoice", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <button type="button" className="link" disabled title="Comes in a later piece of work">
              Scan e-invoice QR
            </button>
            <ActionsMenu label="Print" items={billPrintItems(draftId)} />
            <button type="submit" form="pinv-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy}>
              Save
            </button>
            {props.canSubmit && (
              <button type="button" disabled={busy || !!hold.hold} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="pinv-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{sup?.name ?? from?.supplier_name ?? inv?.supplier_name ?? "Pick a supplier"}</p>
            <p className="item-sub">
              <b>{inv?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {[...new Set(lines.map((l) => l.receipt_number))].map((n) => (
                <span key={n} className="tag">
                  {n}
                </span>
              ))}
            </p>
          </div>
          {draftId && <BillCheckBox invoiceId={draftId} stamp={`${files}-${savedAt}`} canSeen={props.canSubmit} />}
          <HoldBanner companyId={companyId} {...hold} entry="purchase invoice" />
          <ErrorNote error={error} />
          <Fold title="Supplier's Bill" open required>
            <Fields>
              <Field name="Supplier" required span={2}>
                <Combobox create={canAddMasters() ? ledgerPartyCreatable("supplier", companyId, () => undefined) : undefined}
                  required
                  value={supplier}
                  onChange={pickSupplier}
                  onType={findSuppliers}
                  options={[...suppliers, ...(inv && !suppliers.some((s) => s.id === inv.supplier) ? [{ id: inv.supplier, name: inv.supplier_name }] : [])].map((s) => ({
                    value: String(s.id),
                    label: s.name,
                  }))}
                />
              </Field>
              <BillTypePicker companyId={companyId} direct={false} locked={!!draftId || !!from} />
              <Field name="Bill No" required hint="The supplier's invoice number">
                <input value={billNo} maxLength={40} onChange={(e) => setBillNo(e.target.value)} />
              </Field>
              <Field name="Bill Date" required hint="The date on the supplier's invoice">
                <input type="date" value={billDate} onChange={(e) => changeBillDate(e.target.value)} />
              </Field>
              <Field name="Post Date" required hint="Posting date: the month the entries and GST credit go into; starts as the bill date">
                <input
                  type="date"
                  value={postingDate}
                  onChange={(e) => {
                    setPostingDate(e.target.value);
                    setPostingTouched(true);
                  }}
                />
              </Field>
              <Field name="Branch" required>
                <Combobox create={canAddMasters() ? creatable("branch", `companies/${companyId}/branches`, () => undefined) : undefined} required value={branch} onChange={setBranch} options={(setup?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} />
              </Field>
              <Field name="Credit Term" hint="Due dates count from the supplier's invoice date">
                <Combobox create={canAddMasters() ? creatable("credit_term", "credit-terms", () => undefined) : undefined} value={term} onChange={setTerm} empty="Due on the bill date" options={terms.map((t) => ({ value: String(t.id), label: t.name }))} />
              </Field>
              <Field
                name={`Bill Total ${cur}`}
                required
                hint={imp ? "The grand total printed on the bill, in the supplier's currency" : "The grand total printed on the bill"}
                note={
                  billTotal !== "" && (
                    <span className={matches ? "small ok-note" : "small bad-note"}>
                      {matches ? "✓ Matches our total" : `Our total is ${cur}${money(String(ours))}; difference ${cur}${money(String(r2(num(billTotal) - ours)))}`}
                    </span>
                  )
                }
              >
                <input inputMode="decimal" value={billTotal} onChange={(e) => setBillTotal(e.target.value)} />
              </Field>
              {imp && (
                <>
                  <Field name="Currency" hint="From the goods receipt; it cannot be changed">
                    <input value={currency} readOnly aria-readonly />
                  </Field>
                  <Field name="Rate" required hint={`Rupees per ${currency}. Starts at the receipt's rate; change it if you book at another rate`}>
                    <input inputMode="decimal" value={xr} onChange={(e) => setXr(e.target.value)} placeholder={`Rupees per ${currency}`} />
                  </Field>
                  <Field name="Bill ₹" hint="The supplier is credited with this. No GST: import IGST and duty are paid on the bill of entry" note={num(xr) ? <span className="small">{`${currency} ${money(String(ours))} × ${Number(xr)}`}</span> : undefined}>
                    <input value={num(xr) ? `₹${money(String(inr(ours)))}` : ""} readOnly aria-readonly />
                  </Field>
                </>
              )}
            </Fields>
            {supplier && (
              <p>
                <button type="button" className="secondary" onClick={getItems}>
                  Get items
                </button>{" "}
                <span className="small">Brings what this supplier's goods receipts still have to be billed.</span>
              </p>
            )}
          </Fold>
          <Fold title="Items" open summary={lines.length ? `${lines.length} ${lines.length === 1 ? "line" : "lines"}` : ""}>
            {lines.length === 0 ? (
              <p className="small">Pick the supplier and click "Get items", or open this from a Goods Receipt's "Create ▾".</p>
            ) : (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th>Receipt</th>
                      <th className="num">To Bill</th>
                      <th className="num">Bill Qty</th>
                      <th>Unit</th>
                      <th className="num">Receipt Rate{imp ? ` ${currency}` : ""}</th>
                      <th className="num">Bill Rate{imp ? ` ${currency}` : ""}</th>
                      <th className="num">{imp ? `Amount ${currency}` : "Taxable ₹"}</th>
                      {!imp && <th className="num">GST %</th>}
                      {!imp && <th className="num">GST ₹</th>}
                      <th className="num">Amount ₹</th>
                      <th className="no-print" />
                    </tr>
                  </thead>
                  <tbody>
                    {lines.map((l, i) => {
                      const differs = num(l.rate) !== num(l.receipt_rate);
                      return (
                        <tr key={l.receipt_line} className={differs ? "differs" : undefined}>
                          <td>{i + 1}</td>
                          <td className="po-item">
                            <ItemLink id={l.item} name={l.item_name} newTab />
                            <span className="small">
                              {l.item_number && `${l.item_number} · `}HSN {l.hsn}
                              {l.gst_not_eligible && " · GST not eligible: added to cost"}
                              {differs && ` · bill rate differs by ${cur}${money(String(r2(num(l.rate) - num(l.receipt_rate))))} per ${l.unit_name}`}
                            </span>
                            <BatchesLine batches={l.batches} newTab />
                          </td>
                          <td className="nowrap">{l.receipt_number}</td>
                          <td className="num">{Number(l.unbilled_qty)}</td>
                          <td className="num">
                            <input className="num-in" inputMode="decimal" value={l.qty} onChange={(e) => changeLine(i, { qty: e.target.value })} aria-label="Bill quantity" />
                          </td>
                          <td>{l.unit_name}</td>
                          <td className="num nowrap" title={l.rate_locked ? `Locked on the order: ${l.rate_source}` : undefined}>
                            {money(l.receipt_rate)}
                            {l.rate_locked && <span aria-label="locked"> 🔒</span>}
                          </td>
                          <td className="num">
                            <input className="num-in" inputMode="decimal" value={l.rate} onChange={(e) => changeLine(i, { rate: e.target.value })} aria-label="Bill rate" />
                            {l.rate_locked && num(l.rate) > num(l.receipt_rate) && (
                              <span className="rate-differs">
                                {cur}
                                {money(String(r2(num(l.rate) - num(l.receipt_rate))))} above the agreed price ({cur}
                                {money(String(r2((num(l.rate) - num(l.receipt_rate)) * num(l.qty))))} more). The purchaser is told on Submit.
                              </span>
                            )}
                          </td>
                          <td className="num">{money(String(calc[i].taxable))}</td>
                          {!imp && (
                            <td className="num">
                              <input className="num-in small-in" inputMode="decimal" value={l.gst_rate} onChange={(e) => changeLine(i, { gst_rate: e.target.value })} aria-label="GST %" />
                            </td>
                          )}
                          {!imp && <td className="num">{money(String(r2(calc[i].c + calc[i].s + calc[i].i)))}</td>}
                          <td className="num">{imp ? (num(xr) ? money(String(inr(calc[i].amount))) : "") : money(String(calc[i].amount))}</td>
                          <td className="no-print">
                            <button type="button" className="link danger" onClick={() => setLines(lines.filter((_, n) => n !== i))}>
                              Remove
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </Fold>
          <Fold title="Charges on the Bill" open summary={charges.length ? `${charges.length}` : "None"}>
            {charges.length > 0 && (
              <table className="grid">
                <thead>
                  <tr>
                    <th>Charge</th>
                    <th className="num">{imp ? `Amount ${currency}` : "Taxable ₹"}</th>
                    {!imp && <th className="num">GST %</th>}
                    <th>Already in Stock Cost</th>
                    <th className="no-print" />
                  </tr>
                </thead>
                <tbody>
                  {charges.map((c) => (
                    <tr key={c.key}>
                      <td>
                        <Combobox create={canAddMasters() ? itemCreatable(() => undefined) : undefined}
                          value={c.item}
                          onChange={(v) => {
                            const it = chargeItems.find((x) => String(x.id) === v);
                            changeCharge(c.key, { item: v, gst_rate: it?.gst_rate ?? c.gst_rate, in_stock_cost: it ? it.add_to_stock !== "no" : c.in_stock_cost });
                          }}
                          options={chargeItems.map((x) => ({ value: String(x.id), label: x.name }))}
                          ariaLabel="Charge"
                        />
                      </td>
                      <td className="num">
                        <input className="num-in" inputMode="decimal" value={c.amount} onChange={(e) => changeCharge(c.key, { amount: e.target.value })} aria-label="Charge amount" />
                      </td>
                      {!imp && (
                        <td className="num">
                          <input className="num-in small-in" inputMode="decimal" value={c.gst_rate} onChange={(e) => changeCharge(c.key, { gst_rate: e.target.value })} aria-label="Charge GST %" />
                        </td>
                      )}
                      <td>
                        <label className="tick">
                          <input type="checkbox" checked={c.in_stock_cost} onChange={(e) => changeCharge(c.key, { in_stock_cost: e.target.checked })} />
                          <span className="small">{c.in_stock_cost ? "Added to the goods by the receipt" : "Booked to the charge's expense"}</span>
                        </label>
                      </td>
                      <td className="no-print">
                        <button type="button" className="link danger" onClick={() => setCharges(charges.filter((x) => x.key !== c.key))}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <button type="button" className="link" onClick={() => setCharges([...charges, { key: nextKey++, item: "", amount: "", gst_rate: "", in_stock_cost: false }])}>
              Add charge
            </button>
          </Fold>
          {imp ? (
            <Fold title="Totals" open summary={`${currency} ${money(String(ours))}${num(xr) ? ` = ₹${money(String(inr(ours)))} at ${Number(xr)}` : ""}`}>
              <ImportTotals currency={currency} total={ours} rate={xr} rupees={num(xr) ? inr(ours) : ""} />
            </Fold>
          ) : (
            <Fold title="Totals" open summary={`₹${money(String(ours))}`}>
              <Totals taxable={taxable} cgst={cgst} sgst={sgst} igst={igst} roundOff={r2(ours - exact)} total={ours} />
            </Fold>
          )}
          {saved && <TdsBox<Invoice> billId={saved.id} tds={saved.tds} total={saved.total} draft onChanged={setSaved} />}
          {saved && <OrderAdvancesBox companyId={companyId} box={saved.order_advances} typed={advTyped} onType={setAdvTyped} />}
          {saved && <EntriesBox entries={saved.entries ?? []} dues={saved.dues ?? []} draft currency={saved.currency} />}
          <Fold title="Notes" open={!!notes}>
            <Fields>
              <Field name="Note" span={3} top hint="Only for our own people">
                <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
            </Fields>
          </Fold>
        </div>
        <DocSide type="purchase_invoice" id={draftId} onChange={() => setFiles((n) => n + 1)} />
      </form>
      {billCheck && (
        <BillCheckPopup
          check={billCheck}
          busy={busy}
          onClose={() => setBillCheck(null)}
          onSubmit={(reason) => {
            setBillCheck(null);
            save(true, reason);
          }}
        />
      )}
    </section>
  );
}

/** An import bill's totals: the bill in its currency and in rupees at its rate; no GST. */
export function ImportTotals(t: { currency: string; total: number | string; rate: string | null | undefined; rupees: number | string }) {
  return (
    <table className="grid totals-box">
      <tbody>
        <tr>
          <td>
            <b>Total {t.currency}</b>
          </td>
          <td className="num">
            <b>{money(String(t.total))}</b>
          </td>
        </tr>
        <tr>
          <td>Exchange Rate (₹ per {t.currency})</td>
          <td className="num">{t.rate ? Number(t.rate) : ""}</td>
        </tr>
        <tr>
          <td>
            <b>Total ₹</b>
            <div className="small">No GST: import IGST and duty are paid on the bill of entry</div>
          </td>
          <td className="num">
            <b>{t.rupees === "" ? "" : money(String(t.rupees))}</b>
          </td>
        </tr>
      </tbody>
    </table>
  );
}

export function Totals(t: {
  taxable: number | string;
  cgst: number | string;
  sgst: number | string;
  igst: number | string;
  roundOff: number | string;
  total: number | string;
  /** Reverse charge: the GST is not on the supplier's bill; we pay it (shown under the total). */
  rcm?: boolean;
}) {
  const gst: [string, number | string][] = [
    ["CGST", t.cgst],
    ["SGST", t.sgst],
    ["IGST", t.igst],
  ];
  const rows: [string, number | string][] = [["Taxable", t.taxable], ...(t.rcm ? [] : gst), ["Round Off", t.roundOff]];
  const ours = gst.filter(([, v]) => Number(v));
  const ourTotal = ours.reduce((s, [, v]) => s + Number(v), 0);
  return (
    <table className="grid totals-box">
      <tbody>
        {rows
          .filter(([k, v]) => Number(v) || k === "Taxable")
          .map(([k, v]) => (
            <tr key={k}>
              <td>{k}</td>
              <td className="num">{money(String(v))}</td>
            </tr>
          ))}
        <tr>
          <td>
            <b>{t.rcm ? "Supplier's Bill Total (no GST)" : "Total"}</b>
          </td>
          <td className="num">
            <b>{money(String(t.total))}</b>
          </td>
        </tr>
        {t.rcm && ourTotal > 0 && (
          <tr>
            <td>
              <span className="tag">RCM</span> <b>GST We Pay To The Government</b>
              <div className="small">{ours.map(([k, v]) => `${k} ${money(String(v))}`).join(" + ")}, paid in cash with the month's GSTR-3B</div>
            </td>
            <td className="num">
              <b>{money(String(ourTotal))}</b>
            </td>
          </tr>
        )}
      </tbody>
    </table>
  );
}

/** "Entries on Submit" and "Due Dates": what a draft would post (as last saved), or what was posted. */
export function EntriesBox({ entries, dues, draft, currency, children }: { entries: Entry[]; dues: Due[]; draft?: boolean; currency?: string; children?: ReactNode }) {
  const fc = !!currency && currency !== "INR";
  const dr = entries.reduce((s, e) => s + num(e.debit), 0);
  const cr = entries.reduce((s, e) => s + num(e.credit), 0);
  return (
    <>
      <Fold title={draft ? "Entries on Submit" : "Entries"} open>
        {draft && <p className="small">As last saved; click "Save" to see them again after a change.</p>}
        {entries.length === 0 ? (
          <p className="small">Nothing to post yet.</p>
        ) : entries.length === 1 && !entries[0].ledger ? (
          <p className="use-note">{entries[0].why}</p>
        ) : (
          <table className="grid">
            <thead>
              <tr>
                <th>Ledger</th>
                <th>Why</th>
                <th className="num">Debit ₹</th>
                <th className="num">Credit ₹</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e, i) => (
                <tr key={i}>
                  <td>{e.ledger}</td>
                  <td className="small">{e.why}</td>
                  <td className="num">{num(e.debit) ? money(e.debit) : ""}</td>
                  <td className="num">{num(e.credit) ? money(e.credit) : ""}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td colSpan={2}>Total</td>
                <td className="num">{money(String(r2(dr)))}</td>
                <td className="num">{money(String(r2(cr)))}</td>
              </tr>
            </tfoot>
          </table>
        )}
        {children}
      </Fold>
      {dues.length > 0 && (
        <Fold title="Due Dates" open>
          <table className="grid totals-box">
            <thead>
              <tr>
                <th>Due On</th>
                {fc && <th className="num">Amount {currency}</th>}
                <th className="num">Amount ₹</th>
              </tr>
            </thead>
            <tbody>
              {dues.map((d) => (
                <tr key={d.due_date + d.amount}>
                  <td>{shortDate(d.due_date)}</td>
                  {fc && <td className="num">{d.fc_amount ? money(d.fc_amount) : ""}</td>}
                  <td className="num">{money(d.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Fold>
      )}
    </>
  );
}

// The view ------------------------------------------------------------------------

function InvoiceView({ companyId, id, can, owner = false }: { companyId: number; id: number; can: (p: string) => boolean; owner?: boolean }) {
  const [inv, setInv] = useState<Invoice | null>(null);
  const hold = useHold(companyId, inv?.status === "draft" ? inv.supplier : null);
  const drafts = useSavedDrafts(companyId, "purchase_invoice", inv?.status === "submitted" ? inv.id : null, inv);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Invoice>(`v1/purchase-invoices/${id}/`).then(setInv, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("purchase_invoice_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Invoice>(`v1/purchase-invoices/${id}/cancel/`, { reason });
      setInv(done);
      setCancelling(false);
      announceSaved("purchase_invoice_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!inv)
    return (
      <section className="page">
        <PageHeader title="Purchase Invoice" crumbs={[{ label: "Entry › Purchase › Purchase Invoice", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = inv.status === "draft";
  const supp = inv.kind === "supplementary";
  const direct = inv.kind === "direct";
  const imp = !!inv.currency && inv.currency !== "INR";
  const name = supp ? "Supplementary Bill" : "Purchase Invoice";
  return (
    <section className="page">
      <PageHeader
        title={inv.number ? `${name} ${inv.number}` : `${name} (draft)`}
        sub={
          inv.number && inv.submitted_at
            ? `Submitted as ${inv.number} on ${showDate(inv.submitted_at.slice(0, 10))} at ${new Date(inv.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Purchase › Purchase Invoice", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${inv.id}`)}>
                Edit
              </button>
            )}
            {can("cancel") && inv.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel invoice
              </button>
            )}
            <ActionsMenu label="Print" items={billPrintItems(inv.id, inv.kind === "supplementary" ? "Supplementary Bill" : "Purchase Invoice", inv.needs_self_invoice)} />
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${inv.id}`)}>
                Open to Submit
              </button>
            )}
            {inv.status === "submitted" && direct && imp && (
              // An imported fixed asset: its bill of entry is made from this bill (no goods receipt).
              <ActionsMenu
                label="Create"
                main
                items={[
                  draftOr(companyId, drafts, "bill_of_entry", {
                    label: "Bill of Entry (customs duty)",
                    onClick: () => openTab(`#/companies/${companyId}/bills-of-entry?form=new&bill=${inv.id}`),
                  }),
                ]}
              />
            )}
            {inv.status === "submitted" && direct && !imp && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  // A bill without goods receipt: goods not kept in stock take a debit note (2026-12-11).
                  draftOr(companyId, drafts, "debit_note", {
                    label: "Debit Note",
                    disabled: !(inv.expense_lines ?? []).some((l) => l.debitable),
                    title: (inv.expense_lines ?? []).some((l) => l.debitable) ? undefined : "Only goods not kept in stock take a debit note; services do not",
                    onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${inv.id}`),
                  }),
                ]}
              />
            )}
            {inv.status === "submitted" && !supp && !direct && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  // One saved draft debit note stands for both kinds: finish it before starting another.
                  ...(drafts.debit_note
                    ? [draftOr(companyId, drafts, "debit_note", { label: "" })]
                    : [
                        {
                          label: "Debit Note (goods sent back)",
                          onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${inv.id}`),
                        },
                        {
                          label: "Debit Note (rate charged higher)",
                          onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${inv.id}&reason=rate`),
                        },
                        {
                          label: "Debit Note (cash discount)",
                          onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${inv.id}&reason=cash`),
                        },
                        {
                          label: "Debit Note (charges claimed back)",
                          disabled: !(inv.charges ?? []).length,
                          title: (inv.charges ?? []).length ? undefined : "This bill has no charges",
                          onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${inv.id}&reason=charges`),
                        },
                      ]),
                  draftOr(companyId, drafts, "supplementary_bill", {
                    label: "Supplementary Bill (rate charged lower)",
                    onClick: () => openTab(`${base(companyId)}?form=new&supplementary=${inv.id}`),
                  }),
                  draftOr(companyId, drafts, "supplier_complaint", {
                    label: "Supplier Complaint (problem with the goods)",
                    onClick: () => openTab(`#/companies/${companyId}/supplier-complaints?form=new&invoice=${inv.id}`),
                  }),
                ]}
              />
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{inv.supplier_name}</p>
            <p className="item-sub">
              <b>{inv.number || "Number given on Submit"}</b>
              <span className={pillClass(inv.status)}>{inv.status_label}</span>
              <span className="tag">Bill {inv.bill_no}</span>
              {supp && <span className="tag">Supplementary · against Bill {inv.original_bill_no}</span>}
              {direct && <span className="tag">Without goods receipt</span>}
              {inv.reverse_charge && <span className="tag">Reverse Charge</span>}
              {inv.receipts.map((r) => (
                <span key={r.id} className="tag">
                  {r.number}
                </span>
              ))}
            </p>
          </div>
          {inv.status === "cancelled" && <p className="use-note">Cancelled: {inv.cancel_reason}</p>}
          {inv.kind === "regular" && inv.status !== "cancelled" && <BillCheckBox invoiceId={inv.id} stamp={String(files)} canSeen={can("submit")} />}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this invoice cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Entered with the wrong rate" />
              </label>
              <p className="small">The entries are reversed and the receipts show the goods as not billed again.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the invoice
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel invoice
                </button>
              </div>
            </div>
          )}
          <HoldBanner companyId={companyId} {...hold} entry="purchase invoice" />
          <MadeByNote made={inv.made_by} />
          <ErrorNote error={error} />
          <Fold title="Supplier's Bill" open>
            <dl className="kv">
              {(
                [
                  ["Supplier", inv.supplier_name + (inv.supplier_gstin ? ` · ${inv.supplier_gstin}` : "")],
                  ["Supplier Invoice No", inv.bill_no],
                  ["Supplier Invoice Date", showDate(inv.bill_date)],
                  ["Posting Date", showDate(inv.posting_date)],
                  ["Branch", inv.branch_name],
                  ["Credit Term", inv.credit_term_name ? `${inv.credit_term_name} (${inv.credit_term_summary})` : ""],
                  ["Against Invoice", supp ? `${inv.original_number} · Bill ${inv.original_bill_no}` : ""],
                  ["Purchase Orders", (inv.orders ?? []).join(", ")],
                  ["Later Changes", (inv.later ?? []).map((x) => `${x.kind === "debit_note" ? "Debit Note" : "Supplementary Bill"} ${x.number} (₹${money(x.total)})`).join(", ")],
                  ["Supplier's Bill Total", imp && inv.fc_bill_total ? `${inv.currency} ${money(inv.fc_bill_total)}` : inv.bill_total ? `₹${money(inv.bill_total)}` : ""],
                  ["Exchange Rate", imp && inv.exchange_rate ? `₹${Number(inv.exchange_rate)} per ${inv.currency}` : ""],
                  ["Bill in Rupees", imp ? `₹${money(inv.total)}` : ""],
                  ["Reverse Charge", inv.reverse_charge ? `Yes · input credit ${inv.rcm_input_credit === false ? "cannot be claimed (added to cost)" : "can be claimed"}` : ""],
                  ["Reverse Charge Reason", inv.reverse_charge_reason ?? ""],
                  ["Self Invoice", inv.self_invoice_no ? `${inv.self_invoice_no} (Print ▾ › "Self Invoice")` : inv.needs_self_invoice && inv.status === "draft" ? "Numbered on Submit" : ""],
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
          {supp ? (
            <Fold title="Items" open>
              <RateLinesTable lines={inv.rate_lines ?? []} way="up" interstate={inv.interstate} />
            </Fold>
          ) : direct ? (
            <Fold title="Items and Services" open>
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item or Ledger</th>
                      <th>Description</th>
                      <th>HSN / SAC</th>
                      <th className="num">Qty</th>
                      <th>Unit</th>
                      <th className="num">Rate{imp ? ` ${inv.currency}` : ""}</th>
                      {imp && <th className="num">Amount {inv.currency}</th>}
                      <th className="num">Taxable ₹</th>
                      {!imp && <th className="num">GST %</th>}
                      {!imp && <th className="num">{inv.reverse_charge ? "GST We Pay ₹" : "GST ₹"}</th>}
                      <th>Booked To</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(inv.expense_lines ?? []).map((l, i) => (
                      <tr key={l.id ?? i}>
                        <td>{i + 1}</td>
                        <td className="po-item">
                          <b>{l.name}</b>
                          <span className="small">{l.what}</span>
                          {l.order_number && (
                            <span className="small">
                              <span className="tag">{l.what === "Goods to come" ? "Goods To Come" : "Bill Only"}</span> from Purchase Order {l.order_number}
                            </span>
                          )}
                          {l.epcg_label && (
                            <span className="small">
                              <b className="fact-label">EPCG Licence · S.No</b> {l.epcg_label} · duty saved ₹{money(l.epcg_duty_saved ?? "0")}, obligation 6 × 75% = ₹
                              {money(l.epcg_obligation ?? "0")}
                            </span>
                          )}
                        </td>
                        <td>{l.description}</td>
                        <td>{l.hsn}</td>
                        <td className="num">{Number(l.qty)}</td>
                        <td>{l.unit_name}</td>
                        <td className="num">{money(imp ? (l.fc_rate ?? l.rate) : l.rate)}</td>
                        {imp && <td className="num">{money(l.fc_amount ?? "0")}</td>}
                        <td className="num">{money(l.taxable)}</td>
                        {!imp && <td className="num">{Number(l.gst_rate)}</td>}
                        {!imp && <td className="num">{money(String(r2(num(l.cgst) + num(l.sgst) + num(l.igst))))}</td>}
                        <td>
                          {l.booked_to_name}
                          {l.gst_not_eligible && <div className="small">GST not eligible: added to cost</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Fold>
          ) : (
            <Fold title="Items" open>
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th>Receipt</th>
                      <th className="num">Qty</th>
                      <th>Unit</th>
                      <th className="num">Receipt Rate{imp ? ` ${inv.currency}` : ""}</th>
                      <th className="num">Bill Rate{imp ? ` ${inv.currency}` : ""}</th>
                      <th className="num">{imp ? `Amount ${inv.currency}` : "Taxable ₹"}</th>
                      {!imp && <th className="num">GST %</th>}
                      {!imp && <th className="num">GST ₹</th>}
                      <th className="num">Amount ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(inv.lines ?? []).map((l, i) => {
                      const differs = num(l.fc_rate ?? l.rate) !== num(l.receipt_rate);
                      return (
                        <tr key={l.receipt_line} className={differs ? "differs" : undefined}>
                          <td>{i + 1}</td>
                          <td className="po-item">
                            <ItemLink id={l.item} name={l.item_name} />
                            <span className="small">
                              {l.item_number && `${l.item_number} · `}HSN {l.hsn}
                              {l.gst_not_eligible && " · GST not eligible: added to cost"}
                              {inv.status === "submitted" && (num(l.stock_difference) || num(l.price_difference))
                                ? ` · rate difference: ${[
                                    num(l.stock_difference) ? `₹${money(l.stock_difference ?? "0")} to stock on hand` : "",
                                    num(l.price_difference) ? `₹${money(l.price_difference ?? "0")} to Purchase Price Difference` : "",
                                  ]
                                    .filter(Boolean)
                                    .join(", ")}`
                                : ""}
                            </span>
                            <BatchesLine batches={l.batches} />
                          </td>
                          <td className="nowrap">{l.receipt_number}</td>
                          <td className="num">{Number(l.qty)}</td>
                          <td>{l.unit_name}</td>
                          <td className="num nowrap">
                            {money(l.receipt_rate)}
                            {l.rate_locked && <span title={`Locked on the order: ${l.rate_source}`}> 🔒</span>}
                          </td>
                          <td className="num">{money(l.fc_rate ?? l.rate)}</td>
                          <td className="num">{money(l.fc_amount ?? l.taxable ?? "0")}</td>
                          {!imp && <td className="num">{Number(l.gst_rate)}</td>}
                          {!imp && <td className="num">{money(String(r2(num(l.cgst) + num(l.sgst) + num(l.igst))))}</td>}
                          <td className="num">{money(l.amount ?? "0")}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Fold>
          )}
          {!!inv.charges?.length && (
            <Fold title="Charges on the Bill" open>
              <table className="grid">
                <thead>
                  <tr>
                    <th>Charge</th>
                    <th>SAC</th>
                    {imp && <th className="num">Amount {inv.currency}</th>}
                    <th className="num">{imp ? "Amount ₹" : "Taxable ₹"}</th>
                    {!imp && <th className="num">GST %</th>}
                    {!imp && <th className="num">GST ₹</th>}
                    <th>Booked</th>
                  </tr>
                </thead>
                <tbody>
                  {inv.charges.map((c, i) => (
                    <tr key={i}>
                      <td>{c.item_name}</td>
                      <td>{c.sac}</td>
                      {imp && <td className="num">{money(c.fc_amount ?? "0")}</td>}
                      <td className="num">{money(c.amount)}</td>
                      {!imp && <td className="num">{Number(c.gst_rate)}</td>}
                      {!imp && <td className="num">{money(String(r2(num(c.cgst) + num(c.sgst) + num(c.igst))))}</td>}
                      <td className="small">{c.in_stock_cost ? "Already in stock cost by the receipt" : "To the charge's expense"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
          {direct && (
            <AgainstViewBox<Invoice>
              companyId={companyId}
              billId={inv.id}
              taxable={inv.taxable_total}
              rows={inv.against ?? []}
              stockCost={Number(inv.stock_cost ?? 0)}
              canChange={inv.status === "draft" || (inv.status === "submitted" && !Number(inv.stock_cost ?? 0)) ? can("create") : false}
              onSaved={(done) => {
                setInv(done);
                announceSaved("purchase_invoice_saved", { id: done.id, name: done.number || "Draft" });
              }}
            />
          )}
          {imp ? (
            <Fold title="Totals" open summary={`${inv.currency} ${money(inv.fc_total ?? "0")} = ₹${money(inv.total)}`}>
              <ImportTotals currency={inv.currency ?? ""} total={inv.fc_total ?? "0"} rate={inv.exchange_rate} rupees={inv.total} />
            </Fold>
          ) : (
            <Fold title="Totals" open summary={`₹${money(inv.total)}`}>
              <Totals taxable={inv.taxable_total} cgst={inv.cgst_total} sgst={inv.sgst_total} igst={inv.igst_total} roundOff={inv.round_off} total={inv.total} rcm={inv.reverse_charge} />
            </Fold>
          )}
          <TdsBox<Invoice> billId={inv.id} companyId={companyId} tds={inv.tds} total={inv.total} draft={draft && can("create")} onChanged={setInv} />
          <OrderAdvancesBox
            companyId={companyId}
            box={inv.order_advances}
            submitted={!draft}
            cancelUrl={owner && inv.status === "submitted" ? `v1/purchase-invoices/${inv.id}/advances/cancel/` : undefined}
            onCancelled={(x) => setInv(x as Invoice)}
          />
          <EntriesBox entries={inv.entries ?? []} dues={inv.dues ?? []} draft={draft} currency={inv.currency} />
          {inv.notes && (
            <Fold title="Notes" open>
              <p className="pre">{inv.notes}</p>
            </Fold>
          )}
          <TransitInsuranceView rows={inv.insurance ?? []} />
          {!supp && !direct && <StockEntries companyId={companyId} kind="purchase_invoice" id={inv.id} stamp={inv.status} />}
          <CostFollowed companyId={companyId} kind="purchase_invoice" id={inv.id} stamp={inv.status} />
          <Connections companyId={companyId} kind="purchase_invoice" id={inv.id} stamp={inv.status} create={inv.status === "submitted" && !supp && !direct ? { debit_note: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${inv.id}`), supplementary_bill: () => openTab(`${base(companyId)}?form=new&supplementary=${inv.id}`) } : undefined} />
        </div>
        <DocSide type="purchase_invoice" id={inv.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="purchase_invoice" id={inv.id} stamp={JSON.stringify(inv) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
