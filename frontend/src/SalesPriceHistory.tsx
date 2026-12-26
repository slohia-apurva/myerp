import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { useItemSearch } from "./ItemSearch";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy } from "./Reports";

/** Reports › Sales › Item-wise › Sales Price History (Sidharth, 2026-12-16, preview
 * mockups/sales-price-history/1). */

type Row = {
  key: number;
  invoice_id: number;
  number: string;
  date: string;
  customer: string;
  salesman: string;
  item_id: number;
  code: string;
  item: string;
  qty: string | null;
  unit: string;
  rate: string | null;
  list: string | null;
  source: string;
  vs_list: string | null;
};
type Summary = {
  unit: string;
  times: number;
  customers: number;
  items: number;
  qty: string;
  avg: string | null;
  low: string | null;
  high: string | null;
  last: { rate: string; date: string; customer: string } | null;
  first_rate: string | null;
  change: string | null;
  list_change: string | null;
  below_list: number;
  below_typed: number;
  chart: { labels: string[]; series: { name: string; points: (string | null)[] }[]; list: (string | null)[] };
  by_customer: { id: number; name: string; times: number; qty: string; avg: string | null; last: string | null; last_date: string }[];
  by_item: {
    id: number;
    code: string;
    name: string;
    times: number;
    qty: string | null;
    unit: string;
    avg: string | null;
    last: string | null;
    list: string | null;
    change: string | null;
    counted: boolean;
  }[];
  price_changes: { from: string; price: string; min_qty: string; rate: string; change: string | null }[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & { company_name: string; groups: Pick[]; customers: Pick[]; branches: Pick[]; name: string; summary: Summary };
type Found = { id: number; name: string; item_number: string };

const FORS = [
  { value: "item", label: "Item" },
  { value: "group", label: "Item Group" },
];
const BYS = [
  { value: "month", label: "Month" },
  { value: "week", label: "Week" },
  { value: "quarter", label: "Quarter" },
];
const SOURCE_PILL: Record<string, string> = { "Party price": "on", "Price list": "on", Typed: "warn" };
const COLOURS = ["#1e7a4c", "#2563eb", "#b45309", "#7c3aed", "#0f766e", "#c2410c"];
const LIST_COLOUR = "#c0567a";
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const yearAgo = () => {
  const d = new Date();
  d.setMonth(d.getMonth() - 11, 1);
  return iso(d);
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (qty: string | null, unit: string) => (qty === null ? "" : `${Number(qty).toLocaleString("en-IN", { maximumFractionDigits: 3 })} ${unit}`);
const signedPct = (v: string | null) => (v === null ? "" : `${Number(v) > 0 ? "+" : ""}${v}%`);
const tone = (v: string | null) => (v === null || Number(v) === 0 ? "small" : Number(v) > 0 ? "rate-down" : "rate-up");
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

/** The rate per period, one line per customer, and the price list line dotted. */
function RateChart({ chart }: { chart: Summary["chart"] }) {
  const W = 760,
    H = 260,
    L = 56,
    T = 16,
    B = 34,
    R = 20;
  const values = [...chart.series.flatMap((s) => s.points), ...chart.list].filter((v): v is string => v !== null).map(Number);
  if (!values.length) return <p className="small">No sales in these dates.</p>;
  let lo = Math.min(...values),
    hi = Math.max(...values);
  const pad = Math.max((hi - lo) * 0.15, hi * 0.01, 1);
  lo = Math.max(0, lo - pad);
  hi = hi + pad;
  const step = Math.pow(10, Math.floor(Math.log10((hi - lo) / 4)));
  const nice = [1, 2, 2.5, 5, 10].map((m) => m * step).find((s) => (hi - lo) / s <= 6) ?? step * 10;
  lo = Math.floor(lo / nice) * nice;
  hi = Math.ceil(hi / nice) * nice;
  const n = chart.labels.length;
  const X = (i: number) => L + (n === 1 ? (W - L - R) / 2 : (i * (W - L - R)) / (n - 1));
  const Y = (v: number) => T + ((hi - v) * (H - T - B)) / (hi - lo || 1);
  const ticks: number[] = [];
  for (let v = lo; v <= hi + nice / 2; v += nice) ticks.push(v);
  const every = Math.ceil(n / 12);
  const line = (pts: (string | null)[]) =>
    pts
      .map((v, i) => (v === null ? null : `${X(i).toFixed(1)},${Y(Number(v)).toFixed(1)}`))
      .filter(Boolean)
      .join(" ");
  const hasList = chart.list.some((v) => v !== null);
  return (
    <>
      <svg viewBox={`0 0 ${W} ${H}`} className="rate-chart" role="img" aria-label="Rate by period">
        {ticks.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#eef1f3" />
            <text x={L - 8} y={Y(v) + 4} fontSize={11} textAnchor="end" fill="#5f6b78">
              {v.toLocaleString("en-IN")}
            </text>
          </g>
        ))}
        {chart.labels.map((l, i) =>
          i % every === 0 ? (
            <text key={l + i} x={X(i)} y={H - 10} fontSize={11} textAnchor="middle" fill="#5f6b78">
              {l}
            </text>
          ) : null,
        )}
        {hasList && <polyline points={line(chart.list)} fill="none" stroke={LIST_COLOUR} strokeWidth={2} strokeDasharray="6 5" />}
        {chart.series.map((s, k) => {
          const c = COLOURS[k % COLOURS.length];
          return (
            <g key={s.name}>
              <polyline points={line(s.points)} fill="none" stroke={c} strokeWidth={2.5} />
              {s.points.map((v, i) =>
                v === null ? null : (
                  <circle key={i} cx={X(i)} cy={Y(Number(v))} r={4} fill="#fff" stroke={c} strokeWidth={2.5}>
                    <title>{`${s.name}, ${chart.labels[i]}: ${v}`}</title>
                  </circle>
                ),
              )}
            </g>
          );
        })}
      </svg>
      <div className="chart-legend">
        {chart.series.map((s, i) => (
          <span key={s.name}>
            <i style={{ background: COLOURS[i % COLOURS.length] }} />
            {s.name}
          </span>
        ))}
        {hasList && (
          <span>
            <i style={{ background: LIST_COLOUR }} />
            Price list (dotted)
          </span>
        )}
      </div>
    </>
  );
}

/** Reports › Sales › Item-wise › Sales Price History: the rates an item (or an item group) was
 * sold at over time, customer by customer, against the price list and party prices. */
export function SalesPriceHistoryPage({ companyId }: { companyId: number }) {
  const [forWhat, setFor] = useKept("SalesPriceHistory.for", "item");
  const [item, setItem] = useKept("SalesPriceHistory.item", "");
  const [group, setGroup] = useKept("SalesPriceHistory.group", "");
  const [from, setFrom] = useKept("SalesPriceHistory.from", yearAgo());
  const [to, setTo] = useKept("SalesPriceHistory.to", today());
  const [customer, setCustomer] = useKept("SalesPriceHistory.customer", "");
  const [branch, setBranch] = useKept("SalesPriceHistory.branch", "");
  const [by, setBy] = useKept("SalesPriceHistory.by", "month");
  const [page, setPage] = useKept("SalesPriceHistory.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const base = `v1/companies/${companyId}/sales-price-history/`;
  const { items: found, onType } = useItemSearch<Found>(base, [item]);
  const picked = forWhat === "group" ? group : item;
  const s = data?.summary;
  const group_ = forWhat === "group";
  const per = s?.unit ? `per ${s.unit}` : "";

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      { key: "date", label: "Date", fixed: true, nowrap: true, cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      {
        key: "invoice",
        label: "Invoice",
        standard: true,
        search: "invoice",
        cell: (r) => <Link href={`#/companies/${companyId}/sales-invoices?view=${r.invoice_id}`}>{r.number}</Link>,
        text: (r) => r.number,
      },
      { key: "customer", label: "Customer", standard: true, search: "customer_text", cell: (r) => r.customer, text: (r) => r.customer },
      { key: "salesman", label: "Salesman", standard: true, search: "salesman_text", cell: (r) => r.salesman, text: (r) => r.salesman },
      {
        key: "item",
        label: "Item",
        standard: group_,
        search: "item_text",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${r.item_id}`}>{r.code}</Link> {r.item}
          </>
        ),
        text: (r) => `${r.code} ${r.item}`.trim(),
      },
      { key: "qty", label: "Qty", standard: true, num: true, cell: (r) => qtyText(r.qty, r.unit), text: (r) => qtyText(r.qty, r.unit) },
      { key: "rate", label: "Sold At ₹", standard: true, num: true, cell: (r) => <b>{r.rate ?? ""}</b>, text: (r) => r.rate ?? "" },
      { key: "list", label: "List Rate ₹", standard: true, num: true, cell: (r) => r.list ?? "—", text: (r) => r.list ?? "" },
      {
        key: "source",
        label: "Rate From",
        standard: true,
        search: "source_text",
        sort: false,
        cell: (r) => <span className={`pill ${SOURCE_PILL[r.source] ?? ""}`}>{r.source}</span>,
        text: (r) => r.source,
      },
      { key: "vs_list", label: "vs List", standard: true, num: true, cell: (r) => <span className={tone(r.vs_list)}>{signedPct(r.vs_list)}</span>, text: (r) => signedPct(r.vs_list) },
    ],
    [companyId, group_],
  );
  const columns = useColumns<Row>("sales-price-history", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SalesPriceHistory", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    q.set("for", forWhat);
    if (forWhat === "group" && group) q.set("group", group);
    if (forWhat === "item" && item) q.set("item", item);
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    if (customer) q.set("customer", customer);
    if (branch) q.set("branch", branch);
    q.set("by", by);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [forWhat, group, item, from, to, customer, branch, by, columns.sort, searches]);
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Sales Price History";
  const scope = [data?.company_name, data?.name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data || !picked },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data || !picked },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const showItem = (id: number) => {
    setFor("item");
    setItem(String(id));
    setPage(1);
  };
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: the rates one item (or item group) was sold at over time, customer by customer, against the price list and party prices.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Show For
            <Combobox ariaLabel="Show For" options={FORS} value={forWhat} onChange={(v) => change(setFor)(v || "item")} />
          </label>
          {group_ ? (
            <label>
              <span className="req">Item Group</span>
              <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} placeholder="Type to search item groups…" onChange={change(setGroup)} />
            </label>
          ) : (
            <label className="price-item">
              <span className="req">Item</span>
              <Combobox
                ariaLabel="Item"
                options={found.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))}
                value={item}
                placeholder="Type to search items sold…"
                onChange={change(setItem)}
                onType={onType}
              />
            </label>
          )}
          <label>
            Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Customer
            <Combobox ariaLabel="Customer" options={options(data?.customers)} value={customer} empty="All customers" onChange={change(setCustomer)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label>
            Chart By
            <Combobox ariaLabel="Chart By" options={BYS} value={by} onChange={(v) => change(setBy)(v || "month")} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {!picked && <p className="small">{group_ ? "Pick an item group to see its rates." : "Pick an item to see every rate it was sold at."}</p>}
      {picked && s && (
        <>
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Times Sold</span>
              <span className="stat-value">{s.times.toLocaleString("en-IN")}</span>
              <span className="stat-note">
                to {plural(s.customers, "customer", "customers")}
                {group_ ? ` · ${plural(s.items, "item", "items")}` : ""}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Average ₹</span>
              <span className="stat-value">{s.avg ?? "—"}</span>
              <span className="stat-note">{per} (by qty)</span>
            </div>
            <div className="stat">
              <span className="stat-label">Low – High ₹</span>
              <span className="stat-value">{s.low === null ? "—" : s.low === s.high ? s.low : `${s.low} – ${s.high}`}</span>
            </div>
            <div className="stat">
              <span className="stat-label">Last ₹</span>
              <span className="stat-value">{s.last ? s.last.rate : "—"}</span>
              <span className="stat-note">{s.last ? `${dmy(s.last.date)} · ${s.last.customer}` : ""}</span>
            </div>
            <div className="stat">
              <span className="stat-label">Change in the Dates</span>
              <span className="stat-value">{s.change === null ? "—" : signedPct(s.change)}</span>
              <span className="stat-note">{s.list_change === null ? (s.change === null ? "one rate only" : `${s.first_rate} → ${s.last?.rate}`) : `price list ${signedPct(s.list_change)}`}</span>
            </div>
            <div className={`stat ${s.below_list ? "warn" : ""}`}>
              <span className="stat-label">Below List</span>
              <span className="stat-value">{plural(s.below_list, "sale", "sales")}</span>
              <span className="stat-note">{s.below_typed ? `${s.below_typed} rate typed` : "after credit notes"}</span>
            </div>
          </div>
          <div className="tds-boxes">
            <Section title={`Rate by ${BYS.find((b) => b.value === by)?.label ?? "Month"}`}>
              <RateChart chart={s.chart} />
            </Section>
            <Section title="By Customer">
              <table className="report">
                <thead>
                  <tr>
                    <th>Customer</th>
                    <th className="num">Times</th>
                    <th className="num">Qty</th>
                    <th className="num">Avg ₹</th>
                    <th className="num">Last ₹</th>
                    <th>Last Sold</th>
                  </tr>
                </thead>
                <tbody>
                  {s.by_customer.length === 0 && (
                    <tr>
                      <td colSpan={6} className="small">
                        No sales in these dates.
                      </td>
                    </tr>
                  )}
                  {s.by_customer.map((x) => (
                    <tr key={x.id}>
                      <td>{x.name}</td>
                      <td className="num">{x.times}</td>
                      <td className="num">{qtyText(x.qty, s.unit)}</td>
                      <td className="num">{x.avg}</td>
                      <td className="num">{x.last}</td>
                      <td>{dmy(x.last_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Section>
          </div>
          <div className="tds-boxes">
            {group_ ? (
              <Section title="By Item">
                <table className="report">
                  <thead>
                    <tr>
                      <th>Item</th>
                      <th className="num">Times</th>
                      <th className="num">Qty</th>
                      <th className="num">Avg ₹</th>
                      <th className="num">Last ₹</th>
                      <th className="num">List ₹</th>
                      <th className="num">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.by_item.map((x) => (
                      <tr key={x.id}>
                        <td>
                          <a
                            href="#"
                            onClick={(e) => {
                              e.preventDefault();
                              showItem(x.id);
                            }}
                          >
                            {x.code}
                          </a>{" "}
                          {x.name}
                          {!x.counted && <div className="small">other unit: not in the group figures</div>}
                        </td>
                        <td className="num">{x.times}</td>
                        <td className="num">{qtyText(x.qty, x.unit)}</td>
                        <td className="num">{x.avg}</td>
                        <td className="num">{x.last}</td>
                        <td className="num">{x.list ?? "—"}</td>
                        <td className="num">
                          <span className={tone(x.change)}>{signedPct(x.change)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="small">Click an item to see its own history and price changes. Items sold in a different unit from the rest are listed but kept out of the group figures and chart.</p>
              </Section>
            ) : (
              <Section title="Price Changes">
                <table className="report">
                  <thead>
                    <tr>
                      <th>From</th>
                      <th>Price List · Party Price</th>
                      <th className="num">Rate ₹</th>
                      <th className="num">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.price_changes.length === 0 && (
                      <tr>
                        <td colSpan={4} className="small">
                          No selling price list or party price for this item.
                        </td>
                      </tr>
                    )}
                    {s.price_changes.map((x, i) => (
                      <tr key={i}>
                        <td>{dmy(x.from)}</td>
                        <td>
                          {x.price}
                          {Number(x.min_qty) > 1 && <div className="small">from {x.min_qty}</div>}
                        </td>
                        <td className="num">{x.rate}</td>
                        <td className="num">
                          <span className={tone(x.change)}>{signedPct(x.change)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Section>
            )}
          </div>
          <h3 className="report-sub">Every Sale</h3>
          <div className="report-scroll">
            <table className="report pick item-analysis" data-title={title}>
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
                      {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No submitted invoices in these dates."}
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
              </tbody>
            </table>
          </div>
          <Pager data={data} noun="sales" onPage={setPage} />
        </>
      )}
      <p className="small no-print">
        Every submitted sales invoice line of the item in the dates, newest first, per unit before GST in the item's main unit, after rate-difference credit notes. "Show For" "Item Group" takes all
        the items of the group and its sub-groups together: the boxes and chart are averages by quantity (items in another unit left out), and "By Item" lists each one. "Rate From" says where the
        order rate came from: "Party price" or "Price list" (both locked on the order) or "Typed" (no price found). "List Rate" is that rate, or for a typed rate what the customer's price list gave on
        the day. The dotted line is the price list rate each period.
      </p>
    </section>
  );
}
