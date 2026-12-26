import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, upload, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { EntryLink, dmy, rupees } from "./Reports";

/** Reports › Purchase › GSTR-2B Reconciliation (Sidharth, 2026-12-01, preview
 * mockups/gstr-2b/3): our bills against the GSTR-2B the suppliers filed; each line is
 * accepted, kept pending or rejected, and what is not settled carries to the next month. */

type Row = {
  id: string;
  match: string;
  match_label: string;
  earlier: string;
  kind: string;
  supplier: string;
  gstin: string;
  bill_no: string;
  bill_no_2b: string;
  date: string | null;
  date_2b: string | null;
  doc: { type: string; id: number; number: string } | null;
  taxable_books: string | null;
  taxable_2b: string | null;
  gst_books: string | null;
  gst_2b: string | null;
  diff: string;
  itc: string;
  why: string;
  action: string;
  action_label: string;
  action_by: string;
  claim: string | null;
  settled_in: string | null;
  reason: string;
  note: string;
};
type SupplierRow = {
  gstin: string;
  supplier: string;
  lines: number;
  taxable_books: string;
  taxable_2b: string;
  gst_books: string;
  gst_2b: string;
  diff: string;
  not_in_2b: number;
  not_in_books: number;
  differs: number;
  to_settle: number;
};
type Summary = {
  accepted: number;
  accepted_itc: string;
  to_settle: number;
  pending: number;
  pending_earlier: number;
  at_risk: string;
  at_risk_count: number;
  rejected: number;
  rejected_itc: string;
  to_claim: string;
  tabs: Record<string, number>;
};
type Recon = Paged<Row | SupplierRow> & {
  company_name: string;
  gstins: { gstin: string; name: string }[];
  periods: string[];
  period: string;
  gstin: string;
  upload: { file_name: string; generated_on: string | null; uploaded_by: string; uploaded_at: string; bills: number; notes: number } | null;
  summary: Summary;
  totals: Record<string, string>;
  can_act: boolean;
};

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const shortMonth = (ym: string) => (ym ? `${MONTHS[Number(ym.slice(5, 7)) - 1].slice(0, 3)} ${ym.slice(0, 4)}` : "");
const monthName = (ym: string) => (ym ? `${MONTHS[Number(ym.slice(5, 7)) - 1]} ${ym.slice(0, 4)}` : "");
/** Last month: its GSTR-2B is made on the 14th of this one. */
function lastMonth(): string {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

const TABS: [string, string][] = [
  ["settle", "To Settle"],
  ["pending", "Kept Pending"],
  ["accepted", "Accepted"],
  ["rejected", "Rejected"],
  ["all", "All"],
];
const MATCH_OPTIONS = [
  { value: "matched", label: "Matched" },
  { value: "differs", label: "Amount or Date Differs" },
  { value: "probable", label: "Probable Match" },
  { value: "not_in_2b", label: "Not in 2B" },
  { value: "not_in_books", label: "Not in Books" },
  { value: "itc_na", label: "ITC Not Available" },
];
const VIEWS = [
  { value: "bills", label: "Bills" },
  { value: "suppliers", label: "Suppliers" },
];
const PILL: Record<string, string> = {
  matched: "on",
  amount: "warn",
  date: "warn",
  probable: "probable",
  not_in_2b: "bad",
  not_in_books: "info",
  itc_na: "bad",
};
const ACTION_PILL: Record<string, string> = { accepted: "solid", pending: "warn", rejected: "solid-bad" };
const PENDING_REASONS = ["Supplier to file the bill", "Supplier to correct the bill", "Goods not yet received", "Checking with the supplier", "Rate or quantity in dispute", "Other (see note)"];
const REJECT_REASONS = ["Not our purchase", "Wrong amount or tax", "Billed to the wrong GSTIN", "Duplicate bill", "Goods returned in full", "Other (see note)"];

const money = (v: string | null) => (v === null || v === undefined ? "" : rupees(v));
const nonZero = (v: string | null) => (v === null || Number(v) === 0 ? "" : rupees(v));

type Popup = { kind: "accept" | "pending" | "reject"; rows: Row[] };

export function Gstr2bPage({ companyId }: { companyId: number }) {
  const [period, setPeriod] = useKept("Gstr2b.period", lastMonth());
  const [gstin, setGstin] = useKept("Gstr2b.gstin", "");
  const [view, setView] = useKept("Gstr2b.view", "bills");
  const [match, setMatch] = useKept("Gstr2b.match", "");
  const [earlier, setEarlier] = useKept("Gstr2b.earlier", true);
  const [tab, setTab] = useKept("Gstr2b.tab", "settle");
  const [page, setPage] = useKept("Gstr2b.page", 1);
  const [data, setData] = useState<Recon | null>(null);
  const [error, setError] = useState<unknown>("");
  const [ticked, setTicked] = useState<Set<string>>(new Set());
  const [popup, setPopup] = useState<Popup | null>(null);
  const [busy, setBusy] = useState(false);
  const [reload, setReload] = useState(0);
  const file = useRef<HTMLInputElement>(null);
  const suppliersView = view === "suppliers";

  const docLink = useCallback(
    (r: Row) =>
      r.doc ? (
        <EntryLink
          companyId={companyId}
          entry={
            r.doc.type === "purchase_invoice"
              ? { type: "purchase_invoice", type_label: "Purchase Invoice", id: r.doc.id, number: r.doc.number, page: "purchase-invoices" }
              : { type: "debit_note", type_label: "Debit Note", id: r.doc.id, number: r.doc.number, page: "debit-notes" }
          }
        />
      ) : null,
    [companyId],
  );
  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "match",
        label: "Match",
        fixed: true,
        search: "match_text",
        cell: (r) => (
          <>
            <span className={`pill ${PILL[r.match] ?? ""}`}>{r.match_label}</span>
            {r.earlier && <div className="small">{r.earlier}</div>}
          </>
        ),
        text: (r) => [r.match_label, r.earlier].filter(Boolean).join(" · "),
      },
      {
        key: "supplier",
        label: "Supplier · GSTIN",
        standard: true,
        search: "supplier",
        cell: (r) => (
          <>
            {r.supplier}
            <div className="small">{r.gstin}</div>
          </>
        ),
        text: (r) => `${r.supplier} · ${r.gstin}`,
      },
      {
        key: "bill_no",
        label: "Bill No · Date Books · 2B",
        standard: true,
        search: "bill_no",
        cell: (r) => (
          <>
            {r.bill_no}
            {r.bill_no_2b && <div className="small">{r.bill_no_2b}</div>}
            <div className="small">{dmy(r.date)}</div>
            {r.date_2b && <div className="small">{dmy(r.date_2b)}</div>}
          </>
        ),
        text: (r) => [r.bill_no, r.bill_no_2b, dmy(r.date), dmy(r.date_2b)].filter(Boolean).join(" · "),
      },
      { key: "entry", label: "Entry No", standard: true, search: "entry", nowrap: true, cell: docLink, text: (r) => r.doc?.number ?? "" },
      {
        key: "taxable",
        label: "Taxable ₹ Books · 2B",
        standard: true,
        num: true,
        cell: (r) => <TwoFigures books={r.taxable_books} twoB={r.taxable_2b} />,
        text: (r) => [money(r.taxable_books), money(r.taxable_2b)].filter(Boolean).join(" · "),
      },
      {
        key: "gst",
        label: "GST ₹ Books · 2B",
        standard: true,
        num: true,
        cell: (r) => <TwoFigures books={r.gst_books} twoB={r.gst_2b} />,
        text: (r) => [money(r.gst_books), money(r.gst_2b)].filter(Boolean).join(" · "),
      },
      { key: "diff", label: "GST Diff ₹", standard: true, num: true, cell: (r) => <span className="diff">{r.match === "matched" ? "" : nonZero(r.diff)}</span>, text: (r) => (r.match === "matched" ? "" : nonZero(r.diff)) },
      { key: "itc", label: "ITC", standard: true, cell: (r) => r.itc, text: (r) => r.itc },
      {
        key: "action",
        label: "Your Action",
        standard: true,
        search: "action",
        cell: (r) => (
          <div className="recon-why">
            {r.action ? <span className={`pill ${ACTION_PILL[r.action] ?? ""}`}>{r.action_label}</span> : <span className="small">No action yet</span>}
            {r.action_by && <div className="small">{r.action_by}{r.reason ? `: ${r.reason}` : ""}</div>}
            {r.action === "accepted" && r.settled_in && (
              <div className="small strong">
                ITC {rupees(r.claim ?? "0")} claimed in {shortMonth(r.settled_in.slice(0, 7))}
              </div>
            )}
          </div>
        ),
        text: (r) =>
          [r.action_label, r.action_by, r.reason, r.action === "accepted" && r.settled_in ? `ITC ${rupees(r.claim ?? "0")} in ${shortMonth(r.settled_in.slice(0, 7))}` : ""]
            .filter(Boolean)
            .join(" · "),
      },
      {
        key: "why",
        label: "Why · Note",
        standard: true,
        search: "why",
        cell: (r) => (
          <div className="recon-why">
            {r.why}
            {r.note && <div className="small">{r.note}</div>}
          </div>
        ),
        text: (r) => [r.why, r.note].filter(Boolean).join(" · "),
      },
    ],
    [docLink],
  );
  const columns = useColumns<Row>("gstr-2b", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("Gstr2b", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams({ period, tab, view, earlier: earlier ? "1" : "0" });
    if (gstin) q.set("gstin", gstin);
    if (match) q.set("match", match);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q;
  }, [period, gstin, tab, view, match, earlier, columns.sort, searches]);
  const base = `v1/companies/${companyId}/gstr-2b/`;
  useEffect(() => {
    setError("");
    api<Recon>(`${base}?${filters}&page=${page}`).then((d) => {
      setData(d);
      if (!gstin && d.gstin) setGstin(d.gstin);
    }, setError);
  }, [base, filters, page, reload]);
  useEffect(() => setTicked(new Set()), [filters, page]);

  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
    };
  const refresh = () => setReload((n) => n + 1);

  const send = (rows: string[], action: string, more: Record<string, string> = {}) => {
    setBusy(true);
    setError("");
    return api(`${base}act/`, { rows, action, period, ...more }, "POST")
      .then(() => {
        setPopup(null);
        setTicked(new Set());
        refresh();
      })
      .catch(setError)
      .finally(() => setBusy(false));
  };
  const onFile = (f: File | undefined) => {
    if (!f) return;
    const form = new FormData();
    form.append("file", f);
    setBusy(true);
    setError("");
    upload<{ gstin: string; period: string }>(`${base}upload/`, form)
      .then((r) => {
        setGstin(r.gstin);
        setPeriod(r.period);
        setPage(1);
        refresh();
      })
      .catch(setError)
      .finally(() => {
        setBusy(false);
        if (file.current) file.current.value = "";
      });
  };

  const title = "GSTR-2B Reconciliation";
  const scope = [data?.company_name, gstin, monthName(period)].filter(Boolean).join(" · ");
  const pdfUrl = (settled: boolean, download = false) => {
    const q = new URLSearchParams(filters);
    q.delete("tab");
    q.delete("view");
    if (settled) q.set("settled", "0");
    if (download) q.set("download", "1");
    return `${API_ROOT}/${base}pdf/?${q}`;
  };
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Recon>(`${base}?${filters}&view=bills&all=1`);
    const rows = (d.results as Row[]).map((r) => shown.map((c) => c.text(r)));
    const text = shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0);
    return [{ title, columns: shown.map((c) => c.label), rows, text, right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
  // The actions in the layout of the portal's IMS: one line per 2B document.
  const loadIms = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const q = new URLSearchParams(filters);
    q.set("tab", "all");
    q.set("view", "bills");
    q.delete("match");
    const d = await api<Recon>(`${base}?${q}&all=1`);
    const heads = ["Supplier GSTIN", "Supplier", "Document Type", "Document No", "Document Date", "Taxable Value", "Tax", "Action", "Pending Reason"];
    const kinds: Record<string, string> = { invoice: "Invoice", credit: "Credit Note", debit: "Debit Note" };
    const words: Record<string, string> = { accepted: "Accept", pending: "Pending", rejected: "Reject", "": "No Action" };
    const rows = (d.results as Row[])
      .filter((r) => r.id.startsWith("L"))
      .map((r) => [r.gstin, r.supplier, kinds[r.kind] ?? r.kind, r.bill_no_2b || r.bill_no, dmy(r.date_2b || r.date), money(r.taxable_2b), money(r.gst_2b), words[r.action] ?? "", r.action === "pending" ? r.reason : ""]);
    return [{ title: "IMS Actions", columns: heads, rows, text: [0, 1, 2, 3, 4, 7, 8], right: heads.map((_, i) => i === 5 || i === 6) }];
  }, [base, filters]);
  const imsItem = excelItem("GSTR-2B IMS Actions", scope, loadIms, setError);
  const menu: MenuItem[] = [
    { label: "Print Not Settled", onClick: () => openTab(pdfUrl(true)), disabled: !data?.summary },
    { label: "Print All", onClick: () => openTab(pdfUrl(false)), disabled: !data?.summary },
    { label: "Download PDF", href: pdfUrl(false, true), disabled: !data?.summary },
    excelItem(title, scope, load, setError),
    { ...imsItem, label: "Excel for GST Portal (IMS Actions)" },
    columns.item,
  ];

  const s = data?.summary;
  const rows = suppliersView ? [] : ((data?.results ?? []) as Row[]);
  const canAct = !!data?.can_act && !suppliersView;
  const onSearchCells = useCallback((v: string[]) => onSearch(canAct ? v.slice(1) : v), [onSearch, canAct]);
  const tickedRows = rows.filter((r) => ticked.has(r.id));
  const tick = (id: string, on: boolean) =>
    setTicked((was) => {
      const next = new Set(was);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const allTicked = rows.length > 0 && rows.every((r) => ticked.has(r.id));
  const gstinOptions = (data?.gstins ?? []).map((g) => ({ value: g.gstin, label: `${g.gstin} (${g.name})` }));
  const periodOptions = (data?.periods ?? [period]).map((p) => ({ value: p, label: monthName(p) }));
  const up = data?.upload;

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: your bills against the GSTR-2B your suppliers filed. Accept, keep pending or reject each line; what is not settled carries to next month.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Return Period
            <Combobox ariaLabel="Return Period" options={periodOptions} value={period} onChange={(v) => v && change(setPeriod)(v)} />
          </label>
          <label>
            GSTIN
            <Combobox ariaLabel="GSTIN" options={gstinOptions} value={gstin} onChange={(v) => v && change(setGstin)(v)} />
          </label>
          <label>
            View
            <Combobox ariaLabel="View" options={VIEWS} value={view} onChange={(v) => change(setView)(v || "bills")} />
          </label>
          <label>
            Match
            <Combobox ariaLabel="Match" options={MATCH_OPTIONS} value={match} empty="All" onChange={change(setMatch)} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={earlier} onChange={(e) => change(setEarlier)(e.target.checked)} /> Include Earlier Months Not Yet Settled
          </label>
        </div>
        <div className="row recon-file">
          <p>
            <b>GSTR-2B File: </b>
            {up
              ? `${up.file_name} · generated on portal ${dmy(up.generated_on)} · uploaded by ${up.uploaded_by} on ${new Date(up.uploaded_at).toLocaleString("en-IN", { dateStyle: "short", timeStyle: "short" })} · ${up.bills} bills, ${up.notes} notes`
              : `None uploaded for ${monthName(period)} yet. Download it from the GST portal: Returns › GSTR-2B › Download JSON.`}
          </p>
          {data?.can_act && (
            <>
              <input ref={file} type="file" accept=".json,application/json" hidden onChange={(e) => onFile(e.target.files?.[0])} />
              <button type="button" className="secondary" disabled={busy} onClick={() => file.current?.click()}>
                {busy ? "Reading…" : "Upload GSTR-2B (JSON)…"}
              </button>
            </>
          )}
        </div>
      </Section>
      <ErrorNote error={error} />
      {data && data.gstins.length === 0 && <p className="small">This company has no GSTIN. Add it on the company or its branches first.</p>}
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Accepted</span>
            <span className="stat-value">{s.accepted}</span>
            <span className="stat-note">ITC {rupees(s.accepted_itc)}</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">To Settle</span>
            <span className="stat-value warn">{s.to_settle}</span>
            <span className="stat-note">differs, probable, not in books</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Kept Pending</span>
            <span className="stat-value warn">{s.pending}</span>
            <span className="stat-note">{s.pending_earlier ? `${s.pending_earlier} from earlier months` : "this month"}</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">ITC at Risk ₹</span>
            <span className="stat-value bad">{rupees(s.at_risk)}</span>
            <span className="stat-note">not in 2B or ITC not available</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Rejected</span>
            <span className="stat-value">{s.rejected}</span>
            <span className="stat-note">ITC {rupees(s.rejected_itc)} not claimed</span>
          </div>
          <div className="stat">
            <span className="stat-label">ITC to Claim in 3B ₹</span>
            <span className="stat-value">{rupees(s.to_claim)}</span>
            <span className="stat-note">accepted, this month</span>
          </div>
        </div>
      )}
      {s && (
        <div className="recon-tabs" role="tablist">
          {TABS.map(([key, label]) => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => change(setTab)(key)}>
              {label} ({s.tabs[key] ?? 0})
            </button>
          ))}
        </div>
      )}
      {canAct && (
        <div className="bulk-bar">
          {tickedRows.length > 0 ? (
            <>
              <b>{tickedRows.length} {tickedRows.length === 1 ? "line" : "lines"} ticked</b>
              <button type="button" disabled={busy || tickedRows.some((r) => !r.id.startsWith("L"))} onClick={() => setPopup({ kind: "accept", rows: tickedRows })}>
                Accept Ticked…
              </button>
              <button type="button" className="secondary" disabled={busy} onClick={() => setPopup({ kind: "pending", rows: tickedRows })}>
                Keep Ticked Pending…
              </button>
              <button type="button" className="link danger" disabled={busy} onClick={() => setPopup({ kind: "reject", rows: tickedRows })}>
                Reject Ticked…
              </button>
            </>
          ) : (
            <span className="small">Tick lines to act on several at once, or use the buttons on a line.</span>
          )}
        </div>
      )}
      {suppliersView ? (
        <SupplierTable rows={(data?.results ?? []) as SupplierRow[]} />
      ) : (
        <table className="report pick recon" data-title={title}>
          <thead>
            <ColumnSearch key={`${canAct}-${shown.map((c) => c.key).join(",")}`} onSearch={onSearchCells} />
            <tr>
              {canAct && (
                <th data-no-search="">
                  <input type="checkbox" aria-label="Tick every line on this page" checked={allTicked} onChange={(e) => setTicked(new Set(e.target.checked ? rows.map((r) => r.id) : []))} />
                </th>
              )}
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                  {columns.heading(c)}
                </th>
              ))}
              {canAct && <th data-no-search="" />}
            </tr>
          </thead>
          <tbody>
            {data && rows.length === 0 && (
              <tr>
                <td colSpan={shown.length + (canAct ? 2 : 0)} className="small">
                  {Object.values(searches).some(Boolean) || match ? "Nothing matches the searches." : "No lines here."}
                </td>
              </tr>
            )}
            {rows.map((r) => (
              <tr key={r.id} className={r.earlier ? "earlier" : undefined}>
                {canAct && (
                  <td>
                    <input type="checkbox" aria-label={`Tick ${r.bill_no}`} checked={ticked.has(r.id)} onChange={(e) => tick(r.id, e.target.checked)} />
                  </td>
                )}
                {shown.map((c) => (
                  <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                    {c.cell(r)}
                  </td>
                ))}
                {canAct && (
                  <td className="row-actions">
                    {r.action ? (
                      <button type="button" className="secondary" disabled={busy} onClick={() => send([r.id], "undo")}>
                        Undo
                      </button>
                    ) : (
                      <>
                        {r.match === "probable" && (
                          <>
                            <button type="button" disabled={busy} onClick={() => send([r.id], "match")}>
                              Match
                            </button>
                            <button type="button" className="secondary" disabled={busy} onClick={() => send([r.id], "not_same")}>
                              Not the Same
                            </button>
                            <br />
                          </>
                        )}
                        {r.id.startsWith("L") && (
                          <button type="button" disabled={busy} onClick={() => setPopup({ kind: "accept", rows: [r] })}>
                            Accept
                          </button>
                        )}
                        <button type="button" className="secondary" disabled={busy} onClick={() => setPopup({ kind: "pending", rows: [r] })}>
                          Keep Pending
                        </button>
                        <button type="button" className="link danger" disabled={busy} onClick={() => setPopup({ kind: "reject", rows: [r] })}>
                          Reject
                        </button>
                      </>
                    )}
                  </td>
                )}
              </tr>
            ))}
            {rows.length > 0 && data && (
              <tr className="report-total">
                {canAct && <td />}
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : undefined}>
                    {i === 0 ? `Total: ${data.count} ${data.count === 1 ? "line" : "lines"}` : c.key === "taxable" ? <TwoFigures books={data.totals.taxable_books} twoB={data.totals.taxable_2b} /> : c.key === "gst" ? <TwoFigures books={data.totals.gst_books} twoB={data.totals.gst_2b} /> : c.key === "diff" ? nonZero(data.totals.diff) : ""}
                  </td>
                ))}
                {canAct && <td />}
              </tr>
            )}
          </tbody>
        </table>
      )}
      <Pager data={data} noun={suppliersView ? "suppliers" : "lines"} onPage={setPage} />
      <p className="small no-print">
        Each 2B line is matched to a bill on the supplier's GSTIN and bill number (capitals, spaces, "/" and "-" and leading zeros ignored). "Accepted" lines are settled: their input credit goes into "ITC to Claim in 3B" for the month chosen, even when the bill is from an
        earlier month (yellow lines). Exact matches are accepted on upload. "Keep Pending" keeps a line open with a reason; it comes back each month until it is accepted or rejected. "Reject" marks a 2B line we do not accept (not our purchase, wrong amount). "Undo" takes an
        action back; every action is kept with who did it and when. "Probable Match" means the numbers are written differently but the supplier, date and amounts agree: "Match" links them, "Not the Same" keeps them apart. "View: Suppliers" shows one line per supplier.
        Click an entry number to open the bill.
      </p>
      {popup && <ActPopup popup={popup} period={period} periods={data?.periods ?? [period]} busy={busy} error={error} onClose={() => setPopup(null)} onSave={(more) => send(popup.rows.map((r) => r.id), popup.kind === "reject" ? "reject" : popup.kind, more)} />}
    </section>
  );
}

function TwoFigures({ books, twoB }: { books: string | null; twoB: string | null }) {
  const same = books !== null && twoB !== null && Number(books) === Number(twoB);
  return (
    <>
      {books !== null ? rupees(books) : rupees(twoB ?? "0")}
      {!same && books !== null && twoB !== null && <div className="small">{rupees(twoB)}</div>}
    </>
  );
}

function SupplierTable({ rows }: { rows: SupplierRow[] }) {
  return (
    <table className="report">
      <thead>
        <tr>
          <th>Supplier · GSTIN</th>
          <th className="num">Lines</th>
          <th className="num">Taxable ₹ Books</th>
          <th className="num">Taxable ₹ 2B</th>
          <th className="num">GST ₹ Books</th>
          <th className="num">GST ₹ 2B</th>
          <th className="num">GST Diff ₹</th>
          <th className="num">Not in 2B</th>
          <th className="num">Not in Books</th>
          <th className="num">Differs</th>
          <th className="num">To Settle</th>
        </tr>
      </thead>
      <tbody>
        {rows.length === 0 && (
          <tr>
            <td colSpan={11} className="small">
              No lines here.
            </td>
          </tr>
        )}
        {rows.map((r) => (
          <tr key={r.gstin}>
            <td>
              {r.supplier}
              <div className="small">{r.gstin}</div>
            </td>
            <td className="num">{r.lines}</td>
            <td className="num">{rupees(r.taxable_books)}</td>
            <td className="num">{rupees(r.taxable_2b)}</td>
            <td className="num">{rupees(r.gst_books)}</td>
            <td className="num">{rupees(r.gst_2b)}</td>
            <td className="num diff">{nonZero(r.diff)}</td>
            <td className="num">{r.not_in_2b || ""}</td>
            <td className="num">{r.not_in_books || ""}</td>
            <td className="num">{r.differs || ""}</td>
            <td className="num">{r.to_settle || ""}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ActPopup(props: { popup: Popup; period: string; periods: string[]; busy: boolean; error: unknown; onClose: () => void; onSave: (more: Record<string, string>) => void }) {
  const { kind, rows } = props.popup;
  const one = rows.length === 1 ? rows[0] : null;
  const [claim, setClaim] = useState("supplier");
  const [amount, setAmount] = useState("");
  const [claimIn, setClaimIn] = useState(props.period);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const what = one ? `${one.supplier} · ${one.bill_no}` : `${rows.length} lines`;
  const heading = { accept: "Accept", pending: "Keep Pending", reject: "Reject" }[kind];
  const claimOptions = [
    { value: "supplier", label: one ? `Supplier's value in 2B: ₹${rupees(one.gst_2b ?? "0")}` : "Supplier's value in 2B" },
    ...(!one || one.gst_books !== null ? [{ value: "ours", label: one ? `Our value: ₹${rupees(one.gst_books ?? "0")}` : "Our value" }] : []),
    ...(one ? [{ value: "amount", label: "A part, typed in" }] : []),
  ];
  const later = props.periods.filter((p) => p >= props.period).sort();
  const ready = kind === "accept" ? claim !== "amount" || amount.trim() !== "" : reason !== "";
  const save = () => {
    const more: Record<string, string> = { note };
    if (kind === "accept") {
      more.claim = claim === "amount" ? amount.trim() : claim;
      more.claim_in = claimIn;
    } else more.reason = reason;
    props.onSave(more);
  };
  return (
    <div className="popup-back" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && props.onClose()}>
      <div className="popup recon-popup" role="dialog" aria-modal="true" aria-label={`${heading}: ${what}`}>
        <h3>
          {heading}: {what}
        </h3>
        {kind === "accept" && (
          <>
            <label>
              ITC to Claim
              <Combobox ariaLabel="ITC to Claim" options={claimOptions} value={claim} onChange={(v) => setClaim(v || "supplier")} />
            </label>
            {claim === "amount" && (
              <label>
                Amount ₹
                <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} autoFocus />
              </label>
            )}
            <p className="small">Never more than the supplier's value in 2B. A line the 2B marks "ITC not available" is accepted with nil credit.</p>
            <label>
              Claim In
              <Combobox ariaLabel="Claim In" options={(later.length ? later : [props.period]).map((p) => ({ value: p, label: monthName(p) }))} value={claimIn} onChange={(v) => v && setClaimIn(v)} />
            </label>
          </>
        )}
        {kind !== "accept" && (
          <label>
            Reason
            <Combobox ariaLabel="Reason" options={(kind === "pending" ? PENDING_REASONS : REJECT_REASONS).map((r) => ({ value: r, label: r }))} value={reason} onChange={setReason} />
          </label>
        )}
        <label>
          Note
          <textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} />
        </label>
        <ErrorNote error={props.error} />
        <div className="popup-actions">
          <button type="button" className="link" onClick={props.onClose}>
            Cancel
          </button>
          <button type="button" className={kind === "reject" ? "link danger" : undefined} disabled={!ready || props.busy} onClick={save}>
            {kind === "reject" ? "Reject" : "Save"}
          </button>
        </div>
      </div>
    </div>
  );
}
