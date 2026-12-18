import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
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
 * Receivable makes a draft from ticked invoices of one customer. Served by selling/receipts.py. */

type Customer = { id: number; name: string; is_active: boolean; customer_number: string; currency?: string };
type Section = { value: string; label: string; rate: string };
type Setup = {
  customers: Customer[];
  received_in?: { id: number; name: string; cash: boolean; balance: string }[];
  modes?: { value: string; label: string }[];
  sections?: Section[];
  cash_limit?: string | null;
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
};
type Bills = { bills: OpenBill[]; total_due: string; overdue: string; advance: string; credit_limit: string; credit_term: string; salesman: string; pan: string };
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
  tds_total: string;
  total: string;
  settled: string;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  lines?: Line[];
};
/** A ticked invoice on the form: what came in, the TDS and its section. */
type Pick = { amount: string; tds: string; section: string };

const base = (companyId: number) => `#/companies/${companyId}/receipts`;
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const today = () => new Date().toISOString().slice(0, 10);
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const amt = (v: string) => (Number(v) ? money(v) : "");
const num = (v: string | undefined) => Number(v || 0);
const r2 = (v: number) => Math.round(v * 100) / 100;
/** "Print ▾": the Receipt Advice (for the customer) or our Receipt Voucher (selling/receipt_pdf.py). */
const pdf = (id: number, voucher = false, download = false) => openTab(`/api/v1/receipts/${id}/pdf/?${voucher ? "layout=voucher&" : ""}${download ? "download=1" : ""}`);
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
                  ["Amount", `₹${money(selected.total)}`],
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

function ReceivedTable({ lines, onAccount }: { lines: Line[]; onAccount: string }) {
  const sum = (k: keyof Line) => lines.reduce((n, l) => n + Number(l[k] || 0), 0);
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
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={2}>
              {lines.length} {lines.length === 1 ? "invoice" : "invoices"}
            </td>
            <td className="num">{money(sum("amount"))}</td>
            <td className="num">{money(sum("cn"))}</td>
            <td className="num">{money(sum("received_earlier"))}</td>
            <td className="num">{money(sum("received_now") + Number(onAccount || 0))}</td>
            <td className="num">{money(sum("tds"))}</td>
            <td className="num">{money(sum("still_due"))}</td>
          </tr>
        </tfoot>
      </table>
    </div>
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
  const [onAccount, setOnAccount] = useState(Number(r?.on_account ?? 0) ? String(r?.on_account) : "");
  // The ticked invoices, by key ("si-12", "ob-3"), with what came in and the TDS.
  const [picks, setPicks] = useState<Record<string, Pick>>(() =>
    Object.fromEntries((r?.lines ?? []).map((l) => [l.key, { amount: l.received_now, tds: Number(l.tds) ? l.tds : "", section: l.tds_section }])),
  );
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
  const pickCustomer = (v: string) => {
    if (v === customer) return;
    setCustomer(v);
    setPicks({});
  };
  const tick = (b: OpenBill, on: boolean) =>
    setPicks((prev) => {
      const next = { ...prev };
      if (on) next[b.key] = { amount: b.balance, tds: "", section: "" };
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
  const tdsTotal = useMemo(() => Object.values(picks).reduce((n, p) => n + num(p.tds), 0), [picks]);
  const total = r2(received + num(onAccount));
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
    const lines = order.map((k) => ({ key: k, amount: picks[k].amount || "0", tds: picks[k].tds || "0", tds_section: picks[k].section }));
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
      lines,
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
  const ready = !!customer && !!receivedIn && total + tdsTotal > 0;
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
          <Fold title="Receipt" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Date</span>
                <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
                <span className="small">The day the money reached the bank or the cash came in.</span>
              </label>
              <label>
                <span className="req">Mode</span>
                <Combobox required value={mode} onChange={setMode} options={setup?.modes ?? [{ value: "neft", label: "NEFT" }]} />
              </label>
              <label>
                <span className="req">Received In</span>
                <Combobox
                  required
                  value={receivedIn}
                  onChange={setReceivedIn}
                  options={(setup?.received_in ?? []).filter((x) => x.cash === cash).map((x) => ({ value: String(x.id), label: x.name }))}
                />
                <span className="small">{into ? `Balance ₹${money(into.balance)} today` : cash ? "Cash ledgers" : "Bank ledgers"}</span>
              </label>
              <label>
                <span className="req">Customer</span>
                <Combobox
                  required
                  value={customer}
                  onChange={pickCustomer}
                  onType={findCustomers}
                  options={[
                    ...customers.filter((c) => (c.is_active && (c.currency ?? "INR") === "INR") || String(c.id) === customer),
                    ...(r && !customers.some((c) => c.id === r.customer) ? [{ id: r.customer, name: r.customer_name, customer_number: r.customer_number }] : []),
                  ].map((c) => ({ value: String(c.id), label: c.customer_number ? `${c.name} · ${c.customer_number}` : c.name }))}
                />
              </label>
              {!cash && (
                <label>
                  <span className="req">{mode === "cheque" ? "Cheque No" : "UTR"}</span>
                  <input value={reference} maxLength={40} onChange={(e) => setReference(e.target.value)} />
                  <span className="small">From the bank statement; needed to Submit.</span>
                </label>
              )}
              {mode === "cheque" && (
                <label>
                  Cheque Date
                  <input type="date" value={chequeDate ?? ""} onChange={(e) => setChequeDate(e.target.value)} />
                </label>
              )}
              {mode === "cheque" && (
                <label>
                  Drawn On
                  <input value={drawnOn} maxLength={80} placeholder="the customer's bank" onChange={(e) => setDrawnOn(e.target.value)} />
                </label>
              )}
              <label className="wide">
                Narration
                <textarea rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
              </label>
            </div>
            {cash && setup?.cash_limit && (
              <p className={overCash ? "use-note" : "small"}>
                Cash of ₹{money(setup.cash_limit)} or more from one customer in a day is not allowed (Income-tax Act s.269ST); Submit refuses it.
              </p>
            )}
          </Fold>
          <Fold title="Invoices Received" open summary={`₹${money(String(total))}${tdsTotal ? ` + TDS ₹${money(String(r2(tdsTotal)))}` : ""}`}>
            {!customer && <p className="small">Pick the customer: its open invoices list here.</p>}
            {bills && (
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
                        <div className="small">{cash ? "in cash" : "into the bank"}</div>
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
            <p className="small">
              Balance is the invoice less credit notes and earlier receipts (with their TDS), as on Accounts Receivable; the grey line names what made each figure. Received Now
              and TDS Deducted together cannot be more than the Balance: what is not received stays on the invoice in "Left". Pick the section the customer deducted under; the
              grey line suggests the TDS from its rate on the taxable value, but type the customer's own figure. An invoice in another draft receipt says so; "Submit" checks every
              balance again, so an invoice is never settled twice.
            </p>
          </Fold>
          {draftId && <LedgerPosting url={`v1/receipts/${draftId}/ledger-posting/`} stamp={saved} />}
        </div>
        <DocSide type="receipt" id={draftId}>
          {bills && (
            <SidePanel title="Customer">
              <SideRows
                rows={[
                  ["Total Due", `₹${money(bills.total_due)}`],
                  ["Overdue", `₹${money(bills.overdue)}`],
                  ["Advance On Account", `₹${money(bills.advance)}`],
                  ["Credit Limit", Number(bills.credit_limit) ? `₹${money(bills.credit_limit)}` : ""],
                  ["Credit Term", bills.credit_term],
                  ["Salesman", bills.salesman],
                  ["PAN", bills.pan],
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

function ReceiptView({ companyId, id, can, owner }: { companyId: number; id: number; can: (p: string) => boolean; owner: boolean }) {
  const [r, setR] = useState<Receipt | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [mailing, setMailing] = useState(false);
  const [sentTo, setSentTo] = useState("");
  const [files, setFiles] = useState(0);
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
              <span className="tag">{r.mode_label}</span>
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
              pdf={`/api/v1/receipts/${r.id}/pdf/`}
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
                  ["Received In", r.received_in_name],
                  ["Mode", r.mode_label],
                  [r.mode === "cheque" ? "Cheque No" : "UTR", r.reference],
                  ["Cheque Date", showDate(r.cheque_date)],
                  ["Drawn On", r.drawn_on],
                  ["Amount", `₹${money(r.total)}`],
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
            </dl>
          </Fold>
          <Fold title="Invoices Received" open summary={`₹${money(r.total)}`}>
            <ReceivedTable lines={r.lines ?? []} onAccount={r.on_account} />
          </Fold>
          <LedgerPosting url={`v1/receipts/${r.id}/ledger-posting/`} stamp={r.status} />
          <Connections companyId={companyId} kind="receipt" id={r.id} stamp={r.status} />
        </div>
        <DocSide type="receipt" id={r.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="receipt" id={r.id} stamp={JSON.stringify(r) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
