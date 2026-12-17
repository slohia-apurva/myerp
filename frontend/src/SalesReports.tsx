import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { deliveryBase, makeDeliveryNote } from "./DeliveryNotes";
import { openTab } from "./Master";
import { useScheduleEmail } from "./ReportSchedules";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";

/** Reports › Sales (Sidharth, 2026-12-14, preview mockups/so-pending/2). */

type PendingLine = {
  id: number;
  order_id: number;
  number: string;
  date: string;
  customer: string;
  item_code: string;
  item_name: string;
  branch: string;
  salesman: string;
  delivery: string | null;
  late: number;
  unit: string;
  ordered: string;
  delivered: string;
  pending: string;
  value: string;
  part: boolean;
  state: "picked" | "to_pick" | "waiting";
  state_label: string;
  pick_list: number | null;
  pick_number: string;
};
type Totals = { orders: number; lines: number; value: string; late: number; waiting: number; waiting_lines: number; part: number };
type Report = Paged<PendingLine> & { company_name: string; branches: { id: number; name: string }[]; totals: Totals };

const STATES = [
  { value: "waiting", label: "Waiting for Stock" },
  { value: "to_pick", label: "To Pick" },
  { value: "picked", label: "Picked" },
];
const STATE_PILL: Record<string, string> = { waiting: "warn", to_pick: "on", picked: "on" };
const num = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const lakh = (v: string) => `₹${(Number(v) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 2 })} L`;

/** Reports › Sales › Pending Sales Orders: every line of a submitted order still to send, with
 * what is next for it; 25 a page, searched and sorted on the server. */
export function PendingSalesOrdersPage({ companyId }: { companyId: number }) {
  const [branch, setBranch] = useKept("PendingSOs.branch", "");
  const [state, setState] = useKept("PendingSOs.state", "");
  const [late, setLate] = useKept("PendingSOs.late", false);
  const [part, setPart] = useKept("PendingSOs.part", false);
  const [page, setPage] = useKept("PendingSOs.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const base = `#/companies/${companyId}`;

  const all: ReportColumn<PendingLine>[] = useMemo(
    () => [
      {
        key: "number",
        label: "SO No",
        fixed: true,
        search: "number",
        cell: (r) => (
          <>
            <a href={`${base}/sales-orders?view=${r.order_id}`}>{r.number}</a>
            {r.part && (
              <>
                {" "}
                <span className="pill warn">Part delivered</span>
              </>
            )}
          </>
        ),
        text: (r) => r.number + (r.part ? " (part delivered)" : ""),
      },
      { key: "date", label: "SO Date", search: "date", cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      { key: "customer", label: "Customer", standard: true, search: "customer", cell: (r) => <b>{r.customer}</b>, text: (r) => r.customer },
      { key: "item_code", label: "Item Code", standard: true, search: "item_code", cell: (r) => r.item_code, text: (r) => r.item_code },
      { key: "item_name", label: "Item", standard: true, search: "item_name", cell: (r) => r.item_name, text: (r) => r.item_name },
      { key: "branch", label: "Branch", standard: true, search: "branch_name", cell: (r) => r.branch, text: (r) => r.branch },
      { key: "salesman", label: "Salesman", search: "salesman", cell: (r) => r.salesman, text: (r) => r.salesman },
      { key: "delivery", label: "Delivery By", standard: true, search: "delivery", cell: (r) => dmy(r.delivery), text: (r) => dmy(r.delivery) },
      {
        key: "late",
        label: "Days Late",
        standard: true,
        num: true,
        cell: (r) => (r.late ? <span className="late">{r.late}</span> : ""),
        text: (r) => (r.late ? String(r.late) : ""),
      },
      { key: "ordered", label: "Ordered", standard: true, num: true, cell: (r) => `${num(r.ordered)} ${r.unit}`, text: (r) => `${num(r.ordered)} ${r.unit}` },
      { key: "delivered", label: "Delivered", standard: true, num: true, cell: (r) => (Number(r.delivered) ? `${num(r.delivered)} ${r.unit}` : "0"), text: (r) => `${num(r.delivered)} ${r.unit}` },
      { key: "pending", label: "Pending", standard: true, num: true, cell: (r) => <b>{`${num(r.pending)} ${r.unit}`}</b>, text: (r) => `${num(r.pending)} ${r.unit}` },
      { key: "value", label: "Pending Value ₹", standard: true, num: true, cell: (r) => rupees(r.value), text: (r) => rupees(r.value) },
      {
        key: "state",
        label: "State",
        standard: true,
        cell: (r) => (
          <span className={`pill ${STATE_PILL[r.state]}`}>
            {r.state_label}
            {r.pick_list && (
              <>
                {" · "}
                <a href={`${base}/pick-lists?view=${r.pick_list}`}>{r.pick_number}</a>
              </>
            )}
          </span>
        ),
        text: (r) => r.state_label + (r.pick_number ? ` · ${r.pick_number}` : ""),
      },
    ],
    [base],
  );
  const columns = useColumns<PendingLine>("pending-sales-orders", all);
  const shown = columns.shown as ReportColumn<PendingLine>[];
  const { searches, onSearch } = useServerSearch("PendingSOs", shown, setPage);

  const query = useCallback(
    (more: Record<string, string>) => {
      const q = new URLSearchParams(more);
      if (branch) q.set("branch", branch);
      if (state) q.set("state", state);
      if (late) q.set("late", "1");
      if (part) q.set("part", "1");
      if (columns.sort) q.set("sort", columns.sort);
      Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
      return `v1/companies/${companyId}/pending-sales-orders/?${q}`;
    },
    [companyId, branch, state, late, part, columns.sort, searches],
  );
  useEffect(() => {
    setError("");
    api<Report>(query({ page: String(page) })).then(setData, setError);
  }, [query, page]);

  const title = "Pending Sales Orders";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const scope = [data?.company_name, branchName, STATES.find((s) => s.value === state)?.label, late ? "Late only" : "", part ? "Part delivered only" : "", `as on ${dmy(new Date().toISOString().slice(0, 10))}`]
    .filter(Boolean)
    .join(" · ");
  // Print, PDF and Excel take every row, not just this page.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(query({ all: "1" }));
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const totals: Record<string, string> = { number: "Total", value: rupees(d.totals.value) };
    rows.push(shown.map((c) => totals[c.key] ?? ""));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [query, shown]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);
  const t = data?.totals;

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every line of a submitted order still to send, with what is next for it. Closed lines are left out.`}
        actions={printing.menu([columns.item, ...printing.items, excel])}
      />
      {printing.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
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
            State
            <Combobox ariaLabel="State" options={STATES} value={state} empty="All" onChange={(v) => { setState(v); setPage(1); }} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={late} onChange={(e) => { setLate(e.target.checked); setPage(1); }} /> Late Only
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={part} onChange={(e) => { setPart(e.target.checked); setPage(1); }} /> Part Delivered Only
          </label>
        </div>
      </Section>
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Orders</span>
            <span className="stat-value">{t.orders}</span>
            <span className="stat-note">{plural(t.lines, "line", "lines")} pending</span>
          </div>
          <div className="stat">
            <span className="stat-label">Pending Value</span>
            <span className="stat-value">{lakh(t.value)}</span>
            <span className="stat-note">before GST</span>
          </div>
          <div className={`stat ${t.late ? "bad" : ""}`}>
            <span className="stat-label">Late</span>
            <span className={`stat-value ${t.late ? "bad" : ""}`}>{t.late}</span>
            <span className="stat-note">orders past Delivery By</span>
          </div>
          <div className={`stat ${t.waiting ? "warn" : ""}`}>
            <span className="stat-label">Waiting for Stock</span>
            <span className={`stat-value ${t.waiting ? "warn" : ""}`}>{t.waiting}</span>
            <span className="stat-note">{plural(t.waiting_lines, "line", "lines")} on no pick list</span>
          </div>
          <div className="stat">
            <span className="stat-label">Part Delivered</span>
            <span className="stat-value">{t.part}</span>
            <span className="stat-note">orders with a balance</span>
          </div>
        </div>
      )}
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
                {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "Nothing is pending to send."}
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
                  {c.key === "number" ? "Total" : c.key === "value" ? rupees(t?.value ?? "0") : ""}
                </td>
              ))}
            </tr>
          )}
        </tbody>
      </table>
      <Pager data={data} noun="lines" onPage={setPage} />
      <p className="small no-print">
        Click an order number to open the order, or the pick list number to open the list. "State": "Waiting for Stock" is a line on no pick list, "To Pick" is on an open pick list, "Picked" is ready for its delivery note.
        Days Late counts from the order's Delivery By date to today. Pending Value is the quantity still to send at the order rate, before GST. The figures and the total cover every page.
      </p>
    </section>
  );
}

type DespatchRow = {
  id: number;
  number: string;
  order_id: number;
  order: string;
  customer: string;
  item: string;
  branch: string;
  salesman: string;
  picked: string | null;
  waiting: number | null;
  delivery: string | null;
  late: number;
  days: number | null;
  bags: number;
  qty: string;
  unit: string;
  value: string;
  draft: number | null;
};
type DespatchTotals = { lists: number; customers: number; value: string; late: number; drafts: number };
type DespatchReport = Paged<DespatchRow> & { company_name: string; branches: { id: number; name: string }[]; totals: DespatchTotals };

const waited = (n: number | null) => (n === null ? "" : n === 0 ? "today" : plural(n, "day", "days"));

/** Reports › Sales › Pending Despatch (Sidharth, 2026-12-15, preview mockups/pending-despatch/1): every pick list
 * picked whose goods have not gone on a submitted delivery note, oldest picked first; 25 a page. */
export function PendingDespatchPage({ companyId, canMake }: { companyId: number; canMake: boolean }) {
  const [branch, setBranch] = useKept("PendingDespatch.branch", "");
  const [late, setLate] = useKept("PendingDespatch.late", false);
  const [page, setPage] = useKept("PendingDespatch.page", 1);
  const [data, setData] = useState<DespatchReport | null>(null);
  const [error, setError] = useState<unknown>("");
  const base = `#/companies/${companyId}`;

  const all: ReportColumn<DespatchRow>[] = useMemo(
    () => [
      { key: "number", label: "Pick List", fixed: true, search: "number", cell: (r) => <a href={`${base}/pick-lists?view=${r.id}`}>{r.number}</a>, text: (r) => r.number },
      {
        key: "order",
        label: "Order · Customer",
        standard: true,
        search: "customer",
        cell: (r) => (
          <>
            <a href={`${base}/sales-orders?view=${r.order_id}`}>{r.order}</a>
            <div className="home-party">{r.customer}</div>
            <div className="home-item">{r.item}</div>
          </>
        ),
        text: (r) => `${r.order} · ${r.customer} · ${r.item}`,
      },
      { key: "branch", label: "Branch", standard: true, search: "branch_name", cell: (r) => r.branch, text: (r) => r.branch },
      { key: "salesman", label: "Salesman", search: "salesman", cell: (r) => r.salesman, text: (r) => r.salesman },
      { key: "picked", label: "Picked On", standard: true, cell: (r) => dmy(r.picked), text: (r) => dmy(r.picked) },
      { key: "waiting", label: "Waiting", standard: true, num: true, cell: (r) => waited(r.waiting), text: (r) => waited(r.waiting) },
      {
        key: "delivery",
        label: "Delivery By",
        standard: true,
        cell: (r) => (
          <>
            {dmy(r.delivery)}
            {r.late ? <div className="small late">{plural(r.late, "day", "days")} late</div> : r.days !== null ? <div className="small">{r.days === 0 ? "today" : `in ${plural(r.days, "day", "days")}`}</div> : null}
          </>
        ),
        text: (r) => dmy(r.delivery) + (r.late ? ` (${r.late} days late)` : ""),
      },
      { key: "bags", label: "Bags", standard: true, sort: false, num: true, cell: (r) => String(r.bags), text: (r) => String(r.bags) },
      { key: "qty", label: "Qty", standard: true, sort: false, num: true, cell: (r) => (r.qty ? `${num(r.qty)} ${r.unit}` : "—"), text: (r) => (r.qty ? `${num(r.qty)} ${r.unit}` : "") },
      { key: "value", label: "Value ₹", standard: true, sort: false, num: true, cell: (r) => rupees(r.value), text: (r) => rupees(r.value) },
      {
        key: "note",
        label: "Delivery Note",
        standard: true,
        sort: false,
        cell: (r) => (r.draft ? <span className="pill warn">Draft</span> : <span className="small">None yet</span>),
        text: (r) => (r.draft ? "Draft" : "None yet"),
      },
    ],
    [base],
  );
  const columns = useColumns<DespatchRow>("pending-despatch", all);
  const shown = columns.shown as ReportColumn<DespatchRow>[];
  const { searches, onSearch } = useServerSearch("PendingDespatch", shown, setPage);

  const query = useCallback(
    (more: Record<string, string>) => {
      const q = new URLSearchParams(more);
      if (branch) q.set("branch", branch);
      if (late) q.set("late", "1");
      if (columns.sort) q.set("sort", columns.sort);
      Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
      return `v1/companies/${companyId}/pending-despatch/?${q}`;
    },
    [companyId, branch, late, columns.sort, searches],
  );
  useEffect(() => {
    setError("");
    api<DespatchReport>(query({ page: String(page) })).then(setData, setError);
  }, [query, page]);

  const title = "Pending Despatch";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const scope = [data?.company_name, branchName, late ? "Late only" : "", `as on ${dmy(new Date().toISOString().slice(0, 10))}`].filter(Boolean).join(" · ");
  // Print, PDF and Excel take every row, not just this page.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<DespatchReport>(query({ all: "1" }));
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const totals: Record<string, string> = { number: "Total", value: rupees(d.totals.value) };
    rows.push(shown.map((c) => totals[c.key] ?? ""));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [query, shown]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = {};
    if (branch) q.branch = branch;
    if (late) q.late = "1";
    return q;
  }, [branch, late]);
  const schedule = useScheduleEmail({ report: "pending-despatch", title, company: companyId, params: scheduleParams, settings: [branchName, late ? "Late only" : ""].filter(Boolean).join(" · ") || "All branches" });
  const t = data?.totals;

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: pick lists picked whose goods have not gone out on a delivery note yet, oldest picked first.`}
        actions={printing.menu([columns.item, ...printing.items, excel, schedule.item])}
      />
      {printing.panel}
      {columns.panel}
      {schedule.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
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
            <input type="checkbox" checked={late} onChange={(e) => { setLate(e.target.checked); setPage(1); }} /> Late Only
          </label>
        </div>
      </Section>
      {t && (
        <div className="stats">
          <div className={`stat ${t.lists ? "warn" : ""}`}>
            <span className="stat-label">Pending Despatch</span>
            <span className={`stat-value ${t.lists ? "warn" : ""}`}>{t.lists}</span>
            <span className="stat-note">
              {plural(t.lists, "pick list", "pick lists")} · {plural(t.customers, "customer", "customers")}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Value Waiting</span>
            <span className="stat-value">{lakh(t.value)}</span>
            <span className="stat-note">before GST</span>
          </div>
          <div className={`stat ${t.late ? "bad" : ""}`}>
            <span className="stat-label">Late</span>
            <span className={`stat-value ${t.late ? "bad" : ""}`}>{t.late}</span>
            <span className="stat-note">past Delivery By</span>
          </div>
          <div className="stat">
            <span className="stat-label">Draft Notes</span>
            <span className="stat-value">{t.drafts}</span>
            <span className="stat-note">delivery note saved, not submitted</span>
          </div>
        </div>
      )}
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
            <th className="no-print" data-no-search="" />
          </tr>
        </thead>
        <tbody>
          {data && data.results.length === 0 && (
            <tr>
              <td colSpan={shown.length + 1} className="small">
                {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "Nothing is waiting for despatch."}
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
              <td className="no-print">
                {r.draft ? (
                  <button type="button" className="secondary" title="A draft is already saved: open it to finish and Submit" onClick={() => openTab(`${deliveryBase(companyId)}?view=${r.draft}`)}>
                    Open Saved Draft
                  </button>
                ) : (
                  canMake && (
                    <button type="button" onClick={() => makeDeliveryNote(companyId, r.id).catch((err) => setError(err))}>
                      Make Delivery Note
                    </button>
                  )
                )}
              </td>
            </tr>
          ))}
          {data && data.results.length > 0 && (
            <tr className="report-total">
              {shown.map((c) => (
                <td key={c.key} className={c.num ? "num" : undefined}>
                  {c.key === "number" ? "Total" : c.key === "value" ? rupees(t?.value ?? "0") : ""}
                </td>
              ))}
              <td className="no-print" />
            </tr>
          )}
        </tbody>
      </table>
      <Pager data={data} noun="pick lists" onPage={setPage} />
      <p className="small no-print">
        A pick list shows here from its Submit ("Picked") until its delivery note is submitted. "Waiting" counts the days since it was picked. Qty shows when the list holds one item.
        Value is the picked quantity at the order rate, before GST. The figures and the total cover every page.
      </p>
    </section>
  );
}
