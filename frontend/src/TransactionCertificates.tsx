import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { BatchLink } from "./BatchLink";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, creatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections } from "./Connections";
import { FoldAllBoxes } from "./FoldAll";
import { useItemSearch } from "./ItemSearch";
import { useReturns } from "./Refresh";
import { useNamedList } from "./NameList";

/** Entry › Purchase › Transaction Certificates (Sidharth, 2026-12-24, previews
 * mockups/transaction-certificates/1-2): the certificate the seller's certification body issues for
 * certified (organic) goods we bought, covering many bills and batches. Nothing is posted, so it can be
 * saved or changed at any time. "Bills Waiting for TC" lists the bills still without one. */

type Bill = { id: number; number: string; bill_no: string; bill_date: string | null; total: string; receipts: { id: number; number: string }[] };
type PickBill = Bill & { label: string; waiting: boolean };
type Line = {
  invoice_line: number;
  invoice: number;
  invoice_number: string;
  bill_no: string;
  item: number;
  item_name: string;
  item_number: string;
  hsn: string;
  unit_name: string;
  batch: number | null;
  batch_number: string;
  billed_qty: string;
  qty: string;
};
type Certificate = {
  id: number;
  number: string;
  tc_date: string;
  supplier: number;
  supplier_name: string;
  standard: number;
  standard_name: string;
  body: number | null;
  body_name: string;
  notes: string;
  bills: Bill[];
  batch_count: number;
  items: string[];
  batches: { id: number; number: string }[];
  has_file: boolean;
  created_by_name: string;
  created_at: string;
  updated_by_name: string;
  updated_at: string;
  lines?: Line[];
};
type Waiting = {
  id: number;
  number: string;
  bill_no: string;
  bill_date: string | null;
  supplier: number;
  supplier_name: string;
  items: string[];
  certifications: string[];
  batches: { id: number; number: string }[];
  days: number | null;
};
type Supplier = { id: number; name: string; is_active: boolean };

const base = (companyId: number) => `#/companies/${companyId}/transaction-certificates`;
const crumbs = (companyId: number) => [{ label: "Entry › Purchase › Transaction Certificates", href: base(companyId) }];
const billHref = (companyId: number, id: number) => `#/companies/${companyId}/purchase-invoices?view=${id}`;
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const today = () => new Date().toISOString().slice(0, 10);
const timeOf = (iso: string) => new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" });
const qtyText = (q: string) => Number(q || 0).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
/** A bill waiting this many days or more shows its days in red. */
const LATE_DAYS = 21;

export function TransactionCertificatesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const canCreate = session.user.is_owner || session.permissions.includes("purchase.create");
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && canCreate) return <FormTab key={form} companyId={companyId} form={form} session={session} />;
  if (view > 0) return <CertificateView companyId={companyId} id={view} canCreate={canCreate} />;
  return <CertificateLists companyId={companyId} canCreate={canCreate} />;
}

// The lists ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "certificates", label: "Certificates" },
  { value: "waiting", label: "Bills Waiting for TC" },
];

const batchLinks = (batches: { id: number; number: string }[]) =>
  batches.map((b, i) => (
    <span key={`${b.id}-${i}`}>
      {i > 0 && ", "}
      <BatchLink id={b.id} number={b.number} />
    </span>
  ));

const COLUMNS: Column<Certificate>[] = [
  { key: "number", label: "TC Number", fixed: true, text: (r) => r.number, cell: (r) => <b>{r.number}</b> },
  { key: "date", label: "TC Date", standard: true, nowrap: true, text: (r) => `${dmy(r.tc_date)} ${showDate(r.tc_date)}`, cell: (r) => dmy(r.tc_date) },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  { key: "standard", label: "Standard", standard: true, text: (r) => r.standard_name, cell: (r) => r.standard_name },
  { key: "body", label: "Certification Body", standard: true, text: (r) => r.body_name, cell: (r) => r.body_name },
  { key: "bills", label: "Bills", standard: true, text: (r) => r.bills.map((b) => `${b.number} ${b.bill_no}`).join(" "), cell: (r) => r.bills.map((b) => b.number).join(", ") },
  { key: "items", label: "Items", standard: true, text: (r) => r.items.join(", "), cell: (r) => r.items.join(", ") },
  { key: "batches", label: "Batches", standard: true, text: (r) => r.batches.map((b) => b.number).join(" "), cell: (r) => batchLinks(r.batches) },
  {
    key: "file",
    label: "Copy",
    standard: true,
    text: (r) => (r.has_file ? "Attached" : "Not attached"),
    cell: (r) => (r.has_file ? "Attached" : <span className="pill warn">Not attached</span>),
  },
];

const WAITING_COLUMNS: Column<Waiting>[] = [
  { key: "number", label: "Purchase Invoice", fixed: true, text: (r) => r.number, cell: (r) => <b>{r.number}</b> },
  { key: "date", label: "Bill Date", standard: true, nowrap: true, text: (r) => dmy(r.bill_date), cell: (r) => dmy(r.bill_date) },
  { key: "bill_no", label: "Their Invoice", standard: true, text: (r) => r.bill_no, cell: (r) => r.bill_no },
  { key: "supplier", label: "Supplier", standard: true, text: (r) => r.supplier_name, cell: (r) => r.supplier_name },
  {
    key: "items",
    label: "Certified Items",
    standard: true,
    text: (r) => `${r.items.join(", ")} (${r.certifications.join(", ")})`,
    cell: (r) => (
      <>
        {r.items.join(", ")}
        <div className="small">{r.certifications.join(", ")}</div>
      </>
    ),
  },
  { key: "batches", label: "Batches", standard: true, text: (r) => r.batches.map((b) => b.number).join(" "), cell: (r) => batchLinks(r.batches) },
  {
    key: "days",
    label: "Days Waiting",
    standard: true,
    num: true,
    text: (r) => String(r.days ?? ""),
    cell: (r) =>
      r.days !== null && r.days >= LATE_DAYS ? (
        <b className="late-days" title={`Waiting ${LATE_DAYS} days or more`}>
          {r.days}
        </b>
      ) : (
        r.days ?? ""
      ),
  },
];

function CertificateLists({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("TransactionCertificates.view", () => listStart("certificates").view || "certificates");
  const waiting = view === "waiting";
  const certs = useEntryList<Certificate>({
    name: "TransactionCertificates",
    list: "transaction-certificates",
    url: `v1/companies/${companyId}/transaction-certificates/`,
    all: COLUMNS,
    start: listStart("").search,
    off: waiting,
  });
  const bills = useEntryList<Waiting>({
    name: "TransactionCertificatesWaiting",
    list: "transaction-certificates-waiting",
    url: `v1/companies/${companyId}/transaction-certificates/waiting/`,
    all: WAITING_COLUMNS,
    off: !waiting,
  });
  const [selectedId, setSelectedId] = useKept<number | null>("TransactionCertificates.selectedId", null);
  useCreated("transaction_certificate_saved", (c) => {
    certs.reload();
    bills.reload();
    setSelectedId(c.id);
  });
  const selected = waiting ? null : (certs.rows.find((r) => r.id === selectedId) ?? null);
  const list = waiting ? bills : certs;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: waiting ? "Bills waiting for Transaction Certificate" : "Transaction Certificates", scope: "", load: list.load });
  const open = (id: number) => openTab(`${base(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Transaction Certificates"
        crumbs={[{ label: "Entry › Purchase", href: base(companyId) }]}
        sub={
          !list.data
            ? "…"
            : waiting
              ? `${count.toLocaleString("en-IN")} ${count === 1 ? "bill" : "bills"} of certified items still without a certificate.`
              : `${count.toLocaleString("en-IN")} ${count === 1 ? "certificate" : "certificates"}. Certificates from the seller's certification body for organic and other certified goods we bought.`
        }
        actions={
          <>
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New
              </button>
            )}
            {printing.menu([...printing.items, list.columns.item])}
          </>
        }
      />
      <ErrorNote error={list.error} />
      {printing.panel}
      {list.columns.panel}
      <div className={selected ? "side-layout" : "full-list"}>
        <div className="side-main">
          <div className="row filters no-print">
            <span className="po-view">
              <Combobox
                value={view}
                onChange={(v) => {
                  setView(v || "certificates");
                  setSelectedId(null);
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
          {waiting ? (
            <table className="pick po-list">
              <thead>
                <ListHeads shown={bills.columns.shown} search={bills.search} setSearch={bills.setSearch} heading={bills.columns.heading} />
              </thead>
              <tbody>
                {bills.data && bills.rows.length === 0 && (
                  <tr>
                    <td colSpan={bills.columns.shown.length} className="small">
                      No bill is waiting: every bill of certified items has its certificate.
                    </td>
                  </tr>
                )}
                {bills.rows.map((r) => (
                  <tr
                    key={r.id}
                    tabIndex={0}
                    title={canCreate ? "Double-click or press Enter to add its certificate" : undefined}
                    onDoubleClick={() => canCreate && openTab(`${base(companyId)}?form=new&invoice=${r.id}`)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && canCreate) openTab(`${base(companyId)}?form=new&invoice=${r.id}`);
                    }}
                  >
                    <Cells shown={bills.columns.shown} row={r} />
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <table className="pick po-list">
              <thead>
                <ListHeads shown={certs.columns.shown} search={certs.search} setSearch={certs.setSearch} heading={certs.columns.heading} />
              </thead>
              <tbody>
                {certs.data && certs.rows.length === 0 && (
                  <tr>
                    <td colSpan={certs.columns.shown.length} className="small">
                      No transaction certificates match.
                    </td>
                  </tr>
                )}
                {certs.rows.map((r) => (
                  <tr
                    key={r.id}
                    tabIndex={0}
                    className={selected?.id === r.id ? "selected" : ""}
                    onClick={() => setSelectedId(selected?.id === r.id ? null : r.id)}
                    onDoubleClick={() => open(r.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") open(r.id);
                    }}
                  >
                    <Cells shown={certs.columns.shown} row={r} />
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          <Pager data={list.data} noun={waiting ? "bills" : "certificates"} onPage={list.setPage} />
          {waiting ? (
            <p className="small no-print">
              A bill shows here when it has an item ticked with a certification marked "Needs Transaction Certificate" (Masters › Certifications) and no certificate covers it yet.
              {canCreate && " Double-click a bill or press Enter to add its certificate."}
            </p>
          ) : (
            certs.rows.length > 0 && <p className="small no-print">Click a certificate to see it at the right; double-click or press Enter to open it.</p>
          )}
        </div>
        {selected && (
          <div className="side-col" aria-label="Certificate details">
            <SidePanel title={selected.number} tag={selected.standard_name}>
              <SideRows
                rows={[
                  ["TC Date", dmy(selected.tc_date)],
                  ["Supplier", selected.supplier_name],
                  ["Certification Body", selected.body_name],
                  ["Bills", selected.bills.map((b) => b.number).join(", ")],
                  ["Batches", selected.batches.map((b) => b.number).join(", ")],
                  ["Copy", selected.has_file ? "Attached" : "Not attached"],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
              </div>
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form, session }: { companyId: number; form: string; session: SignedIn }) {
  const [tc, setTc] = useState<Certificate | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Certificate>(`v1/transaction-certificates/${Number(form)}/`).then(setTc, setError);
  }, [form]);
  const title = form === "new" ? "New Transaction Certificate" : "Edit Transaction Certificate";
  if (error || (form !== "new" && !tc))
    return (
      <section className="page">
        <PageHeader title={title} crumbs={crumbs(companyId)} />
        <ErrorNote error={error} />
      </section>
    );
  return <CertificateForm companyId={companyId} title={title} tc={tc} session={session} />;
}

/** Which line this is: a bill line, and its batch when it has one. */
const lineKey = (l: { invoice_line: number; batch: number | null }) => `${l.invoice_line}-${l.batch ?? ""}`;

function CertificateForm(props: { companyId: number; title: string; tc: Certificate | null; session: SignedIn }) {
  const { companyId, tc, session } = props;
  const [savedId, setSavedId] = useState<number | null>(tc?.id ?? null);
  const [number, setNumber] = useState(tc?.number ?? "");
  const [date, setDate] = useState(tc?.tc_date ?? today());
  const [supplier, setSupplier] = useState(tc ? String(tc.supplier) : "");
  const [supplierName, setSupplierName] = useState(tc?.supplier_name ?? "");
  const [standard, setStandard] = useState(tc ? String(tc.standard) : "");
  const [body, setBody] = useState(tc?.body ? String(tc.body) : "");
  const [notes, setNotes] = useState(tc?.notes ?? "");
  const [bills, setBills] = useState<Bill[]>(tc?.bills ?? []);
  const [offered, setOffered] = useState<Line[]>([]);
  // The lines kept on the certificate (ticked), with their qty on it. A saved certificate starts
  // with its own lines; lines that come in later (a bill added) start ticked at the billed qty.
  const [kept, setKept] = useState<Record<string, string>>(() => Object.fromEntries((tc?.lines ?? []).map((l) => [lineKey(l), l.qty])));
  const seen = useRef<Set<string>>(new Set((tc?.lines ?? []).map(lineKey)));
  const [pickable, setPickable] = useState<PickBill[]>([]);
  const [billSearch, setBillSearch] = useState("");
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const visits = useReturns();
  const { items: suppliers, onType: findSuppliers } = useItemSearch<Supplier>(`v1/companies/${companyId}/transaction-certificates/suppliers/`, [supplier], visits);
  const standards = useNamedList("certifications");
  const bodies = useNamedList("certification-bodies");
  const canAddMasters = session.user.is_owner || session.permissions.includes("masters.edit");
  const firstBill = hashParam("invoice");

  // Opened from a waiting bill: its supplier, its certification and the bill start the form.
  useEffect(() => {
    if (tc || !firstBill || standards.rows.length === 0) return;
    api<{ results: Waiting[] }>(`v1/companies/${companyId}/transaction-certificates/waiting/?page=all`).then((page) => {
      const w = page.results.find((r) => String(r.id) === firstBill);
      if (!w) return;
      setSupplier(String(w.supplier));
      setSupplierName(w.supplier_name);
      const named = standards.rows.find((s) => w.certifications.includes(s.name));
      if (named) setStandard(String(named.id));
      api<{ bills: Bill[] }>(`v1/companies/${companyId}/transaction-certificates/lines/?invoices=${w.id}`).then((d) => setBills(d.bills), setError);
    }, setError);
  }, [companyId, firstBill, tc, standards.rows]);

  // The lines the bills offer for the standard.
  const billIds = bills.map((b) => b.id).join(",");
  useEffect(() => {
    if (!standard || !billIds) {
      setOffered([]);
      return;
    }
    api<{ lines: Line[] }>(`v1/companies/${companyId}/transaction-certificates/lines/?standard=${standard}&invoices=${billIds}`).then((d) => {
      setOffered(d.lines);
      const fresh = d.lines.filter((l) => !seen.current.has(lineKey(l)));
      for (const l of fresh) seen.current.add(lineKey(l));
      if (fresh.length) setKept((k) => ({ ...k, ...Object.fromEntries(fresh.map((l) => [lineKey(l), l.billed_qty])) }));
    }, setError);
  }, [companyId, standard, billIds]);

  // The supplier's bills to add, as the person types.
  useEffect(() => {
    if (!supplier || !standard) {
      setPickable([]);
      return;
    }
    const t = window.setTimeout(() => {
      api<PickBill[]>(`v1/companies/${companyId}/transaction-certificates/bills/?supplier=${supplier}&standard=${standard}&q=${encodeURIComponent(billSearch)}`).then(setPickable, () => undefined);
    }, 250);
    return () => window.clearTimeout(t);
  }, [companyId, supplier, standard, billSearch]);

  const standardOptions = standards.rows
    .filter((s) => (s.needs_tc && s.is_active) || String(s.id) === standard)
    .map((s) => ({ value: String(s.id), label: s.name }));
  const supplierOptions = useMemo(() => {
    const opts = suppliers.filter((s) => s.is_active || String(s.id) === supplier).map((s) => ({ value: String(s.id), label: s.name }));
    if (supplier && !opts.some((o) => o.value === supplier)) opts.unshift({ value: supplier, label: supplierName });
    return opts;
  }, [suppliers, supplier, supplierName]);
  const addOptions = pickable
    .filter((b) => !bills.some((x) => x.id === b.id))
    .map((b) => ({ value: String(b.id), label: b.label, hint: b.waiting ? "Waiting for TC" : "Has a certificate" }));
  const addBill = (id: string) => {
    const b = pickable.find((x) => String(x.id) === id);
    if (b) setBills((bs) => [...bs, b]);
  };
  const pickSupplier = (v: string) => {
    if (v === supplier) return;
    setSupplier(v);
    setSupplierName(suppliers.find((s) => String(s.id) === v)?.name ?? "");
    setBills([]);
  };
  const toggle = (l: Line) =>
    setKept((k) => {
      const next = { ...k };
      const key = lineKey(l);
      if (key in next) delete next[key];
      else next[key] = l.billed_qty;
      return next;
    });

  const close = () =>
    closeThisTab(() => {
      window.location.hash = savedId ? `${base(companyId)}?view=${savedId}` : base(companyId);
    });
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setError("");
    setBusy(true);
    const payload = {
      number,
      tc_date: date,
      supplier: supplier ? Number(supplier) : null,
      standard: standard ? Number(standard) : null,
      body: body ? Number(body) : null,
      notes,
      invoices: bills.map((b) => b.id),
      lines: offered.filter((l) => lineKey(l) in kept).map((l) => ({ invoice_line: l.invoice_line, batch: l.batch, qty: kept[lineKey(l)] })),
    };
    try {
      const done = savedId
        ? await api<Certificate>(`v1/transaction-certificates/${savedId}/`, payload, "PATCH")
        : await api<Certificate>(`v1/companies/${companyId}/transaction-certificates/`, payload);
      announceSaved("transaction_certificate_saved", { id: done.id, name: done.number });
      if (!savedId) {
        setSavedId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSavedAt(timeOf(new Date().toISOString()));
    } catch (err) {
      setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    setBusy(false);
  };
  const keptCount = offered.filter((l) => lineKey(l) in kept).length;
  return (
    <section className="page item-edit">
      <PageHeader
        title={savedId && !tc ? "Edit Transaction Certificate" : props.title}
        sub={savedAt ? `Saved at ${savedAt}. Add the certificate's PDF under Attachments.` : "The certificate from the seller's certification body. Nothing is posted to the books."}
        crumbs={crumbs(companyId)}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <button type="submit" form="tc-form" disabled={busy}>
              Save
            </button>
          </>
        }
      />
      <form id="tc-form" className="doc-page" onSubmit={save}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{supplierName || "Transaction Certificate"}</p>
            <p className="item-sub">
              <b>{number || "New certificate"}</b>
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Certificate" open required>
            <Fields>
              <Field name="TC Number" required>
                <input required maxLength={60} value={number} onChange={(e) => setNumber(e.target.value)} placeholder="As printed on the certificate" />
              </Field>
              <Field name="TC Date" required short>
                <input type="date" required max={today()} value={date} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field name="Standard" required hint={'The certifications ticked "Needs Transaction Certificate" in Masters › Certifications.'}>
                <Combobox ariaLabel="Standard" required value={standard} onChange={setStandard} placeholder="e.g. NPOP Organic" options={standardOptions} />
              </Field>
              <Field name="Supplier" required hint="The seller named on the certificate.">
                <Combobox ariaLabel="Supplier" required value={supplier} onChange={pickSupplier} onType={findSuppliers} placeholder="Type the supplier's name…" options={supplierOptions} />
              </Field>
              <Field name="Certification Body" hint="Who issued it. One supplier may use several bodies: pick the one on this certificate.">
                <Combobox
                  ariaLabel="Certification Body"
                  value={body}
                  onChange={setBody}
                  empty="Not given"
                  placeholder="e.g. OneCert International"
                  options={bodies.rows.filter((b) => b.is_active || String(b.id) === body).map((b) => ({ value: String(b.id), label: b.name }))}
                  create={canAddMasters ? creatable("certification_body", "certification-bodies", bodies.refresh) : undefined}
                />
              </Field>
              <Field name="Notes" span={3}>
                <input maxLength={500} value={notes} onChange={(e) => setNotes(e.target.value)} />
              </Field>
            </Fields>
          </Fold>
          <Fold title="Bills Covered" open summary={bills.length ? `${bills.length} ${bills.length === 1 ? "bill" : "bills"}` : undefined}>
            {!supplier || !standard ? (
              <p className="small">Pick the standard and the supplier first: their bills with items ticked with that standard can then be added.</p>
            ) : (
              <>
                {bills.length > 0 && (
                  <div className="table-scroll">
                    <table className="grid po-lines">
                      <thead>
                        <tr>
                          <th>Purchase Invoice</th>
                          <th>Their Invoice</th>
                          <th>Bill Date</th>
                          <th>Goods Receipt</th>
                          <th className="num">Bill Value ₹</th>
                          <th className="no-print" />
                        </tr>
                      </thead>
                      <tbody>
                        {bills.map((b) => (
                          <tr key={b.id}>
                            <td>
                              <a href={billHref(companyId, b.id)} target="_blank" rel="noopener">
                                {b.number}
                              </a>
                            </td>
                            <td>{b.bill_no}</td>
                            <td>{dmy(b.bill_date)}</td>
                            <td>{b.receipts.map((r) => r.number).join(", ")}</td>
                            <td className="num">{money(b.total)}</td>
                            <td className="no-print">
                              <button type="button" className="link danger" onClick={() => setBills((bs) => bs.filter((x) => x.id !== b.id))}>
                                Remove
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
                <div style={{ marginTop: 8, maxWidth: 520 }}>
                  <Combobox ariaLabel="Add a bill" value="" onChange={addBill} onType={setBillSearch} placeholder="Add a bill… (our bill no or their bill no)" options={addOptions} />
                </div>
              </>
            )}
          </Fold>
          <Fold title="Batches Covered" open summary={offered.length ? `${keptCount} of ${offered.length}` : undefined}>
            {offered.length === 0 ? (
              <p className="small">The batches of the bills' items ticked with the standard show here once bills are added.</p>
            ) : (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th className="no-print">Covered</th>
                      <th>Item</th>
                      <th>Batch</th>
                      <th>Bill</th>
                      <th className="num">Billed Qty</th>
                      <th className="num">Qty On TC</th>
                      <th>Unit</th>
                      <th>Check</th>
                    </tr>
                  </thead>
                  <tbody>
                    {offered.map((l) => {
                      const key = lineKey(l);
                      const on = key in kept;
                      const q = Number(kept[key] || 0);
                      const billed = Number(l.billed_qty);
                      return (
                        <tr key={key} className={on ? undefined : "off"}>
                          <td className="no-print">
                            <input type="checkbox" aria-label={`Covered: ${l.item_name} ${l.batch_number}`} checked={on} onChange={() => toggle(l)} />
                          </td>
                          <td>
                            {l.item_name}
                            <div className="small">
                              {l.item_number} · HSN {l.hsn}
                            </div>
                          </td>
                          <td>{l.batch_number ? <BatchLink id={l.batch} number={l.batch_number} newTab /> : <span className="small">No batch</span>}</td>
                          <td>{l.invoice_number}</td>
                          <td className="num">{qtyText(l.billed_qty)}</td>
                          <td className="num">
                            {on && (
                              <input
                                className="num"
                                inputMode="decimal"
                                aria-label={`Qty on TC of ${l.item_name} ${l.batch_number}`}
                                value={kept[key]}
                                onChange={(e) => setKept((k) => ({ ...k, [key]: e.target.value }))}
                              />
                            )}
                          </td>
                          <td>{l.unit_name}</td>
                          <td>
                            {!on ? (
                              ""
                            ) : q > billed ? (
                              <span className="late-days">More than billed</span>
                            ) : q < billed ? (
                              <span className="warn">
                                {qtyText(String(billed - q))} {l.unit_name} less than billed
                              </span>
                            ) : (
                              <span className="ok-note">✓</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <p className="small">Untick a batch the certificate leaves out. Qty On TC cannot be more than billed; less is allowed (a certificate may give the net weight).</p>
          </Fold>
        </div>
        <DocSide type="transaction_certificate" id={savedId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function CertificateView({ companyId, id, canCreate }: { companyId: number; id: number; canCreate: boolean }) {
  const [tc, setTc] = useState<Certificate | null>(null);
  const [error, setError] = useState<unknown>("");
  const [asking, setAsking] = useState(false);
  const load = useCallback(() => api<Certificate>(`v1/transaction-certificates/${id}/`).then(setTc, setError), [id]);
  useEffect(() => {
    load();
  }, [load]);
  useCreated("transaction_certificate_saved", (c) => {
    if (c.id === id) load();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const remove = async () => {
    try {
      await api(`v1/transaction-certificates/${id}/`, undefined, "DELETE");
      announceSaved("transaction_certificate_saved", { id, name: "" });
      window.location.hash = base(companyId);
    } catch (err) {
      setError(err);
      setAsking(false);
    }
  };
  if (!tc)
    return (
      <section className="page">
        <PageHeader title="Transaction Certificate" crumbs={crumbs(companyId)} />
        <ErrorNote error={error} />
      </section>
    );
  const covers = `Covers ${tc.bills.length} ${tc.bills.length === 1 ? "bill" : "bills"}, ${tc.batch_count} ${tc.batch_count === 1 ? "batch" : "batches"}`;
  const entered = `entered by ${tc.created_by_name} on ${dmy(tc.created_at)}`;
  const changed = tc.updated_by_name ? `changed by ${tc.updated_by_name} on ${dmy(tc.updated_at)} at ${timeOf(tc.updated_at)}` : "";
  return (
    <section className="page item-edit">
      <PageHeader
        title={`Transaction Certificate ${tc.number}`}
        sub={[covers, entered, changed].filter(Boolean).join(" · ")}
        crumbs={crumbs(companyId)}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {canCreate && (
              <button type="button" className="link danger" onClick={() => setAsking(true)}>
                Delete
              </button>
            )}
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${tc.id}`)}>
                Edit
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <ErrorNote error={error} />
          {asking && (
            <div className="use-note">
              Delete certificate {tc.number}? Its bills go back to waiting for a certificate.{" "}
              <button type="button" className="link danger" onClick={remove}>
                Delete
              </button>{" "}
              <button type="button" className="link" onClick={() => setAsking(false)}>
                Keep It
              </button>
            </div>
          )}
          <Fold title="Certificate" open>
            <Fields>
              <Field name="TC Number">{tc.number}</Field>
              <Field name="TC Date">{dmy(tc.tc_date)}</Field>
              <Field name="Standard">{tc.standard_name}</Field>
              <Field name="Supplier">{tc.supplier_name}</Field>
              <Field name="Certification Body">{tc.body_name || "Not given"}</Field>
              {tc.notes && (
                <Field name="Notes" span={3}>
                  {tc.notes}
                </Field>
              )}
            </Fields>
          </Fold>
          <Fold title="Bills Covered" open summary={`${tc.bills.length}`}>
            <table className="grid po-lines">
              <thead>
                <tr>
                  <th>Purchase Invoice</th>
                  <th>Their Invoice</th>
                  <th>Bill Date</th>
                  <th>Goods Receipt</th>
                  <th className="num">Bill Value ₹</th>
                </tr>
              </thead>
              <tbody>
                {tc.bills.map((b) => (
                  <tr key={b.id}>
                    <td>
                      <a href={billHref(companyId, b.id)}>{b.number}</a>
                    </td>
                    <td>{b.bill_no}</td>
                    <td>{dmy(b.bill_date)}</td>
                    <td>{b.receipts.map((r) => r.number).join(", ")}</td>
                    <td className="num">{money(b.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Fold>
          <Fold title="Batches Covered" open summary={`${tc.batch_count}`}>
            <table className="grid po-lines">
              <thead>
                <tr>
                  <th>Item</th>
                  <th>Batch</th>
                  <th>Bill</th>
                  <th className="num">Billed Qty</th>
                  <th className="num">Qty On TC</th>
                  <th>Unit</th>
                </tr>
              </thead>
              <tbody>
                {(tc.lines ?? []).map((l) => (
                  <tr key={lineKey(l)}>
                    <td>
                      {l.item_name}
                      <div className="small">
                        {l.item_number} · HSN {l.hsn}
                      </div>
                    </td>
                    <td>{l.batch_number ? <BatchLink id={l.batch} number={l.batch_number} /> : <span className="small">No batch</span>}</td>
                    <td>{l.invoice_number}</td>
                    <td className="num">{qtyText(l.billed_qty)}</td>
                    <td className="num">{qtyText(l.qty)}</td>
                    <td>{l.unit_name}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Fold>
          <Connections companyId={companyId} kind="transaction_certificate" id={tc.id} stamp={tc.updated_at} />
        </div>
        <DocSide type="transaction_certificate" id={tc.id} onChange={load} />
      </div>
    </section>
  );
}

// On a batch's page ------------------------------------------------------------------------------

type BatchCertificate = {
  id: number;
  company: number;
  number: string;
  tc_date: string;
  standard_name: string;
  body_name: string;
  supplier_name: string;
  qty: string;
  unit_name: string;
  invoice: number;
  invoice_number: string;
};

/** The certificates that cover a batch (Batches.tsx); nothing when there are none. */
export function BatchCertificates({ batchId }: { batchId: number }) {
  const [rows, setRows] = useState<BatchCertificate[]>([]);
  useEffect(() => {
    api<BatchCertificate[]>(`v1/batches/${batchId}/transaction-certificates/`).then(setRows, () => setRows([]));
  }, [batchId]);
  if (rows.length === 0) return null;
  return (
    <SidePanel title="Transaction Certificates">
      {rows.map((r) => (
        <p key={`${r.id}-${r.invoice}`} className="small">
          <a href={`#/companies/${r.company}/transaction-certificates?view=${r.id}`}>
            <b>{r.number}</b>
          </a>{" "}
          dated {dmy(r.tc_date)}
          <br />
          {[r.standard_name, r.body_name, `${qtyText(r.qty)} ${r.unit_name}`, `bill ${r.invoice_number}`].filter(Boolean).join(" · ")}
        </p>
      ))}
    </SidePanel>
  );
}
