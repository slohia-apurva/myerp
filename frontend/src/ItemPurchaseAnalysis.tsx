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
import { EntryLink, dmy, rupees } from "./Reports";
import { ItemYearsBody, itemYearSheets, useYearsSearch, type Show, type YearsData } from "./ItemPurchaseYears";
import { YEAR_COMPARES, isYears } from "./YearColumns";
import { FoldAll, useOpenRows } from "./FoldAll";

/** Reports › Purchase › Item-wise Purchase Analysis (Sidharth, 2026-12-02, preview
 * mockups/item-purchase-analysis/1). */

type Row = {
  key: string;
  item_id: number | null;
  unit_id: number | null;
  code: string;
  name: string;
  group: string;
  unit: string;
  items: number;
  bills: number;
  suppliers: number;
  qty: string | null;
  returned: string | null;
  avg: string | null;
  low: string | null;
  high: string | null;
  last_rate: string | null;
  last_date: string | null;
  last_supplier: string;
  value: string;
  share: string;
  prev_avg: string | null;
  rate_change: string | null;
  qty_change: string | null;
  new: boolean;
};
type Line = { kind: string; id: number; number: string; date: string; supplier: string; ref: string; item: string; qty: string; unit: string; rate: string | null; value: string };
type Watch = { kind: string; change: string; name: string; note: string };
type Summary = {
  items: number;
  new: number;
  value: string;
  prev_value: string;
  change: string | null;
  compare_label: string;
  up: number;
  up_names: string[];
  down: number;
  down_names: string[];
  top3: string;
  by_group: { group: string; items: number; value: string; share: string }[];
  watch: Watch[];
  single_supplier: number;
};
type Pick = { id: number; name: string };
type Analysis = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  brands: Pick[];
  suppliers: Pick[];
  summary: Summary;
  totals: { value: string };
};

const COMPARES = [
  { value: "previous", label: "Previous period" },
  { value: "last_year", label: "Same period last year" },
  ...YEAR_COMPARES,
  { value: "none", label: "No comparison" },
];
const BYS = [
  { value: "item", label: "Item" },
  { value: "group", label: "Item Group" },
  { value: "brand", label: "Brand" },
  { value: "hsn", label: "HSN" },
];
const KIND_PAGE: Record<string, [string, string]> = {
  Bill: ["purchase_invoice", "purchase-invoices"],
  Supplementary: ["purchase_invoice", "purchase-invoices"],
  "Debit Note": ["debit_note", "debit-notes"],
};
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (q: string | null) => (q === null ? "" : Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const signed = (v: string) => `${Number(v) > 0 ? "+" : ""}${v}%`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));

function Change({ v }: { v: string | null }) {
  if (v === null) return null;
  const n = Number(v);
  return <div className={`small ${n > 0 ? "rate-up" : n < 0 ? "rate-down" : ""}`}>{signed(v)}</div>;
}

/** The bills and debit notes behind one line, shown under it. */
function Bills({ companyId, url, cols }: { companyId: number; url: string; cols: number }) {
  const [lines, setLines] = useState<Line[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Line[] }>(url).then((d) => setLines(d.results), setError);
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
                <th>Posting Date</th>
                <th>Entry</th>
                <th>Supplier</th>
                <th>Bill No</th>
                <th className="num">Qty</th>
                <th className="num">Rate ₹</th>
                <th className="num">Value ₹</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((x, n) => (
                <tr key={`${x.kind}-${x.id}-${n}`} className={Number(x.value) < 0 ? "minus" : undefined}>
                  <td className="nowrap">{dmy(x.date)}</td>
                  <td className="nowrap">
                    <EntryLink companyId={companyId} entry={{ type: KIND_PAGE[x.kind][0], type_label: x.kind, id: x.id, number: x.number, page: KIND_PAGE[x.kind][1] }} />
                    {x.kind !== "Bill" && <div className="small">{x.kind}</div>}
                  </td>
                  <td>{x.supplier}</td>
                  <td>{x.ref}</td>
                  <td className="num">{Number(x.qty) ? `${qtyText(x.qty)} ${x.unit}` : ""}</td>
                  <td className="num">{x.rate === null ? "" : rupees(x.rate)}</td>
                  <td className="num">{rupees(x.value)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Item-wise Purchase Analysis: what was bought, one line per item (or
 * group, brand or HSN), with quantity, rates, value and share, against an earlier period. */
export function ItemPurchaseAnalysisPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("ItemAnalysis.from", monthStart());
  const [to, setTo] = useKept("ItemAnalysis.to", today());
  const [compare, setCompare] = useKept("ItemAnalysis.compare", "previous");
  const [by, setBy] = useKept("ItemAnalysis.by", "item");
  const [group, setGroup] = useKept("ItemAnalysis.group", "");
  const [brand, setBrand] = useKept("ItemAnalysis.brand", "");
  const [supplier, setSupplier] = useKept("ItemAnalysis.supplier", "");
  const [branch, setBranch] = useKept("ItemAnalysis.branch", "");
  const [notes, setNotes] = useKept("ItemAnalysis.notes", true);
  const [expense, setExpense] = useKept("ItemAnalysis.expense", false);
  const [page, setPage] = useKept("ItemAnalysis.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Analysis | null>(null);
  const [yData, setYData] = useState<YearsData | null>(null);
  const [error, setError] = useState<unknown>("");
  const years = isYears(compare);
  const [show, setShow] = useKept<Show>("ItemAnalysis.show", "value");
  const [ySort, setYSort] = useKept("ItemAnalysis.ysort", "");
  const ySearch = useYearsSearch(setPage);
  const pick = (years ? yData : data) as { company_name: string; branches: Pick[]; groups: Pick[]; brands: Pick[]; suppliers: Pick[] } | null;
  const s = data?.summary;
  const earlier = s?.compare_label ?? "";
  const byLabel = BYS.find((b) => b.value === by)?.label ?? "Item";

  const hasEarlier = !!earlier;
  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "item",
        label: byLabel,
        fixed: true,
        search: "item",
        cell: (r) =>
          r.item_id ? (
            <>
              <a
                href={`#/items?view=${r.item_id}`}
                onClick={(e) => {
                  e.preventDefault();
                  openTab(`#/items?view=${r.item_id}`);
                }}
              >
                {r.code}
              </a>
              <div className="small">{r.name}</div>
            </>
          ) : (
            <>
              {r.name || "None"}
              <div className="small">{plural(r.items, "item", "items")}</div>
            </>
          ),
        text: (r) => (r.code ? `${r.code} ${r.name}` : r.name || "None"),
      },
      ...(by === "item" ? [{ key: "group", label: "Item Group", standard: true, search: "group_text", cell: (r: Row) => r.group, text: (r: Row) => r.group } as ReportColumn<Row>] : []),
      { key: "unit", label: "Unit", standard: true, search: "unit", cell: (r) => r.unit || <span className="small">mixed</span>, text: (r) => r.unit || "mixed" },
      { key: "bills", label: "Bills", standard: true, num: true, cell: (r) => r.bills, text: (r) => String(r.bills) },
      { key: "suppliers", label: "Suppliers", standard: true, num: true, cell: (r) => r.suppliers, text: (r) => String(r.suppliers) },
      {
        key: "qty",
        label: "Net Qty",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {qtyText(r.qty)}
            {r.returned && <div className="small late">returned {qtyText(r.returned)}</div>}
          </>
        ),
        text: (r) => qtyText(r.qty),
      },
      {
        key: "avg",
        label: "Avg Rate ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            <b>{r.avg === null ? "" : rupees(r.avg)}</b>
            {r.low !== null && <div className="small">{r.low === r.high ? rupees(r.low) : `${rupees(r.low)} – ${rupees(r.high ?? "")}`}</div>}
          </>
        ),
        text: (r) => (r.avg === null ? "" : rupees(r.avg)),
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
            <span title={r.last_supplier}>
              {rupees(r.last_rate)}
              <div className="small">{dmy(r.last_date)}</div>
            </span>
          ),
        text: (r) => (r.last_rate === null ? "" : `${rupees(r.last_rate)} on ${dmy(r.last_date)}`),
      },
      { key: "value", label: "Value ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.value)}</b>, text: (r) => rupees(r.value) },
      {
        key: "share",
        label: "Share",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {r.share}%
            <div className="share-bar">
              <i style={{ width: `${Math.min(100, Number(r.share))}%` }} />
            </div>
          </>
        ),
        text: (r) => `${r.share}%`,
      },
      ...(hasEarlier
        ? [
            {
              key: "prev_avg",
              label: "Earlier Avg Rate ₹",
              standard: true,
              num: true,
              cell: (r: Row) => (
                <>
                  {r.prev_avg === null ? "—" : rupees(r.prev_avg)}
                  <Change v={r.rate_change} />
                </>
              ),
              text: (r: Row) => (r.prev_avg === null ? "" : `${rupees(r.prev_avg)}${r.rate_change !== null ? ` (${signed(r.rate_change)})` : ""}`),
            } as ReportColumn<Row>,
            {
              key: "qty_change",
              label: "Qty vs Earlier",
              standard: true,
              num: true,
              cell: (r: Row) => (r.new ? <span className="small">new</span> : r.qty_change === null ? "" : signed(r.qty_change)),
              text: (r: Row) => (r.new ? "new" : r.qty_change === null ? "" : signed(r.qty_change)),
            } as ReportColumn<Row>,
          ]
        : []),
    ],
    [byLabel, by, hasEarlier],
  );
  const columns = useColumns<Row>("item-purchase-analysis", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("ItemAnalysis", shown, setPage);
  // The first column holds the fold arrows, so its (empty) box is left out.
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    q.set("by", by);
    if (group) q.set("group", group);
    if (brand) q.set("brand", brand);
    if (supplier) q.set("supplier", supplier);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    if (expense) q.set("expense", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, by, group, brand, supplier, branch, notes, expense, columns.sort, searches]);
  const yFilters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    q.set("by", by);
    if (group) q.set("group", group);
    if (brand) q.set("brand", brand);
    if (supplier) q.set("supplier", supplier);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    if (expense) q.set("expense", "1");
    q.set("show", show);
    if (ySort) q.set("sort", ySort);
    Object.entries(ySearch.searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, by, group, brand, supplier, branch, notes, expense, show, ySort, ySearch.searches]);
  const base = `v1/companies/${companyId}/item-purchase-analysis/`;
  useEffect(() => {
    setError("");
    if (years) api<YearsData>(`${base}?${yFilters}&page=${page}`).then(setYData, setError);
    else api<Analysis>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, yFilters, years, page]);

  const title = "Item-wise Purchase Analysis";
  const scope = [pick?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    if (years) return itemYearSheets(`${base}?${yFilters}&all=1`, show, byLabel, title);
    const d = await api<Analysis>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : c.key === "value" ? rupees(d.totals.value) : "")));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown, years, yFilters, show, byLabel]);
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
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${pick?.company_name ?? ""}: what was bought, item by item: quantity, average and last rate, value and share, against an earlier period. Submitted bills less debit notes.`}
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
            Group By
            <Combobox ariaLabel="Group By" options={BYS} value={by} onChange={(v) => change(setBy)(v || "item")} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(pick?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Brand
            <Combobox ariaLabel="Brand" options={options(pick?.brands)} value={brand} empty="All brands" onChange={change(setBrand)} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(pick?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(pick?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Less Debit Notes (Returns)
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={expense} onChange={(e) => change(setExpense)(e.target.checked)} /> Include Items Not Kept in Stock (bills without GRN)
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {years ? (
        <ItemYearsBody
          data={yData}
          by={by}
          byLabel={byLabel}
          show={show}
          setShow={(v) => {
            setShow(v);
            setPage(1);
          }}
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
            <span className="stat-label">{by === "item" ? "Items Bought" : `${byLabel} Lines`}</span>
            <span className="stat-value">{s.items.toLocaleString("en-IN")}</span>
            <span className="stat-note">{earlier ? `${s.new} new this period` : "in these dates"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Purchase Value ₹ (before GST)</span>
            <span className="stat-value">{rupees(s.value)}</span>
            <span className="stat-note">{notes ? "net of returns" : "debit notes left out"}</span>
          </div>
          {earlier && (
            <div className="stat">
              <span className="stat-label">Compared With {earlier}</span>
              <span className="stat-value">{s.change === null ? "—" : signed(s.change)}</span>
              <span className="stat-note">value {rupees(s.prev_value)}</span>
            </div>
          )}
          {earlier && (
            <div className="stat warn">
              <span className="stat-label">Rates Up</span>
              <span className="stat-value">{plural(s.up, "item", "items")}</span>
              <span className="stat-note">{s.up_names.join(", ") || "none"}</span>
            </div>
          )}
          {earlier && (
            <div className="stat">
              <span className="stat-label">Rates Down</span>
              <span className="stat-value rate-down">{plural(s.down, "item", "items")}</span>
              <span className="stat-note">{s.down_names.join(", ") || "none"}</span>
            </div>
          )}
          <div className="stat">
            <span className="stat-label">Top 3 Lines</span>
            <span className="stat-value">{s.top3}%</span>
            <span className="stat-note">of the value</span>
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
                    <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the bills" : "Show the bills"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                      {folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {folds.is(r.key) && <Bills companyId={companyId} url={`${base}?${filters}&lines=${encodeURIComponent(r.key)}`} cols={cols} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0 ? `Total: ${plural(data.count, "line", "lines")}` : c.key === "value" ? rupees(data.totals.value) : ""}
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
                  <th className="num">Value ₹</th>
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
                    <td className="small">No rate moved by more than 5%.</td>
                  </tr>
                )}
                {s.watch.map((w) => (
                  <tr key={`${w.kind}-${w.name}`}>
                    <td className="nowrap">
                      <span className={w.kind === "down" ? "rate-down" : "rate-up"}>
                        {w.kind === "spread" ? `Rates differ ${w.change}%` : `Rate ${w.kind} ${w.change.replace("-", "")}%`}
                      </span>
                    </td>
                    <td>{w.name}</td>
                    <td className="small">{w.note}</td>
                  </tr>
                ))}
                {by === "item" && s.single_supplier > 0 && (
                  <tr>
                    <td className="nowrap">
                      <span className="pill warn">One supplier</span>
                    </td>
                    <td>
                      {s.single_supplier} of {s.items} items
                    </td>
                    <td className="small">bought from a single supplier in these dates</td>
                  </tr>
                )}
              </tbody>
            </table>
            <p className="small">Rates that moved more than 5% from the earlier period, or differ more than 5% between bills in these dates.</p>
          </Section>
        </div>
      )}
        </>
      )}
      <p className="small no-print">
        One line per item (or per item group, brand or HSN with "Group By"). Quantity is in the unit on the bill; an item billed in two units gives two lines. "Avg Rate" is value divided by quantity, with the lowest and highest bill rate under it.
        "Less Debit Notes" takes returns off. "Compare With" picks the period of the same length just before, the same dates last year, the same dates of each of the last 2 to 5 years (a column per year; "Year Columns Show" picks value, quantity or average rate), or none. Click ▸ to see the bills of a line; click the item code to open the item. Rates and values
        are before GST. Supplementary bills (rate revisions) add to the value, not the quantity.
      </p>
    </section>
  );
}
