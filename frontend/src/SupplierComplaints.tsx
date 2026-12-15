import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { BatchLink } from "./BatchLink";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { PagedTotalRow, useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { People } from "./SupplierMail";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Purchase › Supplier Complaints (Sidharth, 2026-12-06, previews mockups/supplier-complaints/1-3):
 * a complaint against a submitted purchase bill, the lines with a problem, mailed to the supplier
 * ("Send to Supplier"), their replies, and how it was settled. Nothing is posted. The complaint type
 * is typed (earlier types are offered). Served by buying/complaints.py. */

type BillLine = {
  invoice_line: number;
  item: number;
  item_name: string;
  item_number: string;
  hsn: string;
  unit_name: string;
  billed_qty: string;
  rate: string;
  batches: { id: number; number: string }[];
};
type Line = BillLine & { id?: number; batch: number | null; batch_number: string; qty: string; value: string; problem: string };
type Doc = { id: number; number: string };
type Event = { id: number; kind: string; kind_label: string; answer_label: string; day: string; text: string; who: string; by_name: string; at: string };
type BillInfo = {
  invoice: number;
  invoice_number: string;
  bill_no: string;
  bill_date: string | null;
  supplier: number;
  supplier_name: string;
  receipts: Doc[];
  orders: Doc[];
};
type Complaint = BillInfo & {
  id: number;
  number: string;
  status: string;
  status_label: string;
  complaint_date: string;
  complaint_type: string;
  priority: string;
  priority_label: string;
  action_wanted: string;
  action_wanted_label: string;
  reply_by: string | null;
  description: string;
  value_affected: string;
  outcome: string;
  outcome_label: string;
  amount_recovered: string;
  debit_note: number | null;
  debit_note_number: string;
  purchase_return: number | null;
  purchase_return_number: string;
  settled_note: string;
  resolved_at: string | null;
  resolved_by_name: string;
  created_by_name: string;
  sent_at: string | null;
  sent_by_name: string;
  days_open: number | null;
  auto_remind: boolean;
  reminded_on: string | null;
  items: string;
  lines?: Line[];
  events?: Event[];
  settle_options?: { debit_notes: { id: number; number: string; taxable: string; total: string }[]; returns: Doc[] };
};
type DraftFrom = BillInfo & { bill_lines: BillLine[] };
type Bill = { id: number; label: string; supplier_name: string };

const base = (companyId: number) => `#/companies/${companyId}/supplier-complaints`;
const crumbs = (companyId: number) => [{ label: "Entry › Purchase › Supplier Complaints", href: base(companyId) }];
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const today = () => new Date().toISOString().slice(0, 10);
const timeOf = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const PILL: Record<string, string> = { draft: "pill", sent: "pill warn", replied: "pill warn", resolved: "pill on", closed: "pill" };
const PRIORITIES = [
  { value: "low", label: "Low" },
  { value: "normal", label: "Normal" },
  { value: "high", label: "High" },
];
const ACTIONS = [
  { value: "replacement", label: "Replacement" },
  { value: "debit_note", label: "Debit Note" },
  { value: "take_back", label: "Take Back Goods" },
  { value: "rate_reduction", label: "Rate Reduction" },
  { value: "explanation", label: "Explanation Only" },
];
const OUTCOMES = [
  { value: "replaced", label: "Replaced", hint: "Resolved" },
  { value: "debit_note", label: "Debit Note Made", hint: "Resolved" },
  { value: "returned", label: "Goods Returned", hint: "Resolved" },
  { value: "rate_reduced", label: "Rate Reduced", hint: "Resolved" },
  { value: "explanation", label: "Explanation Accepted", hint: "Closed" },
  { value: "rejected", label: "Rejected by Supplier", hint: "Closed" },
  { value: "written_off", label: "Written Off", hint: "Closed" },
];
const SETTLES = new Set(["replaced", "debit_note", "returned", "rate_reduced"]);
const value = (qty: string, rate: string) => Math.round(Number(qty || 0) * Number(rate || 0) * 100) / 100;
/** "Print ▾": the complaint as a PDF made on the server, the same one that is mailed. */
const pdf = (id: number, download = false) => openTab(`/api/v1/supplier-complaints/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Supplier Complaint", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function SupplierComplaintsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const can = (p: string) => session.user.is_owner || session.permissions.includes(`purchase.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} />;
  if (view > 0) return <ComplaintView companyId={companyId} id={view} can={can} />;
  return <ComplaintList companyId={companyId} canCreate={can("create")} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "open", label: "Open (Sent or Replied)" },
  { value: "draft", label: "Drafts" },
  { value: "resolved", label: "Resolved" },
  { value: "closed", label: "Closed" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Complaint>[] = [
  { key: "number", label: "No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.complaint_date)} ${showDate(r.complaint_date)}`, cell: (r) => dmy(r.complaint_date) },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "bill_no", label: "Their Invoice", standard: true, text: (r) => `${r.bill_no} ${r.invoice_number}`, cell: (r) => r.bill_no },
  { key: "type", label: "Type", standard: true, text: (r) => r.complaint_type, cell: (r) => r.complaint_type },
  { key: "items", label: "Items", standard: true, text: (r) => r.items, cell: (r) => r.items },
  { key: "value", label: "Value Affected ₹", standard: true, num: true, total: (r) => Number(r.value_affected), text: (r) => `${r.value_affected} ${money(r.value_affected)}`, cell: (r) => money(r.value_affected) },
  { key: "recovered", label: "Recovered ₹", standard: true, num: true, total: (r) => Number(r.amount_recovered), text: (r) => `${r.amount_recovered} ${money(r.amount_recovered)}`, cell: (r) => money(r.amount_recovered) },
  {
    key: "status",
    label: "Status",
    standard: true,
    text: (r) => `${r.status_label} ${r.outcome_label}`,
    cell: (r) => (
      <>
        <span className={PILL[r.status] ?? "pill"}>{r.status_label}</span>
        {r.outcome_label && <div className="small">{[r.outcome_label, r.debit_note_number && `Debit Note ${r.debit_note_number}`].filter(Boolean).join(" · ")}</div>}
      </>
    ),
  },
  {
    key: "days",
    label: "Days Open",
    standard: true,
    num: true,
    text: (r) => String(r.days_open ?? ""),
    cell: (r) => (r.days_open === null ? "" : r.reply_by && r.reply_by < today() ? <b className="late-days" title="Past the reply date">{r.days_open}</b> : r.days_open),
  },
  { key: "raised_by", label: "Raised By", standard: true, text: (r) => r.created_by_name, cell: (r) => r.created_by_name },
];

const DRILL = ["of_from", "of_to", "of_supplier", "of_type", "of_item", "of_group"];

function ComplaintList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("SupplierComplaints.view", () => listStart("open").view);
  // The complaints behind a number in Supplier Complaints Analysis or Supplier Performance.
  const drill = DRILL.map((k) => [k, hashParam(k)] as const).filter(([, v]) => v);
  const drillQuery = drill.map(([k, v]) => `&${k}=${encodeURIComponent(v ?? "")}`).join("");
  // 25 a page, searched and sorted on the server.
  const list = useEntryList<Complaint>({
    name: "SupplierComplaints",
    list: "supplier-complaints",
    url: `v1/companies/${companyId}/supplier-complaints/?view=${drill.length ? "all" : view}${drillQuery}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("SupplierComplaints.selectedId", null);
  useCreated("supplier_complaint_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Supplier complaints: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Supplier Complaints"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "complaint" : "complaints"}. Problems with a supplier's goods, against their bill, mailed to them and followed up.`}
        actions={
          <>
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New
              </button>
            )}
            {printing.menu([...printing.items, columns.item])}
          </>
        }
      />
      <ErrorNote error={list.error} />
      {printing.panel}
      {columns.panel}
      <div className={selected ? "side-layout" : "full-list"}>
        <div className="side-main">
          {drill.length > 0 && (
            <p className="use-note no-print">
              Showing only the complaints behind the number you clicked in a report.{" "}
              <a href={base(companyId)} onClick={(e) => { e.preventDefault(); openTab(base(companyId)); }}>
                Show All
              </a>
            </p>
          )}
          <div className="row filters no-print">
            {!drill.length && (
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
            )}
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
                    No supplier complaints match.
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
          <Pager data={list.data} noun="complaints" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a complaint to see it at the right (click it again to close the panel); double-click or press Enter to open it.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Complaint details">
            <SidePanel title={selected.number || "Draft complaint"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Supplier", selected.supplier_name],
                  ["Their Invoice", `${selected.bill_no} · ${dmy(selected.bill_date)}`],
                  ["Type", selected.complaint_type],
                  ["Value Affected", `₹${money(selected.value_affected)}`],
                  ["Reply Wanted By", dmy(selected.reply_by)],
                  ["Raised By", selected.created_by_name],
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
              <ChangeLog company={companyId} type="supplier_complaint" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form }: { companyId: number; form: string }) {
  const [complaint, setComplaint] = useState<Complaint | null>(null);
  const [from, setFrom] = useState<DraftFrom | null>(null);
  const [error, setError] = useState<unknown>("");
  const invoice = hashParam("invoice");
  const receipt = hashParam("receipt");
  useEffect(() => {
    if (form !== "new") {
      api<Complaint>(`v1/supplier-complaints/${Number(form)}/`).then(setComplaint, setError);
      return;
    }
    if (invoice || receipt) {
      const q = invoice ? `invoice=${invoice}` : `receipt=${receipt}`;
      api<DraftFrom>(`v1/companies/${companyId}/supplier-complaints/draft-from/?${q}`).then(setFrom, setError);
    }
  }, [companyId, form, invoice, receipt]);
  const title = form === "new" ? "New Supplier Complaint" : "Edit Supplier Complaint";
  if (error || (form !== "new" && !complaint) || ((invoice || receipt) && !from && form === "new"))
    return (
      <section className="page">
        <PageHeader title={title} crumbs={crumbs(companyId)} />
        <ErrorNote error={error} />
      </section>
    );
  if (complaint && complaint.status !== "draft")
    return (
      <section className="page">
        <PageHeader title={title} crumbs={crumbs(companyId)} />
        <ErrorNote error="A complaint already sent cannot be changed. Open it to add a note or the supplier's reply." />
      </section>
    );
  return <ComplaintForm companyId={companyId} title={title} complaint={complaint} from={from} />;
}

function useTypes(companyId: number) {
  const [types, setTypes] = useState<string[]>([]);
  useEffect(() => {
    api<string[]>(`v1/companies/${companyId}/supplier-complaints/types/`).then(setTypes, () => undefined);
  }, [companyId]);
  return types;
}

function ComplaintForm(props: { companyId: number; title: string; complaint: Complaint | null; from: DraftFrom | null }) {
  const { companyId, complaint } = props;
  const [bill, setBill] = useState<DraftFrom | null>(null);
  const [bills, setBills] = useState<Bill[]>([]);
  const [billSearch, setBillSearch] = useState("");
  const [date, setDate] = useState(complaint?.complaint_date ?? today());
  const [type, setType] = useState(complaint?.complaint_type ?? "");
  const [priority, setPriority] = useState(complaint?.priority ?? "normal");
  const [action, setAction] = useState(complaint?.action_wanted ?? "replacement");
  const [replyBy, setReplyBy] = useState(complaint?.reply_by ?? "");
  const [description, setDescription] = useState(complaint?.description ?? "");
  const [lines, setLines] = useState<Record<number, Line>>({});
  const [draftId, setDraftId] = useState<number | null>(complaint?.id ?? null);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const types = useTypes(companyId);

  // The bill: from the screen it was made from, the saved draft, or picked here.
  const loadBill = useCallback(
    (id: number, keep: Line[] = []) => {
      api<DraftFrom>(`v1/companies/${companyId}/supplier-complaints/draft-from/?invoice=${id}`).then((d) => {
        setBill(d);
        const kept: Record<number, Line> = {};
        for (const l of keep) kept[l.invoice_line] = l;
        setLines(kept);
      }, setError);
    },
    [companyId],
  );
  useEffect(() => {
    if (complaint) loadBill(complaint.invoice, complaint.lines ?? []);
    else if (props.from) setBill(props.from);
  }, [complaint, props.from, loadBill]);
  useEffect(() => {
    const t = window.setTimeout(() => {
      api<Bill[]>(`v1/companies/${companyId}/supplier-complaints/bills/?q=${encodeURIComponent(billSearch)}`).then(setBills, () => undefined);
    }, 250);
    return () => window.clearTimeout(t);
  }, [companyId, billSearch]);

  const picked = Object.values(lines);
  const total = picked.reduce((n, l) => n + value(l.qty, l.rate), 0);
  const toggle = (b: BillLine) =>
    setLines((ls) => {
      const next = { ...ls };
      if (next[b.invoice_line]) delete next[b.invoice_line];
      else next[b.invoice_line] = { ...b, batch: b.batches.length === 1 ? b.batches[0].id : null, batch_number: "", qty: "", value: "", problem: "" };
      return next;
    });
  const change = (id: number, more: Partial<Line>) => setLines((ls) => ({ ...ls, [id]: { ...ls[id], ...more } }));
  const close = () =>
    closeThisTab(() => {
      window.location.hash = draftId ? `${base(companyId)}?view=${draftId}` : base(companyId);
    });
  const save = async (open: boolean) => {
    if (!bill) return setError("Pick the purchase invoice the complaint is about.");
    setError("");
    setBusy(true);
    const body = {
      invoice: bill.invoice,
      complaint_date: date,
      complaint_type: type,
      priority,
      action_wanted: action,
      reply_by: replyBy || null,
      description,
      lines: picked.map((l) => ({ invoice_line: l.invoice_line, batch: l.batch, qty: l.qty, problem: l.problem })),
    };
    try {
      const done = draftId
        ? await api<Complaint>(`v1/supplier-complaints/${draftId}/`, body, "PATCH")
        : await api<Complaint>(`v1/companies/${companyId}/supplier-complaints/`, body);
      announceSaved("supplier_complaint_saved", { id: done.id, name: done.number || "Draft" });
      if (open) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSavedAt(timeOf(new Date().toISOString()));
    } catch (err) {
      setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    setBusy(false);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save(false);
  };
  const billOptions = [
    ...(bill && !bills.some((b) => b.id === bill.invoice)
      ? [{ value: String(bill.invoice), label: `${bill.invoice_number} · ${bill.bill_no} · ${dmy(bill.bill_date)}`, hint: bill.supplier_name }]
      : []),
    ...bills.map((b) => ({ value: String(b.id), label: b.label, hint: b.supplier_name })),
  ];
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !complaint ? "Edit Supplier Complaint" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or open it to send it to the supplier.` : "The goods with a problem, against the supplier's bill. Nothing is posted to the books."}
        crumbs={crumbs(companyId)}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="sc-form" className="secondary" disabled={busy}>
              Save
            </button>
            <button type="button" disabled={busy} onClick={() => save(true)}>
              Save and Open to Send
            </button>
          </>
        }
      />
      <form id="sc-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{bill?.supplier_name || "Supplier Complaint"}</p>
            <p className="item-sub">
              <b>{complaint?.number || "Number given when sent"}</b>
              <span className="tag">Draft</span>
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Complaint" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Purchase Invoice</span>
                <Combobox
                  ariaLabel="Purchase Invoice"
                  value={bill ? String(bill.invoice) : ""}
                  placeholder="Type our bill no, their bill no or the supplier…"
                  onType={setBillSearch}
                  options={billOptions}
                  onChange={(v) => v && loadBill(Number(v))}
                />
                {bill && (
                  <span className="small">
                    Linked: {[...bill.receipts.map((r) => r.number), ...bill.orders.map((o) => o.number)].join(", ") || "no goods receipt"}
                  </span>
                )}
              </label>
              <label>
                Supplier
                <input value={bill?.supplier_name ?? ""} readOnly placeholder="From the bill" />
              </label>
              <label>
                <span className="req">Complaint Date</span>
                <input type="date" required max="9999-12-31" value={date} onChange={(e) => setDate(e.target.value)} />
              </label>
              <label>
                <span className="req">Complaint Type</span>
                <input list="sc-types" required maxLength={80} value={type} onChange={(e) => setType(e.target.value)} placeholder="e.g. Moisture / Musty Smell" />
                <datalist id="sc-types">
                  {types.map((t) => (
                    <option key={t} value={t} />
                  ))}
                </datalist>
                <span className="small">Type anything. Types used before are offered as you type; the report counts the same words together.</span>
              </label>
              <label>
                Priority
                <Combobox ariaLabel="Priority" value={priority} onChange={setPriority} options={PRIORITIES} />
              </label>
              <label>
                <span className="req">Action Wanted</span>
                <Combobox ariaLabel="Action Wanted" value={action} onChange={setAction} options={ACTIONS} />
              </label>
              <label>
                Reply Wanted By
                <input type="date" max="9999-12-31" value={replyBy} onChange={(e) => setReplyBy(e.target.value)} />
              </label>
            </div>
          </Fold>
          <Fold title="Items Complained About" open summary={`₹${money(total)}`}>
            {!bill ? (
              <p className="small">Pick the purchase invoice first: its lines show here.</p>
            ) : bill.bill_lines.length === 0 ? (
              <p className="small">This bill has no goods lines. Describe the problem below.</p>
            ) : (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th className="no-print">Take</th>
                      <th>Item</th>
                      <th>Batch</th>
                      <th className="num">Billed Qty</th>
                      <th className="num">Affected Qty</th>
                      <th>Unit</th>
                      <th className="num">Bill Rate ₹</th>
                      <th className="num">Value Affected ₹</th>
                      <th>Problem Found</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bill.bill_lines.map((b) => {
                      const l = lines[b.invoice_line];
                      return (
                        <tr key={b.invoice_line} className={l ? undefined : "off"}>
                          <td className="no-print">
                            <input type="checkbox" aria-label={`Take ${b.item_name}`} checked={!!l} onChange={() => toggle(b)} />
                          </td>
                          <td>
                            {b.item_name}
                            <div className="small">
                              {b.item_number} · HSN {b.hsn}
                            </div>
                          </td>
                          <td>
                            {l && b.batches.length > 1 ? (
                              <Combobox
                                ariaLabel={`Batch of ${b.item_name}`}
                                value={l.batch ? String(l.batch) : ""}
                                empty="Not known"
                                onChange={(v) => change(b.invoice_line, { batch: v ? Number(v) : null })}
                                options={b.batches.map((x) => ({ value: String(x.id), label: x.number }))}
                              />
                            ) : (
                              b.batches.map((x) => x.number).join(", ")
                            )}
                          </td>
                          <td className="num">{b.billed_qty}</td>
                          <td className="num">
                            {l && <input className="num" inputMode="decimal" aria-label={`Affected qty of ${b.item_name}`} value={l.qty} onChange={(e) => change(b.invoice_line, { qty: e.target.value })} />}
                          </td>
                          <td>{b.unit_name}</td>
                          <td className="num">{money(b.rate)}</td>
                          <td className="num">{l ? money(value(l.qty, l.rate)) : ""}</td>
                          <td>{l && <input aria-label={`Problem with ${b.item_name}`} maxLength={300} value={l.problem} onChange={(e) => change(b.invoice_line, { problem: e.target.value })} placeholder="What was wrong" />}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td colSpan={7}>Total</td>
                      <td className="num">{money(total)}</td>
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
            <p className="small">Tick the lines with a problem and type the affected qty. Value Affected = Affected Qty × Bill Rate (before GST).</p>
          </Fold>
          <Fold title="Details" open>
            <label className="field">
              <span className="req">Description</span>
              <textarea rows={4} required value={description} onChange={(e) => setDescription(e.target.value)} placeholder="What was found, when and where, and what you want the supplier to do" />
            </label>
          </Fold>
        </div>
        <DocSide type="supplier_complaint" id={draftId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

type MailDraft = {
  number: string;
  mail_ready: boolean;
  from: string;
  to: { name: string; email: string; of?: string }[];
  to_options: { name: string; email: string; of?: string }[];
  cc: { name: string; email: string }[];
  cc_options: { name: string; email: string; of?: string }[];
  subject: string;
  message: string;
  signature: string;
  files: { id: number; name: string; kind: string }[];
  lines: { item_name: string; batch: string; billed: string; affected: string; problem: string }[];
  action_wanted: string;
  reply_by: string | null;
  first: boolean;
};

function SendBox({ id, again, onClose, onSent }: { id: number; again: boolean; onClose: () => void; onSent: (c: Complaint) => void }) {
  const [draft, setDraft] = useState<MailDraft | null>(null);
  const [to, setTo] = useState<MailDraft["to"]>([]);
  const [cc, setCc] = useState<MailDraft["cc"]>([]);
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [files, setFiles] = useState<Set<number>>(new Set());
  const [remind, setRemind] = useState(true);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<MailDraft>(`v1/supplier-complaints/${id}/mail/`).then((d) => {
      setDraft(d);
      setTo(d.to);
      setCc(d.cc);
      setSubject(again ? `Reminder: ${d.subject}` : d.subject);
      setMessage(again ? `This is a reminder of our complaint below, still awaiting your reply.\n\n${d.message}` : d.message);
      setFiles(new Set(d.files.map((f) => f.id)));
    }, setError);
  }, [id, again]);
  const title = again ? "Send Reminder" : "Send to Supplier";
  if (!draft)
    return (
      <Fold title={title} open>
        <ErrorNote error={error} />
      </Fold>
    );
  const greeting = draft.to_options.find((o) => o.email === to[0]?.email)?.name || "Sir/Madam";
  const send = async () => {
    setBusy(true);
    setError("");
    try {
      onSent(await api<Complaint>(`v1/supplier-complaints/${id}/mail/`, { to: to.map((p) => p.email), cc: cc.map((p) => p.email), subject, message, files: [...files], auto_remind: draft.first && !!draft.reply_by && remind }));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Fold title={title} open summary={draft.mail_ready ? `From ${draft.from}` : "Mail account not set up"}>
      {!draft.mail_ready && (
        <p className="use-note">The company's mail account is not set up yet. An Owner sets it under Admin › Company › Edit › "Mail Account". Until then use "Mark as Sent" after raising it by phone or WhatsApp.</p>
      )}
      <div className="supplier-mail">
        <div>
          <People label="To" value={to} options={draft.to_options} onChange={setTo} />
          <People label="CC" value={cc} options={draft.cc_options} onChange={setCc} />
          <label className="field">
            <span className="fact-label">Subject</span>
            <input value={subject} onChange={(e) => setSubject(e.target.value)} />
          </label>
          <div className="field">
            <span className="fact-label">Attach</span>
            <label className="mail-tick">
              <input type="checkbox" checked disabled /> Complaint PDF
            </label>
            {draft.files.map((f) => (
              <label key={f.id} className="mail-tick">
                <input
                  type="checkbox"
                  checked={files.has(f.id)}
                  onChange={() =>
                    setFiles((s) => {
                      const n = new Set(s);
                      if (n.has(f.id)) n.delete(f.id);
                      else n.add(f.id);
                      return n;
                    })
                  }
                />{" "}
                {f.name} <span className="small">({f.kind})</span>
              </label>
            ))}
            {draft.files.length === 0 && <p className="small">Add photos or a lab report in the Attachments box to send them too.</p>}
          </div>
          {draft.first && (
            <div className="field">
              <span className="fact-label">Switches</span>
              {draft.reply_by ? (
                <label className="mail-tick">
                  <input type="checkbox" checked={remind} onChange={(e) => setRemind(e.target.checked)} /> Send a reminder if no reply by {showDate(draft.reply_by)}
                </label>
              ) : (
                <p className="small">Give a "Reply Wanted By" date on the complaint to have a reminder sent automatically.</p>
              )}
            </div>
          )}
        </div>
        <div className="mail-preview">
          <span className="fact-label">The Mail (the text box can be changed)</span>
          <p>Dear {greeting},</p>
          <textarea rows={6} value={message} onChange={(e) => setMessage(e.target.value)} aria-label="Message" />
          {draft.lines.length > 0 && (
            <table className="grid mail-grid">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Batch</th>
                  <th className="num">Billed</th>
                  <th className="num">Affected</th>
                  <th>Problem Found</th>
                </tr>
              </thead>
              <tbody>
                {draft.lines.map((l, i) => (
                  <tr key={i}>
                    <td>{l.item_name}</td>
                    <td>{l.batch}</td>
                    <td className="num">{l.billed}</td>
                    <td className="num">{l.affected}</td>
                    <td>{l.problem}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <p>
            <b>Action wanted:</b> {draft.action_wanted}
          </p>
          <p>
            <span className="mail-button">Reply to this Complaint</span>
            <span className="small"> (a private link for the supplier, no sign-in needed)</span>
          </p>
          <p className="pre">Regards,{"\n" + draft.signature}</p>
        </div>
      </div>
      <ErrorNote error={error} />
      <div className="buttons">
        <button type="button" className="link" onClick={onClose}>
          Cancel
        </button>
        <button type="button" disabled={busy || !draft.mail_ready || !to.length} onClick={send}>
          {busy ? "Sending…" : "Send"}
        </button>
      </div>
    </Fold>
  );
}

type Box = "" | "send" | "remind" | "mark" | "reply" | "note" | "resolve" | "delete";

function ComplaintView({ companyId, id, can }: { companyId: number; id: number; can: (p: string) => boolean }) {
  const [c, setC] = useState<Complaint | null>(null);
  const [error, setError] = useState<unknown>("");
  const [box, setBox] = useState<Box>("");
  const [files, setFiles] = useState(0);
  // The small forms: Mark as Sent, Add Supplier Reply, Add Note, Resolve.
  const [text, setText] = useState("");
  const [who, setWho] = useState("");
  const [day, setDay] = useState(today());
  const [outcome, setOutcome] = useState("");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [ret, setRet] = useState("");
  const [settled, setSettled] = useState("");
  const reload = useCallback(() => {
    api<Complaint>(`v1/supplier-complaints/${id}/`).then(setC, setError);
  }, [id]);
  // "Create ▾": the bill's debit note and return drafts already saved open instead of new ones.
  const drafts = useSavedDrafts(companyId, "purchase_invoice", c && c.status !== "draft" ? c.invoice : null, c?.status);
  useEffect(reload, [reload]);
  useCreated("supplier_complaint_saved", (x) => {
    if (x.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const open = (b: Box) => {
    setBox(b);
    setError("");
    setText("");
    setWho("");
    setDay(today());
  };
  const done = (x: Complaint) => {
    setC(x);
    setBox("");
    announceSaved("supplier_complaint_saved", { id, name: x.number || "Draft" });
  };
  const post = async (path: string, body: unknown) => {
    setError("");
    try {
      done(await api<Complaint>(`v1/supplier-complaints/${id}/${path}`, body));
    } catch (err) {
      setError(err);
    }
  };
  const remove = async () => {
    try {
      await api(`v1/supplier-complaints/${id}/`, undefined, "DELETE");
      announceSaved("supplier_complaint_saved", { id, name: "Deleted" });
      window.location.hash = base(companyId);
    } catch (err) {
      setError(err);
    }
  };
  if (!c)
    return (
      <section className="page">
        <PageHeader title="Supplier Complaint" crumbs={crumbs(companyId)} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = c.status === "draft";
  const live = c.status === "sent" || c.status === "replied";
  const settledDone = c.status === "resolved" || c.status === "closed";
  const options = c.settle_options ?? { debit_notes: [], returns: [] };
  const receipt = c.receipts[0];
  return (
    <section className="page">
      <PageHeader
        title={c.number ? `Supplier Complaint ${c.number}` : "Supplier Complaint (draft)"}
        sub={c.number && c.sent_at ? `Sent as ${c.number} on ${showDate(c.sent_at)} at ${timeOf(c.sent_at)} by ${c.sent_by_name}` : undefined}
        crumbs={crumbs(companyId)}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${c.id}`)}>
                Edit
              </button>
            )}
            {draft && can("create") && (
              <button type="button" className="link danger" onClick={() => open("delete")}>
                Delete Draft
              </button>
            )}
            {live && can("create") && (
              <button type="button" className="link" onClick={() => open("note")}>
                Add Note
              </button>
            )}
            {live && can("create") && (
              <button type="button" className="link" onClick={() => open("reply")}>
                Add Supplier Reply
              </button>
            )}
            {settledDone && can("submit") && (
              <button type="button" className="link" onClick={() => post("reopen/", {})}>
                Reopen
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(c.id)} />
            {draft && can("submit") && (
              <button type="button" className="link" onClick={() => open("mark")}>
                Mark as Sent
              </button>
            )}
            {draft && can("submit") && (
              <button type="button" onClick={() => open("send")}>
                Send to Supplier
              </button>
            )}
            {!draft && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  draftOr(companyId, drafts, "debit_note", {
                    label: "Debit Note (goods sent back)",
                    onClick: () => openTab(`#/companies/${companyId}/debit-notes?form=new&invoice=${c.invoice}`),
                  }),
                  draftOr(companyId, drafts, "purchase_return", {
                    label: "Purchase Return (goods sent back)",
                    disabled: !receipt,
                    title: receipt ? undefined : "This bill has no goods receipt",
                    onClick: () => receipt && openTab(`#/companies/${companyId}/purchase-returns?form=new&receipt=${receipt.id}`),
                  }),
                ]}
              />
            )}
            {live && can("submit") && (
              <button type="button" className="secondary" onClick={() => open("remind")}>
                Send Reminder
              </button>
            )}
            {live && can("submit") && (
              <button
                type="button"
                onClick={() => {
                  open("resolve");
                  setOutcome("");
                  setAmount("");
                  setNote("");
                  setRet("");
                  setSettled("");
                }}
              >
                Resolve…
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{c.supplier_name}</p>
            <p className="item-sub">
              <b>{c.number || "Number given when sent"}</b>
              <span className={PILL[c.status] ?? "pill"}>{c.status_label}</span>
              <span className="tag">{c.complaint_type}</span>
              {c.priority === "high" && <span className="pill bad">High Priority</span>}
            </p>
          </div>
          <ErrorNote error={error} />
          {box === "send" || box === "remind" ? <SendBox id={c.id} again={box === "remind"} onClose={() => setBox("")} onSent={done} /> : null}
          {box === "delete" && (
            <div className="use-note no-print">
              <b>Delete this draft complaint and its files?</b>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setBox("")}>
                  Keep it
                </button>
                <button type="button" className="link danger" onClick={remove}>
                  Delete Draft
                </button>
              </div>
            </div>
          )}
          {(box === "mark" || box === "note") && (
            <div className="use-note no-print">
              <label>
                <b>{box === "mark" ? "How was it raised with the supplier?" : "Note"}</b>
                <input autoFocus value={text} onChange={(e) => setText(e.target.value)} placeholder={box === "mark" ? "e.g. Phoned Mr Baruah and sent the photos on WhatsApp" : "e.g. Agreed on a call to replace in the next lot"} />
              </label>
              {box === "mark" && <p className="small">It gets its number now and shows as Sent; nothing is mailed.</p>}
              <div className="buttons">
                <button type="button" className="link" onClick={() => setBox("")}>
                  Cancel
                </button>
                <button type="button" onClick={() => (box === "mark" ? post("mark-sent/", { note: text }) : post("note/", { text }))}>
                  {box === "mark" ? "Mark as Sent" : "Add Note"}
                </button>
              </div>
            </div>
          )}
          {box === "reply" && (
            <div className="use-note no-print">
              <b>What did the supplier say?</b>
              <div className="item-fields">
                <label>
                  Date
                  <input type="date" max="9999-12-31" value={day} onChange={(e) => setDay(e.target.value)} />
                </label>
                <label>
                  From
                  <input value={who} onChange={(e) => setWho(e.target.value)} placeholder="Their person" />
                </label>
                <label className="wide">
                  <span className="req">Their Reply</span>
                  <textarea autoFocus rows={3} value={text} onChange={(e) => setText(e.target.value)} placeholder="e.g. Will replace 300 Kg in the next lot" />
                </label>
              </div>
              <p className="small">Add their letter or credit note in the Attachments box.</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setBox("")}>
                  Cancel
                </button>
                <button type="button" onClick={() => post("reply/", { day, who, text })}>
                  Save Reply
                </button>
              </div>
            </div>
          )}
          {box === "resolve" && (
            <Fold title="Resolve" open>
              <div className="item-fields">
                <label>
                  <span className="req">Outcome</span>
                  <Combobox ariaLabel="Outcome" value={outcome} onChange={setOutcome} options={OUTCOMES} placeholder="Pick how it ended" />
                  <span className="small">The first four mark it Resolved; the others Closed (nothing recovered).</span>
                </label>
                <label>
                  Debit Note
                  <Combobox
                    ariaLabel="Debit Note"
                    value={note}
                    empty="None"
                    onChange={(v) => {
                      setNote(v);
                      const n = options.debit_notes.find((x) => String(x.id) === v);
                      if (n && !amount) setAmount(n.taxable);
                    }}
                    options={options.debit_notes.map((n) => ({ value: String(n.id), label: n.number, hint: `₹${money(n.total)}` }))}
                  />
                  {options.debit_notes.length === 0 && <span className="small">No submitted debit note against this bill yet.</span>}
                </label>
                <label>
                  Purchase Return
                  <Combobox ariaLabel="Purchase Return" value={ret} empty="None" onChange={setRet} options={options.returns.map((r) => ({ value: String(r.id), label: r.number }))} />
                </label>
                <label>
                  Amount Recovered ₹
                  <input inputMode="decimal" disabled={!!outcome && !SETTLES.has(outcome)} value={SETTLES.has(outcome) || !outcome ? amount : "0"} onChange={(e) => setAmount(e.target.value)} />
                  <span className="small">Filled from the debit note (before GST); type it for a replacement.</span>
                </label>
                <label className="wide">
                  How It Was Settled
                  <input maxLength={200} value={settled} onChange={(e) => setSettled(e.target.value)} placeholder="e.g. 300 Kg replaced on GRN-2026-0530" />
                </label>
              </div>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setBox("")}>
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={!outcome}
                  onClick={() => post("resolve/", { outcome, amount_recovered: amount || "0", debit_note: note ? Number(note) : null, purchase_return: ret ? Number(ret) : null, settled_note: settled })}
                >
                  {SETTLES.has(outcome) || !outcome ? "Mark Resolved" : "Mark Closed"}
                </button>
              </div>
            </Fold>
          )}
          <Fold title="Complaint" open>
            <dl className="kv">
              {(
                [
                  ["Purchase Invoice", `${c.invoice_number} · their ${c.bill_no} · ${dmy(c.bill_date)}`],
                  ["Goods Receipt", c.receipts.map((r) => r.number).join(", ")],
                  ["Complaint Date", showDate(c.complaint_date)],
                  ["Complaint Type", c.complaint_type],
                  ["Priority", c.priority_label],
                  ["Action Wanted", c.action_wanted_label],
                  ["Reply Wanted By", showDate(c.reply_by)],
                  ["Automatic Reminder", c.reminded_on ? `Sent on ${showDate(c.reminded_on)}` : c.auto_remind ? `On ${showDate(c.reply_by)} if no reply` : ""],
                  ["Raised By", c.created_by_name],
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
          <Fold title="Items Complained About" open summary={`₹${money(c.value_affected)}`}>
            {(c.lines ?? []).length === 0 ? (
              <p className="small">No bill lines picked: see the description.</p>
            ) : (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th>Batch</th>
                      <th className="num">Billed Qty</th>
                      <th className="num">Affected Qty</th>
                      <th>Unit</th>
                      <th className="num">Bill Rate ₹</th>
                      <th className="num">Value Affected ₹</th>
                      <th>Problem Found</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(c.lines ?? []).map((l, i) => (
                      <tr key={l.id ?? i}>
                        <td>{i + 1}</td>
                        <td>
                          {l.item_name}
                          <div className="small">
                            {l.item_number}
                            {l.hsn ? ` · HSN ${l.hsn}` : ""}
                          </div>
                        </td>
                        <td>{l.batch ? <BatchLink id={l.batch} number={l.batch_number} /> : ""}</td>
                        <td className="num">{l.billed_qty}</td>
                        <td className="num">{l.qty}</td>
                        <td>{l.unit_name}</td>
                        <td className="num">{money(l.rate)}</td>
                        <td className="num">{money(l.value)}</td>
                        <td>{l.problem}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td colSpan={7}>Total</td>
                      <td className="num">{money(c.value_affected)}</td>
                      <td />
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </Fold>
          <Fold title="Details" open>
            <p className="pre complaint-text">{c.description}</p>
          </Fold>
          {!draft && (
            <Fold title="Follow-up" open summary={`${(c.events ?? []).length} ${(c.events ?? []).length === 1 ? "step" : "steps"}`}>
              <ol className="followup">
                {(c.events ?? []).map((e) => (
                  <li key={e.id} className={e.kind === "reply" ? "from-supplier" : undefined}>
                    <b>
                      {e.kind_label}
                      {e.answer_label && `: ${e.answer_label}`}
                    </b>
                    {e.text ? (e.kind === "reply" ? `: "${e.text}"` : ` · ${e.text}`) : ""}
                    <div className="small">
                      {[dmy(e.day), e.who && `${e.who} (supplier)`, e.by_name ? `recorded by ${e.by_name}` : e.kind === "reply" && "through the reply link", timeOf(e.at)].filter(Boolean).join(" · ")}
                    </div>
                  </li>
                ))}
              </ol>
            </Fold>
          )}
          {settledDone && (
            <Fold title="Resolution" open>
              <dl className="kv">
                {(
                  [
                    ["Outcome", c.outcome_label],
                    ["Amount Recovered", `₹${money(c.amount_recovered)}`],
                    ["Settled By", [c.debit_note_number && `Debit Note ${c.debit_note_number}`, c.purchase_return_number && `Purchase Return ${c.purchase_return_number}`].filter(Boolean).join(", ")],
                    ["How It Was Settled", c.settled_note],
                    ["Resolved", c.resolved_at ? `${showDate(c.resolved_at)} by ${c.resolved_by_name}` : ""],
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
          <Connections companyId={companyId} kind="supplier_complaint" id={c.id} stamp={c.status} />
        </div>
        <DocSide type="supplier_complaint" id={c.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Summary">
            <SideRows
              rows={[
                ["Status", c.status_label],
                ["Days Open", c.days_open === null ? "" : String(c.days_open)],
                ["Value Affected", `₹${money(c.value_affected)}`],
                ["Recovered", settledDone ? `₹${money(c.amount_recovered)}` : ""],
              ]}
            />
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="supplier_complaint" id={c.id} stamp={JSON.stringify(c) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
