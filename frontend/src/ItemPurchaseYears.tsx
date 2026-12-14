import { useOpenRows } from "./FoldAll";
import { useCallback, useState } from "react";
import { api } from "./api";
import { Section } from "./Brand";
import type { PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { rupees } from "./Reports";
import { FoldRow, Growth, Spark, Switch, YearBox, YearTable, growthText, lakh, type Lead } from "./YearColumns";

/** Item-wise Purchase Analysis over 2 to 5 years (Sidharth, 2026-12-07, preview
 * mockups/purchase-mis/2-item-wise-5-years-preview-v2): a column per year of value, quantity or
 * average rate; opening a line shows all three, the bills and suppliers and the main supplier in
 * rows under the same year columns. */

type Cell = { value: string; qty: string | null; avg: string | null; bills: number; suppliers: number; main: string; main_share: string | null } | null;
export type YearRow = {
  key: string;
  item_id: number | null;
  code: string;
  name: string;
  group: string;
  unit: string;
  items: number;
  years: Cell[];
  growth: string | null;
  qty_growth: string | null;
  rate_growth: string | null;
  share: string;
};
type YearSummary = {
  labels: string[];
  first: number | null;
  counts: number[];
  count_growth: string | null;
  values: (string | null)[];
  growth: string | null;
  same_rate: string | null;
  same_items: number;
  new: number;
  new_value: string;
  gone: number;
  tops: (string | null)[];
  by_group: { name: string; values: (string | null)[]; growth: string | null }[];
  watch: { kind: string; label: string; name: string; note: string }[];
};
type Pick = { id: number | string; name: string };
type Data = Paged<YearRow> & { company_name: string; years: YearSummary; totals: { values: string[] }; branches: Pick[]; groups: Pick[] };
export type YearsData = Data;
export type Show = "value" | "qty" | "rate";

export const SHOWS: { value: Show; label: string }[] = [
  { value: "value", label: "Value" },
  { value: "qty", label: "Quantity" },
  { value: "rate", label: "Avg Rate" },
];
const PILL: Record<string, string> = { rate: "bad", falling: "warn", new: "on", gone: "warn" };
const qtyText = (q: string | null | undefined) => (q === null || q === undefined ? "" : Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;

/** The figure a year column shows for one line. */
const shown = (c: Cell, show: Show) => (!c ? "" : show === "value" ? lakh(c.value) : show === "qty" ? qtyText(c.qty) : c.avg === null ? "" : rupees(c.avg));
const growthOf = (r: YearRow, show: Show) => (show === "value" ? r.growth : show === "qty" ? r.qty_growth : r.rate_growth);
const nameOf = (r: YearRow) => (r.code ? `${r.code} ${r.name}` : r.name || "None");

/** The sheets for "Export to Excel": the year columns as shown, every line. */
export async function itemYearSheets(url: string, show: Show, byLabel: string, title: string): Promise<PrintSheet["sheets"]> {
  const d = await api<Data>(url);
  const y = d.years;
  const what = SHOWS.find((s) => s.value === show)!.label;
  const money = show === "value";
  const columns = [byLabel, "Item Group", "Unit", ...y.labels.map((l) => `${l} ${what}${money ? " ₹" : ""}`), "A Year", "Share"];
  const rows = d.results.map((r) => [
    nameOf(r),
    r.group,
    r.unit || "mixed",
    ...r.years.map((c) => (!c ? "" : show === "value" ? rupees(c.value) : show === "qty" ? qtyText(c.qty) : c.avg === null ? "" : rupees(c.avg))),
    growthText(growthOf(r, show)),
    `${r.share}%`,
  ]);
  if (money) rows.push(["Total", "", "", ...d.totals.values.map((v) => rupees(v)), growthText(y.growth), "100%"]);
  const n = y.labels.length;
  const right = columns.map((_, i) => i >= 3);
  const groups = y.by_group.map((g) => [g.name, ...g.values.map((v) => (v ? rupees(v) : "")), growthText(g.growth)]);
  return [
    { title, columns, rows, text: [0, 1, 2], right },
    { title: "By Item Group", columns: ["Item Group", ...y.labels.map((l) => `${l} ₹`), "A Year"], rows: groups, text: [0], right: [false, ...Array(n + 1).fill(true)] },
  ];
}

export function ItemYearsBody(props: {
  data: Data | null;
  by: string;
  byLabel: string;
  show: Show;
  setShow: (v: Show) => void;
  sort: string;
  setSort: (v: string) => void;
  onSearch: (v: Record<string, string>) => void;
  searched: boolean;
  setPage: (n: number) => void;
}) {
  const { data, show } = props;
  const folds = useOpenRows();
  const y = data?.years;
  const labels = y?.labels ?? [];
  const n = labels.length;
  const firstLabel = y && y.first !== null && y.first < n - 1 ? labels[y.first] : "";
  const since = (v: string | number | null | undefined, fmt: (v: string | number) => string) => (firstLabel && v !== null && v !== undefined ? `${fmt(v)} in ${firstLabel}` : "");
  const a = (g: string | null) => (g ? `${g}% a year` : "");
  const join = (...parts: string[]) => parts.filter(Boolean).join(" · ");

  const lead: Lead<YearRow>[] = [
    {
      label: props.byLabel,
      search: "item",
      sort: "item",
      cell: (r) =>
        r.item_id ? (
          <>
            <a
              href={`#/items?view=${r.item_id}`}
              onClick={(e) => {
                e.preventDefault();
                openTab(`#/items?view=${r.item_id}`);
              }}
            >
              {r.code}
            </a>
            <div className="small">{r.name}</div>
          </>
        ) : (
          <>
            {r.name || "None"}
            <div className="small">{plural(r.items, "item", "items")}</div>
          </>
        ),
    },
    ...(props.by === "item" ? [{ label: "Item Group", search: "group_text", sort: "group", cell: (r: YearRow) => r.group }] : []),
    { label: "Unit", search: "unit", cell: (r) => r.unit || <span className="small">mixed</span> },
  ];
  const fold = (r: YearRow) => {
    const unit = r.unit ? ` (${r.unit})` : "";
    const rows: { label: string; cells: string[]; growth?: string | null }[] = [
      { label: `Quantity${unit}`, cells: r.years.map((c) => qtyText(c?.qty)), growth: r.qty_growth },
      { label: "Avg Rate ₹", cells: r.years.map((c) => (c?.avg ? rupees(c.avg) : "")), growth: r.rate_growth },
      { label: "Value ₹ (lakh)", cells: r.years.map((c) => lakh(c?.value)), growth: r.growth },
      { label: "Bills · Suppliers", cells: r.years.map((c) => (c ? `${c.bills} · ${c.suppliers}` : "")) },
      { label: "Main Supplier", cells: r.years.map((c) => (c?.main ? `${c.main}${c.main_share ? ` ${c.main_share}%` : ""}` : "")) },
    ];
    return rows.map((x, i) => <FoldRow key={x.label} lead={lead.length} label={x.label} cells={x.cells} growth={<Growth value={x.growth} />} last={i === rows.length - 1} />);
  };

  return (
    <>
      {y && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">{props.by === "item" ? "Items Bought" : `${props.byLabel} Lines`}</span>
            <span className="stat-value">{y.counts[n - 1].toLocaleString("en-IN")}</span>
            <span className="stat-note">{join(since(y.first !== null ? y.counts[y.first] : null, String), a(y.count_growth))}</span>
            <Spark values={y.counts} />
          </div>
          <div className="stat">
            <span className="stat-label">Purchase Value ₹</span>
            <span className="stat-value">{y.values[n - 1] ? rupees(y.values[n - 1]!) : "-"}</span>
            <span className="stat-note">{join(since(y.first !== null ? y.values[y.first] : null, (v) => `₹${lakh(v)} L`), a(y.growth))}</span>
            <Spark values={y.values} />
          </div>
          <div className="stat warn">
            <span className="stat-label">Avg Rate, Same Items</span>
            <span className="stat-value warn">{y.same_rate === null ? "-" : `${Number(y.same_rate) > 0 ? "+" : ""}${y.same_rate}% a year`}</span>
            <span className="stat-note">{y.same_items ? `on ${plural(y.same_items, "item", "items")} bought in all ${n} years (weighted by value)` : `no item bought in all ${n} years`}</span>
          </div>
          <div className="stat info">
            <span className="stat-label">New Items</span>
            <span className="stat-value">{y.new.toLocaleString("en-IN")}</span>
            <span className="stat-note">{join(`first bought in ${labels[n - 1]}`, y.gone ? `${y.gone} not bought since ${labels[n - 2]}` : "")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Top 10 Lines</span>
            <span className="stat-value">{y.tops[n - 1] ?? "-"}%</span>
            <span className="stat-note">{join("of the value", y.first !== null && y.first < n - 1 && y.tops[y.first] ? `${y.tops[y.first]}% in ${labels[y.first]}` : "")}</span>
            <Spark values={y.tops} />
          </div>
        </div>
      )}
      <div className="row year-show no-print">
        <span className="year-show-label">Year Columns Show</span>
        <Switch label="Year Columns Show" options={SHOWS} value={show} onChange={props.setShow} />
      </div>
      <YearTable<YearRow>
        title="Item-wise Purchase Analysis"
        labels={labels}
        lead={lead}
        rows={data?.results ?? []}
        year={(r, i) => (i === n - 1 ? <b>{shown(r.years[i], show)}</b> : shown(r.years[i], show))}
        growth={(r) => growthOf(r, show)}
        share={(r) => r.share}
        folds={folds}
        fold={fold}
        sort={props.sort}
        setSort={(v) => {
          props.setSort(v);
          props.setPage(1);
        }}
        onSearch={props.onSearch}
        total={show === "value" && data ? { label: `Total: ${plural(data.count, "line", "lines")}`, values: data.totals.values.map((v) => lakh(v)), growth: y?.growth ?? null } : null}
        empty={!data ? "Loading…" : props.searched ? "Nothing matches the column searches." : "No submitted bills in these dates in any of the years."}
      />
      <Pager data={data} noun="lines" onPage={props.setPage} />
      <p className="small">
        {show === "value" ? "₹ in lakh" : show === "qty" ? "Quantity in the unit on the bill" : "Average rate ₹ (value over quantity)"} · sorted by {labels[n - 1] ?? "this year"} value unless a heading is clicked · click ▸ for every figure of a line by year.
      </p>
      {y && (
        <div className="tds-boxes">
          <Section title="By Item Group ₹ (lakh)">
            <YearBox head="Item Group" labels={labels} rows={y.by_group} />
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

export const useYearsSearch = (setPage: (n: number) => void) => {
  const [searches, setSearches] = useState<Record<string, string>>({});
  const onSearch = useCallback(
    (v: Record<string, string>) => {
      setSearches((was) => {
        if (JSON.stringify(was) === JSON.stringify(v)) return was;
        setPage(1);
        return v;
      });
    },
    [setPage],
  );
  return { searches, onSearch };
};
