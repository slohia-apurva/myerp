import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, upload, API_ROOT } from "./api";
import { Attachments } from "./Attachments";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { StatementMail } from "./Payables";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";

/** Reports › Sales › GST and E-invoice › TDS Deducted by Customers (Sidharth, 2026-12-16, preview
 * mockups/tds-deducted-by-customers/1): the TDS customers held back on our receipts, checked against Form 26AS. */

type Row = {
  key: string;
  customer_id: number | null;
  customer: string;
  tan: string;
  bill: string;
  bill_id: number | null;
  bill_date: string | null;
  bill_amount: string | null;
  receipt_id: number | null;
  receipt: string;
  date: string;
  section: string;
  tds: string | null;
  as_tds: string | null;
  as_section: string;
  as_date: string | null;
  as_booking: string;
  status: "matched" | "section" | "differs" | "missing" | "no_tan" | "not_in_books" | "no_file";
  status_label: string;
  form16a: Cert | null;
};
type Cert = { id: number; certificate_no: string; amount: string; received_on: string };
type Quarter = { quarter: string; name: string; deducted: string; in_26as: string; gap: string; f16a_received: number; f16a_due: number; now: boolean };
type Summary = {
  deducted: string;
  customers: number;
  in_26as: string;
  not_in_26as: string;
  claimable: string;
  f16a_received: number;
  by_quarter: Quarter[];
  watch: { kind: string; label: string; note: string }[];
};
type Upload = { year: string; file_name: string; uploaded_at: string | null; uploaded_by: string; lines: number };
type Report = Paged<Row> & {
  company_name: string;
  quarters: { value: string; label: string }[];
  customers: { id: number; name: string }[];
  quarter: string;
  quarter_name: string;
  upload: Upload | null;
  can_upload: boolean;
  summary: Summary;
  totals: { tds: string; as_tds: string };
};

const SHOW = [
  { value: "all", label: "All" },
  { value: "missing", label: "Not in 26AS" },
  { value: "differs", label: "Amount differs" },
  { value: "matched", label: "In 26AS" },
  { value: "not_in_books", label: "Not in our books" },
  { value: "no_tan", label: "No TAN" },
];
const STATUS_PILL: Record<Row["status"], string> = {
  matched: "on",
  section: "warn",
  differs: "warn",
  missing: "solid-bad",
  no_tan: "",
  not_in_books: "warn",
  no_file: "",
};
const WATCH_PILL: Record<string, string> = { f16a: "warn", not_deposited: "solid-bad", missing: "solid-bad", section: "warn", no_tan: "", not_in_books: "warn", no_file: "warn" };
const whole = (v: string) => rupees(v).replace(/\.00$/, "");
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

/** "Form 16A Received…": the certificate a customer gave for the quarter, with its PDF in Attachments. */
function CertPopup(props: { url: string; row: Row; quarter: string; quarterName: string; onClose: () => void; onSaved: () => void }) {
  const { row } = props;
  const [cert, setCert] = useState<Cert | null>(row.form16a);
  const [number, setNumber] = useState(row.form16a?.certificate_no ?? "");
  const [amount, setAmount] = useState(row.form16a?.amount ?? row.tds ?? "");
  const [received, setReceived] = useState(row.form16a?.received_on ?? new Date().toISOString().slice(0, 10));
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const save = () => {
    setBusy(true);
    setError("");
    api<Cert>(`${props.url}form-16a/`, { customer: row.customer_id, quarter: props.quarter, certificate_no: number, amount, received_on: received })
      .then((c) => {
        setCert(c);
        props.onSaved();
      }, setError)
      .finally(() => setBusy(false));
  };
  const remove = () => {
    if (!cert) return;
    setBusy(true);
    setError("");
    api(`${props.url}form-16a/${cert.id}/`, undefined, "DELETE")
      .then(() => {
        props.onSaved();
        props.onClose();
      }, setError)
      .finally(() => setBusy(false));
  };
  return (
    <div className="popup-back" role="presentation">
      <div className="popup" role="dialog" aria-modal="true" aria-label="Form 16A">
        <h3>
          Form 16A: {row.customer}, {props.quarterName}
        </h3>
        <div className="row">
          <label>
            Certificate No
            <input value={number} maxLength={30} onChange={(e) => setNumber(e.target.value)} />
          </label>
          <label>
            TDS on Certificate ₹
            <input className="num" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </label>
          <label>
            Received On
            <input type="date" value={received} max="9999-12-31" onChange={(e) => setReceived(e.target.value)} />
          </label>
        </div>
        <ErrorNote error={error} />
        {cert ? <Attachments type="form_16a" id={cert.id} /> : <p className="small">Save first, then add the certificate PDF here.</p>}
        <div className="popup-actions">
          <button type="button" disabled={busy} onClick={save}>
            Save
          </button>
          {cert && (
            <button type="button" className="link danger" disabled={busy} onClick={remove}>
              Remove
            </button>
          )}
          <button type="button" className="secondary" onClick={props.onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

/** Reports › Sales › TDS Deducted by Customers. */
export function TdsDeductedByCustomersPage({ companyId }: { companyId: number }) {
  const [quarter, setQuarter] = useKept("TdsCustomers.quarter", "");
  const [customer, setCustomer] = useKept("TdsCustomers.customer", "");
  const [show, setShow] = useKept("TdsCustomers.show", "all");
  const [page, setPage] = useKept("TdsCustomers.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const [stamp, setStamp] = useState(0);
  const file = useRef<HTMLInputElement>(null);
  const [certFor, setCertFor] = useState<Row | null>(null);
  const [askFor, setAskFor] = useState<Row | null>(null);
  const [asked, setAsked] = useState("");
  const canAct = !!data?.can_upload;
  const quarterNow = data?.quarter ?? "";
  const s = data?.summary;

  const link = (href: string, text: string) => (
    <a
      href={href}
      onClick={(e) => {
        e.preventDefault();
        openTab(href);
      }}
    >
      {text}
    </a>
  );
  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "customer",
        label: "Customer · TAN",
        fixed: true,
        search: "customer_text",
        cell: (r) => (
          <>
            {r.customer_id ? link(`#/companies/${companyId}/ledgers?open=${r.customer_id}`, r.customer) : r.customer}
            <div className="small">{r.tan ? `TAN ${r.tan}` : "No TAN"}</div>
          </>
        ),
        text: (r) => `${r.customer}${r.tan ? ` · ${r.tan}` : ""}`,
      },
      {
        key: "bill",
        label: "Invoice",
        standard: true,
        search: "bill_text",
        cell: (r) => (
          <>
            {r.bill_id ? link(`#/companies/${companyId}/sales-invoices?view=${r.bill_id}`, r.bill) : r.bill}
            <div className="small">{dmy(r.bill_date)}</div>
          </>
        ),
        text: (r) => [r.bill, dmy(r.bill_date)].filter(Boolean).join(" "),
      },
      { key: "bill_amount", label: "Invoice ₹", standard: true, num: true, cell: (r) => (r.bill_amount ? whole(r.bill_amount) : ""), text: (r) => (r.bill_amount ? rupees(r.bill_amount) : "") },
      {
        key: "receipt",
        label: "Receipt",
        standard: true,
        search: "receipt_text",
        sort: false,
        cell: (r) =>
          r.receipt_id ? (
            <>
              {link(`#/companies/${companyId}/receipts?form=${r.receipt_id}`, r.receipt)}
              <div className="small">{dmy(r.date)}</div>
            </>
          ) : (
            ""
          ),
        text: (r) => (r.receipt_id ? `${r.receipt} ${dmy(r.date)}` : ""),
      },
      { key: "section", label: "Section", standard: true, search: "section_text", cell: (r) => r.section || r.as_section, text: (r) => r.section || r.as_section },
      { key: "tds", label: "TDS in Receipt ₹", standard: true, num: true, cell: (r) => (r.tds ? rupees(r.tds) : "—"), text: (r) => (r.tds ? rupees(r.tds) : "") },
      {
        key: "as_tds",
        label: "26AS ₹",
        standard: true,
        num: true,
        cell: (r) =>
          r.as_tds ? (
            <>
              {rupees(r.as_tds)}
              <div className="small">
                {r.as_section} · {dmy(r.as_date)}
                {r.as_booking && r.as_booking !== "F" ? <span className="late"> · booked {r.as_booking}</span> : null}
              </div>
            </>
          ) : (
            "—"
          ),
        text: (r) => (r.as_tds ? rupees(r.as_tds) : ""),
      },
      {
        key: "status",
        label: "26AS",
        standard: true,
        cell: (r) => <span className={`pill ${STATUS_PILL[r.status]}`}>{r.status === "matched" ? "In 26AS ✓" : r.status_label}</span>,
        text: (r) => r.status_label,
      },
      {
        key: "form16a",
        label: "Form 16A",
        standard: true,
        sort: false,
        cell: (r) =>
          !r.customer_id || !r.receipt_id ? (
            ""
          ) : r.form16a ? (
            <button type="button" className="link" disabled={!canAct} onClick={() => setCertFor(r)} title={`Received ${dmy(r.form16a.received_on)}`}>
              16A ✓ {r.form16a.certificate_no}
            </button>
          ) : (
            <>
              <span className="pill">Missing</span>
              {canAct && (
                <span className="no-print">
                  {" "}
                  <button type="button" className="link" onClick={() => setCertFor(r)}>
                    Received…
                  </button>{" "}
                  <button type="button" className="link" onClick={() => setAskFor(r)}>
                    Ask for 16A
                  </button>
                </span>
              )}
            </>
          ),
        text: (r) => (r.form16a ? `16A ✓ ${r.form16a.certificate_no}` : r.receipt_id ? "Missing" : ""),
      },
    ],
    [companyId, canAct],
  );
  const columns = useColumns<Row>("tds-deducted-by-customers", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("TdsCustomers", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams({ show });
    if (quarter) q.set("quarter", quarter);
    if (customer) q.set("customer", customer);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [show, quarter, customer, columns.sort, searches]);
  const url = `v1/companies/${companyId}/tds-deducted-by-customers/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page, stamp]);

  const onFile = (f: File | undefined) => {
    if (!f) return;
    const form = new FormData();
    form.append("file", f);
    setBusy(true);
    setError("");
    setNote("");
    upload<Upload & { tans_filled: string[] }>(`${url}upload/`, form)
      .then((r) => {
        const filled = r.tans_filled.length ? ` TAN filled in from 26AS for ${r.tans_filled.join(", ")}.` : "";
        setNote(`Form 26AS ${r.year} uploaded: ${plural(r.lines, "line", "lines")}.${filled}`);
        setPage(1);
        setStamp((x) => x + 1);
      })
      .catch(setError)
      .finally(() => {
        setBusy(false);
        if (file.current) file.current.value = "";
      });
  };

  const title = "TDS Deducted by Customers";
  const scope = [data?.company_name, data?.quarter_name].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${url}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [url, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${url}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const up = data?.upload;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: the TDS customers deducted from what they paid us, checked against Form 26AS.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Quarter
            <Combobox ariaLabel="Quarter" options={data?.quarters ?? []} value={quarter || data?.quarter || ""} onChange={(v) => change(setQuarter)(v || "")} />
          </label>
          <label>
            Customer
            <Combobox ariaLabel="Customer" options={(data?.customers ?? []).map((c) => ({ value: String(c.id), label: c.name }))} value={customer} empty="All customers" onChange={change(setCustomer)} />
          </label>
          <label>
            Show
            <Combobox ariaLabel="Show" options={SHOW} value={show} onChange={(v) => change(setShow)(v || "all")} />
          </label>
          {data?.can_upload && (
            <label>
              Form 26AS
              <input ref={file} type="file" accept=".txt,.zip,text/plain" hidden onChange={(e) => onFile(e.target.files?.[0])} />
              <button type="button" className="secondary" disabled={busy} onClick={() => file.current?.click()}>
                {busy ? "Uploading…" : "Upload Form 26AS text file…"}
              </button>
            </label>
          )}
        </div>
        <p className="small">
          {up
            ? `Form 26AS ${up.year}: ${up.file_name} · uploaded by ${up.uploaded_by}${up.uploaded_at ? ` on ${new Date(up.uploaded_at).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })}` : ""} · ${plural(up.lines, "line", "lines")}`
            : "No Form 26AS for this year yet. On TRACES: View Tax Credit (Form 26AS), View As Text, Export as Text; upload the .txt (or its zip)."}
        </p>
        {note && <p className="small">{note}</p>}
      </Section>
      <ErrorNote error={error} />
      {asked && <p className="use-note">{asked}</p>}
      {certFor && (
        <CertPopup url={url} row={certFor} quarter={quarterNow} quarterName={data?.quarter_name ?? ""} onClose={() => setCertFor(null)} onSaved={() => setStamp((x) => x + 1)} />
      )}
      {askFor && askFor.customer_id && (
        <StatementMail
          companyId={companyId}
          ledger={askFor.customer_id}
          query=""
          link={`${url}mail/${askFor.customer_id}/${quarterNow}/`}
          title="Email Customer: Ask for Form 16A"
          pdf=""
          onClose={() => setAskFor(null)}
          onSent={(to) => {
            setAskFor(null);
            setAsked(`Form 16A asked from ${askFor.customer} (${to.join(", ")}).`);
          }}
        />
      )}
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">TDS Deducted ₹</span>
            <span className="stat-value">{whole(s.deducted)}</span>
            <span className="stat-note">by {plural(s.customers, "customer", "customers")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">In 26AS ₹</span>
            <span className="stat-value">{whole(s.in_26as)}</span>
            <span className="stat-note">{up?.uploaded_at ? `uploaded ${new Date(up.uploaded_at).toLocaleDateString("en-IN")}` : "not uploaded"}</span>
          </div>
          <div className={`stat ${Number(s.not_in_26as) ? "bad" : ""}`}>
            <span className="stat-label">Not in 26AS ₹</span>
            <span className="stat-value">{whole(s.not_in_26as)}</span>
            <span className="stat-note">ask customer</span>
          </div>
          <div className={`stat ${s.f16a_received < s.customers ? "warn" : ""}`}>
            <span className="stat-label">Form 16A</span>
            <span className="stat-value">
              {s.f16a_received} of {s.customers}
            </span>
            <span className="stat-note">received</span>
          </div>
          <div className="stat">
            <span className="stat-label">Claimable ₹</span>
            <span className="stat-value">{whole(s.claimable)}</span>
            <span className="stat-note">credit in our return</span>
          </div>
        </div>
      )}
      <Section title="TDS Deducted">
        <div className="report-scroll">
          <table className="report pick" data-title="TDS Deducted">
            <thead>
              <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
              <tr>
                {shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                    {columns.heading(c)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data && data.results.length === 0 && (
                <tr>
                  <td colSpan={shown.length} className="small">
                    {Object.values(searches).some(Boolean) || show !== "all" ? "Nothing matches." : `No customer deducted TDS on our receipts in ${data.quarter_name}.`}
                  </td>
                </tr>
              )}
              {data?.results.map((r) => (
                <tr key={r.key}>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
              ))}
              {data && data.results.length > 0 && (
                <tr className="report-total">
                  {shown.map((c, i) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {i === 0 ? `Total: ${plural(data.count, "line", "lines")}` : c.key === "tds" ? rupees(data.totals.tds) : c.key === "as_tds" ? rupees(data.totals.as_tds) : ""}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pager data={data} noun="lines" onPage={setPage} />
      </Section>
      {s && (
        <div className="tds-boxes">
          <Section title="By Quarter">
            <table className="report">
              <thead>
                <tr>
                  <th>Quarter</th>
                  <th className="num">TDS Deducted ₹</th>
                  <th className="num">In 26AS ₹</th>
                  <th className="num">Gap ₹</th>
                  <th className="num">16A Received</th>
                </tr>
              </thead>
              <tbody>
                {s.by_quarter.map((q) => (
                  <tr key={q.quarter} className={q.now ? "picked" : undefined}>
                    <td>{q.now ? <b>{q.name}</b> : q.name}</td>
                    <td className="num">{rupees(q.deducted)}</td>
                    <td className="num">{rupees(q.in_26as)}</td>
                    <td className={`num ${Number(q.gap) ? "late" : ""}`}>{rupees(q.gap)}</td>
                    <td className={`num ${q.f16a_received < q.f16a_due ? "late" : ""}`}>{q.f16a_due ? `${q.f16a_received} of ${q.f16a_due}` : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
          <Section title="Watch">
            <table className="report watch">
              <tbody>
                {s.watch.length === 0 && (
                  <tr>
                    <td className="small">Nothing to watch.</td>
                  </tr>
                )}
                {s.watch.map((w, i) => (
                  <tr key={`${w.kind}-${i}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td className="small">{w.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        TDS here is what customers held back on our receipts ("TDS Deducted" on the Receipt). A customer is found in Form 26AS by the "TAN" on its ledger (beside "PAN"); an upload fills in a
        missing TAN when the 26AS name is the customer's name. Each receipt line pairs with a 26AS line of the same amount (within ₹1), else a line of the same quarter ("Amount differs").
        "Claimable" counts paired lines booked F (final) in 26AS. TDS Receivable is posted by the Receipt, not here.
      </p>
    </section>
  );
}
