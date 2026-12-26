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
import { MakePaymentPopup } from "./Payments";

/** Reports › Purchase › Payment Due and Cash Outflow (Sidharth, 2026-12-06, preview
 * mockups/payment-due-cash-outflow/1-2). */

type Kind = "bill" | "unbilled" | "order" | "tds";
type Line = {
  id: string;
  kind: Kind;
  kind_label: string;
  due: string;
  late: number;
  band: number;
  band_label: string;
  supplier_id: number | null;
  pay_to: string;
  msme: boolean;
  against: string;
  against_kind: "invoice" | "opening" | "receipt" | "order" | "tds";
  against_id: number | null;
  bill_no: string;
  note: string;
  date: string | null;
  date_note: string;
  amount: string;
  how: string;
  estimate: boolean;
  tick: boolean;
};
type SupplierRow = {
  id: number;
  name: string;
  msme: boolean;
  lines: number;
  overdue: string;
  weeks: string[];
  rest: string;
  later: string;
  total: string;
};
type Row = Line | SupplierRow;
type Bar = { band: number; label: string; bill: string; unbilled: string; order: string; tds: string; total: string; running: string; short: boolean };
type Watch = { kind: string; label: string; text: string; link?: string; id?: number | null; number?: string };
type Summary = {
  start: string;
  weeks: number;
  overdue: string;
  overdue_lines: number;
  oldest: number;
  week: string;
  week_bills: number;
  week_estimates: number;
  week_to: string;
  near: string;
  near_estimated: string;
  ahead: string;
  ahead_kinds: Record<Kind, string>;
  later: string;
  msme: string;
  msme_bills: number;
  cash: string;
  cash_ledgers: { id: number; name: string; balance: string }[];
  runout: string | null;
  lines: number;
  suppliers: number;
  bars: Bar[];
  bands: { band: number; label: string; lines: number; value: string }[];
  by_kind: { kind: string; lines: number; near: string; ahead: string; red: boolean }[];
  payees: { id: number; name: string; msme: boolean; overdue: string; near: string }[];
  watch: Watch[];
  overdue_ticks: { id: string; amount: string }[];
  week_heads: string[];
  rest_head: string;
};
type Pick = { id: number | string; name: string; depth?: number };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  suppliers: Pick[];
  from: string;
  tab: string;
  summary: Summary;
  totals: { count: number; amount?: string; overdue?: string; weeks?: string[]; rest?: string; later?: string; total?: string };
};

const WEEKS = [
  { value: "4", label: "4 weeks" },
  { value: "8", label: "8 weeks" },
  { value: "13", label: "13 weeks" },
  { value: "26", label: "26 weeks" },
];
const KINDS: { key: Kind; tick: string; label: string; colour: string }[] = [
  { key: "bill", tick: "bills", label: "Bills", colour: "#2e9e62" },
  { key: "unbilled", tick: "unbilled", label: "Received, Not Billed", colour: "#c98a00" },
  { key: "order", tick: "on_order", label: "On Order", colour: "#2b6cb0" },
  { key: "tds", tick: "tds", label: "TDS", colour: "#7b4fa0" },
];
const OVERDUE_COLOUR = "#b42318";
const PILL: Record<string, string> = {
  "Bill overdue": "solid-bad",
  "TDS overdue": "solid-bad",
  Bill: "on",
  "Received, not billed": "warn",
  "Advance on order": "info",
  "On order": "info",
  "TDS deposit": "probable",
};
const WATCH_PILL: Record<string, string> = { msme: "solid-bad", short: "solid-bad", advance: "info", unbilled: "warn", tds: "probable", foreign: "warn" };
const DOC: Record<string, string> = { invoice: "purchase-invoices", receipt: "goods-receipts", order: "purchase-orders" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const blank = (v: string | null | undefined) => (v === null || v === undefined || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: `${"  ".repeat(x.depth ?? 0)}${x.name}` }));
const days = (n: number) => `${n} day${n === 1 ? "" : "s"}`;
const lakh = (v: string | number) => (Number(v) / 100000).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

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

function Msme() {
  return <span className="pill info msme-tag">MSME</span>;
}

/** Outflow by week: one stacked bar a week, with the running total under it (red once it passes
 * the cash and bank balance). */
function OutflowChart({ s, shown }: { s: Summary; shown: Set<Kind> }) {
  const bars = s.bars;
  const peak = Math.max(1, ...bars.map((b) => Number(b.total)));
  const step = Math.pow(10, Math.floor(Math.log10(peak)));
  const top = Math.ceil(peak / step / 2) * step * 2 || 1;
  const W = 1500;
  const H = 210;
  const left = 50;
  const pad = 26;
  const slot = (W - left - 10) / Math.max(bars.length, 1);
  const bw = Math.min(56, slot * 0.62);
  const y = (v: number) => pad + H - (v / top) * H;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * top);
  return (
    <div className="outflow-chart">
      <div className="chart-legend">
        <span>
          <i style={{ background: OVERDUE_COLOUR }} />
          Overdue
        </span>
        {KINDS.filter((k) => shown.has(k.key)).map((k) => (
          <span key={k.key}>
            <i style={{ background: k.colour }} />
            {k.key === "bill" ? "Bills due" : k.key === "tds" ? "TDS to deposit" : `${k.label} (expected)`}
          </span>
        ))}
      </div>
      <svg viewBox={`0 0 ${W} ${H + pad + 48}`} role="img" aria-label="Outflow by week">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={W - 10} y1={y(t)} y2={y(t)} stroke="#e7ebef" />
            <text x={left - 8} y={y(t) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
              {lakh(t)} L
            </text>
          </g>
        ))}
        {bars.map((b, i) => {
          const x = left + slot * i + (slot - bw) / 2;
          let base = 0;
          const pieces = b.band < 0 ? [{ v: Number(b.total), c: OVERDUE_COLOUR }] : KINDS.map((k) => ({ v: Number(b[k.key]), c: k.colour }));
          return (
            <g key={b.band}>
              {pieces.map((p, j) => {
                if (!p.v) return null;
                const y0 = y(base + p.v);
                const h = y(base) - y0;
                base += p.v;
                return <rect key={j} x={x} y={y0} width={bw} height={Math.max(h, 1)} fill={p.c} />;
              })}
              {Number(b.total) > 0 && (
                <text x={x + bw / 2} y={y(Number(b.total)) - 5} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
                  {lakh(b.total)}
                </text>
              )}
              <text x={x + bw / 2} y={pad + H + 16} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
                {b.label}
              </text>
              <text x={x + bw / 2} y={pad + H + 32} fontSize="10.5" textAnchor="middle" fill={b.short ? OVERDUE_COLOUR : "#8a96a3"}>
                Σ {lakh(b.running)}
              </text>
            </g>
          );
        })}
      </svg>
      <p className="small">
        ₹ in lakh. Σ is what is paid out so far from {dmy(s.start)}.{" "}
        {s.runout ? `Cash and bank of ₹${lakh(s.cash)} L is used up ${s.runout === "Overdue" ? "by what is already overdue" : `in the week of ${s.runout}`} (red Σ) unless money comes in.` : `Cash and bank of ₹${lakh(s.cash)} L covers it all.`}
      </p>
    </div>
  );
}

/** Reports › Purchase › Payment Due and Cash Outflow: what must be paid to suppliers and the
 * government, week by week, against the cash and bank balance. */
export function PaymentDueCashOutflowPage({ companyId, canPay }: { companyId: number; canPay: boolean }) {
  const [from, setFrom] = useKept("CashOutflow.from", iso(new Date()));
  const [weeks, setWeeks] = useKept("CashOutflow.weeks", "13");
  const [tab, setTab] = useKept("CashOutflow.tab", "payments");
  const [branch, setBranch] = useKept("CashOutflow.branch", "");
  const [group, setGroup] = useKept("CashOutflow.group", "");
  const [supplier, setSupplier] = useKept("CashOutflow.supplier", "");
  const [kinds, setKinds] = useKept<Record<string, boolean>>("CashOutflow.kinds", { bills: true, unbilled: true, on_order: true, tds: true });
  const [page, setPage] = useKept("CashOutflow.page", 1);
  const [ticked, setTicked] = useState<Record<string, string>>({});
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const payments = tab === "payments";
  const fits = !!data && data.tab === tab;
  const rows = fits ? data.results : [];

  const lineColumns: ReportColumn<Row>[] = useMemo(() => {
    const L = (r: Row) => r as Line;
    const against = (r: Line) => [r.against, r.bill_no && `bill ${r.bill_no}`, r.note].filter(Boolean).join(" · ");
    return [
      {
        key: "due",
        label: "Due Date",
        fixed: true,
        nowrap: true,
        cell: (r) => (
          <>
            {dmy(L(r).due)}
            {L(r).late > 0 && <div className="small rate-up">{days(L(r).late)} late</div>}
          </>
        ),
        text: (r) => `${dmy(L(r).due)}${L(r).late ? ` (${days(L(r).late)} late)` : ""}`,
      },
      { key: "kind", label: "Kind", standard: true, search: "kind_text", nowrap: true, cell: (r) => <span className={`pill ${PILL[L(r).kind_label] ?? ""}`}>{L(r).kind_label}</span>, text: (r) => L(r).kind_label },
      {
        key: "pay_to",
        label: "Pay To",
        standard: true,
        search: "pay_to_text",
        cell: (r) => (
          <>
            {L(r).pay_to} {L(r).msme && <Msme />}
          </>
        ),
        text: (r) => `${L(r).pay_to}${L(r).msme ? " (MSME)" : ""}`,
      },
      {
        key: "against",
        label: "Against",
        standard: true,
        search: "against_text",
        cell: (r) => {
          const x = L(r);
          const kind = DOC[x.against_kind];
          if (x.against_kind === "tds")
            return (
              <Link href={`#/companies/${companyId}/tds-register`}>{x.against}</Link>
            );
          return (
            <>
              {kind && x.against_id ? <Link href={`#/companies/${companyId}/${kind}?view=${x.against_id}`}>{x.against}</Link> : x.against}
              {x.bill_no && `${x.against ? " · " : ""}bill ${x.bill_no}`}
              {x.note && <span className="small"> ({x.note})</span>}
            </>
          );
        },
        text: (r) => against(L(r)),
      },
      {
        key: "date",
        label: "Bill / Entry Date",
        standard: true,
        nowrap: true,
        cell: (r) => (L(r).date_note === "from opening balance" ? <span className="small">from opening balance</span> : L(r).kind === "tds" ? <span className="small">{L(r).date_note}</span> : `${L(r).date_note ? `${L(r).date_note} ` : ""}${dmy(L(r).date)}`),
        text: (r) => (L(r).kind === "tds" ? L(r).date_note : `${L(r).date_note ? `${L(r).date_note} ` : ""}${dmy(L(r).date)}`),
      },
      { key: "amount", label: "Amount ₹", standard: true, num: true, cell: (r) => <strong>{rupees(L(r).amount)}</strong>, text: (r) => rupees(L(r).amount) },
      {
        key: "how",
        label: "How the Date Is Worked Out",
        standard: true,
        sort: false,
        cell: (r) => <span className={`small ${/MSME: \d+ days since/.test(L(r).how) ? "rate-up" : ""}`}>{L(r).how}</span>,
        text: (r) => L(r).how,
      },
    ];
  }, [companyId]);
  const supplierColumns: ReportColumn<Row>[] = useMemo(() => {
    const S = (r: Row) => r as SupplierRow;
    const heads = data?.summary.week_heads ?? [];
    const cols: ReportColumn<Row>[] = [
      {
        key: "supplier",
        label: "Supplier",
        fixed: true,
        search: "supplier_text",
        cell: (r) =>
          S(r).id ? (
            <>
              <button type="button" className="link plain" onClick={() => pickSupplier(String(S(r).id))}>
                {S(r).name}
              </button>{" "}
              {S(r).msme && <Msme />}
            </>
          ) : (
            S(r).name
          ),
        text: (r) => `${S(r).name}${S(r).msme ? " (MSME)" : ""}`,
      },
      { key: "overdue", label: "Overdue", standard: true, num: true, cell: (r) => <span className="rate-up">{blank(S(r).overdue)}</span>, text: (r) => blank(S(r).overdue) },
    ];
    heads.forEach((h, k) => cols.push({ key: `w${k}`, label: h, standard: true, num: true, sort: false, cell: (r) => blank(S(r).weeks[k]), text: (r) => blank(S(r).weeks[k]) }));
    if (data?.summary.rest_head) cols.push({ key: "rest", label: data.summary.rest_head, standard: true, num: true, sort: false, cell: (r) => blank(S(r).rest), text: (r) => blank(S(r).rest) });
    cols.push({ key: "later", label: "Later", standard: true, num: true, sort: false, cell: (r) => blank(S(r).later), text: (r) => blank(S(r).later) });
    cols.push({ key: "total", label: "Total", standard: true, num: true, cell: (r) => <strong>{rupees(S(r).total)}</strong>, text: (r) => rupees(S(r).total) });
    return cols;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.summary.week_heads.join(","), data?.summary.rest_head]);
  const lineCols = useColumns<Row>("payment-due", lineColumns);
  const supplierCols = useColumns<Row>("payment-due-suppliers", supplierColumns);
  const columns = payments ? lineCols : supplierCols;
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch(payments ? "CashOutflow" : "CashOutflowSuppliers", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(payments ? values.slice(1) : values), [onSearch, payments]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    q.set("tab", tab);
    q.set("weeks", weeks);
    if (branch) q.set("branch", branch);
    if (group) q.set("group", group);
    if (supplier) q.set("supplier", supplier);
    KINDS.forEach((k) => q.set(k.tick, kinds[k.tick] === false ? "0" : "1"));
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, tab, weeks, branch, group, supplier, kinds, columns.sort, searches]);
  const base = `v1/companies/${companyId}/payment-due-cash-outflow/`;
  const [again, setAgain] = useState(0); // read afresh once drafts are made
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page, again]);

  const title = payments ? "Payment Due and Cash Outflow" : "Payment Due by Supplier";
  const scope = [data?.company_name, `from ${dmy(from)}`, `${weeks} weeks ahead`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const out = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = d.totals;
    if (payments) {
      out.push(shown.map((c, i) => (i === 0 ? `Total: ${plural(t.count, "line", "lines")}` : c.key === "amount" ? rupees(t.amount ?? "0") : "")));
    } else {
      out.push(
        shown.map((c, i) => {
          if (i === 0) return `Total: ${plural(t.count, "supplier", "suppliers")}`;
          if (c.key === "overdue") return rupees(t.overdue ?? "0");
          if (c.key.startsWith("w")) return rupees(t.weeks?.[Number(c.key.slice(1))] ?? "0");
          if (c.key === "rest" || c.key === "later" || c.key === "total") return rupees(t[c.key] ?? "0");
          return "";
        }),
      );
    }
    return [{ title, columns: shown.map((c) => c.label), rows: out, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown, title, payments]);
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
      setTicked({});
    };
  function pickSupplier(id: string) {
    setSupplier(id);
    setTab("payments");
    setPage(1);
    setTicked({});
  }

  const tickedCount = Object.keys(ticked).length;
  // A line's id is its bill's key and the part ("pi-12-1"): Make Payment pays the whole bill.
  // TDS and orders not yet billed are not supplier bills and are left out.
  const payKeys = [...new Set(Object.keys(ticked).map((k) => /^(pi|ob)-\d+/.exec(k)?.[0]).filter((k): k is string => !!k))];
  const [paying, setPaying] = useState(false);
  const tickedValue = Object.values(ticked).reduce((t, v) => t + Number(v), 0);
  const pageTicks = rows.filter((r) => (r as Line).tick) as Line[];
  const cols = shown.length + (payments ? 1 : 0);
  const banded = payments && !columns.sort;
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  const bandOf = (b: number) => s?.bands.find((x) => x.band === b);
  const shownKinds = new Set(KINDS.filter((k) => kinds[k.tick] !== false).map((k) => k.key));
  const t = data?.totals;
  return (
    <section className="page">
      <PageHeader title="Payment Due and Cash Outflow" sub={`${data?.company_name ?? ""}: what we must pay suppliers and the government, week by week: bills due, goods received but not billed, goods on order, and TDS to deposit.`} actions={<ActionsMenu items={menu} />} />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            Weeks Ahead
            <Combobox ariaLabel="Weeks Ahead" options={WEEKS} value={weeks} onChange={(v) => change(setWeeks)(v || "13")} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label>
            Supplier Group
            <Combobox ariaLabel="Supplier Group" options={options(data?.groups)} value={group} empty="All Sundry Creditors" onChange={change(setGroup)} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(data?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          {KINDS.map((k) => (
            <label key={k.key} className="report-tick">
              <input type="checkbox" checked={kinds[k.tick] !== false} onChange={(e) => change(setKinds)({ ...kinds, [k.tick]: e.target.checked })} />
              {k.label}
            </label>
          ))}
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat bad">
            <span className="stat-label">Overdue ₹</span>
            <span className="stat-value bad">{rupees(s.overdue)}</span>
            <span className="stat-note">{s.overdue_lines ? `${plural(s.overdue_lines, "line", "lines")} · oldest ${days(s.oldest)} late` : "nothing overdue"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Due This Week ₹</span>
            <span className="stat-value">{rupees(s.week)}</span>
            <span className="stat-note">
              {[s.week_bills ? plural(s.week_bills, "line", "lines") : "", s.week_estimates ? `${s.week_estimates} expected` : "", `${dmy(s.start).slice(0, 5)} to ${dmy(s.week_to).slice(0, 5)}`].filter(Boolean).join(" · ")}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Next 30 Days ₹</span>
            <span className="stat-value">{rupees(s.near)}</span>
            <span className="stat-note">with overdue{Number(s.near_estimated) ? ` · ₹${rupees(s.near_estimated)} of it expected, not billed yet` : ""}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Next {s.weeks} Weeks ₹</span>
            <span className="stat-value">{rupees(s.ahead)}</span>
            <span className="stat-note">
              bills {lakh(s.ahead_kinds.bill)} L · goods {lakh(s.ahead_kinds.unbilled)} L · orders {lakh(s.ahead_kinds.order)} L · TDS {lakh(s.ahead_kinds.tds)} L
            </span>
          </div>
          <div className={`stat ${Number(s.msme) ? "bad" : ""}`}>
            <span className="stat-label">MSME Past 45 Days ₹</span>
            <span className={`stat-value ${Number(s.msme) ? "bad" : ""}`}>{rupees(s.msme)}</span>
            <span className="stat-note">{s.msme_bills ? `${plural(s.msme_bills, "bill", "bills")} · not deductible till paid` : "none"}</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Cash and Bank ₹</span>
            <span className="stat-value warn" title={s.cash_ledgers.map((l) => `${l.name}: ${rupees(l.balance)}`).join("\n")}>
              {rupees(s.cash)}
            </span>
            <span className="stat-note">{s.runout ? (s.runout === "Overdue" ? "less than what is overdue" : `lasts until the week of ${s.runout}`) : `covers the next ${s.weeks} weeks`}</span>
          </div>
        </div>
      )}
      {s && (
        <Section title="Outflow by Week ₹ (lakh)">
          <OutflowChart s={s} shown={shownKinds} />
        </Section>
      )}
      <div className="form-tabs" role="tablist">
        {(
          [
            ["payments", `Payments (${s?.lines ?? 0})`],
            ["suppliers", `By Supplier (${s?.suppliers ?? 0})`],
          ] as const
        ).map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "active" : undefined} onClick={() => change(setTab)(k)}>
            {label}
          </button>
        ))}
      </div>
      {payments && (
        <div className="bulk-bar no-print">
          <strong>{tickedCount ? `${plural(tickedCount, "bill", "bills")} ticked · To Pay ₹${rupees(String(tickedValue.toFixed(2)))}` : "Tick the bills to pay"}</strong>
          <span style={{ flex: 1 }} />
          <button type="button" className="secondary" disabled={!s?.overdue_ticks.length} onClick={() => setTicked(Object.fromEntries((s?.overdue_ticks ?? []).map((x) => [x.id, x.amount])))}>
            Tick All Overdue
          </button>
          <button type="button" disabled={!canPay || !payKeys.length} title={canPay ? "One draft payment per supplier" : "Your role does not make payments"} onClick={() => setPaying(true)}>
            Make Payment
          </button>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick item-analysis" data-title={title}>
          <thead>
            <ColumnSearch key={`${tab}-${shown.map((c) => c.key).join(",")}`} onSearch={onSearchShown} />
            <tr>
              {payments && (
                <th className="no-print" data-no-search="">
                  <input
                    type="checkbox"
                    aria-label="Tick all on this page"
                    checked={pageTicks.length > 0 && pageTicks.every((r) => ticked[r.id])}
                    onChange={(e) => {
                      const next = { ...ticked };
                      pageTicks.forEach((r) => (e.target.checked ? (next[r.id] = r.amount) : delete next[r.id]));
                      setTicked(next);
                    }}
                  />
                </th>
              )}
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "Nothing to pay in these weeks."}
                </td>
              </tr>
            )}
            {rows.map((r, i) => {
              if (!payments) {
                return (
                  <tr key={(r as SupplierRow).id}>
                    {shown.map((c) => (
                      <td key={c.key} className={cell(c)}>
                        {c.cell(r)}
                      </td>
                    ))}
                  </tr>
                );
              }
              const x = r as Line;
              const head = banded && (i === 0 || (rows[i - 1] as Line).band !== x.band);
              const b = bandOf(x.band);
              return (
                <Fragment key={x.id}>
                  {head && b && (
                    <tr className={`report-band ${x.band < 0 ? "late" : ""}`}>
                      <td colSpan={cols}>
                        {b.label} ({plural(b.lines, "line", "lines")} · ₹{rupees(b.value)})
                      </td>
                    </tr>
                  )}
                  <tr className={x.estimate ? "estimate" : undefined}>
                    <td className="no-print">
                      <input
                        type="checkbox"
                        aria-label={`Tick ${x.against || x.pay_to}`}
                        disabled={!x.tick}
                        checked={!!ticked[x.id]}
                        onChange={(e) => {
                          const next = { ...ticked };
                          if (e.target.checked) next[x.id] = x.amount;
                          else delete next[x.id];
                          setTicked(next);
                        }}
                      />
                    </td>
                    {shown.map((c) => (
                      <td key={c.key} className={cell(c)}>
                        {c.cell(r)}
                      </td>
                    ))}
                  </tr>
                </Fragment>
              );
            })}
            {fits && rows.length > 0 && t && (
              <tr className="report-total">
                {payments && <td className="no-print" />}
                {shown.map((c, i) => {
                  let v = "";
                  if (i === 0) v = `Total: ${plural(t.count, payments ? "line" : "supplier", payments ? "lines" : "suppliers")}`;
                  else if (payments && c.key === "amount") v = rupees(t.amount ?? "0");
                  else if (!payments && c.key === "overdue") v = blank(t.overdue);
                  else if (!payments && /^w\d+$/.test(c.key)) v = blank(t.weeks?.[Number(c.key.slice(1))]);
                  else if (!payments && (c.key === "rest" || c.key === "later" || c.key === "total")) v = blank(t[c.key]);
                  return (
                    <td key={c.key} className={c.num ? "num" : i === 0 ? "nowrap" : undefined}>
                      {v}
                    </td>
                  );
                })}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun={payments ? "lines" : "suppliers"} onPage={setPage} />
      {s && (
        <div className="tds-boxes three">
          <Section title="By Kind ₹">
            <table className="report">
              <thead>
                <tr>
                  <th>Kind</th>
                  <th className="num">Lines</th>
                  <th className="num">Next 30 Days</th>
                  <th className="num">{s.weeks} Weeks</th>
                </tr>
              </thead>
              <tbody>
                {s.by_kind.map((k) => (
                  <tr key={k.kind}>
                    <td>{k.kind}</td>
                    <td className="num">{k.lines}</td>
                    <td className={`num ${k.red && Number(k.near) ? "rate-up" : ""}`}>{rupees(k.near)}</td>
                    <td className="num">{rupees(k.ahead)}</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{s.by_kind.reduce((n, k) => n + k.lines, 0)}</td>
                  <td className="num">{rupees(s.near)}</td>
                  <td className="num">{rupees(s.ahead)}</td>
                </tr>
              </tbody>
            </table>
          </Section>
          <Section title="Biggest Payees, Next 30 Days">
            <table className="report">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th className="num">Overdue</th>
                  <th className="num">Next 30 Days</th>
                </tr>
              </thead>
              <tbody>
                {s.payees.length === 0 && (
                  <tr>
                    <td colSpan={3} className="small">
                      Nothing to pay in the next 30 days.
                    </td>
                  </tr>
                )}
                {s.payees.map((p) => (
                  <tr key={p.id}>
                    <td>
                      {p.name} {p.msme && <Msme />}
                    </td>
                    <td className="num rate-up">{blank(p.overdue)}</td>
                    <td className="num">{rupees(p.near)}</td>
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
                      {w.link && w.id && DOC[w.link] ? <Link href={`#/companies/${companyId}/${DOC[w.link]}?view=${w.id}`}>{w.number}</Link> : null} {w.text}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        "Bills" are submitted purchase bills and bills from the old books, still owed after TDS, debit notes and payments, due on the dates of the bill's credit term (as in Accounts Payable). "Received, not billed" is goods received with no bill yet, valued at the order rate with GST, due by the order's credit term counted from the receipt. "On
        order" is goods still to come, due by the order's credit term from the order date (an advance) or the expected delivery date. Both are estimates; order charges such as freight are not counted. "TDS" is TDS deducted and not deposited, due by the 7th of the next month (30 April for March). An MSME supplier (an "MSME / Udyam
        registration" in its documents) must be paid within 45 days of the goods, so its dates never fall later. "Cash and Bank" is the balance of the cash and bank ledgers on the From date; money coming in is not counted. Click a supplier on "By Supplier" to see its lines. Tick bills to see what they come to; "Make Payment" makes one draft payment
        per supplier for the ticked bills (each bill in full; TDS and estimates are left out).
      </p>
      {paying && (
        <MakePaymentPopup
          companyId={companyId}
          bills={payKeys}
          skipped={tickedCount - Object.keys(ticked).filter((k) => /^(pi|ob)-\d+/.test(k)).length}
          onClose={(made) => {
            setPaying(false);
            if (made) {
              setTicked({});
              setAgain((n) => n + 1);
            }
          }}
        />
      )}
    </section>
  );
}
