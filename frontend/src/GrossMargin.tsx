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
import { useScheduleEmail } from "./ReportSchedules";
import { dmy, rupees } from "./Reports";
import { FoldAll, useOpenRows } from "./FoldAll";

/** Reports › Sales › Item-wise › Gross Margin (Sidharth, 2026-12-16, previews mockups/gross-margin/1-3):
 * sales less the batch cost of the goods sent, By Item / By Invoice / By Customer; fold-out lines sit
 * under the main column headings. Owner and Accounts only. */

type View = "item" | "invoice" | "customer";
type Row = {
  key: string;
  kind: "invoice" | "note";
  id: number;
  number: string;
  date: string;
  note_kind: string;
  item_id: number;
  code: string;
  name: string;
  group: string;
  unit: string;
  customer_id: number;
  customer: string;
  salesman: string;
  invoices: number;
  qty: string;
  sales: string;
  cost: string;
  margin: string;
  pct: string | null;
  last_year: string | null;
  change: string | null;
  below_cost: number;
};
type Line = {
  kind: "invoice" | "note";
  id: number;
  number: string;
  date: string;
  item_id: number | null;
  code: string;
  name: string;
  batches: string[];
  qty: string;
  unit: string;
  sales: string;
  cost: string;
  margin: string;
  pct: string | null;
  customer: string;
  below_cost: boolean;
};
type Month = { month: string; short: string; sales: string; cost: string; margin: string; pct: string | null; last_year: string | null };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  sales: string;
  cost: string;
  margin: string;
  pct: string | null;
  last_year: string | null;
  low_items: number;
  low_invoices: number;
  below_cost: number;
  months: Month[];
  watch: Watch[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  customers: Pick[];
  salesmen: Pick[];
  view: View;
  summary: Summary;
  totals: { sales: string; cost: string; margin: string; pct: string | null };
};

const VIEWS: [View, string][] = [
  ["item", "By Item"],
  ["invoice", "By Invoice"],
  ["customer", "By Customer"],
];
const LOW = 10;
const NOTE_KINDS: Record<string, string> = { goods_back: "Goods came back", goods_kept: "Goods not back", rate: "Rate difference" };
const WATCH_PILL: Record<string, string> = { low: "solid-bad", below: "solid-bad", customer: "warn", notes: "" };
const GREEN = "#1f7a4d";
const BLUE = "#5aa9e6";
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (q: string) => (q === "" ? "" : Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const pctText = (p: string | null) => (p === null ? "" : `${p}%`);
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const isLow = (p: string | null) => p !== null && Number(p) < LOW;
const docPage = (kind: string) => (kind === "note" ? "credit-notes" : "sales-invoices");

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

function Pct({ value, bold }: { value: string | null; bold?: boolean }) {
  const text = pctText(value);
  if (!text) return null;
  return <span className={isLow(value) ? "late" : undefined}>{bold ? <b>{text}</b> : text}</span>;
}

/** What sits under one line, as rows of the main table: each figure under its own heading
 * (Sidharth, 2026-12-16). */
function FoldRows({ companyId, url, view, columns }: { companyId: number; url: string; view: View; columns: ReportColumn<Row>[] }) {
  const [lines, setLines] = useState<Line[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Line[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error || lines.length === 0)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length}>{error ? <ErrorNote error={error} /> : <span className="small">{lines === null ? "Loading…" : "Nothing here."}</span>}</td>
      </tr>
    );
  const doc = (x: Line) => (
    <>
      <Link href={`#/companies/${companyId}/${docPage(x.kind)}?view=${x.id}`}>{x.number}</Link> <span className="small">{dmy(x.date)}</span>
    </>
  );
  const item = (x: Line) => (
    <>
      {x.item_id && <Link href={`#/items?view=${x.item_id}`}>{x.code}</Link>} {x.name}
      {x.batches.length > 0 && <span className="small"> · Batch {x.batches.join(", ")}</span>}
    </>
  );
  const cellOf = (key: string, x: Line): React.ReactNode => {
    switch (key) {
      case "name":
        if (view === "item")
          return (
            <>
              {doc(x)} {x.customer}
              {x.batches.length > 0 && <div className="small">Batch {x.batches.join(", ")}</div>}
            </>
          );
        if (view === "invoice") return item(x);
        return doc(x);
      case "qty":
        return x.qty ? `${qtyText(x.qty)} ${x.unit}` : "";
      case "sales":
        return rupees(x.sales);
      case "cost":
        return rupees(x.cost);
      case "margin":
        return rupees(x.margin);
      case "pct":
        return <Pct value={x.pct} />;
      case "note":
        return x.below_cost ? <span className="pill solid-bad">Below cost</span> : x.kind === "note" ? <span className="small">Credit Note</span> : "";
      default:
        return "";
    }
  };
  return (
    <>
      {lines.map((x, i) => (
        <tr key={`${x.kind}-${x.id}-${i}`} className={`note-fold${i === lines.length - 1 ? " last" : ""}${Number(x.sales) < 0 ? " minus" : ""}`}>
          <td className="no-print" />
          {columns.map((c) => (
            <td key={c.key} className={c.num ? "num" : c.key === "name" ? "fold-indent" : undefined}>
              {cellOf(c.key, x)}
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** Margin % by month, this year against the same months last year. */
function MonthLine({ months }: { months: Month[] }) {
  const W = 640;
  const H = 180;
  const pad = 18;
  const left = 44;
  const values = months
    .flatMap((m) => [m.pct, m.last_year])
    .filter((v): v is string => v !== null)
    .map(Number);
  if (values.length === 0) return <p className="small">No sales in these dates.</p>;
  const top = Math.max(10, Math.ceil(Math.max(...values) / 10) * 10);
  const bottom = Math.min(0, Math.floor(Math.min(...values) / 10) * 10);
  const slot = (W - left - 30) / Math.max(months.length - 1, 1);
  const x = (i: number) => (months.length === 1 ? left + (W - left) / 2 : left + 10 + slot * i);
  const y = (v: number) => pad + H - ((v - bottom) / (top - bottom)) * H;
  const line = (vals: (string | null)[]) =>
    vals
      .map((v, i) => (v === null ? null : `${x(i)},${y(Number(v))}`))
      .filter(Boolean)
      .join(" ");
  return (
    <div className="outflow-chart">
      <div className="chart-legend">
        <span>
          <i style={{ background: GREEN }} />
          This year
        </span>
        <span>
          <i style={{ background: BLUE }} />
          Last year
        </span>
      </div>
      <svg viewBox={`0 0 ${W} ${H + pad + 28}`} role="img" aria-label="Margin % by month">
        {[0, 0.25, 0.5, 0.75, 1].map((f) => {
          const v = bottom + f * (top - bottom);
          return (
            <g key={f}>
              <line x1={left} x2={W - 6} y1={y(v)} y2={y(v)} stroke="#e7ebef" />
              <text x={left - 8} y={y(v) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
                {Math.round(v)}%
              </text>
            </g>
          );
        })}
        <polyline points={line(months.map((m) => m.last_year))} fill="none" stroke={BLUE} strokeWidth="2.2" />
        <polyline points={line(months.map((m) => m.pct))} fill="none" stroke={GREEN} strokeWidth="2.6" />
        {months.map((m, i) => (
          <g key={m.month}>
            {m.pct !== null && <circle cx={x(i)} cy={y(Number(m.pct))} r="4" fill={GREEN} />}
            <text x={x(i)} y={pad + H + 18} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
              {m.short}
            </text>
          </g>
        ))}
      </svg>
    </div>
  );
}

/** Reports › Sales › Item-wise › Gross Margin: what was earned on goods sold. */
export function GrossMarginPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("GrossMargin.from", monthStart());
  const [to, setTo] = useKept("GrossMargin.to", today());
  const [view, setView] = useKept<View>("GrossMargin.view", "item");
  const [group, setGroup] = useKept("GrossMargin.group", "");
  const [customer, setCustomer] = useKept("GrossMargin.customer", "");
  const [salesman, setSalesman] = useKept("GrossMargin.salesman", "");
  const [branch, setBranch] = useKept("GrossMargin.branch", "");
  const [notes, setNotes] = useKept("GrossMargin.notes", true);
  const [page, setPage] = useKept("GrossMargin.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;

  const all: ReportColumn<Row>[] = useMemo(() => {
    const lead: ReportColumn<Row> =
      view === "item"
        ? {
            key: "name",
            label: "Item · Group",
            fixed: true,
            search: "name",
            cell: (r) => (
              <>
                <Link href={`#/items?view=${r.item_id}`}>{r.code}</Link> {r.name}
                <div className="small">{r.group}</div>
              </>
            ),
            text: (r) => `${r.code} ${r.name}`,
          }
        : view === "invoice"
          ? {
              key: "name",
              label: "Invoice · Customer · Salesman",
              fixed: true,
              search: "name",
              cell: (r) => (
                <>
                  <Link href={`#/companies/${companyId}/${docPage(r.kind)}?view=${r.id}`}>{r.number}</Link> <span className="small">{dmy(r.date)}</span>
                  <div className="small">{[r.customer, r.kind === "note" ? "credit note" : r.salesman].filter(Boolean).join(" · ")}</div>
                </>
              ),
              text: (r) => `${r.number} ${dmy(r.date)} ${r.customer}`,
            }
          : {
              key: "name",
              label: "Customer · Salesman",
              fixed: true,
              search: "name",
              cell: (r) => (
                <>
                  <b>{r.customer}</b>
                  <div className="small">{[r.salesman, plural(r.invoices, "invoice", "invoices")].filter(Boolean).join(" · ")}</div>
                </>
              ),
              text: (r) => r.customer,
            };
    const cols: ReportColumn<Row>[] = [
      lead,
      {
        key: "qty",
        label: "Qty",
        standard: true,
        num: true,
        ...(view === "item" ? {} : { sort: false as const }),
        cell: (r) => (view === "item" ? `${qtyText(r.qty)} ${r.unit}` : ""),
        text: (r) => (view === "item" ? `${r.qty} ${r.unit}` : ""),
      },
      { key: "sales", label: "Sales ₹", standard: true, num: true, cell: (r) => rupees(r.sales), text: (r) => rupees(r.sales) },
      { key: "cost", label: "Cost of Goods Sold ₹", standard: true, num: true, cell: (r) => rupees(r.cost), text: (r) => rupees(r.cost) },
      { key: "margin", label: "Gross Margin ₹", standard: true, num: true, cell: (r) => rupees(r.margin), text: (r) => rupees(r.margin) },
      { key: "pct", label: "Margin %", standard: true, num: true, cell: (r) => <Pct value={r.pct} bold />, text: (r) => pctText(r.pct) },
    ];
    if (view !== "invoice") {
      cols.push({ key: "last_year", label: "Last Year %", standard: true, num: true, cell: (r) => pctText(r.last_year), text: (r) => pctText(r.last_year) });
      cols.push({
        key: "change",
        label: "Change",
        standard: true,
        num: true,
        cell: (r) => (r.change === null ? "" : <span className={Number(r.change) < 0 ? "rate-up" : "rate-down"}>{`${Number(r.change) > 0 ? "+" : ""}${r.change}`}</span>),
        text: (r) => r.change ?? "",
      });
    } else {
      cols.push({
        key: "note",
        label: "Note",
        standard: true,
        sort: false,
        cell: (r) => (r.kind === "note" ? <span className="pill">{NOTE_KINDS[r.note_kind] ?? "Credit note"}</span> : r.below_cost ? <span className="pill solid-bad">Line below cost</span> : ""),
        text: (r) => (r.kind === "note" ? (NOTE_KINDS[r.note_kind] ?? "Credit note") : r.below_cost ? "Line below cost" : ""),
      });
    }
    return cols;
  }, [view, companyId]);
  const columns = useColumns<Row>(`gross-margin-${view}`, all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch(`GrossMargin.${view}`, shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("view", view);
    if (group) q.set("group", group);
    if (customer) q.set("customer", customer);
    if (salesman) q.set("salesman", salesman);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, view, group, customer, salesman, branch, notes, columns.sort, searches]);
  const base = `v1/companies/${companyId}/gross-margin/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Gross Margin";
  const viewLabel = VIEWS.find((v) => v[0] === view)?.[1] ?? "";
  const scope = [data?.company_name, viewLabel, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (t: Report["totals"], key: string) => (key === "pct" ? pctText(t.pct) : key in t ? rupees(String(t[key as keyof Report["totals"]])) : "");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : totalOf(d.totals, c.key))));
    return [{ title: `${title} ${viewLabel}`, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown, viewLabel]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = {};
    for (const k of ["view", "group", "customer", "salesman", "branch", "notes", "sort"]) {
      const v = new URLSearchParams(filters).get(k);
      if (v) q[k] = v;
    }
    return q;
  }, [filters]);
  const nameOf = (list: Pick[] | undefined, id: string) => (list ?? []).find((x) => String(x.id) === id)?.name;
  const schedule = useScheduleEmail({
    report: "gross-margin",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [
      viewLabel,
      group ? nameOf(data?.groups, group) : "",
      customer ? `Customer: ${nameOf(data?.customers, customer) ?? ""}` : "",
      salesman ? `Salesman: ${nameOf(data?.salesmen, salesman) ?? ""}` : "",
      branch ? nameOf(data?.branches, branch) : "",
      notes ? "Less credit notes" : "",
    ]
      .filter(Boolean)
      .join(" · "),
  });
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
        sub={`${data?.company_name ?? ""}: sales less the cost of the very batches that went out, by item, by invoice or by customer.`}
        actions={
          <>
            <ActionsMenu items={[...menu, schedule.item]} />
            {schedule.panel}
          </>
        }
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
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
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
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Include Credit Notes
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Sales ₹</span>
            <span className="stat-value">{rupees(s.sales)}</span>
            <span className="stat-note">{notes ? "taxable, net of returns" : "taxable, credit notes left out"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Cost of Goods Sold ₹</span>
            <span className="stat-value">{rupees(s.cost)}</span>
            <span className="stat-note">batch cost of goods sent</span>
          </div>
          <div className="stat">
            <span className="stat-label">Gross Margin ₹</span>
            <span className="stat-value">{rupees(s.margin)}</span>
          </div>
          <div className={`stat ${s.pct !== null && s.last_year !== null && Number(s.pct) < Number(s.last_year) ? "warn" : ""}`}>
            <span className="stat-label">Margin %</span>
            <span className="stat-value">{s.pct === null ? "—" : `${s.pct}%`}</span>
            <span className="stat-note">{s.last_year === null ? "no sales last year" : `last year ${s.last_year}%`}</span>
          </div>
          <div className={`stat ${s.low_items || s.low_invoices ? "bad" : ""}`}>
            <span className="stat-label">Below {LOW}%</span>
            <span className="stat-value">
              {plural(s.low_items, "item", "items")} · {plural(s.low_invoices, "invoice", "invoices")}
            </span>
            <span className="stat-note">see Watch</span>
          </div>
          <div className={`stat ${s.below_cost ? "bad" : ""}`}>
            <span className="stat-label">Sold Below Cost</span>
            <span className="stat-value">{plural(s.below_cost, "line", "lines")}</span>
          </div>
        </div>
      )}
      <div className="recon-tabs" role="tablist">
        {VIEWS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={view === key} className={view === key ? "on" : ""} onClick={() => change(setView)(key)}>
            {label}
          </button>
        ))}
      </div>
      <div className="report-scroll">
        <table className="report pick gross-margin" data-title={`${title} ${viewLabel}`}>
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No submitted invoices in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r) => (
              <Fragment key={r.key}>
                <tr className={`${folds.is(r.key) ? "open" : ""}${r.kind === "note" && view === "invoice" ? " minus" : ""}`}>
                  <td className="no-print">
                    <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the lines" : "Show the lines"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                      {folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {folds.is(r.key) && <FoldRows companyId={companyId} url={`${base}?${filters}&lines=${encodeURIComponent(r.key)}`} view={view} columns={shown} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0
                      ? `Total: ${plural(data.count, view === "item" ? "item" : view === "invoice" ? "entry" : "customer", view === "item" ? "items" : view === "invoice" ? "entries" : "customers")}`
                      : c.key === "last_year"
                        ? pctText(s?.last_year ?? null)
                        : totalOf(data.totals, c.key)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="lines" onPage={setPage} />
      {s && (
        <div className="tds-boxes">
          <Section title="Margin % by Month">
            <MonthLine months={s.months} />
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
                    <td className="small">
                      {w.name && <strong>{w.name}</strong>} {w.note}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        Three views over the same figures. By Item: ▸ shows each invoice line of the item with its batch. By Invoice: one line per invoice (credit notes as minus), ▸ shows its items with the batch
        that went out. By Customer: ▸ shows the customer's invoices. Every fold-out line sits under the same column headings. Cost is the batch cost each invoice line carries from its delivery note,
        so totals match Cost of Goods Sold in the books. Goods that came back on a credit note take their cost back too; goods not coming back and rate differences take off sales only. Charges billed
        (freight) are left out. Only Owner and Accounts can open it.
      </p>
    </section>
  );
}
