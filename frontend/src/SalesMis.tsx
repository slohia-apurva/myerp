import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { excelItem } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";
import { YearsView, yearSheets, SALES_WORDS, type Years } from "./PurchaseMisYears";
import { AMBER, Bars, Box, Change, Donut, GREEN, GREY, lakh, MonthLine, periods, RED, SLICES, shortMoney } from "./PurchaseMis";

/** Reports › Sales › MIS › Sales MIS (Sidharth, 2026-12-16, preview mockups/sales-mis/1): the twin of Purchase MIS. */

type Month = {
  month: string;
  label: string;
  short: string;
  value: string;
  was: string | null;
  change: string | null;
  notes: string;
  gst: string;
  invoices: number;
  margin: string | null;
  part: boolean;
};
type Customer = { name: string; value: string; share: string; change: string | null; new: boolean };
type Watch = { kind: string; label: string; report: string; text: string };
type Summary = {
  start: string;
  end: string;
  compare: string;
  span_label: string;
  companies: string[];
  net: string;
  was: string | null;
  change: string | null;
  sales: string;
  notes: string;
  invoices: number;
  margin: string | null;
  margin_was: string | null;
  show_margin: boolean;
  booked: string;
  booked_change: string | null;
  owed: string;
  overdue: string;
  days_of_sales: number | null;
  returns: string | null;
  buyers: number;
  new: number;
  late: number;
  gst: string;
  gst_back: string;
  irn_missing: number;
  gstr1: { period: string; arn: string } | null;
  months: Month[];
  by_group: { name: string; value: string; share: string }[];
  top_customers: Customer[];
  ages: { label: string; value: string }[];
  salesmen: { name: string; net: string; target: string | null; achieved: string | null }[];
  watch: Watch[];
};
type Mis = { company_name: string; branches: { id: number; name: string }[]; summary: Summary | null; years: Years | null };

const AGE_COLOURS = [GREEN, AMBER, AMBER, RED, RED];
const WATCH_PILL: Record<string, string> = { margin: "warn", quiet: "solid-bad", late: "solid-bad", overdue: "warn", irn: "warn", down: "warn" };
const COMPARES = [
  { value: "last_year", label: "Same period last year" },
  { value: "previous", label: "The period before" },
  { value: "years_2", label: "Last 2 years" },
  { value: "years_3", label: "Last 3 years" },
  { value: "years_4", label: "Last 4 years" },
  { value: "years_5", label: "Last 5 years" },
  { value: "none", label: "Nothing" },
];
const REPORT_NAMES: Record<string, string> = {
  "gross-margin": "Gross Margin",
  "customers-gone-quiet": "Customers Gone Quiet",
  "pending-sales-orders": "Pending Sales Orders",
  "accounts-receivable": "Accounts Receivable",
  "einvoice-eway-status": "E-invoice and E-way Bill Status",
  "customer-sales-summary": "Customer-wise Sales Summary",
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const monthName = (period: string) => (period ? new Date(`${period}-01T00:00:00`).toLocaleString("en-IN", { month: "short", year: "numeric" }) : "");

/** Reports › Sales › MIS › Sales MIS. */
export function SalesMisPage({ companyId }: { companyId: number }) {
  const picks = useMemo(() => periods(new Date()), []);
  const [period, setPeriod] = useKept("SalesMis.period", "fy");
  const [from, setFrom] = useKept("SalesMis.from", picks[0].from);
  const [to, setTo] = useKept("SalesMis.to", picks[0].to);
  const [compare, setCompare] = useKept("SalesMis.compare", "last_year");
  const [branch, setBranch] = useKept("SalesMis.branch", "");
  const [group, setGroup] = useKept("SalesMis.group", false);
  const [data, setData] = useState<Mis | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary ?? null;
  const y = data?.years ?? null;

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("compare", compare);
    if (group) q.set("group_companies", "1");
    else if (branch) q.set("branch", branch);
    return q.toString();
  }, [from, to, compare, branch, group]);
  const base = `v1/companies/${companyId}/sales-mis/`;
  useEffect(() => {
    setError("");
    api<Mis>(`${base}?${filters}`).then(setData, setError);
  }, [base, filters]);

  const who = group ? "All group companies" : (data?.company_name ?? "");
  const shown = s ?? y;
  const scope = [who, shown ? `${dmy(shown.start)} to ${dmy(shown.end)}` : "", y ? `and the same days of the ${y.count - 1 === 1 ? "year" : `${y.count - 1} years`} before` : ""]
    .filter(Boolean)
    .join(" · ");
  const comparedHead = compare === "last_year" ? "Last Year ₹" : "Compared ₹";
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const got = await api<Mis>(`${base}?${filters}`);
    if (got.years) return yearSheets(got.years, SALES_WORDS);
    const x = got.summary!;
    const figures: string[][] = [
      ["Net Sales ₹", rupees(x.net)],
      [comparedHead, x.was === null ? "" : rupees(x.was)],
      ["Change %", x.change ?? ""],
      ["Credit Notes ₹", rupees(x.notes)],
      ["Invoices", String(x.invoices)],
    ];
    if (x.show_margin) figures.push(["Gross Margin %", x.margin ?? ""], ["Gross Margin Before %", x.margin_was ?? ""]);
    figures.push(
      ["Orders Booked ₹", rupees(x.booked)],
      ["Receivables ₹", rupees(x.owed)],
      ["Overdue ₹", rupees(x.overdue)],
      ["Days of Sales", x.days_of_sales === null ? "" : String(x.days_of_sales)],
      ["Returns % of Sales", x.returns ?? ""],
      ["Customers Buying", String(x.buyers)],
      ["New Customers", String(x.new)],
      ["Output GST ₹", rupees(x.gst)],
      ["Credit Notes GST Back ₹", rupees(x.gst_back)],
      ["IRN Missing", String(x.irn_missing)],
    );
    const monthCols = ["Month", "Net Sales ₹", comparedHead, "Change %", "Credit Notes ₹", "Output GST ₹", "Invoices", ...(x.show_margin ? ["Margin %"] : [])];
    return [
      { title: "Figures", columns: ["Figure", "Value"], rows: figures, text: [0, 1], right: [false, true] },
      {
        title: "Month by Month",
        columns: monthCols,
        rows: [
          ...x.months.map((m) => [
            m.label,
            rupees(m.value),
            m.was === null ? "" : rupees(m.was),
            m.change ?? "",
            rupees(m.notes),
            rupees(m.gst),
            String(m.invoices),
            ...(x.show_margin ? [m.margin ?? ""] : []),
          ]),
          ["Total", rupees(x.net), x.was === null ? "" : rupees(x.was), x.change ?? "", rupees(x.notes), rupees(x.gst), String(x.invoices), ...(x.show_margin ? [x.margin ?? ""] : [])],
        ],
        text: [0],
        right: monthCols.map((_, i) => i > 0),
      },
      { title: "By Item Group", columns: ["Item Group", "Value ₹", "Share %"], rows: x.by_group.map((g) => [g.name, rupees(g.value), g.share]), text: [0], right: [false, true, true] },
      {
        title: "Top Customers",
        columns: ["Customer", "Net Sales ₹", "Share %", "Change %"],
        rows: x.top_customers.map((c) => [c.name, rupees(c.value), c.share, c.new ? "new" : (c.change ?? "")]),
        text: [0, 3],
        right: [false, true, true, true],
      },
      { title: "Receivables by Age", columns: ["Days Past Due", "Amount ₹"], rows: x.ages.map((a) => [a.label, rupees(a.value)]), text: [0], right: [false, true] },
      {
        title: "Salesmen",
        columns: ["Salesman", "Net Sales ₹", "Target ₹", "Achieved %"],
        rows: x.salesmen.map((p) => [p.name, rupees(p.net), p.target === null ? "" : rupees(p.target), p.achieved ?? ""]),
        text: [0],
        right: [false, true, true, true],
      },
      { title: "Watch", columns: ["Watch", "Note", "Report"], rows: x.watch.map((w) => [w.label, w.text, REPORT_NAMES[w.report] ?? ""]), text: [0, 1, 2], right: [false, false, false] },
    ];
  }, [base, filters, comparedHead]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem("Sales MIS", scope, load, setError),
  ];

  const pickPeriod = (v: string) => {
    const p = picks.find((x) => x.value === v);
    setPeriod(v || "custom");
    if (p && p.from) {
      setFrom(p.from);
      setTo(p.to);
    }
  };
  const typed = (set: (v: string) => void) => (v: string) => {
    set(v);
    setPeriod("custom");
  };
  const comparedWith = s?.span_label ? (compare === "last_year" ? "last year" : "the period before") : "";
  const link = (report: string) => (
    <a
      className="no-print"
      href={`#/companies/${companyId}/${report}`}
      onClick={(e) => {
        e.preventDefault();
        openTab(`#/companies/${companyId}/${report}`);
      }}
    >
      {REPORT_NAMES[report]}
    </a>
  );
  return (
    <section className="page purchase-mis">
      <PageHeader
        title="Sales MIS"
        sub={`${who}: the period on one page: sales, margin, orders, receivables, customers, salesmen and GST. Each box's link opens its report.`}
        actions={<ActionsMenu items={menu} />}
      />
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Period
            <Combobox ariaLabel="Period" options={picks.map((p) => ({ value: p.value, label: p.label }))} value={period} onChange={pickPeriod} />
          </label>
          <label>
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => typed(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => typed(setTo)(e.target.value)} />
          </label>
          <label>
            Compare With
            <Combobox ariaLabel="Compare With" options={COMPARES} value={compare} onChange={(v) => setCompare(v || "last_year")} />
          </label>
          {!group && (
            <label>
              Branch
              <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={setBranch} />
            </label>
          )}
          <label className="report-tick">
            <input type="checkbox" checked={group} onChange={(e) => setGroup(e.target.checked)} />
            All Group Companies
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <>
          {group && <p className="small">Companies: {s.companies.join(", ")}.</p>}
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Net Sales ₹</span>
              <span className="stat-value">{rupees(s.net)}</span>
              <span className="stat-note">
                {s.was !== null ? (
                  <>
                    <Change upIsGood value={s.change} /> vs ₹{shortMoney(s.was)} {comparedWith}
                  </>
                ) : (
                  "invoices less credit notes, before GST"
                )}
              </span>
            </div>
            {s.show_margin && (
              <div className="stat warn">
                <span className="stat-label">Gross Margin</span>
                <span className="stat-value">{s.margin === null ? "—" : `${s.margin}%`}</span>
                <span className="stat-note">{s.margin_was !== null ? `${s.margin_was}% ${comparedWith}` : "sales less cost of goods sent"}</span>
              </div>
            )}
            <div className="stat">
              <span className="stat-label">Orders Booked ₹</span>
              <span className="stat-value">{rupees(s.booked)}</span>
              <span className="stat-note">{s.booked_change ? <Change upIsGood value={s.booked_change} /> : "sales orders in the period"}</span>
            </div>
            <div className={`stat ${Number(s.overdue) ? "warn" : ""}`}>
              <span className="stat-label">Receivables ₹</span>
              <span className="stat-value">{rupees(s.owed)}</span>
              <span className="stat-note">
                {s.days_of_sales !== null ? `${s.days_of_sales} days of sales · ` : ""}₹{shortMoney(s.overdue)} overdue
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Returns</span>
              <span className="stat-value">{s.returns === null ? "—" : `${s.returns}%`}</span>
              <span className="stat-note">of sales (credit notes)</span>
            </div>
            <div className="stat">
              <span className="stat-label">Customers Buying</span>
              <span className="stat-value">{s.buyers.toLocaleString("en-IN")}</span>
              <span className="stat-note">+{s.new.toLocaleString("en-IN")} new</span>
            </div>
          </div>
          <div className="mis-grid wide">
            <Box title="Net Sales by Month ₹ (lakh)" report="sales-register" link="Sales Register" companyId={companyId}>
              <MonthLine s={s} label="Net sales by month" />
            </Box>
            <Box title="By Item Group" report="item-sales-analysis" link="Item-wise Sales Analysis" companyId={companyId}>
              <Donut
                slices={s.by_group.map((g, i) => ({ label: g.name, value: Number(g.value), colour: g.name === "Others" ? GREY : SLICES[i % SLICES.length], right: `${g.share}%` }))}
                middle={shortMoney(s.by_group.reduce((t, g) => t + Number(g.value), 0))}
                note="of goods"
                empty="No goods sold in these dates."
              />
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Top 10 Customers" report="customer-sales-summary" link="Customer-wise Sales Summary" companyId={companyId}>
              {s.top_customers.length === 0 ? (
                <p className="small">No sales in these dates.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th className="num">Net Sales ₹</th>
                      <th className="num">Share</th>
                      {s.was !== null && <th className="num">{compare === "last_year" ? "vs LY" : "Change"}</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {s.top_customers.map((c) => (
                      <tr key={c.name}>
                        <td>{c.name}</td>
                        <td className="num">{rupees(c.value)}</td>
                        <td className="num">{c.share}%</td>
                        {s.was !== null && <td className="num nowrap">{c.new ? <span className="pill on">New</span> : <Change upIsGood value={c.change} />}</td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Receivables Age ₹ (lakh, days past due)" report="accounts-receivable" link="Accounts Receivable" companyId={companyId}>
              <Bars label="Receivables by age" bars={s.ages.map((a, i) => ({ label: a.label, pieces: [{ v: Number(a.value), c: AGE_COLOURS[i] }] }))} />
              <p className="small">As on {dmy(s.end)}.</p>
            </Box>
            <Box title="Salesmen" report="salesman-sales" link="Salesman-wise Sales" companyId={companyId}>
              {s.salesmen.length === 0 ? (
                <p className="small">No sales in these dates.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Salesman</th>
                      <th className="num">Net ₹ (lakh)</th>
                      <th className="num">Target</th>
                    </tr>
                  </thead>
                  <tbody>
                    {s.salesmen.map((p) => (
                      <tr key={p.name}>
                        <td>{p.name}</td>
                        <td className="num">{lakh(p.net)} L</td>
                        <td className={`num ${p.achieved !== null && Number(p.achieved) < 100 ? "late" : ""}`}>{p.achieved === null ? "—" : `${p.achieved}%`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
          </div>
          <div className="mis-grid two">
            <Box title="GST and E-invoice" report="gstr-1" link="GSTR-1 Return" companyId={companyId}>
              <table className="report">
                <thead>
                  <tr>
                    <th />
                    <th className="num">Amount ₹</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Output GST this period</td>
                    <td className="num">{rupees(s.gst)}</td>
                  </tr>
                  <tr>
                    <td>GSTR-1 filed</td>
                    <td className="num">{s.gstr1 ? `${monthName(s.gstr1.period)} ✓${s.gstr1.arn ? ` (ARN …${s.gstr1.arn.slice(-4)})` : ""}` : "None marked filed"}</td>
                  </tr>
                  <tr>
                    <td>Credit notes GST back</td>
                    <td className="num">{rupees(s.gst_back)}</td>
                  </tr>
                  <tr>
                    <td>IRN missing</td>
                    <td className={`num ${s.irn_missing ? "late" : ""}`}>{plural(s.irn_missing, "document", "documents")}</td>
                  </tr>
                </tbody>
              </table>
            </Box>
            <Box title="Watch" companyId={companyId}>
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
                        {w.text}. {link(w.report)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Box>
          </div>
          <div className="mis-grid">
            <Box title="Month by Month ₹ (lakh)" companyId={companyId}>
              <table className="report">
                <thead>
                  <tr>
                    <th>Month</th>
                    <th className="num">Net Sales</th>
                    {s.was !== null && <th className="num">{compare === "last_year" ? "Last Year" : "Compared"}</th>}
                    {s.was !== null && <th className="num">Change</th>}
                    <th className="num">Credit Notes</th>
                    <th className="num">Output GST</th>
                    <th className="num">Invoices</th>
                    {s.show_margin && <th className="num">Margin</th>}
                  </tr>
                </thead>
                <tbody>
                  {s.months.map((m) => (
                    <tr key={m.month}>
                      <td className="nowrap">{m.label}</td>
                      <td className="num">{lakh(m.value)}</td>
                      {s.was !== null && <td className="num">{m.was === null ? "" : lakh(m.was)}</td>}
                      {s.was !== null && (
                        <td className="num nowrap">
                          <Change upIsGood value={m.change} />
                        </td>
                      )}
                      <td className="num">{Number(m.notes) ? lakh(m.notes) : ""}</td>
                      <td className="num">{lakh(m.gst)}</td>
                      <td className="num">{m.invoices.toLocaleString("en-IN")}</td>
                      {s.show_margin && <td className="num">{m.margin === null ? "" : `${m.margin}%`}</td>}
                    </tr>
                  ))}
                  <tr className="report-total">
                    <td>Total</td>
                    <td className="num">{lakh(s.net)}</td>
                    {s.was !== null && <td className="num">{lakh(s.was)}</td>}
                    {s.was !== null && (
                      <td className="num nowrap">
                        <Change upIsGood value={s.change} />
                      </td>
                    )}
                    <td className="num">{lakh(s.notes)}</td>
                    <td className="num">{lakh(s.gst)}</td>
                    <td className="num">{s.invoices.toLocaleString("en-IN")}</td>
                    {s.show_margin && <td className="num">{s.margin === null ? "" : `${s.margin}%`}</td>}
                  </tr>
                </tbody>
              </table>
            </Box>
          </div>
        </>
      )}
      {y && (
        <>
          {group && <p className="small">Companies: {y.companies.join(", ")}.</p>}
          <YearsView
            y={y}
            w={SALES_WORDS}
            companyId={companyId}
            box={(title, body, report, link) => (
              <Box key={title} title={title} report={report} link={link} companyId={companyId}>
                {body}
              </Box>
            )}
          />
        </>
      )}
      <p className="small no-print">
        Net sales are submitted sales invoices less credit notes, before GST, in the period (freight and other invoice charges included). "Compare With" sets the second line and the "Last Year"
        column: the same days a year earlier, the period of the same length just before, or nothing; "Last 2 years" to "Last 5 years" puts the same days of each earlier year side by side (years before
        the books start stay blank). Gross margin is sales less the cost of the goods sent, as in Gross Margin, and shows only for people who may see that report. Orders booked are sales orders dated
        in the period, before GST. Receivables are as on the To date, aged by days past the due date, as in Accounts Receivable; "days of sales" is what is owed ÷ the period's daily net sales.
        Salesmen are as in Salesman-wise Sales, with their target for the period. "All Group Companies" adds up every company of the group you may see. Each box's link opens its report. "Actions ▾"
        holds "Print", "Download PDF" and "Export to Excel" (each box on its own sheet).
      </p>
    </section>
  );
}
