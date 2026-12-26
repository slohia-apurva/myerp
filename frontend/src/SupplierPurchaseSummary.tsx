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
import { useYearsSearch } from "./ItemPurchaseYears";
import { SupplierYearsBody, supplierYearSheets, type SupplierYearsData } from "./SupplierPurchaseYears";
import { YEAR_COMPARES, isYears } from "./YearColumns";
import { FoldAll, useOpenRows } from "./FoldAll";

/** Reports › Purchase › Supplier-wise Purchase Summary (Sidharth, 2026-12-02, preview
 * mockups/supplier-purchase-summary/1). */

type Row = {
  key: string;
  ledger_id: number;
  ids: number[];
  name: string;
  names: string[];
  gstin: string;
  state: string;
  bills: number;
  items: number;
  taxable: string;
  gst: string;
  notes: string;
  net: string;
  share: string;
  prev_net: string | null;
  change: string | null;
  new: boolean;
  tds: string | null;
  owed: string;
  overdue: string;
  last: string | null;
};
type ItemLine = { item_id: number; code: string; name: string; bills: number; qty: string | null; unit: string; avg: string | null; value: string; share: string };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  suppliers: number;
  new: number;
  unregistered: number;
  net: string;
  notes: string;
  gst: string;
  prev_net: string;
  change: string | null;
  compare_label: string;
  top5: string;
  top_name: string;
  top_share: string;
  owed: string;
  overdue: string;
  overdue_suppliers: number;
  by_state: { state: string; home: boolean; suppliers: number; net: string; share: string }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  states: Pick[];
  summary: Summary;
  tds_shown: boolean;
  totals: Record<"taxable" | "gst" | "notes" | "net" | "prev_net" | "tds" | "owed", string> & { bills: number };
};

const COMPARES = [
  { value: "previous", label: "Previous period" },
  { value: "last_year", label: "Same period last year" },
  ...YEAR_COMPARES,
  { value: "none", label: "No comparison" },
];
const WATCH_PILL: Record<string, string> = { big: "warn", overdue: "bad", unregistered: "warn", dropped: "on" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const signed = (v: string) => `${Number(v) > 0 ? "+" : ""}${v}%`;
const blank = (v: string | null) => (v === null || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));

/** The items bought from one line's supplier, shown under it. */
function Items({ url, cols, links }: { url: string; cols: number; links: React.ReactNode }) {
  const [lines, setLines] = useState<ItemLine[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: ItemLine[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  return (
    <tr className="fold-out">
      <td />
      <td colSpan={cols - 1}>
        <ErrorNote error={error} />
        {lines === null ? (
          <span className="small">Loading…</span>
        ) : (
          <table className="report inner">
            <thead>
              <tr>
                <th>Item</th>
                <th className="num">Bills</th>
                <th className="num">Net Qty</th>
                <th className="num">Avg Rate ₹</th>
                <th className="num">Value ₹</th>
                <th className="num">Share of Supplier</th>
              </tr>
            </thead>
            <tbody>
              {lines.length === 0 && (
                <tr>
                  <td colSpan={6} className="small">
                    No item lines: the bills are for ledgers only.
                  </td>
                </tr>
              )}
              {lines.map((x) => (
                <tr key={`${x.item_id}-${x.unit}`}>
                  <td>
                    <a
                      href={`#/items?view=${x.item_id}`}
                      onClick={(e) => {
                        e.preventDefault();
                        openTab(`#/items?view=${x.item_id}`);
                      }}
                    >
                      {x.code}
                    </a>{" "}
                    {x.name}
                  </td>
                  <td className="num">{x.bills}</td>
                  <td className="num">{x.qty === null ? "" : `${Number(x.qty).toLocaleString("en-IN", { maximumFractionDigits: 3 })} ${x.unit}`}</td>
                  <td className="num">{x.avg === null ? "" : rupees(x.avg)}</td>
                  <td className="num">{rupees(x.value)}</td>
                  <td className="num">{x.share}%</td>
                </tr>
              ))}
              <tr>
                <td colSpan={6} className="small">
                  {links}
                </td>
              </tr>
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Supplier-wise Purchase Summary: what was bought from each supplier,
 * with GST, returns, TDS and what is still owed, against an earlier period. */
export function SupplierPurchaseSummaryPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SupplierSummary.from", monthStart());
  const [to, setTo] = useKept("SupplierSummary.to", today());
  const [compare, setCompare] = useKept("SupplierSummary.compare", "previous");
  const [group, setGroup] = useKept("SupplierSummary.group", "");
  const [state, setState] = useKept("SupplierSummary.state", "");
  const [branch, setBranch] = useKept("SupplierSummary.branch", "");
  const [notes, setNotes] = useKept("SupplierSummary.notes", true);
  const [direct, setDirect] = useKept("SupplierSummary.direct", true);
  const [samePan, setSamePan] = useKept("SupplierSummary.samePan", false);
  const [page, setPage] = useKept("SupplierSummary.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [yData, setYData] = useState<SupplierYearsData | null>(null);
  const [error, setError] = useState<unknown>("");
  const years = isYears(compare);
  const [ySort, setYSort] = useKept("SupplierSummary.ysort", "");
  const ySearch = useYearsSearch(setPage);
  const pick = (years ? yData : data) as { company_name: string; branches: Pick[]; groups: Pick[]; states: Pick[] } | null;
  const s = data?.summary;
  const hasEarlier = !!s?.compare_label;
  const tdsShown = data?.tds_shown ?? true;

  const statement = useCallback((id: number) => `#/companies/${companyId}/ledger-statement?${new URLSearchParams({ ledger: String(id), from, to })}`, [companyId, from, to]);
  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "supplier",
        label: "Supplier · GSTIN · State",
        fixed: true,
        search: "supplier",
        cell: (r) => (
          <>
            <a
              href={statement(r.ledger_id)}
              title={r.names.join(", ")}
              onClick={(e) => {
                e.preventDefault();
                openTab(statement(r.ledger_id));
              }}
            >
              {r.name}
            </a>
            <div className="small">
              {r.gstin || <span className="pill warn">Unregistered</span>}
              {r.state ? ` · ${r.state}` : ""}
            </div>
          </>
        ),
        text: (r) => [r.name, r.gstin || "Unregistered", r.state].filter(Boolean).join(" · "),
      },
      { key: "bills", label: "Bills", standard: true, num: true, cell: (r) => r.bills, text: (r) => String(r.bills) },
      { key: "items", label: "Items", standard: true, num: true, cell: (r) => r.items, text: (r) => String(r.items) },
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(r.taxable), text: (r) => rupees(r.taxable) },
      { key: "gst", label: "GST ₹", standard: true, num: true, cell: (r) => rupees(r.gst), text: (r) => rupees(r.gst) },
      { key: "notes", label: "Debit Notes ₹", standard: true, num: true, cell: (r) => <span className="late">{blank(r.notes)}</span>, text: (r) => blank(r.notes) },
      { key: "net", label: "Net Purchases ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.net)}</b>, text: (r) => rupees(r.net) },
      {
        key: "share",
        label: "Share",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {r.share}%
            <div className="share-bar">
              <i style={{ width: `${Math.min(100, Math.max(0, Number(r.share)))}%` }} />
            </div>
          </>
        ),
        text: (r) => `${r.share}%`,
      },
      ...(hasEarlier
        ? [
            {
              key: "earlier",
              label: "Earlier ₹",
              standard: true,
              num: true,
              cell: (r: Row) => (
                <>
                  {r.prev_net === null ? "—" : rupees(r.prev_net)}
                  <div className="small">{r.new ? "new" : r.change === null ? "" : <span className={Number(r.change) >= 0 ? "rate-down" : "rate-up"}>{signed(r.change)}</span>}</div>
                </>
              ),
              text: (r: Row) => (r.new ? "new" : r.prev_net === null ? "" : `${rupees(r.prev_net)}${r.change !== null ? ` (${signed(r.change)})` : ""}`),
            } as ReportColumn<Row>,
          ]
        : []),
      ...(tdsShown ? [{ key: "tds", label: "TDS ₹", standard: true, num: true, cell: (r: Row) => blank(r.tds), text: (r: Row) => blank(r.tds) } as ReportColumn<Row>] : []),
      {
        key: "owed",
        label: "Still Owed ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {blank(r.owed)}
            {Number(r.overdue) > 0 && <div className="small late">overdue {rupees(r.overdue)}</div>}
          </>
        ),
        text: (r) => blank(r.owed),
      },
      { key: "last", label: "Last Bill", standard: true, search: "last", nowrap: true, cell: (r) => dmy(r.last), text: (r) => dmy(r.last) },
    ],
    [hasEarlier, tdsShown, statement],
  );
  const columns = useColumns<Row>("supplier-purchase-summary", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SupplierSummary", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (group) q.set("group", group);
    if (state) q.set("state", state);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    q.set("direct", direct ? "1" : "0");
    if (samePan) q.set("same_pan", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, group, state, branch, notes, direct, samePan, columns.sort, searches]);
  const yFilters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (group) q.set("group", group);
    if (state) q.set("state", state);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    q.set("direct", direct ? "1" : "0");
    if (samePan) q.set("same_pan", "1");
    if (ySort) q.set("sort", ySort);
    Object.entries(ySearch.searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, group, state, branch, notes, direct, samePan, ySort, ySearch.searches]);
  const base = `v1/companies/${companyId}/supplier-purchase-summary/`;
  useEffect(() => {
    setError("");
    if (years) api<SupplierYearsData>(`${base}?${yFilters}&page=${page}`).then(setYData, setError);
    else api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, yFilters, years, page]);

  const title = "Supplier-wise Purchase Summary";
  const scope = [pick?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    if (years) return supplierYearSheets(`${base}?${yFilters}&all=1`, title);
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = d.totals;
    const totalOf: Record<string, string> = { bills: String(t.bills), taxable: rupees(t.taxable), gst: rupees(t.gst), notes: rupees(t.notes), net: rupees(t.net), earlier: rupees(t.prev_net), tds: rupees(t.tds), owed: rupees(t.owed) };
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : (totalOf[c.key] ?? ""))));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown, years, yFilters]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${years ? yFilters : filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !pick },
    { label: "Download PDF", href: pdfUrl(true), disabled: !pick },
    excelItem(title, scope, load, setError),
    ...(years ? [] : [columns.item]),
  ];
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
      folds.none();
    };
  const cols = shown.length + 1;
  const t = data?.totals;
  const totalCell = (c: ReportColumn<Row>, i: number) => {
    if (!t || !data) return "";
    if (i === 0) return `Total: ${plural(data.count, "supplier", "suppliers")}`;
    const v: Record<string, string> = { bills: String(t.bills), taxable: rupees(t.taxable), gst: rupees(t.gst), notes: blank(t.notes), net: rupees(t.net), earlier: rupees(t.prev_net), tds: rupees(t.tds), owed: rupees(t.owed) };
    return v[c.key] ?? (c.key === "share" ? "100%" : "");
  };
  const links = (r: Row) => (
    <>
      <a
        href={statement(r.ledger_id)}
        onClick={(e) => {
          e.preventDefault();
          openTab(statement(r.ledger_id));
        }}
      >
        Ledger Statement
      </a>
      {" · "}
      <a
        href={`#/companies/${companyId}/accounts-payable`}
        onClick={(e) => {
          e.preventDefault();
          openTab(`#/companies/${companyId}/accounts-payable`);
        }}
      >
        Accounts Payable
      </a>
      {" · "}
      <a
        href={`#/companies/${companyId}/purchase-register`}
        onClick={(e) => {
          e.preventDefault();
          openTab(`#/companies/${companyId}/purchase-register`);
        }}
      >
        Purchase Register
      </a>
    </>
  );
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${pick?.company_name ?? ""}: what was bought from each supplier: bills, value, GST, returns, TDS and what is still owed, against an earlier period.`}
        actions={<ActionsMenu items={menu} />}
      />
      {!years && columns.panel}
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
            Compare With
            <Combobox ariaLabel="Compare With" options={COMPARES} value={compare} onChange={(v) => change(setCompare)(v || "previous")} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(pick?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            State
            <Combobox ariaLabel="State" options={options(pick?.states)} value={state} empty="All states" onChange={change(setState)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(pick?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Less Debit Notes (Returns)
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={direct} onChange={(e) => change(setDirect)(e.target.checked)} /> Include Bills Without GRN (services, expenses)
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={samePan} onChange={(e) => change(setSamePan)(e.target.checked)} /> Same PAN as One Supplier
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {years ? (
        <SupplierYearsBody
          data={yData}
          url={`${base}?${yFilters}`}
          statement={statement}
          sort={ySort}
          setSort={setYSort}
          onSearch={ySearch.onSearch}
          searched={Object.values(ySearch.searches).some(Boolean)}
          setPage={setPage}
        />
      ) : (
        <>
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Suppliers</span>
            <span className="stat-value">{s.suppliers.toLocaleString("en-IN")}</span>
            <span className="stat-note">{[hasEarlier ? `${s.new} new this period` : "", s.unregistered ? `${s.unregistered} unregistered` : ""].filter(Boolean).join(" · ") || "in these dates"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Net Purchases ₹ (before GST)</span>
            <span className="stat-value">{rupees(s.net)}</span>
            <span className="stat-note">{Number(s.notes) ? `after debit notes ${rupees(s.notes)}` : "no debit notes"}</span>
          </div>
          {hasEarlier && (
            <div className="stat">
              <span className="stat-label">Compared With {s.compare_label}</span>
              <span className="stat-value">{s.change === null ? "—" : signed(s.change)}</span>
              <span className="stat-note">value {rupees(s.prev_net)}</span>
            </div>
          )}
          <div className="stat warn">
            <span className="stat-label">Top 5 Suppliers</span>
            <span className="stat-value">{s.top5}%</span>
            <span className="stat-note">{s.top_name ? `${s.top_name} alone ${s.top_share}%` : "of the value"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">GST on Bills ₹</span>
            <span className="stat-value">{rupees(s.gst)}</span>
            <span className="stat-note">input tax, before the 2B check</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Still Owed ₹</span>
            <span className="stat-value bad">{rupees(s.owed)}</span>
            <span className="stat-note">{Number(s.overdue) > 0 ? `overdue ${rupees(s.overdue)} (${plural(s.overdue_suppliers, "supplier", "suppliers")})` : "nothing overdue"}</span>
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No submitted bills in these dates."}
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
                {folds.is(r.key) && <Items url={`${base}?${filters}&items=${encodeURIComponent(r.key)}`} cols={cols} links={links(r)} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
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
      <Pager data={data} noun="suppliers" onPage={setPage} />
      {s && s.by_state.length > 0 && (
        <div className="tds-boxes">
          <Section title="By State">
            <table className="report">
              <thead>
                <tr>
                  <th>State</th>
                  <th className="num">Suppliers</th>
                  <th className="num">Net Purchases ₹</th>
                  <th className="num">Share</th>
                </tr>
              </thead>
              <tbody>
                {s.by_state.map((x) => (
                  <tr key={x.state}>
                    <td>
                      {x.state} <span className="small">{x.home ? "(own state: CGST + SGST)" : "(other state: IGST)"}</span>
                    </td>
                    <td className="num">{x.suppliers}</td>
                    <td className="num">{rupees(x.net)}</td>
                    <td className="num">{x.share}%</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{s.suppliers}</td>
                  <td className="num">{rupees(s.net)}</td>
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
                {s.watch.map((w) => (
                  <tr key={`${w.kind}-${w.name}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td>{w.name}</td>
                    <td className="small">{w.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">A supplier over 30% of the value, bills past their due date, suppliers without a GSTIN, and suppliers bought from earlier but not in these dates.</p>
          </Section>
        </div>
      )}
        </>
      )}
      <p className="small no-print">
        One line per supplier ledger ("Same PAN as One Supplier" joins the ledgers of one PAN). "Taxable" and "Net Purchases" are before GST; "Net Purchases" is after debit notes. "Earlier" is the same figure for the period picked in "Compare With"; "Last 2 years" to "Last 5 years" shows a column per year instead (the same dates each year), with "With Us Since" (the supplier's first bill in our books).
        "Still Owed" is the supplier's unpaid bills today, from Accounts Payable, whatever their date. With an "Item Group" picked, the figures come from that group's bill lines and TDS is not shown. Click ▸ to see the items bought from a supplier;
        click the supplier to open its Ledger Statement.
      </p>
    </section>
  );
}
