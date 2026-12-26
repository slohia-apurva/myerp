import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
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
import { dmy, rupees } from "./Reports";
import { FoldAll, useOpenRows } from "./FoldAll";

/** Reports › Purchase › Purchase Returns and Debit Notes (Sidharth, 2026-12-05, preview
 * mockups/purchase-returns-debit-notes/1). */

type Ref = { id: number; number: string };
type Note = {
  key: string;
  id: number;
  number: string;
  date: string;
  status: string;
  supplier: string;
  gstin: string;
  supplier_note: string;
  invoice_id: number;
  invoice: string;
  bill_no: string;
  returns: Ref[];
  kind: string;
  kind_name: string;
  why: string;
  b2: "" | "found" | "differs" | "missing";
  b2_label: string;
  b2_taxable: string | null;
  taxable: string;
  cgst: string;
  sgst: string;
  igst: string;
  gst: string;
  total: string;
  tds: string;
};
type Group = { key: string; name: string; notes: number; taxable: string; gst: string; total: string; tds: string };
type Ret = {
  key: string;
  id: number;
  number: string;
  date: string;
  days: number;
  supplier: string;
  receipt_id: number;
  receipt: string;
  reason_name: string;
  items: string;
  qty: string | null;
  unit: string;
  transporter: string;
  lr_no: string;
  eway: string;
  debit_state: string;
  debit_label: string;
  notes: Ref[];
  draft: number | null;
  value: string;
  due: string;
};
type Row = Note | Group | Ret;
type Line = { item_id: number; code: string; item: string; return_id: number | null; return: string; return_date: string | null; qty: string; unit: string; rate: string; new_rate: string | null; taxable: string; gst_rate: string; gst: string; note: string };
type Lines = { lines: Line[]; charges: { item: string; taxable: string; gst_rate: string; gst: string }[] };
type Watch = { kind: string; label: string; ref_kind: string; ref_id: number | null; ref: string; text: string; return_id?: number; draft?: number | null };
type Summary = {
  notes: number;
  suppliers: number;
  taxable: string;
  gst: string;
  tds: string;
  kinds: { returned: number; rate: number; cash: number; charges: number };
  returns: number;
  due: string;
  due_returns: number;
  oldest: number;
  missing: number;
  differs: number;
  by_reason: { name: string; notes: number; taxable: string }[];
  by_supplier: { name: string; notes: number; total: string }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  suppliers: Pick[];
  tab: string;
  by: string;
  summary: Summary;
  totals: Record<string, string | number>;
};

const KINDS = [
  { value: "all", label: "All debit notes" },
  { value: "returned", label: "Goods returned" },
  { value: "rate", label: "Rate charged higher" },
  { value: "cash", label: "Cash discount" },
  { value: "charges", label: "Charges claimed back" },
];
const GROUPS = [
  { value: "note", label: "Note" },
  { value: "supplier", label: "Supplier" },
  { value: "reason", label: "Reason" },
  { value: "month", label: "Month" },
];
const B2_PILL: Record<string, string> = { found: "on", differs: "solid-bad", missing: "warn" };
const DEBIT_PILL: Record<string, string> = { pending: "warn", part: "warn", waiting: "info", done: "on" };
const WATCH_PILL: Record<string, string> = { due: "warn", differs: "solid-bad", number: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const lastMonthStart = () => {
  const d = new Date();
  return iso(new Date(d.getFullYear(), d.getMonth() - 1, 1));
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const blank = (v: string | null | undefined) => (v === null || v === undefined || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const num = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const gstOf = (n: Note) => (Number(n.igst) ? "IGST" : Number(n.cgst) ? "CGST + SGST" : "");

function Link({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      onClick={(e) => {
        e.preventDefault();
        openTab(href);
      }}
    >
      {children}
    </a>
  );
}

/** The item lines and charges of one debit note. */
function LinesRow({ url, cols, companyId }: { url: string; cols: number; companyId: number }) {
  const [data, setData] = useState<Lines | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Lines>(url).then(setData, setError);
  }, [url]);
  return (
    <tr className="fold-out">
      <td />
      <td colSpan={cols - 1}>
        <ErrorNote error={error} />
        {data === null ? (
          <span className="small">Loading…</span>
        ) : (
          <table className="report inner">
            <thead>
              <tr>
                <th>Item</th>
                <th>Return</th>
                <th className="num">Qty</th>
                <th className="num">Rate ₹</th>
                <th className="num">Taxable ₹</th>
                <th className="num">GST %</th>
                <th className="num">GST ₹</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {data.lines.map((x, i) => (
                <tr key={`l${i}`}>
                  <td>
                    <Link href={`#/items?view=${x.item_id}`}>{x.code}</Link> {x.item}
                  </td>
                  <td>
                    {x.return_id && (
                      <>
                        <Link href={`#/companies/${companyId}/purchase-returns?view=${x.return_id}`}>{x.return}</Link> {dmy(x.return_date)}
                      </>
                    )}
                  </td>
                  <td className="num nowrap">
                    {num(x.qty)} {x.unit}
                  </td>
                  <td className="num">{x.new_rate === null ? x.rate : `${x.rate} → ${x.new_rate}`}</td>
                  <td className="num">{rupees(x.taxable)}</td>
                  <td className="num">{x.gst_rate}</td>
                  <td className="num">{blank(x.gst)}</td>
                  <td className="small">{x.note}</td>
                </tr>
              ))}
              {data.charges.map((c, i) => (
                <tr key={`c${i}`}>
                  <td>{c.item}</td>
                  <td className="small">charge claimed back</td>
                  <td />
                  <td />
                  <td className="num">{rupees(c.taxable)}</td>
                  <td className="num">{c.gst_rate}</td>
                  <td className="num">{blank(c.gst)}</td>
                  <td />
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Purchase Returns and Debit Notes: every debit note with its GST and
 * TDS taken back, and every purchase return with what is still to be debited. */
export function PurchaseReturnsDebitNotesPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("NoteRegister.from", lastMonthStart());
  const [to, setTo] = useKept("NoteRegister.to", today());
  const [tab, setTab] = useKept("NoteRegister.tab", "notes");
  const [kind, setKind] = useKept("NoteRegister.kind", "all");
  const [supplier, setSupplier] = useKept("NoteRegister.supplier", "");
  const [branch, setBranch] = useKept("NoteRegister.branch", "");
  const [by, setBy] = useKept("NoteRegister.by", "note");
  const [cancelled, setCancelled] = useKept("NoteRegister.cancelled", false);
  const [page, setPage] = useKept("NoteRegister.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  // Rows of the tab or grouping just left are not drawn with the new columns.
  const fits = !!data && data.tab === tab && (tab === "returns" || data.by === by);
  const rows = fits ? data.results : [];
  const notes = tab === "notes";
  const lines = notes && by === "note";

  const doc = useCallback((k: string, id: number) => `#/companies/${companyId}/${k}?view=${id}`, [companyId]);
  const debitHref = useCallback((rid: number, draft: number | null | undefined) => (draft ? `#/companies/${companyId}/debit-notes?form=${draft}` : `#/companies/${companyId}/debit-notes?form=new&return=${rid}`), [companyId]);

  const noteColumns: ReportColumn<Row>[] = useMemo(() => {
    const N = (r: Row) => r as Note;
    return [
      { key: "date", label: "Date", fixed: true, nowrap: true, cell: (r) => dmy(N(r).date), text: (r) => dmy(N(r).date) },
      {
        key: "number",
        label: "Debit Note",
        standard: true,
        search: "number_text",
        cell: (r) => (
          <>
            <Link href={doc("debit-notes", N(r).id)}>{N(r).number}</Link>
            {N(r).status === "cancelled" && <span className="pill bad">Cancelled</span>}
            <div className={`small ${N(r).supplier_note ? "" : "rate-up"}`}>{N(r).supplier_note ? `Supplier note ${N(r).supplier_note}` : "no supplier note no."}</div>
          </>
        ),
        text: (r) => [N(r).number, N(r).status === "cancelled" && "Cancelled", N(r).supplier_note && `Supplier note ${N(r).supplier_note}`].filter(Boolean).join(" · "),
      },
      {
        key: "supplier",
        label: "Supplier · GSTIN",
        standard: true,
        search: "supplier_text",
        cell: (r) => (
          <>
            {N(r).supplier}
            {N(r).gstin && <div className="small">{N(r).gstin}</div>}
          </>
        ),
        text: (r) => [N(r).supplier, N(r).gstin].filter(Boolean).join(" · "),
      },
      {
        key: "bill",
        label: "Against Bill",
        standard: true,
        search: "bill_text",
        cell: (r) => (
          <>
            <Link href={doc("purchase-invoices", N(r).invoice_id)}>{N(r).invoice}</Link>
            {N(r).bill_no && <div className="small">Bill {N(r).bill_no}</div>}
            {N(r).returns.map((x) => (
              <div className="small" key={x.id}>
                Return <Link href={doc("purchase-returns", x.id)}>{x.number}</Link>
              </div>
            ))}
          </>
        ),
        text: (r) => [N(r).invoice, N(r).bill_no && `Bill ${N(r).bill_no}`, ...N(r).returns.map((x) => `Return ${x.number}`)].filter(Boolean).join(" · "),
      },
      {
        key: "kind",
        label: "Kind · Reason",
        standard: true,
        search: "kind_text",
        cell: (r) => (
          <>
            {N(r).kind_name}
            {N(r).why && <div className="small">{N(r).why}</div>}
          </>
        ),
        text: (r) => [N(r).kind_name, N(r).why].filter(Boolean).join(": "),
      },
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(N(r).taxable), text: (r) => rupees(N(r).taxable) },
      {
        key: "gst",
        label: "GST ₹",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            {blank(N(r).gst)}
            <div className="small">{gstOf(N(r))}</div>
          </>
        ),
        text: (r) => blank(N(r).gst),
      },
      { key: "total", label: "Total ₹", standard: true, num: true, cell: (r) => <strong>{rupees(N(r).total)}</strong>, text: (r) => rupees(N(r).total) },
      { key: "tds", label: "TDS Back ₹", standard: true, num: true, sort: false, cell: (r) => blank(N(r).tds), text: (r) => blank(N(r).tds) },
      {
        key: "b2",
        label: "GSTR-2B",
        standard: true,
        search: "b2_text",
        cell: (r) =>
          N(r).b2 ? (
            <span className={`pill ${B2_PILL[N(r).b2] ?? ""}`} title={N(r).b2 === "differs" && N(r).b2_taxable ? `2B taxable ₹${rupees(N(r).b2_taxable as string)}` : undefined}>
              {N(r).b2_label}
            </span>
          ) : (
            ""
          ),
        text: (r) => N(r).b2_label + (N(r).b2 === "differs" && N(r).b2_taxable ? ` (2B ${rupees(N(r).b2_taxable as string)})` : ""),
      },
    ];
  }, [doc]);
  const groupColumns: ReportColumn<Row>[] = useMemo(() => {
    const G = (r: Row) => r as Group;
    const name = GROUPS.find((g) => g.value === by)?.label ?? "Name";
    return [
      { key: "name", label: name, fixed: true, search: by === "supplier" ? "supplier" : by === "reason" ? "kind" : undefined, cell: (r) => G(r).name, text: (r) => G(r).name },
      { key: "notes", label: "Notes", standard: true, num: true, cell: (r) => G(r).notes, text: (r) => String(G(r).notes) },
      { key: "taxable", label: "Taxable ₹", standard: true, num: true, cell: (r) => rupees(G(r).taxable), text: (r) => rupees(G(r).taxable) },
      { key: "gst", label: "GST ₹", standard: true, num: true, cell: (r) => blank(G(r).gst), text: (r) => blank(G(r).gst) },
      { key: "total", label: "Total ₹", standard: true, num: true, cell: (r) => <strong>{rupees(G(r).total)}</strong>, text: (r) => rupees(G(r).total) },
      { key: "tds", label: "TDS Back ₹", standard: true, num: true, cell: (r) => blank(G(r).tds), text: (r) => blank(G(r).tds) },
    ];
  }, [by]);
  const returnColumns: ReportColumn<Row>[] = useMemo(() => {
    const R = (r: Row) => r as Ret;
    return [
      { key: "date", label: "Date", fixed: true, nowrap: true, cell: (r) => dmy(R(r).date), text: (r) => dmy(R(r).date) },
      {
        key: "number",
        label: "Return · Transport",
        standard: true,
        search: "number_text",
        cell: (r) => (
          <>
            <Link href={doc("purchase-returns", R(r).id)}>{R(r).number}</Link>
            <div className="small">{[R(r).transporter, R(r).lr_no && `LR ${R(r).lr_no}`, R(r).eway && `e-way ${R(r).eway}`].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => [R(r).number, R(r).transporter, R(r).lr_no && `LR ${R(r).lr_no}`, R(r).eway && `e-way ${R(r).eway}`].filter(Boolean).join(" · "),
      },
      { key: "supplier", label: "Supplier", standard: true, search: "supplier_text", cell: (r) => R(r).supplier, text: (r) => R(r).supplier },
      {
        key: "receipt",
        label: "From Receipt · Items",
        standard: true,
        search: "receipt_text",
        cell: (r) => (
          <>
            <Link href={doc("goods-receipts", R(r).receipt_id)}>{R(r).receipt}</Link>
            <div className="small">{R(r).items}</div>
          </>
        ),
        text: (r) => `${R(r).receipt} · ${R(r).items}`,
      },
      { key: "reason", label: "Reason", standard: true, search: "reason_text", cell: (r) => R(r).reason_name, text: (r) => R(r).reason_name },
      { key: "qty", label: "Qty", standard: true, num: true, sort: false, cell: (r) => (R(r).qty === null ? "mixed" : `${num(R(r).qty as string)} ${R(r).unit}`), text: (r) => (R(r).qty === null ? "mixed" : `${num(R(r).qty as string)} ${R(r).unit}`) },
      { key: "value", label: "Value ₹", standard: true, num: true, cell: (r) => rupees(R(r).value), text: (r) => rupees(R(r).value) },
      {
        key: "debit",
        label: "Debit Notes",
        standard: true,
        search: "debit_text",
        cell: (r) => (
          <>
            <span className={`pill ${DEBIT_PILL[R(r).debit_state] ?? ""}`}>{R(r).debit_label}</span>
            {R(r).notes.map((n) => (
              <div className="small" key={n.id}>
                <Link href={doc("debit-notes", n.id)}>{n.number}</Link>
              </div>
            ))}
            {Number(R(r).due) > 0 && (
              <div className="no-print">
                <button type="button" className="link" onClick={() => openTab(debitHref(R(r).id, R(r).draft))}>
                  {R(r).draft ? "Open Saved Draft" : "Make Debit Note"}
                </button>
              </div>
            )}
          </>
        ),
        text: (r) => [R(r).debit_label, ...R(r).notes.map((n) => n.number)].join(" · "),
      },
      { key: "due", label: "Still to Debit ₹", standard: true, num: true, cell: (r) => <span className="rate-short">{blank(R(r).due)}</span>, text: (r) => blank(R(r).due) },
    ];
  }, [doc, debitHref]);
  const noteCols = useColumns<Row>("purchase-returns-debit-notes", noteColumns);
  const groupCols = useColumns<Row>("purchase-returns-debit-notes-grouped", groupColumns);
  const returnCols = useColumns<Row>("purchase-returns-debit-notes-returns", returnColumns);
  const columns = !notes ? returnCols : lines ? noteCols : groupCols;
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("NoteRegister", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(lines ? values.slice(1) : values), [onSearch, lines]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("tab", tab);
    q.set("kind", kind);
    q.set("by", by);
    if (supplier) q.set("supplier", supplier);
    if (branch) q.set("branch", branch);
    if (cancelled) q.set("cancelled", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, tab, kind, by, supplier, branch, cancelled, columns.sort, searches]);
  const base = `v1/companies/${companyId}/purchase-returns-debit-notes/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = notes ? "Debit Note Register" : "Purchase Returns";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (t: Report["totals"]): Record<string, string> =>
    notes ? { taxable: rupees(String(t.taxable)), gst: blank(String(t.gst)), total: rupees(String(t.total)), tds: blank(String(t.tds)), notes: String(t.lines) } : { value: rupees(String(t.value)), due: blank(String(t.due)) };
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = totalOf(d.totals);
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : (t[c.key] ?? ""))));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, filters, shown, title]);
  const pdfUrl = (download = false) => `${API_ROOT}/${base}pdf/?${filters}${download ? "&download=1" : ""}`;
  const menu: MenuItem[] = [
    { label: "Print", onClick: () => openTab(pdfUrl()), disabled: !data },
    { label: "Download PDF", href: pdfUrl(true), disabled: !data },
    excelItem(title, scope, load, setError),
    columns.item,
  ];
  const change =
    <T,>(set: (v: T) => void) =>
    (v: T) => {
      set(v);
      setPage(1);
      folds.none();
    };
  const cols = shown.length + (lines ? 1 : 0);
  const totalCell = (c: ReportColumn<Row>, i: number) => {
    if (!data) return "";
    if (i === 0) return notes ? `Total: ${plural(Number(data.totals.lines), "note", "notes")}` : `Total: ${plural(Number(data.totals.lines), "return", "returns")}`;
    return totalOf(data.totals)[c.key] ?? "";
  };
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  return (
    <section className="page">
      <PageHeader title="Purchase Returns and Debit Notes" sub={`${data?.company_name ?? ""}: every debit note to suppliers with its GST and TDS taken back, and every purchase return, with what is still to be debited.`} actions={<ActionsMenu items={menu} />} />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          {notes && (
            <label>
              Kind
              <Combobox ariaLabel="Kind" options={KINDS} value={kind} onChange={(v) => change(setKind)(v || "all")} />
            </label>
          )}
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(data?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          {notes && (
            <label>
              Group By
              <Combobox ariaLabel="Group By" options={GROUPS} value={by} onChange={(v) => change(setBy)(v || "note")} />
            </label>
          )}
          {notes && (
            <label className="check">
              <input type="checkbox" checked={cancelled} onChange={(e) => change(setCancelled)(e.target.checked)} /> Show Cancelled
            </label>
          )}
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Debit Notes</span>
            <span className="stat-value">{s.notes.toLocaleString("en-IN")}</span>
            <span className="stat-note">{plural(s.suppliers, "supplier", "suppliers")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Taxable ₹</span>
            <span className="stat-value">{rupees(s.taxable)}</span>
            <span className="stat-note">
              {s.kinds.returned} returned · {s.kinds.rate} rate · {s.kinds.cash} cash discount · {s.kinds.charges} charges
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">GST Reversed ₹</span>
            <span className="stat-value">{rupees(s.gst)}</span>
            <span className="stat-note">input credit taken back</span>
          </div>
          <div className="stat">
            <span className="stat-label">TDS Taken Back ₹</span>
            <span className="stat-value">{rupees(s.tds)}</span>
            <span className="stat-note">from the bills' TDS</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Returned, Not Debited ₹</span>
            <span className="stat-value rate-short">{rupees(s.due)}</span>
            <span className="stat-note">{s.due_returns ? `${plural(s.due_returns, "return", "returns")} · oldest ${plural(s.oldest, "day", "days")}` : "every return is debited"}</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Not in GSTR-2B</span>
            <span className="stat-value bad">{s.missing + s.differs}</span>
            <span className="stat-note">
              {s.missing} not filed · {s.differs} amount differs
            </span>
          </div>
        </div>
      )}
      <div className="form-tabs" role="tablist">
        {(
          [
            ["notes", `Debit Notes (${s?.notes ?? 0})`],
            ["returns", `Purchase Returns (${s?.returns ?? 0})`],
          ] as const
        ).map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "active" : undefined} onClick={() => change(setTab)(k)}>
            {label}
          </button>
        ))}
      </div>
      <div className="report-scroll">
        <table className="report pick item-analysis" data-title={title}>
          <thead>
            <ColumnSearch key={`${tab}-${by}-${shown.map((c) => c.key).join(",")}`} onSearch={onSearchShown} />
            <tr>
              {lines && (
                <th className="no-print fold-all-cell" data-no-search="">
                  <FoldAll onExpand={() => folds.all(rows.map((r) => r.key))} onCollapse={folds.none} />
                </th>
              )}
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                  {columns.heading(c)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {fits && rows.length === 0 && (
              <tr>
                <td colSpan={cols} className="small">
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : notes ? "No debit note in these dates." : "No purchase return in these dates."}
                </td>
              </tr>
            )}
            {rows.map((r) => (
              <Fragment key={r.key}>
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  {lines && (
                    <td className="no-print">
                      <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the lines" : "Show the lines"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
                        {folds.is(r.key) ? "▾" : "▸"}
                      </button>
                    </td>
                  )}
                  {shown.map((c) => (
                    <td key={c.key} className={cell(c)}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
                {lines && folds.is(r.key) && <LinesRow url={`${base}?lines=${(r as Note).id}`} cols={cols} companyId={companyId} />}
              </Fragment>
            ))}
            {fits && rows.length > 0 && (
              <tr className="report-total">
                {lines && <td className="no-print" />}
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : i === 0 ? "nowrap" : undefined}>
                    {totalCell(c, i)}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun={notes ? (lines ? "notes" : "rows") : "returns"} onPage={setPage} />
      {s && (
        <div className="tds-boxes three">
          <Section title="By Kind and Reason">
            <table className="report">
              <thead>
                <tr>
                  <th>Reason</th>
                  <th className="num">Notes</th>
                  <th className="num">Taxable ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_reason.length === 0 && (
                  <tr>
                    <td colSpan={3} className="small">
                      No debit note in these dates.
                    </td>
                  </tr>
                )}
                {s.by_reason.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.notes}</td>
                    <td className="num">{rupees(x.taxable)}</td>
                  </tr>
                ))}
                {s.by_reason.length > 0 && (
                  <tr className="report-total">
                    <td>Total</td>
                    <td className="num">{s.notes}</td>
                    <td className="num">{rupees(s.taxable)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </Section>
          <Section title="By Supplier">
            <table className="report">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th className="num">Notes</th>
                  <th className="num">Total ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_supplier.length === 0 && (
                  <tr>
                    <td colSpan={3} className="small">
                      No debit note in these dates.
                    </td>
                  </tr>
                )}
                {s.by_supplier.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.notes}</td>
                    <td className="num">{rupees(x.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
          <Section title="Watch">
            <table className="report watch">
              <tbody>
                {s.watch.length === 0 && (
                  <tr>
                    <td className="small">Nothing to watch in these dates.</td>
                  </tr>
                )}
                {s.watch.map((w, i) => (
                  <tr key={`${w.kind}-${w.ref_id ?? i}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td className="small">
                      {w.ref_id && <Link href={doc(w.ref_kind, w.ref_id)}>{w.ref}</Link>} {w.text}
                      {w.kind === "due" && w.return_id && (
                        <div className="no-print">
                          <button type="button" className="link" onClick={() => openTab(debitHref(w.return_id as number, w.draft))}>
                            {w.draft ? "Open Saved Draft" : "Make Debit Note"}
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
      <p className="small no-print">
        "Debit Notes" lists every submitted debit note in the dates: goods returned (with its purchase return), rate charged higher, cash discounts and charges claimed back, with the taxable value, the GST reversed (CGST and SGST, or IGST) and the TDS taken back from the bill. "GSTR-2B" shows whether the supplier's credit note for it was found in an
        uploaded GSTR-2B. "Purchase Returns" lists every return with its items, qty, value, transporter and e-way bill, and the debit notes that settle it; a return with something still to debit has "Make Debit Note" ("Open Saved Draft" when one exists). Group By can be Note, Supplier, Reason or Month. Click ▸ to see a note's lines.
      </p>
    </section>
  );
}
