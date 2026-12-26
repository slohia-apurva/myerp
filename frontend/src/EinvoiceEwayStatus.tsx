import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";

/** Reports › Sales › GST and E-invoice › E-invoice and E-way Bill Status (Sidharth, 2026-12-16, preview
 * mockups/einvoice-eway-status/1). */

type Row = {
  key: string;
  kind: "invoice" | "note";
  page: string;
  id: number;
  number: string;
  date: string;
  customer: string;
  type: string;
  value: string;
  cancelled: boolean;
  einv: string;
  einv_label: string;
  irn_on: string | null;
  eway: string;
  eway_label: string;
  eway_no: string;
  valid_until: string | null;
  action: string;
};
type Summary = {
  documents: number;
  invoices: number;
  notes: number;
  irn_missing: number;
  eway_missing: number;
  part_b: number;
  expiring: number;
  done: number;
  counts: { action: number; all: number; cancelled: number };
  eway_limit: string;
  api: boolean;
  by_status: { label: string; einvoice: number | null; eway: number }[];
  watch: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & { company_name: string; branches: Pick[]; summary: Summary };

const DOCS = [
  { value: "all", label: "Invoices and Credit Notes" },
  { value: "invoices", label: "Invoices" },
  { value: "notes", label: "Credit Notes" },
];
const TABS: [string, string][] = [
  ["action", "Needs Action"],
  ["all", "All Documents"],
  ["cancelled", "Cancelled"],
];
const EINV_PILL: Record<string, string> = { made: "on", missing: "bad", not_needed: "", cancelled: "" };
const EWAY_PILL: Record<string, string> = { valid: "on", needed: "bad", part_b: "warn", expiring: "warn", expired: "bad", under: "", none: "", cancelled: "" };
const WATCH_PILL: Record<string, string> = { late: "solid-bad", expiring: "warn", expired: "solid-bad", window: "" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const when = (t: string | null) => {
  if (!t) return "";
  const d = new Date(t);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getDate())}-${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
};
const isToday = (t: string | null) => !!t && new Date(t).toDateString() === new Date().toDateString();

function Link({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      onClick={(e) => {
        e.preventDefault();
        openTab(href);
      }}
    >
      {children}
    </a>
  );
}

/** Reports › Sales › E-invoice and E-way Bill Status: every sales invoice and credit note with its IRN and e-way bill. */
export function EinvoiceEwayStatusPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("EinvoiceStatus.from", monthStart());
  const [to, setTo] = useKept("EinvoiceStatus.to", today());
  const [doc, setDoc] = useKept("EinvoiceStatus.doc", "all");
  const [tab, setTab] = useKept("EinvoiceStatus.tab", "action");
  const [branch, setBranch] = useKept("EinvoiceStatus.branch", "");
  const [page, setPage] = useKept("EinvoiceStatus.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const base = `#/companies/${companyId}`;

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "number",
        label: "Document · Date",
        fixed: true,
        search: "number",
        cell: (r) => (
          <>
            <Link href={`${base}/${r.page}?view=${r.id}`}>{r.number}</Link>
            <div className="small">{dmy(r.date)}</div>
          </>
        ),
        text: (r) => `${r.number} ${dmy(r.date)}`,
      },
      { key: "customer", label: "Customer", standard: true, search: "customer_text", cell: (r) => r.customer, text: (r) => r.customer },
      { key: "type", label: "Type", standard: true, search: "type_text", cell: (r) => r.type, text: (r) => r.type },
      { key: "value", label: "Value ₹", standard: true, num: true, cell: (r) => rupees(r.value), text: (r) => rupees(r.value) },
      { key: "einvoice", label: "E-invoice", standard: true, cell: (r) => <span className={`pill ${EINV_PILL[r.einv] ?? ""}`}>{r.einv_label}</span>, text: (r) => r.einv_label },
      { key: "irn_on", label: "IRN On", standard: true, sort: false, nowrap: true, cell: (r) => when(r.irn_on) || "—", text: (r) => when(r.irn_on) },
      {
        key: "eway",
        label: "E-way Bill",
        standard: true,
        cell: (r) => (
          <>
            <span className={`pill ${EWAY_PILL[r.eway] ?? ""}`}>{r.eway_label}</span>
            {r.eway_no && <div className="small">{r.eway_no}</div>}
          </>
        ),
        text: (r) => `${r.eway_label} ${r.eway_no}`.trim(),
      },
      {
        key: "valid",
        label: "Valid Till",
        standard: true,
        nowrap: true,
        cell: (r) =>
          r.valid_until ? (
            <>
              till {when(r.valid_until)}
              {isToday(r.valid_until) && <span className="late"> today</span>}
            </>
          ) : (
            "—"
          ),
        text: (r) => when(r.valid_until),
      },
      {
        key: "action",
        label: "Action",
        standard: true,
        sort: false,
        cell: (r) =>
          r.action ? (
            <button type="button" className={r.action === "Make e-invoice" ? "" : "secondary"} title="Opens the document, where this is done" onClick={() => openTab(`${base}/${r.page}?view=${r.id}`)}>
              {r.action}
            </button>
          ) : (
            ""
          ),
        text: (r) => r.action,
      },
    ],
    [base],
  );
  const columns = useColumns<Row>("einvoice-eway-status", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("EinvoiceStatus", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("doc", doc);
    q.set("tab", tab);
    if (branch) q.set("branch", branch);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, doc, tab, branch, columns.sort, searches]);
  const url = `v1/companies/${companyId}/einvoice-eway-status/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "E-invoice and E-way Bill Status";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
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
  const limit = s ? `₹${rupees(s.eway_limit).replace(/\.00$/, "")}` : "the limit";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every sales invoice and credit note with its e-invoice (IRN) and e-way bill: what is missing, expiring or needs Part B.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Document
            <Combobox ariaLabel="Document" options={DOCS} value={doc} onChange={(v) => change(setDoc)(v || "all")} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Documents</span>
            <span className="stat-value">{s.documents.toLocaleString("en-IN")}</span>
            <span className="stat-note">
              {plural(s.invoices, "invoice", "invoices")}, {plural(s.notes, "note", "notes")}
            </span>
          </div>
          <div className={`stat ${s.irn_missing ? "bad" : ""}`}>
            <span className="stat-label">IRN Missing</span>
            <span className="stat-value">{s.irn_missing}</span>
            <span className="stat-note">registered customers</span>
          </div>
          <div className={`stat ${s.eway_missing ? "bad" : ""}`}>
            <span className="stat-label">E-way Missing</span>
            <span className="stat-value">{s.eway_missing}</span>
            <span className="stat-note">goods over {limit}</span>
          </div>
          <div className={`stat ${s.part_b ? "warn" : ""}`}>
            <span className="stat-label">Part B Missing</span>
            <span className="stat-value">{s.part_b}</span>
            <span className="stat-note">no vehicle</span>
          </div>
          <div className={`stat ${s.expiring ? "warn" : ""}`}>
            <span className="stat-label">Expiring 24 h</span>
            <span className="stat-value">{s.expiring}</span>
            <span className="stat-note">in transit</span>
          </div>
          <div className="stat">
            <span className="stat-label">All Done</span>
            <span className="stat-value">{s.done.toLocaleString("en-IN")}</span>
          </div>
        </div>
      )}
      <div className="recon-tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => change(setTab)(key)}>
            {label}
            {s ? ` (${s.counts[key as keyof Summary["counts"]].toLocaleString("en-IN")})` : ""}
          </button>
        ))}
      </div>
      <div className="report-scroll">
        <table className="report pick" data-title="Documents">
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : tab === "action" ? "Nothing needs action in these dates." : "No documents in these dates."}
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
                  <td key={c.key}>{i === 0 ? `Total: ${plural(data.count, "document", "documents")}` : ""}</td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="documents" onPage={setPage} />
      {s && (
        <div className="tds-boxes">
          <Section title="By Status">
            <table className="report">
              <thead>
                <tr>
                  <th>Status</th>
                  <th className="num">E-invoice</th>
                  <th className="num">E-way Bill</th>
                </tr>
              </thead>
              <tbody>
                {s.by_status.map((x) => (
                  <tr key={x.label}>
                    <td>{x.label}</td>
                    <td className="num">{x.einvoice ?? ""}</td>
                    <td className="num">{x.eway}</td>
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
                    <td className="small">Nothing to watch in these dates.</td>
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
        The limits shown (e-way bill above {limit}, days to report an IRN, hours to cancel one) come from dated GST settings, not code. An e-invoice is needed for registered business customers, SEZs
        and exports; an e-way bill for goods worth more than the limit. The buttons open the document: "Make e-invoice", "Add Vehicle" (Part B) and "Extend" work there through the Sandbox connection
        {s && !s.api ? ', which is switched off for now, so the document\'s "Download JSON" gives the file for the portal and the IRN and e-way number are typed on the invoice' : ""}.
      </p>
    </section>
  );
}
