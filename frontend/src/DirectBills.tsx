import { FormEvent, useEffect, useState } from "react";
import { HoldBanner, useHold } from "./HoldBanner";
import { api, API_ROOT } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { Locked } from "./Lock";
import { money } from "./Companies";
import { announceSaved, canAddMasters, closeThisTab, creatable, ledgerPartyCreatable } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu } from "./Exchange";
import { Fold, openTab } from "./Master";
import { EntriesBox, ImportTotals, Totals, type Entry } from "./PurchaseInvoices";
import { TdsBox, type TdsInfo } from "./Tds";
import { OrderAdvancesBox, advancesBody, type AdvanceBox } from "./OrderAdvances";
import { useReturns } from "./Refresh";
import { AgainstFormBox, againstBody, draftsOf, type AgainstRow } from "./ExpenseAgainst";
import { FoldAllBoxes } from "./FoldAll";

/** Purchase Invoice of type "Without goods receipt" (Sidharth, 2026-11-16, preview 82): services
 * and goods not kept in stock. Each line picks an item, booked to the item's "Expense Account"
 * (Masters › Items), an expense ledger, booked to itself, or a fixed asset (the machine itself or
 * its freight, erection and other costs), booked straight to the asset's Asset Group ledger
 * (Sidharth, 2026-12-07, mockups/fixed-assets/2). No stock moves. A supplier with a foreign currency
 * ledger bills in it: fixed assets only (an imported machine), typed in that currency with an exchange
 * rate, no GST; its bill of entry is made from the bill. Saved through buying/direct_bills.py and
 * listed with the purchase invoices. */

export type DirectLine = {
  /** The item's GST cannot be claimed back: added to the line's ledger (Sidharth, 2026-12-24). */
  gst_not_eligible?: boolean;
  /** Goods not kept in stock: can take a debit note (2026-12-11). */
  debitable?: boolean;
  id?: number;
  item: number | null;
  ledger: number | null;
  asset?: number | null;
  name: string;
  what: string;
  description: string;
  hsn: string;
  unit: number | null;
  unit_name: string;
  qty: string;
  rate: string;
  /** A bill in a foreign currency: the line as typed in it (rate and taxable are in rupees). */
  fc_rate?: string | null;
  fc_amount?: string | null;
  taxable: string;
  gst_rate: string;
  cgst: string;
  sgst: string;
  igst: string;
  amount: string;
  booked_to_name: string;
  /** An Indian machine bought under an EPCG licence (epcg preview 5). */
  epcg_line?: number | null;
  epcg_label?: string;
  epcg_duty_saved?: string | null;
  epcg_obligation?: string | null;
  /** A purchase order line of goods never received that this line bills (2026-12-10). */
  order_line?: number | null;
  /** Or the purchase order's fixed asset line it bills (fixed-assets preview 3). */
  order_asset_line?: number | null;
  order_number?: string;
};
export type DirectBill = {
  id: number;
  number: string;
  supplier: number;
  supplier_name: string;
  branch: number;
  bill_no: string;
  bill_date: string | null;
  posting_date: string | null;
  credit_term: number | null;
  bill_total: string | null;
  notes: string;
  interstate: boolean;
  expense_lines?: DirectLine[];
  entries?: Entry[];
  dues?: { due_date: string; amount: string }[];
  total: string;
  tds?: TdsInfo;
  /** Advances against the bill's purchase orders (preview order-advances/1). */
  order_advances?: AdvanceBox | null;
  against?: AgainstRow[];
  reverse_charge?: boolean;
  reverse_charge_reason?: string;
  rcm_input_credit?: boolean;
  currency?: string;
  exchange_rate?: string | null;
  fc_bill_total?: string | null;
  fc_total?: string;
};
/** Whether a bill of these lines from this supplier is under GST reverse charge (buying/reverse_charge.py). */
type RcmSuggestion = { reverse_charge: boolean; why: string; input_credit: boolean; overseas: boolean };
type Setup = {
  suppliers: { id: number; name: string; credit_term: number | null; state_code: string; is_active: boolean; currency?: string }[];
  branches: { id: number; name: string; state_code: string; is_active: boolean }[];
};
type Lists = {
  items: { id: number; name: string; service: boolean; hsn: string; unit: number; unit_name: string; gst_rate: string | null; booked_to_name: string; reverse_charge?: string; stock_cost?: string; gst_not_eligible?: boolean }[];
  ledgers: { id: number; name: string }[];
  units: { id: number; name: string }[];
  assets?: { id: number; name: string; booked_to_name: string }[];
};
type Row = { key: number; toCome?: boolean; itemName?: string; pick: string; description: string; hsn: string; unit: string; qty: string; rate: string; gst_rate: string; epcg?: string; epcgLabel?: string; epcgSaved?: string; orderLine?: number | null; orderAssetLine?: number | null; orderNumber?: string };
type EpcgPick = { id: number; label: string; hint: string };

const base = (companyId: number) => `#/companies/${companyId}/purchase-invoices`;
const num = (v: string | null | undefined) => Number(v) || 0;
const r2 = (n: number) => Math.round(n * 100) / 100;
let nextKey = 1;
const blank = (): Row => ({ key: nextKey++, pick: "", description: "", hsn: "", unit: "", qty: "1", rate: "", gst_rate: "" });
/** "Print ▾" on every kind of purchase bill: the server's PDF (buying/invoice_pdf.py) in the
 * one print tab, or downloaded. A new bill prints once it is saved. */
export const billPdf = (id: number, download = false) => openTab(`${API_ROOT}/v1/purchase-invoices/${id}/pdf/${download ? "?download=1" : ""}`);
export const billPrintItems = (id: number | null, label = "Purchase Invoice", selfInvoice = false) => {
  const why = id ? undefined : "Save the bill first";
  return [
    { label, onClick: () => id && billPdf(id), disabled: !id, title: why },
    // A reverse charge bill of an unregistered or overseas supplier: our own Self Invoice (Sidharth, 2026-12-01).
    ...(selfInvoice ? [{ label: "Self Invoice", onClick: () => id && openTab(`${API_ROOT}/v1/purchase-invoices/${id}/self-invoice/pdf/`), disabled: !id, title: why }] : []),
    { label: "Download PDF", onClick: () => id && billPdf(id, true), disabled: !id, title: why },
  ];
};

/** The "Bill Type" picker at the top of a new purchase invoice: switching opens the other form. */
export function BillTypePicker(props: { companyId: number; direct: boolean; locked: boolean }) {
  return (
    <Field name="Bill Type" required hint={props.locked ? "Fixed once saved" : "Against goods receipts, or without goods receipt"}>
      {/* Once saved the type is fixed, but it still reads as a dropdown: arrow faded and greyed (as other locked pickers). */}
      <Locked on={props.locked}>
        <Combobox
          value={props.direct ? "direct" : "regular"}
          options={[
            { value: "regular", label: "Against goods receipts" },
            { value: "direct", label: "Without goods receipt (services, goods not kept in stock)" },
          ]}
          onChange={(v) => {
            if (props.locked || v === (props.direct ? "direct" : "regular")) return;
            window.location.hash = `${base(props.companyId)}?form=new${v === "direct" ? "&type=direct" : ""}`;
          }}
        />
      </Locked>
    </Field>
  );
}

export function DirectFormTab(props: { companyId: number; bill?: DirectBill; canSubmit: boolean }) {
  const { companyId, bill } = props;
  const [setup, setSetup] = useState<Setup | null>(null);
  const [lists, setLists] = useState<Lists | null>(null);
  const [terms, setTerms] = useState<{ id: number; name: string }[]>([]);
  const visits = useReturns(); // lists load again on coming back to this tab (Refresh.ts)
  useEffect(() => {
    api<Setup>(`v1/companies/${companyId}/purchase-orders/setup/?search=1`).then(setSetup, () => setSetup(null));
    api<Lists>(`v1/companies/${companyId}/direct-bills/setup/`).then(setLists, () => setLists(null));
    api<{ id: number; name: string }[]>("v1/credit-terms/").then(setTerms, () => setTerms([]));
  }, [companyId, visits]);
  const [supplier, setSupplier] = useState(String(bill?.supplier ?? ""));
  const hold = useHold(companyId, supplier);
  // Suppliers come from the server as the person types (ItemSearch.ts), never all at once.
  const { items: suppliers, onType: findSuppliers } = useItemSearch<Setup["suppliers"][number]>(
    `v1/companies/${companyId}/purchase-orders/setup/`,
    [supplier],
    visits,
    (a) => (a as Setup).suppliers,
  );
  const [branch, setBranch] = useState(String(bill?.branch ?? ""));
  const [billNo, setBillNo] = useState(bill?.bill_no ?? "");
  const [billDate, setBillDate] = useState(bill?.bill_date ?? "");
  const [postingDate, setPostingDate] = useState(bill?.posting_date ?? "");
  const [postingTouched, setPostingTouched] = useState(!!bill?.posting_date && bill.posting_date !== bill.bill_date);
  const [term, setTerm] = useState(String(bill?.credit_term ?? ""));
  const [billTotal, setBillTotal] = useState((bill?.currency && bill.currency !== "INR" ? bill.fc_bill_total : bill?.bill_total) ?? "");
  const [xr, setXr] = useState(bill?.exchange_rate ?? "");
  const [notes, setNotes] = useState(bill?.notes ?? "");
  // Reverse charge: "" follows the items and supplier; "yes"/"no" is the person's own choice (with a reason).
  const [rcmChoice, setRcmChoice] = useState(bill?.reverse_charge_reason ? (bill.reverse_charge ? "yes" : "no") : "");
  const [rcmReason, setRcmReason] = useState(bill?.reverse_charge_reason ?? "");
  const [creditChoice, setCreditChoice] = useState(bill ? (bill.rcm_input_credit === false ? "no" : "yes") : "");
  const [suggest, setSuggest] = useState<RcmSuggestion | null>(null);
  const [rows, setRows] = useState<Row[]>(() =>
    bill?.expense_lines?.length
      ? bill.expense_lines.map((l) => ({
          key: nextKey++,
          pick: l.item ? `item:${l.item}` : l.asset ? `asset:${l.asset}` : `ledger:${l.ledger}`,
          description: l.description,
          hsn: l.hsn,
          unit: l.unit ? String(l.unit) : "",
          qty: l.qty,
          rate: l.fc_rate ?? l.rate,
          gst_rate: l.gst_rate,
          epcg: l.epcg_line ? String(l.epcg_line) : "",
          epcgLabel: l.epcg_label ?? "",
          epcgSaved: l.epcg_duty_saved ?? "",
          orderLine: l.order_line ?? null,
          orderAssetLine: l.order_asset_line ?? null,
          orderNumber: l.order_number ?? "",
          // Goods kept in stock billed before they come (2026-12-11): tied to the order line.
          toCome: l.what === "Goods to come",
          itemName: l.name,
        }))
      : [blank()],
  );
  const [against, setAgainst] = useState(() => draftsOf(bill?.against));
  const [advTyped, setAdvTyped] = useState<Record<string, string> | null>(null);
  const [saved, setSaved] = useState<DirectBill | null>(bill ?? null);
  const [draftId, setDraftId] = useState<number | null>(bill?.id ?? null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [savedAt, setSavedAt] = useState("");

  // The open EPCG licences' lines: an Indian machine may be bought under one (epcg preview 5).
  const [epcgPicks, setEpcgPicks] = useState<EpcgPick[]>([]);
  useEffect(() => {
    api<EpcgPick[]>(`v1/companies/${companyId}/epcg-licences/lines/`).then(setEpcgPicks, () => setEpcgPicks([]));
  }, [companyId]);
  useEffect(() => {
    // One branch: pick it.
    if (!branch && setup?.branches.length === 1) setBranch(String(setup.branches[0].id));
  }, [setup, branch]);
  const sup = suppliers.find((s) => String(s.id) === supplier);
  // A supplier with a foreign currency ledger bills in it: an imported fixed asset, no GST.
  const currency = (sup ? sup.currency : bill?.currency) || "INR";
  const fc = currency !== "INR";
  const br = setup?.branches.find((b) => String(b.id) === branch);
  const picked = rows.map((r) => r.pick).filter(Boolean);
  const itemIds = picked.filter((v) => v.startsWith("item:")).map((v) => v.slice(5));
  const hasLedger = picked.some((v) => v.startsWith("ledger:") || v.startsWith("asset:"));
  const askKey = `${supplier}|${itemIds.join(",")}|${hasLedger}`;
  useEffect(() => {
    if (!supplier) return setSuggest(null);
    const q = `supplier=${supplier}&items=${itemIds.join(",")}${hasLedger ? "&ledgers=1" : ""}`;
    api<RcmSuggestion>(`v1/companies/${companyId}/direct-bills/reverse-charge/?${q}`).then(setSuggest, () => setSuggest(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [companyId, askKey]);
  const suggested = suggest ? suggest.reverse_charge : bill?.reverse_charge_reason ? !bill.reverse_charge : (bill?.reverse_charge ?? false);
  const rcm = !fc && (rcmChoice ? rcmChoice === "yes" : suggested);
  const credit = creditChoice ? creditChoice === "yes" : (suggest?.input_credit ?? true);
  const pickRcm = (v: string) => {
    setRcmChoice((v === "yes") === suggested ? "" : v);
    if ((v === "yes") === suggested) setRcmReason("");
  };
  const overseas = suggest?.overseas ?? false;
  const interstate = overseas || (sup && br ? !!sup.state_code && sup.state_code !== br.state_code : (bill?.interstate ?? false));
  const changeBillDate = (v: string) => {
    setBillDate(v);
    if (!postingTouched) setPostingDate(v);
  };
  const pickSupplier = (v: string) => {
    setSupplier(v);
    const s = suppliers.find((x) => String(x.id) === v);
    if (s?.credit_term) setTerm(String(s.credit_term));
  };
  const change = (key: number, patch: Partial<Row>) => setRows((rs) => rs.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  const pickLine = (key: number, v: string) => {
    const [kind, id] = v.split(":");
    if (kind === "item") {
      const it = lists?.items.find((x) => String(x.id) === id);
      change(key, { pick: v, hsn: it?.hsn ?? "", unit: it ? String(it.unit) : "", gst_rate: it?.gst_rate ?? "", orderLine: null, orderAssetLine: null, orderNumber: "" });
    } else change(key, { pick: v, orderLine: null, orderAssetLine: null, orderNumber: "" });
  };
  const bookedTo = (r: Row) => {
    const [kind, id] = r.pick.split(":");
    if (kind === "ledger") return lists?.ledgers.find((l) => String(l.id) === id)?.name ?? "";
    if (kind === "asset") return lists?.assets?.find((x) => String(x.id) === id)?.booked_to_name ?? "";
    if (kind === "item") {
      const it = lists?.items.find((x) => String(x.id) === id);
      // Freight/CHA into the goods' cost (2026-12-12): the item's "Add to Stock Cost" decides.
      if (it?.stock_cost) return `Stock cost · ${it.stock_cost} (goods named below)`;
      const to = it?.booked_to_name || "Set its Expense Account";
      // Sidharth 2026-12-24: the item's GST cannot be claimed back, so it is added to the cost.
      return it?.gst_not_eligible ? `${to} · GST not eligible: added to cost` : to;
    }
    return "";
  };
  const loadsStock = (r: Row) => {
    const [kind, id] = r.pick.split(":");
    return kind === "item" && !!lists?.items.find((x) => String(x.id) === id)?.stock_cost;
  };

  const tax = (taxable: number, rate: number) => {
    const t = r2((taxable * rate) / 100);
    return interstate ? { c: 0, s: 0, i: t } : { c: r2(t / 2), s: r2(t - r2(t / 2)), i: 0 };
  };
  const calc = rows.map((r) => {
    const taxable = r.pick ? r2(num(r.qty) * num(r.rate)) : 0;
    const t = fc ? { c: 0, s: 0, i: 0 } : tax(taxable, num(r.gst_rate));
    return { taxable, ...t, amount: rcm ? taxable : r2(taxable + t.c + t.s + t.i) };
  });
  const taxable = r2(calc.reduce((s, x) => s + x.taxable, 0));
  const stockCost = r2(calc.reduce((s, x, n) => s + (loadsStock(rows[n]) ? x.taxable : 0), 0));
  const cgst = r2(calc.reduce((s, x) => s + x.c, 0));
  const sgst = r2(calc.reduce((s, x) => s + x.s, 0));
  const igst = r2(calc.reduce((s, x) => s + x.i, 0));
  // Under reverse charge the supplier's bill has no GST; we pay it ourselves.
  const exact = rcm ? taxable : r2(taxable + cgst + sgst + igst);
  // A foreign currency bill is not rounded.
  const ours = fc ? exact : billTotal && Math.abs(num(billTotal) - exact) < 1 ? num(billTotal) : Math.round(exact);
  const matches = billTotal !== "" && Math.abs(num(billTotal) - ours) < 0.005;

  const options = [
    ...(fc ? [] : (lists?.items ?? []).map((x) => ({ value: `item:${x.id}`, label: x.name, hint: x.service ? "· service" : "· not kept in stock" }))),
    ...(fc ? [] : (lists?.ledgers ?? []).map((l) => ({ value: `ledger:${l.id}`, label: l.name, hint: "· ledger" }))),
    ...(lists?.assets ?? []).map((x) => ({ value: `asset:${x.id}`, label: x.name, hint: "· fixed asset" })),
  ];
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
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
      exchange_rate: fc && xr ? xr : null,
      notes,
      reverse_charge: rcmChoice ? rcmChoice === "yes" : null,
      reverse_charge_reason: rcmChoice ? rcmReason : "",
      rcm_input_credit: creditChoice ? creditChoice === "yes" : null,
      ...advancesBody(saved?.order_advances, advTyped),
      lines: rows
        .filter((r) => r.pick)
        .map((r) => {
          const [kind, id] = r.pick.split(":");
          return {
            item: kind === "item" ? Number(id) : null,
            ledger: kind === "ledger" ? Number(id) : null,
            asset: kind === "asset" ? Number(id) : null,
            description: r.description,
            hsn: r.hsn,
            unit: r.unit ? Number(r.unit) : null,
            qty: r.qty || "0",
            rate: r.rate || "0",
            gst_rate: r.gst_rate || "0",
            epcg_line: kind === "asset" && !fc && r.epcg ? Number(r.epcg) : null,
            epcg_duty_saved: kind === "asset" && !fc && r.epcg ? r.epcgSaved || null : null,
            order_line: kind === "item" && r.orderLine ? r.orderLine : null,
            order_asset_line: kind === "asset" && r.orderAssetLine ? r.orderAssetLine : null,
          };
        }),
      against: againstBody(against),
      submit,
    };
    try {
      const done = draftId ? await api<DirectBill>(`v1/direct-bills/${draftId}/`, body, "PATCH") : await api<DirectBill>(`v1/companies/${companyId}/direct-bills/`, body);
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
        title={draftId ? "Edit Purchase Invoice" : "New Purchase Invoice"}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Without goods receipt · services and goods not kept in stock"}
        crumbs={[{ label: "Entry › Purchase › Purchase Invoice", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={billPrintItems(draftId)} />
            <button type="submit" form="direct-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy}>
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
      <form id="direct-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{sup?.name ?? bill?.supplier_name ?? "Pick a supplier"}</p>
            <p className="item-sub">
              <b>{bill?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              <span className="tag">Without goods receipt</span>
              {fc && <span className="tag">Import · {currency}</span>}
            </p>
          </div>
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
                  options={[
                    ...suppliers.filter((s) => s.is_active || String(s.id) === supplier),
                    ...(bill && !suppliers.some((s) => s.id === bill.supplier) ? [{ id: bill.supplier, name: bill.supplier_name }] : []),
                  ].map((s) => ({ value: String(s.id), label: s.name }))}
                />
              </Field>
              <BillTypePicker companyId={companyId} direct locked={!!draftId} />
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
                <Combobox
                  required
                  value={branch}
                  onChange={setBranch}
                  options={(setup?.branches ?? []).filter((b) => b.is_active || String(b.id) === branch).map((b) => ({ value: String(b.id), label: b.name }))}
                />
              </Field>
              <Field name="Credit Term" hint="From the supplier; due dates count from the bill date">
                <Combobox create={canAddMasters() ? creatable("credit_term", "credit-terms", () => undefined) : undefined} value={term} onChange={setTerm} empty="Due on the bill date" options={terms.map((t) => ({ value: String(t.id), label: t.name }))} />
              </Field>
              <Field
                name={`Bill Total ${fc ? currency : "₹"}`}
                required
                hint={fc ? "The grand total printed on the bill, in the supplier's currency" : "The grand total printed on the bill"}
                note={
                  <>
                    {billTotal !== "" && (
                      <span className={matches ? "small ok-note" : "small bad-note"}>
                        {matches
                          ? "✓ Matches our total"
                          : `Our total is ${fc ? `${currency} ` : "₹"}${money(String(ours))}; difference ${fc ? `${currency} ` : "₹"}${money(String(r2(num(billTotal) - ours)))}`}
                      </span>
                    )}
                    {rcm && <span className="small">No GST on a reverse charge bill</span>}
                  </>
                }
              >
                <input inputMode="decimal" value={billTotal} onChange={(e) => setBillTotal(e.target.value)} />
              </Field>
              {fc && (
                <Field name="Rate" required hint={`Rupees per ${currency}. No GST: import IGST and duty are paid on the bill of entry made from this bill`}>
                  <input inputMode="decimal" value={xr} onChange={(e) => setXr(e.target.value)} placeholder={`Rupees per ${currency}`} />
                </Field>
              )}
              {!fc && (
                <Field
                  name="RCM"
                  hint="Reverse charge: when Yes, we pay the GST"
                  note={
                    <span className="small">
                      {rcmChoice
                        ? `Changed by you; the items and supplier say ${suggested ? "Yes" : "No"}.`
                        : suggest?.why || "Set by the items and supplier (Masters › Items, Masters › Parties)."}
                    </span>
                  }
                >
                  <Combobox
                    value={rcm ? "yes" : "no"}
                    onChange={pickRcm}
                    options={[
                      { value: "no", label: "No" },
                      { value: "yes", label: "Yes: we pay the GST" },
                    ]}
                  />
                </Field>
              )}
              {!fc && rcmChoice && (
                <Field name="Reason" required span={2} hint="Why the reverse charge was changed; shown on the bill and in Activity">
                  <input value={rcmReason} maxLength={200} onChange={(e) => setRcmReason(e.target.value)} placeholder="e.g. The advocate firm charges GST itself" />
                </Field>
              )}
              {rcm && (
                <Field name="Input Credit" note={<span className="small">{credit ? "The GST we pay is taken back as input credit" : "The GST we pay is added to each line's ledger"}</span>}>
                  <Combobox
                    value={credit ? "yes" : "no"}
                    onChange={setCreditChoice}
                    options={[
                      { value: "yes", label: "Can be claimed" },
                      { value: "no", label: "Cannot be claimed (add to cost)" },
                    ]}
                  />
                </Field>
              )}
            </Fields>
          </Fold>
          <Fold title="Items and Services" open summary={`${rows.filter((r) => r.pick).length} lines`}>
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
                    <th className="num">Rate{fc ? ` ${currency}` : ""}</th>
                    <th className="num">{fc ? `Amount ${currency}` : "Taxable ₹"}</th>
                    {!fc && <th className="num">GST %</th>}
                    {!fc && <th className="num">{rcm ? "GST We Pay ₹" : "GST ₹"}</th>}
                    <th>Booked To</th>
                    <th className="no-print" />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => {
                    const isItem = r.pick.startsWith("item:");
                    const epcgOptions = epcgPicks.map((p) => ({ value: String(p.id), label: p.label, hint: p.hint }));
                    if (r.epcg && !epcgOptions.some((o) => o.value === r.epcg)) epcgOptions.push({ value: r.epcg, label: r.epcgLabel ?? "", hint: "" });
                    // An Indian machine's obligation is 75% of the usual (FTP 5.07): 6 × 75% × the duty saved.
                    const epcgRow =
                      r.pick.startsWith("asset:") && !fc && epcgOptions.length > 0 ? (
                        <tr key={`${r.key}-epcg`} className="sub-row">
                          <td />
                          <td colSpan={11}>
                            <span className="licence-line-extra">
                              <span className="fact-label">EPCG Licence · S.No</span>
                              <span style={{ display: "inline-block", width: "26em", verticalAlign: "middle" }}>
                                <Combobox
                                  value={r.epcg ?? ""}
                                  onChange={(v) => change(r.key, { epcg: v, epcgLabel: epcgPicks.find((p) => String(p.id) === v)?.label ?? "" })}
                                  empty="None"
                                  options={epcgOptions}
                                  ariaLabel={`EPCG Licence ${i + 1}`}
                                />
                              </span>
                              {r.epcg && (
                                <>
                                  <span className="fact-label req">Duty Saved ₹</span>
                                  <input className="num-in" inputMode="decimal" value={r.epcgSaved ?? ""} onChange={(e) => change(r.key, { epcgSaved: e.target.value })} aria-label="Duty saved" />
                                  <span className="small">
                                    The notional customs duty saved, as on the invalidation letter. Obligation 6 × 75% = ₹{money(String(r2(num(r.epcgSaved ?? "") * 4.5)))}; GST is
                                    charged as usual.
                                  </span>
                                </>
                              )}
                            </span>
                          </td>
                        </tr>
                      ) : null;
                    return [
                      <tr key={r.key}>
                        <td>{i + 1}</td>
                        <td className="po-item">
                          {r.toCome ? (
                            <b>{r.itemName}</b>
                          ) : (
                            <Combobox value={r.pick} onChange={(v) => pickLine(r.key, v)} options={options} ariaLabel="Item, ledger or fixed asset" placeholder="Type an item, ledger or asset…" />
                          )}
                          {r.orderLine && (
                            <span className="small">
                              <span className="tag">{r.toCome ? "Goods To Come" : "Bill Only"}</span> from Purchase Order {r.orderNumber}
                            </span>
                          )}
                          {r.orderAssetLine && (
                            <span className="small">
                              <span className="tag">Fixed Asset</span> from Purchase Order {r.orderNumber}
                            </span>
                          )}
                        </td>
                        <td style={{ minWidth: 170 }}>
                          <input value={r.description} maxLength={200} onChange={(e) => change(r.key, { description: e.target.value })} aria-label="Description" />
                        </td>
                        <td>
                          {isItem ? (
                            r.hsn
                          ) : (
                            <input className="num-in" value={r.hsn} maxLength={8} onChange={(e) => change(r.key, { hsn: e.target.value })} aria-label="HSN or SAC" />
                          )}
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={r.qty} onChange={(e) => change(r.key, { qty: e.target.value })} aria-label="Quantity" />
                        </td>
                        <td style={{ minWidth: 100 }}>
                          <Combobox create={canAddMasters() ? creatable("unit", "units", () => undefined) : undefined}
                            value={r.unit}
                            empty="—"
                            onChange={(v) => change(r.key, { unit: v })}
                            options={(lists?.units ?? []).map((u) => ({ value: String(u.id), label: u.name }))}
                            ariaLabel="Unit"
                          />
                        </td>
                        <td className="num">
                          <input className="num-in" inputMode="decimal" value={r.rate} onChange={(e) => change(r.key, { rate: e.target.value })} aria-label="Rate" />
                        </td>
                        <td className="num">{money(String(calc[i].taxable))}</td>
                        {!fc && (
                          <td className="num">
                            <input className="num-in small-in" inputMode="decimal" value={r.gst_rate} onChange={(e) => change(r.key, { gst_rate: e.target.value })} aria-label="GST %" />
                          </td>
                        )}
                        {!fc && <td className="num">{money(String(r2(calc[i].c + calc[i].s + calc[i].i)))}</td>}
                        <td>{bookedTo(r)}</td>
                        <td className="no-print">
                          <button type="button" className="link danger" onClick={() => setRows(rows.length > 1 ? rows.filter((x) => x.key !== r.key) : [blank()])}>
                            Remove
                          </button>
                        </td>
                      </tr>,
                      epcgRow,
                    ];
                  })}
                </tbody>
              </table>
            </div>
            <p className="small">
              Pick an item (service, or goods not kept in stock), a ledger or a fixed asset. An item books to the "Expense Account" on its item master (shown in
              "Booked To", not changed here); a ledger books to itself; a fixed asset (the machine, or its freight, erection and other costs) books to its Asset
              Group ledger and adds to its cost. Make the asset first under Masters › Accounts › Fixed assets. No stock entry is made. Items kept in stock need a
              goods receipt first.
              {fc && ` A bill in ${currency} takes fixed assets only (an imported machine); clear it through customs with "Create ▾ › Bill of Entry" once submitted.`}
            </p>
            <p>
              <button type="button" className="link" onClick={() => setRows([...rows, blank()])}>
                Add line
              </button>
            </p>
          </Fold>
          <AgainstFormBox companyId={companyId} selfId={draftId} taxable={taxable} stockCost={stockCost} rows={against} onChange={setAgainst} />
          {fc ? (
            <Fold title="Totals" open summary={`${currency} ${money(String(ours))}${num(xr) ? ` = ₹${money(String(r2(ours * num(xr))))} at ${Number(xr)}` : ""}`}>
              <ImportTotals currency={currency} total={ours} rate={xr} rupees={num(xr) ? r2(ours * num(xr)) : ""} />
            </Fold>
          ) : (
            <Fold title="Totals" open summary={`₹${money(String(ours))}`}>
              <Totals taxable={taxable} cgst={cgst} sgst={sgst} igst={igst} roundOff={r2(ours - exact)} total={ours} rcm={rcm} />
            </Fold>
          )}
          {saved && <TdsBox<DirectBill> billId={saved.id} tds={saved.tds} total={saved.total} draft onChanged={setSaved} />}
          {saved && <OrderAdvancesBox companyId={companyId} box={saved.order_advances} typed={advTyped} onType={setAdvTyped} />}
          {saved && (
            <EntriesBox entries={saved.entries ?? []} dues={saved.dues ?? []} draft currency={saved.currency}>
              <p className="small">No stock moves and "Goods Received but Bills not Received" is not touched.</p>
            </EntriesBox>
          )}
          <Fold title="Notes" open={!!notes}>
            <Fields>
              <Field name="Note" span={3} top hint="Only for our own people">
                <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
            </Fields>
          </Fold>
        </div>
        <DocSide type="purchase_invoice" id={draftId} />
      </form>
    </section>
  );
}
