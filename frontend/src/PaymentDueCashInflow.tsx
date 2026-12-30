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

/** Reports › Sales › Receivables › Payment Due and Cash Inflow (Sidharth, 2026-12-16, preview
 * mockups/payment-due-cash-inflow/1: a customer's lines fold out under the main column headings). */

type Row = { key: string; id: number; name: string; overdue: string; weeks: string[]; rest: string; total: string; later: string; days: number; pays_in: number | null; lines: number };
type Line = {
  id: string;
  kind: string;
  kind_label: string;
  doc: string;
  doc_page: string;
  doc_id: number | null;
  date: string | null;
  due: string;
  band: number;
  late: number;
  amount: string;
  how: string;
};
type Summary = {
  overdue: string;
  overdue_customers: number;
  week: string;
  next4: string;
  total: string;
  weeks: number;
  terms_avg: number | null;
  pays_avg: number | null;
  by_kind: { kind: string; label: string; amount: string; how: string }[];
  chart: { label: string; values: string[] }[];
  payables: { outflow: string; net: string } | null;
  watch: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  customers: Pick[];
  salesmen: Pick[];
  week_heads: string[];
  summary: Summary;
  totals: { overdue: string; weeks: string[]; rest: string; total: string; later: string };
};

const WEEKS = ["4", "8", "13", "26"].map((w) => ({ value: w, label: w }));
const KIND_COLOURS = ["#1f7a4d", "#5aa9e6", "#e0a526"];
const KIND_NAMES = ["Invoices due", "Delivered, not billed", "Orders to bill"];
const WATCH_PILL: Record<string, string> = { old: "solid-bad", limit: "solid-bad", big: "on", slow: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const nz = (v: string) => (Number(v) ? rupees(v) : "0");
const lakh = (v: string) => `₹${(Math.abs(Number(v)) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 1 })} lakh`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));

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

/** One customer's invoices, delivery notes and orders, each amount under its week (Sidharth, 2026-12-16). */
function LineRows({ companyId, url, columns, weeks }: { companyId: number; url: string; columns: ReportColumn<Row>[]; weeks: number }) {
  const [lines, setLines] = useState<Line[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Line[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length} className="fold-indent small">
          {error ? <ErrorNote error={error} /> : "Loading…"}
        </td>
      </tr>
    );
  const cellOf = (key: string, x: Line): React.ReactNode => {
    if (key === "name")
      return (
        <>
          <span className="small">{x.kind_label}: </span>
          {x.doc_id ? <Link href={`#/companies/${companyId}/${x.doc_page}?view=${x.doc_id}`}>{x.doc}</Link> : x.doc}
          <div className="small">{x.how}</div>
        </>
      );
    if (key === "overdue") return x.band < 0 ? <span className="late">{rupees(x.amount)}</span> : "";
    if (key.startsWith("w")) return x.band === Number(key.slice(1)) ? rupees(x.amount) : "";
    if (key === "rest") return x.band >= 6 && x.band < weeks ? rupees(x.amount) : "";
    if (key === "total") return x.band < weeks ? rupees(x.amount) : <span className="small">Later: {rupees(x.amount)}</span>;
    if (key === "pays_in") return <span className="small">due {dmy(x.due)}</span>;
    return "";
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

/** A week's first day under its bar ("30 Dec–5 Jan" → "30 Dec", "6–12 Jan" →
 * "6 Jan"), so 14 labels fit side by side; the whole week shows on hover. */
function weekStart(label: string): string {
  const [from, to] = label.split("–");
  if (to === undefined || /[A-Za-z]/.test(from)) return from;
  return `${from} ${to.split(" ").pop()}`;
}

/** Money coming in by week: one bar per kind. */
function WeekBars({ chart }: { chart: Summary["chart"] }) {
  const W = 640;
  const H = 170;
  const pad = 20;
  const left = 46;
  const peak = Math.max(1, ...chart.flatMap((c) => c.values.map(Number)));
  const slot = (W - left - 10) / Math.max(chart.length, 1);
  const bw = Math.min(16, (slot * 0.8) / 3);
  const y = (v: number) => pad + H - (Math.max(v, 0) / peak) * H;
  return (
    <>
      <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Money coming in by week">
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={W} y1={y(f * peak)} y2={y(f * peak)} stroke="#e7ebef" />
            <text x={left - 6} y={y(f * peak) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
              ₹{((f * peak) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 1 })}L
            </text>
          </g>
        ))}
        {chart.map((c, i) => {
          const x0 = left + slot * i + (slot - bw * 3) / 2;
          return (
            <g key={c.label}>
              {c.values.map((v, k) => (
                <rect key={k} x={x0 + k * bw} y={y(Number(v))} width={bw - 1} height={Math.max(y(0) - y(Number(v)), Number(v) > 0 ? 1 : 0)} fill={KIND_COLOURS[k]}>
                  <title>{`${c.label} · ${KIND_NAMES[k]}: ₹${rupees(v)}`}</title>
                </rect>
              ))}
              <text x={left + slot * i + slot / 2} y={pad + H + 16} fontSize="10.5" textAnchor="middle" fill="#3e4c59">
                <title>{c.label}</title>
                {weekStart(c.label)}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="small">
        {KIND_NAMES.map((n, k) => (
          <span key={n} style={{ marginRight: 14 }}>
            <span style={{ display: "inline-block", width: 10, height: 10, background: KIND_COLOURS[k], marginRight: 4 }} />
            {n}
          </span>
        ))}
      </p>
    </>
  );
}

/** Reports › Sales › Payment Due and Cash Inflow: the money customers should pay, week by week. */
export function PaymentDueCashInflowPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("CashInflow.asOn", today());
  const [weeks, setWeeks] = useKept("CashInflow.weeks", "13");
  const [customer, setCustomer] = useKept("CashInflow.customer", "");
  const [salesman, setSalesman] = useKept("CashInflow.salesman", "");
  const [branch, setBranch] = useKept("CashInflow.branch", "");
  const [orders, setOrders] = useKept("CashInflow.orders", true);
  const [page, setPage] = useKept("CashInflow.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const n = Number(weeks);
  const heads = data?.week_heads ?? [];

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      { key: "name", label: "Customer", fixed: true, search: "name_text", cell: (r) => r.name, text: (r) => r.name },
      { key: "overdue", label: "Overdue ₹", standard: true, num: true, cell: (r) => (Number(r.overdue) ? <span className="late">{rupees(r.overdue)}</span> : "0"), text: (r) => nz(r.overdue) },
      ...heads.map((h, k) => ({ key: `w${k}`, label: h, standard: true, num: true, sort: false as const, cell: (r: Row) => nz(r.weeks[k] ?? "0"), text: (r: Row) => nz(r.weeks[k] ?? "0") })),
      ...(n > 6 ? [{ key: "rest", label: "Rest ₹", standard: true, num: true, sort: false as const, cell: (r: Row) => nz(r.rest), text: (r: Row) => nz(r.rest) }] : []),
      { key: "total", label: `${n} Weeks ₹`, standard: true, num: true, cell: (r) => <b>{rupees(r.total)}</b>, text: (r) => rupees(r.total) },
      {
        key: "pays_in",
        label: "Pays In (avg)",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {r.pays_in === null ? "" : <span className={r.pays_in >= r.days + 15 ? "late" : undefined}>{r.pays_in} days</span>}
            <div className="small">terms {r.days} days</div>
          </>
        ),
        text: (r) => `${r.pays_in === null ? "" : `${r.pays_in} days `}(terms ${r.days})`,
      },
    ],
    [heads.join("|"), n],
  );
  const columns = useColumns<Row>("payment-due-cash-inflow", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("CashInflow", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (asOn) q.set("as_on", asOn);
    q.set("weeks", weeks);
    if (customer) q.set("customer", customer);
    if (salesman) q.set("salesman", salesman);
    if (branch) q.set("branch", branch);
    if (!orders) q.set("orders", "0");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [asOn, weeks, customer, salesman, branch, orders, columns.sort, searches]);
  const url = `v1/companies/${companyId}/payment-due-cash-inflow/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "Payment Due and Cash Inflow";
  const scope = [data?.company_name, `As on ${dmy(asOn)} · ${weeks} weeks`].filter(Boolean).join(" · ");
  const totalOf = (key: string, d: Report): string => {
    const t = d.totals;
    if (key === "overdue") return rupees(t.overdue);
    if (key.startsWith("w")) return rupees(t.weeks[Number(key.slice(1))] ?? "0");
    if (key === "rest") return rupees(t.rest);
    if (key === "total") return rupees(t.total);
    return "";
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
  const cols = shown.length + 1;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: the money customers should pay in the next ${weeks} weeks, week by week: invoices due, goods delivered not yet billed and open orders.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => change(setAsOn)(e.target.value)} />
          </label>
          <label>
            Weeks
            <Combobox ariaLabel="Weeks" options={WEEKS} value={weeks} onChange={(v) => change(setWeeks)(v || "13")} />
          </label>
          <label>
            Customer
            <Combobox ariaLabel="Customer" options={options(data?.customers)} value={customer} empty="All customers" onChange={change(setCustomer)} />
          </label>
          <label>
            Salesman
            <Combobox ariaLabel="Salesman" options={options(data?.salesmen)} value={salesman} empty="All salesmen" onChange={change(setSalesman)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={orders} onChange={(e) => change(setOrders)(e.target.checked)} /> Include Open Orders
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className={`stat ${Number(s.overdue) ? "bad" : ""}`}>
            <span className="stat-label">Overdue ₹</span>
            <span className="stat-value">{rupees(s.overdue)}</span>
            <span className="stat-note">from {s.overdue_customers} customers</span>
          </div>
          <div className="stat">
            <span className="stat-label">Due This Week ₹</span>
            <span className="stat-value">{rupees(s.week)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Next 4 Weeks ₹</span>
            <span className="stat-value">{rupees(s.next4)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">{s.weeks} Weeks ₹</span>
            <span className="stat-value">{rupees(s.total)}</span>
            <span className="stat-note">all kinds, overdue included</span>
          </div>
          <div className="stat">
            <span className="stat-label">Avg Days to Pay</span>
            <span className="stat-value">{s.pays_avg === null ? "—" : s.pays_avg}</span>
            <span className="stat-note">{[s.pays_avg === null ? "no receipts in 12 months" : "last 12 months", s.terms_avg !== null ? `terms avg ${s.terms_avg}` : ""].filter(Boolean).join(" · ")}</span>
          </div>
          <div className={`stat ${s.payables && Number(s.payables.net) < 0 ? "bad" : ""}`}>
            <span className="stat-label">With Payables</span>
            <span className="stat-value">{s.payables ? `${Number(s.payables.net) < 0 ? "−" : "+"}${lakh(s.payables.net)}` : "—"}</span>
            <span className="stat-note">{s.payables ? `net inflow, ${s.weeks} weeks` : "needs Purchase access"}</span>
          </div>
        </div>
      )}
      {s && (
        <div className="tds-boxes">
          <Section title="Money Coming In by Week">
            <WeekBars chart={s.chart} />
          </Section>
          <Section title="By Kind">
            <table className="report">
              <thead>
                <tr>
                  <th>Kind</th>
                  <th className="num">Amount ₹</th>
                  <th>How the Date Is Set</th>
                </tr>
              </thead>
              <tbody>
                {s.by_kind.map((k) => (
                  <tr key={k.kind}>
                    <td>{k.label}</td>
                    <td className="num">{rupees(k.amount)}</td>
                    <td className="small">{k.how}</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total, {s.weeks} weeks</td>
                  <td className="num">{rupees(s.total)}</td>
                  <td />
                </tr>
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick" data-title="By Customer × Week">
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No money due from customers."}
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
                      aria-label={folds.is(r.key) ? "Hide the customer's lines" : "Show the customer's lines"}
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
                {folds.is(r.key) && <LineRows companyId={companyId} url={`${url}?${filters}&lines=${r.id}`} columns={shown} weeks={n} />}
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
      <Pager data={data} noun="customers" onPage={setPage} />
      {s && (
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
      )}
      <p className="small no-print">
        The sales twin of Payment Due and Cash Outflow. Invoices due come from Accounts Receivable (invoice less credit notes and receipts, with any TDS the customer deducted). Delivered, not billed
        and Orders to bill are estimates at the order rate with GST, due the customer's credit days after the delivery note or "Delivery By". "With Payables" sets this against Payment Due and Cash
        Outflow for the same weeks (Purchase access needed). "Pays In (avg)" is how many days the customer really took over the last 12 months, from the invoice date to each receipt that settled it, weighted by the amount (red when 15 days or more beyond its credit days); "Avg Days to Pay" is the same for all customers. ▸ shows the customer's invoices, delivery notes and orders, each amount under its week.
      </p>
    </section>
  );
}
