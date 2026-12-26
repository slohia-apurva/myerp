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

/** Reports › Purchase › Supplier Performance (Sidharth, 2026-12-05, preview
 * mockups/supplier-performance/1). */

type Row = {
  key: string;
  id: number;
  name: string;
  orders: number;
  lines: number;
  value: string;
  due: number;
  on_time: string | null;
  late_orders: number;
  avg_late: string | null;
  filled: string | null;
  lead: string | null;
  rejected: string | null;
  returned: string | null;
  complaints: number;
  complaint_pct: string | null;
  quality: string | null;
  quality_without: string | null;
  above: string;
  above_pct: string | null;
  matched: string | null;
  gst: string | null;
  score: number | null;
  grade: string;
  was: number | null;
  change: number | null;
};
type Late = { order_id: number; order: string; item: string; expected: string | null; receipt_id: number | null; receipt: string; received_on: string | null; days: number; got: string; qty: string; unit: string; closed: boolean };
type Detail = {
  late: Late[];
  rejects: { receipt_id: number; receipt: string; item: string; qty: string; of: string; unit: string }[];
  damaged: number;
  wrong_print: number;
  receipts: number;
  above: { invoice_id: number; number: string; item: string; agreed: string; rate: string | null; value: string }[];
  missing_2b: { id: number; number: string; bill_no: string; date: string | null }[];
};
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  rated: number;
  orders: number;
  lines: number;
  on_time: string | null;
  was_on_time: string | null;
  bad: string | null;
  above: string;
  above_suppliers: number;
  grades: { A: number; B: number; C: number };
  fell: number;
  weights: Record<string, number>;
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & { company_name: string; branches: Pick[]; groups: Pick[]; suppliers: Pick[]; earlier: [string, string] | null; summary: Summary };

const COMPARES = [
  { value: "previous", label: "Previous period" },
  { value: "year", label: "Same dates last year" },
  { value: "none", label: "No comparison" },
];
const WATCH_PILL: Record<string, string> = { fell: "solid-bad", quality: "warn", late: "warn" };
const GRADE_PILL: Record<string, string> = { A: "solid", B: "warn", C: "solid-bad" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const threeMonthsBack = () => {
  const d = new Date();
  return iso(new Date(d.getFullYear(), d.getMonth() - 2, 1));
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const pc = (v: string | null) => (v === null ? "" : `${Number(v)}%`);
/** Green when good, red when bad, plain between; `low` when a lower number is better. */
const tone = (v: string | null, good: number, bad: number, low = false) => {
  if (v === null) return undefined;
  const n = Number(v);
  if (low ? n > bad : n < bad) return "rate-up";
  if (low ? n <= good : n >= good) return "rate-down";
  return undefined;
};
const num = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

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

/** One supplier's late or short deliveries and its quality, price and GSTR-2B notes. */
function DetailRow({ url, cols, companyId }: { url: string; cols: number; companyId: number }) {
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Detail>(url).then(setD, setError);
  }, [url]);
  const doc = (kind: string, id: number) => `#/companies/${companyId}/${kind}?view=${id}`;
  return (
    <tr className="fold-out">
      <td />
      <td colSpan={cols - 1}>
        <ErrorNote error={error} />
        {d === null ? (
          <span className="small">Loading…</span>
        ) : (
          <div className="perf-detail">
            <div>
              <h3 className="report-sub">Late or Short Deliveries</h3>
              <table className="report inner">
                <thead>
                  <tr>
                    <th>Order</th>
                    <th>Item</th>
                    <th>Expected</th>
                    <th>Received</th>
                    <th className="num">Days Late</th>
                    <th className="num">Qty</th>
                  </tr>
                </thead>
                <tbody>
                  {d.late.length === 0 && (
                    <tr>
                      <td colSpan={6} className="small">
                        Every order line came in full on time.
                      </td>
                    </tr>
                  )}
                  {d.late.map((x, i) => (
                    <tr key={`${x.order_id}-${x.item}-${i}`}>
                      <td>
                        <Link href={doc("purchase-orders", x.order_id)}>{x.order}</Link>
                      </td>
                      <td>{x.item}</td>
                      <td>{dmy(x.expected)}</td>
                      <td>
                        {x.receipt_id ? (
                          <>
                            <Link href={doc("goods-receipts", x.receipt_id)}>{x.receipt}</Link> {dmy(x.received_on)}
                          </>
                        ) : (
                          <span className="small">{x.closed ? "closed, nothing came" : "not received yet"}</span>
                        )}
                      </td>
                      <td className="num rate-up">{x.days}</td>
                      <td className="num">
                        {x.got === x.qty ? num(x.qty) : `${num(x.got)} of ${num(x.qty)}`} {x.unit}
                        {x.closed && <div className="small">closed short</div>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <h3 className="report-sub">Quality and Price</h3>
              <table className="report inner">
                <tbody>
                  {d.rejects.map((x) => (
                    <tr key={`r-${x.receipt_id}-${x.item}`}>
                      <td>Rejected</td>
                      <td>
                        {num(x.qty)} of {num(x.of)} {x.unit} {x.item} on <Link href={doc("goods-receipts", x.receipt_id)}>{x.receipt}</Link>
                      </td>
                    </tr>
                  ))}
                  {d.damaged > 0 && (
                    <tr>
                      <td>Cartons damaged</td>
                      <td>
                        {d.damaged} of {plural(d.receipts, "receipt", "receipts")}
                      </td>
                    </tr>
                  )}
                  {d.wrong_print > 0 && (
                    <tr>
                      <td>Batch print wrong</td>
                      <td>
                        {d.wrong_print} of {plural(d.receipts, "receipt", "receipts")}
                      </td>
                    </tr>
                  )}
                  {d.above.map((x) => (
                    <tr key={`a-${x.invoice_id}-${x.item}`}>
                      <td>Rate above order</td>
                      <td>
                        {x.item}: {x.rate} against {x.agreed} on <Link href={doc("purchase-invoices", x.invoice_id)}>{x.number}</Link>, ₹{rupees(x.value)}
                      </td>
                    </tr>
                  ))}
                  {d.missing_2b.map((x) => (
                    <tr key={`g-${x.id}`}>
                      <td>Not in GSTR-2B</td>
                      <td>
                        <Link href={doc("purchase-invoices", x.id)}>{x.number}</Link> (bill {x.bill_no}, {dmy(x.date)})
                      </td>
                    </tr>
                  ))}
                  {!d.rejects.length && !d.damaged && !d.wrong_print && !d.above.length && !d.missing_2b.length && (
                    <tr>
                      <td className="small">Nothing rejected, no rate above the order and every bill found in GSTR-2B.</td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Supplier Performance: how each supplier did on delivery, quality,
 * price and paperwork, scored out of 100 against an earlier period. */
export function SupplierPerformancePage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SupplierPerformance.from", threeMonthsBack());
  const [to, setTo] = useKept("SupplierPerformance.to", today());
  const [compare, setCompare] = useKept("SupplierPerformance.compare", "previous");
  const [supplier, setSupplier] = useKept("SupplierPerformance.supplier", "");
  const [group, setGroup] = useKept("SupplierPerformance.group", "");
  const [branch, setBranch] = useKept("SupplierPerformance.branch", "");
  const [late, setLate] = useKept("SupplierPerformance.late", "1");
  const [least, setLeast] = useKept("SupplierPerformance.least", "1");
  const [page, setPage] = useKept("SupplierPerformance.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "name",
        label: "Supplier",
        fixed: true,
        search: "supplier_text",
        cell: (r) => (
          <>
            <b>{r.name}</b>
            <div className="small">
              {plural(r.orders, "order", "orders")} · {plural(r.lines, "line", "lines")} · ₹{rupees(r.value)}
            </div>
          </>
        ),
        text: (r) => r.name,
      },
      {
        key: "on_time",
        label: "On Time",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            <span className={tone(r.on_time, 90, 75)}>{pc(r.on_time)}</span>
            {r.on_time !== null && <div className="small">{r.late_orders === 0 ? "on time" : r.avg_late !== null ? `avg ${Number(r.avg_late)} days late` : ""}</div>}
          </>
        ),
        text: (r) => pc(r.on_time),
      },
      { key: "filled", label: "Qty Filled", standard: true, num: true, cell: (r) => <span className={tone(r.filled, 98, 95)}>{pc(r.filled)}</span>, text: (r) => pc(r.filled) },
      { key: "lead", label: "Lead Time", standard: true, num: true, cell: (r) => (r.lead === null ? "" : `${Number(r.lead)} days`), text: (r) => (r.lead === null ? "" : `${Number(r.lead)} days`) },
      { key: "rejected", label: "Rejected", standard: true, num: true, cell: (r) => <span className={tone(r.rejected, 1, 3, true)}>{pc(r.rejected)}</span>, text: (r) => pc(r.rejected) },
      { key: "returned", label: "Returned", standard: true, num: true, cell: (r) => (Number(r.returned) > 0 ? <span className={tone(r.returned, 1, 3, true)}>{pc(r.returned)}</span> : ""), text: (r) => (Number(r.returned) > 0 ? pc(r.returned) : "") },
      {
        key: "complaints",
        label: "Complaints",
        standard: true,
        num: true,
        cell: (r) =>
          r.complaints > 0 ? (
            <>
              <a href={`#/companies/${companyId}/supplier-complaints?of_supplier=${r.id}&of_from=${from}&of_to=${to}`}>{r.complaints}</a>
              {r.complaint_pct !== null && <div className="small rate-up">{pc(r.complaint_pct)} of billed</div>}
            </>
          ) : (
            ""
          ),
        text: (r) => (r.complaints > 0 ? `${r.complaints}${r.complaint_pct !== null ? ` (${pc(r.complaint_pct)} of billed)` : ""}` : ""),
      },
      {
        key: "quality",
        label: "Quality",
        num: true,
        cell: (r) =>
          r.quality === null ? (
            ""
          ) : (
            <>
              {Number(r.quality)}
              {r.quality_without !== null && <span className="small"> (was {Number(r.quality_without)})</span>}
            </>
          ),
        text: (r) => (r.quality === null ? "" : `${Number(r.quality)}${r.quality_without !== null ? ` (was ${Number(r.quality_without)} before complaints)` : ""}`),
      },
      {
        key: "above",
        label: "Billed Above Order ₹",
        standard: true,
        num: true,
        cell: (r) =>
          Number(r.above) > 0 ? (
            <>
              <span className="rate-up">{rupees(r.above)}</span>
              <div className="small">{pc(r.above_pct)} of lines</div>
            </>
          ) : (
            <span className="small">none</span>
          ),
        text: (r) => (Number(r.above) > 0 ? rupees(r.above) : ""),
      },
      { key: "matched", label: "Bills Matched", standard: true, num: true, cell: (r) => <span className={tone(r.matched, 95, 85)}>{pc(r.matched)}</span>, text: (r) => pc(r.matched) },
      { key: "gst", label: "In GSTR-2B", standard: true, num: true, cell: (r) => <span className={tone(r.gst, 98, 90)}>{pc(r.gst)}</span>, text: (r) => pc(r.gst) },
      {
        key: "score",
        label: "Score",
        standard: true,
        num: true,
        cell: (r) =>
          r.score === null ? (
            ""
          ) : (
            <>
              <span className={`pill ${GRADE_PILL[r.grade] ?? ""}`}>{r.grade}</span> <b className="perf-score">{r.score}</b>
              {r.change !== null && (
                <div className="small">
                  <span className={r.change > 0 ? "rate-down" : r.change < 0 ? "rate-up" : undefined}>
                    {r.change > 0 ? "+" : ""}
                    {r.change}
                  </span>{" "}
                  vs {r.was}
                </div>
              )}
            </>
          ),
        text: (r) => (r.score === null ? "" : `${r.grade} ${r.score}${r.change !== null ? ` (${r.change > 0 ? "+" : ""}${r.change} vs ${r.was})` : ""}`),
      },
    ],
    [companyId, from, to],
  );
  const columns = useColumns<Row>("supplier-performance", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SupplierPerformance", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (supplier) q.set("supplier", supplier);
    if (group) q.set("group", group);
    if (branch) q.set("branch", branch);
    q.set("late", late.trim() === "" ? "0" : late.trim());
    q.set("least", least.trim() === "" ? "1" : least.trim());
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, supplier, group, branch, late, least, columns.sort, searches]);
  const base = `v1/companies/${companyId}/supplier-performance/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Supplier Performance";
  const scope = [data?.company_name, `Orders ${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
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
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : undefined);
  const w = s?.weights;
  return (
    <section className="page">
      <PageHeader title={title} sub={`${data?.company_name ?? ""}: how each supplier did on delivery, quality, price and paperwork, with a score out of 100 against an earlier period.`} actions={<ActionsMenu items={menu} />} />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Order Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Compare With
            <Combobox ariaLabel="Compare With" options={COMPARES} value={compare} onChange={(v) => change(setCompare)(v || "previous")} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(data?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label>
            Late After (Days)
            <input type="number" min="0" max="60" step="1" value={late} onChange={(e) => change(setLate)(e.target.value)} />
          </label>
          <label>
            At Least (Orders)
            <input type="number" min="1" max="1000" step="1" value={least} onChange={(e) => change(setLeast)(e.target.value)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Suppliers Rated</span>
            <span className="stat-value">{s.rated}</span>
            <span className="stat-note">
              {plural(s.orders, "order", "orders")} · {plural(s.lines, "line", "lines")}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">On Time</span>
            <span className="stat-value">{s.on_time === null ? "—" : pc(s.on_time)}</span>
            <span className="stat-note">of order lines{s.was_on_time !== null ? ` · was ${pc(s.was_on_time)}` : ""}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Rejected or Returned</span>
            <span className="stat-value">{s.bad === null ? "—" : pc(s.bad)}</span>
            <span className="stat-note">of qty received</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Billed Above Order ₹</span>
            <span className="stat-value bad">{rupees(s.above)}</span>
            <span className="stat-note">{plural(s.above_suppliers, "supplier", "suppliers")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Grade A · B · C</span>
            <span className="stat-value">
              {s.grades.A} · {s.grades.B} · {s.grades.C}
            </span>
            <span className="stat-note">score 85+ is A, 70+ is B</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Score Fell</span>
            <span className="stat-value">{s.fell}</span>
            <span className="stat-note">{compare === "none" ? "no comparison picked" : "suppliers down 5 or more"}</span>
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column search." : "No purchase orders for stock items in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r) => (
              <Fragment key={r.key}>
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  <td className="no-print">
                    <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the details" : "Show the details"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                      {folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {shown.map((c) => (
                    <td key={c.key} className={cell(c)}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {folds.is(r.key) && <DetailRow url={`${base}?${filters}&detail=${r.id}`} cols={cols} companyId={companyId} />}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="suppliers" onPage={setPage} />
      {s && w && (
        <div className="tds-boxes">
          <Section title="How the Score Is Made">
            <table className="report">
              <thead>
                <tr>
                  <th>Part</th>
                  <th className="num">Weight</th>
                  <th>Measured As</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>On Time</td>
                  <td className="num">{w.on_time}</td>
                  <td className="small">order lines received in full by the expected date (plus "Late After" days)</td>
                </tr>
                <tr>
                  <td>Quality</td>
                  <td className="num">{w.quality}</td>
                  <td className="small">100 less 10 for each 1% of qty rejected or returned, and 10 more for each 1% of the supplier's billed value under complaint (not counting "Explanation Accepted")</td>
                </tr>
                <tr>
                  <td>Qty Filled</td>
                  <td className="num">{w.filled}</td>
                  <td className="small">qty received against qty ordered (lines closed short count)</td>
                </tr>
                <tr>
                  <td>Price</td>
                  <td className="num">{w.price}</td>
                  <td className="small">100 less 5 for each 1% of bill lines above the order rate</td>
                </tr>
                <tr>
                  <td>Paperwork</td>
                  <td className="num">{w.paper}</td>
                  <td className="small">bills matched to receipts and found in GSTR-2B</td>
                </tr>
              </tbody>
            </table>
            <p className="small">A part with nothing to measure (no bills yet, say) is left out and the others weigh in its place. 85 and over is grade A, 70 and over B, below that C.</p>
          </Section>
          <Section title="Watch">
            <table className="report watch">
              <tbody>
                {s.watch.length === 0 && (
                  <tr>
                    <td className="small">Nothing to watch in these dates.</td>
                  </tr>
                )}
                {s.watch.map((x) => (
                  <tr key={`${x.kind}-${x.name}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[x.kind] ?? ""}`}>{x.label}</span>
                    </td>
                    <td>{x.name}</td>
                    <td className="small">{x.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">Suppliers whose score fell 5 or more, rejections or returns above 3%, and suppliers late on a third of their orders or more.</p>
          </Section>
        </div>
      )}
      <p className="small no-print">
        Orders by order date in the dates picked (submitted, not cancelled; stock items only), with their receipts and bills up to today
        {data?.earlier ? `, compared with orders from ${dmy(data.earlier[0])} to ${dmy(data.earlier[1])}` : ""}. "On Time" is the share of order lines received in full by the order's expected delivery date plus the "Late After" days; lines not yet due are left out, and the note under it is the average days late of the
        late ones. "Qty Filled" is received against ordered. "Lead Time" is the average days from order to first receipt. "Rejected" is rejected qty against received qty on the goods receipts; "Returned" is purchase returns against accepted qty. "Complaints" are the supplier complaints raised in the dates (not counting those closed as "Explanation Accepted"), with their value as a share of the supplier's bills before GST; they lower "Quality" and the score. "Billed Above Order" is the rate difference not yet recovered by a debit
        note. "Bills Matched" is the share of receipt lines with no gap (as in Order, Receipt and Bill Match); "In GSTR-2B" is the share of the supplier's bills with GST, up to the latest GSTR-2B uploaded, that were found in one. Click ▸ for a supplier's late or short deliveries and the quality and price notes.
      </p>
    </section>
  );
}
