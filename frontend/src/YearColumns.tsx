import { FoldAll, type OpenRows } from "./FoldAll";
import { Fragment, useCallback, type ReactNode } from "react";
import { ColumnSearch } from "./ColumnSearch";

/** One column per year in a purchase report (Sidharth, 2026-12-07, previews
 * mockups/purchase-mis/2 and 3, v2): "Compare With" "Last 2 years" to "Last 5 years". Opening a
 * line shows its detail in rows under the same year columns, so everything stays aligned. */

export const YEAR_COMPARES = [2, 3, 4, 5].map((n) => ({ value: `years_${n}`, label: `Last ${n} years` }));
export const isYears = (compare: string) => compare.startsWith("years_");

export const lakh = (v: string | number | null | undefined) =>
  v === null || v === undefined ? "" : (Number(v) / 100000).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** "▲ 12.5%" in red (costs up) or "▼ 3.1%" in green. */
export function Growth({ value }: { value: string | null | undefined }) {
  if (!value) return null;
  const up = !value.startsWith("-");
  return <span className={up ? "rate-up" : "rate-down"}>{up ? `▲ ${value}%` : `▼ ${value.slice(1)}%`}</span>;
}
export const growthText = (v: string | null | undefined) => (!v ? "" : v.startsWith("-") ? `▼ ${v.slice(1)}%` : `▲ ${v}%`);

/** A small bar per year under a figure, this year green. */
export function Spark({ values }: { values: (number | string | null | undefined)[] }) {
  const nums = values.map((v) => (v === null || v === undefined ? 0 : Number(v)));
  const peak = Math.max(1, ...nums);
  return (
    <span className="mis-spark" aria-hidden="true">
      {nums.map((v, k) => (
        <i key={k} className={k === nums.length - 1 ? "now" : undefined} style={{ height: `${Math.max((v / peak) * 26, v ? 2 : 0)}px` }} />
      ))}
    </span>
  );
}

/** Value / Quantity / Avg Rate: a row of buttons, the picked one green. */
export function Switch<T extends string>({ options, value, onChange, label }: { options: { value: T; label: string }[]; value: T; onChange: (v: T) => void; label: string }) {
  return (
    <span className="year-switch" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} type="button" className={o.value === value ? "on" : undefined} aria-pressed={o.value === value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </span>
  );
}

export type Lead<R> = { label: string; search?: string; sort?: string; num?: boolean; cell: (r: R) => ReactNode };

/** A detail row under an opened line: its label over the lead columns, then one cell per year. */
export function FoldRow({ lead, label, cells, growth, last }: { lead: number; label: string; cells: ReactNode[]; growth?: ReactNode; last?: boolean }) {
  return (
    <tr className={`year-fold${last ? " last" : ""}`}>
      <td className="no-print" />
      <td colSpan={lead} className="year-fold-label">
        {label}
      </td>
      {cells.map((c, i) => (
        <td key={i} className={`num${i === cells.length - 1 ? " mis-current" : ""}`}>
          {c}
        </td>
      ))}
      <td className="num">{growth}</td>
      <td />
    </tr>
  );
}

/** A heading that sorts on click, as on every list (Columns.tsx): grey ⇅, green ▲ or ▼. */
function SortHead({ label, sortKey, sort, setSort, num, search, className }: { label: string; sortKey?: string; sort: string; setSort: (v: string) => void; num?: boolean; search?: boolean; className?: string }) {
  const cls = [num ? "num" : "", className ?? ""].join(" ").trim() || undefined;
  const noBox = search ? undefined : "";
  if (!sortKey)
    return (
      <th className={cls} data-no-search={noBox}>
        {label}
      </th>
    );
  const on = sort === sortKey ? "▲" : sort === `-${sortKey}` ? "▼" : "";
  // Numbers sort biggest first on the first click; names A to Z.
  const next = () => setSort(num ? (on === "▼" ? sortKey : `-${sortKey}`) : on === "▲" ? `-${sortKey}` : sortKey);
  return (
    <th className={cls} data-no-search={noBox}>
      <span
        role="button"
        tabIndex={0}
        className={`sort-head${on ? " on" : ""}`}
        onClick={next}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            next();
          }
        }}
      >
        {label}{" "}
        <span className="sort-arrow" aria-hidden="true">
          {on || "⇅"}
        </span>
      </span>
    </th>
  );
}

/** The year-column table: arrow, lead columns, a column per year, "A Year" and "Share". */
export function YearTable<R extends { key: string }>(props: {
  title: string;
  labels: string[];
  lead: Lead<R>[];
  rows: R[];
  year: (r: R, i: number) => ReactNode;
  growth: (r: R) => string | null;
  share: (r: R) => string;
  folds: OpenRows;
  fold: (r: R) => ReactNode;
  sort: string;
  setSort: (v: string) => void;
  onSearch: (values: Record<string, string>) => void;
  total: { label: string; values: ReactNode[]; growth: string | null } | null;
  empty: string;
}) {
  const { lead, labels, onSearch } = props;
  const cols = lead.length + labels.length + 3;
  const searchKeys = lead.map((l) => l.search ?? "");
  // The arrow column has no box, nor do the year columns.
  const onBoxes = useCallback(
    (values: string[]) => {
      const out: Record<string, string> = {};
      searchKeys.forEach((k, i) => {
        if (k) out[k] = values[i + 1] ?? "";
      });
      onSearch(out);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [searchKeys.join(","), onSearch],
  );
  return (
    <>
      <FoldAll onExpand={() => props.folds.all(props.rows.map((r) => r.key))} onCollapse={props.folds.none} />
      <div className="report-scroll">
        <table className="report pick year-table" data-title={props.title}>
          <thead>
            <tr>
              <th className="no-print" data-no-search="" />
              {lead.map((l) => (
                <SortHead key={l.label} label={l.label} sortKey={l.sort} sort={props.sort} setSort={props.setSort} num={l.num} search={!!l.search} />
              ))}
              {labels.map((y, i) => (
                <SortHead key={y} label={y} sortKey={`y${i}`} sort={props.sort} setSort={props.setSort} num className={i === labels.length - 1 ? "mis-current" : undefined} />
              ))}
              <SortHead label="A Year" sortKey="growth" sort={props.sort} setSort={props.setSort} num />
              <SortHead label="Share" sortKey="share" sort={props.sort} setSort={props.setSort} num />
            </tr>
            <ColumnSearch key={`${lead.map((l) => l.label).join(",")}-${labels.length}`} onSearch={onBoxes} />
          </thead>
          <tbody>
            {props.rows.length === 0 && (
              <tr>
                <td colSpan={cols} className="small">
                  {props.empty}
                </td>
              </tr>
            )}
            {props.rows.map((r) => (
              <Fragment key={r.key}>
                <tr className={props.folds.is(r.key) ? "open" : undefined}>
                  <td className="no-print">
                    <button type="button" className="fold" aria-label={props.folds.is(r.key) ? "Hide the years" : "Show the years"} aria-expanded={props.folds.is(r.key)} onClick={() => props.folds.toggle(r.key)}>
                      {props.folds.is(r.key) ? "▾" : "▸"}
                    </button>
                  </td>
                  {lead.map((l) => (
                    <td key={l.label} className={l.num ? "num" : undefined}>
                      {l.cell(r)}
                    </td>
                  ))}
                  {labels.map((y, i) => (
                    <td key={y} className={`num${i === labels.length - 1 ? " mis-current" : ""}`}>
                      {props.year(r, i)}
                    </td>
                  ))}
                  <td className="num">
                    <Growth value={props.growth(r)} />
                  </td>
                  <td className="num">{props.share(r)}%</td>
                </tr>
                {props.folds.is(r.key) && props.fold(r)}
              </Fragment>
            ))}
            {props.total && props.rows.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                <td colSpan={lead.length}>{props.total.label}</td>
                {props.total.values.map((v, i) => (
                  <td key={i} className={`num${i === labels.length - 1 ? " mis-current" : ""}`}>
                    {v}
                  </td>
                ))}
                <td className="num">
                  <Growth value={props.total.growth} />
                </td>
                <td className="num">100%</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}

/** A small table of names against the years (By Item Group, By State). */
export function YearBox({ head, labels, rows }: { head: string; labels: string[]; rows: { name: string; values: (string | null)[]; growth: string | null; bold?: boolean }[] }) {
  return (
    <table className="report">
      <thead>
        <tr>
          <th>{head}</th>
          {labels.map((y, i) => (
            <th key={y} className={`num${i === labels.length - 1 ? " mis-current" : ""}`}>
              {y}
            </th>
          ))}
          <th className="num">A Year</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.name}>
            <td>{r.bold ? <b>{r.name}</b> : r.name}</td>
            {r.values.map((v, i) => (
              <td key={i} className={`num${i === labels.length - 1 ? " mis-current" : ""}`}>
                {lakh(v)}
              </td>
            ))}
            <td className="num">
              <Growth value={r.growth} />
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
