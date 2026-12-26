import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { useScheduleEmail } from "./ReportSchedules";
import { openTab, SidePanel, SideRows } from "./Master";
import { Pager, type Paged } from "./Pager";
import { FragmentRows, StatementMail } from "./Payables";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";
import { makeReceipt } from "./Receipts";

/** Reports › Sales › Accounts Receivable (Sidharth, 2026-11-28, previews mockups/accounts-receivable/1
 * to 4): what each customer owes the company, invoice by invoice, aged by days past the due date, with
 * the customer's credit limit. It mirrors Accounts Payable (Payables.tsx). */

type Choice = { id: number; name: string };
type CustomerRow = {
  id: number;
  customer: string;
  code: string;
  term: string;
  salesman: string;
  limit: string;
  over_limit: boolean;
  over_by: string;
  bills: number;
  b: string[];
  due: string;
  overdue: string;
  oldest: number;
};
type BillRow = {
  id: string;
  invoice: number | null;
  customer_id: number;
  customer: string;
  code: string;
  term: string;
  salesman: string;
  invoice_no: string;
  opening: boolean;
  po: string;
  invoice_date: string;
  due_date: string;
  amount: string;
  cn: string;
  cn_note: string;
  received: string;
  received_note: string;
  balance: string;
  late: number;
  age: string;
  age_index: number;
  buckets: string[];
};
type Group = { bills: number; amount: string; cn: string; received: string; balance: string };
type Report<T> = Paged<T> & {
  company_name: string;
  as_on: string;
  labels: string[];
  branches: Choice[];
  salesmen: Choice[];
  /** The party group and every group under it, in tree order; the first is the party group itself. */
  account_groups: (Choice & { depth: number })[];
  totals: Record<string, string | number | string[]>;
  groups?: Record<string, Group>;
};

const today = () => new Date().toISOString().slice(0, 10);
const VIEWS = [
  { value: "customers", label: "Customers" },
  { value: "bills", label: "Bills" },
];
const AGE_BY = [
  { value: "due", label: "Due Date" },
  { value: "bill", label: "Invoice Date" },
];
/** A rupee figure, empty for nothing. */
const amount = (v: string) => (Number(v) ? rupees(v) : "");
const days = (n: number) => (n > 60 ? <span className="late">{n}</span> : n || "");
const bucketName = (labels: string[], i: number, byBill: boolean) => (i === 0 && !byBill ? labels[0] : `${labels[i]} days`);

export function ReceivablesPage({ companyId, canMail, canReceive = false }: { companyId: number; canMail: boolean; canReceive?: boolean }) {
  const [asOn, setAsOn] = useKept("Receivables.asOn", today());
  const [view, setView] = useKept("Receivables.view", "customers");
  const [ageBy, setAgeBy] = useKept("Receivables.ageBy", "due");
  const [branch, setBranch] = useKept("Receivables.branch", "");
  const [salesman, setSalesman] = useKept("Receivables.salesman", "");
  // Account group (Sidharth, 2026-11-30): a group takes in every group under it.
  const [group, setGroup] = useKept("Receivables.group", "");
  const [overdue, setOverdue] = useKept("Receivables.overdue", false);
  const [overLimit, setOverLimit] = useKept("Receivables.overLimit", false);
  // "Show Bills" from a customer: the Bills view for that customer alone.
  const [onlyCustomer, setOnlyCustomer] = useKept<{ id: number; name: string } | null>("Receivables.onlyCustomer", null);
  const [page, setPage] = useKept("Receivables.page", 1);
  const [picked, setPicked] = useKept<number | null>("Receivables.picked", null);
  // Invoices ticked to receive: id -> balance, kept across pages.
  const [ticked, setTicked] = useKept<Record<string, string>>("Receivables.ticked", {});
  const [making, setMaking] = useState(false);
  // The report is kept with the view it was read for: right after the View changes, the rows
  // still on hand have the other view's shape, and drawing them as this view's crashed the screen.
  const [got, setGot] = useState<{ view: string; report: Report<CustomerRow | BillRow> } | null>(null);
  const [error, setError] = useState<unknown>("");
  const bills = view === "bills";
  const data = got?.view === view ? got.report : null;
  const byBill = ageBy === "bill";
  const labels = data?.labels ?? (byBill ? ["0-30", "31-60", "61-90", "91-180", "Over 180"] : ["Not Due", "1-30", "31-60", "61-90", "Over 90"]);

  const customerColumns: ReportColumn<CustomerRow>[] = useMemo(
    () => [
      {
        key: "customer",
        label: "Customer",
        fixed: true,
        search: "customer",
        cell: (r) => (
          <a
            href="#"
            onClick={(e) => {
              e.preventDefault();
              e.stopPropagation();
              setPicked(r.id);
            }}
          >
            {r.customer}
          </a>
        ),
        text: (r) => r.customer,
      },
      { key: "code", label: "Code", standard: true, search: "code", cell: (r) => r.code, text: (r) => r.code },
      { key: "term", label: "Credit Term", standard: true, search: "term", cell: (r) => r.term, text: (r) => r.term },
      { key: "salesman", label: "Salesman", search: "salesman_text", cell: (r) => r.salesman, text: (r) => r.salesman },
      {
        key: "limit",
        label: "Credit Limit ₹",
        standard: true,
        num: true,
        cell: (r) => (Number(r.limit) ? rupees(r.limit) : <span className="small">No limit</span>),
        text: (r) => amount(r.limit),
      },
      { key: "bills", label: "Bills", standard: true, num: true, cell: (r) => r.bills, text: (r) => String(r.bills) },
      ...labels.map(
        (lab, i): ReportColumn<CustomerRow> => ({
          key: `b${i}`,
          label: `${lab} ₹`,
          standard: true,
          num: true,
          cell: (r) => (i >= 3 && !byBill && Number(r.b[i]) ? <span className="late">{rupees(r.b[i])}</span> : amount(r.b[i])),
          text: (r) => amount(r.b[i]),
        }),
      ),
      {
        key: "due",
        label: "Total Due ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            <b>{rupees(r.due)}</b>
            {r.over_limit && <span className="pill bad over-limit">Over Limit</span>}
          </>
        ),
        text: (r) => rupees(r.due) + (r.over_limit ? " (Over Limit)" : ""),
      },
      {
        key: "oldest",
        label: "Oldest Overdue",
        standard: true,
        num: true,
        cell: (r) => (r.oldest > 60 ? <span className="late">{r.oldest} days</span> : r.oldest ? `${r.oldest} days` : ""),
        text: (r) => (r.oldest ? `${r.oldest} days` : ""),
      },
    ],
    [labels.join(","), byBill],
  );
  const billColumns: ReportColumn<BillRow>[] = useMemo(() => {
    const withNote = (key: "cn" | "received", label: string): ReportColumn<BillRow> => ({
      key,
      label,
      standard: true,
      num: true,
      cell: (r) => (
        <>
          {amount(r[key])}
          {r[`${key}_note`] && <div className="small-inline">{r[`${key}_note`]}</div>}
        </>
      ),
      text: (r) => amount(r[key]),
    });
    return [
      { key: "customer", label: "Customer", fixed: true, search: "customer", cell: () => "", text: (r) => r.customer },
      {
        key: "invoice_no",
        label: "Invoice No",
        fixed: true,
        search: "invoice_no",
        cell: (r) =>
          r.invoice ? (
            <a
              href={`#/companies/${companyId}/sales-invoices?view=${r.invoice}`}
              onClick={(e) => {
                e.preventDefault();
                openTab(`#/companies/${companyId}/sales-invoices?view=${r.invoice}`);
              }}
            >
              {r.invoice_no}
            </a>
          ) : (
            r.invoice_no
          ),
        text: (r) => r.invoice_no,
      },
      {
        key: "po",
        label: "Customer PO",
        standard: true,
        search: "po",
        cell: (r) => (r.opening ? <span className="small">Opening bill</span> : r.po),
        text: (r) => (r.opening ? "Opening bill" : r.po),
      },
      { key: "invoice_date", label: "Invoice Date", standard: true, nowrap: true, search: "invoice_date", cell: (r) => dmy(r.invoice_date), text: (r) => dmy(r.invoice_date) },
      { key: "due_date", label: "Due Date", standard: true, nowrap: true, search: "due_date", cell: (r) => dmy(r.due_date), text: (r) => dmy(r.due_date) },
      { key: "amount", label: "Invoice Amount ₹", standard: true, num: true, cell: (r) => rupees(r.amount), text: (r) => rupees(r.amount) },
      withNote("cn", "Credit Notes ₹"),
      withNote("received", "Received ₹"),
      { key: "balance", label: "Balance ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.balance)}</b>, text: (r) => rupees(r.balance) },
      { key: "late", label: "Days Overdue", standard: true, num: true, cell: (r) => days(r.late), text: (r) => (r.late ? String(r.late) : "") },
      {
        key: "age",
        label: "Age",
        standard: true,
        search: "age",
        cell: (r) => <span className={`pill ${r.age_index === 0 ? "on" : r.age_index >= 2 && !byBill ? "bad" : "warn"}`}>{r.age}</span>,
        text: (r) => r.age,
      },
      { key: "salesman", label: "Salesman", cell: (r) => r.salesman, text: (r) => r.salesman },
    ];
  }, [companyId, byBill]);
  const customerCols = useColumns<CustomerRow>("accounts-receivable-customers", customerColumns);
  const billCols = useColumns<BillRow>("accounts-receivable-bills", billColumns);
  const columns = bills ? billCols : customerCols;
  const shown = columns.shown as ReportColumn<CustomerRow | BillRow>[];
  const { searches, onSearch } = useServerSearch(bills ? "Receivables.bills" : "Receivables.customers", shown, setPage);
  // The Bills view has a tick column first, with no search box: its boxes start one later.
  const onBoxes = useCallback((values: string[]) => onSearch(bills ? values.slice(1) : values), [onSearch, bills]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (asOn) q.set("as_on", asOn);
    q.set("age_by", ageBy);
    if (branch) q.set("branch", branch);
    if (salesman) q.set("salesman", salesman);
    if (group) q.set("group", group);
    if (overdue) q.set("overdue", "1");
    if (overLimit) q.set("over_limit", "1");
    return q;
  }, [asOn, ageBy, branch, salesman, group, overdue, overLimit]);
  const query = useCallback(
    (more: Record<string, string>) => {
      const q = new URLSearchParams(filters);
      q.set("view", view);
      if (bills && onlyCustomer) q.set("ledger", String(onlyCustomer.id));
      if (columns.sort) q.set("sort", columns.sort);
      Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
      Object.entries(more).forEach(([k, v]) => q.set(k, v));
      return `v1/companies/${companyId}/accounts-receivable/?${q}`;
    },
    [companyId, filters, view, bills, onlyCustomer, columns.sort, searches],
  );
  useEffect(() => {
    setError("");
    setGot(null);
    api<Report<CustomerRow | BillRow>>(query({ page: String(page) })).then((report) => setGot({ view, report }), setError);
  }, [query, page, view]);

  const title = "Accounts Receivable";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const groupName = data?.account_groups.find((g) => String(g.id) === group)?.name;
  const salesmanName = data?.salesmen.find((p) => String(p.id) === salesman)?.name;
  const scope = [
    data?.company_name,
    branchName ?? "All branches",
    groupName && `Group ${groupName}`,
    salesmanName && `Salesman ${salesmanName}`,
    bills && onlyCustomer ? onlyCustomer.name : "",
    `As on ${dmy(asOn)}`,
    byBill ? "Aged by Invoice Date" : "Aged by Due Date",
    overdue ? "Overdue only" : "",
    overLimit ? "Over credit limit only" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report<CustomerRow | BillRow>>(query({ all: "1" }));
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = d.totals;
    const totals: Record<string, string> = bills
      ? { customer: "Total", amount: rupees(String(t.amount)), cn: amount(String(t.cn)), received: amount(String(t.received)), balance: rupees(String(t.balance)) }
      : {
          customer: "Total",
          bills: String(t.bills),
          due: rupees(String(t.due)),
          ...Object.fromEntries((t.b as string[]).map((v, i) => [`b${i}`, rupees(v)])),
        };
    rows.push(shown.map((c) => totals[c.key] ?? ""));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [query, shown, bills]);
  const printing = usePrintMenu({ title, scope, load });
  // "Schedule Email…": these filters and view, mailed with a moving "as on" date (Sidharth, 2026-12-06).
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = { view };
    filters.forEach((v, k) => k !== "as_on" && (q[k] = v));
    return q;
  }, [filters, view]);
  const schedule = useScheduleEmail({
    report: "accounts-receivable",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [bills ? "Bills view" : "Customers view", ...scope.split(" · ").slice(1).filter((x) => !x.startsWith("As on"))].join(" · "),
  });
  const excel = excelItem(title, scope, load, setError);
  const pdfUrl = (layout: string) => `${API_ROOT}/v1/companies/${companyId}/accounts-receivable/pdf/?${filters}&layout=${layout}`;
  const managementItems: MenuItem[] = [
    { label: "Summary with Ageing", onClick: () => openTab(pdfUrl("summary")) },
    { label: "Summary with Bills", onClick: () => openTab(pdfUrl("bills")) },
  ];
  const statementUrl = (id: number, download = false) =>
    `${API_ROOT}/v1/companies/${companyId}/accounts-receivable/customers/${id}/pdf/?as_on=${asOn}&age_by=${ageBy}${download ? "&download=1" : ""}`;

  const t = data?.totals;
  const customerRows = !bills ? ((data?.results ?? []) as CustomerRow[]) : [];
  const billRows = bills ? ((data?.results ?? []) as BillRow[]) : [];
  const selected = customerRows.find((r) => r.id === picked) ?? null;
  const grouped = bills && (!columns.sort || columns.sort === "customer");
  const tickedIds = Object.keys(ticked);
  const tickedTotal = Object.values(ticked).reduce((s, v) => s + Number(v), 0);
  const tick = (r: BillRow, on: boolean) =>
    setTicked((was) => {
      const next = { ...was };
      if (on) next[r.id] = r.balance;
      else delete next[r.id];
      return next;
    });
  const pageTicked = billRows.length > 0 && billRows.filter((r) => Number(r.balance) > 0).every((r) => ticked[r.id]);
  const change = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPage(1);
  };

  const totalCell = (key: string) => {
    if (!t) return "";
    if (key === "customer") return "Total";
    if (bills) {
      if (key === "invoice_no") return `${Number(t.bills).toLocaleString("en-IN")} bills · ${t.customers} ${t.customers === 1 ? "customer" : "customers"}`;
      if (["amount", "balance"].includes(key)) return rupees(String(t[key]));
      if (["cn", "received"].includes(key)) return amount(String(t[key]));
      return "";
    }
    if (key === "code") return `${t.customers} ${t.customers === 1 ? "customer" : "customers"}`;
    if (key === "bills") return String(t.bills);
    if (key === "due") return rupees(String(t.due));
    if (/^b\d$/.test(key)) return rupees((t.b as string[])[Number(key[1])]);
    return "";
  };

  const groupRow = (r: BillRow) => {
    const g = data?.groups?.[String(r.customer_id)];
    return (
      <tr key={`g-${r.customer_id}`} className="report-group">
        <td />
        {shown.map((c, i) =>
          i === 0 ? (
            <td key={c.key}>{[r.customer, r.code, r.salesman].filter(Boolean).join(" · ")}</td>
          ) : (
            <td key={c.key} className={c.num ? "num" : undefined}>
              {g && ["amount", "balance"].includes(c.key) ? rupees(g[c.key as "amount"]) : g && ["cn", "received"].includes(c.key) ? amount(g[c.key as "cn"]) : ""}
            </td>
          ),
        )}
      </tr>
    );
  };

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: ${bills ? "every open customer invoice on the As On date, grouped by customer." : "what each customer owes us on the As On date, aged by days past the due date."}`}
        actions={
          <>
            {printing.menu([columns.item, ...printing.items, excel, ...managementItems, schedule.item])}
            {schedule.panel}
          </>
        }
      />
      {printing.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => change(setAsOn)(e.target.value)} />
          </label>
          <label>
            View
            <Combobox ariaLabel="View" options={VIEWS} value={view} onChange={(v) => { setView(v || "customers"); setPage(1); }} />
          </label>
          <label>
            Age By
            <Combobox ariaLabel="Age By" options={AGE_BY} value={ageBy} onChange={(v) => change(setAgeBy)(v || "due")} />
          </label>
          <label>
            Group
            <Combobox
              ariaLabel="Group"
              options={(data?.account_groups ?? []).slice(1).map((g) => ({ value: String(g.id), label: g.name }))}
              value={group}
              empty={data?.account_groups[0]?.name ?? "All groups"}
              onChange={change(setGroup)}
            />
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
            Salesman
            <Combobox
              ariaLabel="Salesman"
              options={(data?.salesmen ?? []).map((p) => ({ value: String(p.id), label: p.name }))}
              value={salesman}
              empty="All"
              onChange={change(setSalesman)}
            />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={overdue} onChange={(e) => change(setOverdue)(e.target.checked)} /> Overdue Only
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={overLimit} onChange={(e) => change(setOverLimit)(e.target.checked)} /> Over Credit Limit Only
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {bills && onlyCustomer && (
        <p className="use-note no-print">
          Showing the invoices of <b>{onlyCustomer.name}</b> only.{" "}
          <button type="button" className="link" onClick={() => { setOnlyCustomer(null); setPage(1); }}>
            Show All Customers
          </button>
        </p>
      )}
      {bills && tickedIds.length > 0 && (
        <div className="pay-bar no-print">
          <span>
            <b>{tickedIds.length}</b> {tickedIds.length === 1 ? "invoice" : "invoices"} ticked · To Receive <b>₹{rupees(tickedTotal.toFixed(2))}</b>
          </span>
          <button type="button" className="link" onClick={() => setTicked({})}>
            Clear Ticks
          </button>
          <button
            type="button"
            disabled={!canReceive || making}
            title={canReceive ? "A draft receipt for the ticked invoices of one customer" : "Your role does not make receipts"}
            onClick={async () => {
              setMaking(true);
              setError("");
              try {
                await makeReceipt(companyId, tickedIds);
              } catch (err) {
                setError(err);
              }
              setMaking(false);
            }}
          >
            Make Receipt
          </button>
        </div>
      )}
      <div className={selected ? "side-layout" : "full-list"}>
        <div className="side-main">
          <table className="report pick" data-title={title}>
            <thead>
              <ColumnSearch key={`${view}:${shown.map((c) => c.key).join(",")}`} onSearch={onBoxes} />
              <tr>
                {bills && (
                  <th className="no-print tick-col" data-no-search="">
                    <input
                      type="checkbox"
                      aria-label="Tick every invoice on this page"
                      checked={pageTicked}
                      onChange={(e) => billRows.filter((r) => Number(r.balance) > 0).forEach((r) => tick(r, e.target.checked))}
                    />
                  </th>
                )}
                {shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                    {columns.heading(c as never)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data && data.results.length === 0 && (
                <tr>
                  <td colSpan={shown.length + (bills ? 1 : 0)} className="small">
                    {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No customer invoices are open on this date."}
                  </td>
                </tr>
              )}
              {customerRows.map((r) => (
                <tr key={r.id} tabIndex={0} className={picked === r.id ? "selected" : ""} onClick={() => setPicked(picked === r.id ? null : r.id)}>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {c.cell(r as never)}
                    </td>
                  ))}
                </tr>
              ))}
              {billRows.map((r, n) => (
                <FragmentRows key={r.id}>
                  {grouped && (n === 0 || billRows[n - 1].customer_id !== r.customer_id) && groupRow(r)}
                  <tr className={ticked[r.id] ? "selected" : ""}>
                    <td className="no-print tick-col">
                      {Number(r.balance) > 0 && <input type="checkbox" aria-label={`Tick invoice ${r.invoice_no}`} checked={!!ticked[r.id]} onChange={(e) => tick(r, e.target.checked)} />}
                      {/* An advance On Account: "Set Off" against the customer's oldest invoices (2026-12-19, preview receipt-advances/1). */}
                      {canReceive && String(r.id).startsWith("rv-") && Number(r.balance) < 0 && (
                        <button
                          type="button"
                          className="link"
                          title="Use this advance on the customer's open invoices"
                          onClick={() => openTab(`#/companies/${companyId}/receipts?form=new&customer=${r.customer_id}&setoff=${String(r.id).slice(3)}`)}
                        >
                          Set Off
                        </button>
                      )}
                    </td>
                    {shown.map((c) => (
                      <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                        {c.key === "customer" && !grouped ? r.customer : c.cell(r as never)}
                      </td>
                    ))}
                  </tr>
                </FragmentRows>
              ))}
              {data && data.results.length > 0 && (
                <tr className="report-total">
                  {bills && <td className="no-print" />}
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {totalCell(c.key)}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
          <Pager data={data} noun={bills ? "bills" : "customers"} onPage={setPage} />
          <p className="small no-print">
            {bills
              ? 'Tick invoices of one customer and click "Make Receipt" for a draft receipt against them. The grey line under an amount names what made it: the credit note numbers, and the receipts with any TDS the customer deducted. Click an invoice number to open the sales invoice.'
              : 'Click a customer to see its ageing at the right. Due dates come from each invoice\'s credit term. Balance is the invoice amount less credit notes and receipts set against it; bills brought from the old books are included. "Over Limit" marks a customer whose Total Due is above the credit limit on its ledger. The totals cover every page.'}
          </p>
        </div>
        {selected && (
          <CustomerPanel
            companyId={companyId}
            row={selected}
            labels={labels}
            byBill={byBill}
            filters={filters}
            canMail={canMail}
            statementUrl={statementUrl}
            onBills={() => {
              setOnlyCustomer({ id: selected.id, name: selected.customer });
              setView("bills");
              setPage(1);
            }}
          />
        )}
      </div>
    </section>
  );
}

function CustomerPanel(props: {
  companyId: number;
  row: CustomerRow;
  labels: string[];
  byBill: boolean;
  filters: URLSearchParams;
  canMail: boolean;
  statementUrl: (id: number, download?: boolean) => string;
  onBills: () => void;
}) {
  const { companyId, row, labels, byBill, filters } = props;
  const [late, setLate] = useState<BillRow[]>([]);
  const [mailing, setMailing] = useState(false);
  const [sent, setSent] = useState("");
  useEffect(() => {
    setLate([]);
    setMailing(false);
    setSent("");
    const q = new URLSearchParams(filters);
    q.set("view", "bills");
    q.set("ledger", String(row.id));
    q.set("overdue", "1");
    q.delete("over_limit");
    q.set("all", "1");
    q.set("sort", "-late");
    api<Report<BillRow>>(`v1/companies/${companyId}/accounts-receivable/?${q}`).then((d) => setLate(d.results), (e) => console.error("overdue invoices", e));
  }, [companyId, row.id, filters]);
  const limitRows: [string, string][] = Number(row.limit)
    ? [
        ["Credit Limit", `₹${rupees(row.limit)}`],
        ["Over Limit By", row.over_limit ? `₹${rupees(row.over_by)}` : ""],
      ]
    : [["Credit Limit", "No limit"]];
  return (
    <div className="side-col" aria-label="Customer details">
      <SidePanel title={row.customer} tag={row.code}>
        <SideRows
          rows={[
            ["Credit Term", row.term],
            ["Salesman", row.salesman],
            ...labels.map((_, i): [string, string] => [bucketName(labels, i, byBill), `₹${rupees(row.b[i])}`]),
            ["Total Due", `₹${rupees(row.due)}`],
            ...limitRows,
          ]}
        />
        {late.length > 0 && (
          <table className="side-lines">
            <thead>
              <tr>
                <th>Overdue Invoice</th>
                <th className="num">Days</th>
                <th className="num">Balance ₹</th>
              </tr>
            </thead>
            <tbody>
              {late.map((b) => (
                <tr key={b.id}>
                  <td>{b.invoice_no}</td>
                  <td className="num">{b.late}</td>
                  <td className="num">{rupees(b.balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="side-buttons wrap">
          <button type="button" onClick={props.onBills}>
            Show Bills
          </button>
          <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/ledger-statement?ledger=${row.id}`)}>
            Open Ledger Statement
          </button>
          <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/collections?open=${row.id}`)}>
            Collections
          </button>
          <button type="button" className="link" onClick={() => openTab(props.statementUrl(row.id))}>
            Print Outstanding Statement
          </button>
          {props.canMail && (
            <button type="button" className="link" onClick={() => setMailing(true)}>
              Email Outstanding Statement
            </button>
          )}
        </div>
        {sent && <p className="use-note">Sent to {sent}.</p>}
      </SidePanel>
      {mailing && (
        <StatementMail
          customer
          companyId={companyId}
          ledger={row.id}
          query={`as_on=${filters.get("as_on") ?? ""}&age_by=${filters.get("age_by") ?? "due"}`}
          pdf={props.statementUrl(row.id)}
          onClose={() => setMailing(false)}
          onSent={(to) => {
            setMailing(false);
            setSent(to.join(", "));
          }}
        />
      )}
    </div>
  );
}
