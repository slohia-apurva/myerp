import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { api, download, type SignedIn, API_ROOT } from "./api";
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
import { Hint } from "./Hint";

/** Entry › Accounts › Payment (Sidharth, 2026-12-10, previews mockups/payment-voucher/1-3): money paid to
 * ONE supplier from a bank or cash ledger, set against its open bills (Dr supplier, Cr bank). Pay Now can
 * be less than a bill's balance (a part payment); anything over the bills is "On Account" (an advance).
 * Submit and Cancel are the Owner's. The UTR is filled in later ("Set UTR"), also after Submit.
 * "Make Payment" on Accounts Payable makes one draft per supplier (MakePaymentPopup). Served by buying/payments.py. */

type Account = { id: number; holder_name: string; account_number: string; ifsc: string; bank_name: string; branch: string; is_main: boolean; verified: boolean; label: string };
type Supplier = { id: number; name: string; is_active: boolean; vendor_number: string; pan: string; currency?: string; bank_accounts: Account[] };
type Setup = { suppliers: Supplier[]; paid_from?: { id: number; name: string; cash: boolean; balance: string }[]; modes?: { value: string; label: string }[] };
type OpenBill = {
  key: string;
  invoice: number | null;
  bill_no: string;
  our_no: string;
  bill_date: string;
  due_date: string | null;
  late: number;
  amount: string;
  tds: string;
  tds_note: string;
  dn: string;
  dn_note: string;
  paid: string;
  paid_note: string;
  balance: string;
  // A foreign currency bill (2026-12-12): what is left in it, at its booked rate.
  currency?: string;
  rate?: string | null;
  fc_balance?: string | null;
  in_draft: { id: number; date: string }[];
};
/** An earlier "On Account" advance that can settle bills (2026-12-12, preview advances-forex/1). */
type OpenAdvance = { advance: number; number: string; date: string; paid: string; used_earlier: string; left: string; in_draft: { id: number; date: string }[] };
type UsedAdvance = { advance: number; number: string; date: string; paid: string; amount: string; fc_amount?: string | null };
/** A purchase order an advance can be paid against (2026-12-26, preview order-advances/1). */
type OpenOrder = { order: number; number: string; date: string; currency: string; total: string; billed: string; advance_earlier: string; advance_percent: string | null; advance_due: string | null; term: string };
/** Part of the advance against one order, with what bills adjusted of it. */
type OrderTag = { order: number; number: string; date: string; amount: string; inr: string; adjusted: string; left: string; released: boolean };
type Bills = { bills: OpenBill[]; advances?: OpenAdvance[]; orders?: OpenOrder[]; total_due: string; overdue: string; advance: string; credit_term: string; pan: string };
type Line = {
  key: string;
  invoice: number | null;
  bill_no: string;
  our_no: string;
  bill_date: string;
  due_date: string | null;
  amount: string;
  tds: string;
  tds_note: string;
  dn: string;
  dn_note: string;
  paid_earlier: string;
  paid_note: string;
  pay_now: string;
  fc_pay_now?: string | null;
  rate?: string | null;
  still_due: string;
};
type Payment = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  supplier: number;
  supplier_name: string;
  vendor_number: string;
  paid_from: number;
  paid_from_name: string;
  branch_name: string;
  pay_date: string;
  mode: string;
  mode_label: string;
  reference: string;
  cheque_date: string | null;
  bank_account: number | null;
  bank_account_detail: Account | null;
  narration: string;
  on_account: string;
  untagged?: string;
  orders?: OrderTag[];
  advance_used?: string;
  set_off_only?: boolean;
  advances?: UsedAdvance[];
  total: string;
  currency?: string;
  exchange_rate?: string | null;
  fc_on_account?: string;
  fc_total?: string;
  bank_charges?: string;
  exchange_difference?: string;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  bank_file_at: string | null;
  bank_file_by_name: string;
  lines?: Line[];
};

const base = (companyId: number) => `#/companies/${companyId}/payments`;
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const today = () => new Date().toISOString().slice(0, 10);
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const amt = (v: string) => (Number(v) ? money(v) : "");
/** "Print ▾": the Payment Advice (for the supplier) or our Payment Voucher, made on the server
 * (buying/payment_pdf.py), in the one print tab or downloaded. */
const pdf = (id: number, voucher = false, download = false) => openTab(`${API_ROOT}/v1/payments/${id}/pdf/?${voucher ? "layout=voucher&" : ""}${download ? "download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Payment Advice", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Payment Voucher (office)", onClick: () => id && pdf(id, true), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, false, true), disabled: !id, title: why },
  ];
};

export function PaymentsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const owner = session.user.is_owner;
  const can = (p: string) => owner || session.permissions.includes(`accounts.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} owner={owner} />;
  if (view > 0) return <PaymentView companyId={companyId} id={view} can={can} owner={owner} />;
  return <PaymentList companyId={companyId} canCreate={can("create")} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "no_utr", label: "Submitted, UTR Not Yet In" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Payment>[] = [
  { key: "number", label: "Payment No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.pay_date)} ${showDate(r.pay_date)}`, cell: (r) => dmy(r.pay_date) },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "paid_from", label: "Paid From", standard: true, text: (r) => r.paid_from_name, cell: (r) => r.paid_from_name },
  { key: "mode", label: "Mode", standard: true, nowrap: true, text: (r) => r.mode_label, cell: (r) => r.mode_label },
  { key: "reference", label: "UTR / Cheque No", standard: true, text: (r) => r.reference, cell: (r) => r.reference || (r.mode !== "cash" && r.status === "submitted" ? <span className="small">Not yet in</span> : "") },
  { key: "bank", label: "Sent To Bank", standard: true, nowrap: true, text: (r) => dmy(r.bank_file_at), cell: (r) => dmy(r.bank_file_at) },
  { key: "total", label: "Amount ₹", standard: true, num: true, text: (r) => `${r.total} ${money(r.total)}`, cell: (r) => money(r.total) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function PaymentList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("Payments.view", () => listStart("submitted").view);
  const list = useEntryList<Payment>({
    name: "Payments",
    list: "payments",
    url: `v1/companies/${companyId}/payments/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("Payments.selectedId", null);
  useCreated("payment_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Payments: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  const [bankFile, setBankFile] = useState(false);
  return (
    <section className="page">
      <PageHeader
        title="Payment"
        crumbs={[{ label: "Entry › Accounts", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "payment" : "payments"}. Money paid to suppliers against their bills; ticked bills on Accounts Payable make them too.`}
        actions={
          <>
            <button type="button" className="secondary" onClick={() => openTab(`#/companies/${companyId}/accounts-payable`)}>
              Accounts Payable
            </button>
            {printing.menu([...printing.items, columns.item])}
            {canCreate && (
              <button type="button" className="secondary" onClick={() => setBankFile(true)}>
                Bank Upload File
              </button>
            )}
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New Payment
              </button>
            )}
          </>
        }
      />
      {bankFile && (
        <BankFilePopup
          companyId={companyId}
          onClose={(made) => {
            setBankFile(false);
            if (made) reload();
          }}
        />
      )}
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
                    No payments match.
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
          <Pager data={list.data} noun="payments" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a payment to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Payment details">
            <SidePanel title={selected.number || "Draft payment"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Supplier", selected.supplier_name],
                  ["Date", showDate(selected.pay_date)],
                  ["Paid From", selected.paid_from_name],
                  ["Mode", selected.mode_label],
                  ["UTR / Cheque No", selected.reference || "Not yet in"],
                  ["Amount", `₹${money(selected.total)}`],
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
              <ChangeLog company={companyId} type="payment" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The bills paid, as the view and the advice show them -------------------------------------------

function PaidTable({ lines, onAccount, advances = [], orders = [] }: { lines: Line[]; onAccount: string; advances?: UsedAdvance[]; orders?: OrderTag[] }) {
  const used = advances.reduce((n, a) => n + Number(a.amount), 0);
  const tagged = orders.reduce((n, t) => n + Number(t.inr), 0);
  const sum = (k: keyof Line) => lines.reduce((n, l) => n + Number(l[k] || 0), 0);
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>Bill No</th>
            <th>Our Entry</th>
            <th>Bill Date</th>
            <th className="num">Bill Amount ₹</th>
            <th className="num">TDS ₹</th>
            <th className="num">Debit Notes ₹</th>
            <th className="num">Paid Earlier ₹</th>
            <th className="num">Paid Now ₹</th>
            <th className="num">Still Due ₹</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((l) => (
            <tr key={l.key}>
              <td>{l.bill_no}</td>
              <td className="nowrap">{l.our_no}</td>
              <td className="nowrap">{dmy(l.bill_date)}</td>
              <td className="num">{money(l.amount)}</td>
              <td className="num">
                {amt(l.tds)}
                {l.tds_note && <div className="small">{l.tds_note}</div>}
              </td>
              <td className="num">
                {amt(l.dn)}
                {l.dn_note && <div className="small">{l.dn_note}</div>}
              </td>
              <td className="num">
                {amt(l.paid_earlier)}
                {l.paid_note && <div className="small">{l.paid_note}</div>}
              </td>
              <td className="num">
                <b>{money(l.pay_now)}</b>
                {l.fc_pay_now && <div className="small">{`${l.fc_pay_now} at ${Number(l.rate)}`}</div>}
              </td>
              <td className="num">{money(l.still_due)}</td>
            </tr>
          ))}
          {Number(onAccount) > 0 && (
            <tr>
              <td colSpan={7}>
                <b>On Account</b> <span className="small">an advance, set against bills later</span>
              </td>
              <td className="num">
                <b>{money(onAccount)}</b>
              </td>
              <td />
            </tr>
          )}
          {orders.map((t) => (
            <tr key={`po-${t.order}`}>
              <td colSpan={7}>
                <b>Advance against order {t.number}</b> <span className="small">adjusted on its purchase invoice</span>
              </td>
              <td className="num">
                <b>{money(t.inr)}</b>
              </td>
              <td />
            </tr>
          ))}
          {advances.map((a) => (
            <tr key={`adv-${a.advance}`}>
              <td colSpan={7}>
                <b>Less advance {a.number}</b> <span className="small">paid {dmy(a.date)} On Account</span>
              </td>
              <td className="num">
                <b>− {money(a.amount)}</b>
              </td>
              <td />
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={3}>
              {lines.length} {lines.length === 1 ? "bill" : "bills"}
            </td>
            <td className="num">{money(sum("amount"))}</td>
            <td className="num">{money(sum("tds"))}</td>
            <td className="num">{money(sum("dn"))}</td>
            <td className="num">{money(sum("paid_earlier"))}</td>
            <td className="num">{money(sum("pay_now") + Number(onAccount || 0) + tagged - used)}</td>
            <td className="num">{money(sum("still_due"))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form, owner }: { companyId: number; form: string; owner: boolean }) {
  const [p, setP] = useState<Payment | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Payment>(`v1/payments/${Number(form)}/`).then(setP, setError);
  }, [form]);
  const title = form === "new" ? "New Payment" : "Edit Payment";
  if (error || (form !== "new" && !p) || (p && p.status !== "draft"))
    return (
      <section className="page">
        <PageHeader title={title} crumbs={[{ label: "Entry › Accounts › Payment", href: base(companyId) }]} />
        <ErrorNote error={error || (p && p.status !== "draft" ? "A submitted payment cannot be changed. Cancel it instead." : "")} />
      </section>
    );
  return <PaymentForm companyId={companyId} title={title} p={p} owner={owner} />;
}

function PaymentForm(props: { companyId: number; title: string; p: Payment | null; owner: boolean }) {
  const { companyId, p } = props;
  const visits = useReturns();
  const [setup, setSetup] = useState<Setup | null>(null);
  useEffect(() => {
    api<Setup>(`v1/companies/${companyId}/payments/setup/`).then(setSetup, () => setSetup(null));
  }, [companyId, visits]);
  const [supplier, setSupplier] = useState(String(p?.supplier ?? hashParam("supplier") ?? ""));
  const { items: suppliers, onType: findSuppliers } = useItemSearch<Supplier>(`v1/companies/${companyId}/payments/setup/`, [supplier], visits, (a) => (a as Setup).suppliers);
  const [paidFrom, setPaidFrom] = useState(String(p?.paid_from ?? ""));
  const [date, setDate] = useState(p?.pay_date ?? today());
  const [mode, setMode] = useState(p?.mode ?? "neft");
  const [account, setAccount] = useState(String(p?.bank_account ?? ""));
  const [reference, setReference] = useState(p?.reference ?? "");
  const [chequeDate, setChequeDate] = useState(p?.cheque_date ?? "");
  const [narration, setNarration] = useState(p?.narration ?? "");
  const [onAccount, setOnAccount] = useState(() => {
    const v = p?.untagged ?? (p && p.currency && p.currency !== "INR" ? p.fc_on_account : p?.on_account);
    return Number(v ?? 0) ? String(v) : "";
  });
  // Advance against purchase orders, by order id; "?order=<id>" from the order's "Create ▾ › Advance Payment".
  const [orderAdv, setOrderAdv] = useState<Record<string, string>>(() => Object.fromEntries((p?.orders ?? []).map((t) => [String(t.order), t.amount])));
  const [fromOrder, setFromOrder] = useState(() => (p ? "" : hashParam("order") ?? ""));
  // A foreign currency supplier (2026-12-12): the bank's rate and charges, from its advice.
  const [bankRate, setBankRate] = useState(p?.exchange_rate ? String(Number(p.exchange_rate)) : "");
  const [charges, setCharges] = useState(Number(p?.bank_charges ?? 0) ? String(p?.bank_charges) : "");
  // The ticked bills, by key ("pi-12", "ob-3"), with their Pay Now.
  const [pay, setPay] = useState<Record<string, string>>(() => Object.fromEntries((p?.lines ?? []).map((l) => [l.key, l.fc_pay_now ?? l.pay_now])));
  // Earlier advances used on the ticked bills; "?setoff=<payment>" from Accounts Payable ticks one.
  const [use, setUse] = useState<Record<string, string>>(() => Object.fromEntries((p?.advances ?? []).map((a) => [String(a.advance), a.fc_amount ?? a.amount])));
  const [setOff, setSetOff] = useState(() => (p ? "" : hashParam("setoff") ?? ""));
  const [bills, setBills] = useState<Bills | null>(null);
  const [draftId, setDraftId] = useState<number | null>(p?.id ?? null);
  const [saved, setSaved] = useState(0);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  const chosen = suppliers.find((s) => String(s.id) === supplier) ?? null;
  const accounts = chosen?.bank_accounts ?? [];
  const picked = accounts.find((a) => String(a.id) === account) ?? null;
  const from = setup?.paid_from?.find((x) => String(x.id) === paidFrom) ?? null;
  const cur = chosen?.currency ?? p?.currency ?? "INR";
  const fc = cur !== "INR";
  const owed = (b: OpenBill) => (fc && b.fc_balance ? b.fc_balance : b.balance);

  // The supplier's open bills, as on the date.
  useEffect(() => {
    if (!supplier) return setBills(null);
    api<Bills>(`v1/companies/${companyId}/payments/bills/?supplier=${supplier}&date=${date}${draftId ? `&payment=${draftId}` : ""}`).then(setBills, setError);
  }, [companyId, supplier, date, draftId, visits]);
  // From Accounts Payable's "Set Off": the advance ticked, the oldest bills up to what is left of it.
  useEffect(() => {
    if (!setOff || !bills) return;
    const a = bills.advances?.find((x) => String(x.advance) === setOff);
    setSetOff("");
    if (!a) return;
    let left = Number(a.left);
    const next: Record<string, string> = {};
    for (const b of bills.bills) {
      if (left <= 0) break;
      const take = Math.min(left, Number(owed(b)));
      next[b.key] = take.toFixed(2);
      left -= take;
    }
    setPay(next);
    setUse({ [setOff]: (Number(a.left) - left).toFixed(2) });
  }, [bills, setOff]);
  // From a purchase order: that order with its advance due by the credit term (else blank to type).
  useEffect(() => {
    if (!fromOrder || !bills) return;
    const o = bills.orders?.find((x) => String(x.order) === fromOrder);
    setFromOrder("");
    if (o) setOrderAdv({ [fromOrder]: o.advance_due ? String(Math.max(0, Number(o.advance_due) - Number(o.advance_earlier)).toFixed(2)) : "" });
  }, [bills, fromOrder]);
  // A supplier picked: its Main account to start, its old ticks dropped.
  const pickSupplier = (v: string) => {
    if (v === supplier) return;
    setSupplier(v);
    setPay({});
    setUse({});
    setOrderAdv({});
    const s = suppliers.find((x) => String(x.id) === v);
    const main = s?.bank_accounts.find((a) => a.is_main) ?? s?.bank_accounts[0];
    setAccount(main ? String(main.id) : "");
  };
  const tick = (b: OpenBill, on: boolean) =>
    setPay((prev) => {
      const next = { ...prev };
      if (on) next[b.key] = owed(b);
      else delete next[b.key];
      return next;
    });
  const billsTotal = useMemo(() => Object.values(pay).reduce((n, v) => n + Number(v || 0), 0), [pay]);
  const usedTotal = useMemo(() => Object.values(use).reduce((n, v) => n + Number(v || 0), 0), [use]);
  const ordersTotal = useMemo(() => Object.values(orderAdv).reduce((n, v) => n + Number(v || 0), 0), [orderAdv]);
  const toPay = billsTotal + Number(onAccount || 0) + ordersTotal;
  // What the bank pays: the bills less the advances used. 0 with an advance = a set-off only.
  const cashFc = Math.round((toPay - usedTotal) * 100) / 100;
  // What the bank pays in rupees: in a foreign currency at the bank rate, with its charges.
  const total = fc ? Math.round((cashFc * Number(bankRate || 0) + Number(charges || 0)) * 100) / 100 : cashFc;
  const setOffOnly = cashFc === 0 && usedTotal > 0 && !Number(charges || 0);
  const useAdvance = (a: OpenAdvance, on: boolean) =>
    setUse((prev) => {
      const next = { ...prev };
      if (on) next[String(a.advance)] = Math.min(Number(a.left), Math.max(0, billsTotal - usedTotal)).toFixed(2);
      else delete next[String(a.advance)];
      return next;
    });
  const cash = mode === "cash";

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const lines = (bills?.bills ?? []).filter((b) => pay[b.key] !== undefined).map((b) => ({ key: b.key, amount: pay[b.key] || "0" }));
    // Ticked bills no longer in the list (paid elsewhere) are sent too, so Save says so.
    for (const k of Object.keys(pay)) if (!lines.some((l) => l.key === k)) lines.push({ key: k, amount: pay[k] || "0" });
    const body = {
      supplier: Number(supplier),
      paid_from: Number(paidFrom),
      pay_date: date || null,
      mode,
      bank_account: !cash && account ? Number(account) : null,
      reference,
      cheque_date: mode === "cheque" && chequeDate ? chequeDate : null,
      narration,
      on_account: onAccount || "0",
      orders: Object.entries(orderAdv)
        .filter(([, v]) => Number(v) > 0)
        .map(([k, v]) => ({ order: Number(k), amount: v })),
      lines,
      advances: Object.entries(use).map(([k, v]) => ({ advance: Number(k), amount: v || "0" })),
      exchange_rate: fc && bankRate ? bankRate : null,
      bank_charges: fc ? charges || "0" : "0",
      submit,
    };
    try {
      const done = draftId ? await api<Payment>(`v1/payments/${draftId}/`, body, "PATCH") : await api<Payment>(`v1/companies/${companyId}/payments/`, body);
      announceSaved("payment_saved", { id: done.id, name: done.number || "Draft" });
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
  const ready = !!supplier && !!paidFrom && (cashFc > 0 || setOffOnly);
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !p ? "Edit Payment" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Money paid to one supplier, set against its open bills."}
        crumbs={[{ label: "Entry › Accounts › Payment", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="payment-form" className={props.owner ? "secondary" : undefined} disabled={busy || !ready}>
              Save
            </button>
            {props.owner && (
              <button type="button" disabled={busy || !ready} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="payment-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{chosen?.name || "New Payment"}</p>
            <p className="item-sub">
              <b>{p?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {!props.owner && <span className="tag">The Owner submits</span>}
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Payment" open required>
            <Fields>
              <Field name="Supplier" required span={2}>
                <Combobox
                  required
                  value={supplier}
                  onChange={pickSupplier}
                  onType={findSuppliers}
                  options={[
                    ...suppliers.filter((s) => s.is_active || String(s.id) === supplier),
                    ...(p && !suppliers.some((s) => s.id === p.supplier) ? [{ id: p.supplier, name: p.supplier_name, vendor_number: p.vendor_number }] : []),
                  ].map((s) => ({ value: String(s.id), label: s.vendor_number ? `${s.name} · ${s.vendor_number}` : s.name }))}
                />
              </Field>
              <Field name="Date" required>
                <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field name="Paid From" required note={<span className="small">{from ? `Balance ₹${money(from.balance)} today` : "Bank and cash ledgers only"}</span>}>
                <Combobox required value={paidFrom} onChange={setPaidFrom} options={(setup?.paid_from ?? []).map((x) => ({ value: String(x.id), label: x.name }))} />
              </Field>
              <Field name="Mode" required>
                <Combobox required value={mode} onChange={setMode} options={setup?.modes ?? [{ value: "neft", label: "NEFT" }]} />
              </Field>
              {fc && (
                <Field name="Bank Rate" hint={`₹ per ${cur}, from the bank's advice. Needed to Submit. Each bill keeps the rate it was booked at; the difference is exchange gain or loss.`}>
                  <input className="num" inputMode="decimal" value={bankRate} placeholder="from the bank's advice" onChange={(e) => setBankRate(e.target.value)} />
                </Field>
              )}
              {fc && (
                <Field name="Charges ₹" hint={"Bank charges, as on the bank's advice, if any."}>
                  <input className="num" inputMode="decimal" value={charges} placeholder="0.00" onChange={(e) => setCharges(e.target.value)} />
                </Field>
              )}
              {!cash && (
                <Field name="Pay To" hint="The supplier's bank account the money goes to" note={<span className="small">{picked ? (picked.verified ? "✓ Verified with the bank" : "Not verified") : supplier ? "From the supplier's bank box" : ""}</span>}>
                  <Combobox value={account} onChange={setAccount} empty={accounts.length ? "None picked" : "No bank account on the supplier"} options={accounts.map((a) => ({ value: String(a.id), label: a.label }))} />
                </Field>
              )}
              {!cash && (
                <Field name={<>{mode === "cheque" ? "Cheque No" : "UTR"}</>} hint={"Not needed to Submit: fill it in once the bank has paid."}>
                  <input value={reference} maxLength={40} onChange={(e) => setReference(e.target.value)} />
                </Field>
              )}
              {mode === "cheque" && (
                <Field name="Cheque Date">
                  <input type="date" value={chequeDate ?? ""} onChange={(e) => setChequeDate(e.target.value)} />
                </Field>
              )}
              <Field name="Narration" span={3} top>
                <textarea rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
              </Field>
            </Fields>
          </Fold>
          {bills && ((bills.advances ?? []).length > 0 || Object.keys(use).length > 0) && (
            <Fold title="Advances To Use" open summary={usedTotal ? `₹${money(String(usedTotal))} used` : `${(bills.advances ?? []).length} open`}>
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th className="no-print">Use</th>
                      <th>Advance</th>
                      <th>Date</th>
                      <th className="num">Paid {fc ? cur : "₹"}</th>
                      <th className="num">Used Earlier {fc ? cur : "₹"}</th>
                      <th className="num">Left {fc ? cur : "₹"}</th>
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
                            <div className="small">On Account{a.in_draft.length > 0 ? ` · in draft payment of ${a.in_draft.map((d) => d.date).join(", ")}` : ""}</div>
                          </td>
                          <td className="nowrap">{dmy(a.date)}</td>
                          <td className="num">{money(a.paid)}</td>
                          <td className="num">{amt(a.used_earlier)}</td>
                          <td className="num">{money(a.left)}</td>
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
              <p className="small">
                Advances paid earlier "On Account" to this supplier. Ticking one takes what is left of it, up to the bills ticked; it can be lowered. Using an advance posts
                nothing more (it was debited to the supplier when paid): the bank pays only the bills less the advances used. When the advances cover the bills, this voucher is
                an Advance Set-Off: no money moves, nothing posts, and Pay To Account and the UTR are not needed.
              </p>
            </Fold>
          )}
          <Fold title="Bills Paid" open summary={setOffOnly ? "Advance Set-Off" : `₹${money(String(total))}`}>
            {!supplier && <p className="small">Pick the supplier: its open bills list here.</p>}
            {bills && (
              <div className="table-scroll">
                <table className="grid po-lines pay-bills">
                  <thead>
                    <tr>
                      <th className="no-print">Pay</th>
                      <th>Bill No</th>
                      <th>Our Entry</th>
                      <th>Bill Date</th>
                      <th>Due Date</th>
                      <th className="num">Bill Amount ₹</th>
                      <th className="num">TDS ₹</th>
                      <th className="num">Debit Notes ₹</th>
                      <th className="num">Paid Earlier ₹</th>
                      <th className="num">Balance ₹</th>
                      <th className="num">Pay Now {fc ? cur : "₹"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bills.bills.length === 0 && (
                      <tr>
                        <td colSpan={11} className="small">
                          No open bills on this date. A payment can still go On Account.
                        </td>
                      </tr>
                    )}
                    {bills.bills.map((b) => {
                      const on = pay[b.key] !== undefined;
                      const part = on && Number(pay[b.key]) < Number(b.balance);
                      return (
                        <tr key={b.key} className={on ? "selected" : undefined}>
                          <td className="no-print">
                            <input type="checkbox" aria-label={`Pay bill ${b.bill_no}`} checked={on} onChange={(e) => tick(b, e.target.checked)} />
                          </td>
                          <td>
                            {b.invoice ? (
                              <a href={`#/companies/${companyId}/purchase-invoices?view=${b.invoice}`} target="_blank" rel="noreferrer">
                                {b.bill_no}
                              </a>
                            ) : (
                              b.bill_no
                            )}
                            {b.in_draft.length > 0 && <div className="small">in draft payment of {b.in_draft.map((d) => d.date).join(", ")}</div>}
                          </td>
                          <td>{b.our_no === "Opening" ? "Opening bill" : b.our_no}</td>
                          <td className="nowrap">{dmy(b.bill_date)}</td>
                          <td className="nowrap">
                            {dmy(b.due_date)}
                            <div>{b.late > 0 ? <span className="pill bad">{b.late} days</span> : <span className="pill on">Not Due</span>}</div>
                          </td>
                          <td className="num">{money(b.amount)}</td>
                          <td className="num">
                            {amt(b.tds)}
                            {b.tds_note && <div className="small">{b.tds_note}</div>}
                          </td>
                          <td className="num">
                            {amt(b.dn)}
                            {b.dn_note && <div className="small">{b.dn_note}</div>}
                          </td>
                          <td className="num">
                            {amt(b.paid)}
                            {b.paid_note && <div className="small">{b.paid_note}</div>}
                          </td>
                          <td className="num">
                            {money(b.balance)}
                            {fc && b.fc_balance && <div className="small">{`${cur} ${money(b.fc_balance)} at ${Number(b.rate)}`}</div>}
                          </td>
                          <td className="num">
                            {on && (
                              <>
                                <input
                                  className="num"
                                  inputMode="decimal"
                                  aria-label={`Pay now on ${b.bill_no}`}
                                  value={pay[b.key]}
                                  onChange={(e) => setPay((prev) => ({ ...prev, [b.key]: e.target.value }))}
                                />
                                {part && <div className="small">part · {money(String(Number(b.balance) - Number(pay[b.key] || 0)))} left</div>}
                              </>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                    <tr>
                      <td />
                      <td colSpan={9}>
                        <b>On Account{fc ? ` (${cur})` : ""}</b> <span className="small">paid over the ticked bills, kept as an advance to this supplier</span>
                      </td>
                      <td className="num">
                        <input className="num" inputMode="decimal" aria-label="On Account" value={onAccount} placeholder="0.00" onChange={(e) => setOnAccount(e.target.value)} />
                      </td>
                    </tr>
                  </tbody>
                  <tfoot>
                    <tr>
                      <td />
                      <td colSpan={8}>
                        {Object.keys(pay).length} {Object.keys(pay).length === 1 ? "bill" : "bills"} ticked
                      </td>
                      <td className="num">{usedTotal || fc ? `Bills Paid${fc ? ` ${cur}` : ""}` : "Amount Paid"}</td>
                      <td className="num">
                        <b>{money(String(usedTotal || fc ? toPay : total))}</b>
                      </td>
                    </tr>
                    {(usedTotal > 0 || fc) && (
                      <>
                        <tr>
                          <td />
                          <td colSpan={8} />
                          <td className="num">Less Advances Used</td>
                          <td className="num">− {money(String(usedTotal))}</td>
                        </tr>
                        {fc && (
                          <tr>
                            <td />
                            <td colSpan={8} className="small">
                              {Number(bankRate) ? `${cur} ${money(String(cashFc))} at ${Number(bankRate)}${Number(charges) ? ` + ₹${money(charges)} bank charges` : ""}` : "Type the Bank Rate"}
                            </td>
                            <td className="num">{`Paid ${cur} Now`}</td>
                            <td className="num">{money(String(cashFc))}</td>
                          </tr>
                        )}
                        <tr>
                          <td />
                          <td colSpan={8}>{setOffOnly && <span className="pill on">Advance Set-Off: no money paid now</span>}</td>
                          <td className="num">Paid From Bank Now</td>
                          <td className="num">
                            <b>{money(String(total))}</b>
                          </td>
                        </tr>
                      </>
                    )}
                  </tfoot>
                </table>
              </div>
            )}
            <p className="small">
              Balance is the bill less TDS, debit notes and earlier payments, as on Accounts Payable; the grey line names what made each figure. Pay Now cannot be more than the
              Balance. A bill in another draft payment says so; "Submit" checks every balance again, so a bill is never paid twice.
            </p>
          </Fold>
          {bills && ((bills.orders ?? []).length > 0 || ordersTotal > 0) && (
            <Fold title="Advance Against Orders" open summary={ordersTotal ? `${fc ? cur : "₹"} ${money(String(ordersTotal))}` : `${(bills.orders ?? []).length} open`}>
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>Date</th>
                      <th className="num">Order Value</th>
                      <th className="num">Billed</th>
                      <th className="num">Advance Earlier</th>
                      <th className="num">Advance Now {fc ? cur : "₹"}</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(bills.orders ?? []).map((o) => (
                      <tr key={o.order} className={Number(orderAdv[String(o.order)]) > 0 ? "selected" : undefined}>
                        <td>
                          <a href={`#/companies/${companyId}/purchase-orders?view=${o.order}`} target="_blank" rel="noreferrer">
                            {o.number}
                          </a>
                          {o.term && <div className="small">Credit Term "{o.term}"</div>}
                        </td>
                        <td className="nowrap">{dmy(o.date)}</td>
                        <td className="num">{money(o.total)}</td>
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
                The supplier's submitted orders not cancelled or closed. An amount typed against an order is an advance for that order: it is kept for it, and the purchase invoice of
                its goods adjusts it on Submit. It posts like any advance (Dr supplier, Cr bank). "On Account" under the bills is an advance for no particular order.
              </p>
            </Fold>
          )}
          {draftId && <LedgerPosting url={`v1/payments/${draftId}/ledger-posting/`} stamp={saved} />}
        </div>
        <DocSide type="payment" id={draftId}>
          {bills && (
            <SidePanel title="Supplier">
              <SideRows
                rows={[
                  ["Total Due", `₹${money(bills.total_due)}`],
                  ["Overdue", `₹${money(bills.overdue)}`],
                  ["Advance On Account", `₹${money(bills.advance)}`],
                  ["Credit Term", bills.credit_term],
                  ["PAN", bills.pan],
                ]}
              />
            </SidePanel>
          )}
          {picked && !cash && (
            <SidePanel title="Pay To Account">
              <SideRows
                rows={[
                  ["Holder", picked.holder_name],
                  ["Bank", picked.bank_name],
                  ["Branch", picked.branch],
                  ["Account", picked.account_number],
                  ["IFSC", picked.ifsc],
                ]}
              />
            </SidePanel>
          )}
        </DocSide>
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function PaymentView({ companyId, id, can, owner }: { companyId: number; id: number; can: (p: string) => boolean; owner: boolean }) {
  const [p, setP] = useState<Payment | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [utr, setUtr] = useState<string | null>(null);
  const [mailing, setMailing] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Payment>(`v1/payments/${id}/`).then(setP, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("payment_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Payment>(`v1/payments/${id}/cancel/`, { reason });
      setP(done);
      setCancelling(false);
      announceSaved("payment_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  const saveUtr = async () => {
    setError("");
    try {
      const done = await api<Payment>(`v1/payments/${id}/reference/`, { reference: utr });
      setP(done);
      setUtr(null);
      announceSaved("payment_saved", { id, name: done.number || "Draft" });
      // Once the bank has paid, the supplier is told: the mail opens with the Payment Advice attached.
      if (done.status === "submitted") {
        setSentTo("");
        setMailing(true);
      }
    } catch (err) {
      setError(err);
    }
  };
  if (!p)
    return (
      <section className="page">
        <PageHeader title="Payment" crumbs={[{ label: "Entry › Accounts › Payment", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = p.status === "draft";
  const mayCancel = draft ? can("create") : owner && p.status === "submitted";
  const acct = p.bank_account_detail;
  return (
    <section className="page">
      <PageHeader
        title={p.number ? `Payment ${p.number}` : "Payment (draft)"}
        sub={
          p.number && p.submitted_at
            ? `Submitted as ${p.number} on ${showDate(p.submitted_at)} at ${new Date(p.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Accounts › Payment", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${p.id}`)}>
                Edit
              </button>
            )}
            {p.status === "submitted" && p.mode !== "cash" && can("create") && utr === null && (
              <button type="button" className="link" onClick={() => setUtr(p.reference)}>
                {p.reference ? "Change UTR" : "Set UTR"}
              </button>
            )}
            {p.status === "submitted" && can("create") && !mailing && (
              <button type="button" className="link" onClick={() => setMailing(true)}>
                Email Supplier
              </button>
            )}
            {mayCancel && p.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel payment
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(id)} />
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${p.id}`)}>
                {owner ? "Open to Submit" : "Open"}
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{p.supplier_name}</p>
            <p className="item-sub">
              <b>{p.number || "Number given on Submit"}</b>
              <span className={pillClass(p.status)}>{p.status_label}</span>
              <span className="tag">{p.mode_label}</span>
              {p.status === "submitted" && p.mode !== "cash" && !p.reference && <span className="tag">UTR not yet in</span>}
              {p.bank_file_at && <span className="tag">Sent to bank on {dmy(p.bank_file_at)}</span>}
            </p>
          </div>
          {p.status === "cancelled" && <p className="use-note">Cancelled: {p.cancel_reason}</p>}
          {utr !== null && (
            <div className="use-note no-print">
              <label>
                <b>{p.mode === "cheque" ? "Cheque No" : "UTR"} from the bank</b>
                <input autoFocus value={utr} maxLength={40} onChange={(e) => setUtr(e.target.value)} placeholder="e.g. HDFCN52026121045871" />
              </label>
              <p className="small">
                It goes on the Payment Advice. Nothing is posted again.{p.status === "submitted" ? " After Save, the mail to the supplier opens with the Payment Advice attached." : ""}
              </p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setUtr(null)}>
                  Cancel
                </button>
                <button type="button" onClick={saveUtr} disabled={!utr.trim()}>
                  Save
                </button>
              </div>
            </div>
          )}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this payment cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Paid from the wrong bank" />
              </label>
              <p className="small">{draft ? "The draft is set aside." : "The entries are reversed and the bills are open again on Accounts Payable."}</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the payment
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel payment
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          {sentTo && <p className="use-note">Payment Advice mailed to {sentTo}.</p>}
          {mailing && (
            <StatementMail
              companyId={companyId}
              ledger={p.supplier}
              query=""
              link={`v1/payments/${p.id}/mail/`}
              title="Email Supplier: Payment Advice"
              pdf={`${API_ROOT}/v1/payments/${p.id}/pdf/`}
              onClose={() => setMailing(false)}
              onSent={(to) => {
                setMailing(false);
                setSentTo(to.join(", "));
                reload();
              }}
            />
          )}
          <Fold title="Payment" open>
            <dl className="kv">
              {(
                [
                  ["Date", showDate(p.pay_date)],
                  ["Supplier", p.vendor_number ? `${p.supplier_name} · ${p.vendor_number}` : p.supplier_name],
                  ["Paid From", p.paid_from_name],
                  ["Mode", p.mode_label],
                  [p.mode === "cheque" ? "Cheque No" : "UTR", p.reference || (p.mode === "cash" ? "" : "Not yet in")],
                  ["Cheque Date", showDate(p.cheque_date)],
                  ["Pay To Account", acct ? `${acct.bank_name} · ${acct.account_number} · ${acct.ifsc}` : ""],
                  ["Amount", p.set_off_only ? "Advance Set-Off: no money paid" : `₹${money(p.total)}`],
                  ...((p.currency && p.currency !== "INR"
                    ? [
                        [`Paid ${p.currency}`, `${money(p.fc_total ?? "0")}${p.exchange_rate ? ` at ₹${Number(p.exchange_rate)}` : ""}`],
                        ["Bank Charges", Number(p.bank_charges) ? `₹${money(p.bank_charges ?? "0")}` : ""],
                        [
                          Number(p.exchange_difference) > 0 ? "Exchange Loss" : "Exchange Gain",
                          Number(p.exchange_difference) ? `₹${money(String(Math.abs(Number(p.exchange_difference))))}` : "",
                        ],
                      ]
                    : []) as [string, string][]),
                  ["Sent To Bank", p.bank_file_at ? `${showDate(p.bank_file_at)}${p.bank_file_by_name ? ` by ${p.bank_file_by_name}` : ""}` : ""],
                  ["Narration", p.narration],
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
          <Fold title="Bills Paid" open summary={`₹${money(p.total)}`}>
            <PaidTable
              lines={p.lines ?? []}
              onAccount={String(Number(p.on_account) - (p.orders ?? []).reduce((n, t) => n + Number(t.inr), 0))}
              advances={p.advances ?? []}
              orders={p.orders ?? []}
            />
          </Fold>
          {((p.orders ?? []).length > 0 || (owner && p.status === "submitted" && Number(p.on_account) > 0)) && (
            <OrderTags companyId={companyId} p={p} owner={owner} onDone={setP} />
          )}
          <LedgerPosting url={`v1/payments/${p.id}/ledger-posting/`} stamp={p.status} />
          <Connections companyId={companyId} kind="payment" id={p.id} stamp={p.status} />
        </div>
        <DocSide type="payment" id={p.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="payment" id={p.id} stamp={JSON.stringify(p) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}

/** The orders the advance is against, with what bills adjusted of each; the Owner's "Tag to Order"
 * changes them on a submitted payment (it posts nothing), each at least what bills adjusted. */
function OrderTags({ companyId, p, owner, onDone }: { companyId: number; p: Payment; owner: boolean; onDone: (p: Payment) => void }) {
  const [editing, setEditing] = useState<Record<string, string> | null>(null);
  const [orders, setOrders] = useState<OpenOrder[]>([]);
  const [error, setError] = useState<unknown>("");
  const cur = p.currency && p.currency !== "INR" ? p.currency : "₹";
  const tags = p.orders ?? [];
  const start = async () => {
    setError("");
    try {
      const b = await api<Bills>(`v1/companies/${companyId}/payments/bills/?supplier=${p.supplier}&payment=${p.id}`);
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
      const done = await api<Payment>(`v1/payments/${p.id}/orders/`, body);
      setEditing(null);
      onDone(done);
      announceSaved("payment_saved", { id: p.id, name: done.number });
    } catch (err) {
      setError(err);
    }
  };
  // The orders to offer: open ones, and those already tagged (a closed one keeps its line).
  const rows: { order: number; number: string; date: string; total?: string }[] = [
    ...tags.map((t) => ({ order: t.order, number: t.number, date: t.date })),
    ...orders.filter((o) => !tags.some((t) => t.order === o.order)).map((o) => ({ order: o.order, number: o.number, date: o.date, total: o.total })),
  ];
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
                        <a href={`#/companies/${companyId}/purchase-orders?view=${t.order}`} onClick={(e) => (e.preventDefault(), openTab(`#/companies/${companyId}/purchase-orders?view=${t.order}`))}>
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
          {owner && p.status === "submitted" && Number(p.on_account) > 0 && (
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

// "Make Payment" from Accounts Payable and Payment Due / Cash Outflow --------------------------

type Made = {
  supplier: number;
  supplier_name: string;
  vendor_number: string;
  bills: number;
  amount: string;
  bank_account: Account | null;
  saved_draft: number | null;
  saved_draft_date: string;
  id?: number;
};

/** The ticked bills ("pi-12", "ob-3") become ONE draft payment PER SUPPLIER, never one combined
 * voucher (Sidharth, 2026-11-28). The shared details are asked once; a supplier with a saved draft
 * gets the bills added to it (Open Saved Draft). Each bill is paid in full; a part payment is set on
 * the draft itself. */
export function MakePaymentPopup(props: { companyId: number; bills: string[]; skipped?: number; onClose: (made: boolean) => void }) {
  const { companyId, bills } = props;
  const [setup, setSetup] = useState<Setup | null>(null);
  const [date, setDate] = useState(today());
  const [paidFrom, setPaidFrom] = useState("");
  const [mode, setMode] = useState("neft");
  const [rows, setRows] = useState<Made[] | null>(null);
  const [made, setMade] = useState<Made[] | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Setup>(`v1/companies/${companyId}/payments/setup/`).then((s) => {
      setSetup(s);
      const bank = s.paid_from?.find((x) => !x.cash) ?? s.paid_from?.[0];
      if (bank) setPaidFrom((v) => v || String(bank.id));
    }, setError);
  }, [companyId]);
  const body = useMemo(() => ({ pay_date: date, paid_from: Number(paidFrom), mode, bills }), [date, paidFrom, mode, bills]);
  useEffect(() => {
    if (!paidFrom || !date || made) return;
    api<{ payments: Made[] }>(`v1/companies/${companyId}/payments/make/`, { ...body, preview: true }).then(
      (r) => {
        setRows(r.payments);
        setError("");
      },
      setError,
    );
  }, [companyId, body, paidFrom, date, made]);
  const from = setup?.paid_from?.find((x) => String(x.id) === paidFrom);
  const total = (rows ?? []).reduce((n, r) => n + Number(r.amount), 0);
  const make = async () => {
    setBusy(true);
    setError("");
    try {
      const r = await api<{ payments: Made[] }>(`v1/companies/${companyId}/payments/make/`, body);
      setMade(r.payments);
      for (const m of r.payments) if (m.id) announceSaved("payment_saved", { id: m.id, name: "Draft" });
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const open = (id: number) => openTab(`${base(companyId)}?form=${id}`);
  return (
    <div className="popup-back" role="presentation">
      <div className="popup make-payment" role="dialog" aria-modal="true" aria-label="Make Payment">
        <h3>Make Payment: one draft per supplier</h3>
        <ErrorNote error={error} />
        {!made && (
          <Fields>
            <Field name="Date" required>
              <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
            </Field>
            <Field name="Paid From" required note={from && <span className="small">Balance ₹{money(from.balance)} today</span>}>
              <Combobox required value={paidFrom} onChange={setPaidFrom} options={(setup?.paid_from ?? []).map((x) => ({ value: String(x.id), label: x.name }))} />
            </Field>
            <Field name="Mode" required>
              <Combobox required value={mode} onChange={setMode} options={setup?.modes ?? [{ value: "neft", label: "NEFT" }]} />
            </Field>
          </Fields>
        )}
        {rows && !made && (
          <table className="grid po-lines">
            <thead>
              <tr>
                <th>Supplier</th>
                <th className="num">Bills</th>
                <th className="num">Amount ₹</th>
                {mode !== "cash" && <th>Pay To Account</th>}
                <th>Draft</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.supplier}>
                  <td>
                    <b>{r.supplier_name}</b>
                    {r.vendor_number && <span className="small"> · {r.vendor_number}</span>}
                  </td>
                  <td className="num">{r.bills}</td>
                  <td className="num">{money(r.amount)}</td>
                  {mode !== "cash" && (
                    <td>
                      {r.bank_account ? (
                        `${r.bank_account.label}${r.bank_account.verified ? " ✓" : ""}`
                      ) : (
                        <>
                          <span className="pill bad">Missing</span> <span className="small">no bank account on the supplier</span>
                        </>
                      )}
                    </td>
                  )}
                  <td>{r.saved_draft ? <span className="small">Saved draft of {r.saved_draft_date}: the bills go into it</span> : <span className="pill on">New draft</span>}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td>
                  {rows.length} {rows.length === 1 ? "payment" : "payments"}
                </td>
                <td className="num">{bills.length}</td>
                <td className="num">{money(total)}</td>
                <td colSpan={mode !== "cash" ? 2 : 1} />
              </tr>
            </tfoot>
          </table>
        )}
        {made && (
          <table className="grid po-lines">
            <thead>
              <tr>
                <th>Supplier</th>
                <th className="num">Amount ₹</th>
                <th>Draft</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {made.map((r) => (
                <tr key={r.supplier}>
                  <td>{r.supplier_name}</td>
                  <td className="num">{money(r.amount)}</td>
                  <td>{r.saved_draft ? "Bills added to the saved draft" : "Draft made"}</td>
                  <td>
                    {r.id && (
                      <button type="button" className="link" onClick={() => open(r.id as number)}>
                        {r.saved_draft ? "Open Saved Draft" : "Open"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="small">
          {made
            ? "Each draft is checked, its UTR added when the bank has paid, and submitted by the Owner on its own. Until then its bills show \"in draft\" on Accounts Payable."
            : "Each bill is paid in full (its balance); a part payment is set on the draft itself. A supplier without a bank account still gets its draft; pick the account before Submit."}
          {props.skipped ? ` ${props.skipped} ticked lines are not supplier bills (TDS, orders not yet billed) and are left out.` : ""}
        </p>
        <div className="popup-actions">
          <button type="button" className="link" onClick={() => props.onClose(!!made)}>
            {made ? "Done" : "Cancel"}
          </button>
          {!made && (
            <button type="button" disabled={busy || !rows?.length} onClick={make}>
              Make {rows?.length ?? ""} {rows?.length === 1 ? "Draft" : "Drafts"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

// "Bank Upload File" ----------------------------------------------------------------------------

type BankRow = {
  id: number;
  number: string;
  pay_date: string;
  supplier_name: string;
  account: string;
  ifsc: string;
  mode_label: string;
  type: string;
  type_label: string;
  amount: string;
  sent_at: string | null;
  sent_by_name: string;
  problem: string;
};

/** The submitted NEFT / RTGS / IMPS payments of one bank that have no UTR yet, as a CSV in the bank's own
 * bulk-upload layout (Sidharth, 2026-12-10, preview mockups/payment-voucher/4; buying/bank_file.py). Each
 * payment put in a file is marked "Sent to bank" and is not offered again unless "Show already sent" is
 * ticked (when the bank refused the file). Each payment then gets its own UTR on the payment itself. */
function BankFilePopup({ companyId, onClose }: { companyId: number; onClose: (made: boolean) => void }) {
  const link = `v1/companies/${companyId}/payments/bank-file/`;
  const [banks, setBanks] = useState<{ id: number; name: string }[]>([]);
  const [bank, setBank] = useState("");
  const [date, setDate] = useState(today());
  const [sent, setSent] = useState(false);
  const [rows, setRows] = useState<BankRow[] | null>(null);
  const [ticked, setTicked] = useState<number[]>([]);
  const [made, setMade] = useState(0);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<{ banks: { id: number; name: string }[] }>(link).then((r) => {
      setBanks(r.banks);
      if (r.banks.length) setBank((v) => v || String(r.banks[0].id));
    }, setError);
  }, [link]);
  const load = useCallback(() => {
    if (!bank) return;
    api<{ payments: BankRow[] }>(`${link}?paid_from=${bank}${sent ? "&sent=1" : ""}`).then((r) => {
      setRows(r.payments);
      // Ticked to start with: those that can go and are not in a file yet.
      setTicked(r.payments.filter((x) => !x.problem && !x.sent_at).map((x) => x.id));
      setError("");
    }, setError);
  }, [link, bank, sent]);
  useEffect(load, [load]);
  const chosen = (rows ?? []).filter((r) => ticked.includes(r.id));
  const total = chosen.reduce((n, r) => n + Number(r.amount), 0);
  const flip = (id: number) => setTicked((t) => (t.includes(id) ? t.filter((x) => x !== id) : [...t, id]));
  const make = async () => {
    setBusy(true);
    setError("");
    try {
      await download(link, { paid_from: Number(bank), date, payments: chosen.map((r) => r.id) }, `bank-upload-${date}.csv`);
      setMade((n) => n + chosen.length);
      load();
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  return (
    <div className="popup-back" role="presentation">
      <div className="popup make-payment" role="dialog" aria-modal="true" aria-label="Bank Upload File">
        <h3>Bank Upload File</h3>
        <ErrorNote error={error} />
        <div className="item-fields">
          <label>
            <span className="req">Paid From</span>
            <Combobox required value={bank} onChange={setBank} options={banks.map((b) => ({ value: String(b.id), label: b.name }))} />
          </label>
          <label>
            <span className="req">Payment Date On File</span>
            <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
            <Hint>"Chq / Trn Date" column</Hint>
          </label>
          <label className="check">
            <input type="checkbox" checked={sent} onChange={(e) => setSent(e.target.checked)} /> Show already sent
          </label>
        </div>
        {rows && (
          <table className="grid po-lines">
            <thead>
              <tr>
                <th />
                <th>Payment No</th>
                <th>Date</th>
                <th>Supplier</th>
                <th>Account</th>
                <th>IFSC</th>
                <th>Mode</th>
                <th>Type On File</th>
                <th className="num">Amount ₹</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 && (
                <tr>
                  <td colSpan={9} className="small">
                    No submitted payments from this bank are waiting to go to it{sent ? "" : ' (tick "Show already sent" to see those put in an earlier file)'}.
                  </td>
                </tr>
              )}
              {rows.map((r) => (
                <tr key={r.id}>
                  <td>
                    <input type="checkbox" aria-label={`Put ${r.number} on the file`} disabled={!!r.problem} checked={ticked.includes(r.id)} onChange={() => flip(r.id)} />
                  </td>
                  <td>
                    <a href={`${base(companyId)}?view=${r.id}`} target="_blank" rel="noreferrer">
                      <b>{r.number}</b>
                    </a>
                    {r.sent_at && <div className="small">Sent to bank on {dmy(r.sent_at)}</div>}
                  </td>
                  <td>{dmy(r.pay_date)}</td>
                  <td>{r.supplier_name}</td>
                  <td>{r.problem ? <span className="pill bad">{r.problem}</span> : r.account}</td>
                  <td>{r.ifsc}</td>
                  <td>{r.mode_label}</td>
                  <td>{r.type_label}</td>
                  <td className="num">{money(r.amount)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <td />
                <td colSpan={7}>
                  {chosen.length} {chosen.length === 1 ? "payment" : "payments"} ticked
                </td>
                <td className="num">{money(total)}</td>
              </tr>
            </tfoot>
          </table>
        )}
        <p className="small">
          Type On File: N = NEFT (and IMPS), R = RTGS (₹2,00,000 or more), I = the supplier also banks with HDFC (transfer within the bank). After the bank pays, set each
          payment's own UTR on the payment; the mail to the supplier then opens with the Payment Advice.
          {made ? ` ${made} ${made === 1 ? "payment" : "payments"} put in a file and marked "Sent to bank".` : ""}
        </p>
        <div className="popup-actions">
          <button type="button" className="link" onClick={() => onClose(made > 0)}>
            {made ? "Done" : "Cancel"}
          </button>
          <button type="button" disabled={busy || !chosen.length || !date} onClick={make}>
            Download CSV ({chosen.length})
          </button>
        </div>
      </div>
    </div>
  );
}
