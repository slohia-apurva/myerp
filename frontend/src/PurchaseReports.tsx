import { useCallback, useEffect, useMemo, useState } from "react";
import { api, download, API_ROOT } from "./api";
import { Chevron, PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns, type Column } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { useScheduleEmail } from "./ReportSchedules";
import { Pager, type Paged } from "./Pager";
import { EntryLink, dmy, qty, rupees } from "./Reports";

/** Reports › Purchase (Sidharth, 2026-11-27, previews mockups/purchase-reports/1 and 4). */

type PendingOrder = {
  id: number;
  number: string;
  date: string;
  supplier: string;
  expected: string | null;
  late: number;
  purchaser: string;
  branch: string;
  lines: number;
  value: string;
  pending: string;
  status: string;
};
type Totals = { orders: number; lines: number; value: string; pending: string };
type Report<T> = Paged<T> & { company_name: string; branches: { id: number; name: string }[]; totals: Totals };

/** 1 April of this financial year. */
export function yearStart(): string {
  const d = new Date();
  const y = d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1;
  return `${y}-04-01`;
}
const today = () => new Date().toISOString().slice(0, 10);

/** A column of a report: what the screen shows and, for Print, PDF and Excel, its text. */
export type ReportColumn<T> = Column<T> & { text: (row: T) => string };

/** The columns' search boxes, sent to the server once typing stops; a new search goes back to page 1. */
export function useServerSearch<T>(name: string, shown: ReportColumn<T>[], setPage: (p: number) => void) {
  const [searches, setSearches] = useKept<Record<string, string>>(`${name}.searches`, {});
  const [typed, setTyped] = useState<Record<string, string>>(searches);
  useEffect(() => {
    if (JSON.stringify(typed) === JSON.stringify(searches)) return;
    const wait = setTimeout(() => {
      setSearches(typed);
      setPage(1);
    }, 300);
    return () => clearTimeout(wait);
  }, [typed, searches]);
  const onSearch = useCallback(
    (values: string[]) => {
      const next: Record<string, string> = {};
      shown.forEach((c, i) => {
        if (c.search && values[i]?.trim()) next[c.search] = values[i].trim();
      });
      setTyped((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
    },
    [shown],
  );
  // Only this screen's own search names go to the server: a search kept from before a column's
  // search was renamed must never land on a filter of the same name.
  const names = useMemo(() => new Set(shown.map((c) => c.search).filter(Boolean)), [shown]);
  const current = useMemo(() => Object.fromEntries(Object.entries(searches).filter(([k]) => names.has(k))), [searches, names]);
  return { searches: current, onSearch };
}

/** "Export to Excel": the same sheets as Print and PDF, as an Excel file. */
export function excelItem(title: string, scope: string, load: () => Promise<PrintSheet["sheets"]>, onError: (e: unknown) => void): MenuItem {
  return {
    label: "Export to Excel",
    onClick: () => {
      const stem = `${title}-${today()}`.toLowerCase().replace(/[^a-z0-9]+/g, "-");
      load()
        .then((sheets) => download("v1/print/xlsx/", { title, scope, sheets }, `${stem}.xlsx`))
        .catch(onError);
    },
  };
}

/** Reports › Purchase › Pending Purchase Orders: submitted orders with goods still to come, one
 * row per order; 25 a page, searched and sorted on the server. */
export function PendingPurchaseOrdersPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("PendingPOs.from", yearStart());
  const [to, setTo] = useKept("PendingPOs.to", today());
  const [branch, setBranch] = useKept("PendingPOs.branch", "");
  const [late, setLate] = useKept("PendingPOs.late", false);
  const [page, setPage] = useKept("PendingPOs.page", 1);
  const [data, setData] = useState<Report<PendingOrder> | null>(null);
  const [error, setError] = useState<unknown>("");

  const all: ReportColumn<PendingOrder>[] = useMemo(
    () => [
      {
        key: "number",
        label: "PO No",
        fixed: true,
        search: "number",
        cell: (r) => <EntryLink companyId={companyId} entry={{ type: "purchase_order", type_label: "Purchase Order", id: r.id, number: r.number, page: "purchase-orders" }} />,
        text: (r) => r.number,
      },
      { key: "date", label: "PO Date", standard: true, search: "date", cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      { key: "supplier", label: "Supplier", standard: true, search: "supplier", cell: (r) => r.supplier, text: (r) => r.supplier },
      { key: "expected", label: "Expected Delivery", standard: true, search: "expected", cell: (r) => dmy(r.expected), text: (r) => dmy(r.expected) },
      {
        key: "late",
        label: "Days Late",
        standard: true,
        num: true,
        cell: (r) => (r.late ? <span className="late">{r.late}</span> : ""),
        text: (r) => (r.late ? String(r.late) : ""),
      },
      { key: "purchaser", label: "Purchaser", standard: true, search: "purchaser", cell: (r) => r.purchaser, text: (r) => r.purchaser },
      { key: "branch", label: "Branch", standard: true, search: "branch_name", cell: (r) => r.branch, text: (r) => r.branch },
      { key: "lines", label: "Lines Pending", standard: true, num: true, cell: (r) => r.lines, text: (r) => String(r.lines) },
      { key: "value", label: "Order Value ₹", standard: true, num: true, cell: (r) => rupees(r.value), text: (r) => rupees(r.value) },
      { key: "pending", label: "Pending Value ₹", standard: true, num: true, cell: (r) => rupees(r.pending), text: (r) => rupees(r.pending) },
      {
        key: "status",
        label: "Status",
        standard: true,
        search: "status",
        cell: (r) => <span className={`pill ${r.status === "Ordered" ? "on" : "warn"}`}>{r.status}</span>,
        text: (r) => r.status,
      },
    ],
    [companyId],
  );
  const columns = useColumns<PendingOrder>("pending-purchase-orders", all);
  const shown = columns.shown as ReportColumn<PendingOrder>[];
  const { searches, onSearch } = useServerSearch("PendingPOs", shown, setPage);

  const query = useCallback(
    (more: Record<string, string>) => {
      const q = new URLSearchParams(more);
      if (from) q.set("from", from);
      if (to) q.set("to", to);
      if (branch) q.set("branch", branch);
      if (late) q.set("late", "1");
      if (columns.sort) q.set("sort", columns.sort);
      Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
      return `v1/companies/${companyId}/pending-purchase-orders/?${q}`;
    },
    [companyId, from, to, branch, late, columns.sort, searches],
  );
  useEffect(() => {
    setError("");
    api<Report<PendingOrder>>(query({ page: String(page) })).then(setData, setError);
  }, [query, page]);

  const title = "Pending Purchase Orders";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const scope = [data?.company_name, branchName, `PO dates ${dmy(from) || "start"} to ${dmy(to) || "today"}`, late ? "Late deliveries only" : ""]
    .filter(Boolean)
    .join(" · ");
  // Print, PDF and Excel take every row, not just this page.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report<PendingOrder>>(query({ all: "1" }));
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = d.totals;
    const totals: Record<string, string> = { number: "Total", lines: String(t.lines), value: rupees(t.value), pending: rupees(t.pending) };
    rows.push(shown.map((c) => totals[c.key] ?? ""));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [query, shown]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);

  const totals = data?.totals;
  const totalCell = (key: string) =>
    key === "number" ? "Total" : key === "date" ? `${totals?.orders.toLocaleString("en-IN")} ${totals?.orders === 1 ? "order" : "orders"}` : key === "lines" ? totals?.lines : key === "value" ? rupees(totals?.value ?? "0") : key === "pending" ? rupees(totals?.pending ?? "0") : "";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: submitted orders with goods still to come, one line per order. Closed lines are left out.`}
        actions={printing.menu([columns.item, ...printing.items, excel])}
      />
      {printing.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            PO Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => { setFrom(e.target.value); setPage(1); }} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => { setTo(e.target.value); setPage(1); }} />
          </label>
          <label>
            Branch
            <Combobox
              ariaLabel="Branch"
              options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))}
              value={branch}
              empty="All branches"
              onChange={(v) => { setBranch(v); setPage(1); }}
            />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={late} onChange={(e) => { setLate(e.target.checked); setPage(1); }} /> Late Deliveries Only
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      <table className="report pick" data-title={title}>
        <thead>
          <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
          <tr>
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
              <td colSpan={shown.length} className="small">
                {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No orders are waiting for goods."}
              </td>
            </tr>
          )}
          {data?.results.map((r) => (
            <tr key={r.id}>
              {shown.map((c) => (
                <td key={c.key} className={c.num ? "num" : undefined}>
                  {c.cell(r)}
                </td>
              ))}
            </tr>
          ))}
          {data && data.results.length > 0 && (
            <tr className="report-total">
              {shown.map((c) => (
                <td key={c.key} className={c.num ? "num" : undefined}>
                  {totalCell(c.key)}
                </td>
              ))}
            </tr>
          )}
        </tbody>
      </table>
      <Pager data={data} noun="orders" onPage={setPage} />
      <p className="small no-print">
        Click a PO number to open the order. Days Late counts from the Expected Delivery date to today. Pending Value is the quantity still to come at the order rate, before GST. The totals cover every page.
      </p>
    </section>
  );
}

type TrackerLine = {
  id: number;
  order: number;
  number: string;
  date: string;
  supplier: string;
  expected: string | null;
  late: boolean;
  item_code: string;
  item_name: string;
  unit: string;
  ordered: string;
  received: string;
  balance: string;
  grn: string;
  grn_id: number | null;
  billed: string;
  status: string;
  rate: string;
  pending: string;
  purchaser: string;
  branch: string;
  reason: string;
};

const LINES = [
  { value: "pending", label: "Pending only" },
  { value: "received", label: "Received" },
  { value: "all", label: "All" },
];
const STATUS_PILL: Record<string, string> = { Pending: "on", "Part received": "warn", Received: "", Closed: "" };

/** Reports › Purchase › Procurement Tracker: every order line with what was ordered, received and
 * billed, and what is still to come (Sidharth, 2026-11-27, preview mockups/purchase-reports/2). */
export function ProcurementTrackerPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("Tracker.from", yearStart());
  const [to, setTo] = useKept("Tracker.to", today());
  const [branch, setBranch] = useKept("Tracker.branch", "");
  const [lines, setLines] = useKept("Tracker.lines", "pending");
  const [page, setPage] = useKept("Tracker.page", 1);
  const [data, setData] = useState<Report<TrackerLine> | null>(null);
  const [error, setError] = useState<unknown>("");

  const all: ReportColumn<TrackerLine>[] = useMemo(() => {
    const plain = (key: keyof TrackerLine, label: string, search?: string, standard = true): ReportColumn<TrackerLine> => ({
      key,
      label,
      standard,
      search,
      cell: (r) => String(r[key] ?? ""),
      text: (r) => String(r[key] ?? ""),
    });
    const number = (key: "ordered" | "received" | "balance" | "billed", label: string): ReportColumn<TrackerLine> => ({
      key,
      label,
      standard: true,
      num: true,
      cell: (r) => qty(r[key]),
      text: (r) => qty(r[key]),
    });
    return [
      { ...plain("supplier", "Supplier", "supplier"), fixed: true },
      {
        key: "number",
        label: "PO No",
        fixed: true,
        search: "number",
        cell: (r) => <EntryLink companyId={companyId} entry={{ type: "purchase_order", type_label: "Purchase Order", id: r.order, number: r.number, page: "purchase-orders" }} />,
        text: (r) => r.number,
      },
      { key: "date", label: "PO Date", standard: true, search: "date", cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      {
        key: "expected",
        label: "Expected Delivery",
        standard: true,
        search: "expected",
        cell: (r) => (r.late ? <span className="late" title="Late: goods still to come">{dmy(r.expected)}</span> : dmy(r.expected)),
        text: (r) => dmy(r.expected),
      },
      plain("item_code", "Item Code", "item_code"),
      plain("item_name", "Item Name", "item_name"),
      plain("unit", "Unit", "unit"),
      number("ordered", "Qty Ordered"),
      number("received", "Qty Received"),
      number("balance", "Balance"),
      {
        key: "grn",
        label: "GRN No",
        standard: true,
        search: "grn",
        cell: (r) => (r.grn_id ? <EntryLink companyId={companyId} entry={{ type: "goods_receipt", type_label: "Goods Receipt", id: r.grn_id, number: r.grn, page: "goods-receipts" }} /> : ""),
        text: (r) => r.grn,
      },
      number("billed", "Qty Billed"),
      {
        key: "status",
        label: "Status",
        standard: true,
        search: "status",
        cell: (r) => <span className={`pill ${STATUS_PILL[r.status] ?? ""}`}>{r.status}</span>,
        text: (r) => r.status,
      },
      { key: "rate", label: "Rate ₹", num: true, cell: (r) => rupees(r.rate), text: (r) => rupees(r.rate) },
      { key: "pending", label: "Pending Value ₹", num: true, cell: (r) => rupees(r.pending), text: (r) => rupees(r.pending) },
      plain("purchaser", "Purchaser", "purchaser", false),
      plain("branch", "Branch", "branch_name", false),
      plain("reason", "Closed Reason", "reason", false),
    ];
  }, [companyId]);
  const columns = useColumns<TrackerLine>("procurement-tracker", all);
  const shown = columns.shown as ReportColumn<TrackerLine>[];
  const { searches, onSearch } = useServerSearch("Tracker", shown, setPage);

  const query = useCallback(
    (more: Record<string, string>) => {
      const q = new URLSearchParams(more);
      if (from) q.set("from", from);
      if (to) q.set("to", to);
      if (branch) q.set("branch", branch);
      q.set("lines", lines);
      if (columns.sort) q.set("sort", columns.sort);
      Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
      return `v1/companies/${companyId}/procurement-tracker/?${q}`;
    },
    [companyId, from, to, branch, lines, columns.sort, searches],
  );
  useEffect(() => {
    setError("");
    api<Report<TrackerLine>>(query({ page: String(page) })).then(setData, setError);
  }, [query, page]);

  const title = "Procurement Tracker";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const linesName = LINES.find((l) => l.value === lines)?.label;
  const scope = [data?.company_name, branchName, `PO dates ${dmy(from) || "start"} to ${dmy(to) || "today"}`, `Lines: ${linesName}`].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report<TrackerLine>>(query({ all: "1" }));
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [query, shown]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every order line with what was ordered, received and billed, and what is still to come.`}
        actions={printing.menu([columns.item, ...printing.items, excel])}
      />
      {printing.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            PO Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => { setFrom(e.target.value); setPage(1); }} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => { setTo(e.target.value); setPage(1); }} />
          </label>
          <label>
            Branch
            <Combobox
              ariaLabel="Branch"
              options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))}
              value={branch}
              empty="All branches"
              onChange={(v) => { setBranch(v); setPage(1); }}
            />
          </label>
          <label>
            Lines
            <Combobox ariaLabel="Lines" options={LINES} value={lines} onChange={(v) => { setLines(v || "pending"); setPage(1); }} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      <table className="report pick tracker" data-title={title}>
        <thead>
          <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
          <tr>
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
              <td colSpan={shown.length} className="small">
                {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : lines === "pending" ? "No order lines are waiting for goods." : "No order lines in these dates."}
              </td>
            </tr>
          )}
          {data?.results.map((r) => (
            <tr key={r.id}>
              {shown.map((c) => (
                <td key={c.key} className={c.num ? "num" : undefined}>
                  {c.cell(r)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <Pager data={data} noun="lines" onPage={setPage} />
      <p className="small no-print">
        "Lines" picks "Pending only" (goods still to come), "Received" (received in full or closed) or "All". A late Expected Delivery shows in red. Click a PO or GRN number to open it; GRN No is the latest receipt against the line. "Choose Columns…" in Actions adds Rate, Pending Value, Purchaser, Branch and Closed Reason.
      </p>
    </section>
  );
}

type RegisterRow = {
  id: number;
  doc: "bill" | "debit_note";
  number: string;
  date: string;
  supplier: string;
  gstin: string;
  bill_no: string;
  bill_date: string | null;
  type: string;
  branch: string;
  term: string;
  due: string | null;
  rate: string | null;
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  round_off: string;
  total: string;
  tds: string;
  /** Reverse charge: the GST columns are the tax we pay ourselves, not on the supplier's bill. */
  reverse_charge?: boolean;
};
type RegisterTotals = Record<"taxable" | "cgst" | "sgst" | "igst" | "round_off" | "total" | "tds", string> & { bills: number; debit_notes: number };
type RateSum = { rate: string; taxable: string; cgst: string; sgst: string; igst: string };
type Register = Paged<RegisterRow> & {
  company_name: string;
  branches: { id: number; name: string }[];
  totals: RegisterTotals;
  by_rate: RateSum[];
};

const BILL_TYPES = [
  { value: "grn", label: "Against GRN" },
  { value: "service", label: "Service Invoice" },
  { value: "direct", label: "Without GRN (goods not in stock)" },
  { value: "supplementary", label: "Supplementary" },
];
const TYPE_PILL: Record<string, string> = { "Against GRN": "on", "Service Invoice": "", "Without GRN": "", Supplementary: "warn", "Debit Note": "bad" };
const MONEY_COLUMNS: [keyof RegisterTotals & keyof RegisterRow, string, boolean][] = [
  ["taxable", "Taxable ₹", true],
  ["cgst", "CGST ₹", true],
  ["sgst", "SGST ₹", true],
  ["igst", "IGST ₹", true],
  ["round_off", "Round Off ₹", false],
  ["total", "Bill Total ₹", true],
  ["tds", "TDS ₹", true],
];
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

/** Reports › Purchase › Purchase Register: every submitted purchase bill in the period with its GST
 * and TDS, debit notes as minus when ticked (Sidharth, 2026-11-30, previews mockups/purchase-register/1
 * and 2). 25 a page, searched and sorted on the server; the print is the coloured PDF. */
export function PurchaseRegisterPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("PurchaseRegister.from", monthStart());
  const [to, setTo] = useKept("PurchaseRegister.to", today());
  const [branch, setBranch] = useKept("PurchaseRegister.branch", "");
  const [kind, setKind] = useKept("PurchaseRegister.kind", "");
  const [notes, setNotes] = useKept("PurchaseRegister.notes", true);
  const [split, setSplit] = useKept("PurchaseRegister.split", false);
  const [rcm, setRcm] = useKept("PurchaseRegister.rcm", false);
  const [page, setPage] = useKept("PurchaseRegister.page", 1);
  const [data, setData] = useState<Register | null>(null);
  const [error, setError] = useState<unknown>("");

  const all: ReportColumn<RegisterRow>[] = useMemo(() => {
    const blank = (v: string) => (Number(v) === 0 ? "" : rupees(v));
    const list: ReportColumn<RegisterRow>[] = [
      {
        key: "number",
        label: "Entry No",
        fixed: true,
        search: "number",
        nowrap: true,
        cell: (r) => (
          <EntryLink
            companyId={companyId}
            entry={
              r.doc === "bill"
                ? { type: "purchase_invoice", type_label: "Purchase Invoice", id: r.id, number: r.number, page: "purchase-invoices" }
                : { type: "debit_note", type_label: "Debit Note", id: r.id, number: r.number, page: "debit-notes" }
            }
          />
        ),
        text: (r) => r.number,
      },
      { key: "date", label: "Posting Date", standard: true, search: "date", nowrap: true, cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      { key: "supplier", label: "Supplier", standard: true, search: "supplier", cell: (r) => r.supplier, text: (r) => r.supplier },
      { key: "gstin", label: "Supplier GSTIN", standard: true, search: "gstin", nowrap: true, cell: (r) => r.gstin, text: (r) => r.gstin },
      { key: "bill_no", label: "Bill No", standard: true, search: "bill_no", nowrap: true, cell: (r) => r.bill_no, text: (r) => r.bill_no },
      { key: "bill_date", label: "Bill Date", standard: true, search: "bill_date", nowrap: true, cell: (r) => dmy(r.bill_date), text: (r) => dmy(r.bill_date) },
      {
        key: "type",
        label: "Bill Type",
        standard: true,
        search: "type",
        cell: (r) => <span className={`pill ${TYPE_PILL[r.type] ?? ""}`}>{r.type}</span>,
        text: (r) => r.type,
      },
      {
        key: "rcm",
        label: "Reverse Charge",
        standard: true,
        cell: (r) => (r.reverse_charge ? <span className="pill warn" title="The GST columns are the tax we pay ourselves">RCM</span> : ""),
        text: (r) => (r.reverse_charge ? "Yes" : ""),
      },
      { key: "branch", label: "Branch", search: "branch_name", cell: (r) => r.branch, text: (r) => r.branch },
      { key: "term", label: "Credit Term", search: "term", cell: (r) => r.term, text: (r) => r.term },
      { key: "due", label: "Due Date", nowrap: true, cell: (r) => dmy(r.due), text: (r) => dmy(r.due) },
      { key: "rate", label: "GST %", standard: true, num: true, cell: (r) => (r.rate === null ? "" : `${r.rate}%`), text: (r) => (r.rate === null ? "" : `${r.rate}%`) },
    ];
    for (const [key, label, standard] of MONEY_COLUMNS) {
      list.push({ key, label, standard, num: true, cell: (r) => blank(r[key] as string), text: (r) => blank(r[key] as string) });
    }
    return list;
  }, [companyId]);
  const columns = useColumns<RegisterRow>("purchase-register", all);
  // "GST %" shows only with "One Line per GST Rate".
  const shown = (columns.shown as ReportColumn<RegisterRow>[]).filter((c) => split || c.key !== "rate");
  const { searches, onSearch } = useServerSearch("PurchaseRegister", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    if (branch) q.set("branch", branch);
    if (kind) q.set("kind", kind);
    if (notes) q.set("debit_notes", "1");
    if (split) q.set("split", "1");
    if (rcm) q.set("rcm", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, branch, kind, notes, split, rcm, columns.sort, searches]);
  const base = `v1/companies/${companyId}/purchase-register/`;
  useEffect(() => {
    setError("");
    api<Register>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Purchase Register";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const scope = [data?.company_name, branchName, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  // Excel takes every row in the chosen columns; Print and PDF are the coloured print.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Register>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = d.totals;
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : c.key in t && c.num ? rupees(String(t[c.key as keyof RegisterTotals])) : "")));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  // "Schedule Email…": these filters, for a period that moves with each mail (Sidharth, 2026-12-06).
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = {};
    for (const k of ["branch", "kind", "debit_notes", "split", "rcm", "sort"]) {
      const v = new URLSearchParams(filters).get(k);
      if (v) q[k] = v;
    }
    return q;
  }, [filters]);
  const schedule = useScheduleEmail({
    report: "purchase-register",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [branchName ?? "All branches", kind ? `Type: ${kind}` : "All bill types", notes ? "Debit notes included" : "", rcm ? "Reverse charge only" : "", split ? "One line per GST rate" : ""]
      .filter(Boolean)
      .join(" · "),
  });

  const t = data?.totals;
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const totalCell = (c: ReportColumn<RegisterRow>, i: number) => {
    if (!t) return "";
    if (i === 0) return "Total";
    if (i === 1) return `${plural(t.bills, "bill", "bills")}${t.debit_notes ? `, ${plural(t.debit_notes, "debit note", "debit notes")}` : ""}`;
    return c.num && c.key in t ? rupees(String(t[c.key as keyof RegisterTotals])) : "";
  };
  const gst = t ? (Number(t.cgst) + Number(t.sgst) + Number(t.igst)).toFixed(2) : "0";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every submitted purchase bill in the period, with its GST and TDS. Cancelled bills are left out.`}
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
            Posting Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Branch
            <Combobox
              ariaLabel="Branch"
              options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))}
              value={branch}
              empty="All branches"
              onChange={change(setBranch)}
            />
          </label>
          <label>
            Bill Type
            <Combobox ariaLabel="Bill Type" options={BILL_TYPES} value={kind} empty="All bills" onChange={change(setKind)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Include Debit Notes
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={split} onChange={(e) => change(setSplit)(e.target.checked)} /> One Line per GST Rate
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={rcm} onChange={(e) => change(setRcm)(e.target.checked)} /> Reverse Charge Only
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Bills</span>
            <span className="stat-value">{t.bills.toLocaleString("en-IN")}</span>
            {t.debit_notes > 0 && <span className="stat-note">{plural(t.debit_notes, "debit note", "debit notes")}</span>}
          </div>
          <div className="stat">
            <span className="stat-label">Taxable Value ₹</span>
            <span className="stat-value">{rupees(t.taxable)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">CGST + SGST ₹</span>
            <span className="stat-value">{rupees((Number(t.cgst) + Number(t.sgst)).toFixed(2))}</span>
          </div>
          <div className="stat">
            <span className="stat-label">IGST ₹</span>
            <span className="stat-value">{rupees(t.igst)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Bill Total ₹</span>
            <span className="stat-value">{rupees(t.total)}</span>
            <span className="stat-note">GST {rupees(gst)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">TDS Deducted ₹</span>
            <span className="stat-value">{rupees(t.tds)}</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
      <table className="report pick register" data-title={title}>
        <thead>
          <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
          <tr>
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
              <td colSpan={shown.length} className="small">
                {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No submitted bills in these dates."}
              </td>
            </tr>
          )}
          {data?.results.map((r, n) => (
            <tr key={`${r.doc}-${r.id}-${r.rate ?? ""}-${n}`} className={r.doc === "debit_note" ? "minus" : undefined}>
              {shown.map((c) => (
                <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                  {c.cell(r)}
                </td>
              ))}
            </tr>
          ))}
          {data && data.results.length > 0 && (
            <tr className="report-total">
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
      <Pager data={data} noun={split ? "lines" : "entries"} onPage={setPage} />
      {data && data.by_rate.length > 0 && (
        <Section title="By GST Rate">
          <table className="report rate-box">
            <thead>
              <tr>
                <th>GST Rate</th>
                <th className="num">Taxable ₹</th>
                <th className="num">CGST ₹</th>
                <th className="num">SGST ₹</th>
                <th className="num">IGST ₹</th>
              </tr>
            </thead>
            <tbody>
              {data.by_rate.map((r) => (
                <tr key={r.rate}>
                  <td>{r.rate}%</td>
                  <td className="num">{rupees(r.taxable)}</td>
                  <td className="num">{rupees(r.cgst)}</td>
                  <td className="num">{rupees(r.sgst)}</td>
                  <td className="num">{rupees(r.igst)}</td>
                </tr>
              ))}
              {t && (
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{rupees(t.taxable)}</td>
                  <td className="num">{rupees(t.cgst)}</td>
                  <td className="num">{rupees(t.sgst)}</td>
                  <td className="num">{rupees(t.igst)}</td>
                </tr>
              )}
            </tbody>
          </table>
        </Section>
      )}
      <p className="small no-print">
        Click an entry number to open the bill or debit note. With "Include Debit Notes" ticked, debit notes show in red as minus, so the totals are the net purchases for the period, as GSTR-2B shows them. "One Line per GST Rate" splits a bill
        that carries two rates into one line per rate; its round off and TDS stay on the first line. The totals and the "By GST Rate" box cover every page.
      </p>
    </section>
  );
}

type ExpenseBill = { id: number; number: string; date: string | null; supplier: string; what: string; taxable: string; amount: string };
type ExpenseRow = {
  kind: "purchase_invoice" | "sales_invoice";
  kind_label: string;
  id: number;
  number: string;
  party: string;
  date: string | null;
  value: string;
  bills: ExpenseBill[];
  expenses: string;
  share: string;
  with_expenses: string;
};
type ExpenseReport = Paged<ExpenseRow> & {
  company_name: string;
  ledgers: { id: number; name: string }[];
  totals: { bills: number; value: string; expense_bills: number; expenses: string; share: string };
  unlinked: { count: number; amount: string; bills: ExpenseBill[] } | null;
};
const EXPENSE_KINDS = [
  { value: "purchase", label: "Purchase Invoices" },
  { value: "sales", label: "Sales Invoices" },
];
const EXPENSE_HEADS = ["Kind", "Bill", "Date", "Party", "Bill Value ₹", "Expense Bills", "Expenses ₹", "% of Bill", "Value With Expenses ₹"];
const pct = (v: string) => (v === "" ? "" : `${Number(v).toFixed(1)}%`);

/** Reports › Purchase › Expenses Against Bills (Sidharth, 2026-12-01, preview
 * mockups/expense-tracking/3): one row per submitted purchase or sales bill dated in the period
 * that has expense bills against it (ExpenseAgainst.tsx); the arrow opens them. 25 a page; the
 * totals cover every page. "Value With Expenses" is a guide for purchases only: the books and
 * stock values stay as posted. Served by buying/expense_against.py. */
export function ExpensesAgainstBillsPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("ExpensesAgainst.from", monthStart());
  const [to, setTo] = useKept("ExpensesAgainst.to", today());
  const [kind, setKind] = useKept("ExpensesAgainst.kind", "");
  const [ledger, setLedger] = useKept("ExpensesAgainst.ledger", "");
  const [q, setQ] = useKept("ExpensesAgainst.q", "");
  const [typed, setTyped] = useState(q);
  const [unlinked, setUnlinked] = useKept("ExpensesAgainst.unlinked", true);
  const [page, setPage] = useKept("ExpensesAgainst.page", 1);
  const [open, setOpen] = useKept<string[]>("ExpensesAgainst.open", []);
  const [data, setData] = useState<ExpenseReport | null>(null);
  const [error, setError] = useState<unknown>("");

  useEffect(() => {
    if (typed === q) return;
    const wait = setTimeout(() => {
      setQ(typed);
      setPage(1);
    }, 300);
    return () => clearTimeout(wait);
  }, [typed, q]);
  const filters = useMemo(() => {
    const p = new URLSearchParams();
    if (from) p.set("from", from);
    if (to) p.set("to", to);
    if (kind) p.set("kind", kind);
    if (ledger) p.set("ledger", ledger);
    if (q) p.set("q", q);
    if (unlinked) p.set("unlinked", "1");
    return p.toString();
  }, [from, to, kind, ledger, q, unlinked]);
  const base = `v1/companies/${companyId}/expenses-against-bills/`;
  useEffect(() => {
    setError("");
    api<ExpenseReport>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Expenses Against Bills";
  const ledgerName = data?.ledgers.find((l) => String(l.id) === ledger)?.name;
  const scope = [data?.company_name, ledgerName, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  // Print, PDF and Excel: every bill with its expense bills under it.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<ExpenseReport>(`${base}?${filters}&all=1`);
    const rows: string[][] = [];
    const under = (b: ExpenseBill) => ["", `   ${b.number}`, dmy(b.date), `${b.supplier}${b.what ? ` · ${b.what}` : ""}`, "", "", rupees(b.amount), "", ""];
    for (const r of d.results) {
      rows.push([r.kind === "purchase_invoice" ? "Purchase" : "Sales", r.number, dmy(r.date), r.party, rupees(r.value), String(r.bills.length), rupees(r.expenses), pct(r.share), r.with_expenses ? rupees(r.with_expenses) : ""]);
      r.bills.forEach((b) => rows.push(under(b)));
    }
    if (d.unlinked?.count) {
      rows.push(["", "Not linked to any bill", "", "", "", String(d.unlinked.count), rupees(d.unlinked.amount), "", ""]);
      d.unlinked.bills.forEach((b) => rows.push(under({ ...b, amount: b.taxable })));
    }
    const t = d.totals;
    rows.push(["Total", "", "", "", rupees(t.value), String(t.expense_bills), rupees(t.expenses), pct(t.share), ""]);
    return [{ title, columns: EXPENSE_HEADS, rows, text: [0, 1, 2, 3], right: EXPENSE_HEADS.map((_, i) => i >= 4) }];
  }, [base, filters]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);

  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const toggle = (key: string) => setOpen(open.includes(key) ? open.filter((k) => k !== key) : [...open, key]);
  const link = (page: string, id: number, number: string) => (
    <EntryLink companyId={companyId} entry={{ type: page, type_label: "", id, number, page }} />
  );
  const subRows = (key: string, bills: ExpenseBill[], amountOf: (b: ExpenseBill) => string) =>
    open.includes(key)
      ? bills.map((b) => (
          <tr key={`${key}-${b.id}`} className="report-l2 sub">
            <td />
            <td />
            <td className="nowrap">{link("purchase-invoices", b.id, b.number)}</td>
            <td className="nowrap">{dmy(b.date)}</td>
            <td>
              {b.supplier}
              {b.what && <span className="small"> · {b.what}</span>}
            </td>
            <td />
            <td />
            <td className="num">{rupees(amountOf(b))}</td>
            <td />
            <td />
          </tr>
        ))
      : [];
  const t = data?.totals;
  const loose = data?.unlinked;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: freight, loading, clearing and other expense bills tracked against the purchase or sales bill they were spent for. For tracking only.`}
        actions={printing.menu([...printing.items, excel])}
      />
      {printing.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Bill Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Bills
            <Combobox ariaLabel="Bills" options={EXPENSE_KINDS} value={kind} empty="Purchase and Sales" onChange={change(setKind)} />
          </label>
          <label>
            Expense Ledger
            <Combobox
              ariaLabel="Expense Ledger"
              options={(data?.ledgers ?? []).map((l) => ({ value: String(l.id), label: l.name }))}
              value={ledger}
              empty="All expense ledgers"
              onChange={change(setLedger)}
            />
          </label>
          <label>
            Search
            <input value={typed} placeholder="Bill no or party" onChange={(e) => setTyped(e.target.value)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={unlinked} onChange={(e) => change(setUnlinked)(e.target.checked)} /> Show Expense Bills Not Linked to Any Bill
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Bills With Expenses</span>
            <span className="stat-value">{t.bills.toLocaleString("en-IN")}</span>
            <span className="stat-note">{plural(t.expense_bills, "expense bill", "expense bills")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Bill Value ₹</span>
            <span className="stat-value">{rupees(t.value)}</span>
            <span className="stat-note">before GST</span>
          </div>
          <div className="stat">
            <span className="stat-label">Expenses ₹</span>
            <span className="stat-value">{rupees(t.expenses)}</span>
            {t.share && <span className="stat-note">{pct(t.share)} of the bills</span>}
          </div>
          {loose && (
            <div className="stat">
              <span className="stat-label">Not Linked ₹</span>
              <span className="stat-value">{rupees(loose.amount)}</span>
              <span className="stat-note">{plural(loose.count, "expense bill", "expense bills")}</span>
            </div>
          )}
        </div>
      )}
      <div className="report-scroll">
        <table className="report expense-report" data-title={title}>
          <thead>
            <tr>
              <th className="no-print" />
              <th>Kind</th>
              <th>Bill</th>
              <th>Date</th>
              <th>Party</th>
              <th className="num">Bill Value ₹</th>
              <th className="num">Expense Bills</th>
              <th className="num">Expenses ₹</th>
              <th className="num">% of Bill</th>
              <th className="num">Value With Expenses ₹</th>
            </tr>
          </thead>
          <tbody>
            {data && data.results.length === 0 && !loose?.count && (
              <tr>
                <td colSpan={10} className="small">
                  No expense bills against bills dated in this period.
                </td>
              </tr>
            )}
            {data?.results.flatMap((r) => {
              const key = `${r.kind}-${r.id}`;
              return [
                <tr key={key} className="report-l1">
                  <td className="no-print">
                    <button type="button" className="link quiet fold-arrow" aria-expanded={open.includes(key)} onClick={() => toggle(key)}>
                      <Chevron open={open.includes(key)} />
                    </button>
                  </td>
                  <td>{r.kind === "purchase_invoice" ? "Purchase" : "Sales"}</td>
                  <td className="nowrap">{link(r.kind === "purchase_invoice" ? "purchase-invoices" : "sales-invoices", r.id, r.number)}</td>
                  <td className="nowrap">{dmy(r.date)}</td>
                  <td>{r.party}</td>
                  <td className="num">{rupees(r.value)}</td>
                  <td className="num">{r.bills.length}</td>
                  <td className="num">{rupees(r.expenses)}</td>
                  <td className="num">{pct(r.share)}</td>
                  <td className="num">{r.with_expenses ? rupees(r.with_expenses) : "—"}</td>
                </tr>,
                ...subRows(key, r.bills, (b) => b.amount),
              ];
            })}
            {loose && loose.count > 0 && (!data || data.page === data.pages) && [
              <tr key="unlinked" className="report-l1">
                <td className="no-print">
                  <button type="button" className="link quiet fold-arrow" aria-expanded={open.includes("unlinked")} onClick={() => toggle("unlinked")}>
                    <Chevron open={open.includes("unlinked")} />
                  </button>
                </td>
                <td colSpan={5}>
                  <i>Not linked to any bill</i>
                  {loose.count > loose.bills.length && <span className="small"> (the first {loose.bills.length} shown)</span>}
                </td>
                <td className="num">{loose.count}</td>
                <td className="num">{rupees(loose.amount)}</td>
                <td />
                <td />
              </tr>,
              ...subRows("unlinked", loose.bills, (b) => b.taxable),
            ]}
            {t && data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                <td colSpan={4}>Total</td>
                <td className="num">{rupees(t.value)}</td>
                <td className="num">{t.expense_bills}</td>
                <td className="num">{rupees(t.expenses)}</td>
                <td className="num">{pct(t.share)}</td>
                <td />
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="bills" onPage={setPage} />
      <p className="small no-print">
        A bill shows here when an expense bill names it in its "Expense Against" box (Purchase Invoice, without goods receipt). The dates are the purchase or sales
        bill's own. Amounts are before GST. Click the arrow to see the expense bills, and a number to open it. "Value With Expenses" adds the expenses to a purchase
        bill as a guide to its landed cost; the books and stock values stay as posted. With an "Expense Ledger" picked, only expense bills booked to it count.
      </p>
    </section>
  );
}
