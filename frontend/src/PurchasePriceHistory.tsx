import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { BatchLink } from "./BatchLink";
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

/** Reports › Purchase › Purchase Price History (Sidharth, 2026-12-05, previews
 * mockups/purchase-price-history/1 and 2). */

type Row = {
  key: string;
  invoice_id: number;
  number: string;
  bill_no: string;
  bill_date: string | null;
  date: string;
  supplier: string;
  item_id: number;
  code: string;
  item: string;
  qty: string | null;
  unit: string;
  order_id: number | null;
  order: string;
  source: string;
  locked: boolean;
  agreed: string | null;
  rate: string | null;
  landed: string | null;
  above: boolean;
  change: string | null;
  batches: { id: number; number: string }[];
};
type At = { rate: string; date: string; supplier: string } | null;
type Summary = {
  unit: string;
  bills: number;
  items: number;
  qty: string;
  last: At;
  avg: string | null;
  low: At;
  high: At;
  change: string | null;
  first_rate: string | null;
  agreed_low: string | null;
  agreed_high: string | null;
  agreed_source: string;
  chart: { labels: string[]; series: { name: string; points: (string | null)[] }[]; agreed: (string | null)[] };
  by_supplier: { id: number; name: string; bills: number; qty: string; avg: string | null; last: string | null; last_date: string; own: string | null }[];
  by_item: { id: number; code: string; name: string; bills: number; qty: string | null; unit: string; avg: string | null; last: string | null; agreed: string | null; change: string | null; counted: boolean }[];
  agreed_changes: { from: string; price: string; supplier: string; min_qty: string; rate: string; change: string | null }[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & { company_name: string; groups: Pick[]; suppliers: Pick[]; branches: Pick[]; name: string; summary: Summary };
type Found = { id: number; name: string; item_number: string };

const FORS = [
  { value: "item", label: "Item" },
  { value: "group", label: "Item Group" },
];
const RATES = [
  { value: "bill", label: "Bill Rate" },
  { value: "landed", label: "Landed Rate" },
];
const BYS = [
  { value: "month", label: "Month" },
  { value: "week", label: "Week" },
  { value: "quarter", label: "Quarter" },
];
const COLOURS = ["#1e7a4c", "#c2410c", "#2563eb", "#7c3aed", "#b45309", "#0f766e"];
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const yearAgo = () => {
  const d = new Date();
  d.setMonth(d.getMonth() - 11, 1);
  return iso(d);
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (qty: string | null, unit: string) => (qty === null ? "" : `${Number(qty).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} ${unit}`);
const signedPct = (v: string | null) => (v === null ? "" : `${Number(v) > 0 ? "+" : ""}${v}%`);
const tone = (v: string | null) => (v === null || Number(v) === 0 ? "small" : Number(v) > 0 ? "rate-up" : "rate-down");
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

/** The rate per period, one line per supplier, and the agreed rate dashed. */
function RateChart({ chart }: { chart: Summary["chart"] }) {
  const W = 1180,
    H = 260,
    L = 56,
    T = 16,
    B = 34,
    R = 20;
  const values = [...chart.series.flatMap((s) => s.points), ...chart.agreed].filter((v): v is string => v !== null).map(Number);
  if (!values.length) return <p className="small">No bills in these dates.</p>;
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
  const every = Math.ceil(n / 14);
  const line = (pts: (string | null)[]) =>
    pts
      .map((v, i) => (v === null ? null : `${X(i).toFixed(1)},${Y(Number(v)).toFixed(1)}`))
      .filter(Boolean)
      .join(" ");
  return (
    <>
      <div className="chart-legend">
        {chart.series.map((s, i) => (
          <span key={s.name}>
            <i style={{ background: COLOURS[i % COLOURS.length] }} />
            {s.name}
          </span>
        ))}
        {chart.agreed.some((v) => v !== null) && (
          <span>
            <i className="dashed" />
            Agreed (order rate)
          </span>
        )}
      </div>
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
        {chart.agreed.some((v) => v !== null) && <polyline points={line(chart.agreed)} fill="none" stroke="#9aa5b1" strokeWidth={2} strokeDasharray="6 5" />}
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
    </>
  );
}

/** Reports › Purchase › Purchase Price History: every rate paid for an item, or an item group
 * together, over time, supplier by supplier, against the agreed price. */
export function PurchasePriceHistoryPage({ companyId }: { companyId: number }) {
  const [forWhat, setFor] = useKept("PriceHistory.for", "item");
  const [item, setItem] = useKept("PriceHistory.item", "");
  const [group, setGroup] = useKept("PriceHistory.group", "");
  const [from, setFrom] = useKept("PriceHistory.from", yearAgo());
  const [to, setTo] = useKept("PriceHistory.to", today());
  const [supplier, setSupplier] = useKept("PriceHistory.supplier", "");
  const [rate, setRate] = useKept("PriceHistory.rate", "bill");
  const [by, setBy] = useKept("PriceHistory.by", "month");
  const [agreed, setAgreed] = useKept("PriceHistory.agreed", true);
  const [page, setPage] = useKept("PriceHistory.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const base = `v1/companies/${companyId}/purchase-price-history/`;
  const { items: found, onType } = useItemSearch<Found>(base, [item]);
  const picked = forWhat === "group" ? group : item;
  const s = data?.summary;
  const group_ = forWhat === "group";
  const unit = s?.unit ? ` / ${s.unit}` : "";

  const doc = useCallback((kind: string, id: number) => `#/companies/${companyId}/${kind}?view=${id}`, [companyId]);
  const all: ReportColumn<Row>[] = useMemo(
    () => [
      { key: "date", label: "Bill Date", fixed: true, nowrap: true, cell: (r) => dmy(r.bill_date ?? r.date), text: (r) => dmy(r.bill_date ?? r.date) },
      {
        key: "invoice",
        label: "Purchase Invoice",
        standard: true,
        search: "invoice",
        cell: (r) => (
          <>
            <Link href={doc("purchase-invoices", r.invoice_id)}>{r.number}</Link>
            {r.bill_no && <div className="small">Bill {r.bill_no}</div>}
          </>
        ),
        text: (r) => [r.number, r.bill_no && `Bill ${r.bill_no}`].filter(Boolean).join(" · "),
      },
      { key: "supplier", label: "Supplier", standard: true, search: "supplier_text", cell: (r) => r.supplier, text: (r) => r.supplier },
      {
        key: "item",
        label: "Item",
        standard: true,
        search: "item_text",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${r.item_id}`}>{r.code}</Link> {r.item}
          </>
        ),
        text: (r) => `${r.code} ${r.item}`.trim(),
      },
      {
        key: "order",
        label: "Order · Price",
        standard: true,
        search: "order",
        cell: (r) =>
          r.order_id ? (
            <>
              <Link href={doc("purchase-orders", r.order_id)}>{r.order}</Link>
              <div className="small">
                <span className={`pill ${r.locked ? "on" : "warn"}`}>{r.locked ? "Locked" : "Typed"}</span> {r.locked ? r.source : ""}
              </div>
            </>
          ) : (
            <span className="small">{r.source}</span>
          ),
        text: (r) => (r.order_id ? `${r.order} · ${r.locked ? `Locked: ${r.source}` : "Typed"}` : r.source),
      },
      { key: "qty", label: "Qty", standard: true, num: true, cell: (r) => qtyText(r.qty, r.unit), text: (r) => qtyText(r.qty, r.unit) },
      { key: "agreed", label: "Order Rate ₹", standard: true, num: true, sort: false, cell: (r) => r.agreed ?? "—", text: (r) => r.agreed ?? "" },
      {
        key: "rate",
        label: "Bill Rate ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            <b>{r.rate ?? ""}</b>
            {r.above && r.rate && r.agreed && <div className="small late">+{(Number(r.rate) - Number(r.agreed)).toFixed(2)} above order</div>}
          </>
        ),
        text: (r) => r.rate ?? "",
      },
      { key: "landed", label: "Landed Rate ₹", standard: true, num: true, cell: (r) => r.landed ?? "", text: (r) => r.landed ?? "" },
      { key: "prev", label: "vs Previous", standard: true, num: true, cell: (r) => <span className={tone(r.change)}>{signedPct(r.change)}</span>, text: (r) => signedPct(r.change) },
      {
        key: "batch",
        label: "Batch",
        standard: true,
        search: "batch",
        cell: (r) =>
          r.batches.map((b, i) => (
            <span key={b.id}>
              {i > 0 && ", "}
              <BatchLink id={b.id} number={b.number} />
            </span>
          )),
        text: (r) => r.batches.map((b) => b.number).join(", "),
      },
    ],
    [doc],
  );
  const columns = useColumns<Row>("purchase-price-history", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("PriceHistory", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    q.set("for", forWhat);
    if (forWhat === "group" && group) q.set("group", group);
    if (forWhat === "item" && item) q.set("item", item);
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    if (supplier) q.set("supplier", supplier);
    q.set("rate", rate);
    q.set("by", by);
    q.set("agreed", agreed ? "1" : "0");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [forWhat, group, item, from, to, supplier, rate, by, agreed, columns.sort, searches]);
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Purchase Price History";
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
  const at = (x: At) => (x ? `${dmy(x.date)} · ${x.supplier}` : "");
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every rate paid for an item, or all the items of an item group together, over time, supplier by supplier, against the agreed price.`}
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
              <Combobox ariaLabel="Item" options={found.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))} value={item} placeholder="Type to search items bought…" onChange={change(setItem)} onType={onType} />
            </label>
          )}
          <label>
            Posting Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(data?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          <label>
            Rate Shown
            <Combobox ariaLabel="Rate Shown" options={RATES} value={rate} onChange={(v) => change(setRate)(v || "bill")} />
          </label>
          <label>
            Chart By
            <Combobox ariaLabel="Chart By" options={BYS} value={by} onChange={(v) => change(setBy)(v || "month")} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={agreed} onChange={(e) => change(setAgreed)(e.target.checked)} /> Show the Agreed Price Line
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {!picked && <p className="small">{group_ ? "Pick an item group to see its rates." : "Pick an item to see every rate paid for it."}</p>}
      {picked && s && (
        <>
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Last Rate Paid ₹{unit}</span>
              <span className="stat-value">{s.last ? s.last.rate : "—"}</span>
              <span className="stat-note">{at(s.last)}</span>
            </div>
            <div className="stat">
              <span className="stat-label">Average Rate ₹ (by qty)</span>
              <span className="stat-value">{s.avg ?? "—"}</span>
              <span className="stat-note">
                {plural(s.bills, "bill", "bills")}
                {group_ ? ` · ${plural(s.items, "item", "items")}` : ""} · {qtyText(s.qty, s.unit)}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Lowest ₹</span>
              <span className="stat-value rate-down">{s.low ? s.low.rate : "—"}</span>
              <span className="stat-note">{at(s.low)}</span>
            </div>
            <div className="stat bad">
              <span className="stat-label">Highest ₹</span>
              <span className="stat-value bad">{s.high ? s.high.rate : "—"}</span>
              <span className="stat-note">{at(s.high)}</span>
            </div>
            <div className="stat warn">
              <span className="stat-label">Change in the Dates</span>
              <span className="stat-value">{s.change === null ? "—" : signedPct(s.change)}</span>
              <span className="stat-note">{s.change === null ? "one rate only" : `${s.first_rate} → ${s.last?.rate}`}</span>
            </div>
            <div className="stat">
              <span className="stat-label">Agreed Price Today ₹</span>
              <span className="stat-value">{!s.agreed_low ? "—" : s.agreed_low === s.agreed_high ? s.agreed_low : `${s.agreed_low} – ${s.agreed_high}`}</span>
              <span className="stat-note">{s.agreed_source || "no buying price set"}</span>
            </div>
          </div>
          <Section title={`Rate by ${BYS.find((b) => b.value === by)?.label ?? "Month"}`}>
            <RateChart chart={s.chart} />
          </Section>
          <div className="tds-boxes">
            <Section title="By Supplier">
              <table className="report">
                <thead>
                  <tr>
                    <th>Supplier</th>
                    <th className="num">Bills</th>
                    <th className="num">Qty</th>
                    <th className="num">Avg ₹</th>
                    <th className="num">Last ₹</th>
                    {!group_ && <th className="num">Own Price ₹</th>}
                  </tr>
                </thead>
                <tbody>
                  {s.by_supplier.length === 0 && (
                    <tr>
                      <td colSpan={6} className="small">
                        No bills in these dates.
                      </td>
                    </tr>
                  )}
                  {s.by_supplier.map((x) => (
                    <tr key={x.id}>
                      <td>
                        {x.name}
                        <div className="small">last {dmy(x.last_date)}</div>
                      </td>
                      <td className="num">{x.bills}</td>
                      <td className="num">{qtyText(x.qty, s.unit)}</td>
                      <td className="num">{x.avg}</td>
                      <td className={`num${x.own && x.last && Number(x.last) > Number(x.own) ? " late" : ""}`}>{x.last}</td>
                      {!group_ && <td className="num">{x.own ?? "—"}</td>}
                    </tr>
                  ))}
                  {s.by_supplier.length > 0 && (
                    <tr className="report-total">
                      <td>Total</td>
                      <td className="num">{s.bills}</td>
                      <td className="num">{qtyText(s.qty, s.unit)}</td>
                      <td className="num">{s.avg}</td>
                      <td />
                      {!group_ && <td />}
                    </tr>
                  )}
                </tbody>
              </table>
            </Section>
            {group_ ? (
              <Section title="By Item">
                <table className="report">
                  <thead>
                    <tr>
                      <th>Item</th>
                      <th className="num">Bills</th>
                      <th className="num">Qty</th>
                      <th className="num">Avg ₹</th>
                      <th className="num">Last ₹</th>
                      <th className="num">Agreed ₹</th>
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
                        <td className="num">{x.bills}</td>
                        <td className="num">{qtyText(x.qty, x.unit)}</td>
                        <td className="num">{x.avg}</td>
                        <td className="num">{x.last}</td>
                        <td className="num">{x.agreed ?? "—"}</td>
                        <td className="num">
                          <span className={tone(x.change)}>{x.change === null ? "" : signedPct(x.change)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="small">Click an item to see its own history, with its agreed price changes. Items bought in a different unit from the rest are listed but kept out of the group average and chart.</p>
              </Section>
            ) : (
              <Section title="Agreed Price Changes">
                <table className="report">
                  <thead>
                    <tr>
                      <th>From</th>
                      <th>Price</th>
                      <th>Supplier</th>
                      <th className="num">Rate ₹</th>
                      <th className="num">Change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.agreed_changes.length === 0 && (
                      <tr>
                        <td colSpan={5} className="small">
                          No buying price list or supplier's own price for this item.
                        </td>
                      </tr>
                    )}
                    {s.agreed_changes.map((x, i) => (
                      <tr key={i}>
                        <td>{dmy(x.from)}</td>
                        <td>
                          {x.price}
                          {Number(x.min_qty) > 1 && <div className="small">from {x.min_qty}</div>}
                        </td>
                        <td>{x.supplier}</td>
                        <td className="num">{x.rate}</td>
                        <td className="num">
                          <span className={tone(x.change)}>{signedPct(x.change)}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <p className="small">When the price list or a supplier's own price for this item changed, from the price masters.</p>
              </Section>
            )}
          </div>
          <h3 className="report-sub">Every Purchase</h3>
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
                      {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No submitted bills in these dates."}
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
          <Pager data={data} noun="bills" onPage={setPage} />
        </>
      )}
      <p className="small no-print">
        "Show For" is "Item" (one item, with its "Agreed Price Changes") or "Item Group" (all the items of the group and its sub-groups together: the boxes, chart and "By Supplier" are averages by quantity across the items, and "By Item" lists each one). Every submitted bill line in the dates,
        newest first, after rate debit notes and supplementary bills. "Bill Rate" is per unit before GST, in the item's main unit; "Landed Rate" adds the charges put to stock cost from the goods receipt. "vs Previous" compares with the bill just before it from any supplier. The chart shows the
        average rate each period per supplier, by quantity; the dashed line is the agreed rate on the purchase orders behind those bills. Click a bill, order or batch to open it.
      </p>
    </section>
  );
}
