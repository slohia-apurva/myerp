import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { People } from "./SupplierMail";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Sales › Material Requests (Sidharth, 2026-12-09, previews mockups/customer-material-request/1-5):
 * the customer's own goods (Customer Provided items) that job work for their sales order needs and we do
 * not hold. Submit of the sales order makes a draft, one per customer per order, a material needed by several
 * products on one line with the total. A person checks it, presses "Submit", and sends it with "Email
 * Customer" (where to send the goods, both item codes, the request as a PDF). Served by
 * selling/material_requests.py. Nothing is posted. */

type Use = { mo: number; item_name: string; qty: string; due?: string };
type Line = {
  id?: number;
  item: number;
  item_name: string;
  item_number: string;
  customer_code: string;
  unit_name: string;
  qty: string;
  received: string;
  pending: string;
  uses: Use[];
};
type Request = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  request_date: string;
  needed_by: string | null;
  customer: number;
  customer_name: string;
  branch: number;
  branch_name: string;
  sales_order: number | null;
  sales_order_number: string;
  customer_po_no: string;
  notes: string;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  items: string;
  lines_count: number;
  lines_received: number;
  pending: boolean;
  lines?: Line[];
  deliver_to?: string[];
  mailed?: { at: string; by: string; text: string } | null;
};
type Options = {
  customers: { id: number; name: string }[];
  branches: { id: number; name: string }[];
  items: { id: number; name: string; item_number: string; unit_name: string }[];
};

const base = (companyId: number) => `#/companies/${companyId}/material-requests`;
const crumbs = (companyId: number) => [{ label: "Entry › Sales › Material Requests", href: base(companyId) }];
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const today = () => new Date().toISOString().slice(0, 10);
const timeOf = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const PILL: Record<string, string> = { draft: "pill", submitted: "pill warn", received: "pill on", cancelled: "pill" };
const moHref = (companyId: number, id: number) => `#/companies/${companyId}/manufacturing-orders?view=${id}`;
const soHref = (companyId: number, id: number) => `#/companies/${companyId}/sales-orders?view=${id}`;
const pdf = (id: number, download = false) => openTab(`/api/v1/material-requests/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Material Request", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function MaterialRequestsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const can = (p: string) => session.user.is_owner || session.permissions.includes(`sales.${p}`);
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && can("create")) return <FormTab companyId={companyId} form={form} />;
  if (view > 0) return <RequestView companyId={companyId} id={view} can={can} />;
  return <RequestList companyId={companyId} canCreate={can("create")} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "open", label: "Open (Drafts and Submitted)" },
  { value: "draft", label: "Drafts" },
  { value: "submitted", label: "Submitted" },
  { value: "received", label: "Received" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Request>[] = [
  { key: "number", label: "No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.request_date)} ${showDate(r.request_date)}`, cell: (r) => dmy(r.request_date) },
  { key: "customer", label: "Customer", standard: true, text: (r) => r.customer_name, cell: (r) => r.customer_name },
  { key: "order", label: "Sales Order", standard: true, text: (r) => r.sales_order_number, cell: (r) => r.sales_order_number },
  { key: "items", label: "Items", standard: true, text: (r) => r.items, cell: (r) => r.items },
  { key: "needed_by", label: "Needed By", standard: true, nowrap: true, text: (r) => dmy(r.needed_by), cell: (r) => dmy(r.needed_by) },
  {
    key: "status",
    label: "Status",
    standard: true,
    text: (r) => r.status_label,
    cell: (r) => (
      <>
        <span className={PILL[r.status] ?? "pill"}>{r.status_label}</span>
        {r.status === "submitted" && <div className="small">{`${r.lines_received} of ${r.lines_count} received`}</div>}
      </>
    ),
  },
];

function RequestList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("MaterialRequests.view", () => listStart("open").view);
  const so = hashParam("sales_order");
  const list = useEntryList<Request>({
    name: "MaterialRequests",
    list: "material-requests",
    url: `v1/companies/${companyId}/material-requests/?view=${so ? "all" : view}${so ? `&sales_order=${so}` : ""}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("MaterialRequests.selectedId", null);
  useCreated("material_request_saved", (r) => {
    reload();
    setSelectedId(r.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Material requests to customers: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Material Requests"
        crumbs={[{ label: "Entry › Sales", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "request" : "requests"}. The customer's own goods that job work for their orders needs, asked of them.`}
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
          <div className="row filters no-print">
            {!so && (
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
                    No material requests match.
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
          <Pager data={list.data} noun="requests" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a request to see it at the right (click it again to close the panel); double-click or press Enter to open it.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Request details">
            <SidePanel title={selected.number || "Draft request"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Customer", selected.customer_name],
                  ["Sales Order", selected.sales_order_number],
                  ["Items", selected.items],
                  ["Needed By", dmy(selected.needed_by)],
                  ["Deliver To", selected.branch_name],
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
              <ChangeLog company={companyId} type="material_request" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form }: { companyId: number; form: string }) {
  const [req, setReq] = useState<Request | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Request>(`v1/material-requests/${Number(form)}/`).then(setReq, setError);
  }, [form]);
  const title = form === "new" ? "New Material Request" : "Edit Material Request";
  if (error || (form !== "new" && !req))
    return (
      <section className="page">
        <PageHeader title={title} crumbs={crumbs(companyId)} />
        <ErrorNote error={error} />
      </section>
    );
  if (req && req.status !== "draft")
    return (
      <section className="page">
        <PageHeader title={title} crumbs={crumbs(companyId)} />
        <ErrorNote error="A submitted request cannot be changed." />
      </section>
    );
  return <RequestForm companyId={companyId} title={title} req={req} />;
}

type FormLine = { item: number; item_name: string; item_number: string; unit_name: string; customer_code: string; qty: string; uses: Use[] };

function RequestForm({ companyId, title, req }: { companyId: number; title: string; req: Request | null }) {
  const [customer, setCustomer] = useState(req ? String(req.customer) : "");
  const [branch, setBranch] = useState(req ? String(req.branch) : "");
  const [date, setDate] = useState(req?.request_date ?? today());
  const [neededBy, setNeededBy] = useState(req?.needed_by ?? "");
  const [notes, setNotes] = useState(req?.notes ?? "");
  const [lines, setLines] = useState<FormLine[]>(req?.lines ?? []);
  const [opts, setOpts] = useState<Options | null>(null);
  const [draftId, setDraftId] = useState<number | null>(req?.id ?? null);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const fixedCustomer = !!req?.sales_order;
  useEffect(() => {
    api<Options>(`v1/companies/${companyId}/material-requests/options/${customer ? `?customer=${customer}` : ""}`).then((o) => {
      setOpts(o);
      setBranch((b) => b || (o.branches.length === 1 ? String(o.branches[0].id) : b));
    }, setError);
  }, [companyId, customer]);
  const change = (i: number, more: Partial<FormLine>) => setLines((ls) => ls.map((l, k) => (k === i ? { ...l, ...more } : l)));
  const add = (id: string) => {
    const it = opts?.items.find((x) => String(x.id) === id);
    if (!it || lines.some((l) => l.item === it.id)) return;
    setLines((ls) => [...ls, { item: it.id, item_name: it.name, item_number: it.item_number, unit_name: it.unit_name, customer_code: "", qty: "", uses: [] }]);
  };
  const close = () =>
    closeThisTab(() => {
      window.location.hash = draftId ? `${base(companyId)}?view=${draftId}` : base(companyId);
    });
  const save = async (open: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      customer: Number(customer),
      branch: Number(branch),
      request_date: date,
      needed_by: neededBy || null,
      notes,
      lines: lines.map((l) => ({ item: l.item, qty: l.qty })),
    };
    try {
      const done = draftId ? await api<Request>(`v1/material-requests/${draftId}/`, body, "PATCH") : await api<Request>(`v1/companies/${companyId}/material-requests/`, body);
      announceSaved("material_request_saved", { id: done.id, name: done.number || "Draft" });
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
  const left = (opts?.items ?? []).filter((it) => !lines.some((l) => l.item === it.id));
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !req ? "Edit Material Request" : title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or open it to submit and mail it.` : "The customer's own goods we need from them. Nothing is posted to the books."}
        crumbs={crumbs(companyId)}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="mr-form" className="secondary" disabled={busy}>
              Save
            </button>
            <button type="button" disabled={busy} onClick={() => save(true)}>
              Save and Open to Submit
            </button>
          </>
        }
      />
      <form id="mr-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{opts?.customers.find((c) => String(c.id) === customer)?.name || req?.customer_name || "Material Request"}</p>
            <p className="item-sub">
              <b>{req?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
              {req?.sales_order_number && <span className="tag">For Sales Order {req.sales_order_number}</span>}
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Request" open>
            <p className="small">
              <span className="req-star">*</span> Required
            </p>
            <div className="item-fields">
              <label>
                <span className="req">Customer</span>
                {fixedCustomer ? (
                  <input value={req?.customer_name ?? ""} readOnly />
                ) : (
                  <Combobox
                    ariaLabel="Customer"
                    value={customer}
                    placeholder="Customers who have their own goods with us…"
                    options={(opts?.customers ?? []).map((c) => ({ value: String(c.id), label: c.name }))}
                    onChange={(v) => {
                      if (v !== customer) setLines([]);
                      setCustomer(v);
                    }}
                  />
                )}
              </label>
              <label>
                <span className="req">Deliver To</span>
                <Combobox ariaLabel="Deliver To" value={branch} options={(opts?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} onChange={setBranch} />
                <span className="small">The mail gives this branch's address, GSTIN, Contact Person and Phone (Branch master).</span>
              </label>
              <label>
                <span className="req">Request Date</span>
                <input type="date" required max="9999-12-31" value={date} onChange={(e) => setDate(e.target.value)} />
              </label>
              <label>
                Needed By
                <input type="date" max="9999-12-31" value={neededBy} onChange={(e) => setNeededBy(e.target.value)} />
              </label>
            </div>
          </Fold>
          <Fold title="Items Needed" open summary={`${lines.length} ${lines.length === 1 ? "item" : "items"}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th>Customer Item Code</th>
                    <th>For</th>
                    <th className="num">Needed</th>
                    <th>Unit</th>
                    <th className="no-print" />
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr key={l.item}>
                      <td>{i + 1}</td>
                      <td>
                        {l.item_name}
                        <div className="small">{l.item_number}</div>
                      </td>
                      <td>{l.customer_code}</td>
                      <td>
                        <UsesCell companyId={companyId} uses={l.uses} unit={l.unit_name} />
                      </td>
                      <td className="num">
                        <input className="num" inputMode="decimal" aria-label={`Qty of ${l.item_name}`} value={l.qty} onChange={(e) => change(i, { qty: e.target.value })} />
                      </td>
                      <td>{l.unit_name}</td>
                      <td className="no-print">
                        <button type="button" className="link danger" onClick={() => setLines((ls) => ls.filter((_, k) => k !== i))}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {customer ? (
              <label className="field no-print">
                Add an Item
                <Combobox ariaLabel="Add an item" value="" placeholder="The customer's own (Customer Provided) items…" options={left.map((it) => ({ value: String(it.id), label: `${it.item_number} · ${it.name}`, hint: it.unit_name }))} onChange={add} />
              </label>
            ) : (
              <p className="small">Pick the customer first: only their own items can be asked for.</p>
            )}
            <p className="small">Quantities are in each item's stock unit. A material needed by several products is one line with the total; "For" shows how it splits.</p>
          </Fold>
          <Fold title="Notes" open>
            <label className="field">
              Notes (ours, not mailed)
              <textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
            </label>
          </Fold>
        </div>
        <DocSide type="material_request" id={draftId} />
      </form>
    </section>
  );
}

function UsesCell({ companyId, uses, unit }: { companyId: number; uses: Use[]; unit: string }) {
  if (!uses.length) return <span className="small">Added by hand</span>;
  return (
    <>
      {uses.map((u, k) => (
        <div key={k}>
          <a href={moHref(companyId, u.mo)}>Manufacturing Order</a> {u.item_name}
          {uses.length > 1 ? `: ${u.qty} ${unit}` : ""}
        </div>
      ))}
    </>
  );
}

// The view ------------------------------------------------------------------------------------

type MailDraft = {
  number: string;
  party_name: string;
  mail_ready: boolean;
  from: string;
  to: { name: string; email: string; of?: string }[];
  to_options: { name: string; email: string; of?: string }[];
  cc: { name: string; email: string; of?: string }[];
  cc_options: { name: string; email: string; of?: string }[];
  greeting: string;
  subject: string;
  message: string;
  closing: string;
  rows: { their_code: string; our_code: string; item_name: string; qty: string }[];
  signature: string;
  file: string;
};

function MailBox({ id, onClose, onSent }: { id: number; onClose: () => void; onSent: () => void }) {
  const [draft, setDraft] = useState<MailDraft | null>(null);
  const [to, setTo] = useState<MailDraft["to"]>([]);
  const [cc, setCc] = useState<MailDraft["cc"]>([]);
  const [subject, setSubject] = useState("");
  const [message, setMessage] = useState("");
  const [closing, setClosing] = useState("");
  const [attach, setAttach] = useState(true);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const link = `v1/material-requests/${id}/mail/`;
  useEffect(() => {
    api<MailDraft>(link).then((d) => {
      setDraft(d);
      setTo(d.to);
      setCc(d.cc);
      setSubject(d.subject);
      setMessage(d.message);
      setClosing(d.closing);
    }, setError);
  }, [link]);
  if (!draft)
    return (
      <Fold title="Email Customer" open>
        <ErrorNote error={error} />
      </Fold>
    );
  const greeting = draft.to_options.find((o) => o.email === to[0]?.email)?.name || draft.greeting;
  const send = async () => {
    setBusy(true);
    setError("");
    try {
      await api(link, { to: to.map((p) => p.email), cc: cc.map((p) => p.email), subject, message, closing, attach_pdf: attach });
      onSent();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Fold title="Email Customer" open summary={draft.mail_ready ? `From ${draft.from}` : "Mail account not set up"}>
      {!draft.mail_ready && <p className="use-note">The company's mail account is not set up yet. An Owner sets it under Admin › Company › Edit › "Mail Account".</p>}
      <div className="supplier-mail">
        <div>
          <People label="To" value={to} options={draft.to_options} onChange={setTo} />
          <People label="CC" value={cc} options={draft.cc_options} onChange={setCc} />
          <label className="field">
            <span className="fact-label">Subject</span>
            <input value={subject} onChange={(e) => setSubject(e.target.value)} />
          </label>
          <div className="field">
            <span className="fact-label">Attached</span>
            <label className="check">
              <input type="checkbox" checked={attach} onChange={(e) => setAttach(e.target.checked)} />
              <a href={`/api/v1/material-requests/${id}/pdf/`} target="myerp-print" rel="noreferrer">
                {draft.file}
              </a>
            </label>
          </div>
        </div>
        <div className="mail-preview">
          <span className="fact-label">The Mail (the two text boxes can be changed)</span>
          <p>Dear {greeting},</p>
          <textarea rows={2} value={message} onChange={(e) => setMessage(e.target.value)} aria-label="Opening" />
          <table className="grid mail-grid">
            <thead>
              <tr>
                <th>Your Item Code</th>
                <th>Our Item Code</th>
                <th>Item</th>
                <th className="num">Qty</th>
              </tr>
            </thead>
            <tbody>
              {draft.rows.map((r, i) => (
                <tr key={i}>
                  <td>
                    <b>{r.their_code}</b>
                  </td>
                  <td>{r.our_code}</td>
                  <td>{r.item_name}</td>
                  <td className="num">{r.qty}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <textarea rows={10} value={closing} onChange={(e) => setClosing(e.target.value)} aria-label="Where to send and closing" />
          <p className="pre">Regards,{"\n" + draft.signature}</p>
        </div>
      </div>
      <ErrorNote error={error} />
      <div className="buttons">
        <button type="button" className="link" onClick={onClose}>
          Cancel
        </button>
        <button type="button" disabled={busy || !draft.mail_ready || !to.length || !subject.trim()} onClick={send}>
          {busy ? "Sending…" : "Send"}
        </button>
      </div>
    </Fold>
  );
}

type Box = "" | "mail" | "cancel" | "delete";

function RequestView({ companyId, id, can }: { companyId: number; id: number; can: (p: string) => boolean }) {
  const [r, setR] = useState<Request | null>(null);
  const [error, setError] = useState<unknown>("");
  const [box, setBox] = useState<Box>("");
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Request>(`v1/material-requests/${id}/`).then(setR, setError);
  }, [id]);
  useEffect(reload, [reload]);
  // "Create ▾ › Stock Receipt": a receipt draft already saved against it opens instead.
  const drafts = useSavedDrafts(companyId, "material_request", r && r.status !== "draft" ? r.id : null, r?.status);
  useCreated("material_request_saved", (x) => {
    if (x.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const act = async (path: string, body: unknown, then: Box = "") => {
    setError("");
    try {
      const done = await api<Request>(`v1/material-requests/${id}/${path}`, body);
      setR(done);
      setBox(then);
      announceSaved("material_request_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  const remove = async () => {
    try {
      await api(`v1/material-requests/${id}/`, undefined, "DELETE");
      announceSaved("material_request_saved", { id, name: "Deleted" });
      window.location.hash = base(companyId);
    } catch (err) {
      setError(err);
    }
  };
  if (!r)
    return (
      <section className="page">
        <PageHeader title="Material Request" crumbs={crumbs(companyId)} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = r.status === "draft";
  const live = r.status === "submitted" || r.status === "received";
  return (
    <section className="page">
      <PageHeader
        title={r.number ? `Material Request ${r.number}` : "Material Request (draft)"}
        sub={r.number && r.submitted_at ? `Submitted as ${r.number} on ${showDate(r.submitted_at)} at ${timeOf(r.submitted_at)}` : "A draft: check the quantities, then Submit and mail it."}
        crumbs={crumbs(companyId)}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && can("create") && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${r.id}`)}>
                Edit
              </button>
            )}
            {draft && can("create") && (
              <button type="button" className="link danger" onClick={() => setBox("delete")}>
                Delete Draft
              </button>
            )}
            {r.status === "submitted" && can("submit") && (
              <button type="button" className="link danger" onClick={() => setBox("cancel")}>
                Cancel Request
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(r.id)} />
            {live && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  draftOr(companyId, drafts, "stock_receipt", {
                    label: "Stock Receipt (their goods in)",
                    disabled: r.status !== "submitted",
                    title: r.status === "submitted" ? undefined : "Everything has come in",
                    onClick: () => openTab(`#/companies/${companyId}/stock-receipts?form=new&customer=${r.customer}&request=${r.id}`),
                  }),
                ]}
              />
            )}
            {live && can("submit") && (
              <button type="button" className="secondary" onClick={() => setBox("mail")}>
                Email Customer
              </button>
            )}
            {draft && can("submit") && (
              <button type="button" onClick={() => act("submit/", {}, "mail")}>
                Submit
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
              <span className={PILL[r.status] ?? "pill"}>{r.status_label}</span>
              {live && <span className="tag">{`${r.lines_received} of ${r.lines_count} received`}</span>}
            </p>
          </div>
          <ErrorNote error={error} />
          {live && !r.mailed && box !== "mail" && <p className="use-note">Not mailed yet. Press "Email Customer" to send it.</p>}
          {r.mailed && <p className="use-note">{`${r.mailed.text} on ${showDate(r.mailed.at)} at ${timeOf(r.mailed.at)} by ${r.mailed.by}.`}</p>}
          {r.status === "cancelled" && <p className="use-note">Cancelled: {r.cancel_reason}</p>}
          {box === "mail" && (
            <MailBox
              id={r.id}
              onClose={() => setBox("")}
              onSent={() => {
                setBox("");
                reload();
              }}
            />
          )}
          {box === "delete" && (
            <div className="use-note no-print">
              <b>Delete this draft request?</b>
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
          {box === "cancel" && (
            <div className="use-note no-print">
              <label>
                <b>Why is this request cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Customer sends it with the next lot" />
              </label>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setBox("")}>
                  Keep the request
                </button>
                <button type="button" className="link danger" onClick={() => act("cancel/", { reason })}>
                  Cancel Request
                </button>
              </div>
            </div>
          )}
          <Fold title="Request Details" open>
            <dl className="kv">
              {(
                [
                  ["Customer", r.customer_name],
                  ["Customer's PO", r.customer_po_no],
                  ["Needed By", dmy(r.needed_by)],
                  ["Requested By", r.created_by_name],
                  ["Notes", r.notes],
                ] as [string, string][]
              )
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
              {r.sales_order && (
                <div>
                  <dt>Sales Order</dt>
                  <dd>
                    <a href={soHref(companyId, r.sales_order)}>{r.sales_order_number}</a>
                  </dd>
                </div>
              )}
              <div>
                <dt>Deliver To</dt>
                <dd className="pre">{(r.deliver_to ?? []).join("\n")}</dd>
              </div>
            </dl>
          </Fold>
          <Fold title="Items Needed" open summary={`${r.lines_count} ${r.lines_count === 1 ? "item" : "items"}`}>
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Item</th>
                    <th>Customer Item Code</th>
                    <th>For</th>
                    <th className="num">Needed</th>
                    <th className="num">Received</th>
                    <th className="num">Pending</th>
                  </tr>
                </thead>
                <tbody>
                  {(r.lines ?? []).map((l, i) => (
                    <tr key={l.id ?? i}>
                      <td>{i + 1}</td>
                      <td>
                        {l.item_name}
                        <div className="small">{l.item_number}</div>
                      </td>
                      <td>{l.customer_code}</td>
                      <td>
                        <UsesCell companyId={companyId} uses={l.uses} unit={l.unit_name} />
                      </td>
                      <td className="num">{`${l.qty} ${l.unit_name}`}</td>
                      <td className="num">{l.received}</td>
                      <td className="num">{`${l.pending} ${l.unit_name}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Fold>
          <Connections companyId={companyId} kind="material_request" id={r.id} stamp={r.status} />
        </div>
        <DocSide type="material_request" id={r.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Summary">
            <SideRows
              rows={[
                ["Status", r.status_label],
                ["Items", String(r.lines_count)],
                ["Received", live ? `${r.lines_received} of ${r.lines_count}` : ""],
                ["Mailed", r.mailed ? showDate(r.mailed.at) : live ? "Not yet" : ""],
              ]}
            />
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="material_request" id={r.id} stamp={JSON.stringify(r) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
