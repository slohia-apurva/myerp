import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { excelItem } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";
import { YearsView, yearSheets, type Years } from "./PurchaseMisYears";

/** Reports › Purchase › MIS › Purchase MIS (Sidharth, 2026-12-06, preview
 * mockups/purchase-mis/1): purchases, suppliers, items, GST input and payables at a glance. */

type Month = { month: string; label: string; short: string; value: string; was: string | null; change: string | null; notes: string; gst: string; gst_in: string; gst_out: string; gst_awaited: string; bills: number; part: boolean };
export type Named = { name: string; value: string; share: string };
type Watch = { kind: string; label: string; report: string; text: string };
type Summary = {
  start: string;
  end: string;
  compare: string;
  span_label: string;
  companies: string[];
  net: string;
  was: string | null;
  change: string | null;
  notes: string;
  bills: number;
  suppliers: number;
  items: number;
  gst: string;
  gst_in_pct: string | null;
  gst_missing: string;
  gst_awaited: string;
  owed: string;
  overdue: string;
  msme: string;
  msme_bills: number;
  orders_value: string;
  orders: number;
  orders_late: number;
  above: string;
  above_lines: number;
  left: string;
  months: Month[];
  by_group: Named[];
  top_suppliers: Named[];
  top_items: Named[];
  ages: { label: string; value: string }[];
  grades: { grade: string; label: string; count: number }[];
  watch: Watch[];
};
type Mis = { company_name: string; branches: { id: number; name: string }[]; summary: Summary | null; years: Years | null };

export const GREEN = "#2e9e62";
export const BLUE = "#2b6cb0";
export const AMBER = "#c98a00";
export const RED = "#b42318";
export const GREY = "#9aa5b1";
export const SLICES = [GREEN, BLUE, AMBER, "#7b4fa0", "#d9822b", GREY];
const AGE_COLOURS = [GREEN, AMBER, AMBER, RED, RED];
const GRADE_COLOURS: Record<string, string> = { A: GREEN, B: AMBER, C: RED };
const WATCH_PILL: Record<string, string> = { msme: "solid-bad", rate: "warn", gstr2b: "solid-bad", late: "info", grade: "probable", unbilled: "warn", recover: "warn" };
const COMPARES = [
  { value: "last_year", label: "Same period last year" },
  { value: "previous", label: "The period before" },
  { value: "years_2", label: "Last 2 years" },
  { value: "years_3", label: "Last 3 years" },
  { value: "years_4", label: "Last 4 years" },
  { value: "years_5", label: "Last 5 years" },
  { value: "none", label: "Nothing" },
];
const REPORT_NAMES: Record<string, string> = {
  "payment-due-cash-outflow": "Payment Due and Cash Outflow",
  "purchase-price-history": "Purchase Price History",
  "gstr-2b": "GSTR-2B Reconciliation",
  "goods-due-reorder": "Goods Due and Reorder",
  "supplier-performance": "Supplier Performance",
  "order-receipt-bill-match": "Order, Receipt and Bill Match",
  "rate-variance": "Rate Variance",
};

const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const lakh = (v: string | number) => (Number(v) / 100000).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
/** A chart's scale line: one decimal, or two where the scale is small. */
const tick = (v: number, top: number) => (v / 100000).toLocaleString("en-IN", { minimumFractionDigits: top < 200000 ? 2 : 1, maximumFractionDigits: top < 200000 ? 2 : 1 });
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
export const shortMoney = (v: string | number) => {
  const n = Number(v);
  return Math.abs(n) >= 10000000 ? `${(n / 10000000).toLocaleString("en-IN", { maximumFractionDigits: 2 })} Cr` : `${lakh(n)} L`;
};
const niceTop = (peak: number) => {
  const step = Math.pow(10, Math.floor(Math.log10(Math.max(peak, 1))));
  return Math.ceil(peak / step / 2) * step * 2 || 1;
};

/** The period picks: each gives From and To; "Custom" keeps what is typed. */
export function periods(today: Date) {
  const y = today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1;
  const q = Math.floor(((today.getMonth() + 9) % 12) / 3); // 0 = April to June
  const qStart = new Date(y, 3 + q * 3, 1);
  const monthStart = new Date(today.getFullYear(), today.getMonth(), 1);
  const lastMonthEnd = new Date(today.getFullYear(), today.getMonth(), 0);
  return [
    { value: "fy", label: "This Financial Year", from: iso(new Date(y, 3, 1)), to: iso(today) },
    { value: "quarter", label: "This Quarter", from: iso(qStart), to: iso(today) },
    { value: "month", label: "This Month", from: iso(monthStart), to: iso(today) },
    { value: "last_month", label: "Last Month", from: iso(new Date(lastMonthEnd.getFullYear(), lastMonthEnd.getMonth(), 1)), to: iso(lastMonthEnd) },
    { value: "last_fy", label: "Last Financial Year", from: iso(new Date(y - 1, 3, 1)), to: iso(new Date(y, 2, 31)) },
    { value: "custom", label: "Custom", from: "", to: "" },
  ];
}

/** A box with its heading and the link to the report behind it. */
export function Box({ title, report, link, companyId, children }: { title: string; report?: string; link?: string; companyId: number; children: React.ReactNode }) {
  return (
    <div className="panel-card mis-box">
      <div className="mis-head">
        <h4>{title}</h4>
        {report && (
          <a
            className="no-print"
            href={`#/companies/${companyId}/${report}`}
            onClick={(e) => {
              e.preventDefault();
              openTab(`#/companies/${companyId}/${report}`);
            }}
          >
            {link} ›
          </a>
        )}
      </div>
      {children}
    </div>
  );
}

/** Purchases by month as a line, the comparison as a dotted grey line. */
export type LineSummary = { months: Pick<Month, "month" | "value" | "was" | "short" | "part">[]; compare: string; start: string; end: string; span_label: string };
export function MonthLine({ s, label = "Purchases by month" }: { s: LineSummary; label?: string }) {
  const rows = s.months;
  const W = 900;
  const H = 230;
  const pad = 24;
  const peak = Math.max(1, ...rows.flatMap((m) => [Number(m.value), Number(m.was ?? 0)]));
  const top = niceTop(peak);
  // Room for the widest axis figure, however large.
  const left = Math.max(46, `${tick(top, top)} L`.length * 6.5 + 10);
  const slot = (W - left - 40) / Math.max(rows.length - 1, 1);
  const x = (i: number) => (rows.length === 1 ? left + (W - left) / 2 : left + 10 + slot * i);
  const y = (v: number) => pad + H - (v / top) * H;
  const line = (vals: (number | null)[]) =>
    vals
      .map((v, i) => (v === null ? null : `${x(i)},${y(v)}`))
      .filter(Boolean)
      .join(" ");
  const has = s.compare !== "none";
  return (
    <div className="outflow-chart">
      <div className="chart-legend">
        <span>
          <i style={{ background: GREEN }} />
          {dmy(s.start)} to {dmy(s.end)}
        </span>
        {has && (
          <span>
            <i style={{ background: GREY }} />
            {s.span_label} (dotted)
          </span>
        )}
      </div>
      <svg viewBox={`0 0 ${W} ${H + pad + 30}`} role="img" aria-label={label}>
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={W - 6} y1={y(f * top)} y2={y(f * top)} stroke="#e7ebef" />
            <text x={left - 8} y={y(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
              {tick(f * top, top)} L
            </text>
          </g>
        ))}
        {has && <polyline points={line(rows.map((m) => (m.was === null ? null : Number(m.was))))} fill="none" stroke={GREY} strokeWidth="2" strokeDasharray="6 5" />}
        <polyline points={line(rows.map((m) => Number(m.value)))} fill="none" stroke={GREEN} strokeWidth="2.6" />
        {rows.map((m, i) => (
          <g key={m.month}>
            <circle cx={x(i)} cy={y(Number(m.value))} r="4.5" fill={m.part ? "#fff" : GREEN} stroke={GREEN} strokeWidth="2" />
            <text x={x(i)} y={y(Number(m.value)) - 9} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
              {Number(m.value) ? lakh(m.value) : ""}
            </text>
            <text x={x(i)} y={pad + H + 18} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
              {m.short}
            </text>
          </g>
        ))}
      </svg>
      <p className="small">₹ in lakh. A hollow dot is a month not yet over.</p>
    </div>
  );
}

/** A donut with its legend beside it. */
export function Donut({ slices, middle, note, empty }: { slices: { label: string; value: number; colour: string; right: string }[]; middle: string; note: string; empty: string }) {
  const total = slices.reduce((t, x) => t + x.value, 0);
  if (!total) return <p className="small">{empty}</p>;
  const r = 52;
  const c = 2 * Math.PI * r;
  let at = 0;
  return (
    <div className="mis-donut">
      <svg viewBox="0 0 140 140" role="img" aria-label={note}>
        <g transform="rotate(-90 70 70)">
          {slices.map((x) => {
            const len = (x.value / total) * c;
            const el = <circle key={x.label} cx="70" cy="70" r={r} fill="none" stroke={x.colour} strokeWidth="22" strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-at} />;
            at += len;
            return el;
          })}
        </g>
        <text x="70" y="70" fontSize="15" fontWeight="700" textAnchor="middle" fill="#1f2a24">
          {middle}
        </text>
        <text x="70" y="86" fontSize="9" textAnchor="middle" fill="#8a96a3">
          {note}
        </text>
      </svg>
      <table className="report mis-legend">
        <tbody>
          {slices.map((x) => (
            <tr key={x.label}>
              <td>
                <i style={{ background: x.colour }} />
                {x.label}
              </td>
              <td className="num">{x.right}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Ranked names with a bar each (top suppliers, top items). */
export function Ranked({ rows, colour, empty }: { rows: Named[]; colour: string; empty: string }) {
  if (!rows.length) return <p className="small">{empty}</p>;
  const peak = Math.max(...rows.map((r) => Number(r.value)), 1);
  return (
    <table className="report mis-ranked">
      <tbody>
        {rows.map((r) => (
          <tr key={r.name}>
            <td className="mis-name">{r.name}</td>
            <td className="mis-bar">
              <span style={{ width: `${(Number(r.value) / peak) * 70}%`, background: colour }} />
              <b>{lakh(r.value)} L</b> <span className="small">{r.share}%</span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

/** Upright bars: each bar one or more stacked pieces. */
export function Bars({ bars, legend, label }: { bars: { label: string; pieces: { v: number; c: string }[] }[]; legend?: { label: string; colour: string }[]; label: string }) {
  const W = 520;
  const H = 170;
  const pad = 20;
  const peak = Math.max(1, ...bars.map((b) => b.pieces.reduce((t, p) => t + p.v, 0)));
  const top = niceTop(peak);
  // Room for the widest axis figure, however large.
  const left = Math.max(44, `${tick(top, top)} L`.length * 6.5 + 10);
  const slot = (W - left - 6) / Math.max(bars.length, 1);
  const bw = Math.min(54, slot * 0.66);
  const y = (v: number) => pad + H - (v / top) * H;
  return (
    <div className="outflow-chart">
      {legend && (
        <div className="chart-legend">
          {legend.map((l) => (
            <span key={l.label}>
              <i style={{ background: l.colour }} />
              {l.label}
            </span>
          ))}
        </div>
      )}
      <svg viewBox={`0 0 ${W} ${H + pad + 26}`} role="img" aria-label={label}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={W - 4} y1={y(f * top)} y2={y(f * top)} stroke="#e7ebef" />
            <text x={left - 6} y={y(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
              {tick(f * top, top)} L
            </text>
          </g>
        ))}
        {bars.map((b, i) => {
          const x = left + slot * i + (slot - bw) / 2;
          let base = 0;
          const total = b.pieces.reduce((t, p) => t + p.v, 0);
          return (
            <g key={b.label}>
              {b.pieces.map((p, j) => {
                if (!p.v) return null;
                const y0 = y(base + p.v);
                const h = y(base) - y0;
                base += p.v;
                return <rect key={j} x={x} y={y0} width={bw} height={Math.max(h, 1)} fill={p.c} />;
              })}
              {total > 0 && (
                <text x={x + bw / 2} y={y(total) - 5} fontSize="11" textAnchor="middle" fill="#3e4c59">
                  {tick(total, top)}
                </text>
              )}
              <text x={x + bw / 2} y={pad + H + 16} fontSize="11" textAnchor="middle" fill="#3e4c59">
                {b.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

export function Change({ value, upIsGood = false }: { value: string | null; upIsGood?: boolean }) {
  if (!value) return null;
  const up = !value.startsWith("-");
  return <span className={up === upIsGood ? "rate-down" : "rate-up"}>{up ? `▲ ${value}%` : `▼ ${value.slice(1)}%`}</span>;
}

/** Reports › Purchase › MIS › Purchase MIS. */
export function PurchaseMisPage({ companyId }: { companyId: number }) {
  const picks = useMemo(() => periods(new Date()), []);
  const [period, setPeriod] = useKept("PurchaseMis.period", "fy");
  const [from, setFrom] = useKept("PurchaseMis.from", picks[0].from);
  const [to, setTo] = useKept("PurchaseMis.to", picks[0].to);
  const [compare, setCompare] = useKept("PurchaseMis.compare", "last_year");
  const [branch, setBranch] = useKept("PurchaseMis.branch", "");
  const [group, setGroup] = useKept("PurchaseMis.group", false);
  const [data, setData] = useState<Mis | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary ?? null;
  const y = data?.years ?? null;

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (group) q.set("group_companies", "1");
    else if (branch) q.set("branch", branch);
    return q.toString();
  }, [from, to, compare, branch, group]);
  const base = `v1/companies/${companyId}/purchase-mis/`;
  useEffect(() => {
    setError("");
    api<Mis>(`${base}?${filters}`).then(setData, setError);
  }, [base, filters]);

  const who = group ? "All group companies" : (data?.company_name ?? "");
  const shown = s ?? y;
  const scope = [who, shown ? `${dmy(shown.start)} to ${dmy(shown.end)}` : "", y ? `and the same days of the ${y.count - 1 === 1 ? "year" : `${y.count - 1} years`} before` : ""].filter(Boolean).join(" · ");
  const comparedHead = compare === "last_year" ? "Last Year ₹" : "Compared ₹";
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const got = await api<Mis>(`${base}?${filters}`);
    if (got.years) return yearSheets(got.years);
    const x = got.summary!;
    const named = (title: string, head: string, rows: Named[]) => ({ title, columns: [head, "Value ₹", "Share %"], rows: rows.map((r) => [r.name, rupees(r.value), r.share]), text: [0], right: [false, true, true] });
    return [
      {
        title: "Figures",
        columns: ["Figure", "Value"],
        rows: [
          ["Net Purchases ₹", rupees(x.net)],
          [comparedHead, x.was === null ? "" : rupees(x.was)],
          ["Change %", x.change ?? ""],
          ["Debit Notes ₹", rupees(x.notes)],
          ["Bills", String(x.bills)],
          ["Suppliers", String(x.suppliers)],
          ["Items", String(x.items)],
          ["GST Input ₹", rupees(x.gst)],
          ["Found in GSTR-2B %", x.gst_in_pct ?? ""],
          ["Not in GSTR-2B ₹", rupees(x.gst_missing)],
          ["Payables ₹", rupees(x.owed)],
          ["Overdue ₹", rupees(x.overdue)],
          ["MSME Past 45 Days ₹", rupees(x.msme)],
          ["Open Orders ₹", rupees(x.orders_value)],
          ["Billed Above Order Rate ₹", rupees(x.above)],
          ["Still to Recover ₹", rupees(x.left)],
        ],
        text: [0, 1],
        right: [false, true],
      },
      {
        title: "Month by Month",
        columns: ["Month", "Purchases ₹", comparedHead, "Change %", "Debit Notes ₹", "GST Input ₹", "Not in GSTR-2B ₹", "Bills"],
        rows: [
          ...x.months.map((m) => [m.label, rupees(m.value), m.was === null ? "" : rupees(m.was), m.change ?? "", rupees(m.notes), rupees(m.gst), rupees(m.gst_out), String(m.bills)]),
          ["Total", rupees(x.net), x.was === null ? "" : rupees(x.was), x.change ?? "", rupees(x.notes), rupees(x.gst), rupees(x.gst_missing), String(x.bills)],
        ],
        text: [0],
        right: [false, true, true, true, true, true, true, true],
      },
      named("By Item Group", "Item Group", x.by_group),
      named("Top Suppliers", "Supplier", x.top_suppliers),
      named("Top Items", "Item", x.top_items),
      { title: "Payables by Age", columns: ["Days Past Due", "Amount ₹"], rows: x.ages.map((a) => [a.label, rupees(a.value)]), text: [0], right: [false, true] },
      { title: "Supplier Scores", columns: ["Grade", "Suppliers"], rows: x.grades.map((g) => [g.label, String(g.count)]), text: [0], right: [false, true] },
      { title: "Watch", columns: ["Watch", "Note", "Report"], rows: x.watch.map((w) => [w.label, w.text, REPORT_NAMES[w.report] ?? ""]), text: [0, 1, 2], right: [false, false, false] },
    ];
  }, [base, filters, comparedHead]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [{ label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data }, { label: "Download PDF", href: pdfUrl(true), disabled: !data }, excelItem("Purchase MIS", scope, load, setError)];

  const pickPeriod = (v: string) => {
    const p = picks.find((x) => x.value === v);
    setPeriod(v || "custom");
    if (p && p.from) {
      setFrom(p.from);
      setTo(p.to);
    }
  };
  const typed = (set: (v: string) => void) => (v: string) => {
    set(v);
    setPeriod("custom");
  };
  const comparedWith = s?.span_label ? (compare === "last_year" ? "same period last year" : "the period before") : "";
  return (
    <section className="page purchase-mis">
      <PageHeader title="Purchase MIS" sub={`${who}: purchases, suppliers, items, GST input and payables at a glance. Each box's link opens its report.`} actions={<ActionsMenu items={menu} />} />
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Period
            <Combobox ariaLabel="Period" options={picks.map((p) => ({ value: p.value, label: p.label }))} value={period} onChange={pickPeriod} />
          </label>
          <label>
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => typed(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => typed(setTo)(e.target.value)} />
          </label>
          <label>
            Compare With
            <Combobox ariaLabel="Compare With" options={COMPARES} value={compare} onChange={(v) => setCompare(v || "last_year")} />
          </label>
          {!group && (
            <label>
              Branch
              <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={setBranch} />
            </label>
          )}
          <label className="report-tick">
            <input type="checkbox" checked={group} onChange={(e) => setGroup(e.target.checked)} />
            All Group Companies
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <>
          {group && <p className="small">Companies: {s.companies.join(", ")}.</p>}
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Net Purchases ₹</span>
              <span className="stat-value">{rupees(s.net)}</span>
              <span className="stat-note">
                {s.was !== null ? (
                  <>
                    <Change value={s.change} /> vs ₹{shortMoney(s.was)} {comparedWith}
                  </>
                ) : (
                  "bills less debit notes, before GST"
                )}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Bills</span>
              <span className="stat-value">{s.bills.toLocaleString("en-IN")}</span>
              <span className="stat-note">
                from {plural(s.suppliers, "supplier", "suppliers")} · {plural(s.items, "item", "items")}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">GST Input ₹</span>
              <span className="stat-value">{rupees(s.gst)}</span>
              <span className="stat-note">
                {s.gst_in_pct !== null ? `${s.gst_in_pct}% found in GSTR-2B` : "no GSTR-2B due yet"}
                {Number(s.gst_missing) ? ` · ₹${shortMoney(s.gst_missing)} not yet` : ""}
                {Number(s.gst_awaited) ? ` · ₹${shortMoney(s.gst_awaited)} awaited` : ""}
              </span>
            </div>
            <div className={`stat ${Number(s.overdue) ? "bad" : ""}`}>
              <span className="stat-label">Payables ₹</span>
              <span className={`stat-value ${Number(s.overdue) ? "bad" : ""}`}>{rupees(s.owed)}</span>
              <span className="stat-note">
                ₹{shortMoney(s.overdue)} overdue{Number(s.msme) ? ` · ₹${shortMoney(s.msme)} MSME past 45 days` : ""}
              </span>
            </div>
            <div className="stat info">
              <span className="stat-label">Open Orders ₹</span>
              <span className="stat-value">{rupees(s.orders_value)}</span>
              <span className="stat-note">
                {plural(s.orders, "order", "orders")} · {s.orders_late} late
              </span>
            </div>
            <div className="stat warn">
              <span className="stat-label">Billed Above Order Rate ₹</span>
              <span className="stat-value warn">{rupees(s.above)}</span>
              <span className="stat-note">
                {plural(s.above_lines, "line", "lines")} · ₹{shortMoney(s.left)} still to recover
              </span>
            </div>
          </div>
          <div className="mis-grid wide">
            <Box title="Purchases by Month ₹ (lakh)" report="purchase-register" link="Purchase Register" companyId={companyId}>
              <MonthLine s={s} />
            </Box>
            <Box title="By Item Group" report="item-purchase-analysis" link="Item-wise Purchase Analysis" companyId={companyId}>
              <Donut slices={s.by_group.map((g, i) => ({ label: g.name, value: Number(g.value), colour: g.name === "Others" ? GREY : SLICES[i % SLICES.length], right: `${g.share}%` }))} middle={shortMoney(s.by_group.reduce((t, g) => t + Number(g.value), 0))} note="of goods" empty="No goods bought in these dates." />
            </Box>
          </div>
          <div className="mis-grid two">
            <Box title="Top 10 Suppliers ₹ (lakh, share)" report="supplier-purchase-summary" link="Supplier-wise Purchase Summary" companyId={companyId}>
              <Ranked rows={s.top_suppliers} colour={BLUE} empty="No bills in these dates." />
            </Box>
            <Box title="Top 10 Items ₹ (lakh, share)" report="item-purchase-analysis" link="Item-wise Purchase Analysis" companyId={companyId}>
              <Ranked rows={s.top_items} colour={GREEN} empty="No goods bought in these dates." />
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Payables by Age ₹ (lakh, days past due)" report="accounts-payable" link="Accounts Payable" companyId={companyId}>
              <Bars label="Payables by age" bars={s.ages.map((a, i) => ({ label: a.label, pieces: [{ v: Number(a.value), c: AGE_COLOURS[i] }] }))} />
              <p className="small">As on {dmy(s.end)}.</p>
            </Box>
            <Box title="GST Input by Month ₹ (lakh)" report="gstr-2b" link="GSTR-2B Reconciliation" companyId={companyId}>
              <Bars
                label="GST input by month"
                legend={[
                  { label: "In GSTR-2B", colour: GREEN },
                  { label: "Not in GSTR-2B", colour: RED },
                  { label: "GSTR-2B not out yet", colour: GREY },
                ]}
                bars={s.months.map((m) => ({ label: m.short, pieces: [{ v: Number(m.gst_in), c: GREEN }, { v: Number(m.gst_out), c: RED }, { v: Number(m.gst_awaited), c: GREY }] }))}
              />
            </Box>
            <Box title="Supplier Scores (last 90 days)" report="supplier-performance" link="Supplier Performance" companyId={companyId}>
              <Donut slices={s.grades.map((g) => ({ label: g.label, value: g.count, colour: GRADE_COLOURS[g.grade], right: String(g.count) }))} middle={String(s.grades.reduce((t, g) => t + g.count, 0))} note="suppliers" empty="No orders due in the last 90 days to score." />
            </Box>
          </div>
          <div className="mis-grid two">
            <Box title="Watch" companyId={companyId}>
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
                        {w.text}.{" "}
                        <a
                          className="no-print"
                          href={`#/companies/${companyId}/${w.report}`}
                          onClick={(e) => {
                            e.preventDefault();
                            openTab(`#/companies/${companyId}/${w.report}`);
                          }}
                        >
                          {REPORT_NAMES[w.report]}
                        </a>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Box>
            <Box title="Month by Month ₹ (lakh)" companyId={companyId}>
              <table className="report">
                <thead>
                  <tr>
                    <th>Month</th>
                    <th className="num">Purchases</th>
                    {s.was !== null && <th className="num">{compare === "last_year" ? "Last Year" : "Compared"}</th>}
                    {s.was !== null && <th className="num">Change</th>}
                    <th className="num">Debit Notes</th>
                    <th className="num">GST Input</th>
                    <th className="num">Bills</th>
                  </tr>
                </thead>
                <tbody>
                  {s.months.map((m) => (
                    <tr key={m.month}>
                      <td className="nowrap">{m.label}</td>
                      <td className="num">{lakh(m.value)}</td>
                      {s.was !== null && <td className="num">{m.was === null ? "" : lakh(m.was)}</td>}
                      {s.was !== null && (
                        <td className="num nowrap">
                          <Change value={m.change} />
                        </td>
                      )}
                      <td className="num">{Number(m.notes) ? lakh(m.notes) : ""}</td>
                      <td className="num">{lakh(m.gst)}</td>
                      <td className="num">{m.bills.toLocaleString("en-IN")}</td>
                    </tr>
                  ))}
                  <tr className="report-total">
                    <td>Total</td>
                    <td className="num">{lakh(s.net)}</td>
                    {s.was !== null && <td className="num">{lakh(s.was)}</td>}
                    {s.was !== null && (
                      <td className="num nowrap">
                        <Change value={s.change} />
                      </td>
                    )}
                    <td className="num">{lakh(s.notes)}</td>
                    <td className="num">{lakh(s.gst)}</td>
                    <td className="num">{s.bills.toLocaleString("en-IN")}</td>
                  </tr>
                </tbody>
              </table>
            </Box>
          </div>
        </>
      )}
      {y && (
        <>
          {group && <p className="small">Companies: {y.companies.join(", ")}.</p>}
          <YearsView
            y={y}
            companyId={companyId}
            box={(title, body, report, link) => (
              <Box key={title} title={title} report={report} link={link} companyId={companyId}>
                {body}
              </Box>
            )}
          />
        </>
      )}
      <p className="small no-print">
        Net purchases are submitted purchase bills less debit notes, before GST, in the period (freight and other bill charges included). "Compare With" sets the dotted line and the "Last Year" column: the same days a year earlier, the period of the same length just before, or nothing; "Last 2 years" to "Last 5 years" puts the same days of each earlier financial year side by side (years before the books start stay blank). Payables are as on the To date, aged by days past the due
        date, as in Accounts Payable. GST input is the bills' GST (reverse charge bills left out); a month's GSTR-2B counts once it is out on the 14th of the next month. Supplier scores are those of Supplier Performance for the 90 days up to the To date. "All Group Companies" adds up every company of the group you may see. Each box's link opens its
        report. "Actions ▾" holds "Print" and "Download PDF" and "Export to Excel" (each box on its own sheet).
      </p>
    </section>
  );
}
