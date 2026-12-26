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

/** Reports › Sales › Customer-wise › Customer-wise Sales Summary (Sidharth, 2026-12-16, preview
 * mockups/customer-wise-sales-summary/1: fold-out lines sit under the main column headings). */

type Row = {
  key: string;
  ledger_id: number;
  ids: number[];
  name: string;
  names: string[];
  gstin: string;
  state: string;
  salesman: string;
  invoices: number;
  taxable: string;
  gst: string;
  notes: string;
  net: string;
  share: string;
  prev_net: string | null;
  change: string | null;
  new: boolean;
  owed: string;
  overdue: string;
  last: string | null;
  grade: string;
  score: number;
  grade_note: string;
};
type ItemLine = { item_id: number; code: string; name: string; invoices: number; qty: string; unit: string; taxable: string; notes: string; net: string; share: string };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  customers: number;
  new: number;
  net: string;
  notes: string;
  taxable: string;
  gst: string;
  prev_net: string;
  change: string | null;
  compare_label: string;
  top10: string;
  owed: string;
  overdue: string;
  overdue_customers: number;
  invoices: number;
  grades: Record<string, number>;
  by_state: { state: string; home: boolean; customers: number; net: string; share: string }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  salesmen: Pick[];
  states: Pick[];
  summary: Summary;
  totals: { taxable: string; gst: string; notes: string; net: string; owed: string; overdue: string; invoices: number };
};

const COMPARES = [
  { value: "last_year", label: "Same days last year" },
  { value: "previous", label: "Previous period" },
  { value: "none", label: "No comparison" },
];
const WATCH_PILL: Record<string, string> = { falling: "solid-bad", overdue: "warn", big: "warn", unregistered: "", dropped: "" };
const GRADE_PILL: Record<string, string> = { A: "on", B: "warn", C: "solid-bad" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (q: string) => Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const signed = (v: string) => `${Number(v) > 0 ? "+" : ""}${v}%`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const money = (v: string) => (Number(v) ? rupees(v) : "");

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

/** The items one customer bought, as rows of the main table: each figure under its own heading
 * (Sidharth, 2026-12-16). */
function ItemRows({ url, columns }: { url: string; columns: ReportColumn<Row>[] }) {
  const [lines, setLines] = useState<ItemLine[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: ItemLine[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error || lines.length === 0)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length}>{error ? <ErrorNote error={error} /> : <span className="small">{lines === null ? "Loading…" : "No items."}</span>}</td>
      </tr>
    );
  const cellOf = (key: string, x: ItemLine): React.ReactNode => {
    switch (key) {
      case "customer":
        return (
          <>
            <Link href={`#/items?view=${x.item_id}`}>{x.code}</Link> {x.name}
          </>
        );
      case "salesman":
        return Number(x.qty) ? `${qtyText(x.qty)} ${x.unit}` : "";
      case "invoices":
        return x.invoices || "";
      case "taxable":
        return money(x.taxable);
      case "notes":
        return money(x.notes);
      case "net":
        return rupees(x.net);
      case "share":
        return `${x.share}%`;
      default:
        return "";
    }
  };
  return (
    <>
      {lines.map((x, i) => (
        <tr key={`${x.item_id}-${x.unit}`} className={`note-fold${i === lines.length - 1 ? " last" : ""}${Number(x.net) < 0 ? " minus" : ""}`}>
          <td className="no-print" />
          {columns.map((c) => (
            <td key={c.key} className={c.num ? "num" : c.key === "customer" ? "fold-indent" : undefined}>
              {cellOf(c.key, x)}
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** Reports › Sales › Customer-wise › Customer-wise Sales Summary: what each customer bought,
 * net of credit notes, with share, change, what they still owe and a grade. */
export function CustomerSalesSummaryPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("CustomerSales.from", monthStart());
  const [to, setTo] = useKept("CustomerSales.to", today());
  const [compare, setCompare] = useKept("CustomerSales.compare", "last_year");
  const [salesman, setSalesman] = useKept("CustomerSales.salesman", "");
  const [state, setState] = useKept("CustomerSales.state", "");
  const [group, setGroup] = useKept("CustomerSales.group", "");
  const [branch, setBranch] = useKept("CustomerSales.branch", "");
  const [notes, setNotes] = useKept("CustomerSales.notes", true);
  const [samePan, setSamePan] = useKept("CustomerSales.samePan", false);
  const [page, setPage] = useKept("CustomerSales.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const earlier = s?.compare_label ?? "";
  const hasEarlier = compare !== "none";

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "customer",
        label: "Customer · GSTIN · State",
        fixed: true,
        search: "customer",
        cell: (r) => (
          <>
            <Link href={`#/companies/${companyId}/ledger-statement?ledger=${r.ledger_id}`}>{r.name}</Link>
            {r.names.length > 1 && <span className="small"> ({r.names.length} ledgers, same PAN)</span>}
            <div className="small">{[r.gstin || "Unregistered", r.state].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => [r.name, r.gstin, r.state].filter(Boolean).join(" · "),
      },
      { key: "salesman", label: "Salesman", standard: true, search: "salesman_name", cell: (r) => r.salesman, text: (r) => r.salesman },
      { key: "invoices", label: "Invoices", standard: true, num: true, cell: (r) => r.invoices, text: (r) => String(r.invoices) },
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(r.taxable), text: (r) => rupees(r.taxable) },
      { key: "gst", label: "GST ₹", num: true, cell: (r) => rupees(r.gst), text: (r) => rupees(r.gst) },
      { key: "notes", label: "Credit Notes ₹", standard: true, num: true, cell: (r) => money(r.notes), text: (r) => money(r.notes) },
      { key: "net", label: "Net Sales ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.net)}</b>, text: (r) => rupees(r.net) },
      { key: "share", label: "Share", standard: true, num: true, cell: (r) => `${r.share}%`, text: (r) => `${r.share}%` },
      ...(hasEarlier
        ? [
            {
              key: "change",
              label: compare === "last_year" ? "vs Last Year" : "vs Earlier",
              standard: true,
              num: true,
              cell: (r: Row) => (r.new ? <span className="small">new</span> : r.change === null ? "" : <span className={Number(r.change) < 0 ? "rate-up" : "rate-down"}>{signed(r.change)}</span>),
              text: (r: Row) => (r.new ? "new" : r.change === null ? "" : signed(r.change)),
            } as ReportColumn<Row>,
          ]
        : []),
      {
        key: "owed",
        label: "Still Owed ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {money(r.owed)}
            {Number(r.overdue) > 0 && <div className="small late">overdue {rupees(r.overdue)}</div>}
          </>
        ),
        text: (r) => money(r.owed),
      },
      { key: "overdue", label: "Overdue ₹", num: true, cell: (r) => money(r.overdue), text: (r) => money(r.overdue) },
      { key: "last", label: "Last Invoice", standard: true, search: "last", nowrap: true, cell: (r) => dmy(r.last), text: (r) => dmy(r.last) },
      {
        key: "grade",
        label: "Grade",
        standard: true,
        search: "grade_text",
        cell: (r) => (
          <span className={`pill ${GRADE_PILL[r.grade] ?? ""}`} title={r.grade_note}>
            {r.grade}
          </span>
        ),
        text: (r) => r.grade,
      },
    ],
    [companyId, hasEarlier, compare],
  );
  const columns = useColumns<Row>("customer-sales-summary", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("CustomerSales", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (salesman) q.set("salesman", salesman);
    if (state) q.set("state", state);
    if (group) q.set("group", group);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    if (samePan) q.set("same_pan", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, salesman, state, group, branch, notes, samePan, columns.sort, searches]);
  const base = `v1/companies/${companyId}/customer-sales-summary/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Customer-wise Sales Summary";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (t: Report["totals"], key: string) => (key === "invoices" ? String(t.invoices) : key in t ? rupees(String(t[key as keyof Report["totals"]])) : key === "share" ? "100%" : "");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : totalOf(d.totals, c.key))));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = {};
    for (const k of ["compare", "salesman", "state", "group", "branch", "notes", "same_pan", "sort"]) {
      const v = new URLSearchParams(filters).get(k);
      if (v) q[k] = v;
    }
    return q;
  }, [filters]);
  const nameOf = (list: Pick[] | undefined, id: string) => (list ?? []).find((x) => String(x.id) === id)?.name;
  const schedule = useScheduleEmail({
    report: "customer-sales-summary",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [
      COMPARES.find((c) => c.value === compare)?.label ?? "",
      salesman ? `Salesman: ${nameOf(data?.salesmen, salesman) ?? ""}` : "",
      state ? nameOf(data?.states, state) : "",
      group ? nameOf(data?.groups, group) : "",
      branch ? nameOf(data?.branches, branch) : "",
      notes ? "Less credit notes" : "",
      samePan ? "Same PAN as one customer" : "",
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
        sub={`${data?.company_name ?? ""}: what each customer bought in the period, net of credit notes, with share, change, what they still owe and a grade.`}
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
            Compare With
            <Combobox ariaLabel="Compare With" options={COMPARES} value={compare} onChange={(v) => change(setCompare)(v || "last_year")} />
          </label>
          <label>
            Salesman
            <Combobox ariaLabel="Salesman" options={options(data?.salesmen)} value={salesman} empty="All salesmen" onChange={change(setSalesman)} />
          </label>
          <label>
            State
            <Combobox ariaLabel="State" options={options(data?.states)} value={state} empty="All states" onChange={change(setState)} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Include Credit Notes
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={samePan} onChange={(e) => change(setSamePan)(e.target.checked)} /> Same PAN as One Customer
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Customers</span>
            <span className="stat-value">{s.customers.toLocaleString("en-IN")}</span>
            <span className="stat-note">{earlier ? `${s.new} new on ${earlier}` : plural(s.invoices, "invoice", "invoices")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Net Sales ₹</span>
            <span className="stat-value">{rupees(s.net)}</span>
            <span className="stat-note">{notes ? `less ₹${rupees(s.notes)} credit notes` : "credit notes left out"}</span>
          </div>
          {earlier && (
            <div className="stat">
              <span className="stat-label">vs {earlier}</span>
              <span className="stat-value">{s.change === null ? "—" : signed(s.change)}</span>
              <span className="stat-note">₹{rupees(s.prev_net)} then</span>
            </div>
          )}
          <div className="stat">
            <span className="stat-label">Top 10 Customers</span>
            <span className="stat-value">{s.top10}%</span>
            <span className="stat-note">of net sales</span>
          </div>
          <div className={`stat ${Number(s.overdue) > 0 ? "warn" : ""}`}>
            <span className="stat-label">Still Owed ₹</span>
            <span className="stat-value">{rupees(s.owed)}</span>
            <span className="stat-note">
              ₹{rupees(s.overdue)} overdue, {plural(s.overdue_customers, "customer", "customers")}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Grades</span>
            <span className="stat-value">
              {s.grades.A ?? 0} A · {s.grades.B ?? 0} B · {s.grades.C ?? 0} C
            </span>
            <span className="stat-note">pay on time, returns, growth</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick customer-summary" data-title={title}>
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
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  <td className="no-print">
                    <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the items" : "Show the items"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                      {folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {folds.is(r.key) && <ItemRows url={`${base}?${filters}&items=${encodeURIComponent(r.key)}`} columns={shown} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0 ? `Total: ${plural(data.count, "customer", "customers")}` : c.key === "change" && s?.change ? signed(s.change) : totalOf(data.totals, c.key)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="customers" onPage={setPage} />
      {s && s.by_state.length > 0 && (
        <div className="tds-boxes">
          <Section title="By State">
            <table className="report">
              <thead>
                <tr>
                  <th>State</th>
                  <th className="num">Customers</th>
                  <th className="num">Net Sales ₹</th>
                  <th />
                  <th className="num">Share</th>
                </tr>
              </thead>
              <tbody>
                {s.by_state.map((g) => (
                  <tr key={g.state}>
                    <td>
                      {g.state} {g.home && <span className="small">(home state)</span>}
                    </td>
                    <td className="num">{g.customers}</td>
                    <td className="num">
                      <b>{rupees(g.net)}</b>
                    </td>
                    <td className="share-cell">
                      <div className="share-bar wide">
                        <i style={{ width: `${Math.min(100, Math.max(0, Number(g.share)))}%` }} />
                      </div>
                    </td>
                    <td className="num">{g.share}%</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{s.customers}</td>
                  <td className="num">{rupees(s.net)}</td>
                  <td />
                  <td className="num">100%</td>
                </tr>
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
        One line per customer ledger (or per PAN with "Same PAN as One Customer"), from submitted sales invoices by invoice date. "Include Credit Notes" takes credit notes in the same dates off the
        sales. "Still Owed" and "Overdue" are today's open bills from Accounts Receivable. "Grade" scores each customer out of 100: paying on time 50, returns 30 (full marks at 1% or less), growth 20;
        A is 80 or more, B 60 or more, else C (hover the grade to see the marks). Click ▸ to see the items a customer bought, each figure under its own column; the item's quantity shows under
        "Salesman".
      </p>
    </section>
  );
}
