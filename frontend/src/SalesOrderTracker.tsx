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

/** Reports › Sales › Orders and Despatch › Sales Order Tracker (Sidharth, 2026-12-16, preview
 * mockups/sales-order-tracker/1: fold-out lines sit under the main column headings). */

type Row = {
  key: string;
  id: number;
  order_id: number;
  number: string;
  date: string;
  customer: string;
  item_id: number;
  code: string;
  item: string;
  unit: string;
  ordered: string;
  picked: string;
  delivered: string;
  billed: string;
  pending: string;
  delivery: string | null;
  late: number;
  stage: string;
  stage_label: string;
  next: string;
  next_page: string;
  next_id: number | null;
  rate: string;
  value: string;
  pending_value: string;
  pick_list: number | null;
  pick_number: string;
  dn: number | null;
  dn_number: string;
  invoice: number | null;
  invoice_number: string;
  salesman: string;
  branch: string;
};
type Trail = { kind: "pick" | "note" | "invoice"; page: string; id: number; number: string; date: string | null; what: string; status: string; qty: string; unit: string };
type Summary = {
  lines: number;
  orders: number;
  pending: number;
  pending_value: string;
  late: number;
  waiting: number;
  not_billed: number;
  not_billed_value: string;
  billed: number;
  by_stage: { stage: string; label: string; lines: number }[];
  watch: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & { company_name: string; branches: Pick[]; customers: Pick[]; salesmen: Pick[]; from: string; summary: Summary; totals: { pending_value: string } };

const WHICH = [
  { value: "pending", label: "Pending only" },
  { value: "billed", label: "Billed" },
  { value: "all", label: "All" },
];
const STAGE_PILL: Record<string, string> = { waiting: "bad", to_pick: "info", picked: "warn", part: "warn", not_billed: "warn", billed: "on", closed: "" };
const WATCH_PILL: Record<string, string> = { late: "solid-bad", not_billed: "warn", waiting: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
/** 1 April of this financial year: older open orders still show when From is moved back. */
const yearStart = () => {
  const d = new Date();
  return `${d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1}-04-01`;
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const num = (q: string) => (q === "" ? "" : Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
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

/** The line's pick lists, delivery notes and invoices, as rows of the main table: each quantity stands under
 * Picked, Delivered or Billed (Sidharth, 2026-12-16). */
function TrailRows({ companyId, url, columns }: { companyId: number; url: string; columns: ReportColumn<Row>[] }) {
  const [lines, setLines] = useState<Trail[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Trail[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error || lines.length === 0)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length} className="fold-indent small">
          {error ? <ErrorNote error={error} /> : lines === null ? "Loading…" : "No pick list, delivery note or invoice yet."}
        </td>
      </tr>
    );
  const column = { pick: "picked", note: "delivered", invoice: "billed" };
  const cellOf = (key: string, x: Trail): React.ReactNode => {
    switch (key) {
      case "number":
        return (
          <>
            <Link href={`#/companies/${companyId}/${x.page}?view=${x.id}`}>{x.number}</Link>
            {x.date && <div className="small">{dmy(x.date)}</div>}
          </>
        );
      case "customer":
        return <span className="small">{x.what}</span>;
      case "stage":
        return <span className="small">{x.status}</span>;
      default:
        return key === column[x.kind] ? num(x.qty) : "";
    }
  };
  return (
    <>
      {lines.map((x, i) => (
        <tr key={`${x.kind}-${x.id}`} className={`note-fold${i === lines.length - 1 ? " last" : ""}`}>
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

/** Lines per stage, as bars. */
function StageBars({ stages }: { stages: Summary["by_stage"] }) {
  const W = 460;
  const H = 150;
  const pad = 20;
  const left = 34;
  const peak = Math.max(1, ...stages.map((s) => s.lines));
  const slot = (W - left - 10) / Math.max(stages.length, 1);
  const bw = Math.min(60, slot * 0.6);
  const y = (v: number) => pad + H - (v / peak) * H;
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Lines by stage">
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={left} x2={W} y1={y(f * peak)} y2={y(f * peak)} stroke="#e7ebef" />
          <text x={left - 6} y={y(f * peak) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
            {Math.round(f * peak)}
          </text>
        </g>
      ))}
      {stages.map((s, i) => {
        const x = left + slot * i + (slot - bw) / 2;
        return (
          <g key={s.stage}>
            <rect x={x} y={y(s.lines)} width={bw} height={Math.max(y(0) - y(s.lines), s.lines ? 1 : 0)} fill={s.stage === "billed" ? "#2e9e62" : s.stage === "waiting" ? "#d9534f" : "#e0a526"} />
            {s.lines > 0 && (
              <text x={x + bw / 2} y={y(s.lines) - 5} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
                {s.lines}
              </text>
            )}
            <text x={x + bw / 2} y={pad + H + 16} fontSize="11" textAnchor="middle" fill="#3e4c59">
              {s.label.replace("Delivered, not billed", "Not billed").replace("Waiting for stock", "Waiting stock")}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/** Reports › Sales › Sales Order Tracker: every sales order line from order to bill, with its stage and the next
 * step (the Procurement Tracker for sales). */
export function SalesOrderTrackerPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SalesOrderTracker.from", yearStart());
  const [to, setTo] = useKept("SalesOrderTracker.to", today());
  const [which, setWhich] = useKept("SalesOrderTracker.lines", "pending");
  const [customer, setCustomer] = useKept("SalesOrderTracker.customer", "");
  const [salesman, setSalesman] = useKept("SalesOrderTracker.salesman", "");
  const [branch, setBranch] = useKept("SalesOrderTracker.branch", "");
  const [late, setLate] = useKept("SalesOrderTracker.late", false);
  const [stage, setStage] = useKept("SalesOrderTracker.stage", "");
  const [page, setPage] = useKept("SalesOrderTracker.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const base = `#/companies/${companyId}`;

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "number",
        label: "Order · Date",
        fixed: true,
        search: "number",
        cell: (r) => (
          <>
            <Link href={`${base}/sales-orders?view=${r.order_id}`}>{r.number}</Link>
            <div className="small">{dmy(r.date)}</div>
          </>
        ),
        text: (r) => `${r.number} ${dmy(r.date)}`,
      },
      { key: "customer", label: "Customer", standard: true, search: "customer_text", cell: (r) => r.customer, text: (r) => r.customer },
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
      { key: "ordered", label: "Ordered", standard: true, num: true, cell: (r) => `${num(r.ordered)} ${r.unit}`, text: (r) => `${num(r.ordered)} ${r.unit}` },
      { key: "picked", label: "Picked", standard: true, num: true, cell: (r) => num(r.picked), text: (r) => num(r.picked) },
      { key: "delivered", label: "Delivered", standard: true, num: true, cell: (r) => num(r.delivered), text: (r) => num(r.delivered) },
      { key: "billed", label: "Billed", standard: true, num: true, cell: (r) => num(r.billed), text: (r) => num(r.billed) },
      { key: "pending", label: "Pending", standard: true, num: true, cell: (r) => <b>{num(r.pending)}</b>, text: (r) => num(r.pending) },
      {
        key: "delivery",
        label: "Delivery By",
        standard: true,
        nowrap: true,
        cell: (r) => (
          <>
            {dmy(r.delivery ?? "")}
            {r.late > 0 && <div className="small late">{plural(r.late, "day", "days")} late</div>}
          </>
        ),
        text: (r) => dmy(r.delivery ?? ""),
      },
      { key: "stage", label: "Stage", standard: true, search: "stage_text", cell: (r) => <span className={`pill ${STAGE_PILL[r.stage] ?? ""}`}>{r.stage_label}</span>, text: (r) => r.stage_label },
      {
        key: "next",
        label: "Next",
        standard: true,
        search: "next_text",
        sort: false,
        cell: (r) => (r.next_id ? <Link href={`${base}/${r.next_page}?view=${r.next_id}`}>{r.next}</Link> : <span className="small">{r.next}</span>),
        text: (r) => r.next,
      },
      { key: "rate", label: "Rate ₹", num: true, cell: (r) => rupees(r.rate), text: (r) => rupees(r.rate) },
      { key: "value", label: "Value ₹", num: true, cell: (r) => rupees(r.value), text: (r) => rupees(r.value) },
      { key: "pending_value", label: "Pending Value ₹", num: true, cell: (r) => rupees(r.pending_value), text: (r) => rupees(r.pending_value) },
      {
        key: "pick_number",
        label: "Pick List",
        sort: false,
        cell: (r) => (r.pick_list ? <Link href={`${base}/pick-lists?view=${r.pick_list}`}>{r.pick_number}</Link> : ""),
        text: (r) => r.pick_number,
      },
      { key: "dn_number", label: "DN No", sort: false, cell: (r) => (r.dn ? <Link href={`${base}/delivery-notes?view=${r.dn}`}>{r.dn_number}</Link> : ""), text: (r) => r.dn_number },
      {
        key: "invoice_number",
        label: "Invoice No",
        sort: false,
        cell: (r) => (r.invoice ? <Link href={`${base}/sales-invoices?view=${r.invoice}`}>{r.invoice_number}</Link> : ""),
        text: (r) => r.invoice_number,
      },
      { key: "salesman", label: "Salesman", search: "salesman_text", cell: (r) => r.salesman || "—", text: (r) => r.salesman },
      { key: "branch", label: "Branch", search: "branch_text", cell: (r) => r.branch, text: (r) => r.branch },
    ],
    [base],
  );
  const columns = useColumns<Row>("sales-order-tracker", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SalesOrderTracker", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("lines", which);
    if (customer) q.set("customer", customer);
    if (salesman) q.set("salesman", salesman);
    if (branch) q.set("branch", branch);
    if (late) q.set("late", "1");
    if (stage) q.set("stage", stage);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, which, customer, salesman, branch, late, stage, columns.sort, searches]);
  const url = `v1/companies/${companyId}/sales-order-tracker/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "Sales Order Tracker";
  const scope = [data?.company_name, `Orders ${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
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
      folds.none();
    };
  const stageOptions = (s?.by_stage ?? []).map((x) => ({ value: x.stage, label: x.label }));
  const cols = shown.length + 1;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every sales order line from order to bill: picked, delivered, billed, what is pending and the next step.`}
        actions={<ActionsMenu items={menu} />}
      />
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
            Lines
            <Combobox ariaLabel="Lines" options={WHICH} value={which} onChange={(v) => change(setWhich)(v || "pending")} />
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
          <label>
            Stage
            <Combobox ariaLabel="Stage" options={stageOptions} value={stage} empty="All stages" onChange={change(setStage)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={late} onChange={(e) => change(setLate)(e.target.checked)} /> Late Only
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Order Lines</span>
            <span className="stat-value">{s.lines.toLocaleString("en-IN")}</span>
            <span className="stat-note">in {plural(s.orders, "order", "orders")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Pending Lines</span>
            <span className="stat-value">{s.pending.toLocaleString("en-IN")}</span>
            <span className="stat-note">₹{rupees(s.pending_value)}</span>
          </div>
          <div className={`stat ${s.late ? "bad" : ""}`}>
            <span className="stat-label">Late</span>
            <span className="stat-value">{s.late}</span>
            <span className="stat-note">past Delivery By</span>
          </div>
          <div className={`stat ${s.waiting ? "warn" : ""}`}>
            <span className="stat-label">Waiting for Stock</span>
            <span className="stat-value">{s.waiting}</span>
          </div>
          <div className={`stat ${s.not_billed ? "warn" : ""}`}>
            <span className="stat-label">Delivered, Not Billed</span>
            <span className="stat-value">{s.not_billed}</span>
            <span className="stat-note">₹{rupees(s.not_billed_value)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Fully Billed</span>
            <span className="stat-value">{s.billed.toLocaleString("en-IN")}</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick" data-title="Order Lines">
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No order lines for these choices."}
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
                      aria-label={folds.is(r.key) ? "Hide the pick lists, delivery notes and invoices" : "Show the pick lists, delivery notes and invoices"}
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
                {folds.is(r.key) && <TrailRows companyId={companyId} url={`${url}?trail=${r.id}`} columns={shown} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0 ? `Total: ${plural(data.count, "line", "lines")}` : c.key === "pending_value" ? rupees(data.totals.pending_value) : ""}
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
          <Section title="By Stage">{s.lines === 0 ? <p className="small">No order lines in these dates.</p> : <StageBars stages={s.by_stage} />}</Section>
          <Section title="Watch">
            <table className="report watch">
              <tbody>
                {s.watch.length === 0 && (
                  <tr>
                    <td className="small">Nothing to watch for these orders.</td>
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
        One row per order line of submitted orders dated in the period. "Lines": Pending only (still to deliver, or delivered but not invoiced), Billed, or All; closed lines leave Pending. Picked =
        delivered plus what waits on a picked pick list; Billed = quantity on submitted invoices. Stage and Next come from the order's pick lists, delivery notes and invoices. Click the order to open
        it; ▸ shows the line's pick lists, delivery notes and invoices, each quantity under its own heading. Choose Columns adds Rate, Value, Pending Value, Pick List, DN No, Invoice No, Salesman and
        Branch.
      </p>
    </section>
  );
}
