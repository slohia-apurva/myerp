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

/** Reports › Sales › Item-wise › Rate Variance (Sidharth, 2026-12-16, preview mockups/sales-rate-variance/1:
 * fold-out lines sit under the main column headings). */

type Row = {
  key: string;
  kind: "invoice" | "note";
  id: number;
  number: string;
  date: string;
  customer: string;
  salesman: string;
  item_id: number;
  code: string;
  item: string;
  qty: string;
  unit: string;
  list: string;
  rate: string;
  diff: string;
  pct: string | null;
  given: string;
  how: string;
};
type Trail = { kind: "order" | "invoice"; id: number; number: string; date: string | null; qty: string; unit: string; rate: string | null; note: string };
type Summary = {
  below: number;
  lines: number;
  given: string;
  typed: number;
  notes: number;
  notes_total: string;
  above: number;
  discount: string | null;
  by_salesman: { name: string; lines: number; given: string; share: string | null }[];
  by_customer: { id: number; name: string; lines: number; given: string }[];
  watch: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & { company_name: string; branches: Pick[]; groups: Pick[]; customers: Pick[]; salesmen: Pick[]; summary: Summary; totals: { given: string } };

const COMPARES = [
  { value: "list", label: "Price list on the day" },
  { value: "last", label: "Last rate to this customer" },
];
const HOW_PILL: Record<string, string> = { Typed: "warn", "Below last rate": "warn", "Rate credit note": "solid-bad" };
const WATCH_PILL: Record<string, string> = { notes: "solid-bad", noprice: "warn", expired: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const qtyText = (q: string, unit: string) => (q === "" ? "" : `${Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 })} ${unit}`);
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const docPage = (kind: string) => (kind === "note" ? "credit-notes" : kind === "order" ? "sales-orders" : "sales-invoices");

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

/** The order and the last rates to this customer, as rows of the main table (Sidharth, 2026-12-16). */
function TrailRows({ companyId, url, columns }: { companyId: number; url: string; columns: ReportColumn<Row>[] }) {
  const [lines, setLines] = useState<Trail[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Trail[] }>(url).then((d) => setLines(d.results), setError);
  }, [url]);
  if (lines === null || error)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length}>{error ? <ErrorNote error={error} /> : <span className="small">Loading…</span>}</td>
      </tr>
    );
  const cellOf = (key: string, x: Trail): React.ReactNode => {
    switch (key) {
      case "date":
        return x.date ? dmy(x.date) : <span className="small">Order</span>;
      case "number":
        return <Link href={`#/companies/${companyId}/${docPage(x.kind)}?view=${x.id}`}>{x.number}</Link>;
      case "item":
        return <span className="small">{x.kind === "order" ? `Rate from: ${x.note}` : x.note}</span>;
      case "qty":
        return qtyText(x.qty, x.unit);
      case "rate":
        return x.rate ?? "";
      default:
        return "";
    }
  };
  const all = lines.length === 1 ? [...lines, null] : lines;
  return (
    <>
      {all.map((x, i) =>
        x === null ? (
          <tr key="none" className="note-fold last">
            <td className="no-print" />
            <td colSpan={columns.length} className="fold-indent small">
              No earlier sale of this item to this customer.
            </td>
          </tr>
        ) : (
          <tr key={`${x.kind}-${x.id}-${i}`} className={`note-fold${i === all.length - 1 ? " last" : ""}`}>
            <td className="no-print" />
            {columns.map((c, k) => (
              <td key={c.key} className={c.num ? "num" : k === 0 ? "fold-indent" : undefined}>
                {cellOf(c.key, x)}
              </td>
            ))}
          </tr>
        ),
      )}
    </>
  );
}

/** Reports › Sales › Item-wise › Rate Variance: every sale below the price list or party price, and every
 * rate-difference credit note, with what it gave away. */
export function SalesRateVariancePage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SalesRateVariance.from", monthStart());
  const [to, setTo] = useKept("SalesRateVariance.to", today());
  const [compare, setCompare] = useKept("SalesRateVariance.compare", "list");
  const [customer, setCustomer] = useKept("SalesRateVariance.customer", "");
  const [salesman, setSalesman] = useKept("SalesRateVariance.salesman", "");
  const [group, setGroup] = useKept("SalesRateVariance.group", "");
  const [branch, setBranch] = useKept("SalesRateVariance.branch", "");
  const [notes, setNotes] = useKept("SalesRateVariance.notes", true);
  const [page, setPage] = useKept("SalesRateVariance.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      { key: "date", label: "Date", fixed: true, nowrap: true, search: "date_text", cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      {
        key: "number",
        label: "Invoice / Credit Note",
        standard: true,
        search: "number",
        cell: (r) => <Link href={`#/companies/${companyId}/${docPage(r.kind)}?view=${r.id}`}>{r.number}</Link>,
        text: (r) => r.number,
      },
      { key: "customer", label: "Customer", standard: true, search: "customer_text", cell: (r) => r.customer, text: (r) => r.customer },
      { key: "salesman", label: "Salesman", standard: true, search: "salesman_text", cell: (r) => r.salesman || "—", text: (r) => r.salesman },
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
      { key: "qty", label: "Qty", standard: true, num: true, cell: (r) => qtyText(r.qty, r.unit), text: (r) => qtyText(r.qty, r.unit) },
      { key: "list", label: "List Rate ₹", standard: true, num: true, cell: (r) => rupees(r.list), text: (r) => rupees(r.list) },
      { key: "rate", label: "Sold At ₹", standard: true, num: true, cell: (r) => rupees(r.rate), text: (r) => rupees(r.rate) },
      { key: "diff", label: "Diff ₹", standard: true, num: true, cell: (r) => <span className="late">{rupees(r.diff)}</span>, text: (r) => rupees(r.diff) },
      { key: "pct", label: "Diff %", standard: true, num: true, cell: (r) => <span className="late">{r.pct === null ? "" : `${r.pct}%`}</span>, text: (r) => (r.pct === null ? "" : `${r.pct}%`) },
      { key: "given", label: "Given Away ₹", standard: true, num: true, cell: (r) => <b className="late">{rupees(r.given)}</b>, text: (r) => rupees(r.given) },
      { key: "how", label: "How", standard: true, sort: false, cell: (r) => <span className={`pill ${HOW_PILL[r.how] ?? ""}`}>{r.how}</span>, text: (r) => r.how },
    ],
    [companyId],
  );
  const columns = useColumns<Row>("sales-rate-variance", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SalesRateVariance", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (customer) q.set("customer", customer);
    if (salesman) q.set("salesman", salesman);
    if (group) q.set("group", group);
    if (branch) q.set("branch", branch);
    q.set("notes", notes ? "1" : "0");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, compare, customer, salesman, group, branch, notes, columns.sort, searches]);
  const base = `v1/companies/${companyId}/sales-rate-variance/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Rate Variance";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : c.key === "given" ? rupees(d.totals.given) : "")));
    return [{ title: "Sales Rate Variance", columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem("Sales Rate Variance", scope, load, setError),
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
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every sale made below the price list or party price, and every rate-difference credit note, with what it gave away.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Compare With
            <Combobox ariaLabel="Compare With" options={COMPARES} value={compare} onChange={(v) => change(setCompare)(v || "list")} />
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
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Include Rate Credit Notes
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Lines Below {compare === "last" ? "Last Rate" : "List"}</span>
            <span className="stat-value">{s.below.toLocaleString("en-IN")}</span>
            <span className="stat-note">of {plural(s.lines, "invoice line", "invoice lines")}</span>
          </div>
          <div className={`stat ${Number(s.given) > 0 ? "bad" : ""}`}>
            <span className="stat-label">Given Away ₹</span>
            <span className="stat-value">{rupees(s.given)}</span>
            <span className="stat-note">list − sold × qty</span>
          </div>
          <div className={`stat ${s.typed ? "warn" : ""}`}>
            <span className="stat-label">Typed Rates</span>
            <span className="stat-value">{s.typed}</span>
            <span className="stat-note">no locked price</span>
          </div>
          <div className={`stat ${s.notes ? "warn" : ""}`}>
            <span className="stat-label">Rate Credit Notes</span>
            <span className="stat-value">{s.notes}</span>
            <span className="stat-note">₹{rupees(s.notes_total)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Above {compare === "last" ? "Last Rate" : "List"}</span>
            <span className="stat-value">{s.above}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Avg Discount</span>
            <span className="stat-value">{s.discount === null ? "—" : `${s.discount}%`}</span>
            <span className="stat-note">on lines below</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick" data-title="Sold Below List">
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No sale below list in these dates."}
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
                      aria-label={folds.is(r.key) ? "Hide the rate trail" : "Show the rate trail"}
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
                {folds.is(r.key) && <TrailRows companyId={companyId} url={`${base}?${filters}&trail=${encodeURIComponent(r.key)}`} columns={shown} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0 ? `Total: ${plural(data.count, "line", "lines")}` : c.key === "given" ? rupees(data.totals.given) : ""}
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
          <Section title="By Salesman">
            <table className="report">
              <thead>
                <tr>
                  <th>Salesman</th>
                  <th className="num">Lines</th>
                  <th className="num">Given Away ₹</th>
                  <th className="num">% of Their Sales</th>
                </tr>
              </thead>
              <tbody>
                {s.by_salesman.length === 0 && (
                  <tr>
                    <td colSpan={4} className="small">
                      Nothing given away.
                    </td>
                  </tr>
                )}
                {s.by_salesman.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.lines}</td>
                    <td className="num">{rupees(x.given)}</td>
                    <td className="num">{x.share === null ? "" : `${x.share}%`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
          <Section title="By Customer">
            <table className="report">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th className="num">Lines</th>
                  <th className="num">Given Away ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_customer.length === 0 && (
                  <tr>
                    <td colSpan={3} className="small">
                      Nothing given away.
                    </td>
                  </tr>
                )}
                {s.by_customer.map((x) => (
                  <tr key={x.id}>
                    <td>{x.name}</td>
                    <td className="num">{x.lines}</td>
                    <td className="num">{rupees(x.given)}</td>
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
        Order rates from a party price or price list are locked (no override), so a sale goes below list only where no price was found and the rate was typed, or by a rate-difference credit note
        afterwards. "Compare With" "Price list on the day" takes, for a typed rate, what the customer's price list gave on the invoice date; "Last rate to this customer" compares with the customer's
        previous sale of the item. Given away = (list rate − rate sold at) × qty in the invoice's unit; a rate credit note gives away its taxable value. Click ▸ on a line to see its order (and where
        its rate came from) and the last 3 rates to this customer, each under its own heading.
      </p>
    </section>
  );
}
