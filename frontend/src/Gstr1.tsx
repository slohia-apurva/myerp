import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { usePrintMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { EntryLink, dmy, rupees } from "./Reports";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem } from "./PurchaseReports";

type Row = Record<string, string | number | boolean | null>;
type SummaryRow = { key: string; table: string; what: string; docs: number; taxable: string; igst: string; cgst: string; sgst: string };
type Check = { level: "bad" | "warn" | "ok"; title: string; items: string[]; more: number; hint: string };
type Return = {
  company_name: string;
  period: string;
  gstin: string;
  gstins: { gstin: string; state: string; branches: string[] }[];
  due: string;
  filed: { on: string; arn: string } | null;
  summary: SummaryRow[];
  totals: Record<"taxable" | "igst" | "cgst" | "sgst" | "tax" | "books_tax", string> & { invoices: number; credit_notes: number };
  checks: Check[];
  to_fix: number;
  tab_counts: Record<string, number>;
};
type TabPage = Return & Paged<Row> & { tab: string };

/** A column of a table tab: its key, heading, and how it shows. */
type Col = [key: string, label: string, kind?: "num" | "money" | "date" | "rate" | "doc"];
const MONEY: Col[] = [
  ["taxable", "Taxable ₹", "money"],
  ["igst", "IGST ₹", "money"],
  ["cgst", "CGST ₹", "money"],
  ["sgst", "SGST ₹", "money"],
];
const INVOICE: Col[] = [
  ["gstin", "Customer GSTIN"],
  ["customer", "Customer"],
  ["number", "Invoice No", "doc"],
  ["date", "Invoice Date", "date"],
  ["pos", "Place of Supply"],
  ["value", "Invoice Value ₹", "money"],
  ["rate", "Rate", "rate"],
];
const TABS: [key: string, label: string, cols: Col[]][] = [
  ["b2b", "B2B", [...INVOICE, ...MONEY, ["irn", "E-invoice"]]],
  ["b2cl", "B2CL", [...INVOICE.slice(1), ...MONEY.slice(0, 2)]],
  [
    "exp",
    "Exports",
    [["exp_typ", "Type"], ...INVOICE.slice(1), ["port", "Port Code"], ["sb_no", "Shipping Bill No"], ["sb_date", "Shipping Bill Date", "date"], ...MONEY.slice(0, 2), ["irn", "E-invoice"]],
  ],
  ["sez", "SEZ", [...INVOICE, ["inv_typ", "Type"], ...MONEY.slice(0, 2), ["irn", "E-invoice"]]],
  ["b2cs", "B2CS", [["type", "Supply"], ["pos", "Place of Supply"], ["rate", "Rate", "rate"], ...MONEY]],
  ["nil", "Nil Rated", [["what", "Supply"], ["nil", "Nil Rated ₹", "money"]]],
  [
    "cdnr",
    "Credit Notes – Registered",
    [["gstin", "Customer GSTIN"], ["customer", "Customer"], ["number", "Note No", "doc"], ["date", "Note Date", "date"], ["against", "Against Invoice"], ["pos", "Place of Supply"], ["value", "Note Value ₹", "money"], ["rate", "Rate", "rate"], ...MONEY],
  ],
  [
    "cdnur",
    "Credit Notes – Unregistered",
    [["ur_type", "Type"], ["customer", "Customer"], ["number", "Note No", "doc"], ["date", "Note Date", "date"], ["against", "Against Invoice"], ["pos", "Place of Supply"], ["value", "Note Value ₹", "money"], ["rate", "Rate", "rate"], ...MONEY],
  ],
  [
    "hsn_b2b",
    "HSN – B2B",
    [["hsn", "HSN"], ["desc", "Description"], ["uqc", "UQC"], ["qty", "Total Quantity", "num"], ["rate", "Rate", "rate"], ["value", "Total Value ₹", "money"], ...MONEY],
  ],
  [
    "hsn_b2c",
    "HSN – B2C",
    [["hsn", "HSN"], ["desc", "Description"], ["uqc", "UQC"], ["qty", "Total Quantity", "num"], ["rate", "Rate", "rate"], ["value", "Total Value ₹", "money"], ...MONEY],
  ],
  [
    "docs",
    "Documents",
    [["nature", "Nature of Document"], ["series", "Series"], ["from", "From"], ["to", "To"], ["total", "Total", "num"], ["cancelled", "Cancelled", "num"], ["net", "Net Issued", "num"]],
  ],
];
const lastMonth = () => {
  const d = new Date();
  d.setDate(0);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};
const monthName = (p: string) => (p ? new Date(`${p}-01T00:00:00`).toLocaleDateString("en-IN", { month: "long", year: "numeric" }) : "");
const isCredit = (tab: string) => tab === "cdnr" || tab === "cdnur";

function text(r: Row, [key, , kind]: Col): string {
  const v = r[key];
  if (v === null || v === undefined || v === "") return "";
  if (key === "irn") return v ? "IRN ✓" : "No IRN";
  if (kind === "money") return rupees(String(v));
  if (kind === "date") return dmy(String(v));
  if (kind === "rate") return `${v}%`;
  return String(v);
}

/** Reports › Sales › GST and E-invoice › GSTR-1 Return (Sidharth, 2026-12-15, preview mockups/gstr-1/1):
 * one GSTIN's month in the portal's tables, the checks before filing, the JSON to upload and
 * "Mark as Filed…". */
export function Gstr1Page({ companyId, canMark }: { companyId: number; canMark: boolean }) {
  const [period, setPeriod] = useKept("Gstr1.period", lastMonth());
  const [gstin, setGstin] = useKept("Gstr1.gstin", "");
  const [tab, setTab] = useKept("Gstr1.tab", "b2b");
  const [page, setPage] = useKept("Gstr1.page", 1);
  const [searches, setSearches] = useState<Record<string, string>>({});
  const [data, setData] = useState<TabPage | null>(null);
  const [error, setError] = useState<unknown>("");
  const [marking, setMarking] = useState(false);
  const [reload, setReload] = useState(0);

  const query = useMemo(() => {
    const q = new URLSearchParams({ period });
    if (gstin) q.set("gstin", gstin);
    return q.toString();
  }, [period, gstin]);
  const base = `v1/companies/${companyId}/gstr-1/`;
  const cols = TABS.find((t) => t[0] === tab)?.[2] ?? TABS[0][2];
  useEffect(() => {
    setError("");
    const s = new URLSearchParams(query);
    s.set("tab", tab);
    s.set("page", String(page));
    Object.entries(searches).forEach(([k, v]) => v && s.set(k, v));
    api<TabPage>(`${base}?${s}`).then((d) => {
      setData(d);
      if (!gstin && d.gstin) setGstin(d.gstin);
    }, setError);
  }, [base, query, tab, page, searches, reload]);

  const onSearch = useCallback(
    (values: string[]) => {
      const next: Record<string, string> = {};
      cols.forEach((c, i) => values[i] && (next[c[0]] = values[i]));
      setSearches(next);
      setPage(1);
    },
    [cols],
  );

  const title = "GSTR-1 Return";
  const scope = [data?.company_name, data?.gstin, monthName(period)].filter(Boolean).join(" · ");
  // Print, PDF and Excel: the summary, then every table in full.
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const head = await api<Return>(`${base}?${query}`);
    const sheets: PrintSheet["sheets"] = [
      {
        title: "Summary by Table",
        columns: ["Table", "What", "Docs", "Taxable ₹", "IGST ₹", "CGST ₹", "SGST ₹"],
        rows: head.summary.map((s) => [s.table, s.what, String(s.docs), ...[s.taxable, s.igst, s.cgst, s.sgst].map((v) => (v ? rupees(v) : ""))]),
        text: [0, 1],
        right: [false, false, true, true, true, true, true],
      },
    ];
    for (const [key, label, tc] of TABS) {
      if (!head.tab_counts[key]) continue;
      const d = await api<TabPage>(`${base}?${query}&tab=${key}&all=1`);
      sheets.push({
        title: label,
        columns: tc.map((c) => c[1]),
        rows: d.results.map((r) => tc.map((c) => text(r, c))),
        text: tc.map((c, i) => (c[2] === "money" || c[2] === "num" || c[2] === "rate" ? -1 : i)).filter((i) => i >= 0),
        right: tc.map((c) => c[2] === "money" || c[2] === "num" || c[2] === "rate"),
      });
    }
    return sheets;
  }, [base, query]);
  const printing = usePrintMenu({ title, scope, load });
  const jsonUrl = `${API_ROOT}/${base}json/?${query}`;
  const menu: MenuItem[] = [{ label: "Download GSTR-1 JSON", href: jsonUrl, disabled: !data }, ...printing.items, excelItem(title, scope, load, setError)];

  const t = data?.totals;
  const tax = t ? rupees(t.tax) : "";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: the outward supplies of one GSTIN for one month, table by table as the GST portal asks, ready to upload as JSON.`}
        actions={printing.menu(menu)}
      />
      {printing.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Return Period
            <input
              type="month"
              value={period}
              onChange={(e) => {
                setPeriod(e.target.value);
                setPage(1);
              }}
            />
          </label>
          <label>
            GSTIN
            <Combobox
              ariaLabel="GSTIN"
              options={(data?.gstins ?? []).map((g) => ({ value: g.gstin, label: `${g.gstin} · ${g.state}${g.branches.length ? ` (${g.branches.join(", ")})` : ""}` }))}
              value={gstin}
              onChange={(v) => {
                setGstin(v);
                setPage(1);
              }}
            />
          </label>
          {data && (
            <span className={`pill ${data.filed ? "on" : "warn"} report-tick`}>
              {data.filed ? `Filed on ${dmy(data.filed.on)}${data.filed.arn ? ` · ARN ${data.filed.arn}` : ""}` : `Not filed · due ${dmy(data.due)}`}
            </span>
          )}
          <span className="report-tick">
            <a className="button" href={jsonUrl}>
              Download GSTR-1 JSON
            </a>{" "}
            {canMark && (
              <button type="button" className="secondary" onClick={() => setMarking(true)} disabled={!data?.gstin}>
                {data?.filed ? "Change Filing…" : "Mark as Filed…"}
              </button>
            )}
          </span>
        </div>
      </Section>
      <ErrorNote error={error} />
      {data && !data.gstin && <p className="small">This company has no GSTIN yet: set it on the company or its branches (Admin › Company).</p>}
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Invoices</span>
            <span className="stat-value">{t.invoices.toLocaleString("en-IN")}</span>
            {t.credit_notes > 0 && <span className="stat-note">{t.credit_notes} credit {t.credit_notes === 1 ? "note" : "notes"}</span>}
          </div>
          <div className="stat">
            <span className="stat-label">Taxable Value ₹</span>
            <span className="stat-value">{rupees(t.taxable)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">IGST ₹</span>
            <span className="stat-value">{rupees(t.igst)}</span>
          </div>
          <div className="stat">
            <span className="stat-label">CGST + SGST ₹</span>
            <span className="stat-value">{rupees((Number(t.cgst) + Number(t.sgst)).toFixed(2))}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Total Tax ₹</span>
            <span className="stat-value">{tax}</span>
            <span className="stat-note">{t.tax === t.books_tax ? "matches Output GST ledgers ✓" : `ledgers ₹${rupees(t.books_tax)}`}</span>
          </div>
          <div className={`stat${data.to_fix ? " warn" : ""}`}>
            <span className="stat-label">To Fix Before Filing</span>
            <span className="stat-value">{data.to_fix}</span>
            <span className="stat-note">see "Check Before Filing"</span>
          </div>
        </div>
      )}
      {data && (
        <div className="tds-boxes gstr1-boxes">
          <Section title="Summary by Table">
            <table className="report">
              <thead>
                <tr>
                  <th>Table</th>
                  <th>What</th>
                  <th className="num">Docs</th>
                  <th className="num">Taxable ₹</th>
                  <th className="num">IGST ₹</th>
                  <th className="num">CGST ₹</th>
                  <th className="num">SGST ₹</th>
                </tr>
              </thead>
              <tbody>
                {data.summary.map((s) => (
                  <tr key={s.key} className={isCredit(s.key) ? "minus" : undefined}>
                    <td>{s.table}</td>
                    <td>
                      <a
                        href={`#${s.key}`}
                        onClick={(e) => {
                          e.preventDefault();
                          setTab(s.key);
                          setPage(1);
                          setSearches({});
                        }}
                      >
                        {s.what}
                      </a>
                    </td>
                    <td className="num">{s.docs}</td>
                    {[s.taxable, s.igst, s.cgst, s.sgst].map((v, i) => (
                      <td key={i} className="num">
                        {v ? rupees(v) : ""}
                      </td>
                    ))}
                  </tr>
                ))}
                {t && (
                  <tr className="report-total">
                    <td />
                    <td>Total</td>
                    <td className="num">{t.invoices + t.credit_notes}</td>
                    <td className="num">{rupees(t.taxable)}</td>
                    <td className="num">{rupees(t.igst)}</td>
                    <td className="num">{rupees(t.cgst)}</td>
                    <td className="num">{rupees(t.sgst)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </Section>
          <Section title={`Check Before Filing (${data.to_fix})`}>
            <ul className="gstr1-checks">
              {data.checks.map((c) => (
                <li key={c.title} className={c.level}>
                  <b>{c.title}</b>
                  {c.items.length > 0 && ` – ${c.items.join(", ")}${c.more ? ` and ${c.more} more` : ""}.`} {c.hint} {c.level === "ok" && "✓"}
                </li>
              ))}
            </ul>
          </Section>
        </div>
      )}
      {data && (
        <Section title="Details">
          <div className="recon-tabs" role="tablist">
            {TABS.map(([key, label]) => (
              <button
                key={key}
                type="button"
                role="tab"
                aria-selected={tab === key}
                className={tab === key ? "on" : ""}
                onClick={() => {
                  setTab(key);
                  setPage(1);
                  setSearches({});
                }}
              >
                {label} ({data.tab_counts[key] ?? 0})
              </button>
            ))}
          </div>
          <div className="report-scroll">
            <table className="report" data-title={TABS.find((x) => x[0] === tab)?.[1]}>
              <thead>
                <ColumnSearch key={tab} onSearch={onSearch} />
                <tr>
                  {cols.map((c) => (
                    <th key={c[0]} className={c[2] && c[2] !== "date" && c[2] !== "doc" ? "num" : undefined}>
                      {c[1]}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.results.length === 0 && (
                  <tr>
                    <td colSpan={cols.length} className="small">
                      Nothing in this table for the month.
                    </td>
                  </tr>
                )}
                {data.results.map((r, n) => (
                  <tr key={n} className={isCredit(tab) ? "minus" : undefined}>
                    {cols.map((c) => (
                      <td key={c[0]} className={c[2] && c[2] !== "date" && c[2] !== "doc" ? "num" : "nowrap"}>
                        {c[2] === "doc" ? (
                          <EntryLink
                            companyId={companyId}
                            entry={
                              isCredit(tab)
                                ? { type: "credit_note", type_label: "Credit Note", id: Number(r.id), number: String(r.number), page: "credit-notes" }
                                : { type: "sales_invoice", type_label: "Sales Invoice", id: Number(r.id), number: String(r.number), page: "sales-invoices" }
                            }
                          />
                        ) : c[0] === "irn" ? (
                          <span className={`pill ${r.irn ? "on" : "warn"}`}>{text(r, c)}</span>
                        ) : (
                          text(r, c)
                        )}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager data={data} noun="lines" onPage={setPage} />
        </Section>
      )}
      {marking && data && (
        <MarkFiled
          companyId={companyId}
          period={data.period}
          gstin={data.gstin}
          filed={data.filed}
          onClose={() => setMarking(false)}
          onDone={() => {
            setMarking(false);
            setReload((n) => n + 1);
          }}
        />
      )}
      <p className="small no-print">
        One return per GSTIN: an invoice belongs to the GSTIN of its "Bill From" branch. Invoices go into tables by the customer's GST type and the invoice: B2B (registered), B2CL (unregistered, interstate, over ₹1 lakh), B2CS (other
        unregistered, summed by state and rate), Exports and SEZ. Credit notes to registered customers go in CDNR; to unregistered ones in CDNUR when the invoice was B2CL or an export, else they lower B2CS. "Download GSTR-1 JSON" gives the
        file to upload on the GST portal (Returns › GSTR-1 › Prepare Offline › Upload). "Mark as Filed…" keeps the filing date and ARN; it does not lock the month.
      </p>
    </section>
  );
}

function MarkFiled(props: { companyId: number; period: string; gstin: string; filed: Return["filed"]; onClose: () => void; onDone: () => void }) {
  const [on, setOn] = useState(props.filed?.on ?? new Date().toISOString().slice(0, 10));
  const [arn, setArn] = useState(props.filed?.arn ?? "");
  const [error, setError] = useState<unknown>("");
  const url = `v1/companies/${props.companyId}/gstr-1/filed/`;
  const save = () => {
    setError("");
    api(url, { period: props.period, gstin: props.gstin, filed_on: on, arn }).then(props.onDone, setError);
  };
  const remove = () => {
    setError("");
    api(`${url}?period=${props.period}&gstin=${props.gstin}`, undefined, "DELETE").then(props.onDone, setError);
  };
  return (
    <div className="popup-back" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && props.onClose()}>
      <div className="popup" role="dialog" aria-modal="true" aria-label="Mark as Filed">
        <h3>
          Mark GSTR-1 as Filed: {props.gstin}, {monthName(props.period)}
        </h3>
        <div className="row">
          <label>
            <span className="req">Filed On</span>
            <input type="date" value={on} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setOn(e.target.value)} />
          </label>
          <label>
            ARN
            <input value={arn} maxLength={20} onChange={(e) => setArn(e.target.value)} placeholder="From the portal's acknowledgement" />
          </label>
        </div>
        <ErrorNote error={error} />
        <div className="popup-actions">
          <button type="button" onClick={save} disabled={!on}>
            Save
          </button>
          {props.filed && (
            <button type="button" className="link danger" onClick={remove}>
              Remove Filing
            </button>
          )}
          <button type="button" className="secondary" onClick={props.onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
