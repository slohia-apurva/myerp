import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { BatchLink } from "./BatchLink";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { useScheduleEmail } from "./ReportSchedules";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";
import { FoldAll, useOpenRows } from "./FoldAll";

/** Reports › Sales › Registers › Sales Returns and Credit Notes (Sidharth, 2026-12-16, preview
 * mockups/sales-returns-credit-notes/1). */

type Note = {
  key: string;
  id: number;
  number: string;
  date: string;
  status: string;
  customer: string;
  gstin: string;
  customer_ref: string;
  invoice_id: number;
  invoice: string;
  invoice_date: string;
  salesman: string;
  kind: string;
  kind_name: string;
  reason_name: string;
  transporter: string;
  irn: "" | "ok" | "missing";
  irn_label: string;
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  gst: string;
  total: string;
  cost: string;
  back_qty: string | null;
  back_unit: string;
};
type Group = { key: string; name: string; notes: number; qty: string; taxable: string; gst: string; total: string; cost: string };
type Row = Note | Group;
type Line = {
  item_id: number;
  code: string;
  item: string;
  batch_id: number | null;
  batch: string;
  bin: string;
  qty: string;
  unit: string;
  rate: string;
  new_rate: string | null;
  taxable: string;
  gst_rate: string;
  gst: string;
  cost: string;
  bags: string[];
};
type Watch = { kind: string; label: string; ref_kind: string; ref_id: number | null; ref: string; text: string };
type Summary = {
  notes: number;
  customers: number;
  taxable: string;
  gst: string;
  total: string;
  cost: string;
  back_qty: string | null;
  kinds: { goods_back: number; goods_kept: number; rate: number };
  sold: string;
  share: string | null;
  share_before: string | null;
  no_irn: number;
  by_reason: { name: string; notes: number; taxable: string }[];
  by_customer: { name: string; notes: number; total: string; share: string | null }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  customers: Pick[];
  salesmen: Pick[];
  reasons: Pick[];
  by: string;
  summary: Summary;
  totals: Record<string, string | number>;
};

const KINDS = [
  { value: "all", label: "All credit notes" },
  { value: "goods_back", label: "Goods come back" },
  { value: "goods_kept", label: "Goods not coming back" },
  { value: "rate", label: "Rate Difference" },
];
const GROUPS = [
  { value: "note", label: "Note" },
  { value: "customer", label: "Customer" },
  { value: "reason", label: "Reason" },
  { value: "item", label: "Item" },
  { value: "salesman", label: "Salesman" },
  { value: "month", label: "Month" },
];
const IRN_PILL: Record<string, string> = { ok: "on", missing: "solid-bad", "": "" };
const WATCH_PILL: Record<string, string> = { high: "warn", irn: "solid-bad", transit: "warn", item: "info" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const lastMonthStart = () => {
  const d = new Date();
  return iso(new Date(d.getFullYear(), d.getMonth() - 1, 1));
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const blank = (v: string | null | undefined) => (v === null || v === undefined || v === "" || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const num = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const gstOf = (n: Note) => (Number(n.igst) ? "IGST" : Number(n.cgst) ? "CGST + SGST" : "");
const pct = (v: string | null) => (v === null ? "–" : `${Number(v).toFixed(2)}%`);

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

/** The lines of one credit note as rows of the main table, each figure under its own column
 * heading (Sidharth, 2026-12-16: fold-outs line up with the headings above). */
function LinesRows({ url, columns }: { url: string; columns: ReportColumn<Row>[] }) {
  const [data, setData] = useState<Line[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ lines: Line[] }>(url).then((d) => setData(d.lines), setError);
  }, [url]);
  if (data === null || error)
    return (
      <tr className="note-fold last">
        <td className="no-print" />
        <td colSpan={columns.length}>{error ? <ErrorNote error={error} /> : <span className="small">Loading…</span>}</td>
      </tr>
    );
  const cellOf = (key: string, x: Line): React.ReactNode => {
    switch (key) {
      case "number":
        return (
          <>
            <Link href={`#/items?view=${x.item_id}`}>{x.code}</Link> {x.item}
          </>
        );
      case "customer":
        return x.batch || x.bin ? (
          <>
            {x.batch && (
              <>
                Batch <BatchLink id={x.batch_id} number={x.batch} />
              </>
            )}
            {x.bin && <div className="small">Back into {x.bin}</div>}
          </>
        ) : (
          ""
        );
      case "invoice":
        return x.bags.length ? <span className="small">Bags {x.bags.join(", ")}</span> : "";
      case "kind":
        return (
          <span className="nowrap">
            {num(x.qty)} {x.unit} × {x.new_rate === null ? x.rate : `less ${x.rate} (now ${x.new_rate})`}
          </span>
        );
      case "taxable":
        return rupees(x.taxable);
      case "gst":
        return (
          <>
            {blank(x.gst)}
            <div className="small">{x.gst_rate}%</div>
          </>
        );
      case "total":
        return rupees((Number(x.taxable) + Number(x.gst)).toFixed(2));
      case "cost":
        return blank(x.cost);
      default:
        return "";
    }
  };
  return (
    <>
      {data.map((x, i) => (
        <tr key={i} className={`note-fold${i === data.length - 1 ? " last" : ""}`}>
          <td className="no-print" />
          {columns.map((c) => (
            <td key={c.key} className={c.num ? "num" : c.key === "number" ? "fold-indent" : undefined}>
              {cellOf(c.key, x)}
            </td>
          ))}
        </tr>
      ))}
    </>
  );
}

/** Reports › Sales › Registers › Sales Returns and Credit Notes: every credit note to customers,
 * why it was given, the GST it takes back and the goods that came back. */
export function SalesReturnsCreditNotesPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SalesNotes.from", lastMonthStart());
  const [to, setTo] = useKept("SalesNotes.to", today());
  const [kind, setKind] = useKept("SalesNotes.kind", "all");
  const [reason, setReason] = useKept("SalesNotes.reason", "");
  const [customer, setCustomer] = useKept("SalesNotes.customer", "");
  const [salesman, setSalesman] = useKept("SalesNotes.salesman", "");
  const [branch, setBranch] = useKept("SalesNotes.branch", "");
  const [by, setBy] = useKept("SalesNotes.by", "note");
  const [cancelled, setCancelled] = useKept("SalesNotes.cancelled", false);
  const [page, setPage] = useKept("SalesNotes.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const fits = !!data && data.by === by;
  const rows = fits ? data.results : [];
  const lines = by === "note";

  const doc = useCallback((k: string, id: number) => `#/companies/${companyId}/${k}?view=${id}`, [companyId]);

  const noteColumns: ReportColumn<Row>[] = useMemo(() => {
    const N = (r: Row) => r as Note;
    return [
      { key: "date", label: "Date", fixed: true, nowrap: true, cell: (r) => dmy(N(r).date), text: (r) => dmy(N(r).date) },
      {
        key: "number",
        label: "Credit Note",
        standard: true,
        search: "number_text",
        cell: (r) => (
          <>
            <Link href={doc("credit-notes", N(r).id)}>{N(r).number}</Link>
            {N(r).status === "cancelled" && <span className="pill bad">Cancelled</span>}
            {N(r).customer_ref && <div className="small">Customer ref {N(r).customer_ref}</div>}
          </>
        ),
        text: (r) => [N(r).number, N(r).status === "cancelled" && "Cancelled", N(r).customer_ref].filter(Boolean).join(" · "),
      },
      {
        key: "customer",
        label: "Customer · GSTIN",
        standard: true,
        search: "customer_text",
        cell: (r) => (
          <>
            {N(r).customer}
            {N(r).gstin && <div className="small">{N(r).gstin}</div>}
          </>
        ),
        text: (r) => [N(r).customer, N(r).gstin].filter(Boolean).join(" · "),
      },
      {
        key: "invoice",
        label: "Against Invoice",
        standard: true,
        search: "invoice_text",
        cell: (r) => (
          <>
            <Link href={doc("sales-invoices", N(r).invoice_id)}>{N(r).invoice}</Link>
            <div className="small">{[dmy(N(r).invoice_date), N(r).salesman].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => [N(r).invoice, dmy(N(r).invoice_date), N(r).salesman].filter(Boolean).join(" · "),
      },
      {
        key: "kind",
        label: "Kind · Reason",
        standard: true,
        search: "kind_text",
        cell: (r) => (
          <>
            {N(r).kind_name}
            <div className="small">{[N(r).reason_name, N(r).transporter].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => [N(r).kind_name, N(r).reason_name, N(r).transporter].filter(Boolean).join(": "),
      },
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(N(r).taxable), text: (r) => rupees(N(r).taxable) },
      {
        key: "gst",
        label: "GST ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {blank(N(r).gst)}
            <div className="small">{gstOf(N(r))}</div>
          </>
        ),
        text: (r) => blank(N(r).gst),
      },
      { key: "total", label: "Total ₹", standard: true, num: true, cell: (r) => <strong>{rupees(N(r).total)}</strong>, text: (r) => rupees(N(r).total) },
      {
        key: "cost",
        label: "Goods Back at Cost ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            {blank(N(r).cost)}
            {N(r).back_qty !== null && (
              <div className="small">
                {num(N(r).back_qty as string)} {N(r).back_unit}
              </div>
            )}
          </>
        ),
        text: (r) => blank(N(r).cost),
      },
      {
        key: "irn",
        label: "E-invoice",
        standard: true,
        search: "irn_text",
        cell: (r) => (N(r).irn ? <span className={`pill ${IRN_PILL[N(r).irn]}`}>{N(r).irn_label}</span> : <span className="small">{N(r).irn_label}</span>),
        text: (r) => N(r).irn_label,
      },
    ];
  }, [doc]);
  const groupColumns: ReportColumn<Row>[] = useMemo(() => {
    const G = (r: Row) => r as Group;
    const name = GROUPS.find((g) => g.value === by)?.label ?? "Name";
    const cols: ReportColumn<Row>[] = [
      { key: "name", label: name, fixed: true, cell: (r) => G(r).name, text: (r) => G(r).name },
      { key: "notes", label: "Notes", standard: true, num: true, cell: (r) => G(r).notes, text: (r) => String(G(r).notes) },
    ];
    if (by === "item") cols.push({ key: "qty", label: "Qty", standard: true, num: true, sort: false, cell: (r) => G(r).qty, text: (r) => G(r).qty });
    return [
      ...cols,
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(G(r).taxable), text: (r) => rupees(G(r).taxable) },
      { key: "gst", label: "GST ₹", standard: true, num: true, cell: (r) => blank(G(r).gst), text: (r) => blank(G(r).gst) },
      { key: "total", label: "Total ₹", standard: true, num: true, cell: (r) => <strong>{rupees(G(r).total)}</strong>, text: (r) => rupees(G(r).total) },
      { key: "cost", label: "Goods Back at Cost ₹", standard: true, num: true, cell: (r) => blank(G(r).cost), text: (r) => blank(G(r).cost) },
    ];
  }, [by]);
  const noteCols = useColumns<Row>("sales-returns-credit-notes", noteColumns);
  const groupCols = useColumns<Row>("sales-returns-credit-notes-grouped", groupColumns);
  const columns = lines ? noteCols : groupCols;
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("SalesNotes", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(lines ? values.slice(1) : values), [onSearch, lines]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("kind", kind);
    q.set("by", by);
    if (reason) q.set("reason", reason);
    if (customer) q.set("customer", customer);
    if (salesman) q.set("salesman", salesman);
    if (branch) q.set("branch", branch);
    if (cancelled) q.set("cancelled", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, kind, by, reason, customer, salesman, branch, cancelled, columns.sort, searches]);
  const base = `v1/companies/${companyId}/sales-returns-credit-notes/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Sales Returns and Credit Notes";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (t: Report["totals"]): Record<string, string> => ({
    taxable: rupees(String(t.taxable)),
    gst: blank(String(t.gst)),
    total: rupees(String(t.total)),
    cost: blank(String(t.cost)),
    notes: String(t.lines),
  });
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = totalOf(d.totals);
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : (t[c.key] ?? ""))));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  // "Schedule Email…": these filters, for a period that moves with each mail.
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = {};
    for (const k of ["branch", "kind", "reason", "customer", "salesman", "by", "cancelled", "sort"]) {
      const v = new URLSearchParams(filters).get(k);
      if (v) q[k] = v;
    }
    return q;
  }, [filters]);
  const nameOf = (list: Pick[] | undefined, id: string) => (list ?? []).find((x) => String(x.id) === id)?.name;
  const schedule = useScheduleEmail({
    report: "sales-returns-credit-notes",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [
      KINDS.find((k) => k.value === kind)?.label ?? "All credit notes",
      reason ? nameOf(data?.reasons, reason) : "",
      customer ? `Customer: ${nameOf(data?.customers, customer) ?? ""}` : "",
      salesman ? `Salesman: ${nameOf(data?.salesmen, salesman) ?? ""}` : "",
      branch ? nameOf(data?.branches, branch) : "",
      `One line per ${(GROUPS.find((g) => g.value === by)?.label ?? "note").toLowerCase()}`,
    ]
      .filter(Boolean)
      .join(" · "),
  });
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
    if (i === 0) return `Total: ${plural(Number(data.totals.lines), "credit note", "credit notes")}`;
    return totalOf(data.totals)[c.key] ?? "";
  };
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every credit note to customers in the period, why it was given, the GST it takes back and the goods that came back.`}
        actions={
          <>
            <ActionsMenu items={[...menu, schedule.item]} />
            {schedule.panel}
          </>
        }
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
            Kind
            <Combobox ariaLabel="Kind" options={KINDS} value={kind} onChange={(v) => change(setKind)(v || "all")} />
          </label>
          <label>
            Reason
            <Combobox ariaLabel="Reason" options={options(data?.reasons)} value={reason} empty="All reasons" onChange={change(setReason)} />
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
            Group By
            <Combobox ariaLabel="Group By" options={GROUPS} value={by} onChange={(v) => change(setBy)(v || "note")} />
          </label>
          <label className="check">
            <input type="checkbox" checked={cancelled} onChange={(e) => change(setCancelled)(e.target.checked)} /> Show Cancelled
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Credit Notes</span>
            <span className="stat-value">{s.notes.toLocaleString("en-IN")}</span>
            <span className="stat-note">{plural(s.customers, "customer", "customers")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Taxable ₹</span>
            <span className="stat-value">{rupees(s.taxable)}</span>
            <span className="stat-note">
              {s.kinds.goods_back} returns · {s.kinds.goods_kept} not back · {s.kinds.rate} rate
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">GST Taken Back ₹</span>
            <span className="stat-value">{rupees(s.gst)}</span>
            <span className="stat-note">output tax lowered</span>
          </div>
          <div className="stat">
            <span className="stat-label">Goods Back at Cost ₹</span>
            <span className="stat-value">{rupees(s.cost)}</span>
            <span className="stat-note">into stock{s.back_qty ? `, ${s.back_qty}` : ""}</span>
          </div>
          <div className={`stat ${s.share !== null && s.share_before !== null && Number(s.share) > Number(s.share_before) ? "warn" : ""}`}>
            <span className="stat-label">Returns % of Sales</span>
            <span className="stat-value">{pct(s.share)}</span>
            <span className="stat-note">
              of ₹{rupees(s.sold)} sold{s.share_before !== null ? ` · was ${pct(s.share_before)}` : ""}
            </span>
          </div>
          <div className={`stat ${s.no_irn ? "bad" : ""}`}>
            <span className="stat-label">No IRN</span>
            <span className={`stat-value ${s.no_irn ? "bad" : ""}`}>{s.no_irn}</span>
            <span className="stat-note">{s.no_irn ? "registered customers, e-invoice due" : "every e-invoice made"}</span>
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
                  <FoldAll onExpand={() => folds.all(rows.map((r) => r.key))} onCollapse={folds.none} />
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No credit note in these dates."}
                </td>
              </tr>
            )}
            {rows.map((r) => (
              <Fragment key={r.key}>
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  {lines && (
                    <td className="no-print">
                      <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the lines" : "Show the lines"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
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
                {lines && folds.is(r.key) && <LinesRows url={`${base}?lines=${(r as Note).id}`} columns={shown} />}
              </Fragment>
            ))}
            {fits && rows.length > 0 && (
              <tr className="report-total">
                {lines && <td className="no-print" />}
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : i === 0 ? "nowrap" : undefined}>
                    {totalCell(c, i)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun={lines ? "notes" : "rows"} onPage={setPage} />
      {s && (
        <div className="tds-boxes three">
          <Section title="By Kind and Reason">
            <table className="report">
              <thead>
                <tr>
                  <th>Reason</th>
                  <th className="num">Notes</th>
                  <th className="num">Taxable ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_reason.length === 0 && (
                  <tr>
                    <td colSpan={3} className="small">
                      No credit note in these dates.
                    </td>
                  </tr>
                )}
                {s.by_reason.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.notes}</td>
                    <td className="num">{rupees(x.taxable)}</td>
                  </tr>
                ))}
                {s.by_reason.length > 0 && (
                  <tr className="report-total">
                    <td>Total</td>
                    <td className="num">{s.notes}</td>
                    <td className="num">{rupees(s.taxable)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </Section>
          <Section title="By Customer">
            <table className="report">
              <thead>
                <tr>
                  <th>Customer</th>
                  <th className="num">Notes</th>
                  <th className="num">Credit ₹</th>
                  <th className="num">% of Their Sales</th>
                </tr>
              </thead>
              <tbody>
                {s.by_customer.length === 0 && (
                  <tr>
                    <td colSpan={4} className="small">
                      No credit note in these dates.
                    </td>
                  </tr>
                )}
                {s.by_customer.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.notes}</td>
                    <td className="num">{rupees(x.total)}</td>
                    <td className={`num ${x.share !== null && Number(x.share) > 5 ? "rate-short" : ""}`}>{pct(x.share)}</td>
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
                  <tr key={`${w.kind}-${w.ref_id ?? i}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td className="small">
                      {w.ref_id ? <Link href={doc(w.ref_kind, w.ref_id)}>{w.ref}</Link> : w.ref && <strong>{w.ref}</strong>} {w.text}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        Lists every submitted credit note dated in the period, of its three kinds: goods come back (with the batch, bin and bags they went back into, and their cost), goods not coming back, and rate
        difference. "Against Invoice" opens the invoice and shows its salesman; the reason names the transporter for "Damaged in transit". "Goods Back at Cost" is the stock value that came back.
        "Returns % of Sales" compares the credit with the sales invoiced in the same dates (and the same days last year). Group By: Note, Customer, Reason, Item, Salesman or Month. Click ▸ to see a
        note's lines.
      </p>
    </section>
  );
}
