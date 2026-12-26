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

/** Reports › Purchase › Rate Variance (Sidharth, 2026-12-05, preview mockups/rate-variance/1). */

type Line = {
  key: string;
  line_id: number;
  invoice_id: number;
  number: string;
  bill_no: string;
  bill_date: string | null;
  posting_date: string;
  currency: string;
  supplier: string;
  purchaser: string;
  item_id: number;
  code: string;
  item: string;
  qty: string;
  unit: string;
  order_id: number;
  order: string;
  source: string;
  locked: boolean;
  basis: string | null;
  rate: string;
  pct: string | null;
  variance: string | null;
  recovered: string;
  notes: string[];
  left: string;
  draft: number | null;
};
type Group = { key: string; id: number | null; name: string; code: string; lines: number; qty: string | null; unit: string; variance: string; above: string; below: string; recovered: string; left: string };
type Row = Line | Group;
type Step = { step: string; kind: string; id: number; number: string; date: string | null; qty: string; unit: string; rate: string; note: string };
type Trail = { steps: Step[]; last: { rate: string; date: string; invoice_id: number; number: string }[] };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  checked: number;
  differ: number;
  above: string;
  above_lines: number;
  above_suppliers: number;
  recovered: string;
  notes: number;
  left: string;
  left_lines: number;
  left_unnoted: number;
  below: string;
  below_lines: number;
  typed: number;
  by_supplier: { name: string; lines: number; above: string; recovered: string; left: string }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  purchasers: Pick[];
  by: string;
  summary: Summary;
  totals: { variance: string; recovered: string; left: string; lines: number };
};

const COMPARES = [
  { value: "order", label: "Order Rate (agreed)" },
  { value: "last", label: "Last Rate Paid" },
];
const SHOWS = [
  { value: "all", label: "All differences" },
  { value: "above", label: "Billed above" },
  { value: "below", label: "Billed below" },
  { value: "open", label: "Still to recover" },
];
const GROUPS = [
  { value: "line", label: "Bill Line" },
  { value: "item", label: "Item" },
  { value: "supplier", label: "Supplier" },
  { value: "purchaser", label: "Purchaser" },
];
const WATCH_PILL: Record<string, string> = { no_note: "bad", again: "warn", typed: "warn", last: "on" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const blank = (v: string | null) => (v === null || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const qtyText = (qty: string | null, unit: string) => (qty === null ? "" : `${Number(qty).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} ${unit}`);
/** + for more than agreed (red), - for less (green). */
const signed = (v: string | null) => (v === null ? "—" : Number(v) === 0 ? "same" : `${Number(v) > 0 ? "+" : ""}${rupees(v)}`);
const tone = (v: string | null) => (v === null || Number(v) === 0 ? undefined : Number(v) > 0 ? "rate-up" : "rate-down");
const pctText = (v: string | null) => (v === null ? "" : `${Number(v) > 0 ? "+" : ""}${v}%`);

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

/** The rate trail of one bill line, shown under it. */
function TrailRow({ url, cols, companyId }: { url: string; cols: number; companyId: number }) {
  const [trail, setTrail] = useState<Trail | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Trail>(url).then(setTrail, setError);
  }, [url]);
  const doc = (kind: string, id: number) => `#/companies/${companyId}/${kind}?view=${id}`;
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
                <th className="num">Qty</th>
                <th className="num">Rate ₹</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {trail.steps.map((s) => (
                <tr key={`${s.step}-${s.id}`}>
                  <td>{s.step}</td>
                  <td>
                    <Link href={doc(s.kind, s.id)}>{s.number || "(draft)"}</Link>
                  </td>
                  <td>{dmy(s.date)}</td>
                  <td className="num">{qtyText(s.qty, s.unit)}</td>
                  <td className="num">{s.rate}</td>
                  <td className="small">{s.note}</td>
                </tr>
              ))}
              <tr>
                <td>Last 3 Rates Paid</td>
                <td colSpan={5} className="small">
                  {trail.last.length === 0
                    ? "No earlier bill for this item in the same unit."
                    : trail.last.map((x, i) => (
                        <Fragment key={x.invoice_id + x.rate + i}>
                          {i > 0 && " · "}
                          {x.rate} ({dmy(x.date)}, <Link href={doc("purchase-invoices", x.invoice_id)}>{x.number}</Link>)
                        </Fragment>
                      ))}
                </td>
              </tr>
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Rate Variance: each billed line's rate against the rate agreed on its
 * purchase order (or the last rate paid), what the difference cost and what is still to recover. */
export function RateVariancePage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("RateVariance.from", monthStart());
  const [to, setTo] = useKept("RateVariance.to", today());
  const [compare, setCompare] = useKept("RateVariance.compare", "order");
  const [show, setShow] = useKept("RateVariance.show", "all");
  const [tol, setTol] = useKept("RateVariance.tol", "0.5");
  const [by, setBy] = useKept("RateVariance.by", "line");
  const [group, setGroup] = useKept("RateVariance.group", "");
  const [purchaser, setPurchaser] = useKept("RateVariance.purchaser", "");
  const [branch, setBranch] = useKept("RateVariance.branch", "");
  const [locked, setLocked] = useKept("RateVariance.locked", false);
  const [page, setPage] = useKept("RateVariance.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const lines = by === "line";
  const basisLabel = compare === "last" ? "Last Rate ₹" : "Order Rate ₹";

  const doc = useCallback((kind: string, id: number) => `#/companies/${companyId}/${kind}?view=${id}`, [companyId]);
  const lineColumns: ReportColumn<Row>[] = useMemo(() => {
    const L = (r: Row) => r as Line;
    return [
      { key: "date", label: "Bill Date", fixed: true, nowrap: true, cell: (r) => dmy(L(r).bill_date ?? L(r).posting_date), text: (r) => dmy(L(r).bill_date ?? L(r).posting_date) },
      {
        key: "invoice",
        label: "Purchase Invoice",
        standard: true,
        search: "invoice",
        cell: (r) => (
          <>
            <Link href={doc("purchase-invoices", L(r).invoice_id)}>{L(r).number}</Link>
            {L(r).bill_no && <div className="small">Bill {L(r).bill_no}</div>}
          </>
        ),
        text: (r) => [L(r).number, L(r).bill_no && `Bill ${L(r).bill_no}`].filter(Boolean).join(" · "),
      },
      {
        key: "supplier",
        label: "Supplier · Purchaser",
        standard: true,
        search: "supplier",
        cell: (r) => (
          <>
            {L(r).supplier}
            {L(r).purchaser && <div className="small">Purchaser: {L(r).purchaser}</div>}
          </>
        ),
        text: (r) => [L(r).supplier, L(r).purchaser].filter(Boolean).join(" · "),
      },
      {
        key: "item",
        label: "Item",
        standard: true,
        search: "item",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${L(r).item_id}`}>{L(r).code}</Link> {L(r).item}
          </>
        ),
        text: (r) => `${L(r).code} ${L(r).item}`.trim(),
      },
      {
        key: "order",
        label: "Order · Price",
        standard: true,
        search: "order",
        cell: (r) => (
          <>
            <Link href={doc("purchase-orders", L(r).order_id)}>{L(r).order}</Link>
            <div className="small">
              <span className={`pill ${L(r).locked ? "on" : "warn"}`}>{L(r).locked ? "Locked" : "Typed"}</span> {L(r).locked ? L(r).source : ""}
            </div>
          </>
        ),
        text: (r) => `${L(r).order} · ${L(r).locked ? `Locked: ${L(r).source}` : "Typed"}`,
      },
      { key: "qty", label: "Qty", standard: true, num: true, cell: (r) => qtyText(L(r).qty, L(r).unit), text: (r) => qtyText(L(r).qty, L(r).unit) },
      { key: "basis", label: basisLabel, standard: true, num: true, sort: false, cell: (r) => L(r).basis ?? "—", text: (r) => L(r).basis ?? "" },
      { key: "rate", label: "Bill Rate ₹", standard: true, num: true, sort: false, cell: (r) => (L(r).currency !== "INR" ? `${L(r).rate} ${L(r).currency}` : L(r).rate), text: (r) => L(r).rate },
      {
        key: "variance",
        label: "Variance ₹ · %",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            <span className={tone(L(r).variance)}>{signed(L(r).variance)}</span>
            <div className="small">
              <span className={tone(L(r).pct)}>{pctText(L(r).pct)}</span>
            </div>
          </>
        ),
        text: (r) => `${signed(L(r).variance)} (${pctText(L(r).pct)})`,
      },
      {
        key: "notes",
        label: "Debit Note",
        standard: true,
        sort: false,
        cell: (r) =>
          L(r).notes.length ? (
            <>
              {L(r).notes.join(", ")}
              <div className="small">{rupees(L(r).recovered)}</div>
            </>
          ) : Number(L(r).left) > 0 ? (
            <span className="pill warn">None yet</span>
          ) : (
            <span className="small">not needed</span>
          ),
        text: (r) => (L(r).notes.length ? `${L(r).notes.join(", ")} (${rupees(L(r).recovered)})` : ""),
      },
      {
        key: "left",
        label: "Still to Recover ₹",
        standard: true,
        num: true,
        cell: (r) =>
          Number(L(r).left) > 0 ? (
            <>
              <b className="late">{rupees(L(r).left)}</b>
              <div className="no-print">
                <button
                  type="button"
                  className="link"
                  onClick={() => openTab(L(r).draft ? `#/companies/${companyId}/debit-notes?form=${L(r).draft}` : `#/companies/${companyId}/debit-notes?form=new&invoice=${L(r).invoice_id}&reason=rate`)}
                >
                  {L(r).draft ? "Open Saved Draft" : "Make Debit Note"}
                </button>
              </div>
            </>
          ) : (
            ""
          ),
        text: (r) => blank(L(r).left),
      },
    ];
  }, [basisLabel, doc, companyId]);
  const groupColumns: ReportColumn<Row>[] = useMemo(() => {
    const G = (r: Row) => r as Group;
    const name = GROUPS.find((g) => g.value === by)?.label ?? "Name";
    return [
      { key: by, label: name, fixed: true, search: by === "item" ? "item" : "supplier", cell: (r) => `${G(r).code} ${G(r).name}`.trim(), text: (r) => `${G(r).code} ${G(r).name}`.trim() },
      { key: "lines", label: "Lines", standard: true, num: true, cell: (r) => G(r).lines, text: (r) => String(G(r).lines) },
      ...(by === "item" ? [{ key: "qty", label: "Qty", standard: true, num: true, cell: (r: Row) => qtyText(G(r).qty, G(r).unit), text: (r: Row) => qtyText(G(r).qty, G(r).unit) } as ReportColumn<Row>] : []),
      { key: "above", label: "Above ₹", standard: true, num: true, cell: (r) => <span className="rate-up">{blank(G(r).above)}</span>, text: (r) => blank(G(r).above) },
      { key: "below", label: "Below ₹", standard: true, num: true, cell: (r) => <span className="rate-down">{blank(G(r).below)}</span>, text: (r) => blank(G(r).below) },
      { key: "variance", label: "Variance ₹", standard: true, num: true, cell: (r) => <span className={tone(G(r).variance)}>{signed(G(r).variance)}</span>, text: (r) => signed(G(r).variance) },
      { key: "recovered", label: "Recovered ₹", standard: true, num: true, cell: (r) => blank(G(r).recovered), text: (r) => blank(G(r).recovered) },
      { key: "left", label: "Still to Recover ₹", standard: true, num: true, cell: (r) => <b className="late">{blank(G(r).left)}</b>, text: (r) => blank(G(r).left) },
    ];
  }, [by]);
  const lineCols = useColumns<Row>("rate-variance", lineColumns);
  const groupCols = useColumns<Row>("rate-variance-grouped", groupColumns);
  const columns = lines ? lineCols : groupCols;
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("RateVariance", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(lines ? values.slice(1) : values), [onSearch, lines]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    q.set("show", show);
    q.set("tol", tol.trim() === "" ? "0" : tol.trim());
    q.set("by", by);
    if (group) q.set("group", group);
    if (purchaser) q.set("purchaser", purchaser);
    if (branch) q.set("branch", branch);
    if (locked) q.set("locked", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, show, tol, by, group, purchaser, branch, locked, columns.sort, searches]);
  const base = `v1/companies/${companyId}/rate-variance/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Rate Variance";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (t: Report["totals"]): Record<string, string> => ({ variance: signed(t.variance), recovered: blank(t.recovered), notes: blank(t.recovered), left: blank(t.left), lines: String(t.lines) });
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = totalOf(d.totals);
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : (t[c.key] ?? ""))));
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
  const cols = shown.length + (lines ? 1 : 0);
  const totalCell = (c: ReportColumn<Row>, i: number) => {
    if (!data) return "";
    if (i === 0) return `Total: ${plural(data.totals.lines, "line", "lines")}`;
    return totalOf(data.totals)[c.key] ?? "";
  };
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: each billed line's rate against the rate agreed on its purchase order, what the difference cost, and how much has been recovered by debit notes.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Posting Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Compare Bill Rate With
            <Combobox ariaLabel="Compare Bill Rate With" options={COMPARES} value={compare} onChange={(v) => change(setCompare)(v || "order")} />
          </label>
          <label>
            Show Only
            <Combobox ariaLabel="Show Only" options={SHOWS} value={show} onChange={(v) => change(setShow)(v || "all")} />
          </label>
          <label>
            Ignore Differences Under %
            <input type="number" min="0" max="100" step="0.1" value={tol} onChange={(e) => change(setTol)(e.target.value)} />
          </label>
          <label>
            Group By
            <Combobox ariaLabel="Group By" options={GROUPS} value={by} onChange={(v) => change(setBy)(v || "line")} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Purchaser
            <Combobox ariaLabel="Purchaser" options={options(data?.purchasers)} value={purchaser} empty="All" onChange={change(setPurchaser)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={locked} onChange={(e) => change(setLocked)(e.target.checked)} /> Locked Prices Only
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Bill Lines Checked</span>
            <span className="stat-value">{s.checked.toLocaleString("en-IN")}</span>
            <span className="stat-note">{plural(s.differ, "differs", "differ")} by {tol || "0"}% or more</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Billed Above {compare === "last" ? "Last Rate" : "Agreed"} ₹</span>
            <span className="stat-value bad">{rupees(s.above)}</span>
            <span className="stat-note">
              {plural(s.above_lines, "line", "lines")} · {plural(s.above_suppliers, "supplier", "suppliers")}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Recovered by Debit Notes ₹</span>
            <span className="stat-value">{rupees(s.recovered)}</span>
            <span className="stat-note">{plural(s.notes, "rate debit note", "rate debit notes")}</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Still to Recover ₹</span>
            <span className="stat-value bad">{rupees(s.left)}</span>
            <span className="stat-note">{s.left_unnoted ? `${plural(s.left_unnoted, "line", "lines")} with no debit note yet` : "above the order rate"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Billed Below {compare === "last" ? "Last Rate" : "Agreed"} ₹</span>
            <span className="stat-value rate-down">{rupees(s.below)}</span>
            <span className="stat-note">saved on {plural(s.below_lines, "line", "lines")}</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Typed Rates</span>
            <span className="stat-value">{s.typed}</span>
            <span className="stat-note">orders with no locked price</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick item-analysis" data-title={title}>
          <thead>
            <ColumnSearch key={`${by}-${shown.map((c) => c.key).join(",")}`} onSearch={onSearchShown} />
            <tr>
              {lines && (
                <th className="no-print fold-all-cell" data-no-search="">
                  <FoldAll onExpand={() => folds.all((data?.results ?? []).map((r) => r.key))} onCollapse={folds.none} />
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
            {data && data.results.length === 0 && (
              <tr>
                <td colSpan={cols} className="small">
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No billed line differs from its rate in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r) => (
              <Fragment key={r.key}>
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  {lines && (
                    <td className="no-print">
                      <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the rate trail" : "Show the rate trail"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                        {folds.is(r.key) ? "▾" : "▸"}
                      </button>
                    </td>
                  )}
                  {shown.map((c) => (
                    <td key={c.key} className={cell(c)}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {lines && folds.is(r.key) && <TrailRow url={`${base}?trail=${(r as Line).line_id}`} cols={cols} companyId={companyId} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                {lines && <td className="no-print" />}
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {totalCell(c, i)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun={lines ? "lines" : "rows"} onPage={setPage} />
      {s && (
        <div className="tds-boxes">
          <Section title="By Supplier">
            <table className="report">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th className="num">Lines Above</th>
                  <th className="num">Above ₹</th>
                  <th className="num">Recovered ₹</th>
                  <th className="num">Still to Recover ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_supplier.length === 0 && (
                  <tr>
                    <td colSpan={5} className="small">
                      Nothing billed above the order rate in these dates.
                    </td>
                  </tr>
                )}
                {s.by_supplier.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.lines}</td>
                    <td className="num">{rupees(x.above)}</td>
                    <td className="num">{blank(x.recovered)}</td>
                    <td className="num late">{blank(x.left)}</td>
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
                    <td className="small">Nothing to watch in these dates.</td>
                  </tr>
                )}
                {s.watch.map((w) => (
                  <tr key={`${w.kind}-${w.name}-${w.note}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td>{w.name}</td>
                    <td className="small">{w.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">Lines billed above a locked price with no debit note, suppliers above their agreed rate on 3 or more bills, orders whose rate was typed, and items billed above the last rate paid.</p>
          </Section>
        </div>
      )}
      <p className="small no-print">
        One line per billed item line against a goods receipt (bills without a GRN have no order rate and are left out). "Order Rate" is the rate on the purchase order line after discount; "Locked" means it came from the supplier's own price or a price list. "Variance" is (Bill Rate − Order Rate) × billed qty in
        rupees, before GST, plus any supplementary bill on that line: red costs more, green cost less. "Still to Recover" is the part above the order rate that no rate debit note ("Rate charged higher") covers yet; "Make Debit Note" starts one for the bill, or "Open Saved Draft" opens the one already
        saved. With "Compare Bill Rate With" set to "Last Rate Paid", the variance is against the item's previous bill in the same unit. Click ▸ to see the rate trail.
      </p>
    </section>
  );
}
