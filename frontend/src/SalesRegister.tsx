import { useCallback, useEffect, useMemo, useState } from "react";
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
import { useScheduleEmail } from "./ReportSchedules";
import { EntryLink, dmy, rupees } from "./Reports";

type RegisterRow = {
  id: number;
  doc: "invoice" | "credit_note";
  number: string;
  date: string;
  customer: string;
  gstin: string;
  pos: string;
  type: string;
  branch: string;
  salesman: string;
  /** A credit note's invoice. */
  against: string;
  due: string | null;
  irn: boolean;
  eway: string;
  rate: string | null;
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  round_off: string;
  total: string;
};
type Money = "taxable" | "cgst" | "sgst" | "igst" | "round_off" | "total";
type RegisterTotals = Record<Money, string> & { invoices: number; credit_notes: number; no_irn: number };
type RateSum = { rate: string; taxable: string; cgst: string; sgst: string; igst: string };
type TypeSum = { type: string; label: string; count: number; taxable: string; gst: string; total: string };
type Register = Paged<RegisterRow> & {
  company_name: string;
  branches: { id: number; name: string }[];
  salesmen: { id: number; name: string }[];
  totals: RegisterTotals;
  by_rate: RateSum[];
  by_type: TypeSum[];
};

const INVOICE_TYPES = [
  { value: "b2b", label: "B2B (registered customers)" },
  { value: "sez", label: "SEZ" },
  { value: "b2c", label: "B2C (unregistered)" },
  { value: "export", label: "Export" },
];
const TYPE_PILL: Record<string, string> = { B2B: "on", SEZ: "on", B2C: "", Export: "warn", "Credit Note": "bad" };
const MONEY_COLUMNS: [Money, string, boolean][] = [
  ["taxable", "Taxable ₹", true],
  ["cgst", "CGST ₹", true],
  ["sgst", "SGST ₹", true],
  ["igst", "IGST ₹", true],
  ["round_off", "Round Off ₹", false],
  ["total", "Invoice Total ₹", true],
];
const today = () => new Date().toISOString().slice(0, 10);
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

/** Reports › Sales › Registers › Sales Register: every submitted sales invoice in the period with its GST,
 * place of supply and e-invoice, credit notes as minus when ticked (Sidharth, 2026-12-15, preview
 * mockups/sales-register/1). 25 a page, searched and sorted on the server; the print is the coloured PDF. */
export function SalesRegisterPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("SalesRegister.from", monthStart());
  const [to, setTo] = useKept("SalesRegister.to", today());
  const [branch, setBranch] = useKept("SalesRegister.branch", "");
  const [kind, setKind] = useKept("SalesRegister.kind", "");
  const [salesman, setSalesman] = useKept("SalesRegister.salesman", "");
  const [notes, setNotes] = useKept("SalesRegister.notes", true);
  const [split, setSplit] = useKept("SalesRegister.split", false);
  const [page, setPage] = useKept("SalesRegister.page", 1);
  const [data, setData] = useState<Register | null>(null);
  const [error, setError] = useState<unknown>("");

  const all: ReportColumn<RegisterRow>[] = useMemo(() => {
    const blank = (v: string) => (Number(v) === 0 ? "" : rupees(v));
    const list: ReportColumn<RegisterRow>[] = [
      {
        key: "number",
        label: "Invoice No",
        fixed: true,
        search: "number",
        nowrap: true,
        cell: (r) => (
          <EntryLink
            companyId={companyId}
            entry={
              r.doc === "invoice"
                ? { type: "sales_invoice", type_label: "Sales Invoice", id: r.id, number: r.number, page: "sales-invoices" }
                : { type: "credit_note", type_label: "Credit Note", id: r.id, number: r.number, page: "credit-notes" }
            }
          />
        ),
        text: (r) => r.number,
      },
      { key: "date", label: "Invoice Date", standard: true, search: "date", nowrap: true, cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      { key: "customer", label: "Customer", standard: true, search: "customer", cell: (r) => r.customer, text: (r) => r.customer },
      { key: "gstin", label: "Customer GSTIN", standard: true, search: "gstin", nowrap: true, cell: (r) => r.gstin || "—", text: (r) => r.gstin },
      { key: "pos", label: "Place of Supply", standard: true, search: "pos", cell: (r) => r.pos, text: (r) => r.pos },
      {
        key: "type",
        label: "Invoice Type",
        standard: true,
        search: "type",
        cell: (r) => <span className={`pill ${TYPE_PILL[r.type] ?? ""}`}>{r.type}</span>,
        text: (r) => r.type,
      },
      { key: "against", label: "Against Invoice", nowrap: true, cell: (r) => r.against, text: (r) => r.against },
      { key: "branch", label: "Bill From", search: "branch_name", cell: (r) => r.branch, text: (r) => r.branch },
      { key: "salesman", label: "Salesman", search: "salesman_name", cell: (r) => r.salesman, text: (r) => r.salesman },
      { key: "eway", label: "E-way Bill No", nowrap: true, cell: (r) => r.eway, text: (r) => r.eway },
      { key: "due", label: "Due Date", nowrap: true, cell: (r) => dmy(r.due), text: (r) => dmy(r.due) },
      { key: "rate", label: "GST %", standard: true, num: true, cell: (r) => (r.rate === null ? "" : `${r.rate}%`), text: (r) => (r.rate === null ? "" : `${r.rate}%`) },
    ];
    for (const [key, label, standard] of MONEY_COLUMNS) {
      list.push({ key, label, standard, num: true, cell: (r) => blank(r[key]), text: (r) => blank(r[key]) });
    }
    list.push({
      key: "irn",
      label: "E-invoice",
      standard: true,
      cell: (r) => (r.irn ? <span className="pill on" title="Has its IRN">✓</span> : "—"),
      text: (r) => (r.irn ? "Yes" : ""),
    });
    return list;
  }, [companyId]);
  const columns = useColumns<RegisterRow>("sales-register", all);
  // "GST %" shows only with "One Line per GST Rate".
  const shown = (columns.shown as ReportColumn<RegisterRow>[]).filter((c) => split || c.key !== "rate");
  const { searches, onSearch } = useServerSearch("SalesRegister", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    if (branch) q.set("branch", branch);
    if (kind) q.set("kind", kind);
    if (salesman) q.set("salesman", salesman);
    if (notes) q.set("credit_notes", "1");
    if (split) q.set("split", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, branch, kind, salesman, notes, split, columns.sort, searches]);
  const base = `v1/companies/${companyId}/sales-register/`;
  useEffect(() => {
    setError("");
    api<Register>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Sales Register";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const salesmanName = data?.salesmen.find((s) => String(s.id) === salesman)?.name;
  const scope = [data?.company_name, branchName, salesmanName, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  // Excel takes every row in the chosen columns; Print and PDF are the coloured print.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Register>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = d.totals;
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : c.key in t && c.num ? rupees(String(t[c.key as Money])) : "")));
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
  // "Schedule Email…": these filters, for a period that moves with each mail.
  const scheduleParams = useMemo(() => {
    const q: Record<string, string> = {};
    for (const k of ["branch", "kind", "salesman", "credit_notes", "split", "sort"]) {
      const v = new URLSearchParams(filters).get(k);
      if (v) q[k] = v;
    }
    return q;
  }, [filters]);
  const kindLabel = INVOICE_TYPES.find((k) => k.value === kind)?.label;
  const schedule = useScheduleEmail({
    report: "sales-register",
    title,
    company: companyId,
    params: scheduleParams,
    settings: [
      branchName ?? "All branches",
      kindLabel ?? "All invoice types",
      salesmanName ? `Salesman: ${salesmanName}` : "",
      notes ? "Credit notes included" : "",
      split ? "One line per GST rate" : "",
    ]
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
    if (i === 1) return `${plural(t.invoices, "invoice", "invoices")}${t.credit_notes ? `, ${plural(t.credit_notes, "credit note", "credit notes")}` : ""}`;
    return c.num && c.key in t ? rupees(String(t[c.key as Money])) : "";
  };
  const gst = t ? (Number(t.cgst) + Number(t.sgst) + Number(t.igst)).toFixed(2) : "0";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every submitted sales invoice in the period, with its GST and e-invoice. Cancelled invoices are left out.`}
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
            Invoice Date From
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
            Invoice Type
            <Combobox ariaLabel="Invoice Type" options={INVOICE_TYPES} value={kind} empty="All invoices" onChange={change(setKind)} />
          </label>
          <label>
            Salesman
            <Combobox
              ariaLabel="Salesman"
              options={(data?.salesmen ?? []).map((s) => ({ value: String(s.id), label: s.name }))}
              value={salesman}
              empty="All salesmen"
              onChange={change(setSalesman)}
            />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notes} onChange={(e) => change(setNotes)(e.target.checked)} /> Include Credit Notes
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={split} onChange={(e) => change(setSplit)(e.target.checked)} /> One Line per GST Rate
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Invoices</span>
            <span className="stat-value">{t.invoices.toLocaleString("en-IN")}</span>
            {t.credit_notes > 0 && <span className="stat-note">{plural(t.credit_notes, "credit note", "credit notes")}</span>}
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
            <span className="stat-label">Invoice Total ₹</span>
            <span className="stat-value">{rupees(t.total)}</span>
            <span className="stat-note">GST {rupees(gst)}</span>
          </div>
          <div className={`stat${t.no_irn > 0 ? " warn" : ""}`}>
            <span className="stat-label">E-invoice Missing</span>
            <span className="stat-value">{t.no_irn.toLocaleString("en-IN")}</span>
            <span className="stat-note">B2B and SEZ invoices without IRN</span>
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No submitted invoices in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r, n) => (
              <tr key={`${r.doc}-${r.id}-${r.rate ?? ""}-${n}`} className={r.doc === "credit_note" ? "minus" : undefined}>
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
      {data && data.by_rate.length > 0 && t && (
        <div className="register-boxes">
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
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{rupees(t.taxable)}</td>
                  <td className="num">{rupees(t.cgst)}</td>
                  <td className="num">{rupees(t.sgst)}</td>
                  <td className="num">{rupees(t.igst)}</td>
                </tr>
              </tbody>
            </table>
          </Section>
          <Section title="By Invoice Type">
            <table className="report rate-box">
              <thead>
                <tr>
                  <th>Invoice Type</th>
                  <th className="num">Invoices</th>
                  <th className="num">Taxable ₹</th>
                  <th className="num">GST ₹</th>
                  <th className="num">Invoice Total ₹</th>
                </tr>
              </thead>
              <tbody>
                {data.by_type.map((r) => (
                  <tr key={r.type} className={r.type === "Credit Note" ? "minus" : undefined}>
                    <td>{r.label}</td>
                    <td className="num">{r.count.toLocaleString("en-IN")}</td>
                    <td className="num">{rupees(r.taxable)}</td>
                    <td className="num">{rupees(r.gst)}</td>
                    <td className="num">{rupees(r.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        Click an invoice number to open the invoice or credit note. "Invoice Type" comes from the customer's GST type, the split GSTR-1 uses: B2B (registered), SEZ, B2C (unregistered) or Export. With "Include Credit Notes" ticked, credit notes
        show in red as minus, so the totals are the net sales for the period. "One Line per GST Rate" splits an invoice that carries two rates into one line per rate. "E-invoice" ticks invoices that have their IRN. "Choose Columns…" in
        Actions adds Against Invoice, Bill From, Salesman, E-way Bill No, Due Date and Round Off.
      </p>
    </section>
  );
}
