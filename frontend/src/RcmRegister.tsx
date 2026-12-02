import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { EntryLink, dmy, rupees } from "./Reports";

/** Reports › Purchase › Reverse Charge Register (Sidharth, 2026-12-01, preview mockups/reverse-charge/4). */

type Bill = {
  id: number;
  number: string;
  date: string;
  bill_no: string;
  bill_date: string | null;
  supplier: string;
  gstin: string;
  who: string;
  service: string;
  rate: string;
  taxable: string;
  igst: string;
  cgst: string;
  sgst: string;
  tax: string;
  input_credit: boolean;
  self_invoice_no: string;
  gstr2b: string;
};
type Sums = { taxable: string; igst: string; cgst: string; sgst: string; bills: number };
type Register = Paged<Bill> & {
  company_name: string;
  branches: { id: number; name: string }[];
  gstr3b: { liability: Sums; import_credit: Sums; other_credit: Sums; no_credit: Sums };
  totals: { taxable: string; igst: string; cgst: string; sgst: string; tax: string };
};

const SHOW = [
  { value: "unregistered", label: "Unregistered Suppliers" },
  { value: "abroad", label: "Services From Abroad" },
  { value: "not_in_2b", label: "Not in GSTR-2B Yet" },
  { value: "no_credit", label: "Input Credit Not Claimable" },
];
const GSTR2B_PILL: Record<string, string> = { Matched: "on", "Not in 2B yet": "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** This month and the eleven before it, newest first, for the GSTR-3B month. */
function months(): { value: string; label: string; from: string; to: string }[] {
  const now = new Date();
  const out = [];
  for (let i = 0; i < 12; i++) {
    const start = new Date(now.getFullYear(), now.getMonth() - i, 1);
    const end = new Date(start.getFullYear(), start.getMonth() + 1, 0);
    out.push({ value: iso(start), label: `${MONTHS[start.getMonth()]} ${start.getFullYear()}`, from: iso(start), to: iso(end) });
  }
  return out;
}
const blank = (v: string) => (Number(v) ? rupees(v) : "");

/** Reports › Purchase › Reverse Charge Register: submitted bills under GST reverse charge, with the
 * GST we pay, the Self Invoice and GSTR-2B status, and the GSTR-3B figures (3.1(d), 4A(2), 4A(3)). */
export function RcmRegisterPage({ companyId }: { companyId: number }) {
  const ms = useMemo(months, []);
  const [month, setMonth] = useKept("RcmRegister.month", ms[0].value);
  const [from, setFrom] = useKept("RcmRegister.from", ms[0].from);
  const [to, setTo] = useKept("RcmRegister.to", ms[0].to);
  const [branch, setBranch] = useKept("RcmRegister.branch", "");
  const [show, setShow] = useKept("RcmRegister.show", "");
  const [page, setPage] = useKept("RcmRegister.page", 1);
  const [data, setData] = useState<Register | null>(null);
  const [error, setError] = useState<unknown>("");

  const all: ReportColumn<Bill>[] = useMemo(
    () => [
      { key: "date", label: "Posting Date", fixed: true, search: "date", nowrap: true, cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      {
        key: "number",
        label: "Entry No · Bill No",
        fixed: true,
        search: "number",
        nowrap: true,
        cell: (r) => (
          <>
            <EntryLink companyId={companyId} entry={{ type: "purchase_invoice", type_label: "Purchase Invoice", id: r.id, number: r.number, page: "purchase-invoices" }} />
            <div className="small">
              {r.bill_no} · {dmy(r.bill_date)}
            </div>
          </>
        ),
        text: (r) => `${r.number} (bill ${r.bill_no})`,
      },
      {
        key: "supplier",
        label: "Supplier",
        standard: true,
        search: "supplier",
        cell: (r) => (
          <>
            {r.supplier}
            <div className="small">{r.gstin || r.who}</div>
          </>
        ),
        text: (r) => `${r.supplier} · ${r.gstin || r.who}`,
      },
      {
        key: "service",
        label: "Service · GST %",
        standard: true,
        search: "service",
        cell: (r) => (
          <>
            {r.service}
            <div className="small">
              {r.rate}%{r.input_credit ? "" : " · input credit not claimable"}
            </div>
          </>
        ),
        text: (r) => `${r.service} ${r.rate}%`,
      },
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(r.taxable), text: (r) => rupees(r.taxable) },
      { key: "igst", label: "IGST ₹", standard: true, num: true, cell: (r) => blank(r.igst), text: (r) => blank(r.igst) },
      { key: "cgst", label: "CGST ₹", standard: true, num: true, cell: (r) => blank(r.cgst), text: (r) => blank(r.cgst) },
      { key: "sgst", label: "SGST ₹", standard: true, num: true, cell: (r) => blank(r.sgst), text: (r) => blank(r.sgst) },
      {
        key: "self_invoice",
        label: "Self Invoice",
        standard: true,
        nowrap: true,
        cell: (r) => r.self_invoice_no || <span className="small">not needed</span>,
        text: (r) => r.self_invoice_no || "not needed",
      },
      {
        key: "gstr2b",
        label: "GSTR-2B",
        standard: true,
        search: "gstr2b",
        nowrap: true,
        cell: (r) => (GSTR2B_PILL[r.gstr2b] ? <span className={`pill ${GSTR2B_PILL[r.gstr2b]}`}>{r.gstr2b}</span> : <span className="small">{r.gstr2b}</span>),
        text: (r) => r.gstr2b,
      },
    ],
    [companyId],
  );
  const columns = useColumns<Bill>("reverse-charge-register", all);
  const shown = columns.shown as ReportColumn<Bill>[];
  const { searches, onSearch } = useServerSearch("RcmRegister", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    if (branch) q.set("branch", branch);
    if (show) q.set("show", show);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, branch, show, columns.sort, searches]);
  const base = `v1/companies/${companyId}/reverse-charge-register/`;
  useEffect(() => {
    setError("");
    api<Register>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Reverse Charge Register";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const scope = [data?.company_name, branchName, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const threeB = (g: Register["gstr3b"]): [string, Sums, boolean][] => [
    ["3.1(d) Inward supplies liable to reverse charge (tax to pay, in cash)", g.liability, true],
    ["4A(2) Input credit: import of services", g.import_credit, false],
    ["4A(3) Input credit: other reverse charge", g.other_credit, false],
  ];
  // Print, PDF and Excel take every bill, then the GSTR-3B figures.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Register>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t: Record<string, string> = { date: "Total", taxable: rupees(d.totals.taxable), igst: rupees(d.totals.igst), cgst: rupees(d.totals.cgst), sgst: rupees(d.totals.sgst) };
    rows.push(shown.map((c) => t[c.key] ?? ""));
    const box = threeB(d.gstr3b).map(([label, s, liability]) => [label, liability ? rupees(s.taxable) : "", rupees(s.igst), rupees(s.cgst), rupees(s.sgst)]);
    return [
      { title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) },
      { title: "For GSTR-3B", columns: ["Table", "Taxable ₹", "IGST ₹", "CGST ₹", "SGST ₹"], rows: box, text: [0], right: [false, true, true, true, true] },
    ];
  }, [base, filters, shown]);
  const printing = usePrintMenu({ title, scope, load });
  const excel = excelItem(title, scope, load, setError);
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const pickMonth = (v: string) => {
    const m = ms.find((x) => x.value === v);
    setMonth(v);
    if (m) {
      setFrom(m.from);
      setTo(m.to);
    }
    setPage(1);
  };
  const g = data?.gstr3b;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: purchase bills under GST reverse charge, the GST we pay ourselves, our Self Invoices, and the figures for GSTR-3B.`}
        actions={printing.menu([columns.item, ...printing.items, excel])}
      />
      {printing.panel}
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Month
            <Combobox ariaLabel="Month" options={ms.map((m) => ({ value: m.value, label: m.label }))} value={month} empty="Pick dates" onChange={pickMonth} />
          </label>
          <label>
            Posting Date From
            <input
              type="date"
              value={from}
              max="9999-12-31"
              onChange={(e) => {
                setMonth("");
                change(setFrom)(e.target.value);
              }}
            />
          </label>
          <label>
            To
            <input
              type="date"
              value={to}
              max="9999-12-31"
              onChange={(e) => {
                setMonth("");
                change(setTo)(e.target.value);
              }}
            />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label>
            Show Only
            <Combobox ariaLabel="Show Only" options={SHOW} value={show} empty="All bills" onChange={change(setShow)} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      <div className="report-scroll">
        <table className="report pick" data-title={title}>
          <thead>
            <tr>
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                  {columns.heading(c)}
                </th>
              ))}
            </tr>
            <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
          </thead>
          <tbody>
            {data && data.results.length === 0 && (
              <tr>
                <td colSpan={shown.length} className="small">
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No reverse charge bills in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r) => (
              <tr key={r.id}>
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
                    {i === 0 ? `Total: ${data.count.toLocaleString("en-IN")} ${data.count === 1 ? "bill" : "bills"}` : c.num ? rupees(data.totals[c.key as "taxable"] ?? "0") : ""}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="bills" onPage={setPage} />
      {g && (
        <Section title="For GSTR-3B">
          <table className="report">
            <thead>
              <tr>
                <th>Table</th>
                <th className="num">Taxable ₹</th>
                <th className="num">IGST ₹</th>
                <th className="num">CGST ₹</th>
                <th className="num">SGST ₹</th>
              </tr>
            </thead>
            <tbody>
              {threeB(g).map(([label, s, liability]) => (
                <tr key={label}>
                  <td>
                    <b>{label.split(" ")[0]}</b> {label.slice(label.indexOf(" ") + 1)}
                  </td>
                  <td className="num">{liability ? rupees(s.taxable) : ""}</td>
                  <td className="num">{rupees(s.igst)}</td>
                  <td className="num">{rupees(s.cgst)}</td>
                  <td className="num">{rupees(s.sgst)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small">
            Counts every reverse charge bill in the dates and branch, whatever "Show Only" picks. The tax in 3.1(d) is paid in cash with the return; it cannot be paid from input credit. Bills whose input credit cannot be claimed
            {g.no_credit.bills ? ` (${g.no_credit.bills})` : ""} are left out of 4A. The month is the bill's posting date.
          </p>
        </Section>
      )}
      <p className="small no-print">
        One line per submitted purchase bill under reverse charge. "Self Invoice" is our own invoice for a supplier without GST registration or abroad (Print ▾ › "Self Invoice" on the bill). "GSTR-2B" says whether the bill is matched to
        a line of an uploaded GSTR-2B; a supplier without a GSTIN never shows there. Click an entry number to open the bill.
      </p>
    </section>
  );
}
