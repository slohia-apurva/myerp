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

/** Reports › Sales › Item-wise › Item-wise Sales Analysis (Sidharth, 2026-12-16, previews
 * mockups/item-wise-sales-analysis/1-2: fold-out lines sit under the main column headings). */

type Row = {
  key: string;
  item_id: number | null;
  code: string;
  name: string;
  group: string;
  unit: string;
  items: number;
  invoices: number;
  customers: number;
  qty: string | null;
  returned: string | null;
  avg: string | null;
  low: string | null;
  high: string | null;
  last_rate: string | null;
  last_date: string | null;
  last_customer: string;
  value: string;
  share: string;
  value_change: string | null;
  rate_change: string | null;
  new: boolean;
  top_customer: string;
  top_share: string | null;
};
type Line = { kind: string; id: number; number: string; date: string; customer: string; item: string; qty: string; unit: string; rate: string | null; value: string };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  items: number;
  active: number;
  qty: string | null;
  value: string;
  prev_value: string;
  change: string | null;
  compare_label: string;
  rate_move: string | null;
  quiet: number;
  quiet_names: string[];
  by_group: { group: string; items: number; value: string; share: string }[];
  watch: Watch[];
};
type Pick = { id: number; name: string };
type Analysis = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  brands: Pick[];
  customers: Pick[];
  salesmen: Pick[];
  summary: Summary;
  totals: { value: string };
};

const COMPARES = [
  { value: "last_year", label: "Same days last year" },
  { value: "previous", label: "Previous period" },
  { value: "none", label: "No comparison" },
];
const BYS = [
  { value: "item", label: "Item" },
  { value: "group", label: "Item Group" },
  { value: "brand", label: "Brand" },
  { value: "hsn", label: "HSN" },
];
const WATCH_PILL: Record<string, string> = { down: "solid-bad", one: "warn", quiet: "", up: "on" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (q: string | null) => (q === null ? "" : Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const signed = (v: string) => `${Number(v) > 0 ? "+" : ""}${v}%`;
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

/** The invoice and credit note lines behind one line, as rows of the main table: each figure
 * under its own heading (Sidharth, 2026-12-16). */
function LineRows({ companyId, url, columns }: { companyId: number; url: string; columns: ReportColumn<Row>[] }) {
  const [lines, setLines] = useState<Line[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Line[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length}>{error ? <ErrorNote error={error} /> : <span className="small">Loading…</span>}</td>
      </tr>
    );
  const page = (x: Line) => (x.kind === "credit_note" ? "credit-notes" : "sales-invoices");
  const cellOf = (key: string, x: Line): React.ReactNode => {
    switch (key) {
      case "item":
        return (
          <>
            <Link href={`#/companies/${companyId}/${page(x)}?view=${x.id}`}>{x.number}</Link> <span className="small">{dmy(x.date)}</span>
            {x.kind === "credit_note" && <div className="small">Credit Note</div>}
          </>
        );
      case "qty":
        return Number(x.qty) ? `${qtyText(x.qty)} ${x.unit}` : "";
      case "avg":
        return x.rate === null ? "" : rupees(x.rate);
      case "value":
        return rupees(x.value);
      case "top":
        return x.customer;
      default:
        return "";
    }
  };
  return (
    <>
      {lines.map((x, i) => (
        <tr key={`${x.kind}-${x.id}-${i}`} className={`note-fold${i === lines.length - 1 ? " last" : ""}${Number(x.value) < 0 ? " minus" : ""}`}>
          <td className="no-print" />
          {columns.map((c) => (
            <td key={c.key} className={c.num ? "num" : c.key === "item" ? "fold-indent" : undefined}>
              {cellOf(c.key, x)}
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** Reports › Sales › Item-wise › Item-wise Sales Analysis: what each item sold, with qty net of
 * credit notes, rates, value, share, customers and change on an earlier period. */
export function ItemSalesAnalysisPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("ItemSales.from", monthStart());
  const [to, setTo] = useKept("ItemSales.to", today());
  const [compare, setCompare] = useKept("ItemSales.compare", "last_year");
  const [by, setBy] = useKept("ItemSales.by", "item");
  const [group, setGroup] = useKept("ItemSales.group", "");
  const [brand, setBrand] = useKept("ItemSales.brand", "");
  const [customer, setCustomer] = useKept("ItemSales.customer", "");
  const [salesman, setSalesman] = useKept("ItemSales.salesman", "");
  const [branch, setBranch] = useKept("ItemSales.branch", "");
  const [notes, setNotes] = useKept("ItemSales.notes", true);
  const [page, setPage] = useKept("ItemSales.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Analysis | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const earlier = s?.compare_label ?? "";
  const byLabel = BYS.find((b) => b.value === by)?.label ?? "Item";
  const hasEarlier = compare !== "none";

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "item",
        label: by === "item" ? "Item · Item Group" : byLabel,
        fixed: true,
        search: "item",
        cell: (r) =>
          r.item_id ? (
            <>
              <Link href={`#/items?view=${r.item_id}`}>{r.code}</Link> {r.name}
              <div className="small">{r.group}</div>
            </>
          ) : (
            <>
              {r.name || "None"}
              <div className="small">{plural(r.items, "item", "items")}</div>
            </>
          ),
        text: (r) => (r.code ? `${r.code} ${r.name}` : r.name || "None"),
      },
      {
        key: "qty",
        label: "Qty Sold (net)",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {r.qty === null ? <span className="small">mixed units</span> : `${qtyText(r.qty)} ${r.unit}`}
            {r.returned && <div className="small late">returned {qtyText(r.returned)}</div>}
          </>
        ),
        text: (r) => (r.qty === null ? "mixed" : `${qtyText(r.qty)} ${r.unit}`),
      },
      { key: "avg", label: "Avg Rate ₹", standard: true, num: true, cell: (r) => (r.avg === null ? "" : rupees(r.avg)), text: (r) => (r.avg === null ? "" : rupees(r.avg)) },
      {
        key: "range",
        label: "Low – High ₹",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (r.low === null ? "" : r.low === r.high ? rupees(r.low) : `${rupees(r.low)} – ${rupees(r.high ?? "")}`),
        text: (r) => (r.low === null ? "" : r.low === r.high ? rupees(r.low) : `${rupees(r.low)} – ${rupees(r.high ?? "")}`),
      },
      {
        key: "last",
        label: "Last Rate ₹",
        standard: true,
        num: true,
        cell: (r) =>
          r.last_rate === null ? (
            ""
          ) : (
            <span title={r.last_customer}>
              {rupees(r.last_rate)}
              <div className="small">{dmy(r.last_date)}</div>
            </span>
          ),
        text: (r) => (r.last_rate === null ? "" : `${rupees(r.last_rate)} on ${dmy(r.last_date)}`),
      },
      { key: "value", label: "Sales Value ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.value)}</b>, text: (r) => rupees(r.value) },
      { key: "share", label: "Share", standard: true, num: true, cell: (r) => `${r.share}%`, text: (r) => `${r.share}%` },
      ...(hasEarlier
        ? [
            {
              key: "change",
              label: compare === "last_year" ? "vs Last Year" : "vs Earlier",
              standard: true,
              num: true,
              sort: false,
              cell: (r: Row) =>
                r.new ? <span className="small">new</span> : r.value_change === null ? "" : <span className={Number(r.value_change) < 0 ? "rate-up" : "rate-down"}>{signed(r.value_change)}</span>,
              text: (r: Row) => (r.new ? "new" : r.value_change === null ? "" : signed(r.value_change)),
            } as ReportColumn<Row>,
          ]
        : []),
      { key: "customers", label: "Customers", standard: true, num: true, cell: (r) => r.customers, text: (r) => String(r.customers) },
      {
        key: "top",
        label: "Top Customer",
        standard: true,
        cell: (r) => (
          <>
            {r.top_customer}
            {r.top_share && r.customers > 1 && <div className="small">{r.top_share}% of it</div>}
          </>
        ),
        text: (r) => r.top_customer,
      },
      { key: "invoices", label: "Invoices", num: true, cell: (r) => r.invoices, text: (r) => String(r.invoices) },
    ],
    [byLabel, by, hasEarlier, compare],
  );
  const columns = useColumns<Row>("item-sales-analysis", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("ItemSales", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    q.set("by", by);
    if (group) q.set("group", group);
    if (brand) q.set("brand", brand);
    if (customer) q.set("customer", customer);
    if (salesman) q.set("salesman", salesman);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, by, group, brand, customer, salesman, branch, notes, columns.sort, searches]);
  const base = `v1/companies/${companyId}/item-sales-analysis/`;
  useEffect(() => {
    setError("");
    api<Analysis>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Item-wise Sales Analysis";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Analysis>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : c.key === "value" ? rupees(d.totals.value) : "")));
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
    for (const k of ["compare", "by", "group", "brand", "customer", "salesman", "branch", "notes", "sort"]) {
      const v = new URLSearchParams(filters).get(k);
      if (v) q[k] = v;
    }
    return q;
  }, [filters]);
  const nameOf = (list: Pick[] | undefined, id: string) => (list ?? []).find((x) => String(x.id) === id)?.name;
  const schedule = useScheduleEmail({
    report: "item-sales-analysis",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [
      `One line per ${byLabel.toLowerCase()}`,
      COMPARES.find((c) => c.value === compare)?.label ?? "",
      group ? nameOf(data?.groups, group) : "",
      brand ? nameOf(data?.brands, brand) : "",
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
        sub={`${data?.company_name ?? ""}: what each item sold in the period: quantity net of returns, rates, value, share and change on the earlier period.`}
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
            Group By
            <Combobox ariaLabel="Group By" options={BYS} value={by} onChange={(v) => change(setBy)(v || "item")} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Brand
            <Combobox ariaLabel="Brand" options={options(data?.brands)} value={brand} empty="All brands" onChange={change(setBrand)} />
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
            <span className="stat-label">{by === "item" ? "Items Sold" : `${byLabel} Lines`}</span>
            <span className="stat-value">{s.items.toLocaleString("en-IN")}</span>
            <span className="stat-note">of {s.active.toLocaleString("en-IN")} active items</span>
          </div>
          <div className="stat">
            <span className="stat-label">Quantity</span>
            <span className="stat-value">{s.qty ?? "—"}</span>
            <span className="stat-note">{s.qty ? "net of returns" : "items sold in different units"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Sales Value ₹</span>
            <span className="stat-value">{rupees(s.value)}</span>
            <span className="stat-note">{notes ? "net of credit notes" : "credit notes left out"}</span>
          </div>
          {earlier && (
            <div className="stat">
              <span className="stat-label">vs {earlier}</span>
              <span className="stat-value">{s.change === null ? "—" : signed(s.change)}</span>
              <span className="stat-note">₹{rupees(s.prev_value)} then</span>
            </div>
          )}
          {earlier && (
            <div className="stat">
              <span className="stat-label">Avg Rate Change</span>
              <span className="stat-value">{s.rate_move === null ? "—" : signed(s.rate_move)}</span>
              <span className="stat-note">same items, same units</span>
            </div>
          )}
          <div className={`stat ${s.quiet ? "warn" : ""}`}>
            <span className="stat-label">Not Sold 90 Days</span>
            <span className="stat-value">{s.quiet}</span>
            <span className="stat-note" title={s.quiet_names.join(", ")}>
              items with stock
            </span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick item-analysis" data-title={title}>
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
                    <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the invoices" : "Show the invoices"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                      {folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {folds.is(r.key) && <LineRows companyId={companyId} url={`${base}?${filters}&lines=${encodeURIComponent(r.key)}`} columns={shown} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0
                      ? `Total: ${plural(data.count, "line", "lines")}`
                      : c.key === "value"
                        ? rupees(data.totals.value)
                        : c.key === "share"
                          ? "100%"
                          : c.key === "change" && s?.change
                            ? signed(s.change)
                            : ""}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="lines" onPage={setPage} />
      {s && s.by_group.length > 0 && (
        <div className="tds-boxes">
          <Section title="By Item Group">
            <table className="report">
              <thead>
                <tr>
                  <th>Item Group</th>
                  <th className="num">Items</th>
                  <th className="num">Sales Value ₹</th>
                  <th />
                  <th className="num">Share</th>
                </tr>
              </thead>
              <tbody>
                {s.by_group.map((g) => (
                  <tr key={g.group}>
                    <td>{g.group}</td>
                    <td className="num">{g.items}</td>
                    <td className="num">
                      <b>{rupees(g.value)}</b>
                    </td>
                    <td className="share-cell">
                      <div className="share-bar wide">
                        <i style={{ width: `${Math.min(100, Number(g.share))}%` }} />
                      </div>
                    </td>
                    <td className="num">{g.share}%</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total</td>
                  <td />
                  <td className="num">{rupees(s.value)}</td>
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
        One line per item (or per item group, brand or HSN with "Group By"), from submitted sales invoices by invoice date. Quantity is in the unit on the invoice; an item sold in two units gives two
        lines. "Include Credit Notes" takes goods that came back (or were not coming back) off the quantity and value, and a rate difference off the value only. "Avg Rate" is value divided by
        quantity. "Compare With" picks the same days last year, the period of the same length just before, or none. Click ▸ to see the invoices and credit notes of a line, each figure under its own
        column. Rates and values are before GST.
      </p>
    </section>
  );
}
