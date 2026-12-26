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
import { makeSalesInvoice } from "./SalesInvoices";

/** Reports › Sales › Orders and Despatch › Order, Delivery and Bill Match (Sidharth, 2026-12-16, preview
 * mockups/order-delivery-bill-match/1: fold-out lines sit under the main column headings). */

type Row = {
  key: string;
  id: number;
  note_id: number;
  number: string;
  date: string;
  customer: string;
  order_id: number;
  order: string;
  item_id: number;
  code: string;
  item: string;
  unit: string;
  ordered: string;
  delivered: string;
  billed: string;
  gap: string;
  gap_value: string;
  match: string;
  match_label: string;
  why: string;
  invoice: number | null;
  invoice_number: string;
  draft: number | null;
};
type Trail = { kind: "order" | "pick" | "note" | "invoice"; page: string; id: number; number: string; date: string | null; what: string; qty: string; unit: string; rate: string | null };
type Summary = {
  lines: number;
  matched: number;
  not_billed: number;
  not_billed_value: string;
  less: number;
  less_value: string;
  rate: number;
  rate_value: string;
  short: number;
  by_customer: { id: number; name: string; lines: number; not_billed: string; less: string }[];
  watch: { kind: string; label: string; note: string }[];
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & { company_name: string; branches: Pick[]; customers: Pick[]; summary: Summary; totals: { gap_value: string } };

const SHOWS = [
  { value: "gaps", label: "Gaps only" },
  { value: "all", label: "All lines" },
];
const MATCHES = [
  { value: "not_billed", label: "Not billed" },
  { value: "billed_less", label: "Billed less" },
  { value: "billed_more", label: "Billed more" },
  { value: "rate_differs", label: "Rate differs" },
  { value: "short_sent", label: "Short sent" },
  { value: "matched", label: "Matched" },
];
const MATCH_PILL: Record<string, string> = { not_billed: "warn", billed_less: "bad", billed_more: "bad", rate_differs: "warn", short_sent: "warn", matched: "on" };
const WATCH_PILL: Record<string, string> = { old: "solid-bad", rate: "warn", less: "warn", more: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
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

/** The order → pick list → delivery note → invoice trail of one line, as rows of the main table: each quantity under
 * Ordered, Delivered or Billed, and each rate under Item (Sidharth, 2026-12-16). */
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
        <td colSpan={columns.length} className="fold-indent small">
          {error ? <ErrorNote error={error} /> : "Loading…"}
        </td>
      </tr>
    );
  const column: Record<string, string> = { order: "ordered", pick: "delivered", note: "delivered", invoice: "billed" };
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
      case "item":
        return x.rate ? <span className="small">Rate ₹{rupees(x.rate)}</span> : <span className="small">Picked</span>;
      default:
        return key === column[x.kind] ? num(x.qty) : "";
    }
  };
  return (
    <>
      {lines.map((x, i) => (
        <tr key={`${x.kind}-${x.id}-${i}`} className={`note-fold${i === lines.length - 1 ? " last" : ""}`}>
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

/** Reports › Sales › Order, Delivery and Bill Match: each delivery note line against its order and its invoice. */
export function OrderDeliveryBillMatchPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("DeliveryMatch.from", monthStart());
  const [to, setTo] = useKept("DeliveryMatch.to", today());
  const [show, setShow] = useKept("DeliveryMatch.show", "gaps");
  const [match, setMatch] = useKept("DeliveryMatch.match", "");
  const [customer, setCustomer] = useKept("DeliveryMatch.customer", "");
  const [branch, setBranch] = useKept("DeliveryMatch.branch", "");
  const [page, setPage] = useKept("DeliveryMatch.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const base = `#/companies/${companyId}`;

  const action = useCallback(
    (r: Row): React.ReactNode => {
      if (r.match === "not_billed")
        return (
          <button
            type="button"
            className="secondary"
            title={r.draft ? "A draft invoice is already saved: open it to finish and Submit" : undefined}
            onClick={() => makeSalesInvoice(companyId, r.note_id).catch(setError)}
          >
            {r.draft ? "Open Saved Draft" : "Make Invoice"}
          </button>
        );
      if (r.invoice && r.match !== "matched" && r.match !== "short_sent")
        return (
          <button type="button" className="secondary" onClick={() => openTab(`${base}/sales-invoices?view=${r.invoice}`)}>
            Open Invoice
          </button>
        );
      return r.why ? <span className="small">Why Not Sent: {r.why}</span> : "";
    },
    [base, companyId],
  );

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "number",
        label: "Delivery Note · Date",
        fixed: true,
        search: "number",
        cell: (r) => (
          <>
            <Link href={`${base}/delivery-notes?view=${r.note_id}`}>{r.number}</Link>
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
      { key: "ordered", label: "Ordered", standard: true, num: true, cell: (r) => num(r.ordered), text: (r) => num(r.ordered) },
      { key: "delivered", label: "Delivered", standard: true, num: true, cell: (r) => `${num(r.delivered)} ${r.unit}`, text: (r) => `${num(r.delivered)} ${r.unit}` },
      { key: "billed", label: "Billed", standard: true, num: true, cell: (r) => num(r.billed), text: (r) => num(r.billed) },
      { key: "gap", label: "Gap", standard: true, num: true, cell: (r) => (r.gap ? <b>{`${num(r.gap)} ${r.unit}`}</b> : "—"), text: (r) => (r.gap ? `${num(r.gap)} ${r.unit}` : "") },
      { key: "gap_value", label: "Gap Value ₹", standard: true, num: true, cell: (r) => (r.gap_value ? rupees(r.gap_value) : "—"), text: (r) => (r.gap_value ? rupees(r.gap_value) : "") },
      { key: "match", label: "Match", standard: true, search: "match_text", cell: (r) => <span className={`pill ${MATCH_PILL[r.match] ?? ""}`}>{r.match_label}</span>, text: (r) => r.match_label },
      { key: "action", label: "Action", standard: true, sort: false, cell: action, text: (r) => (r.why ? `Why Not Sent: ${r.why}` : "") },
      {
        key: "order",
        label: "Sales Order",
        search: "order_text",
        cell: (r) => <Link href={`${base}/sales-orders?view=${r.order_id}`}>{r.order}</Link>,
        text: (r) => r.order,
      },
      {
        key: "invoice_number",
        label: "Invoice No",
        sort: false,
        cell: (r) => (r.invoice ? <Link href={`${base}/sales-invoices?view=${r.invoice}`}>{r.invoice_number}</Link> : ""),
        text: (r) => r.invoice_number,
      },
    ],
    [base, action],
  );
  const columns = useColumns<Row>("order-delivery-bill-match", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("DeliveryMatch", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("show", show);
    if (match) q.set("match", match);
    if (customer) q.set("customer", customer);
    if (branch) q.set("branch", branch);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, show, match, customer, branch, columns.sort, searches]);
  const url = `v1/companies/${companyId}/order-delivery-bill-match/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "Order, Delivery and Bill Match";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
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
  const cols = shown.length + 1;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: each delivery note line against its order and its invoice: what was ordered, sent and billed, and any gap in qty or value.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            DN Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Show
            <Combobox ariaLabel="Show" options={SHOWS} value={show} onChange={(v) => change(setShow)(v || "gaps")} />
          </label>
          <label>
            Match
            <Combobox ariaLabel="Match" options={MATCHES} value={match} empty="Any" onChange={change(setMatch)} />
          </label>
          <label>
            Customer
            <Combobox ariaLabel="Customer" options={options(data?.customers)} value={customer} empty="All customers" onChange={change(setCustomer)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">DN Lines</span>
            <span className="stat-value">{s.lines.toLocaleString("en-IN")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Matched</span>
            <span className="stat-value">{s.matched.toLocaleString("en-IN")}</span>
            <span className="stat-note">ordered = sent = billed</span>
          </div>
          <div className={`stat ${s.not_billed ? "warn" : ""}`}>
            <span className="stat-label">Not Billed</span>
            <span className="stat-value">{s.not_billed}</span>
            <span className="stat-note">₹{rupees(s.not_billed_value)}</span>
          </div>
          <div className={`stat ${s.less ? "bad" : ""}`}>
            <span className="stat-label">Billed Less</span>
            <span className="stat-value">{s.less}</span>
            <span className="stat-note">₹{rupees(s.less_value)}</span>
          </div>
          <div className={`stat ${s.rate ? "warn" : ""}`}>
            <span className="stat-label">Rate Differs</span>
            <span className="stat-value">{s.rate}</span>
            <span className="stat-note">₹{rupees(s.rate_value)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Short Sent</span>
            <span className="stat-value">{s.short}</span>
            <span className="stat-note">with Why Not Sent</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick" data-title="Delivery Lines">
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
                  {Object.values(searches).some(Boolean)
                    ? "Nothing matches the column searches."
                    : show === "gaps"
                      ? "No gaps: every delivery note line in these dates is billed as sent."
                      : "No delivery notes in these dates."}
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
                      aria-label={folds.is(r.key) ? "Hide the order, pick list, note and invoices" : "Show the order, pick list, note and invoices"}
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
                    {i === 0 ? `Total: ${plural(data.count, "line", "lines")}` : c.key === "gap_value" ? rupees(data.totals.gap_value) : ""}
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
          <Section title="By Customer">
            <table className="report">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th className="num">Lines</th>
                  <th className="num">Not Billed ₹</th>
                  <th className="num">Billed Less ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_customer.length === 0 && (
                  <tr>
                    <td colSpan={4} className="small">
                      No gaps in these dates.
                    </td>
                  </tr>
                )}
                {s.by_customer.map((x) => (
                  <tr key={x.id}>
                    <td>{x.name}</td>
                    <td className="num">{x.lines}</td>
                    <td className="num">{Number(x.not_billed) ? rupees(x.not_billed) : ""}</td>
                    <td className="num">{Number(x.less) ? rupees(x.less) : ""}</td>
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
        The purchase side's Order, Receipt and Bill Match, for sales: one row per line of the submitted delivery notes dated in the period, Bill and Hold and Goods Stay in Place notes included. Billed
        = quantity on submitted invoices made from that note line; Gap = sent − billed, valued at the note's rate. "Make Invoice" says "Open Saved Draft" when a draft invoice is already saved. ▸ shows
        the order, pick list, note and invoices under the line, each quantity under its own heading and each rate under Item.
      </p>
    </section>
  );
}
