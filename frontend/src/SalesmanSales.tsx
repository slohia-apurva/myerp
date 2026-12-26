import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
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
import { FoldAll, useOpenRows } from "./FoldAll";

/** Reports › Sales › Salesman-wise › Salesman-wise Sales and Commission (Sidharth, 2026-12-16, preview
 * mockups/salesman-sales-commission/2: the fold-out customers sit under the main column headings). */

type Row = {
  key: string;
  id: number | null;
  name: string;
  customers: number;
  invoices: number;
  sales: string;
  notes: string;
  net: string;
  target: string | null;
  achieved: string | null;
  collected: string | null;
  rate: string | null;
  rates_changed: boolean;
  commission: string | null;
  last_year: string | null;
};
type Customer = { id: number; name: string; invoices: number; sales: string; notes: string; net: string; collected: string; rate: string | null; commission: string | null };
type Summary = {
  net: string;
  target: string;
  vs_target: string | null;
  collected: string | null;
  collected_pct?: string | null;
  commission: string;
  basis: string;
  top: { name: string; net: string } | null;
  nobody: { net: string; invoices: number } | null;
  months: { people: string[]; months: { short: string; values: string[] }[] };
  watch: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  salesmen: Pick[];
  summary: Summary;
  totals: { customers: number; invoices: number; sales: string; notes: string; net: string; target: string; collected: string; commission: string; last_year: string };
};

const BASES = [
  { value: "net", label: "Net Sales" },
  { value: "collected", label: "Collected" },
];
const WATCH_PILL: Record<string, string> = { below: "warn", returns: "solid-bad", nobody: "warn", terms: "warn", uncollected: "warn" };
const COLOURS = ["#1f7a4d", "#5aa9e6", "#e0a526", "#9b6ad6", "#d9534f"];
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const pct = (v: string | null) => (v === null ? "" : `${Number(v)}%`);
const lakh = (v: string) => `₹${(Number(v) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 1 })} lakh`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));

/** A salesman's customers, as rows of the main table (Sidharth, 2026-12-16). */
function CustomerRows({ url, columns }: { url: string; columns: ReportColumn<Row>[] }) {
  const [lines, setLines] = useState<Customer[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Customer[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error || lines.length === 0)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length} className="fold-indent small">
          {error ? <ErrorNote error={error} /> : lines === null ? "Loading…" : "No sales in these dates."}
        </td>
      </tr>
    );
  const cellOf = (key: string, x: Customer): React.ReactNode => {
    switch (key) {
      case "name":
        return x.name;
      case "invoices":
        return x.invoices.toLocaleString("en-IN");
      case "sales":
      case "notes":
      case "net":
        return rupees(x[key]);
      case "rate":
        return pct(x.rate);
      case "commission":
        return x.commission === null ? "" : rupees(x.commission);
      case "collected":
        return Number(x.collected) ? rupees(x.collected) : "";
      default:
        return "";
    }
  };
  return (
    <>
      {lines.map((x, i) => (
        <tr key={x.id} className={`note-fold${i === lines.length - 1 ? " last" : ""}`}>
          <td className="no-print" />
          {columns.map((c, k) => (
            <td key={c.key} className={c.num ? "num" : k === 0 ? "fold-indent" : undefined}>
              {cellOf(c.key, x)}
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** Net sales by month, one bar per salesman (the five biggest). */
function MonthBars({ data }: { data: Summary["months"] }) {
  const W = 460;
  const H = 150;
  const pad = 20;
  const left = 46;
  const values = data.months.flatMap((m) => m.values.map(Number));
  const peak = Math.max(1, ...values);
  const slot = (W - left - 10) / Math.max(data.months.length, 1);
  const n = Math.max(data.people.length, 1);
  const bw = Math.min(22, (slot * 0.8) / n);
  const y = (v: number) => pad + H - (Math.max(v, 0) / peak) * H;
  return (
    <>
      <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Net sales by month">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={W} y1={y(f * peak)} y2={y(f * peak)} stroke="#e7ebef" />
            <text x={left - 6} y={y(f * peak) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
              ₹{((f * peak) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 1 })}L
            </text>
          </g>
        ))}
        {data.months.map((m, i) => {
          const x0 = left + slot * i + (slot - bw * n) / 2;
          return (
            <g key={`${m.short}-${i}`}>
              {m.values.map((v, k) => (
                <rect key={k} x={x0 + k * bw} y={y(Number(v))} width={bw - 2} height={Math.max(y(0) - y(Number(v)), Number(v) > 0 ? 1 : 0)} fill={COLOURS[k % COLOURS.length]}>
                  <title>{`${data.people[k]} ${m.short}: ₹${rupees(v)}`}</title>
                </rect>
              ))}
              <text x={left + slot * i + slot / 2} y={pad + H + 16} fontSize="12" textAnchor="middle" fill="#3e4c59">
                {m.short}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="small">
        {data.people.map((p, k) => (
          <span key={p} style={{ marginRight: 14 }}>
            <span style={{ display: "inline-block", width: 10, height: 10, background: COLOURS[k % COLOURS.length], marginRight: 4 }} />
            {p}
          </span>
        ))}
      </p>
    </>
  );
}

/** Reports › Sales › Salesman-wise Sales and Commission: each salesman's sales, credit notes, target, collections
 * and commission for the period. */
export function SalesmanSalesPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SalesmanSales.from", monthStart());
  const [to, setTo] = useKept("SalesmanSales.to", today());
  const [basis, setBasis] = useKept("SalesmanSales.basis", "net");
  const [salesman, setSalesman] = useKept("SalesmanSales.salesman", "");
  const [branch, setBranch] = useKept("SalesmanSales.branch", "");
  const [lastYear, setLastYear] = useKept("SalesmanSales.lastYear", false);
  const [page, setPage] = useKept("SalesmanSales.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      { key: "name", label: "Salesman", fixed: true, search: "name", cell: (r) => (r.id ? r.name : <i>{r.name}</i>), text: (r) => r.name },
      { key: "customers", label: "Customers", standard: true, num: true, cell: (r) => r.customers.toLocaleString("en-IN"), text: (r) => String(r.customers) },
      { key: "invoices", label: "Invoices", standard: true, num: true, cell: (r) => r.invoices.toLocaleString("en-IN"), text: (r) => String(r.invoices) },
      { key: "sales", label: "Sales ₹", standard: true, num: true, cell: (r) => rupees(r.sales), text: (r) => rupees(r.sales) },
      { key: "notes", label: "Credit Notes ₹", standard: true, num: true, cell: (r) => rupees(r.notes), text: (r) => rupees(r.notes) },
      { key: "net", label: "Net Sales ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.net)}</b>, text: (r) => rupees(r.net) },
      { key: "target", label: "Target ₹", standard: true, num: true, cell: (r) => (r.target === null || !Number(r.target) ? "" : rupees(r.target)), text: (r) => (r.target ? rupees(r.target) : "") },
      {
        key: "achieved",
        label: "Achieved",
        standard: true,
        num: true,
        cell: (r) => (r.achieved === null ? "" : <span className={Number(r.achieved) >= 100 ? undefined : "late"}>{pct(r.achieved)}</span>),
        text: (r) => pct(r.achieved),
      },
      {
        key: "collected",
        label: "Collected ₹",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (Number(r.collected) ? rupees(r.collected ?? "0") : ""),
        text: (r) => (Number(r.collected) ? rupees(r.collected ?? "0") : ""),
      },
      {
        key: "rate",
        label: "Commission %",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <span title={r.rates_changed ? "The rate changed in these dates: each invoice uses the rate on its date" : undefined}>
            {pct(r.rate)}
            {r.rates_changed ? "*" : ""}
          </span>
        ),
        text: (r) => pct(r.rate),
      },
      {
        key: "commission",
        label: "Commission ₹",
        standard: true,
        num: true,
        cell: (r) => (r.commission === null ? "" : <b>{rupees(r.commission)}</b>),
        text: (r) => (r.commission === null ? "" : rupees(r.commission)),
      },
      ...(lastYear
        ? [
            {
              key: "last_year",
              label: "Last Year ₹",
              standard: true,
              num: true,
              cell: (r: Row) => (r.last_year === null ? "" : rupees(r.last_year)),
              text: (r: Row) => (r.last_year === null ? "" : rupees(r.last_year)),
            },
          ]
        : []),
    ],
    [lastYear],
  );
  const columns = useColumns<Row>("salesman-sales", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SalesmanSales", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("basis", basis);
    if (salesman) q.set("salesman", salesman);
    if (branch) q.set("branch", branch);
    if (lastYear) q.set("last_year", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, basis, salesman, branch, lastYear, columns.sort, searches]);
  const url = `v1/companies/${companyId}/salesman-sales/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "Salesman-wise Sales and Commission";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (key: string, d: Report): string => {
    const t = d.totals as Record<string, string | number>;
    if (key === "customers" || key === "invoices") return Number(t[key]).toLocaleString("en-IN");
    return key in t ? rupees(String(t[key])) : "";
  };
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${url}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : totalOf(c.key, d))));
    return [{ title, columns: shown.map((c) => c.label), rows, text: [0], right: shown.map((c) => !!c.num) }];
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
      folds.none();
    };
  const salesmen = [...options(data?.salesmen), { value: "none", label: "No salesman" }];
  const cols = shown.length + 1;
  return (
    <section className="page">
      <PageHeader title={title} sub={`${data?.company_name ?? ""}: each salesman's sales, returns, target, collections and commission for the period.`} actions={<ActionsMenu items={menu} />} />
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
            Commission On
            <Combobox ariaLabel="Commission On" options={BASES} value={basis} onChange={(v) => change(setBasis)(v || "net")} />
          </label>
          <label>
            Salesman
            <Combobox ariaLabel="Salesman" options={salesmen} value={salesman} empty="All salesmen" onChange={change(setSalesman)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={lastYear} onChange={(e) => change(setLastYear)(e.target.checked)} /> Show Last Year
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Net Sales ₹</span>
            <span className="stat-value">{rupees(s.net)}</span>
            <span className="stat-note">after credit notes</span>
          </div>
          <div className={`stat ${s.vs_target !== null && Number(s.vs_target) < 100 ? "warn" : ""}`}>
            <span className="stat-label">vs Target</span>
            <span className="stat-value">{s.vs_target === null ? "—" : pct(s.vs_target)}</span>
            <span className="stat-note">{Number(s.target) ? `₹${rupees(s.target)} set` : "no targets set"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Collected ₹</span>
            <span className="stat-value">{s.collected ? rupees(s.collected) : "—"}</span>
            <span className="stat-note">{s.collected_pct ? `${Number(s.collected_pct)}% of net` : "received on their invoices"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Commission ₹</span>
            <span className="stat-value">{rupees(s.commission)}</span>
            <span className="stat-note">on {s.basis === "net" ? "net sales" : "collected"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Top</span>
            <span className="stat-value">{s.top?.name ?? "—"}</span>
            <span className="stat-note">{s.top ? lakh(s.top.net) : ""}</span>
          </div>
          <div className={`stat ${s.nobody && s.nobody.invoices ? "warn" : ""}`}>
            <span className="stat-label">No Salesman</span>
            <span className="stat-value">{s.nobody ? lakh(s.nobody.net) : "—"}</span>
            <span className="stat-note">{s.nobody ? `${s.nobody.invoices} invoices` : ""}</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick" data-title="Salesmen">
          <thead>
            <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearchShown} />
            <tr>
              <th className="no-print fold-all-cell" data-no-search="">
                <FoldAll onExpand={() => folds.all((data?.results ?? []).map((r) => r.key))} onCollapse={folds.none} />
              </th>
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
                <td colSpan={cols} className="small">
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No sales in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r) => (
              <Fragment key={r.key}>
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  <td className="no-print">
                    <button
                      type="button"
                      className="fold"
                      aria-label={folds.is(r.key) ? "Hide the customers" : "Show the customers"}
                      aria-expanded={folds.is(r.key)}
                      onClick={() => folds.toggle(r.key)}
                    >
                      {folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {folds.is(r.key) && <CustomerRows url={`${url}?${filters}&lines=${r.key}`} columns={shown} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0 ? "Total" : totalOf(c.key, data)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="salesmen" onPage={setPage} />
      {s && (
        <div className="tds-boxes">
          <Section title="Net Sales by Month">{s.months.people.length === 0 ? <p className="small">No salesman's sales in these dates.</p> : <MonthBars data={s.months} />}</Section>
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
        The salesman of an invoice comes from its sales order; a credit note goes to its invoice's salesman. "Commission %" and the monthly "Target ₹" are set on the People record (Masters › People,
        "Commission and Target"), each from a date, so a change applies from its date; * marks a rate that changed in these dates. "Commission On" is "Net Sales" (sales less credit notes, before GST)
        or "Collected". "Collected ₹" is what receipts dated in these dates settled on the salesman's invoices: money in, the customer's TDS and earlier advances set against them
        (opening bills go to the customer's salesman); commission on collected is on its share before GST, at the rate on the invoice's date. ▸ shows the salesman's customers. Commission here is a report only: it posts nothing.
      </p>
    </section>
  );
}
