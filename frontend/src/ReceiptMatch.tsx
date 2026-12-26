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

/** Reports › Purchase › Order, Receipt and Bill Match: the 3-way match of GRN, bill and PO
 * (Sidharth, 2026-12-05, preview mockups/three-way-match/1). */

type Bill = { id: number; number: string; bill_no: string };
type Line = {
  key: string;
  line_id: number;
  receipt_id: number;
  receipt: string;
  challan: string;
  date: string;
  order_id: number;
  order: string;
  supplier: string;
  item_id: number;
  code: string;
  item: string;
  unit: string;
  ordered: string;
  accepted: string;
  rejected: string;
  returned: string;
  debited: string;
  billed: string;
  gap: string;
  bills: Bill[];
  agreed: string;
  bill_rate: string | null;
  pct: string | null;
  value: string;
  flags: string[];
  labels: string[];
  matched: boolean;
  action: "" | "bill" | "note";
  invoice_id: number | null;
  draft: number | null;
  note_reason: string;
};
type Group = { key: string; id: number; name: string; supplier: string; date: string; lines: number; open: number; unbilled: string; more: string; above: string; below: string; value: string };
type Row = Line | Group;
type Step = { step: string; kind: string; id: number; number: string; date: string | null; qty: string; rate: string; gst: string; taxable: string; note: string };
type Trail = { unit: string; steps: Step[] };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  checked: number;
  receipts: number;
  matched: number;
  matched_pct: number;
  unbilled: string;
  unbilled_lines: number;
  oldest: number;
  more: string;
  more_lines: number;
  above: string;
  above_lines: number;
  below: string;
  below_lines: number;
  gst: number;
  over: number;
  by_supplier: { name: string; lines: number; matched: number; unbilled: string; more: string; rate: string }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<Row> & {
  company_name: string;
  branches: Pick[];
  suppliers: Pick[];
  by: string;
  summary: Summary;
  totals: { lines: number; open: number; value: string };
};

const SHOWS = [
  { value: "open", label: "Not matched" },
  { value: "all", label: "All lines" },
  { value: "unbilled", label: "Not billed or part billed" },
  { value: "more", label: "Billed more than kept" },
  { value: "rate", label: "Rate differs" },
  { value: "gst", label: "GST % differs" },
  { value: "over", label: "Received more than ordered" },
];
const GROUPS = [
  { value: "line", label: "Receipt Line" },
  { value: "receipt", label: "Goods Receipt" },
  { value: "order", label: "Purchase Order" },
  { value: "supplier", label: "Supplier" },
];
const FLAG_PILL: Record<string, string> = { unbilled: "warn", part: "warn", more: "solid-bad", higher: "solid-bad", lower: "info", gst: "warn", over: "warn" };
const WATCH_PILL: Record<string, string> = { more: "solid-bad", old: "warn", gst: "warn", over: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const lastMonthStart = () => {
  const d = new Date();
  return iso(new Date(d.getFullYear(), d.getMonth() - 1, 1));
};
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const blank = (v: string | null) => (v === null || Number(v) === 0 ? "" : rupees(v));
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const num = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
/** + red for billed more than kept, - amber for still to bill. */
const gapText = (v: string) => (Number(v) === 0 ? "" : `${Number(v) > 0 ? "+" : ""}${num(v)}`);
const signed = (v: string) => (Number(v) === 0 ? "" : `${Number(v) > 0 ? "+" : ""}${rupees(v)}`);
const gapTone = (v: string) => (Number(v) > 0 ? "rate-up" : Number(v) < 0 ? "rate-short" : undefined);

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

/** The trail of one receipt line: order, receipt, returns, bills and debit notes. */
function TrailRow({ url, cols, companyId, line }: { url: string; cols: number; companyId: number; line: Line }) {
  const [trail, setTrail] = useState<Trail | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Trail>(url).then(setTrail, setError);
  }, [url]);
  const doc = (kind: string, id: number) => `#/companies/${companyId}/${kind}?view=${id}`;
  return (
    <tr className="fold-out">
      <td />
      <td colSpan={cols - 1}>
        <ErrorNote error={error} />
        {trail === null ? (
          <span className="small">Loading…</span>
        ) : (
          <table className="report inner">
            <thead>
              <tr>
                <th>Step</th>
                <th>Entry</th>
                <th>Date</th>
                <th className="num">Qty {trail.unit}</th>
                <th className="num">Rate ₹</th>
                <th className="num">GST %</th>
                <th className="num">Taxable ₹</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {trail.steps.map((s, i) => (
                <tr key={`${s.step}-${s.id}-${i}`}>
                  <td>{s.step}</td>
                  <td>
                    <Link href={doc(s.kind, s.id)}>{s.number || "(draft)"}</Link>
                  </td>
                  <td>{dmy(s.date)}</td>
                  <td className="num">{num(s.qty)}</td>
                  <td className="num">{s.rate}</td>
                  <td className="num">{s.gst}</td>
                  <td className="num">{blank(s.taxable)}</td>
                  <td className="small">{s.note}</td>
                </tr>
              ))}
              {!line.matched && (
                <tr className="report-total">
                  <td>Gap</td>
                  <td colSpan={2} />
                  <td className={`num ${gapTone(line.gap) ?? ""}`}>{gapText(line.gap)}</td>
                  <td className="num">{line.bill_rate !== null && line.bill_rate !== line.agreed ? `bill ${line.bill_rate}` : ""}</td>
                  <td />
                  <td className={`num ${gapTone(line.value) ?? ""}`}>{signed(line.value)}</td>
                  <td className="small">{line.labels.join(" · ")}</td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** Reports › Purchase › Order, Receipt and Bill Match: every goods receipt line against its
 * purchase order line and the bills for it. */
export function ReceiptMatchPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("ReceiptMatch.from", lastMonthStart());
  const [to, setTo] = useKept("ReceiptMatch.to", today());
  const [show, setShow] = useKept("ReceiptMatch.show", "open");
  const [supplier, setSupplier] = useKept("ReceiptMatch.supplier", "");
  const [branch, setBranch] = useKept("ReceiptMatch.branch", "");
  const [tol, setTol] = useKept("ReceiptMatch.tol", "0.5");
  const [by, setBy] = useKept("ReceiptMatch.by", "line");
  const [page, setPage] = useKept("ReceiptMatch.page", 1);
  const folds = useOpenRows();
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const lines = by === "line";

  const doc = useCallback((kind: string, id: number) => `#/companies/${companyId}/${kind}?view=${id}`, [companyId]);
  const act = useCallback(
    (x: Line) => {
      if (x.action === "bill") return x.draft ? `#/companies/${companyId}/purchase-invoices?form=${x.draft}` : `#/companies/${companyId}/purchase-invoices?form=new&receipt=${x.receipt_id}`;
      if (x.draft) return `#/companies/${companyId}/debit-notes?form=${x.draft}`;
      return `#/companies/${companyId}/debit-notes?form=new&invoice=${x.invoice_id}${x.note_reason === "rate" ? "&reason=rate" : ""}`;
    },
    [companyId],
  );
  const lineColumns: ReportColumn<Row>[] = useMemo(() => {
    const L = (r: Row) => r as Line;
    return [
      { key: "date", label: "GRN Date", fixed: true, nowrap: true, cell: (r) => dmy(L(r).date), text: (r) => dmy(L(r).date) },
      {
        key: "receipt",
        label: "Goods Receipt · Order",
        standard: true,
        search: "receipt",
        cell: (r) => (
          <>
            <Link href={doc("goods-receipts", L(r).receipt_id)}>{L(r).receipt}</Link>
            {L(r).challan && <div className="small">Challan {L(r).challan}</div>}
            <div className="small nowrap">
              Order <Link href={doc("purchase-orders", L(r).order_id)}>{L(r).order}</Link>
            </div>
          </>
        ),
        text: (r) => [L(r).receipt, L(r).challan && `Challan ${L(r).challan}`, `Order ${L(r).order}`].filter(Boolean).join(" · "),
      },
      { key: "supplier", label: "Supplier", standard: true, search: "supplier_text", cell: (r) => L(r).supplier, text: (r) => L(r).supplier },
      {
        key: "item",
        label: "Item",
        standard: true,
        search: "item",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${L(r).item_id}`}>{L(r).code}</Link> {L(r).item}
          </>
        ),
        text: (r) => `${L(r).code} ${L(r).item}`.trim(),
      },
      { key: "ordered", label: "Ordered", standard: true, num: true, sort: false, cell: (r) => `${num(L(r).ordered)} ${L(r).unit}`, text: (r) => `${num(L(r).ordered)} ${L(r).unit}` },
      {
        key: "accepted",
        label: "Accepted",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            {num(L(r).accepted)}
            {Number(L(r).rejected) > 0 && <div className="small">{num(L(r).rejected)} rejected</div>}
            {Number(L(r).returned) > 0 && <div className="small">{num(L(r).returned)} returned</div>}
          </>
        ),
        text: (r) => [num(L(r).accepted), Number(L(r).rejected) > 0 && `${num(L(r).rejected)} rejected`, Number(L(r).returned) > 0 && `${num(L(r).returned)} returned`].filter(Boolean).join(" · "),
      },
      {
        key: "billed",
        label: "Billed",
        standard: true,
        num: true,
        sort: false,
        search: "billed",
        cell: (r) => (
          <>
            {num(L(r).billed)}
            {L(r).bills.map((b) => (
              <div className="small" key={b.id}>
                <Link href={doc("purchase-invoices", b.id)}>{b.number}</Link>
              </div>
            ))}
          </>
        ),
        text: (r) => [num(L(r).billed), ...L(r).bills.map((b) => b.number)].join(" · "),
      },
      { key: "gap", label: "Qty Gap", standard: true, num: true, cell: (r) => <span className={gapTone(L(r).gap)}>{gapText(L(r).gap)}</span>, text: (r) => gapText(L(r).gap) },
      {
        key: "rate",
        label: "Order Rate ₹",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (
          <>
            {L(r).agreed}
            <div className="small">
              {L(r).bill_rate === null ? (
                "no bill yet"
              ) : (
                <>
                  bill <span className={L(r).flags.includes("higher") ? "rate-up" : L(r).flags.includes("lower") ? "rate-down" : undefined}>{L(r).bill_rate}</span>
                </>
              )}
            </div>
          </>
        ),
        text: (r) => `${L(r).agreed}${L(r).bill_rate === null ? "" : ` (bill ${L(r).bill_rate})`}`,
      },
      {
        key: "value",
        label: "Value Gap ₹",
        standard: true,
        num: true,
        cell: (r) => <span className={L(r).flags.includes("lower") && Number(L(r).gap) === 0 ? "rate-down" : gapTone(L(r).value)}>{signed(L(r).value)}</span>,
        text: (r) => signed(L(r).value),
      },
      {
        key: "match",
        label: "Match",
        standard: true,
        search: "match",
        cell: (r) => (
          <div className="match-pills">
            {L(r).matched ? (
              <span className="pill on">Matched</span>
            ) : (
              L(r).labels.map((label, i) => (
                <span key={label} className={`pill ${FLAG_PILL[L(r).flags[i]] ?? ""}`}>
                  {label}
                </span>
              ))
            )}
            {L(r).action && (
              <div className="no-print">
                <button type="button" className="link" onClick={() => openTab(act(L(r)))}>
                  {L(r).draft ? "Open Saved Draft" : L(r).action === "bill" ? "Make Bill" : "Make Debit Note"}
                </button>
              </div>
            )}
          </div>
        ),
        text: (r) => (L(r).matched ? "Matched" : L(r).labels.join(", ")),
      },
    ];
  }, [doc, act]);
  const groupColumns: ReportColumn<Row>[] = useMemo(() => {
    const G = (r: Row) => r as Group;
    const name = GROUPS.find((g) => g.value === by)?.label ?? "Name";
    const kind = by === "receipt" ? "goods-receipts" : by === "order" ? "purchase-orders" : "";
    return [
      {
        key: "name",
        label: name,
        fixed: true,
        search: by === "supplier" ? "supplier" : "receipt",
        cell: (r) => (kind ? <Link href={doc(kind, G(r).id)}>{G(r).name}</Link> : G(r).name),
        text: (r) => G(r).name,
      },
      ...(by !== "supplier" ? [{ key: "supplier", label: "Supplier", standard: true, search: "supplier_text", cell: (r: Row) => G(r).supplier, text: (r: Row) => G(r).supplier } as ReportColumn<Row>] : []),
      { key: "lines", label: "Lines", standard: true, num: true, cell: (r) => G(r).lines, text: (r) => String(G(r).lines) },
      { key: "open", label: "Not Matched", standard: true, num: true, cell: (r) => G(r).open || "", text: (r) => (G(r).open ? String(G(r).open) : "") },
      { key: "unbilled", label: "Not Billed ₹", standard: true, num: true, cell: (r) => <span className="rate-short">{blank(G(r).unbilled)}</span>, text: (r) => blank(G(r).unbilled) },
      { key: "more", label: "Billed More ₹", standard: true, num: true, cell: (r) => <span className="rate-up">{blank(G(r).more)}</span>, text: (r) => blank(G(r).more) },
      { key: "above", label: "Rate Above ₹", standard: true, num: true, cell: (r) => <span className="rate-up">{blank(G(r).above)}</span>, text: (r) => blank(G(r).above) },
      { key: "value", label: "Value Gap ₹", standard: true, num: true, cell: (r) => <span className={gapTone(G(r).value)}>{signed(G(r).value)}</span>, text: (r) => signed(G(r).value) },
    ];
  }, [by, doc]);
  const lineCols = useColumns<Row>("order-receipt-bill-match", lineColumns);
  const groupCols = useColumns<Row>("order-receipt-bill-match-grouped", groupColumns);
  const columns = lines ? lineCols : groupCols;
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("ReceiptMatch", shown, setPage);
  const onSearchShown = useCallback((values: string[]) => onSearch(lines ? values.slice(1) : values), [onSearch, lines]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("show", show);
    q.set("tol", tol.trim() === "" ? "0" : tol.trim());
    q.set("by", by);
    if (supplier) q.set("supplier", supplier);
    if (branch) q.set("branch", branch);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, show, tol, by, supplier, branch, columns.sort, searches]);
  const base = `v1/companies/${companyId}/order-receipt-bill-match/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Order, Receipt and Bill Match";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  const totalOf = (t: Report["totals"]): Record<string, string> => ({ value: signed(t.value), lines: String(t.lines), open: t.open ? String(t.open) : "" });
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = d.results.map((r) => shown.map((c) => c.text(r)));
    const t = totalOf(d.totals);
    rows.push(shown.map((c, i) => (i === 0 ? "Total" : (t[c.key] ?? ""))));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
  }, [base, filters, shown]);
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
    if (i === 0) return lines ? `Total: ${plural(data.totals.lines, "line", "lines")}` : `Total: ${data.count}`;
    return totalOf(data.totals)[c.key] ?? "";
  };
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: every goods receipt line checked against its purchase order and the bills for it: quantity, rate and GST rate, and what is still to be billed or recovered.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            GRN Date From
            <input type="date" value={from} max="9999-12-31" onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Show Only
            <Combobox ariaLabel="Show Only" options={SHOWS} value={show} onChange={(v) => change(setShow)(v || "open")} />
          </label>
          <label>
            Supplier
            <Combobox ariaLabel="Supplier" options={options(data?.suppliers)} value={supplier} empty="All suppliers" onChange={change(setSupplier)} />
          </label>
          <label>
            Branch
            <Combobox ariaLabel="Branch" options={options(data?.branches)} value={branch} empty="All branches" onChange={change(setBranch)} />
          </label>
          <label>
            Ignore Rate Differences Under %
            <input type="number" min="0" max="100" step="0.1" value={tol} onChange={(e) => change(setTol)(e.target.value)} />
          </label>
          <label>
            Group By
            <Combobox ariaLabel="Group By" options={GROUPS} value={by} onChange={(v) => change(setBy)(v || "line")} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Receipt Lines Checked</span>
            <span className="stat-value">{s.checked.toLocaleString("en-IN")}</span>
            <span className="stat-note">from {plural(s.receipts, "goods receipt", "goods receipts")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Fully Matched</span>
            <span className="stat-value rate-down">{s.matched.toLocaleString("en-IN")}</span>
            <span className="stat-note">{s.matched_pct}% of lines</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Received, Not Billed ₹</span>
            <span className="stat-value rate-short">{rupees(s.unbilled)}</span>
            <span className="stat-note">{s.unbilled_lines ? `${plural(s.unbilled_lines, "line", "lines")} · oldest ${plural(s.oldest, "day", "days")}` : "everything received is billed"}</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Billed More Than Kept ₹</span>
            <span className="stat-value bad">{rupees(s.more)}</span>
            <span className="stat-note">{s.more_lines ? `${plural(s.more_lines, "line", "lines")} · goods sent back, no debit note` : "no bill charges for goods not kept"}</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Billed Above Order Rate ₹</span>
            <span className="stat-value bad">{rupees(s.above)}</span>
            <span className="stat-note">
              {plural(s.above_lines, "line", "lines")}
              {s.below_lines ? ` · ${plural(s.below_lines, "line", "lines")} billed below (${rupees(s.below)})` : ""}
            </span>
          </div>
          <div className="stat warn">
            <span className="stat-label">GST Rate or Qty Odd</span>
            <span className="stat-value">{s.gst + s.over}</span>
            <span className="stat-note">
              {s.gst} GST % differs · {s.over} received more than ordered
            </span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick item-analysis" data-title={title}>
          <thead>
            <ColumnSearch key={`${by}-${shown.map((c) => c.key).join(",")}`} onSearch={onSearchShown} />
            <tr>
              {lines && (
                <th className="no-print fold-all-cell" data-no-search="">
                  <FoldAll onExpand={() => folds.all((data?.results ?? []).map((r) => r.key))} onCollapse={folds.none} />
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
            {data && data.results.length === 0 && (
              <tr>
                <td colSpan={cols} className="small">
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : show === "open" ? "Every goods receipt line in these dates matches its order and bills." : "No goods receipt line to show in these dates."}
                </td>
              </tr>
            )}
            {data?.results.map((r) => (
              <Fragment key={r.key}>
                <tr className={folds.is(r.key) ? "open" : undefined}>
                  {lines && (
                    <td className="no-print">
                      <button type="button" className="fold" aria-label={folds.is(r.key) ? "Hide the trail" : "Show the trail"} aria-expanded={folds.is(r.key)} onClick={() => folds.toggle(r.key)}>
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
                {lines && folds.is(r.key) && <TrailRow url={`${base}?trail=${(r as Line).line_id}`} cols={cols} companyId={companyId} line={r as Line} />}
              </Fragment>
            ))}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                {lines && <td className="no-print" />}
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
      <Pager data={data} noun={lines ? "lines" : "rows"} onPage={setPage} />
      {s && (
        <div className="tds-boxes">
          <Section title="By Supplier (with a gap)">
            <table className="report">
              <thead>
                <tr>
                  <th>Supplier</th>
                  <th className="num">Lines</th>
                  <th className="num">Matched</th>
                  <th className="num">Not Billed ₹</th>
                  <th className="num">Billed More ₹</th>
                  <th className="num">Rate Above ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.by_supplier.length === 0 && (
                  <tr>
                    <td colSpan={6} className="small">
                      Every supplier's lines match in these dates.
                    </td>
                  </tr>
                )}
                {s.by_supplier.map((x) => (
                  <tr key={x.name}>
                    <td>{x.name}</td>
                    <td className="num">{x.lines}</td>
                    <td className="num">{x.matched}</td>
                    <td className="num rate-short">{blank(x.unbilled)}</td>
                    <td className="num rate-up">{blank(x.more)}</td>
                    <td className={`num ${Number(x.rate) < 0 ? "rate-down" : "rate-up"}`}>{blank(x.rate)}</td>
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
                {s.watch.map((w) => (
                  <tr key={`${w.kind}-${w.name}-${w.note}`}>
                    <td className="nowrap">
                      <span className={`pill ${WATCH_PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td>{w.name}</td>
                    <td className="small">{w.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="small">Bills for goods we sent back with no debit note, receipts with no bill for 30 days or more, a GST rate on the bill that differs from the order, and receipts above the ordered quantity.</p>
          </Section>
        </div>
      )}
      <p className="small no-print">
        One line per goods receipt line, with its purchase order line and every bill against it (bills without a GRN are expense bills and are left out). "Accepted" is the quantity received less rejected; goods sent back by a purchase return are shown under it and are not expected on a bill. "Qty Gap" is billed
        (less goods settled by debit notes) against accepted less returned: red means billed for more than was kept, amber means part still to be billed. "Value Gap" adds the qty gap at the bill rate (or the order rate when not billed) and the rate difference on the billed qty, in rupees before GST.
        A line is "Matched" when the quantities agree, the bill rate is within the "Ignore Rate Differences Under" margin of the order rate, and the GST rate is the same; rate debit notes and supplementary bills count. "Rate Lower" (blue) is listed so it can be checked, though it costs nothing; "Rate Higher"
        is the same check as the Rate Variance report. "Make Bill" opens a Purchase Invoice for the receipt and "Make Debit Note" a debit note on the bill ("Open Saved Draft" when one exists). Click ▸ to see the trail: order, receipt, returns, bills and debit notes.
      </p>
    </section>
  );
}
