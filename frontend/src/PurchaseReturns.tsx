import { ItemLink } from "./ItemLink";
import { FormEvent, Fragment, useCallback, useEffect, useState } from "react";
import { BatchLink } from "./BatchLink";
import { useTransporterSearch } from "./Shipments";
import { StockEntries } from "./StockEntries";
import { api, type SignedIn } from "./api";
import { DocSide, keptDraft } from "./Attachments";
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
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { EntriesBox, Totals, type Entry } from "./PurchaseInvoices";
import { useReturns } from "./Refresh";
import { useKept } from "./Keep";
import { Connections, draftOr, openDraft, useSavedDrafts } from "./Connections";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Purchase > Purchase Return (Sidharth, 2026-11-15, preview 74): goods sent back
 * to the supplier against a goods receipt. Submit takes them out of the bin they were put
 * in and out of "Goods Received but Bills not Received"; the supplier's account is touched
 * only by the Debit Note made once the bill is in. Served by buying/returns.py. */

type Bag = { id: number; number: string; label: string; left: string; text: string };
type Pick = { key: number; bag: string; qty: string };
let pickKey = 1;
type Line = {
  id?: number;
  receipt_line: number;
  item: number;
  item_name: string;
  item_number?: string;
  hsn: string;
  unit_name: string;
  location: number;
  location_name: string;
  batch: number | null;
  batch_number: string;
  on_hand?: string;
  /** Bags of THIS receipt still in that bin and batch (only they can go back, Sidharth 2026-12-08). */
  bags?: Bag[];
  package?: number | null;
  package_number?: string;
  /** The form's picks of those bags: which bag and how much of it goes back. */
  picks?: Pick[];
  received_qty: string;
  returned_before: string;
  returnable?: string;
  receipt_rate: string;
  receipt_value: string;
  billed: boolean;
  qty: string;
  value?: string;
  debited_qty?: string;
  /** GST on the goods going back (Sidharth 2026-12-09): at the bill's rate and GST when
   * billed, else the order's. Shown only; the Debit Note reverses the input GST. */
  gst_bill_rate: string;
  gst_rate: string;
  gst_interstate: boolean;
  taxable?: string;
  gst_amount?: string;
};
type Return = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  supplier: number;
  supplier_name: string;
  branch_name: string;
  receipt: number;
  receipt_number: string;
  receipt_date: string;
  challan_no: string;
  return_date: string;
  reason: string;
  reason_label: string;
  transporter: number | null;
  transporter_name: string;
  lr_no: string;
  vehicle_no: string;
  eway_bill_no: string;
  notes: string;
  value: string;
  taxable_total?: string;
  cgst_total?: string;
  sgst_total?: string;
  igst_total?: string;
  total_with_gst?: string;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  lines?: Line[];
  to_debit?: boolean;
  /** Is a debit note still due (Sidharth, 2026-11-26, preview 107)? Blank unless submitted. */
  debit_state?: "" | "pending" | "part" | "done" | "waiting" | "not_needed";
  debit_label?: string;
  debit_notes?: string;
  entries?: Entry[];
};
type DraftFrom = {
  receipt: number;
  receipt_number: string;
  receipt_date: string;
  challan_no: string;
  supplier_name: string;
  branch_name: string;
  transporter: number | null;
  vehicle_no: string;
  lines: Line[];
};
const GST_NOTE =
  "Taxable and GST are at the supplier's bill rate (the order's rate until billed), as printed on the Return Challan and needed for the e-way bill. " +
  "This return posts no GST; the Debit Note reverses the input GST.";

type Returnable = { id: number; number: string; receipt_date: string; supplier_name: string; challan_no: string };

const REASONS = [
  { value: "damaged", label: "Damaged in transit" },
  { value: "short", label: "Short supplied" },
  { value: "quality", label: "Quality rejected" },
  { value: "wrong", label: "Wrong item" },
  { value: "other", label: "Other" },
];

const base = (companyId: number) => `#/companies/${companyId}/purchase-returns`;
const showDate = (iso: string | null) => (iso ? longDate(iso) : "");
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const num = (v: string | undefined) => Number(v) || 0;
const r2 = (n: number) => Math.round(n * 100) / 100;
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const today = () => new Date().toISOString().slice(0, 10);
const placeKey = (l: { receipt_line: number; location: number; batch: number | null }) => `${l.receipt_line}-${l.location}-${l.batch ?? ""}`;
const receiptLabel = (r: { number: string; receipt_date: string; challan_no: string }) =>
  [r.number, showDate(r.receipt_date), r.challan_no ? `Challan ${r.challan_no}` : ""].filter(Boolean).join(" · ");
/** "Print ▾": the return challan as a PDF made on the server (buying/purchase_prints.py), in the
 * one print tab or downloaded; a new entry prints once it is saved. */
const pdf = (id: number, download = false, office = false) => openTab(`/api/v1/purchase-returns/${id}/pdf/${download ? "?download=1" : office ? "?layout=office" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Return Challan", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Office Copy (with postings)", onClick: () => id && pdf(id, false, true), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function PurchaseReturnsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  // Goods go back through the stores or purchase: either role's right will do (as for receipts).
  const can = (p: string) => session.permissions.includes(`purchase.${p}`) || session.permissions.includes(`stock.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <ReturnFormTab companyId={companyId} form={form} canSubmit={can("submit")} />;
  if (view > 0) return <ReturnView companyId={companyId} id={view} can={can} canDebit={session.permissions.includes("purchase.create")} />;
  return <ReturnList companyId={companyId} canCreate={can("create")} canDebit={session.permissions.includes("purchase.create")} />;
}

// The list ----------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
  { value: "debit_pending", label: "Debit Note Pending" },
];
const debitPill = (state?: string) => (state === "pending" || state === "part" ? "pill warn" : state === "done" ? "pill on" : "pill");
const debitText = (r: Return) => [r.debit_label, r.debit_notes].filter(Boolean).join(" ");
const COLUMNS: Column<Return>[] = [
  { key: "number", label: "Return No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Return Date", standard: true, nowrap: true, text: (r) => `${shortDate(r.return_date)} ${showDate(r.return_date)}`, cell: (r) => shortDate(r.return_date) },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "receipt", label: "Goods Receipt", standard: true, nowrap: true, text: (r) => r.receipt_number, cell: (r) => r.receipt_number },
  { key: "reason", label: "Reason", standard: true, text: (r) => r.reason_label, cell: (r) => r.reason_label },
  { key: "value", label: "Value ₹", standard: true, num: true, text: (r) => `${r.value} ${money(r.value)}`, total: (r) => Number(r.value), cell: (r) => money(r.value) },
  {
    key: "debit",
    label: "Debit Note",
    standard: true,
    sort: false,
    text: debitText,
    cell: (r) => (
      <>
        {r.debit_label && <span className={debitPill(r.debit_state)}>{r.debit_label}</span>}
        {r.debit_notes && <span className="small"> {r.debit_notes}</span>}
      </>
    ),
  },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function ReturnList({ companyId, canCreate, canDebit }: { companyId: number; canCreate: boolean; canDebit: boolean }) {
  const [view, setView] = useKept("PurchaseReturns.view", () => listStart("submitted").view);
  // 25 a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<Return>({
    name: "PurchaseReturns",
    list: "purchase-returns",
    url: `v1/companies/${companyId}/purchase-returns/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("PurchaseReturns.selectedId", null);
  useCreated("purchase_return_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const selectedDrafts = useSavedDrafts(companyId, "purchase_return", selected?.status === "submitted" ? selected.id : null);
  const printing = usePrintMenu({ title: `Purchase returns: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Purchase Return"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "return" : "returns"}`}
        actions={
          <>
            {canCreate && (
              <button
                type="button"
                className="secondary"
                disabled={selected?.status !== "draft"}
                title={selected ? (selected.status === "draft" ? "" : "Only a draft can be changed") : "Click a draft return first"}
                onClick={() => selected && openTab(`${base(companyId)}?form=${selected.id}`)}
              >
                Edit
              </button>
            )}
            {canCreate && <button onClick={() => openTab(`${base(companyId)}?form=new`)}>New purchase return</button>}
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
                    No purchase returns match.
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
            <PagedTotalRow shown={columns.shown} data={list.data} show={(n) => money(String(n))} />
          </table>
          <Pager data={list.data} noun="returns" onPage={list.setPage} />
          {shown.length > 0 && (
            <p className="small no-print">Click a return to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>
          )}
        </div>
        {selected && (
          <div className="side-col" aria-label="Return details">
            <SidePanel title={selected.number || "Draft return"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Supplier", selected.supplier_name],
                  ["Goods Receipt", selected.receipt_number],
                  ["Return Date", showDate(selected.return_date)],
                  ["Reason", selected.reason_label],
                  ["Value", `₹${money(selected.value)}`],
                  ["Debit Note", debitText(selected)],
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
                {selectedDrafts.debit_note ? (
                  <button type="button" className="link" title="A debit note is already saved as a draft: open it to finish and Submit" onClick={() => openDraft(companyId, selectedDrafts.debit_note)}>
                    Open Saved Draft
                  </button>
                ) : (
                  canDebit &&
                  (selected.debit_state === "pending" || selected.debit_state === "part") && (
                    <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/debit-notes?form=new&return=${selected.id}`)}>
                      Make Debit Note
                    </button>
                  )
                )}
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="purchase_return" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------

function ReturnFormTab({ companyId, form, canSubmit }: { companyId: number; form: string; canSubmit: boolean }) {
  const [ret, setRet] = useState<Return | null>(null);
  const [from, setFrom] = useState<DraftFrom | null>(null);
  const [error, setError] = useState<unknown>("");
  const receipt = hashParam("receipt");
  useEffect(() => {
    if (form !== "new") {
      api<Return>(`v1/purchase-returns/${Number(form)}/`).then((r) => {
        setRet(r);
        return api<DraftFrom>(`v1/companies/${companyId}/purchase-returns/draft-from/?receipt=${r.receipt}`).then(setFrom);
      }, setError).catch(setError);
      return;
    }
    if (receipt) api<DraftFrom>(`v1/companies/${companyId}/purchase-returns/draft-from/?receipt=${receipt}`).then(setFrom, setError);
  }, [companyId, form, receipt]);
  const title = form === "new" ? "New Purchase Return" : "Edit Purchase Return";
  const shell = (note?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: "Entry › Purchase › Purchase Return", href: base(companyId) }]} />
      <ErrorNote error={note} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && (!ret || !from)) return shell();
  if (receipt && !from) return shell();
  if (ret && ret.status !== "draft") return shell("A submitted return cannot be changed. Cancel it and make a new one.");
  return <ReturnForm companyId={companyId} title={title} ret={ret} from={from} canSubmit={canSubmit} />;
}

/** The receipt's rows (one per bin and batch), with the draft's own quantities filled in. */
/** A bin holding this receipt's bags returns bag by bag: its qty is the sum of its picks. */
const bagged = (l: Line) => (l.bags?.length ?? 0) > 0;
const pickedQty = (l: Line) => String(Math.round((l.picks ?? []).reduce((s, p) => s + num(p.qty), 0) * 1e6) / 1e6);
function mergeLines(from: DraftFrom | null, ret: Return | null): Line[] {
  const saved = ret?.lines ?? [];
  return (from?.lines ?? []).map((l) => {
    const here = saved.filter((x) => placeKey(x) === placeKey(l));
    if (!bagged(l)) return { ...l, qty: here[0]?.qty ?? "0" };
    const picks = here.filter((x) => x.package).map((x) => ({ key: pickKey++, bag: String(x.package), qty: x.qty }));
    const line = { ...l, picks };
    return { ...line, qty: pickedQty(line) };
  });
}

function ReturnForm(props: { companyId: number; title: string; ret: Return | null; from: DraftFrom | null; canSubmit: boolean }) {
  const { companyId, ret } = props;
  const [from, setFrom] = useState<DraftFrom | null>(props.from);
  const [receipts, setReceipts] = useState<Returnable[]>([]);
  const [receipt, setReceipt] = useState(String(ret?.receipt ?? props.from?.receipt ?? ""));
  const [returnDate, setReturnDate] = useState(ret?.return_date ?? today());
  const [reason, setReason] = useState(ret?.reason ?? "damaged");
  const [transporter, setTransporter] = useState(String(ret?.transporter ?? props.from?.transporter ?? ""));
  // Transporters come from the server as the person types (useTransporterSearch), never all at once.
  const { transporters, onType: findTransporters } = useTransporterSearch(companyId, [transporter]);
  const [lrNo, setLrNo] = useState(ret?.lr_no ?? "");
  const [vehicleNo, setVehicleNo] = useState(ret?.vehicle_no ?? props.from?.vehicle_no ?? "");
  const [ewayNo, setEwayNo] = useState(ret?.eway_bill_no ?? "");
  const [notes, setNotes] = useState(ret?.notes ?? "");
  const [lines, setLines] = useState<Line[]>(() => mergeLines(props.from, ret));
  const [saved, setSaved] = useState<Return | null>(ret);
  const [draftId, setDraftId] = useState<number | null>(ret?.id ?? null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [savedAt, setSavedAt] = useState("");

  const visits = useReturns(); // lists load again on coming back to this tab (Refresh.ts)
  useEffect(() => {
    api<Returnable[]>(`v1/companies/${companyId}/purchase-returns/returnable/`).then(setReceipts, () => setReceipts([]));
  }, [companyId, visits]);

  const pickReceipt = async (v: string) => {
    setReceipt(v);
    setError("");
    if (!v) {
      setFrom(null);
      setLines([]);
      return;
    }
    try {
      const got = await api<DraftFrom>(`v1/companies/${companyId}/purchase-returns/draft-from/?receipt=${v}`);
      setFrom(got);
      setLines(got.lines);
      setTransporter(String(got.transporter ?? ""));
      setVehicleNo(got.vehicle_no);
    } catch (err) {
      setError(err);
    }
  };
  const changeLine = (i: number, qty: string) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, qty } : l)));
  const changePicks = (i: number, picks: Pick[]) => setLines((ls) => ls.map((l, n) => (n === i ? { ...l, picks, qty: pickedQty({ ...l, picks }) } : l)));
  // At the receipt's own value per unit, as the server works it out.
  const value = (l: Line) => (num(l.received_qty) ? r2((num(l.qty) * num(l.receipt_value)) / num(l.received_qty)) : 0);
  const total = r2(lines.reduce((s, l) => s + value(l), 0));
  // GST on what goes back, as the server works it out (shown only, never posted here).
  const gst = lines.map((l) => {
    const taxable = r2(num(l.qty) * num(l.gst_bill_rate));
    const tax = r2((taxable * num(l.gst_rate)) / 100);
    const c = l.gst_interstate ? 0 : r2(tax / 2);
    return { taxable, tax, c, s: l.gst_interstate ? 0 : r2(tax - c), i: l.gst_interstate ? tax : 0 };
  });
  const gstSum = (k: "taxable" | "tax" | "c" | "s" | "i") => r2(gst.reduce((s, x) => s + x[k], 0));

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      receipt: Number(receipt) || 0,
      return_date: returnDate || null,
      reason,
      transporter: transporter ? Number(transporter) : null,
      lr_no: lrNo,
      vehicle_no: vehicleNo,
      eway_bill_no: ewayNo,
      notes,
      lines: lines.flatMap((l) =>
        bagged(l)
          ? (l.picks ?? []).filter((p) => num(p.qty) > 0).map((p) => ({ receipt_line: l.receipt_line, location: l.location, batch: l.batch, package: Number(p.bag) || null, qty: p.qty }))
          : num(l.qty) > 0
            ? [{ receipt_line: l.receipt_line, location: l.location, batch: l.batch, qty: l.qty }]
            : [],
      ),
      submit,
    };
    try {
      const done = draftId
        ? await api<Return>(`v1/purchase-returns/${draftId}/`, body, "PATCH")
        : await api<Return>(`v1/companies/${companyId}/purchase-returns/`, body);
      announceSaved("purchase_return_saved", { id: done.id, name: done.number || "Draft" });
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
  const receiptOptions = [
    ...receipts,
    ...(from && !receipts.some((r) => r.id === from.receipt) ? [{ id: from.receipt, number: from.receipt_number, receipt_date: from.receipt_date, challan_no: from.challan_no, supplier_name: from.supplier_name }] : []),
  ].map((r) => ({ value: String(r.id), label: `${receiptLabel(r)} · ${r.supplier_name}` }));

  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !ret ? "Edit Purchase Return" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : from ? `From goods receipt ${from.receipt_number}` : undefined}
        crumbs={[{ label: "Entry › Purchase › Purchase Return", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="pret-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy}>
              Save
            </button>
            {props.canSubmit && (
              <button type="button" disabled={busy} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="pret-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{from?.supplier_name ?? "Pick a goods receipt"}</p>
            <p className="item-sub">
              <b>{ret?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {from && <span className="tag">{from.branch_name}</span>}
              {from && <span className="tag">Against {from.receipt_number}</span>}
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Return Details" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Supplier</span>
                <input value={from?.supplier_name ?? ""} readOnly placeholder="Comes from the goods receipt" />
              </label>
              <label>
                <span className="req">Return Date</span>
                <input type="date" value={returnDate} onChange={(e) => setReturnDate(e.target.value)} />
              </label>
              <label>
                <span className="req">Goods Receipt</span>
                <Combobox required value={receipt} onChange={pickReceipt} options={receiptOptions} />
              </label>
              <label>
                <span className="req">Reason</span>
                <Combobox required value={reason} onChange={(v) => setReason(v || "damaged")} options={REASONS} />
              </label>
              <label>
                Transporter
                <Combobox create={canAddMasters() ? creatable("courier_account", `companies/${companyId}/couriers`, () => undefined) : undefined} value={transporter} onChange={setTransporter} empty="By Supplier" onType={findTransporters} options={transporters.filter((t) => t.is_active || String(t.id) === transporter).map((t) => ({ value: String(t.id), label: t.name }))} />
              </label>
              <label>
                Vehicle No
                <input value={vehicleNo} maxLength={20} onChange={(e) => setVehicleNo(e.target.value)} />
              </label>
              <label>
                LR / Docket No
                <input value={lrNo} maxLength={40} onChange={(e) => setLrNo(e.target.value)} />
              </label>
              <label>
                E-way Bill No
                <input value={ewayNo} maxLength={20} onChange={(e) => setEwayNo(e.target.value)} />
                <span className="small">Needed only above ₹50,000 of goods</span>
              </label>
            </div>
          </Fold>
          <Fold title="Items Going Back" open summary={total ? `₹${money(String(total))}` : ""}>
            {lines.length === 0 ? (
              <p className="small">Pick the goods receipt, or open this from a Goods Receipt's "Create ▾".</p>
            ) : (
              <>
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Item</th>
                        <th>Batch</th>
                        <th>From Bin</th>
                        <th className="num">Received</th>
                        <th className="num">Returned Before</th>
                        <th className="num">Return Qty</th>
                        <th>Unit</th>
                        <th className="num">Receipt Rate</th>
                        <th className="num">Value ₹</th>
                        <th className="num">Bill Rate</th>
                        <th className="num">Taxable ₹</th>
                        <th className="num">GST %</th>
                        <th className="num">GST ₹</th>
                      </tr>
                    </thead>
                    <tbody>
                      {lines.map((l, i) => (
                        <Fragment key={placeKey(l)}>
                        <tr>
                          <td>{i + 1}</td>
                          <td className="po-item">
                            <ItemLink id={l.item} name={l.item_name} newTab />
                            <span className="small">
                              {l.item_number && `${l.item_number} · `}HSN {l.hsn}
                              {num(l.qty) > 0 && !l.billed && " · not billed yet: the bill will need a Debit Note for what goes back"}
                            </span>
                          </td>
                          <td>{l.batch_number ? <BatchLink id={l.batch} number={l.batch_number} newTab /> : "—"}</td>
                          <td>
                            {l.location_name}
                            {l.on_hand !== undefined && <span className="small"> ({Number(l.on_hand)} there now)</span>}
                          </td>
                          <td className="num">{Number(l.received_qty)}</td>
                          <td className="num">{Number(l.returned_before)}</td>
                          <td className="num">
                            {bagged(l) ? <b>{Number(l.qty)}</b> : <input className="num-in" inputMode="decimal" value={l.qty} onChange={(e) => changeLine(i, e.target.value)} aria-label="Return quantity" />}
                          </td>
                          <td>{l.unit_name}</td>
                          <td className="num">{money(l.receipt_rate)}</td>
                          <td className="num">{money(String(value(l)))}</td>
                          <td className="num">{money(l.gst_bill_rate)}</td>
                          <td className="num">{money(String(gst[i].taxable))}</td>
                          <td className="num">{Number(l.gst_rate)}</td>
                          <td className="num">{money(String(gst[i].tax))}</td>
                        </tr>
                        {bagged(l) && (
                          <tr className="grn-put-row">
                            <td />
                            <td colSpan={13}>
                              <TakeBags line={l} onChange={(picks) => changePicks(i, picks)} />
                            </td>
                          </tr>
                        )}
                        </Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
                {gstSum("taxable") > 0 && (
                  <>
                    <Totals taxable={gstSum("taxable")} cgst={gstSum("c")} sgst={gstSum("s")} igst={gstSum("i")} roundOff={0} total={r2(gstSum("taxable") + gstSum("tax"))} />
                    <p className="small">{GST_NOTE}</p>
                  </>
                )}
                <p className="small">
                  Every line of the receipt is listed; type the quantity going back. It cannot be more than what is still in that bin. Where the bin holds bags of this receipt, pick
                  each bag going back under "Take from bins" (only this receipt's bags are offered); part of a bag may go back.
                </p>
              </>
            )}
          </Fold>
          {saved && (
            <EntriesBox entries={saved.entries ?? []} dues={[]} draft>
              <p className="small">
                The supplier's account is touched only by the Debit Note, which also reverses the input GST. Until then the ₹{money(saved.value)} waits in "Goods
                Received but Bills not Received".
              </p>
            </EntriesBox>
          )}
          <Fold title="Notes" open={!!notes}>
            <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} aria-label="Notes" />
          </Fold>
        </div>
        <DocSide type="purchase_return" id={draftId} />
      </form>
    </section>
  );
}

/** Stock Adjustment's "Take from bins": pick each bag of this receipt going back, and how much. */
function TakeBags({ line: l, onChange }: { line: Line; onChange: (picks: Pick[]) => void }) {
  const picks = l.picks ?? [];
  const bags = l.bags ?? [];
  const set = (key: number, patch: Partial<Pick>) => onChange(picks.map((p) => (p.key === key ? { ...p, ...patch } : p)));
  const count = picks.filter((p) => p.bag && num(p.qty) > 0).length;
  const missing = picks.some((p) => num(p.qty) > 0 && !p.bag);
  return (
    <div className="grn-put grn-take">
      <div className="grn-put-head">
        <b>Take from bins</b> <span className="small-inline">· pick each bag going back; for part of a bag, type how much</span>
      </div>
      {picks.length > 0 && (
        <div className="grn-put-scroll">
          <table className="grid">
            <thead>
              <tr>
                <th>Bag</th>
                <th className="num">Qty ({l.unit_name})</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {picks.map((p, n) => {
                const bag = bags.find((k) => String(k.id) === p.bag);
                const taken = new Set(picks.filter((x) => x.key !== p.key).map((x) => x.bag));
                return (
                  <tr key={p.key}>
                    <td style={{ minWidth: 260 }}>
                      <Combobox
                        value={p.bag}
                        onChange={(v) => set(p.key, { bag: v, qty: bags.find((k) => String(k.id) === v)?.left ?? p.qty })}
                        ariaLabel={`Bag ${n + 1}`}
                        placeholder="Pick the bag…"
                        options={bags.filter((k) => !taken.has(String(k.id))).map((k) => ({ value: String(k.id), label: k.text, hint: k.label }))}
                      />
                    </td>
                    <td className="num">
                      <input inputMode="decimal" aria-label={`Qty from bag ${n + 1}`} value={p.qty} onChange={(e) => set(p.key, { qty: e.target.value })} />
                      {bag && num(p.qty) > 0 && num(p.qty) < num(bag.left) && (
                        <span className="small">
                          part of the bag; {(num(bag.left) - num(p.qty)).toFixed(3)} {l.unit_name} stays in it
                        </span>
                      )}
                    </td>
                    <td>
                      <button type="button" className="link danger" title="Remove this bag" onClick={() => onChange(picks.filter((x) => x.key !== p.key))}>
                        ×
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <div className="grn-put-foot">
        <button type="button" className="link" onClick={() => onChange([...picks, { key: pickKey++, bag: "", qty: "" }])}>
          + Add bag
        </button>
        <span className={missing ? "bad-note" : "ok-note"}>
          {missing ? "Pick the bag on every row" : `${count ? "✓ " : ""}${count} ${count === 1 ? "bag" : "bags"} · ${Number(l.qty)} ${l.unit_name}`}
        </span>
      </div>
    </div>
  );
}

// The view ------------------------------------------------------------------------

function ReturnView({ companyId, id, can, canDebit }: { companyId: number; id: number; can: (p: string) => boolean; canDebit: boolean }) {
  const [ret, setRet] = useState<Return | null>(null);
  const drafts = useSavedDrafts(companyId, "purchase_return", ret?.status === "submitted" ? ret.id : null, ret);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Return>(`v1/purchase-returns/${id}/`).then(setRet, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("purchase_return_saved", (c) => {
    if (c.id === id) reload();
  });
  useCreated("debit_note_saved", reload);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Return>(`v1/purchase-returns/${id}/cancel/`, { reason });
      setRet(done);
      setCancelling(false);
      announceSaved("purchase_return_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!ret)
    return (
      <section className="page">
        <PageHeader title="Purchase Return" crumbs={[{ label: "Entry › Purchase › Purchase Return", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = ret.status === "draft";
  const lines = ret.lines ?? [];
  const notBilled = lines.some((l) => !l.billed && num(l.qty) > num(l.debited_qty));
  return (
    <section className="page">
      <PageHeader
        title={ret.number ? `Purchase Return ${ret.number}` : "Purchase Return (draft)"}
        sub={
          ret.number && ret.submitted_at
            ? `Submitted as ${ret.number} on ${showDate(ret.submitted_at.slice(0, 10))} at ${new Date(ret.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Purchase › Purchase Return", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${ret.id}`)}>
                Edit
              </button>
            )}
            {can("cancel") && ret.status !== "cancelled" && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel return
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(id)} />
            {draft && can("create") && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${ret.id}`)}>
                Open to Submit
              </button>
            )}
            {ret.status === "submitted" && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  drafts.debit_note
                    ? draftOr(companyId, drafts, "debit_note", { label: "" })
                    : {
                        label: "Debit Note",
                        disabled: !ret.to_debit || !canDebit,
                        onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&return=${ret.id}`),
                      },
                ]}
                note={
                  !canDebit
                    ? "Your role cannot make debit notes"
                    : ret.to_debit || drafts.debit_note
                      ? undefined
                      : notBilled
                        ? "Once the supplier's bill is entered. If the bill leaves these goods out, no Debit Note is needed."
                        : "Everything sent back is already debited"
                }
              />
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{ret.supplier_name}</p>
            <p className="item-sub">
              <b>{ret.number || "Number given on Submit"}</b>
              <span className={pillClass(ret.status)}>{ret.status_label}</span>
              <span className="tag">{ret.branch_name}</span>
              <span className="tag">Against {ret.receipt_number}</span>
            </p>
          </div>
          {ret.status === "cancelled" && <p className="use-note">Cancelled: {ret.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this return cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. The supplier took the goods back as they were" />
              </label>
              <p className="small">The goods come back into the bins they left and the entries are reversed.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the return
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel return
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Return Details" open>
            <dl className="kv">
              {(
                [
                  ["Supplier", ret.supplier_name],
                  ["Return Date", showDate(ret.return_date)],
                  ["Goods Receipt", receiptLabel({ number: ret.receipt_number, receipt_date: ret.receipt_date, challan_no: ret.challan_no })],
                  ["Reason", ret.reason_label],
                  ["Transporter", ret.transporter_name],
                  ["Vehicle No", ret.vehicle_no],
                  ["LR / Docket No", ret.lr_no],
                  ["E-way Bill No", ret.eway_bill_no],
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
          <Fold title="Items Going Back" open summary={`₹${money(ret.value)}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th>Batch</th>
                    <th>From Bin</th>
                    <th>Bag</th>
                    <th className="num">Qty</th>
                    <th>Unit</th>
                    <th className="num">Receipt Rate</th>
                    <th className="num">Value ₹</th>
                    <th className="num">Bill Rate</th>
                    <th className="num">Taxable ₹</th>
                    <th className="num">GST %</th>
                    <th className="num">GST ₹</th>
                    <th className="num">Debited</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr key={l.id ?? i}>
                      <td>{i + 1}</td>
                      <td className="po-item">
                        <ItemLink id={l.item} name={l.item_name} />
                        <span className="small">{l.item_number && `${l.item_number} · `}HSN {l.hsn}</span>
                      </td>
                      <td>{l.batch_number ? <BatchLink id={l.batch} number={l.batch_number} /> : "—"}</td>
                      <td>{l.location_name}</td>
                      <td>{l.package_number || "—"}</td>
                      <td className="num">{Number(l.qty)}</td>
                      <td>{l.unit_name}</td>
                      <td className="num">{money(l.receipt_rate)}</td>
                      <td className="num">{money(l.value ?? "0")}</td>
                      <td className="num">{money(l.gst_bill_rate)}</td>
                      <td className="num">{money(l.taxable ?? "0")}</td>
                      <td className="num">{Number(l.gst_rate)}</td>
                      <td className="num">{money(l.gst_amount ?? "0")}</td>
                      <td className="num">{Number(l.debited_qty ?? 0)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {Number(ret.taxable_total ?? 0) > 0 && (
              <>
                <Totals taxable={ret.taxable_total ?? 0} cgst={ret.cgst_total ?? 0} sgst={ret.sgst_total ?? 0} igst={ret.igst_total ?? 0} roundOff={0} total={ret.total_with_gst ?? 0} />
                <p className="small">{GST_NOTE}</p>
              </>
            )}
          </Fold>
          <EntriesBox entries={ret.entries ?? []} dues={[]} draft={draft} />
          {ret.notes && (
            <Fold title="Notes" open>
              <p className="pre">{ret.notes}</p>
            </Fold>
          )}
          <StockEntries companyId={companyId} kind="purchase_return" id={ret.id} stamp={ret.status} />
          <Connections companyId={companyId} kind="purchase_return" id={ret.id} stamp={ret.status} create={ret.status === "submitted" && ret.to_debit && canDebit ? { debit_note: () => openTab(`#/companies/${companyId}/debit-notes?form=new&return=${ret.id}`) } : undefined} />
        </div>
        <DocSide type="purchase_return" id={ret.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="purchase_return" id={ret.id} stamp={JSON.stringify(ret) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
