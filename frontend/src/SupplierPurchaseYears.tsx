import { useOpenRows } from "./FoldAll";
import { useEffect, useState } from "react";
import { api } from "./api";
import { Section } from "./Brand";
import { ErrorNote } from "./ErrorNote";
import type { PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { rupees } from "./Reports";
import { FoldRow, Growth, Spark, YearBox, YearTable, growthText, lakh, type Lead } from "./YearColumns";

/** Supplier-wise Purchase Summary over 2 to 5 years (Sidharth, 2026-12-07, preview
 * mockups/purchase-mis/3-supplier-wise-5-years-preview-v2): a column per year of net purchases;
 * opening a line shows its bills, items, GST, debit notes, Supplier Performance score and main
 * item in rows under the same year columns. */

type Cell = { net: string; bills: number; items: number; gst: string; notes: string } | null;
type Detail = { main_item: string; score: number | null; grade: string } | null;
type Row = { key: string; ledger_id: number; ids: number[]; name: string; names: string[]; gstin: string; state: string; since: string; years: Cell[]; growth: string | null; share: string };
type Pick = { id: number | string; name: string };
type YearSummary = {
  labels: string[];
  first: number | null;
  counts: number[];
  count_growth: string | null;
  values: (string | null)[];
  growth: string | null;
  new: number;
  new_value: string;
  new_share: string | null;
  stopped: number;
  stopped_value: string;
  tops: (string | null)[];
  by_state: { name: string; home: boolean; values: (string | null)[]; growth: string | null }[];
  watch: { kind: string; label: string; name: string; note: string }[];
};
export type SupplierYearsData = Paged<Row> & { company_name: string; years: YearSummary; totals: { values: string[] }; branches: Pick[]; groups: Pick[]; states: Pick[] };

const PILL: Record<string, string> = { fast: "warn", one: "bad", falling: "on", stopped: "warn" };
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

export async function supplierYearSheets(url: string, title: string): Promise<PrintSheet["sheets"]> {
  const d = await api<SupplierYearsData>(url);
  const y = d.years;
  const n = y.labels.length;
  const columns = ["Supplier", "GSTIN", "State", "With Us Since", ...y.labels.map((l) => `${l} ₹`), "A Year", "Share"];
  const rows = d.results.map((r) => [r.name, r.gstin, r.state, r.since, ...r.years.map((c) => (c ? rupees(c.net) : "")), growthText(r.growth), `${r.share}%`]);
  rows.push(["Total", "", "", "", ...d.totals.values.map((v) => rupees(v)), growthText(y.growth), "100%"]);
  const states = y.by_state.map((s) => [s.name, ...s.values.map((v) => (v ? rupees(v) : "")), growthText(s.growth)]);
  return [
    { title, columns, rows, text: [0, 1, 2, 3], right: columns.map((_, i) => i >= 3) },
    { title: "By State", columns: ["State", ...y.labels.map((l) => `${l} ₹`), "A Year"], rows: states, text: [0], right: [false, ...Array(n + 1).fill(true)] },
  ];
}

/** The rows under an opened supplier: its figures by year, then the score and main item. */
function Fold({ r, lead, url }: { r: Row; lead: number; url: string }) {
  const [detail, setDetail] = useState<Detail[] | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<{ results: Detail[] }>(`${url}&detail=${encodeURIComponent(r.key)}`).then((d) => setDetail(d.results), setError);
  }, [url, r.key]);
  const wait = detail === null ? "…" : "";
  const g = (field: "bills" | "items" | "gst") => {
    const vals = r.years.map((c) => (c ? Number(c[field]) : 0));
    const i = vals.findIndex((v) => v > 0);
    const last = vals[vals.length - 1];
    if (i < 0 || i === vals.length - 1 || !last) return null;
    return (((last / vals[i]) ** (1 / (vals.length - 1 - i)) - 1) * 100).toFixed(1);
  };
  const rows: { label: string; cells: string[]; growth?: string | null }[] = [
    { label: "Bills", cells: r.years.map((c) => (c ? String(c.bills) : "")), growth: g("bills") },
    { label: "Items", cells: r.years.map((c) => (c ? String(c.items) : "")), growth: g("items") },
    { label: "GST ₹ (lakh)", cells: r.years.map((c) => lakh(c?.gst)), growth: g("gst") },
    { label: "Debit Notes ₹ (lakh)", cells: r.years.map((c) => (c && Number(c.notes) ? lakh(c.notes) : "")) },
    { label: "Supplier Score", cells: r.years.map((c, i) => (!c ? "" : wait || (detail?.[i]?.score !== null && detail?.[i]?.score !== undefined ? `${detail[i]!.score} ${detail[i]!.grade}` : "—"))) },
    { label: "Main Item", cells: r.years.map((c, i) => (!c ? "" : wait || detail?.[i]?.main_item || "")) },
  ];
  return (
    <>
      {error ? (
        <tr>
          <td />
          <td colSpan={lead + r.years.length + 2}>
            <ErrorNote error={error} />
          </td>
        </tr>
      ) : null}
      {rows.map((x, i) => (
        <FoldRow key={x.label} lead={lead} label={x.label} cells={x.cells} growth={<Growth value={x.growth} />} last={i === rows.length - 1} />
      ))}
    </>
  );
}

export function SupplierYearsBody(props: {
  data: SupplierYearsData | null;
  url: string;
  statement: (id: number) => string;
  sort: string;
  setSort: (v: string) => void;
  onSearch: (v: Record<string, string>) => void;
  searched: boolean;
  setPage: (n: number) => void;
}) {
  const { data } = props;
  const folds = useOpenRows();
  const y = data?.years;
  const labels = y?.labels ?? [];
  const n = labels.length;
  const firstLabel = y && y.first !== null && y.first < n - 1 ? labels[y.first] : "";
  const since = (v: string | number | null | undefined, fmt: (v: string | number) => string) => (firstLabel && v !== null && v !== undefined ? `${fmt(v)} in ${firstLabel}` : "");
  const a = (g: string | null) => (g ? `${g}% a year` : "");
  const join = (...parts: string[]) => parts.filter(Boolean).join(" · ");
  const lead: Lead<Row>[] = [
    {
      label: "Supplier",
      search: "supplier",
      sort: "supplier",
      cell: (r) => (
        <>
          <a
            href={props.statement(r.ledger_id)}
            title={r.names.join(", ")}
            onClick={(e) => {
              e.preventDefault();
              openTab(props.statement(r.ledger_id));
            }}
          >
            {r.name}
          </a>
          <div className="small">{r.gstin || <span className="pill warn">Unregistered</span>}</div>
        </>
      ),
    },
    { label: "State", sort: "state", cell: (r) => r.state },
    { label: "With Us Since", sort: "since", num: true, cell: (r) => r.since },
  ];
  return (
    <>
      {y && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Suppliers Billed</span>
            <span className="stat-value">{y.counts[n - 1].toLocaleString("en-IN")}</span>
            <span className="stat-note">{join(since(y.first !== null ? y.counts[y.first] : null, String), a(y.count_growth))}</span>
            <Spark values={y.counts} />
          </div>
          <div className="stat">
            <span className="stat-label">Net Purchases ₹</span>
            <span className="stat-value">{y.values[n - 1] ? rupees(y.values[n - 1]!) : "-"}</span>
            <span className="stat-note">{join(since(y.first !== null ? y.values[y.first] : null, (v) => `₹${lakh(v)} L`), a(y.growth))}</span>
            <Spark values={y.values} />
          </div>
          <div className="stat info">
            <span className="stat-label">New This Year</span>
            <span className="stat-value">{y.new.toLocaleString("en-IN")}</span>
            <span className="stat-note">{y.new ? `₹${lakh(y.new_value)} L${y.new_share ? `, ${y.new_share}% of purchases` : ""}` : `none new in ${labels[n - 1]}`}</span>
          </div>
          <div className="stat warn">
            <span className="stat-label">Stopped</span>
            <span className="stat-value warn">{y.stopped.toLocaleString("en-IN")}</span>
            <span className="stat-note">{y.stopped ? `billed in ${labels[n - 2]}, none this year · ₹${lakh(y.stopped_value)} L then` : `all of ${labels[n - 2]} billed again`}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Top 5 Suppliers</span>
            <span className="stat-value">{y.tops[n - 1] ?? "-"}%</span>
            <span className="stat-note">{join("of purchases", y.first !== null && y.first < n - 1 && y.tops[y.first] ? `${y.tops[y.first]}% in ${labels[y.first]}` : "")}</span>
            <Spark values={y.tops} />
          </div>
        </div>
      )}
      <YearTable<Row>
        title="Supplier-wise Purchase Summary"
        labels={labels}
        lead={lead}
        rows={data?.results ?? []}
        year={(r, i) => (r.years[i] ? i === n - 1 ? <b>{lakh(r.years[i]!.net)}</b> : lakh(r.years[i]!.net) : "")}
        growth={(r) => r.growth}
        share={(r) => r.share}
        folds={folds}
        fold={(r) => <Fold r={r} lead={lead.length} url={props.url} />}
        sort={props.sort}
        setSort={(v) => {
          props.setSort(v);
          props.setPage(1);
        }}
        onSearch={props.onSearch}
        total={data ? { label: `Total: ${plural(y?.counts[n - 1] ?? 0, "supplier", "suppliers")} this year`, values: data.totals.values.map((v) => lakh(v)), growth: y?.growth ?? null } : null}
        empty={!data ? "Loading…" : props.searched ? "Nothing matches the column searches." : "No submitted bills in these dates in any of the years."}
      />
      <Pager data={data} noun="suppliers" onPage={props.setPage} />
      <p className="small">
        Net purchases ₹ in lakh, after debit notes, before GST · suppliers billed in any of the years are listed · click ▸ for a supplier's figures by year.
      </p>
      {y && (
        <div className="tds-boxes">
          <Section title="By State ₹ (lakh)">
            <YearBox head="State" labels={labels} rows={y.by_state.map((s) => ({ ...s, bold: s.home }))} />
          </Section>
          <Section title="Watch">
            <table className="report watch">
              <tbody>
                {y.watch.length === 0 && (
                  <tr>
                    <td className="small">Nothing to watch.</td>
                  </tr>
                )}
                {y.watch.map((w) => (
                  <tr key={`${w.kind}-${w.name}`}>
                    <td className="nowrap">
                      <span className={`pill ${PILL[w.kind] ?? ""}`}>{w.label}</span>
                    </td>
                    <td>
                      <b>{w.name}</b>: {w.note}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
        </div>
      )}
    </>
  );
}
