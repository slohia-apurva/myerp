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
import { EntryLink, dmy, rupees } from "./Reports";

/** Reports › Purchase › TDS Register (Sidharth, 2026-12-01, preview mockups/tds-register/2 v2). */

type Line = {
  kind: string;
  id: number;
  number: string;
  date: string;
  supplier_id: number;
  supplier: string;
  pan: string;
  deductee_type: string;
  section: string;
  new_section: string;
  section_name: string;
  base: string;
  rate: string;
  tds: string;
  interest: string;
  note: string;
  reason: string;
  reason_label: string;
  deposit_by: string;
  status: string;
  status_label: string;
};
type Group = {
  section: string;
  supplier_id?: number;
  supplier: string;
  pan: string;
  deductee_type: string;
  new_section: string;
  section_name: string;
  entries: number;
  base: string;
  tds: string;
  deposit_by: string;
};
type Month = { month: string; due: string; tds: string; status: string; status_label: string; by_section: { section: string; tds: string }[] };
type Summary = {
  tds: string;
  base: string;
  lines: number;
  below: number;
  deductees: number;
  no_pan: number;
  to_deposit: string;
  to_deposit_by: string | null;
  overdue: string;
  interest: string;
  quarter: string;
  return_due: string;
  last_filed: { quarter: string; filed_on: string } | null;
  by_section: Group[];
  deposit: Month[];
};
type Register = Paged<Line | Group> & {
  company_name: string;
  branches: { id: number; name: string }[];
  sections: { code: string; label: string }[];
  summary: Summary;
  totals: { base: string; tds: string; interest: string };
};

const VIEWS = [
  { value: "entries", label: "Entries" },
  { value: "sections", label: "Sections" },
  { value: "deductees", label: "Deductees" },
];
const SHOW = [
  { value: "not_deposited", label: "Not Yet Deposited" },
  { value: "overdue", label: "Overdue" },
  { value: "no_pan", label: "No PAN" },
  { value: "other_rate", label: "Higher or Lower Rate" },
];
const STATUS_PILL: Record<string, string> = { to_deposit: "warn", overdue: "bad", deposited: "on", no_tds: "" };
const KIND_PILL: Record<string, string> = { Bill: "on", "Debit Note": "bad", "TDS Adjustment": "warn" };
const KIND_PAGE: Record<string, [string, string]> = {
  Bill: ["purchase_invoice", "purchase-invoices"],
  "Debit Note": ["debit_note", "debit-notes"],
  "TDS Adjustment": ["tds_adjustment", "tds-adjustments"],
};
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** The quarters of this financial year and the last one, newest first: Q1 is April to June. */
function quarters(): { value: string; label: string; from: string; to: string }[] {
  const now = new Date();
  const fy = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1;
  const out = [];
  for (const y of [fy, fy - 1]) {
    for (let q = 3; q >= 0; q--) {
      const start = new Date(y, 3 + q * 3, 1);
      if (start > now) continue;
      const end = new Date(y, 3 + q * 3 + 3, 0);
      out.push({
        value: iso(start),
        label: `Q${q + 1}: ${MONTHS[start.getMonth()]}–${MONTHS[end.getMonth()]} ${end.getFullYear()}`,
        from: iso(start),
        to: iso(end),
      });
    }
  }
  return out;
}
const monthName = (d: string) => `${["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"][Number(d.slice(5, 7)) - 1]} ${d.slice(0, 4)}`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const rate = (r: string) => (r === "" ? "" : `${r}%`);
// The deductee type codes of the return's deductee details.
const TYPE_CODE: Record<string, string> = { Company: "01 Company", Firm: "02 Others", Individual: "02 Others", Others: "02 Others" };

function SectionCell({ s }: { s: { section: string; new_section: string; section_name?: string } }) {
  return (
    <>
      {s.new_section || s.section}
      {s.new_section && (
        <div className="small">
          old {s.section}
          {s.section_name ? ` · ${s.section_name}` : ""}
        </div>
      )}
    </>
  );
}

/** Reports › Purchase › TDS Register: TDS deducted on purchase bills, taken back on debit notes and
 * added by TDS Adjustments, one line per section on each entry, with what to deposit when and the
 * codes the quarterly return asks for. 25 a page, searched and sorted on the server. */
export function TdsRegisterPage({ companyId }: { companyId: number }) {
  const qs = useMemo(quarters, []);
  const [quarter, setQuarter] = useKept("TdsRegister.quarter", qs[0].value);
  const [from, setFrom] = useKept("TdsRegister.from", qs[0].from);
  const [to, setTo] = useKept("TdsRegister.to", today());
  const [section, setSection] = useKept("TdsRegister.section", "");
  const [branch, setBranch] = useKept("TdsRegister.branch", "");
  const [view, setView] = useKept("TdsRegister.view", "entries");
  const [show, setShow] = useKept("TdsRegister.show", "");
  const [below, setBelow] = useKept("TdsRegister.below", false);
  const [page, setPage] = useKept("TdsRegister.page", 1);
  const [data, setData] = useState<Register | null>(null);
  const [error, setError] = useState<unknown>("");

  const all: ReportColumn<Line>[] = useMemo(
    () => [
      { key: "date", label: "Credit Date", fixed: true, search: "date", nowrap: true, cell: (r) => dmy(r.date), text: (r) => dmy(r.date) },
      {
        key: "number",
        label: "Entry No · Type",
        fixed: true,
        search: "number",
        nowrap: true,
        cell: (r) => (
          <>
            <EntryLink companyId={companyId} entry={{ type: KIND_PAGE[r.kind][0], type_label: r.kind, id: r.id, number: r.number, page: KIND_PAGE[r.kind][1] }} />
            <div>
              <span className={`pill ${KIND_PILL[r.kind] ?? ""}`}>{r.kind}</span>
            </div>
          </>
        ),
        text: (r) => `${r.number} (${r.kind})`,
      },
      {
        key: "supplier",
        label: "Deductee · PAN · Type",
        standard: true,
        search: "supplier",
        cell: (r) => (
          <>
            {r.supplier}
            <div className="small">
              {r.pan || "No PAN"} · {r.deductee_type}
            </div>
          </>
        ),
        text: (r) => `${r.supplier} · ${r.pan || "No PAN"} · ${r.deductee_type}`,
      },
      {
        key: "section",
        label: "Section",
        standard: true,
        search: "section_text",
        nowrap: true,
        cell: (r) => <SectionCell s={{ section: r.section, new_section: r.new_section }} />,
        text: (r) => (r.new_section ? `${r.new_section} (old ${r.section})` : r.section),
      },
      { key: "base", label: "Amount Credited ₹", standard: true, num: true, cell: (r) => rupees(r.base), text: (r) => rupees(r.base) },
      { key: "rate", label: "Rate", standard: true, num: true, cell: (r) => rate(r.rate), text: (r) => rate(r.rate) },
      { key: "tds", label: "TDS ₹", standard: true, num: true, cell: (r) => <b>{rupees(r.tds)}</b>, text: (r) => rupees(r.tds) },
      { key: "reason", label: "Reason (Form 140)", standard: true, search: "reason", cell: (r) => <div className="small">{r.reason_label}</div>, text: (r) => r.reason_label },
      { key: "note", label: "Note", standard: true, search: "note", cell: (r) => <div className="small">{r.note}</div>, text: (r) => r.note },
      {
        key: "status",
        label: "Deposit",
        standard: true,
        search: "status",
        nowrap: true,
        cell: (r) =>
          r.status === "no_tds" ? (
            <div className="small">No TDS</div>
          ) : (
            <>
              <span className={`pill ${STATUS_PILL[r.status]}`}>{r.status_label}</span>
              {r.status !== "deposited" && <div className="small">by {dmy(r.deposit_by)}</div>}
              {Number(r.interest) > 0 && <div className="small late">interest {rupees(r.interest)}</div>}
            </>
          ),
        text: (r) => (r.status === "no_tds" ? "No TDS" : r.status === "deposited" ? r.status_label : `${r.status_label} by ${dmy(r.deposit_by)}`),
      },
    ],
    [companyId],
  );
  const columns = useColumns<Line>("tds-register", all);
  const shown = columns.shown as ReportColumn<Line>[];
  const { searches, onSearch } = useServerSearch("TdsRegister", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    if (branch) q.set("branch", branch);
    if (section) q.set("section", section);
    if (show) q.set("show", show);
    if (below) q.set("below", "1");
    q.set("view", view);
    if (columns.sort && view === "entries") q.set("sort", columns.sort);
    if (view === "entries") Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, branch, section, show, below, view, columns.sort, searches]);
  const base = `v1/companies/${companyId}/tds-register/`;
  useEffect(() => {
    setError("");
    api<Register>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "TDS Register";
  const branchName = data?.branches.find((b) => String(b.id) === branch)?.name;
  const scope = [data?.company_name, branchName, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const groupCols = (by: string): [string, (g: Group) => string, boolean][] => [
    ...(by === "deductees" ? ([["Deductee", (g: Group) => g.supplier, false], ["PAN", (g: Group) => g.pan || "No PAN", false], ["Type", (g: Group) => g.deductee_type, false]] as [string, (g: Group) => string, boolean][]) : []),
    ["Section", (g) => (g.new_section ? `${g.new_section} (old ${g.section})` : g.section), false],
    ["Entries", (g) => String(g.entries), true],
    ["Amount Credited ₹", (g) => rupees(g.base), true],
    ["TDS ₹", (g) => rupees(g.tds), true],
    ["Deposit By", (g) => dmy(g.deposit_by), false],
  ];
  // Excel takes every row in the chosen columns (or the grouped view's columns).
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Register>(`${base}?${filters}&all=1`);
    if (view !== "entries") {
      const cols = groupCols(view);
      const rows = (d.results as Group[]).map((g) => cols.map(([, f]) => f(g)));
      return [{ title, columns: cols.map(([l]) => l), rows, text: cols.map(([, , n], i) => (n ? -1 : i)).filter((i) => i >= 0), right: cols.map(([, , n]) => n) }];
    }
    const rows = (d.results as Line[]).map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : c.key === "base" ? rupees(d.totals.base) : c.key === "tds" ? rupees(d.totals.tds) : "")));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown, view]);
  // The deductee details of the quarterly return, one row per deduction in the return's order;
  // the challan columns stay blank until challans are entered.
  const load140 = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const q = new URLSearchParams(filters);
    q.set("view", "entries");
    q.delete("sort");
    const d = await api<Register>(`${base}?${q}&all=1`);
    const cols = ["Sl No", "Section (Old)", "Section (New)", "Deductee Type", "PAN", "Deductee Name", "Date of Payment or Credit", "Amount Paid or Credited ₹", "TDS ₹", "Rate %", "Date of Deduction", "Reason Code", "Challan BSR Code", "Challan Date", "Challan Serial No", "Entry No"];
    const rows = (d.results as Line[])
      .filter((r) => r.kind !== "Debit Note" || Number(r.tds) !== 0)
      .map((r, i) => [String(i + 1), r.section, r.new_section, TYPE_CODE[r.deductee_type] ?? "", r.pan || "PANNOTAVBL", r.supplier, dmy(r.date), rupees(r.base), rupees(r.tds), r.rate, Number(r.tds) ? dmy(r.date) : "", r.reason, "", "", "", r.number]);
    return [{ title: "Form 140 (26Q) Deductee Details", columns: cols, rows, text: [0, 1, 2, 3, 4, 5, 6, 10, 11, 12, 13, 14, 15], right: cols.map((_, i) => [7, 8, 9].includes(i)) }];
  }, [base, filters]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    { ...excelItem("Form 140 (26Q) Deductee Details", scope, load140, setError), label: "Excel for Form 140 (26Q) Deductee Details" },
    {
      label: "Suppliers Without PAN…",
      onClick: () => {
        setShow("no_pan");
        setView("deductees");
        setPage(1);
      },
    },
    columns.item,
  ];

  const s = data?.summary;
  const pickQuarter = (v: string) => {
    const q = qs.find((x) => x.value === v);
    setQuarter(v);
    if (q) {
      setFrom(q.from);
      setTo(q.to < today() ? q.to : today());
    }
    setPage(1);
  };
  const groups = view !== "entries" ? (data?.results as Group[] | undefined) : undefined;
  const lines = view === "entries" ? (data?.results as Line[] | undefined) : undefined;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: TDS deducted on purchase bills, taken back on debit notes and added by TDS Adjustments, by section and supplier, for depositing and the quarterly return (Form 140, earlier 26Q).`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Quarter
            <Combobox ariaLabel="Quarter" options={qs.map((q) => ({ value: q.value, label: q.label }))} value={quarter} empty="Pick dates" onChange={pickQuarter} />
          </label>
          <label>
            Credit Date From
            <input
              type="date"
              value={from}
              max="9999-12-31"
              onChange={(e) => {
                setQuarter("");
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
                setQuarter("");
                change(setTo)(e.target.value);
              }}
            />
          </label>
          <label>
            Section
            <Combobox ariaLabel="Section" options={(data?.sections ?? []).map((x) => ({ value: x.code, label: x.label }))} value={section} empty="All sections" onChange={change(setSection)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label>
            View
            <Combobox ariaLabel="View" options={VIEWS} value={view} onChange={(v) => change(setView)(v || "entries")} />
          </label>
          <label>
            Show Only
            <Combobox ariaLabel="Show Only" options={SHOW} value={show} empty="All lines" onChange={change(setShow)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={below} onChange={(e) => change(setBelow)(e.target.checked)} /> Include Bills Below Limit (No TDS)
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">TDS Deducted ₹</span>
            <span className="stat-value">{rupees(s.tds)}</span>
            <span className="stat-note">{plural(s.lines, "entry", "entries")} in the dates</span>
          </div>
          <div className="stat">
            <span className="stat-label">Amount Credited ₹</span>
            <span className="stat-value">{rupees(s.base)}</span>
            <span className="stat-note">bills less debit notes</span>
          </div>
          <div className="stat">
            <span className="stat-label">Deductees</span>
            <span className="stat-value">{s.deductees.toLocaleString("en-IN")}</span>
            <span className="stat-note">{s.no_pan ? `${s.no_pan} without PAN (higher rate)` : "all with PAN"}</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">To Deposit{s.to_deposit_by ? ` by ${dmy(s.to_deposit_by)}` : ""} ₹</span>
            <span className="stat-value">{rupees(s.to_deposit)}</span>
            <span className="stat-note">not yet due</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Overdue ₹</span>
            <span className={`stat-value ${Number(s.overdue) ? "bad" : ""}`}>{rupees(s.overdue)}</span>
            <span className="stat-note">interest 1.5% a month if late: ₹{rupees(s.interest)}</span>
          </div>
          <div className="stat info">
            <span className="stat-label">Form 140 for {s.quarter} Due</span>
            <span className="stat-value">{dmy(s.return_due)}</span>
            <span className="stat-note">{s.last_filed ? `${s.last_filed.quarter} marked "Return Filed" on ${dmy(s.last_filed.filed_on)}` : 'no quarter marked "Return Filed" yet'}</span>
          </div>
        </div>
      )}
      {view === "entries" ? (
        <div className="report-scroll">
          <table className="report pick tds-register" data-title={title}>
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
              {lines && lines.length === 0 && (
                <tr>
                  <td colSpan={shown.length} className="small">
                    {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : "No TDS in these dates."}
                  </td>
                </tr>
              )}
              {lines?.map((r) => (
                <tr key={`${r.kind}-${r.id}-${r.section}`} className={Number(r.tds) < 0 ? "minus" : undefined}>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
              ))}
              {lines && lines.length > 0 && data && (
                <tr className="report-total">
                  {shown.map((c, i) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {i === 0 ? `Total: ${plural(data.count, "line", "lines")}${s?.below ? ` (${s.below} below limit)` : ""}` : c.key === "base" ? rupees(data.totals.base) : c.key === "tds" ? rupees(data.totals.tds) : ""}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="report-scroll">
          <table className="report pick tds-register" data-title={title}>
            <thead>
              <tr>
                {view === "deductees" && <th>Deductee · PAN · Type</th>}
                <th>Section</th>
                <th className="num">Entries</th>
                <th className="num">Amount Credited ₹</th>
                <th className="num">TDS ₹</th>
                <th>Deposit By</th>
              </tr>
            </thead>
            <tbody>
              {groups && groups.length === 0 && (
                <tr>
                  <td colSpan={6} className="small">
                    No TDS in these dates.
                  </td>
                </tr>
              )}
              {groups?.map((g) => (
                <tr key={`${g.supplier_id ?? ""}-${g.section}`}>
                  {view === "deductees" && (
                    <td>
                      {g.supplier}
                      <div className="small">
                        {g.pan || "No PAN"} · {g.deductee_type}
                      </div>
                    </td>
                  )}
                  <td>
                    <SectionCell s={g} />
                  </td>
                  <td className="num">{g.entries}</td>
                  <td className="num">{rupees(g.base)}</td>
                  <td className="num">
                    <b>{rupees(g.tds)}</b>
                  </td>
                  <td className="nowrap">{dmy(g.deposit_by)}</td>
                </tr>
              ))}
              {groups && groups.length > 0 && data && (
                <tr className="report-total">
                  <td colSpan={view === "deductees" ? 3 : 2}>Total</td>
                  <td className="num">{rupees(data.totals.base)}</td>
                  <td className="num">{rupees(data.totals.tds)}</td>
                  <td />
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      <Pager data={data} noun={view === "entries" ? "lines" : view} onPage={setPage} />
      {s && (s.by_section.length > 0 || s.deposit.length > 0) && (
        <div className="tds-boxes">
          <Section title="By Section">
            <table className="report">
              <thead>
                <tr>
                  <th>Section</th>
                  <th className="num">Entries</th>
                  <th className="num">Amount Credited ₹</th>
                  <th className="num">TDS ₹</th>
                  <th>Deposit By</th>
                </tr>
              </thead>
              <tbody>
                {s.by_section.map((g) => (
                  <tr key={g.section}>
                    <td>
                      <SectionCell s={g} />
                    </td>
                    <td className="num">{g.entries}</td>
                    <td className="num">{rupees(g.base)}</td>
                    <td className="num">
                      <b>{rupees(g.tds)}</b>
                    </td>
                    <td className="nowrap">{dmy(g.deposit_by)}</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total</td>
                  <td className="num">{s.lines}</td>
                  <td className="num">{rupees(s.base)}</td>
                  <td className="num">{rupees(s.tds)}</td>
                  <td />
                </tr>
              </tbody>
            </table>
          </Section>
          <Section title="Deposit Due">
            <table className="report">
              <thead>
                <tr>
                  <th>Month Deducted</th>
                  <th>Due Date</th>
                  <th className="num">TDS ₹</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {s.deposit.length === 0 && (
                  <tr>
                    <td colSpan={4} className="small">
                      Nothing to deposit in these dates.
                    </td>
                  </tr>
                )}
                {s.deposit.map((m) => (
                  <tr key={m.month}>
                    <td className="nowrap">{monthName(m.month)}</td>
                    <td className="nowrap">{dmy(m.due)}</td>
                    <td className="num">{rupees(m.tds)}</td>
                    <td>
                      <span className={`pill ${STATUS_PILL[m.status]}`}>{m.status_label}</span>
                      <div className="small">{m.by_section.map((x) => `${x.section} ${rupees(x.tds)}`).join(" · ")}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">
              March deductions are due by 30 April. Each section is paid on its own challan. "Deposited" with the challan number fills in once challan entry is built (a later step); until then a line shows "Deposited" only when its quarter is
              marked "Return Filed" in TDS Check.
            </p>
          </Section>
        </div>
      )}
      <p className="small no-print">
        Each line is one section on one entry: a bill's TDS lines, a debit note taking TDS back (red, minus), or a TDS Adjustment. "Credit Date" is the bill's posting date. Sections show the Income-tax Act 2025 number with the old one under
        it. "Reason (Form 140)" is the code the return asks for when TDS is at a higher rate or nil. "View: Sections" and "View: Deductees" give one line per section, or per supplier and section. "Excel for Form 140 (26Q) Deductee Details"
        gives the deductee rows in the return's order to hand to the return software or the CA. Click an entry number to open it.
      </p>
    </section>
  );
}
