import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { api, type SignedIn, API_ROOT } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { LedgerPosting } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections } from "./Connections";
import { useItemSearch } from "./ItemSearch";
import { useReturns } from "./Refresh";
import { StatementMail } from "./Payables";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Accounts › Receipt (Sidharth, 2026-12-18, preview mockups/receipt-voucher/1): money received
 * from ONE customer into a bank or cash ledger, set against its open invoices. Each ticked invoice takes
 * "Received Now" and the "TDS Deducted" by the customer under a section; the invoice is settled by both
 * (Dr bank, Dr TDS Receivable, Cr customer). Anything over the invoices is "On Account" (an advance).
 * The Accounts role submits; only the Owner cancels a submitted receipt. "Make Receipt" on Accounts
 * Receivable makes a draft from ticked invoices of one customer. Served by selling/receipts.py.
 * A customer billed in a foreign currency (any, not only USD: preview mockups/receipt-voucher/2) pays in it:
 * invoices show in that currency at their booked rate, "Received" and "Bank Charges" (kept by foreign banks)
 * are typed in it, the bank's rate is typed from its advice, and the difference is "Exchange Gain or Loss". */

type Customer = { id: number; name: string; is_active: boolean; customer_number: string; currency?: string };
type Section = { value: string; label: string; rate: string };
type Setup = {
  customers: Customer[];
  received_in?: { id: number; name: string; cash: boolean; balance: string }[];
  modes?: { value: string; label: string }[];
  sections?: Section[];
  cash_limit?: string | null;
  purposes?: { value: string; label: string }[];
};
type OpenBill = {
  key: string;
  invoice: number | null;
  bill_no: string;
  bill_date: string;
  due_date: string | null;
  late: number;
  amount: string;
  taxable: string | null;
  cn: string;
  cn_note: string;
  received: string;
  received_note: string;
  balance: string;
  in_draft: { id: number; date: string }[];
  // A foreign currency invoice: the same in its currency, at the rate it was booked.
  currency?: string;
  rate?: string | null;
  fc_amount?: string | null;
  fc_cn?: string | null;
  fc_received?: string | null;
  fc_balance?: string | null;
};
type Bills = {
  bills: OpenBill[];
  total_due: string;
  overdue: string;
  advance: string;
  credit_limit: string;
  credit_term: string;
  salesman: string;
  pan: string;
  currency?: string;
  fc_total_due?: string | null;
  fc_advance?: string | null;
  advances?: OpenAdvance[];
  orders?: OpenOrder[];
};
/** A sales order an advance can be received against (2026-12-26, preview order-advances/2). */
type OpenOrder = {
  order: number;
  number: string;
  date: string;
  currency: string;
  customer_po_no: string;
  total: string;
  billed: string;
  advance_earlier: string;
  advance_percent: string | null;
  advance_due: string | null;
  term: string;
};
/** Part of the advance against one order, with what invoices adjusted of it. */
type OrderTag = { order: number; number: string; date: string; amount: string; inr: string; adjusted: string; left: string; released: boolean };
/** An earlier "On Account" receipt of the customer with something left to use (preview receipt-advances/1). */
type OpenAdvance = {
  advance: number;
  number: string;
  date: string;
  reference: string;
  purpose_code: string;
  received: string;
  currency: string;
  rate: string | null;
  used_earlier: string;
  used_on: string;
  left: string;
  in_draft: { id: number; date: string }[];
};
type Realisation = { shipping_bill_no: string; shipping_bill_date: string | null; fob: string | null; invoice_value: string; realised: string; full: boolean; due_by: string };
type Line = {
  key: string;
  invoice: number | null;
  bill_no: string;
  bill_date: string;
  due_date: string | null;
  amount: string;
  cn: string;
  cn_note: string;
  received_earlier: string;
  received_note: string;
  balance: string;
  received_now: string;
  tds: string;
  tds_section: string;
  still_due: string;
  rate?: string;
  fc_amount?: string;
  fc_cn?: string;
  fc_received_earlier?: string;
  fc_balance?: string;
  fc_received_now?: string;
  fc_charges?: string;
  fc_still_due?: string;
  realisation?: Realisation | null;
};
type Receipt = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  customer: number;
  customer_name: string;
  customer_number: string;
  received_in: number;
  received_in_name: string;
  branch_name: string;
  receipt_date: string;
  mode: string;
  mode_label: string;
  reference: string;
  cheque_date: string | null;
  drawn_on: string;
  narration: string;
  on_account: string;
  untagged?: string;
  orders?: OrderTag[];
  tds_total: string;
  total: string;
  settled: string;
  currency: string;
  exchange_rate: string | null;
  fc_total: string;
  fc_on_account: string;
  fc_bank_charges: string;
  bank_charges: string;
  exchange_difference: string;
  purpose_code: string;
  firc_no: string;
  advance_used: string;
  set_off_only: boolean;
  advances: { advance: number; number: string; date: string; amount: string; fc_amount: string | null; rate: string | null }[];
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  lines?: Line[];
};
/** A ticked invoice on the form: what came in, the TDS and its section (a foreign currency invoice:
 * what came in and the banks' charges, in its currency). */
type Pick = { amount: string; tds: string; section: string; charges?: string };

const base = (companyId: number) => `#/companies/${companyId}/receipts`;
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const today = () => new Date().toISOString().slice(0, 10);
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const amt = (v: string) => (Number(v) ? money(v) : "");
const num = (v: string | undefined) => Number(v || 0);
const r2 = (v: number) => Math.round(v * 100) / 100;
/** A rate as typed, without trailing zeros: 85.200000000 → 85.2. */
const plainRate = (v: string | null | undefined) => (v ? String(Number(v)) : "");
/** "Print ▾": the Receipt Advice (for the customer) or our Receipt Voucher (selling/receipt_pdf.py). */
const pdf = (id: number, voucher = false, download = false) => openTab(`${API_ROOT}/v1/receipts/${id}/pdf/?${voucher ? "layout=voucher&" : ""}${download ? "download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Receipt Advice", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Receipt Voucher (office)", onClick: () => id && pdf(id, true), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, false, true), disabled: !id, title: why },
  ];
};

export function ReceiptsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const owner = session.user.is_owner;
  const can = (p: string) => owner || session.permissions.includes(`accounts.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} canSubmit={can("submit")} />;
  if (view > 0) return <ReceiptView companyId={companyId} id={view} can={can} owner={owner} />;
  return <ReceiptList companyId={companyId} canCreate={can("create")} />;
}

/** "Make Receipt" on Accounts Receivable: the ticked invoices of one customer become a draft (or go
 * into its saved draft), which then opens. */
export async function makeReceipt(companyId: number, bills: string[]): Promise<void> {
  const made = await api<{ id: number; saved_draft: boolean }>(`v1/companies/${companyId}/receipts/make/`, { bills });
  announceSaved("receipt_saved", { id: made.id, name: "Draft" });
  openTab(`${base(companyId)}?form=${made.id}`);
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Receipt>[] = [
  { key: "number", label: "Receipt No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.receipt_date)} ${showDate(r.receipt_date)}`, cell: (r) => dmy(r.receipt_date) },
  { key: "customer", label: "Customer", standard: true, text: (r) => r.customer_name, cell: (r) => r.customer_name },
  { key: "received_in", label: "Received In", standard: true, text: (r) => r.received_in_name, cell: (r) => r.received_in_name },
  { key: "mode", label: "Mode", standard: true, nowrap: true, text: (r) => r.mode_label, cell: (r) => r.mode_label },
  { key: "reference", label: "UTR / Cheque No", standard: true, text: (r) => r.reference, cell: (r) => r.reference },
  { key: "tds", label: "TDS ₹", standard: true, num: true, text: (r) => `${r.tds_total} ${money(r.tds_total)}`, cell: (r) => amt(r.tds_total) },
  { key: "total", label: "Amount ₹", standard: true, num: true, text: (r) => `${r.total} ${money(r.total)}`, cell: (r) => money(r.total) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function ReceiptList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("Receipts.view", () => listStart("submitted").view);
  const list = useEntryList<Receipt>({
    name: "Receipts",
    list: "receipts",
    url: `v1/companies/${companyId}/receipts/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("Receipts.selectedId", null);
  useCreated("receipt_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Receipts: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Receipt"
        crumbs={[{ label: "Entry › Accounts", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "receipt" : "receipts"}. Money received from customers against their invoices; ticked invoices on Accounts Receivable make them too.`}
        actions={
          <>
            <button type="button" className="secondary" onClick={() => openTab(`#/companies/${companyId}/accounts-receivable`)}>
              Accounts Receivable
            </button>
            {printing.menu([...printing.items, columns.item])}
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New Receipt
              </button>
            )}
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
                    No receipts match.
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
          </table>
          <Pager data={list.data} noun="receipts" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a receipt to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Receipt details">
            <SidePanel title={selected.number || "Draft receipt"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Customer", selected.customer_name],
                  ["Date", showDate(selected.receipt_date)],
                  ["Received In", selected.received_in_name],
                  ["Mode", selected.mode_label],
                  ["UTR / Cheque No", selected.reference],
                  ["Amount", selected.set_off_only ? "Advance Set-Off" : selected.currency !== "INR" ? `${selected.currency} ${money(selected.fc_total)} · ₹${money(selected.total)}` : `₹${money(selected.total)}`],
                  ["TDS Deducted", Number(selected.tds_total) ? `₹${money(selected.tds_total)}` : ""],
                  ["Made By", selected.created_by_name],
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
              <ChangeLog company={companyId} type="receipt" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The invoices received against, as the view and the advice show them -----------------------------

type UsedAdvance = Receipt["advances"][number];

/** "Advance against order …" rows: the part of the advance kept for a sales order (adjusted on its invoice). */
function OrderRows({ orders, fc, span }: { orders: OrderTag[]; fc: boolean; span: number }) {
  return (
    <>
      {orders.map((t) => (
        <tr key={`so-${t.order}`}>
          <td colSpan={5}>
            <b>Advance against order {t.number}</b> <span className="small">adjusted on its sales invoice</span>
          </td>
          <td className="num">
            <b>{money(fc ? t.amount : t.inr)}</b>
          </td>
          <td colSpan={span} />
        </tr>
      ))}
    </>
  );
}

const tagged = (orders: OrderTag[], fc: boolean) => orders.reduce((n, t) => n + Number(fc ? t.amount : t.inr), 0);

/** "Less advance …" rows under the invoices: earlier advances used, not money in now. */
function AdvanceRows({ advances, fc, span }: { advances: UsedAdvance[]; fc: boolean; span: number }) {
  return (
    <>
      {advances.map((a) => (
        <tr key={`adv-${a.advance}`}>
          <td colSpan={5}>
            Less advance <b>{a.number}</b> <span className="small">of {dmy(a.date)}, received earlier</span>
          </td>
          <td className="num">− {money(fc && a.fc_amount ? a.fc_amount : a.amount)}</td>
          <td colSpan={span} />
        </tr>
      ))}
    </>
  );
}

function ReceivedTable(props: { lines: Line[]; onAccount: string; currency?: string; advances?: UsedAdvance[]; orders?: OrderTag[] }) {
  const { lines, onAccount, currency = "INR", advances = [], orders = [] } = props;
  const sum = (k: keyof Line) => lines.reduce((n, l) => n + Number(l[k] || 0), 0);
  const used = advances.reduce((n, a) => n + Number(a.amount), 0);
  if (currency !== "INR") return <FcReceivedTable lines={lines} onAccount={onAccount} cur={currency} advances={advances} orders={orders} />;
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>Invoice No</th>
            <th>Invoice Date</th>
            <th className="num">Invoice Amount ₹</th>
            <th className="num">Credit Notes ₹</th>
            <th className="num">Received Earlier ₹</th>
            <th className="num">Received Now ₹</th>
            <th className="num">TDS Deducted ₹</th>
            <th className="num">Still Due ₹</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.key}>
              <td>
                {l.bill_no}
                {!l.invoice && <div className="small">Opening bill</div>}
              </td>
              <td className="nowrap">{dmy(l.bill_date)}</td>
              <td className="num">{money(l.amount)}</td>
              <td className="num">
                {amt(l.cn)}
                {l.cn_note && <div className="small">{l.cn_note}</div>}
              </td>
              <td className="num">
                {amt(l.received_earlier)}
                {l.received_note && <div className="small">{l.received_note}</div>}
              </td>
              <td className="num">
                <b>{money(l.received_now)}</b>
              </td>
              <td className="num">
                {amt(l.tds)}
                {l.tds_section && <div className="small">{l.tds_section}</div>}
              </td>
              <td className="num">{money(l.still_due)}</td>
            </tr>
          ))}
          {Number(onAccount) > 0 && (
            <tr>
              <td colSpan={5}>
                <b>On Account</b> <span className="small">an advance, set against invoices later</span>
              </td>
              <td className="num">
                <b>{money(onAccount)}</b>
              </td>
              <td colSpan={2} />
            </tr>
          )}
          <OrderRows orders={orders} fc={false} span={2} />
          <AdvanceRows advances={advances} fc={false} span={2} />
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={2}>
              {lines.length} {lines.length === 1 ? "invoice" : "invoices"}
            </td>
            <td className="num">{money(sum("amount"))}</td>
            <td className="num">{money(sum("cn"))}</td>
            <td className="num">{money(sum("received_earlier"))}</td>
            <td className="num">{money(sum("received_now") + Number(onAccount || 0) + tagged(orders, false) - used)}</td>
            <td className="num">{money(sum("tds"))}</td>
            <td className="num">{money(sum("still_due"))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

/** The same for a foreign currency receipt: every figure in the customer's currency, the banks' charges
 * where the TDS would be. */
function FcReceivedTable({ lines, onAccount, cur, advances, orders }: { lines: Line[]; onAccount: string; cur: string; advances: UsedAdvance[]; orders: OrderTag[] }) {
  const sum = (k: keyof Line) => lines.reduce((n, l) => n + Number(l[k] || 0), 0);
  const used = advances.reduce((n, a) => n + Number(a.fc_amount || 0), 0);
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>Invoice No</th>
            <th>Invoice Date</th>
            <th className="num">Invoice {cur}</th>
            <th className="num">Booked Rate</th>
            <th className="num">Received Earlier {cur}</th>
            <th className="num">Received Now {cur}</th>
            <th className="num">Bank Charges {cur}</th>
            <th className="num">Still Due {cur}</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.key}>
              <td>
                {l.bill_no}
                {!l.invoice && <div className="small">Opening bill</div>}
                {l.realisation?.shipping_bill_no && <div className="small">Shipping Bill {l.realisation.shipping_bill_no}</div>}
              </td>
              <td className="nowrap">{dmy(l.bill_date)}</td>
              <td className="num">
                {money(l.fc_amount ?? "0")}
                <div className="small">₹{money(l.amount)}</div>
              </td>
              <td className="num">{plainRate(l.rate)}</td>
              <td className="num">
                {amt(l.fc_received_earlier ?? "0")}
                {l.received_note && <div className="small">{l.received_note}</div>}
              </td>
              <td className="num">
                <b>{money(l.fc_received_now ?? "0")}</b>
              </td>
              <td className="num">
                {amt(l.fc_charges ?? "0")}
                {Number(l.fc_charges) > 0 && <div className="small">kept by foreign banks</div>}
              </td>
              <td className="num">{money(l.fc_still_due ?? "0")}</td>
            </tr>
          ))}
          {Number(onAccount) > 0 && (
            <tr>
              <td colSpan={5}>
                <b>On Account</b> <span className="small">an advance in {cur}, set against invoices later</span>
              </td>
              <td className="num">
                <b>{money(onAccount)}</b>
              </td>
              <td colSpan={2} />
            </tr>
          )}
          <OrderRows orders={orders} fc span={2} />
          <AdvanceRows advances={advances} fc span={2} />
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={2}>
              {lines.length} {lines.length === 1 ? "invoice" : "invoices"}
            </td>
            <td className="num">{money(sum("fc_amount"))}</td>
            <td />
            <td className="num">{money(sum("fc_received_earlier"))}</td>
            <td className="num">{money(sum("fc_received_now") + Number(onAccount || 0) + tagged(orders, true) - used)}</td>
            <td className="num">{money(sum("fc_charges"))}</td>
            <td className="num">{money(sum("fc_still_due"))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

/** "Export Realisation": each export invoice's shipping bill, FOB declared, what has come in so far and
 * the date by which it must (9 months from the shipping bill). Kept for licence tracking. */
function RealisationPanel({ lines, cur }: { lines: Line[]; cur: string }) {
  const rows = lines.filter((l) => l.realisation);
  if (!rows.length) return null;
  return (
    <SidePanel title="Export Realisation">
      {rows.map((l) => {
        const x = l.realisation as Realisation;
        return (
          <SideRows
            key={l.key}
            rows={[
              ["Invoice", l.bill_no],
              ["Shipping Bill", x.shipping_bill_no ? `${x.shipping_bill_no}${x.shipping_bill_date ? ` · ${dmy(x.shipping_bill_date)}` : ""}` : "not typed yet"],
              ["FOB Declared", x.fob ? `${cur} ${money(x.fob)}` : ""],
              ["Realised", `${cur} ${money(x.realised)} of ${money(x.invoice_value)}${x.full ? " ✓ full" : ""}`],
              ["Due By (9 months)", dmy(x.due_by)],
            ]}
          />
        );
      })}
    </SidePanel>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form, canSubmit }: { companyId: number; form: string; canSubmit: boolean }) {
  const [r, setR] = useState<Receipt | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Receipt>(`v1/receipts/${Number(form)}/`).then(setR, setError);
  }, [form]);
  const title = form === "new" ? "New Receipt" : "Edit Receipt";
  if (error || (form !== "new" && !r) || (r && r.status !== "draft"))
    return (
      <section className="page">
        <PageHeader title={title} crumbs={[{ label: "Entry › Accounts › Receipt", href: base(companyId) }]} />
        <ErrorNote error={error || (r && r.status !== "draft" ? "A submitted receipt cannot be changed. Cancel it instead." : "")} />
      </section>
    );
  return <ReceiptForm key={r?.id ?? "new"} companyId={companyId} title={title} r={r} canSubmit={canSubmit} />;
}

function ReceiptForm(props: { companyId: number; title: string; r: Receipt | null; canSubmit: boolean }) {
  const { companyId, r } = props;
  const visits = useReturns();
  const [setup, setSetup] = useState<Setup | null>(null);
  useEffect(() => {
    api<Setup>(`v1/companies/${companyId}/receipts/setup/`).then(setSetup, () => setSetup(null));
  }, [companyId, visits]);
  const [customer, setCustomer] = useState(String(r?.customer ?? hashParam("customer") ?? ""));
  const { items: customers, onType: findCustomers } = useItemSearch<Customer>(`v1/companies/${companyId}/receipts/setup/`, [customer], visits, (a) => (a as Setup).customers);
  const [receivedIn, setReceivedIn] = useState(String(r?.received_in ?? ""));
  const [date, setDate] = useState(r?.receipt_date ?? today());
  const [mode, setMode] = useState(r?.mode ?? "neft");
  const [reference, setReference] = useState(r?.reference ?? "");
  const [chequeDate, setChequeDate] = useState(r?.cheque_date ?? "");
  const [drawnOn, setDrawnOn] = useState(r?.drawn_on ?? "");
  const [narration, setNarration] = useState(r?.narration ?? "");
  const rFc = !!r && r.currency !== "INR";
  const [onAccount, setOnAccount] = useState(() => {
    const v = r?.untagged ?? (rFc ? r?.fc_on_account : r?.on_account);
    return Number(v ?? 0) ? String(v) : "";
  });
  // Advance against sales orders, by order id; "?order=<id>" from the order's "Create ▾ › Advance Receipt".
  const [orderAdv, setOrderAdv] = useState<Record<string, string>>(() => Object.fromEntries((r?.orders ?? []).map((t) => [String(t.order), t.amount])));
  const [fromOrder, setFromOrder] = useState(() => (r ? "" : (hashParam("order") ?? "")));
  // A foreign currency customer: the bank's rate, Purpose Code and FIRC / e-BRC No.
  const [rate, setRate] = useState(rFc ? plainRate(r?.exchange_rate) : "");
  const [purpose, setPurpose] = useState(r?.purpose_code ?? "");
  const [firc, setFirc] = useState(r?.firc_no ?? "");
  // The ticked invoices, by key ("si-12", "ob-3"), with what came in and the TDS (or the banks' charges).
  const [picks, setPicks] = useState<Record<string, Pick>>(() =>
    Object.fromEntries(
      (r?.lines ?? []).map((l) => [
        l.key,
        l.rate
          ? { amount: l.fc_received_now ?? "", tds: "", section: "", charges: Number(l.fc_charges) ? (l.fc_charges ?? "") : "" }
          : { amount: l.received_now, tds: Number(l.tds) ? l.tds : "", section: l.tds_section },
      ]),
    ),
  );
  // Earlier advances used on the ticked invoices; "?setoff=<receipt>" from Accounts Receivable ticks one.
  const [use, setUse] = useState<Record<string, string>>(() => Object.fromEntries((r?.advances ?? []).map((a) => [String(a.advance), a.fc_amount ?? a.amount])));
  const [setOff, setSetOff] = useState(() => (r ? "" : (hashParam("setoff") ?? "")));
  const [bills, setBills] = useState<Bills | null>(null);
  const [draftId, setDraftId] = useState<number | null>(r?.id ?? null);
  const [saved, setSaved] = useState(0);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  const chosen = customers.find((c) => String(c.id) === customer) ?? null;
  const into = setup?.received_in?.find((x) => String(x.id) === receivedIn) ?? null;
  const sections = setup?.sections ?? [];
  const cash = mode === "cash";
  // The customer's currency: a foreign one is received through the bank, in it.
  const cur = chosen?.currency ?? bills?.currency ?? r?.currency ?? "INR";
  const fc = cur !== "INR";
  // A foreign currency customer picked: the money comes by wire (SWIFT); never in cash or by UPI.
  const [wasFc, setWasFc] = useState(fc);
  useEffect(() => {
    if (fc && (mode === "cash" || mode === "upi" || (!wasFc && mode === "neft"))) setMode("swift");
    if (fc !== wasFc) setWasFc(fc);
  }, [fc, mode, wasFc]);
  // A Bank ledger to start with; a Cash mode picks the Cash ledger, and back.
  useEffect(() => {
    const list = setup?.received_in ?? [];
    if (!list.length) return;
    const now = list.find((x) => String(x.id) === receivedIn);
    if (now && now.cash === cash) return;
    const fit = list.find((x) => x.cash === cash);
    if (fit) setReceivedIn(String(fit.id));
  }, [setup, cash, receivedIn]);

  // The customer's open invoices, as on the date.
  useEffect(() => {
    if (!customer) return setBills(null);
    api<Bills>(`v1/companies/${companyId}/receipts/bills/?customer=${customer}&date=${date}${draftId ? `&receipt=${draftId}` : ""}`).then(setBills, setError);
  }, [companyId, customer, date, draftId, visits]);
  // From Accounts Receivable's "Set Off": the advance ticked, the oldest invoices up to what is left of it.
  useEffect(() => {
    if (!setOff || !bills) return;
    const a = bills.advances?.find((x) => String(x.advance) === setOff);
    setSetOff("");
    if (!a) return;
    let left = Number(a.left);
    const next: Record<string, Pick> = {};
    for (const b of bills.bills) {
      if (left <= 0) break;
      const owed = Number(fc ? (b.fc_balance ?? 0) : b.balance);
      if (owed <= 0 || (fc && (b.currency !== cur || !b.rate))) continue;
      const take = Math.min(left, owed);
      next[b.key] = { amount: take.toFixed(2), tds: "", section: "", charges: "" };
      left -= take;
    }
    setPicks(next);
    setUse({ [setOff]: r2(Number(a.left) - left).toFixed(2) });
  }, [bills, setOff, fc, cur]);
  // From a sales order: that order with the advance it asks for (else blank to type).
  useEffect(() => {
    if (!fromOrder || !bills) return;
    const o = bills.orders?.find((x) => String(x.order) === fromOrder);
    setFromOrder("");
    if (o) setOrderAdv({ [fromOrder]: o.advance_due ? Math.max(0, Number(o.advance_due) - Number(o.advance_earlier)).toFixed(2) : "" });
  }, [bills, fromOrder]);
  const pickCustomer = (v: string) => {
    if (v === customer) return;
    setCustomer(v);
    setPicks({});
    setUse({});
    setOrderAdv({});
  };
  const tick = (b: OpenBill, on: boolean) =>
    setPicks((prev) => {
      const next = { ...prev };
      if (on) next[b.key] = fc ? { amount: b.fc_balance ?? "", tds: "", section: "", charges: "" } : { amount: b.balance, tds: "", section: "" };
      else delete next[b.key];
      return next;
    });
  const change = (key: string, part: Partial<Pick>) => setPicks((prev) => ({ ...prev, [key]: { ...prev[key], ...part } }));
  /** What the section's rate on the invoice's taxable value comes to: a suggestion only. */
  const suggest = (b: OpenBill, section: string) => {
    const s = sections.find((x) => x.value === section);
    return s && b.taxable ? r2((Number(b.taxable) * Number(s.rate)) / 100) : null;
  };
  // A section picked: the TDS fills with its suggestion and what came in is the rest, if not typed yet.
  const pickSection = (b: OpenBill, section: string) => {
    const p = picks[b.key];
    const tds = p.tds || (section ? String(suggest(b, section) ?? "") : "");
    const amount = !p.tds && Number(p.amount) === Number(b.balance) && tds ? r2(Number(b.balance) - Number(tds)).toFixed(2) : p.amount;
    change(b.key, { section, tds, amount });
  };
  // TDS typed: while "Received Now" is still the rest of the balance, it follows (balance less TDS).
  const typeTds = (b: OpenBill, tds: string) => {
    const p = picks[b.key];
    const rest = r2(Number(b.balance) - num(p.tds));
    change(b.key, { tds, amount: Number(p.amount) === rest ? r2(Number(b.balance) - num(tds)).toFixed(2) : p.amount });
  };
  const received = useMemo(() => Object.values(picks).reduce((n, p) => n + num(p.amount), 0), [picks]);
  const tdsTotal = useMemo(() => (fc ? 0 : Object.values(picks).reduce((n, p) => n + num(p.tds), 0)), [picks, fc]);
  const chargesTotal = useMemo(() => (fc ? Object.values(picks).reduce((n, p) => n + num(p.charges), 0) : 0), [picks, fc]);
  const usedTotal = useMemo(() => Object.values(use).reduce((n, v) => n + num(v), 0), [use]);
  // The used advances in rupees at their own rates (a foreign currency advance).
  const usedInr = useMemo(
    () =>
      Object.entries(use).reduce((n, [k, v]) => {
        const a = bills?.advances?.find((x) => String(x.advance) === k);
        return n + (a?.rate ? r2(num(v) * Number(a.rate)) : num(v));
      }, 0),
    [use, bills],
  );
  const ordersTotal = useMemo(() => Object.values(orderAdv).reduce((n, v) => n + num(v), 0), [orderAdv]);
  // What comes in now: the invoices, On Account and advances against orders, less the advances used.
  // 0 with an advance = a set-off only.
  const total = r2(received + num(onAccount) + ordersTotal - usedTotal);
  const setOffOnly = total === 0 && usedTotal > 0 && !chargesTotal;
  const useAdvance = (a: OpenAdvance, on: boolean) =>
    setUse((prev) => {
      const next = { ...prev };
      if (on) next[String(a.advance)] = Math.min(Number(a.left), Math.max(0, r2(received - usedTotal))).toFixed(2);
      else delete next[String(a.advance)];
      return next;
    });
  const overCash = cash && setup?.cash_limit && total >= Number(setup.cash_limit);

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const order = (bills?.bills ?? []).map((b) => b.key).filter((k) => picks[k]);
    // Ticked invoices no longer in the list (settled elsewhere) are sent too, so Save says so.
    for (const k of Object.keys(picks)) if (!order.includes(k)) order.push(k);
    const lines = order.map((k) =>
      fc ? { key: k, amount: picks[k].amount || "0", charges: picks[k].charges || "0" } : { key: k, amount: picks[k].amount || "0", tds: picks[k].tds || "0", tds_section: picks[k].section },
    );
    const body = {
      customer: Number(customer),
      received_in: Number(receivedIn),
      receipt_date: date || null,
      mode,
      reference: cash ? "" : reference,
      cheque_date: mode === "cheque" && chequeDate ? chequeDate : null,
      drawn_on: mode === "cheque" ? drawnOn : "",
      narration,
      on_account: onAccount || "0",
      orders: Object.entries(orderAdv)
        .filter(([, v]) => Number(v) > 0)
        .map(([k, v]) => ({ order: Number(k), amount: v })),
      lines,
      advances: Object.entries(use).map(([k, v]) => ({ advance: Number(k), amount: v || "0" })),
      ...(fc ? { exchange_rate: rate || null, purpose_code: purpose, firc_no: firc } : {}),
      submit,
    };
    try {
      const done = draftId ? await api<Receipt>(`v1/receipts/${draftId}/`, body, "PATCH") : await api<Receipt>(`v1/companies/${companyId}/receipts/`, body);
      announceSaved("receipt_saved", { id: done.id, name: done.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSaved((n) => n + 1);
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
  const ready = !!customer && !!receivedIn && (total + tdsTotal + chargesTotal > 0 || setOffOnly);
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !r ? "Edit Receipt" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Money received from one customer, set against its open invoices."}
        crumbs={[{ label: "Entry › Accounts › Receipt", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="receipt-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy || !ready}>
              Save
            </button>
            {props.canSubmit && (
              <button type="button" disabled={busy || !ready} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="receipt-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{chosen?.name || "New Receipt"}</p>
            <p className="item-sub">
              <b>{r?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Receipt" open required>
            <Fields>
              <Field name="Customer" required span={2}>
                <Combobox
                  required
                  value={customer}
                  onChange={pickCustomer}
                  onType={findCustomers}
                  options={[
                    ...customers.filter((c) => c.is_active || String(c.id) === customer),
                    ...(r && !customers.some((c) => c.id === r.customer) ? [{ id: r.customer, name: r.customer_name, customer_number: r.customer_number }] : []),
                  ].map((c) => ({ value: String(c.id), label: c.customer_number ? `${c.name} · ${c.customer_number}` : c.name }))}
                />
              </Field>
              <Field name="Date" required hint={"The day the money reached the bank or the cash came in."}>
                <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field name="Mode" required>
                <Combobox required value={mode} onChange={setMode} options={(setup?.modes ?? [{ value: "neft", label: "NEFT" }]).filter((m) => !fc || (m.value !== "cash" && m.value !== "upi"))} />
              </Field>
              <Field name="Received In" required note={<span className="small">{into ? `Balance ₹${money(into.balance)} today` : cash ? "Cash ledgers" : "Bank ledgers"}</span>}>
                <Combobox
                  required
                  value={receivedIn}
                  onChange={setReceivedIn}
                  options={(setup?.received_in ?? []).filter((x) => x.cash === cash).map((x) => ({ value: String(x.id), label: x.name }))}
                />
              </Field>
              {!cash && (
                <Field name={fc ? "Bank Ref" : mode === "cheque" ? "Cheque No" : "UTR"} required hint={setOffOnly ? "Not needed for an Advance Set-Off." : fc ? "The SWIFT / inward reference on the bank's advice; needed to Submit." : "From the bank statement; needed to Submit."}>
                  <input value={reference} maxLength={40} onChange={(e) => setReference(e.target.value)} />
                </Field>
              )}
              {fc && (
                <Field name="Bank Rate" required hint={`₹ per ${cur}, from the bank's credit advice. ${setOffOnly ? "Not needed for an Advance Set-Off." : "Needed to Submit."}`}>
                  <input className="num" inputMode="decimal" value={rate} placeholder="e.g. 85.20" onChange={(e) => setRate(e.target.value)} />
                </Field>
              )}
              {fc && (
                <Field name="Purpose" hint={"Purpose code: P0102 for export invoices, P0103 for an advance before shipment."}>
                  <Combobox value={purpose} onChange={setPurpose} empty="By the invoices ticked" options={setup?.purposes ?? []} />
                </Field>
              )}
              {fc && (
                <Field name="FIRC No" hint={"FIRC or e-BRC number. Can be typed after Submit too."}>
                  <input value={firc} maxLength={40} onChange={(e) => setFirc(e.target.value)} />
                </Field>
              )}
              {mode === "cheque" && (
                <Field name="Cheque Date">
                  <input type="date" value={chequeDate ?? ""} onChange={(e) => setChequeDate(e.target.value)} />
                </Field>
              )}
              {mode === "cheque" && (
                <Field name="Drawn On">
                  <input value={drawnOn} maxLength={80} placeholder="the customer's bank" onChange={(e) => setDrawnOn(e.target.value)} />
                </Field>
              )}
              <Field name="Narration" span={3} top>
                <textarea rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
              </Field>
            </Fields>
            {cash && setup?.cash_limit && (
              <p className={overCash ? "use-note" : "small"}>
                Cash of ₹{money(setup.cash_limit)} or more from one customer in a day is not allowed (Income-tax Act s.269ST); Submit refuses it.
              </p>
            )}
          </Fold>
          {bills && ((bills.advances ?? []).length > 0 || Object.keys(use).length > 0) && (
            <Fold title="Advances To Use" open summary={usedTotal ? `${fc ? cur + " " : "₹"}${money(String(r2(usedTotal)))} used` : `${(bills.advances ?? []).length} open`}>
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th className="no-print">Use</th>
                      <th>Advance</th>
                      <th>Date</th>
                      <th className="num">Received {fc ? cur : "₹"}</th>
                      <th className="num">Used Earlier {fc ? cur : "₹"}</th>
                      <th className="num">Left {fc ? cur : "₹"}</th>
                      {fc && <th className="num">Advance Rate</th>}
                      <th className="num">Use Now {fc ? cur : "₹"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(bills.advances ?? []).map((a) => {
                      const on = use[String(a.advance)] !== undefined;
                      return (
                        <tr key={a.advance} className={on ? "selected" : undefined}>
                          <td className="no-print">
                            <input type="checkbox" aria-label={`Use advance ${a.number}`} checked={on} onChange={(e) => useAdvance(a, e.target.checked)} />
                          </td>
                          <td>
                            <a href={`${base(companyId)}?view=${a.advance}`} target="_blank" rel="noreferrer">
                              {a.number}
                            </a>
                            <div className="small">
                              {["On Account", a.reference && `${fc ? "Ref" : "UTR"} ${a.reference}`, a.purpose_code && `Purpose ${a.purpose_code}`].filter(Boolean).join(" · ")}
                              {a.in_draft.length > 0 ? ` · in draft receipt of ${a.in_draft.map((d) => d.date).join(", ")}` : ""}
                            </div>
                          </td>
                          <td className="nowrap">{dmy(a.date)}</td>
                          <td className="num">{money(a.received)}</td>
                          <td className="num">
                            {amt(a.used_earlier)}
                            {a.used_on && <div className="small">on {a.used_on}</div>}
                          </td>
                          <td className="num">{money(a.left)}</td>
                          {fc && <td className="num">{plainRate(a.rate)}</td>}
                          <td className="num">
                            {on && (
                              <input
                                className="num"
                                inputMode="decimal"
                                aria-label={`Use now of ${a.number}`}
                                value={use[String(a.advance)]}
                                onChange={(e) => setUse((prev) => ({ ...prev, [String(a.advance)]: e.target.value }))}
                              />
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {setOffOnly && <p className="use-note">Advance Set-Off: the advance covers the invoices ticked, so no money comes in now and no UTR is needed.</p>}
              <p className="small">
                Money received earlier "On Account" from this customer. Ticking one takes what is left of it, up to the invoices ticked; it can be lowered. Using an advance posts
                nothing more{fc ? " in its own rupees (the difference from the invoices' booked rates goes to Exchange Gain or Loss)" : ""}: it was credited to the customer when it
                came in, so the bank gets only the invoices less the advances used. Cancelling this receipt frees the advance again.
              </p>
            </Fold>
          )}
          <Fold
            title="Invoices Received"
            open
            summary={fc ? `${cur} ${money(String(total))}${chargesTotal ? ` + charges ${money(String(r2(chargesTotal)))}` : ""}` : `₹${money(String(total))}${tdsTotal ? ` + TDS ₹${money(String(r2(tdsTotal)))}` : ""}`}
          >
            {!customer && <p className="small">Pick the customer: its open invoices list here.</p>}
            {bills && fc && (
              <FcBillsTable
                companyId={companyId}
                cur={cur}
                bills={bills.bills}
                picks={picks}
                tick={tick}
                change={change}
                onAccount={onAccount}
                setOnAccount={setOnAccount}
                tagged={ordersTotal}
                rate={num(rate)}
                received={received}
                usedFc={usedTotal}
                usedInr={usedInr}
                charges={chargesTotal}
              />
            )}
            {bills && !fc && (
              <div className="table-scroll">
                <table className="grid po-lines pay-bills">
                  <thead>
                    <tr>
                      <th className="no-print">Tick</th>
                      <th>Invoice No</th>
                      <th>Invoice Date</th>
                      <th>Due Date</th>
                      <th className="num">Invoice Amount ₹</th>
                      <th className="num">Credit Notes ₹</th>
                      <th className="num">Received Earlier ₹</th>
                      <th className="num">Balance ₹</th>
                      <th className="num">Received Now ₹</th>
                      <th>TDS Deducted ₹</th>
                      <th className="num">Left ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bills.bills.length === 0 && (
                      <tr>
                        <td colSpan={11} className="small">
                          No open invoices on this date. A receipt can still go On Account.
                        </td>
                      </tr>
                    )}
                    {bills.bills.map((b) => {
                      const p = picks[b.key];
                      const left = p ? r2(Number(b.balance) - num(p.amount) - num(p.tds)) : Number(b.balance);
                      const hint = p?.section ? suggest(b, p.section) : null;
                      return (
                        <tr key={b.key} className={p ? "selected" : undefined}>
                          <td className="no-print">
                            <input type="checkbox" aria-label={`Received against ${b.bill_no}`} checked={!!p} onChange={(e) => tick(b, e.target.checked)} />
                          </td>
                          <td>
                            {b.invoice ? (
                              <a href={`#/companies/${companyId}/sales-invoices?view=${b.invoice}`} target="_blank" rel="noreferrer">
                                {b.bill_no}
                              </a>
                            ) : (
                              b.bill_no
                            )}
                            {!b.invoice && <div className="small">Opening bill</div>}
                            {b.in_draft.length > 0 && <div className="small">in draft receipt of {b.in_draft.map((d) => d.date).join(", ")}</div>}
                          </td>
                          <td className="nowrap">{dmy(b.bill_date)}</td>
                          <td className="nowrap">
                            {dmy(b.due_date)}
                            <div>{b.late > 0 ? <span className="pill bad">{b.late} days</span> : <span className="pill on">Not Due</span>}</div>
                          </td>
                          <td className="num">
                            {money(b.amount)}
                            {b.taxable && <div className="small">taxable {money(b.taxable)}</div>}
                          </td>
                          <td className="num">
                            {amt(b.cn)}
                            {b.cn_note && <div className="small">{b.cn_note}</div>}
                          </td>
                          <td className="num">
                            {amt(b.received)}
                            {b.received_note && <div className="small">{b.received_note}</div>}
                          </td>
                          <td className="num">{money(b.balance)}</td>
                          <td className="num">
                            {p && (
                              <input className="num" inputMode="decimal" aria-label={`Received now on ${b.bill_no}`} value={p.amount} onChange={(e) => change(b.key, { amount: e.target.value })} />
                            )}
                          </td>
                          <td className="tds-cell">
                            {p && (
                              <>
                                <Combobox value={p.section} onChange={(v) => pickSection(b, v)} empty="No TDS" ariaLabel={`TDS section on ${b.bill_no}`} options={sections.map((s) => ({ value: s.value, label: s.label }))} />
                                {p.section && (
                                  <input className="num" inputMode="decimal" aria-label={`TDS on ${b.bill_no}`} value={p.tds} placeholder="0.00" onChange={(e) => typeTds(b, e.target.value)} />
                                )}
                                {hint !== null && <div className="small">{`${sections.find((s) => s.value === p.section)?.rate}% of taxable = ${money(hint.toFixed(2))}`}</div>}
                              </>
                            )}
                          </td>
                          <td className="num">
                            {money(left.toFixed(2))}
                            {p && left > 0 && <div className="small">part</div>}
                            {left < 0 && <div className="small">more than the balance</div>}
                          </td>
                        </tr>
                      );
                    })}
                    <tr>
                      <td />
                      <td colSpan={7}>
                        <b>On Account</b> <span className="small">received over the ticked invoices, kept as an advance from this customer</span>
                      </td>
                      <td className="num">
                        <input className="num" inputMode="decimal" aria-label="On Account" value={onAccount} placeholder="0.00" onChange={(e) => setOnAccount(e.target.value)} />
                      </td>
                      <td colSpan={2} />
                    </tr>
                  </tbody>
                  <tfoot>
                    <tr>
                      <td />
                      <td colSpan={6}>
                        {Object.keys(picks).length} {Object.keys(picks).length === 1 ? "invoice" : "invoices"} ticked
                      </td>
                      <td className="num">Totals</td>
                      <td className="num">
                        <b>{money(String(total))}</b>
                        <div className="small">{setOffOnly ? "Advance Set-Off" : cash ? "in cash" : "into the bank"}</div>
                        {usedTotal > 0 && <div className="small">after advance {money(String(r2(usedTotal)))}</div>}
                      </td>
                      <td className="num">
                        <b>{money(String(r2(tdsTotal)))}</b>
                        <div className="small">TDS Receivable</div>
                      </td>
                      <td className="num">
                        <b>{money(String(r2(received + tdsTotal)))}</b>
                        <div className="small">settled</div>
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
            {!fc && <p className="small">
              Balance is the invoice less credit notes and earlier receipts (with their TDS), as on Accounts Receivable; the grey line names what made each figure. Received Now
              and TDS Deducted together cannot be more than the Balance: what is not received stays on the invoice in "Left". Pick the section the customer deducted under; the
              grey line suggests the TDS from its rate on the taxable value, but type the customer's own figure. An invoice in another draft receipt says so; "Submit" checks every
              balance again, so an invoice is never settled twice.
            </p>}
          </Fold>
          {bills && ((bills.orders ?? []).length > 0 || ordersTotal > 0) && (
            <Fold title="Advance Against Orders" open summary={ordersTotal ? `${fc ? cur : "₹"} ${money(String(r2(ordersTotal)))}` : `${(bills.orders ?? []).length} open`}>
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>Date</th>
                      <th className="num">Order Value</th>
                      <th className="num">Invoiced</th>
                      <th className="num">Advance Earlier</th>
                      <th className="num">Advance Now {fc ? cur : "₹"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(bills.orders ?? []).map((o) => (
                      <tr key={o.order} className={num(orderAdv[String(o.order)]) > 0 ? "selected" : undefined}>
                        <td>
                          <a href={`#/companies/${companyId}/sales-orders?view=${o.order}`} target="_blank" rel="noreferrer">
                            {o.number}
                          </a>
                          {o.customer_po_no && <div className="small">Your PO {o.customer_po_no}</div>}
                          {o.term && <div className="small">Credit Term "{o.term}"</div>}
                        </td>
                        <td className="nowrap">{dmy(o.date)}</td>
                        <td className="num">
                          {o.currency !== "INR" && `${o.currency} `}
                          {money(o.total)}
                        </td>
                        <td className="num">{amt(o.billed)}</td>
                        <td className="num">{amt(o.advance_earlier)}</td>
                        <td className="num">
                          <input
                            className="num"
                            inputMode="decimal"
                            aria-label={`Advance now against ${o.number}`}
                            value={orderAdv[String(o.order)] ?? ""}
                            placeholder="0.00"
                            onChange={(e) => setOrderAdv((prev) => ({ ...prev, [String(o.order)]: e.target.value }))}
                          />
                          {o.advance_due && <div className="small">{`${o.advance_percent}% with the order: ${money(o.advance_due)}`}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="small">
                The customer's submitted orders not cancelled or closed. An amount typed against an order is an advance for that order: it is kept for it, and the sales invoice of
                its goods adjusts it on Submit. It posts like any advance (Dr bank, Cr customer). "On Account" under the invoices is an advance for no particular order.
              </p>
            </Fold>
          )}
          {draftId && <LedgerPosting url={`v1/receipts/${draftId}/ledger-posting/`} stamp={saved} />}
        </div>
        <DocSide type="receipt" id={draftId}>
          {bills && (
            <SidePanel title="Customer">
              <SideRows
                rows={[
                  ["Currency", fc ? cur : ""],
                  ["Total Due", fc ? `${cur} ${money(bills.fc_total_due ?? "0")} · ₹${money(bills.total_due)}` : `₹${money(bills.total_due)}`],
                  ["Overdue", `₹${money(bills.overdue)}`],
                  ["Advance On Account", fc ? `${cur} ${money(bills.fc_advance ?? "0")}` : `₹${money(bills.advance)}`],
                  ["Credit Limit", Number(bills.credit_limit) ? `₹${money(bills.credit_limit)}` : ""],
                  ["Credit Term", bills.credit_term],
                  ["Salesman", bills.salesman],
                  ["PAN", fc ? "" : bills.pan],
                ]}
              />
            </SidePanel>
          )}
          {fc && r?.lines && <RealisationPanel lines={r.lines} cur={cur} />}
        </DocSide>
      </form>
    </section>
  );
}

/** The open invoices of a foreign currency customer: all in its currency at each invoice's booked rate.
 * "Received" and "Bank Charges" (kept by foreign banks) together settle the invoice; below, what the bank
 * credits at its rate against the invoices at their booked rates: the exchange gain or loss. */
function FcBillsTable(props: {
  companyId: number;
  cur: string;
  bills: OpenBill[];
  picks: Record<string, Pick>;
  tick: (b: OpenBill, on: boolean) => void;
  change: (key: string, part: Partial<Pick>) => void;
  onAccount: string;
  setOnAccount: (v: string) => void;
  /** Advances against sales orders typed below, in the currency. */
  tagged: number;
  rate: number;
  received: number;
  charges: number;
  usedFc: number;
  usedInr: number;
}) {
  const { cur, bills, picks, rate } = props;
  const count = Object.keys(picks).length;
  // The invoices' rupees at their booked rates; all of what is left clears the rupees exactly.
  const booked = bills.reduce((n, b) => {
    const p = picks[b.key];
    if (!p) return n;
    const fcSettled = num(p.amount) + num(p.charges);
    return n + (r2(fcSettled) === num(b.fc_balance ?? "0") ? Number(b.balance) : r2(fcSettled * Number(b.rate || 0)));
  }, 0);
  const intoBank = r2(props.received + num(props.onAccount) + props.tagged - props.usedFc);
  const inBank = r2(intoBank * rate);
  const charged = r2(props.charges * rate);
  const advance = r2((num(props.onAccount) + props.tagged) * rate);
  const diff = r2(inBank + charged - booked - advance + props.usedInr); // + a gain
  return (
    <>
      <div className="table-scroll">
        <table className="grid po-lines pay-bills">
          <thead>
            <tr>
              <th className="no-print">Tick</th>
              <th>Invoice No</th>
              <th>Invoice Date</th>
              <th>Due Date</th>
              <th className="num">Invoice {cur}</th>
              <th className="num">Booked Rate</th>
              <th className="num">Balance {cur}</th>
              <th className="num">Received {cur}</th>
              <th className="num">Bank Charges {cur}</th>
              <th className="num">Left {cur}</th>
            </tr>
          </thead>
          <tbody>
            {bills.length === 0 && (
              <tr>
                <td colSpan={10} className="small">
                  No open invoices on this date. A receipt can still go On Account (an advance before shipment).
                </td>
              </tr>
            )}
            {bills.map((b) => {
              const p = picks[b.key];
              const ok = b.currency === cur && !!b.rate;
              const left = p ? r2(num(b.fc_balance ?? "0") - num(p.amount) - num(p.charges)) : num(b.fc_balance ?? "0");
              return (
                <tr key={b.key} className={p ? "selected" : undefined}>
                  <td className="no-print">
                    <input type="checkbox" disabled={!ok && !p} aria-label={`Received against ${b.bill_no}`} checked={!!p} onChange={(e) => props.tick(b, e.target.checked)} />
                  </td>
                  <td>
                    {b.invoice ? (
                      <a href={`#/companies/${props.companyId}/sales-invoices?view=${b.invoice}`} target="_blank" rel="noreferrer">
                        {b.bill_no}
                      </a>
                    ) : (
                      b.bill_no
                    )}
                    {!b.invoice && <div className="small">Opening bill</div>}
                    {!ok && <div className="small">not booked in {cur} at a rate</div>}
                    {b.in_draft.length > 0 && <div className="small">in draft receipt of {b.in_draft.map((d) => d.date).join(", ")}</div>}
                  </td>
                  <td className="nowrap">{dmy(b.bill_date)}</td>
                  <td className="nowrap">
                    {dmy(b.due_date)}
                    <div>{b.late > 0 ? <span className="pill bad">{b.late} days</span> : <span className="pill on">Not Due</span>}</div>
                  </td>
                  <td className="num">
                    {b.fc_amount ? money(b.fc_amount) : ""}
                    <div className="small">₹{money(b.amount)}</div>
                  </td>
                  <td className="num">{plainRate(b.rate)}</td>
                  <td className="num">
                    {b.fc_balance ? money(b.fc_balance) : ""}
                    {Number(b.fc_cn) > 0 && <div className="small">less credit notes {money(b.fc_cn ?? "0")}</div>}
                    {Number(b.fc_received) > 0 && <div className="small">less received {money(b.fc_received ?? "0")}</div>}
                  </td>
                  <td className="num">
                    {p && <input className="num" inputMode="decimal" aria-label={`Received on ${b.bill_no}`} value={p.amount} onChange={(e) => props.change(b.key, { amount: e.target.value })} />}
                  </td>
                  <td className="num">
                    {p && (
                      <>
                        <input
                          className="num"
                          inputMode="decimal"
                          aria-label={`Bank charges on ${b.bill_no}`}
                          value={p.charges ?? ""}
                          placeholder="0.00"
                          onChange={(e) => {
                            // While "Received" is still the rest of the balance, it follows (balance less charges).
                            const rest = r2(num(b.fc_balance ?? "0") - num(p.charges));
                            const amount = num(p.amount) === rest ? r2(num(b.fc_balance ?? "0") - num(e.target.value)).toFixed(2) : p.amount;
                            props.change(b.key, { charges: e.target.value, amount });
                          }}
                        />
                        {num(p.charges) > 0 && <div className="small">kept by foreign banks</div>}
                      </>
                    )}
                  </td>
                  <td className="num">
                    {money(left.toFixed(2))}
                    {p && left > 0 && <div className="small">part</div>}
                    {left < 0 && <div className="small">more than the balance</div>}
                  </td>
                </tr>
              );
            })}
            <tr>
              <td />
              <td colSpan={6}>
                <b>On Account</b> <span className="small">received over the ticked invoices, kept as a {cur} advance (Purpose Code P0103)</span>
              </td>
              <td className="num">
                <input className="num" inputMode="decimal" aria-label="On Account" value={props.onAccount} placeholder="0.00" onChange={(e) => props.setOnAccount(e.target.value)} />
              </td>
              <td colSpan={2} />
            </tr>
          </tbody>
          <tfoot>
            <tr>
              <td />
              <td colSpan={5}>
                {count} {count === 1 ? "invoice" : "invoices"} ticked
              </td>
              <td className="num">Totals in {cur}</td>
              <td className="num">
                <b>{money(String(intoBank))}</b>
                <div className="small">into the bank</div>
                {props.usedFc > 0 && <div className="small">after advance {money(String(r2(props.usedFc)))}</div>}
              </td>
              <td className="num">
                <b>{money(String(r2(props.charges)))}</b>
              </td>
              <td className="num">
                <b>{money(String(r2(props.received + props.charges)))}</b>
                <div className="small">settled</div>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      {rate > 0 || (props.usedFc > 0 && intoBank === 0 && !props.charges) ? (
        <dl className="kv">
          {(
            [
              ["Into the Bank", `${money(String(intoBank))} × ${rate} = ₹${money(String(inBank))}`],
              ["Advances Used", props.usedInr ? `₹${money(String(r2(props.usedInr)))} at their own rates` : ""],
              ["Bank Charges", props.charges ? `${money(String(r2(props.charges)))} × ${rate} = ₹${money(String(charged))}` : ""],
              ["Invoices at Booked Rates", booked ? `₹${money(String(r2(booked)))}` : ""],
              ["On Account", advance ? `₹${money(String(advance))} at the bank rate` : ""],
              [diff >= 0 ? "Exchange Gain" : "Exchange Loss", diff ? `₹${money(String(Math.abs(diff)))}` : ""],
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
      ) : (
        <p className="small">Type the Bank Rate to see the rupees and the exchange gain or loss.</p>
      )}
      <p className="small">
        Every figure is in {cur}, each invoice at the rate it was booked. Type what came in, and in "Bank Charges" what the foreign banks kept on the way: together they
        settle the invoice. The bank credits rupees at its own rate; the difference from the booked rate posts to "Exchange Gain or Loss". No TDS for an overseas customer.
      </p>
    </>
  );
}

// The view ------------------------------------------------------------------------------------

function ReceiptView({ companyId, id, can, owner }: { companyId: number; id: number; can: (p: string) => boolean; owner: boolean }) {
  const [r, setR] = useState<Receipt | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [mailing, setMailing] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [files, setFiles] = useState(0);
  const [firc, setFirc] = useState<string | null>(null);
  const reload = useCallback(() => {
    api<Receipt>(`v1/receipts/${id}/`).then(setR, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("receipt_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Receipt>(`v1/receipts/${id}/cancel/`, { reason });
      setR(done);
      setCancelling(false);
      announceSaved("receipt_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!r)
    return (
      <section className="page">
        <PageHeader title="Receipt" crumbs={[{ label: "Entry › Accounts › Receipt", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = r.status === "draft";
  const fc = r.currency !== "INR";
  const saveFirc = async () => {
    setError("");
    try {
      setR(await api<Receipt>(`v1/receipts/${id}/firc/`, { firc_no: firc ?? "" }));
      setFirc(null);
    } catch (err) {
      setError(err);
    }
  };
  const mayCancel = draft ? can("create") : owner && r.status === "submitted";
  return (
    <section className="page">
      <PageHeader
        title={r.number ? `Receipt ${r.number}` : "Receipt (draft)"}
        sub={
          r.number && r.submitted_at
            ? `Submitted as ${r.number} on ${showDate(r.submitted_at)} at ${new Date(r.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Accounts › Receipt", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {r.status === "submitted" && can("create") && !mailing && (
              <button type="button" className="link" onClick={() => setMailing(true)}>
                Email Customer
              </button>
            )}
            {mayCancel && r.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel receipt
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(id)} />
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${r.id}`)}>
                {can("submit") ? "Open to Submit" : "Open"}
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{r.customer_name}</p>
            <p className="item-sub">
              <b>{r.number || "Number given on Submit"}</b>
              <span className={pillClass(r.status)}>{r.status_label}</span>
              <span className="tag">{r.set_off_only ? "Advance Set-Off" : r.mode_label}</span>
            </p>
          </div>
          {r.status === "cancelled" && <p className="use-note">Cancelled: {r.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this receipt cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Put against the wrong customer" />
              </label>
              <p className="small">{draft ? "The draft is set aside." : "The entries are reversed and the invoices are open again on Accounts Receivable."}</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the receipt
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel receipt
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          {sentTo && <p className="use-note">Receipt Advice mailed to {sentTo}.</p>}
          {mailing && (
            <StatementMail
              companyId={companyId}
              ledger={r.customer}
              query=""
              link={`v1/receipts/${r.id}/mail/`}
              title="Email Customer: Receipt Advice"
              pdf={`${API_ROOT}/v1/receipts/${r.id}/pdf/`}
              onClose={() => setMailing(false)}
              onSent={(to) => {
                setMailing(false);
                setSentTo(to.join(", "));
                reload();
              }}
            />
          )}
          <Fold title="Receipt" open>
            <dl className="kv">
              {(
                [
                  ["Date", showDate(r.receipt_date)],
                  ["Customer", r.customer_number ? `${r.customer_name} · ${r.customer_number}` : r.customer_name],
                  ["Received In", r.set_off_only ? "" : r.received_in_name],
                  ["Mode", r.set_off_only ? "" : r.mode_label],
                  [fc ? "Bank Reference" : r.mode === "cheque" ? "Cheque No" : "UTR", r.reference],
                  ["Cheque Date", showDate(r.cheque_date)],
                  ["Drawn On", r.drawn_on],
                  ["Amount", r.set_off_only ? "Advance Set-Off: no money received now" : fc ? `${r.currency} ${money(r.fc_total)} into the bank · ₹${money(r.total)}` : `₹${money(r.total)}`],
                  ["Advances Used", (r.advances ?? []).map((a) => `${a.number} ${a.fc_amount ? `${r.currency} ${money(a.fc_amount)}` : `₹${money(a.amount)}`}`).join(", ")],
                  ["Bank Rate", fc && r.exchange_rate ? `₹${plainRate(r.exchange_rate)} per ${r.currency}` : ""],
                  ["Bank Charges", fc && Number(r.fc_bank_charges) ? `${r.currency} ${money(r.fc_bank_charges)} · ₹${money(r.bank_charges)}` : ""],
                  [Number(r.exchange_difference) > 0 ? "Exchange Loss" : "Exchange Gain", fc && Number(r.exchange_difference) ? `₹${money(String(Math.abs(Number(r.exchange_difference))))}` : ""],
                  ["Purpose Code", r.purpose_code],
                  ["TDS Deducted", Number(r.tds_total) ? `₹${money(r.tds_total)}` : ""],
                  ["Settled", Number(r.tds_total) ? `₹${money(r.settled)}` : ""],
                  ["Narration", r.narration],
                ] as [string, string][]
              )
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
              {fc && (
                <div>
                  <dt>FIRC / e-BRC No</dt>
                  <dd>
                    {firc === null ? (
                      <>
                        {r.firc_no || <span className="small">not typed yet</span>}{" "}
                        {r.status !== "cancelled" && can("create") && (
                          <button type="button" className="link no-print" onClick={() => setFirc(r.firc_no)}>
                            {r.firc_no ? "Change" : "Set e-BRC No"}
                          </button>
                        )}
                      </>
                    ) : (
                      <span className="no-print">
                        <input autoFocus value={firc} maxLength={40} aria-label="FIRC / e-BRC No" onChange={(e) => setFirc(e.target.value)} />{" "}
                        <button type="button" onClick={saveFirc}>
                          Save
                        </button>{" "}
                        <button type="button" className="link" onClick={() => setFirc(null)}>
                          Cancel
                        </button>
                      </span>
                    )}
                  </dd>
                </div>
              )}
            </dl>
          </Fold>
          <Fold title="Invoices Received" open summary={fc ? `${r.currency} ${money(r.fc_total)}` : `₹${money(r.total)}`}>
            <ReceivedTable
              lines={r.lines ?? []}
              onAccount={r.untagged ?? (fc ? r.fc_on_account : r.on_account)}
              currency={r.currency}
              advances={r.advances}
              orders={r.orders ?? []}
            />
          </Fold>
          {((r.orders ?? []).length > 0 || (owner && r.status === "submitted" && Number(r.on_account) > 0)) && (
            <OrderTags companyId={companyId} r={r} owner={owner} onDone={setR} />
          )}
          <LedgerPosting url={`v1/receipts/${r.id}/ledger-posting/`} stamp={r.status} />
          <Connections companyId={companyId} kind="receipt" id={r.id} stamp={r.status} />
        </div>
        <DocSide type="receipt" id={r.id} onChange={() => setFiles((n) => n + 1)}>
          {fc && <RealisationPanel lines={r.lines ?? []} cur={r.currency} />}
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="receipt" id={r.id} stamp={JSON.stringify(r) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}

/** The orders the advance is against, with what invoices adjusted of each; the Owner's "Tag to Order"
 * changes them on a submitted receipt (it posts nothing), each at least what invoices adjusted. */
function OrderTags({ companyId, r, owner, onDone }: { companyId: number; r: Receipt; owner: boolean; onDone: (r: Receipt) => void }) {
  const [editing, setEditing] = useState<Record<string, string> | null>(null);
  const [orders, setOrders] = useState<OpenOrder[]>([]);
  const [error, setError] = useState<unknown>("");
  const cur = r.currency && r.currency !== "INR" ? r.currency : "₹";
  const tags = r.orders ?? [];
  const start = async () => {
    setError("");
    try {
      const b = await api<Bills>(`v1/companies/${companyId}/receipts/bills/?customer=${r.customer}&receipt=${r.id}`);
      setOrders(b.orders ?? []);
      setEditing(Object.fromEntries(tags.map((t) => [String(t.order), t.amount])));
    } catch (err) {
      setError(err);
    }
  };
  const save = async () => {
    setError("");
    try {
      const body = {
        orders: Object.entries(editing ?? {})
          .filter(([, v]) => Number(v) > 0)
          .map(([k, v]) => ({ order: Number(k), amount: v })),
      };
      const done = await api<Receipt>(`v1/receipts/${r.id}/orders/`, body);
      setEditing(null);
      onDone(done);
      announceSaved("receipt_saved", { id: r.id, name: done.number });
    } catch (err) {
      setError(err);
    }
  };
  // The orders to offer: open ones, and those already tagged (a closed one keeps its line).
  const rows: { order: number; number: string; date: string; total?: string }[] = [
    ...tags.map((t) => ({ order: t.order, number: t.number, date: t.date })),
    ...orders.filter((o) => !tags.some((t) => t.order === o.order)).map((o) => ({ order: o.order, number: o.number, date: o.date, total: o.total })),
  ];
  const soHref = (id: number) => `#/companies/${companyId}/sales-orders?view=${id}`;
  return (
    <Fold title="Advance Against Orders" open summary={tags.length ? `${tags.length} ${tags.length === 1 ? "order" : "orders"}` : "none"}>
      <ErrorNote error={error} />
      {editing === null ? (
        <>
          {tags.length === 0 ? (
            <p className="small">This advance is for no particular order.</p>
          ) : (
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Date</th>
                    <th className="num">Advance {cur}</th>
                    <th className="num">Adjusted {cur}</th>
                    <th className="num">Left {cur}</th>
                  </tr>
                </thead>
                <tbody>
                  {tags.map((t) => (
                    <tr key={t.order}>
                      <td>
                        <a href={soHref(t.order)} onClick={(e) => (e.preventDefault(), openTab(soHref(t.order)))}>
                          {t.number}
                        </a>
                        {t.released && <div className="small">order closed: what is left is On Account again</div>}
                      </td>
                      <td className="nowrap">{dmy(t.date)}</td>
                      <td className="num">{money(t.amount)}</td>
                      <td className="num">{amt(t.adjusted)}</td>
                      <td className="num">{money(t.left)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {owner && r.status === "submitted" && Number(r.on_account) > 0 && (
            <div className="buttons no-print">
              <button type="button" className="link" onClick={start}>
                Tag to Order
              </button>
            </div>
          )}
        </>
      ) : (
        <>
          <div className="table-scroll">
            <table className="grid po-lines">
              <thead>
                <tr>
                  <th>Order</th>
                  <th>Date</th>
                  <th className="num">Order Value</th>
                  <th className="num">Advance {cur}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((o) => (
                  <tr key={o.order}>
                    <td>{o.number}</td>
                    <td className="nowrap">{dmy(o.date)}</td>
                    <td className="num">{o.total ? money(o.total) : ""}</td>
                    <td className="num">
                      <input
                        className="num"
                        inputMode="decimal"
                        aria-label={`Advance against ${o.number}`}
                        value={editing[String(o.order)] ?? ""}
                        placeholder="0.00"
                        onChange={(e) => setEditing((prev) => ({ ...(prev ?? {}), [String(o.order)]: e.target.value }))}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small">Nothing is posted again. The rest of the advance stays On Account for no particular order.</p>
          <div className="buttons">
            <button type="button" className="link" onClick={() => setEditing(null)}>
              Cancel
            </button>
            <button type="button" onClick={save}>
              Save Tags
            </button>
          </div>
        </>
      )}
    </Fold>
  );
}
