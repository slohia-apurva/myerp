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

/** Reports › Purchase › Goods Due and Reorder (Sidharth, 2026-12-05, preview
 * mockups/goods-due-reorder/1-2). */

type Due = {
  key: string;
  line_id: number;
  order_id: number;
  number: string;
  purchaser: string;
  supplier: string;
  item_id: number;
  code: string;
  item: string;
  unit: string;
  ordered: string;
  pending: string;
  value: string;
  expected: string | null;
  late: number;
  band: string;
  band_label: string;
  stock: string;
  stock_unit: string;
  use: string | null;
  lasts: number | null;
  runout: string | null;
  status: "risk" | "late" | "ok";
  status_label: string;
  reminders: number;
  reminder_text: string;
};
type Reorder = {
  key: string;
  item_id: number;
  code: string;
  item: string;
  group: string;
  stock_unit: string;
  in_stock: string;
  reserved: string;
  incoming: string;
  safety: string;
  order_up_to: string | null;
  use: string | null;
  lasts: number | null;
  runout: string | null;
  lead: number;
  order_by: string | null;
  order_by_past: boolean;
  short: boolean;
  kind: "short" | "soon";
  suggested: string;
  unit_id: number;
  unit: string;
  supplier_id: number | null;
  supplier: string;
  supplier_missing: boolean;
  rate: string | null;
  value: string;
  first_due: string | null;
  first_late: boolean;
  draft: { id: number; number: string } | null;
};
type Row = Due | Reorder;
type Step = { step: string; kind: string; id: number | null; entry: string; date: string | null; qty: string; note: string };
type Trail = { unit: string; steps: Step[] };
type Watch = { kind: string; label: string; text: string; item_id?: number; code?: string; order_id?: number; number?: string };
type Summary = {
  value: string;
  lines: number;
  orders: number;
  suppliers: number;
  late_value: string;
  late_lines: number;
  oldest: number;
  week_value: string;
  week_lines: number;
  week_from: string;
  week_to: string;
  risk_items: number;
  short: number;
  short_value: string;
  soon: number;
  reorder: number;
  weeks: { label: string; value: string; late: boolean }[];
  by_supplier: { id: number; name: string; lines: number; late: number; value: string; on_time: string | null }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branch: number;
  branch_name: string;
  branches: Pick[];
  suppliers: Pick[];
  groups: Pick[];
  as_on: string;
  tab: string;
  summary: Summary;
  totals: { lines: number; value: string };
};

const SHOWS = [
  { value: "all", label: "All goods due" },
  { value: "overdue", label: "Overdue only" },
  { value: "risk", label: "Stock runs out first" },
  { value: "week", label: "Overdue and this week" },
];
const USES = [
  { value: "30", label: "30 days" },
  { value: "60", label: "60 days" },
  { value: "90", label: "90 days" },
  { value: "180", label: "180 days" },
];
const STATUS_PILL: Record<string, string> = { risk: "solid-bad", late: "warn", ok: "on" };
const WATCH_PILL: Record<string, string> = { risk: "solid-bad", quiet: "warn", often: "info", nosupplier: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const blank = (v: string | null | undefined) => (v === null || v === undefined || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const num = (v: string | null) => (v === null || v === "" ? "" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const short = (d: string | null) => (d ? dmy(d).slice(0, 5) : "");
const days = (n: number) => `${n} day${n === 1 ? "" : "s"}`;
const lakh = (v: string) => (Number(v) === 0 ? "0" : `${(Number(v) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 2 })} L`);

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

/** The trail of one order line: ordered, received, reminders and the stock. */
function TrailRow({ url, cols, companyId }: { url: string; cols: number; companyId: number }) {
  const [trail, setTrail] = useState<Trail | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Trail>(url).then(setTrail, setError);
  }, [url]);
  return (
    <tr className="fold-out">
      <td />
      <td colSpan={cols - 1}>
        <ErrorNote error={error} />
        {trail === null ? (
          <span className="small">Loading…</span>
        ) : (
          <table className="report inner">
            <thead>
              <tr>
                <th>Step</th>
                <th>Entry</th>
                <th>Date</th>
                <th className="num">Qty {trail.unit}</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {trail.steps.map((s, i) => (
                <tr key={`${s.step}-${i}`}>
                  <td>{s.step}</td>
                  <td>{s.kind && s.id ? <Link href={`#/companies/${companyId}/${s.kind}?view=${s.id}`}>{s.entry}</Link> : s.entry}</td>
                  <td>{dmy(s.date)}</td>
                  <td className="num">{/^[\d.]+$/.test(s.qty) ? num(s.qty) : s.qty}</td>
                  <td className="small">{s.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Goods Due and Reorder: goods still to come by expected date, whether
 * stock lasts until they arrive, and what to order now. */
export function GoodsDueReorderPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("GoodsDue.asOn", iso(new Date()));
  const [tab, setTab] = useKept("GoodsDue.tab", "due");
  const [branch, setBranch] = useKept("GoodsDue.branch", "");
  const [supplier, setSupplier] = useKept("GoodsDue.supplier", "");
  const [group, setGroup] = useKept("GoodsDue.group", "");
  const [use, setUse] = useKept("GoodsDue.use", "90");
  const [show, setShow] = useKept("GoodsDue.show", "all");
  const [page, setPage] = useKept("GoodsDue.page", 1);
  const folds = useOpenRows();
  const [ticked, setTicked] = useState<Record<number, boolean>>({});
  const [made, setMade] = useState<{ id: number; supplier_name: string; lines: number }[]>([]);
  const [busy, setBusy] = useState(false);
  const [stamp, setStamp] = useState(0);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const due = tab === "due";
  const fits = !!data && data.tab === tab;
  const rows = fits ? data.results : [];

  const doc = useCallback((k: string, id: number) => `#/companies/${companyId}/${k}?view=${id}`, [companyId]);
  const remind = useCallback((orderId: number) => `#/companies/${companyId}/purchase-orders?view=${orderId}&mail=1`, [companyId]);

  const dueColumns: ReportColumn<Row>[] = useMemo(() => {
    const D = (r: Row) => r as Due;
    return [
      {
        key: "expected",
        label: "Expected",
        fixed: true,
        nowrap: true,
        cell: (r) => (
          <>
            {dmy(D(r).expected)}
            {D(r).late > 0 && <div className="small rate-up">{days(D(r).late)} late</div>}
          </>
        ),
        text: (r) => `${dmy(D(r).expected)}${D(r).late ? ` (${days(D(r).late)} late)` : ""}`,
      },
      {
        key: "order",
        label: "PO · Purchaser",
        standard: true,
        search: "order_text",
        cell: (r) => (
          <>
            <Link href={doc("purchase-orders", D(r).order_id)}>{D(r).number}</Link>
            {D(r).purchaser && <div className="small">{D(r).purchaser}</div>}
          </>
        ),
        text: (r) => [D(r).number, D(r).purchaser].filter(Boolean).join(" · "),
      },
      { key: "supplier", label: "Supplier", standard: true, search: "supplier_text", cell: (r) => D(r).supplier, text: (r) => D(r).supplier },
      {
        key: "item",
        label: "Item",
        standard: true,
        search: "item_text",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${D(r).item_id}`}>{D(r).code}</Link> {D(r).item}
          </>
        ),
        text: (r) => `${D(r).code} ${D(r).item}`.trim(),
      },
      {
        key: "pending",
        label: "Still to Come",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            {num(D(r).pending)} {D(r).unit}
            {D(r).pending !== D(r).ordered && <div className="small">of {num(D(r).ordered)} ordered</div>}
          </>
        ),
        text: (r) => `${num(D(r).pending)} ${D(r).unit}`,
      },
      { key: "value", label: "Value ₹", standard: true, num: true, cell: (r) => rupees(D(r).value), text: (r) => rupees(D(r).value) },
      { key: "stock", label: "In Stock", standard: true, num: true, sort: false, cell: (r) => `${num(D(r).stock)} ${D(r).stock_unit}`, text: (r) => `${num(D(r).stock)} ${D(r).stock_unit}` },
      {
        key: "lasts",
        label: "Stock Lasts",
        standard: true,
        num: true,
        cell: (r) =>
          D(r).lasts === null ? (
            <span className="small">not used lately</span>
          ) : (
            <>
              {days(D(r).lasts as number)}
              {D(r).runout && <div className="small">runs out {short(D(r).runout)}</div>}
            </>
          ),
        text: (r) => (D(r).lasts === null ? "not used lately" : `${days(D(r).lasts as number)}${D(r).runout ? ` (runs out ${dmy(D(r).runout)})` : ""}`),
      },
      {
        key: "status",
        label: "Status",
        standard: true,
        search: "status_text",
        cell: (r) => (
          <>
            <span className={`pill ${STATUS_PILL[D(r).status] ?? ""}`}>{D(r).status_label}</span>
            {D(r).reminder_text && <div className="small">{D(r).reminder_text}</div>}
            {D(r).late > 0 && (
              <div className="no-print">
                <button type="button" className="link" onClick={() => openTab(remind(D(r).order_id))}>
                  Email Supplier
                </button>
              </div>
            )}
          </>
        ),
        text: (r) => [D(r).status_label, D(r).reminder_text].filter(Boolean).join(" · "),
      },
    ];
  }, [doc, remind]);
  const reorderColumns: ReportColumn<Row>[] = useMemo(() => {
    const R = (r: Row) => r as Reorder;
    return [
      {
        key: "item",
        label: "Item · Group",
        fixed: true,
        search: "item_text",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${R(r).item_id}`}>{R(r).code}</Link> {R(r).item}
            <div className="small">{R(r).group}</div>
          </>
        ),
        text: (r) => `${R(r).code} ${R(r).item} · ${R(r).group}`,
      },
      { key: "stock", label: "In Stock", standard: true, num: true, sort: false, cell: (r) => `${num(R(r).in_stock)} ${R(r).stock_unit}`, text: (r) => `${num(R(r).in_stock)} ${R(r).stock_unit}` },
      { key: "reserved", label: "Reserved", standard: true, num: true, sort: false, cell: (r) => (Number(R(r).reserved) ? num(R(r).reserved) : ""), text: (r) => (Number(R(r).reserved) ? num(R(r).reserved) : "") },
      {
        key: "incoming",
        label: "Due In",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            {Number(R(r).incoming) ? num(R(r).incoming) : ""}
            {R(r).first_due && <div className={`small ${R(r).first_late ? "rate-up" : ""}`}>{short(R(r).first_due)}{R(r).first_late ? " late" : ""}</div>}
          </>
        ),
        text: (r) => (Number(R(r).incoming) ? num(R(r).incoming) : ""),
      },
      {
        key: "safety",
        label: "Safety Stock",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            {num(R(r).safety)}
            {R(r).order_up_to && <div className="small">up to {num(R(r).order_up_to)}</div>}
          </>
        ),
        text: (r) => `${num(R(r).safety)}${R(r).order_up_to ? ` (up to ${num(R(r).order_up_to)})` : ""}`,
      },
      { key: "use", label: "Daily Use", standard: true, num: true, sort: false, cell: (r) => num(R(r).use), text: (r) => num(R(r).use) },
      {
        key: "lasts",
        label: "Lasts",
        standard: true,
        num: true,
        cell: (r) =>
          R(r).lasts === null ? (
            ""
          ) : (
            <>
              {days(R(r).lasts as number)}
              {R(r).runout && <div className="small">runs out {short(R(r).runout)}</div>}
            </>
          ),
        text: (r) => (R(r).lasts === null ? "" : days(R(r).lasts as number)),
      },
      {
        key: "order_by",
        label: "Order By",
        standard: true,
        cell: (r) =>
          R(r).order_by ? (
            <>
              <span className={R(r).order_by_past ? "rate-up" : undefined}>{short(R(r).order_by)}</span>
              <div className={`small ${R(r).order_by_past ? "rate-up" : ""}`}>{R(r).order_by_past ? "already past" : `lead ${days(R(r).lead)}`}</div>
            </>
          ) : (
            ""
          ),
        text: (r) => (R(r).order_by ? `${dmy(R(r).order_by)}${R(r).order_by_past ? " (already past)" : ""}` : ""),
      },
      {
        key: "suggested",
        label: "Suggested",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            <strong>
              {num(R(r).suggested)} {R(r).unit}
            </strong>
            <div className="small">{R(r).short ? "short now" : "order soon"}</div>
          </>
        ),
        text: (r) => `${num(R(r).suggested)} ${R(r).unit}`,
      },
      {
        key: "supplier",
        label: "Preferred Supplier · Rate",
        standard: true,
        search: "supplier_text",
        cell: (r) => (
          <>
            {R(r).supplier ? R(r).supplier : <span className="rate-short">no preferred supplier</span>}
            {R(r).supplier_missing && <div className="small rate-short">no ledger in this company</div>}
            {R(r).rate && (
              <div className="small">
                ₹{R(r).rate} / {R(r).unit}
              </div>
            )}
            {R(r).draft && (
              <div className="no-print">
                <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/purchase-orders?form=${R(r).draft?.id}`)}>
                  Open Saved Draft
                </button>{" "}
                <span className="small">{R(r).draft?.number}</span>
              </div>
            )}
          </>
        ),
        text: (r) => [R(r).supplier || "no preferred supplier", R(r).rate && `₹${R(r).rate} / ${R(r).unit}`].filter(Boolean).join(" · "),
      },
      { key: "value", label: "Value ₹", standard: true, num: true, cell: (r) => blank(R(r).value), text: (r) => blank(R(r).value) },
    ];
  }, [companyId]);
  const dueCols = useColumns<Row>("goods-due", dueColumns);
  const reorderCols = useColumns<Row>("goods-due-reorder", reorderColumns);
  const columns = due ? dueCols : reorderCols;
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("GoodsDue", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (asOn) q.set("as_on", asOn);
    q.set("tab", tab);
    q.set("use", use);
    q.set("show", show);
    if (branch) q.set("branch", branch);
    if (supplier) q.set("supplier", supplier);
    if (group) q.set("group", group);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [asOn, tab, use, show, branch, supplier, group, columns.sort, searches]);
  const base = `v1/companies/${companyId}/goods-due-reorder/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page, stamp]);

  const title = due ? "Goods Due" : "Reorder Suggestions";
  const scope = [data?.company_name, data?.branch_name, `as on ${dmy(asOn)}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const out = d.results.map((r) => shown.map((c) => c.text(r)));
    out.push(shown.map((c, i) => (i === 0 ? "Total" : c.key === "value" ? rupees(d.totals.value) : "")));
    return [{ title, columns: shown.map((c) => c.label), rows: out, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown, title]);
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
      setTicked({});
    };

  const picked = rows.filter((r) => !due && ticked[(r as Reorder).item_id]) as Reorder[];
  const pickedValue = picked.reduce((t, r) => t + Number(r.value), 0);
  const tickable = (r: Reorder) => !!r.supplier_id && Number(r.suggested) > 0 && !r.draft;
  const makeOrders = async () => {
    if (!data || picked.length === 0) return;
    setBusy(true);
    setError("");
    try {
      const out = await api<{ id: number; supplier_name: string; lines: number }[]>(`v1/companies/${companyId}/stock-check/orders/`, {
        branch: data.branch,
        lines: picked.map((r) => ({ item: r.item_id, unit: r.unit_id, qty: r.suggested, supplier: r.supplier_id })),
      });
      setMade(out);
      setTicked({});
      setStamp((n) => n + 1);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const cols = shown.length + 1; // the fold arrow, or the tick box
  const banded = due && !columns.sort;
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  const bandCount = (band: string) => rows.filter((r) => (r as Due).band === band).length;
  const peak = Math.max(1, ...(s?.weeks ?? []).map((w) => Number(w.value)));
  return (
    <section className="page">
      <PageHeader title="Goods Due and Reorder" sub={`${data?.company_name ?? ""}: goods still to come on purchase orders by expected date, whether stock lasts until they arrive, and what to order now.`} actions={<ActionsMenu items={menu} />} />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => change(setAsOn)(e.target.value)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch || String(data?.branch ?? "")} onChange={(v) => change(setBranch)(v)} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(data?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All item groups" onChange={change(setGroup)} />
          </label>
          <label>
            Daily Use From Last
            <Combobox ariaLabel="Daily Use From Last" options={USES} value={use} onChange={(v) => change(setUse)(v || "90")} />
          </label>
          {due && (
            <label>
              Show Only
              <Combobox ariaLabel="Show Only" options={SHOWS} value={show} onChange={(v) => change(setShow)(v || "all")} />
            </label>
          )}
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Goods Due ₹</span>
            <span className="stat-value">{rupees(s.value)}</span>
            <span className="stat-note">
              {plural(s.lines, "line", "lines")} · {plural(s.orders, "order", "orders")} · {plural(s.suppliers, "supplier", "suppliers")}
            </span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Overdue ₹</span>
            <span className="stat-value bad">{rupees(s.late_value)}</span>
            <span className="stat-note">{s.late_lines ? `${plural(s.late_lines, "line", "lines")} · oldest ${days(s.oldest)} late` : "nothing late"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Due This Week ₹</span>
            <span className="stat-value">{rupees(s.week_value)}</span>
            <span className="stat-note">
              {plural(s.week_lines, "line", "lines")} · {short(s.week_from)} to {short(s.week_to)}
            </span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Stock Runs Out First</span>
            <span className="stat-value bad">{s.risk_items}</span>
            <span className="stat-note">items run out before the goods come</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Reorder Now</span>
            <span className="stat-value rate-short">{s.short}</span>
            <span className="stat-note">items short{Number(s.short_value) ? ` · ₹${rupees(s.short_value)} suggested` : ""}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Order By in 14 Days</span>
            <span className="stat-value">{s.soon}</span>
            <span className="stat-note">items near their order-by date</span>
          </div>
        </div>
      )}
      <div className="form-tabs" role="tablist">
        {(
          [
            ["due", `Goods Due (${s?.lines ?? 0})`],
            ["reorder", `Reorder (${s?.reorder ?? 0})`],
          ] as const
        ).map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "active" : undefined} onClick={() => change(setTab)(k)}>
            {label}
          </button>
        ))}
      </div>
      {!due && (
        <div className="bulk-bar no-print">
          <strong>
            {picked.length ? `${plural(picked.length, "line", "lines")} ticked · ${plural(new Set(picked.map((r) => r.supplier_id)).size, "supplier", "suppliers")}${pickedValue ? ` · ₹${rupees(String(pickedValue))}` : ""}` : "Tick the lines to order"}
          </strong>
          <span style={{ flex: 1 }} />
          <button type="button" className="secondary" onClick={() => setTicked(Object.fromEntries(rows.filter((r) => (r as Reorder).short && tickable(r as Reorder)).map((r) => [(r as Reorder).item_id, true])))}>
            Tick All Short
          </button>
          <button type="button" disabled={busy || picked.length === 0} onClick={makeOrders}>
            {busy ? "Making…" : "Make Draft Orders"}
          </button>
        </div>
      )}
      {!due && made.length > 0 && (
        <p className="ok-note no-print">
          Made {plural(made.length, "draft purchase order", "draft purchase orders")}:{" "}
          {made.map((m, i) => (
            <Fragment key={m.id}>
              {i > 0 && ", "}
              <Link href={`#/companies/${companyId}/purchase-orders?form=${m.id}`}>{m.supplier_name}</Link> ({plural(m.lines, "line", "lines")})
            </Fragment>
          ))}
          . Check and submit each one.
        </p>
      )}
      <div className="report-scroll">
        <table className="report pick item-analysis" data-title={title}>
          <thead>
            <ColumnSearch key={`${tab}-${shown.map((c) => c.key).join(",")}`} onSearch={onSearchShown} />
            <tr>
              <th className="no-print fold-all-cell" data-no-search="">
                {due && <FoldAll onExpand={() => folds.all(rows.map((r) => r.key))} onCollapse={folds.none} />}
                {!due && (
                  <input
                    type="checkbox"
                    aria-label="Tick all"
                    checked={rows.length > 0 && rows.every((r) => !tickable(r as Reorder) || ticked[(r as Reorder).item_id])}
                    onChange={(e) => setTicked(e.target.checked ? Object.fromEntries(rows.filter((r) => tickable(r as Reorder)).map((r) => [(r as Reorder).item_id, true])) : {})}
                  />
                )}
              </th>
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                  {columns.heading(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {fits && rows.length === 0 && (
              <tr>
                <td colSpan={cols} className="small">
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : due ? "No goods are due on purchase orders of this branch." : "Nothing to reorder: every planned item lasts beyond its order-by date."}
                </td>
              </tr>
            )}
            {rows.map((r, i) => {
              const d = r as Due;
              const band = banded && (i === 0 || (rows[i - 1] as Due).band !== d.band);
              return (
                <Fragment key={r.key}>
                  {band && (
                    <tr className={`report-band ${d.band === "overdue" ? "late" : ""}`}>
                      <td colSpan={cols}>
                        {d.band_label} ({plural(bandCount(d.band), "line", "lines")})
                      </td>
                    </tr>
                  )}
                  <tr className={folds.is(r.key) ? "open" : undefined}>
                    <td className="no-print">
                      {due ? (
                        <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the trail" : "Show the trail"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                          {folds.is(r.key) ? "▾" : "▸"}
                        </button>
                      ) : (
                        <input
                          type="checkbox"
                          aria-label={`Tick ${(r as Reorder).item}`}
                          disabled={!tickable(r as Reorder)}
                          checked={!!ticked[(r as Reorder).item_id]}
                          onChange={(e) => setTicked({ ...ticked, [(r as Reorder).item_id]: e.target.checked })}
                        />
                      )}
                    </td>
                    {shown.map((c) => (
                      <td key={c.key} className={cell(c)}>
                        {c.cell(r)}
                      </td>
                    ))}
                  </tr>
                  {due && folds.is(r.key) && <TrailRow url={`${base}?trail=${d.line_id}&use=${use}&as_on=${asOn}`} cols={cols} companyId={companyId} />}
                </Fragment>
              );
            })}
            {fits && rows.length > 0 && data && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : i === 0 ? "nowrap" : undefined}>
                    {i === 0 ? `Total: ${plural(data.totals.lines, due ? "line" : "item", due ? "lines" : "items")}` : c.key === "value" ? rupees(data.totals.value) : ""}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun={due ? "lines" : "items"} onPage={setPage} />
      {s && (
        <div className="tds-boxes three">
          <Section title="Due by Week ₹">
            <div className="week-bars">
              {s.weeks.map((w) => (
                <div key={w.label}>
                  <i className={w.late ? "late" : undefined} style={{ height: `${Math.max(2, (Number(w.value) / peak) * 110)}px` }} />
                  {w.label}
                  <br />
                  {lakh(w.value)}
                </div>
              ))}
            </div>
          </Section>
          <Section title="By Supplier">
            <table className="report">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th className="num">Lines</th>
                  <th className="num">Late</th>
                  <th className="num">Value ₹</th>
                  <th className="num">On Time</th>
                </tr>
              </thead>
              <tbody>
                {s.by_supplier.length === 0 && (
                  <tr>
                    <td colSpan={5} className="small">
                      Nothing due.
                    </td>
                  </tr>
                )}
                {s.by_supplier.map((x) => (
                  <tr key={x.id}>
                    <td>{x.name}</td>
                    <td className="num">{x.lines}</td>
                    <td className="num rate-up">{x.late || ""}</td>
                    <td className="num">{rupees(x.value)}</td>
                    <td className={`num ${x.on_time !== null && Number(x.on_time) < 70 ? "rate-up" : ""}`}>{x.on_time === null ? "" : `${x.on_time}%`}</td>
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
                    <td className="small">Nothing to watch.</td>
                  </tr>
                )}
                {s.watch.map((w, i) => (
                  <tr key={`${w.kind}-${i}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td className="small">
                      {w.code && w.item_id && <Link href={`#/items?view=${w.item_id}`}>{w.code}</Link>} {w.number && w.order_id && <Link href={doc("purchase-orders", w.order_id)}>{w.number}</Link>} {w.text}
                      {w.kind === "quiet" && w.order_id && (
                        <div className="no-print">
                          <button type="button" className="link" onClick={() => openTab(remind(w.order_id as number))}>
                            Email Supplier
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        "Goods Due" lists every submitted purchase order line of the branch with goods still to come (closed lines left out), by its expected delivery date: overdue, this week, next week and later. "Stock Lasts" is the branch's stock less what is reserved, divided by the average daily use over the days picked (goods sold, used, issued to production or
        sent to other branches; goods sent back to suppliers are not use). "Runs out first" means the stock runs out before the expected date, or, for a late order, lasts less than a week. "Email Supplier" opens the order's pending-supply reminder. Click ▸ for the order's receipts, reminders and stock. "Reorder" lists the items set to
        "Purchase" in Stock Planning that are short even after the goods due (as on Stock Check), and those whose order-by date (the day stock runs out less the lead time) falls within 14 days. Tick lines and "Make Draft Orders" makes one draft purchase order per supplier; check and submit each one.
      </p>
    </section>
  );
}
