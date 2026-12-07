import { useEffect, useMemo, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { openTab } from "./Master";
import { excelItem } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";
import { useScheduleEmail } from "./ReportSchedules";

/** Reports › Purchase › Supplier-wise › Supplier Complaints (Sidharth, 2026-12-06, preview
 * mockups/supplier-complaints/3 v2): the complaints raised in a period, by supplier, complaint
 * type, item, item group or month; each count opens the complaints behind it. Served by
 * buying/complaint_analysis.py. */

type Row = {
  key: string;
  id: number | null;
  label: string;
  bills: number | null;
  complaints: number;
  pct: string | null;
  main: string;
  open: number;
  late: number;
  value: string;
  recovered: string;
  avg_days: string | null;
  last: string | null;
};
type Data = {
  company_name: string;
  from: string;
  to: string;
  by: string;
  by_label: string;
  has_bills: boolean;
  main_label: string;
  summary: { complaints: number; bills: number; pct: string | null; open: number; late: number; value: string; recovered: string; recovered_pct: string | null; avg_days: string | null };
  rows: Row[];
  types: string[];
  suppliers: { id: number; name: string }[];
};

const SHOW_BY = [
  { value: "supplier", label: "Supplier" },
  { value: "type", label: "Complaint Type" },
  { value: "item", label: "Item" },
  { value: "group", label: "Item Group" },
  { value: "month", label: "Month" },
];
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
function yearStart(): string {
  const now = new Date();
  return iso(new Date(now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1, 3, 1));
}
const pc = (v: string | null) => (v === null ? "" : `${Number(v)}%`);
const lastDay = (month: string) => {
  const [y, m] = month.split("-").map(Number);
  return iso(new Date(y, m, 0));
};

export function SupplierComplaintsAnalysisPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("ComplaintAnalysis.from", yearStart());
  const [to, setTo] = useKept("ComplaintAnalysis.to", iso(new Date()));
  const [by, setBy] = useKept("ComplaintAnalysis.by", "supplier");
  const [type, setType] = useKept("ComplaintAnalysis.type", "");
  const [supplier, setSupplier] = useKept("ComplaintAnalysis.supplier", "");
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<unknown>("");
  const params = useMemo(() => ({ by, type, supplier }), [by, type, supplier]);
  useEffect(() => {
    setError("");
    const q = new URLSearchParams({ from, to, ...params });
    api<Data>(`v1/companies/${companyId}/supplier-complaints-analysis/?${q}`).then(setData, setError);
  }, [companyId, from, to, params]);

  // The complaints behind a number: the list, narrowed to this row and these dates.
  const behind = (r: Row | null) => {
    const q = new URLSearchParams({ of_from: from, of_to: to });
    if (supplier) q.set("of_supplier", supplier);
    if (type) q.set("of_type", type);
    if (r && data) {
      if (data.by === "supplier" && r.id) q.set("of_supplier", String(r.id));
      if (data.by === "type") q.set("of_type", r.label);
      if (data.by === "item" && r.id) q.set("of_item", String(r.id));
      if (data.by === "group" && r.id) q.set("of_group", String(r.id));
      if (data.by === "month") {
        q.set("of_from", `${r.key}-01` < from ? from : `${r.key}-01`);
        q.set("of_to", lastDay(r.key) > to ? to : lastDay(r.key));
      }
    }
    return `#/companies/${companyId}/supplier-complaints?${q}`;
  };
  const link = (r: Row | null, text: string | number) => {
    const href = behind(r);
    return (
      <a
        href={href}
        onClick={(e) => {
          if (e.ctrlKey || e.metaKey) return;
          e.preventDefault();
          openTab(href);
        }}
      >
        {text}
      </a>
    );
  };

  const bills = !!data?.has_bills;
  const columns = data ? [data.by_label, ...(bills ? ["Bills", "Complaints", "% of Bills"] : ["Complaints"]), data.main_label, "Open", "Value Affected ₹", "Recovered ₹", "Avg Days to Settle", "Last Complaint"] : [];
  const scope = data ? `${data.company_name} · ${dmy(data.from)} to ${dmy(data.to)} · By ${data.by_label}` : "";
  const read = (): PrintSheet["sheets"] => {
    if (!data) return [];
    const s = data.summary;
    const rows = data.rows.map((r) => [
      r.label,
      ...(bills ? [String(r.bills ?? 0), String(r.complaints), pc(r.pct)] : [String(r.complaints)]),
      r.main,
      String(r.open),
      rupees(r.value),
      rupees(r.recovered),
      r.avg_days ?? "",
      dmy(r.last),
    ]);
    rows.push(["Total", ...(bills ? [String(s.bills), String(s.complaints), pc(s.pct)] : [String(s.complaints)]), "", String(s.open), rupees(s.value), rupees(s.recovered), s.avg_days ?? "", ""]);
    return [{ title: "Supplier Complaints Analysis", columns, rows, text: [0, bills ? 4 : 2] }];
  };
  const print = usePrintMenu({ title: "Supplier Complaints Analysis", scope, read });
  const supplierName = data?.suppliers.find((x) => String(x.id) === supplier)?.name ?? "";
  const settings = [`Show By: ${SHOW_BY.find((x) => x.value === by)?.label ?? by}`, type && `Complaint Type: ${type}`, supplierName && `Supplier: ${supplierName}`].filter(Boolean).join(" · ");
  const schedule = useScheduleEmail({ report: "supplier-complaints-analysis", title: "Supplier Complaints Analysis", company: companyId, params, settings });
  const menu = [...print.items, excelItem("Supplier Complaints Analysis", scope, () => Promise.resolve(read()), setError), schedule.item];
  const s = data?.summary;
  return (
    <section className="page">
      <PageHeader
        title="Supplier Complaints Analysis"
        sub={`${data?.company_name ?? ""}: the complaints raised against suppliers in the dates picked, how many are still open, the value affected (before GST), what was recovered and how long they took to settle.`}
        actions={
          <>
            <ActionsMenu items={menu} />
            {schedule.panel}
          </>
        }
      />
      {print.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => setFrom(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => setTo(e.target.value)} />
          </label>
          <label>
            Show By
            <Combobox ariaLabel="Show By" options={SHOW_BY} value={by} onChange={(v) => setBy(v || "supplier")} />
          </label>
          <label>
            Complaint Type
            <Combobox ariaLabel="Complaint Type" options={(data?.types ?? []).map((t) => ({ value: t, label: t }))} value={type} empty="All types" onChange={setType} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={(data?.suppliers ?? []).map((x) => ({ value: String(x.id), label: x.name }))} value={supplier} empty="All suppliers" onChange={setSupplier} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Complaints</span>
            <span className="stat-value">{link(null, s.complaints)}</span>
            <span className="stat-note">
              on {s.bills.toLocaleString("en-IN")} {s.bills === 1 ? "bill" : "bills"}
              {s.pct !== null ? ` (${pc(s.pct)})` : ""}
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Open</span>
            <span className={`stat-value${s.open ? " rate-up" : ""}`}>{s.open}</span>
            <span className="stat-note">{s.late ? `${s.late} past the reply date` : "none past the reply date"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Value Affected</span>
            <span className="stat-value">₹{rupees(s.value)}</span>
            <span className="stat-note">before GST</span>
          </div>
          <div className="stat">
            <span className="stat-label">Recovered</span>
            <span className="stat-value">₹{rupees(s.recovered)}</span>
            <span className="stat-note">{s.recovered_pct !== null ? `${pc(s.recovered_pct)} of affected` : ""}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Avg Days to Settle</span>
            <span className="stat-value">{s.avg_days === null ? "—" : Number(s.avg_days)}</span>
            <span className="stat-note">resolved or closed ones</span>
          </div>
        </div>
      )}
      {data && (
        <Section title={`By ${data.by_label}`}>
          {data.rows.length === 0 ? (
            <p className="small">No complaints sent in these dates.</p>
          ) : (
            <table className="report" data-title="Supplier Complaints Analysis">
              <thead>
                <tr>
                  {columns.map((c, i) => (
                    <th key={c} className={i > 0 && c !== data.main_label && c !== "Last Complaint" ? "num" : undefined}>
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r) => (
                  <tr key={r.key}>
                    <td>{r.label}</td>
                    {bills && <td className="num">{r.bills ?? 0}</td>}
                    <td className="num">{link(r, r.complaints)}</td>
                    {bills && <td className={`num${Number(r.pct) >= 10 ? " rate-up" : ""}`}>{pc(r.pct)}</td>}
                    <td>{r.main}</td>
                    <td className="num">
                      {r.open}
                      {r.late > 0 && <div className="small rate-up">{r.late} past reply date</div>}
                    </td>
                    <td className="num">{rupees(r.value)}</td>
                    <td className="num">{rupees(r.recovered)}</td>
                    <td className="num">{r.avg_days === null ? "" : Number(r.avg_days).toFixed(1)}</td>
                    <td>{dmy(r.last)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td>
                    <b>Total</b>
                  </td>
                  {bills && (
                    <td className="num">
                      <b>{s?.bills}</b>
                    </td>
                  )}
                  <td className="num">
                    <b>{s?.complaints}</b>
                  </td>
                  {bills && (
                    <td className="num">
                      <b>{pc(s?.pct ?? null)}</b>
                    </td>
                  )}
                  <td />
                  <td className="num">
                    <b>{s?.open}</b>
                  </td>
                  <td className="num">
                    <b>{rupees(s?.value ?? "0")}</b>
                  </td>
                  <td className="num">
                    <b>{rupees(s?.recovered ?? "0")}</b>
                  </td>
                  <td className="num">
                    <b>{s?.avg_days === null || s?.avg_days === undefined ? "" : Number(s.avg_days).toFixed(1)}</b>
                  </td>
                  <td />
                </tr>
              </tfoot>
            </table>
          )}
          <p className="small no-print">
            Complaint types are put together ignoring capitals and extra spaces. By item and item group a complaint counts once for each of its items, with the value of those lines; what was recovered is shared out the same way. Bills are the
            supplier's bills dated in the period. Click a count to see the complaints behind it.
          </p>
        </Section>
      )}
    </section>
  );
}
