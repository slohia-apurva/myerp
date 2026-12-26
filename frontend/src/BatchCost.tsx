import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { BatchLink } from "./BatchLink";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { FoldAll } from "./FoldAll";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";

/** Reports › Stock › Batch Cost (Sidharth, 2026-12-05, preview mockups/batch-cost/2): each batch
 * received in the period under its item, what one unit cost and how that cost was built up. */

type Ref = { kind: string; id: number; number: string; date: string; page: string };
type BatchRow = {
  key: string;
  id: number;
  number: string;
  stores: string[];
  received: string | null;
  receipts: Ref[];
  suppliers: string[];
  foreign: string[];
  unit: string;
  qty_in: string;
  qty_left: string;
  rate: string;
  charges: string;
  duty: string;
  bill: string;
  notes: string;
  cost: string;
  over: string | null;
  value: string;
  value_left: string;
  status: "final" | "bill" | "duty";
};
type ItemRow = {
  key: string;
  item_id: number;
  code: string;
  name: string;
  hsn: string;
  unit: string;
  qty_in: string;
  qty_left: string;
  rate: string;
  cost: string;
  low: string;
  high: string;
  over: string | null;
  value: string;
  value_left: string;
  batches: BatchRow[];
};
/** A line of the table: an item, or one of its batches. */
type Row = { item: ItemRow; batch: BatchRow | null };
type Step = { step: string; name: string; kind: string; page: string; id: number; number: string; date: string | null; amount: string; per_unit: string; ppd: string; note: string };
type Used = { kind: string; label: string; page: string; id: number; number: string; qty: string; value: string };
type Steps = { batch: string; unit: string; qty_in: string; cost: string; value: string; steps: Step[]; used: Used[]; used_qty: string; used_value: string; qty_left: string; value_left: string };
type Watch = { kind: string; label: string; name: string; note: string };
type Summary = {
  items: number;
  batches: number;
  value: string;
  purchase: string;
  added: string;
  added_pct: string | null;
  not_final: number;
  value_left: string;
  steps: { step: string; name: string; batches: number; amount: string; pct: string | null; ppd: string }[];
  watch: Watch[];
};
type Pick = { id: number | string; name: string };
type Report = Paged<ItemRow> & {
  company_name: string;
  branches: Pick[];
  groups: Pick[];
  brands: Pick[];
  show: string;
  summary: Summary;
  totals: { items: number; batches: number; value: string; value_left: string };
};

const SHOWS = [
  { value: "received", label: "Batches received in period" },
  { value: "stock", label: "Batches in stock on To date" },
];
const STATUS: Record<string, [string, string]> = { final: ["Final", "on"], bill: ["Bill Pending", "warn"], duty: ["Duty Pending", "warn"] };
const WATCH_PILL: Record<string, string> = { bill: "warn", duty: "warn", dearer: "bad", apart: "bad", late: "bad" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const today = () => iso(new Date());
const monthStart = () => `${today().slice(0, 8)}01`;
const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const qtyText = (qty: string, unit: string) => `${Number(qty).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })} ${unit}`;
const nil = (v: string) => Number(v) === 0;
/** A figure per unit: blank when nil, + for more (red), - for less (green). */
const signed = (v: number) => (v === 0 ? "" : `${v > 0 ? "+" : ""}${v.toFixed(2)}`);
const tone = (v: number | string | null) => (v === null || Number(v) === 0 ? undefined : Number(v) > 0 ? "rate-up" : "rate-down");
const pctText = (v: string | null) => (v === null ? "" : `${Number(v) > 0 ? "+" : ""}${v}%`);
const diffOf = (b: BatchRow) => Number(b.bill) + Number(b.notes);
const blankOf = (v: string | undefined) => (v === undefined || nil(v) ? "" : v);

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

/** One batch's cost steps, the entries behind them, what was used and what is left; above them the
 * facts moved out of the table (Sidharth, 2026-12-14, preview mockups/batch-cost/5): store, receipt,
 * supplier in full and an import's foreign rate. */
function StepsRow({ url, cols, companyId, batch }: { url: string; cols: number; companyId: number; batch: BatchRow }) {
  const [data, setData] = useState<Steps | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Steps>(url).then(setData, setError);
  }, [url]);
  const doc = (page: string, id: number, number: string) => (page ? <Link href={`#/companies/${companyId}/${page}?view=${id}`}>{number || "(draft)"}</Link> : number);
  return (
    <tr className="fold-out">
      <td />
      <td colSpan={cols - 1}>
        <div className="batch-cost-facts">
          <div>
            <b>Store</b>
            {batch.stores.join(", ") || "—"}
          </div>
          <div>
            <b>{batch.receipts.length > 1 ? "Receipts" : "Receipt"}</b>
            {batch.receipts.length === 0
              ? "—"
              : batch.receipts.map((r, i) => (
                  <Fragment key={`${r.kind}-${r.id}`}>
                    {i > 0 && ", "}
                    {doc(r.page, r.id, r.number)}
                  </Fragment>
                ))}
          </div>
          <div>
            <b>Supplier / Source</b>
            {batch.suppliers.join("; ") || "—"}
          </div>
          {batch.foreign.length > 0 && (
            <div>
              <b>Foreign Rate</b>
              {batch.foreign.join("; ")}
            </div>
          )}
        </div>
        <ErrorNote error={error} />
        {data === null ? (
          <span className="small">Loading…</span>
        ) : (
          <table className="report inner">
            <thead>
              <tr>
                <th>Cost Step</th>
                <th>Entry</th>
                <th>Date</th>
                <th className="num">Amount ₹</th>
                <th className="num">Per {data.unit} ₹</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {data.steps.map((s) => (
                <tr key={`${s.step}-${s.kind}-${s.id}-${s.note}`}>
                  <td>{s.name}</td>
                  <td>{doc(s.page, s.id, s.number)}</td>
                  <td className="nowrap">{dmy(s.date)}</td>
                  <td className={`num ${s.step === "goods" ? "" : (tone(s.amount) ?? "")}`}>{rupees(s.amount)}</td>
                  <td className="num">{s.per_unit}</td>
                  <td className="small">
                    {s.note}
                    {!nil(s.ppd) && ` · ${rupees(s.ppd)} of it was for goods already used, so it went to Purchase Price Difference`}
                  </td>
                </tr>
              ))}
              <tr className="report-total">
                <td>Cost Per Unit</td>
                <td />
                <td />
                <td className="num">{rupees(data.value)}</td>
                <td className="num">{data.cost}</td>
                <td>for {qtyText(data.qty_in, data.unit)} received</td>
              </tr>
              <tr>
                <td>Used</td>
                <td colSpan={2}>
                  {data.used.length === 0
                    ? "none yet"
                    : data.used.map((u, i) => (
                        <Fragment key={`${u.kind}-${u.id}`}>
                          {i > 0 && ", "}
                          {doc(u.page, u.id, u.number)}
                        </Fragment>
                      ))}
                </td>
                <td className="num">{nil(data.used_value) ? "" : rupees(data.used_value)}</td>
                <td />
                <td className="small">{nil(data.used_qty) ? "" : `${qtyText(data.used_qty, data.unit)} issued at the batch's own cost at the time`}</td>
              </tr>
              <tr className="report-total">
                <td>Left in Stock</td>
                <td />
                <td />
                <td className="num">{rupees(data.value_left)}</td>
                <td />
                <td>{qtyText(data.qty_left, data.unit)}</td>
              </tr>
            </tbody>
          </table>
        )}
      </td>
    </tr>
  );
}

/** A long name kept to one line: cut with "…", in full when pointed at. */
function Cut({ text, wide }: { text: string; wide?: boolean }) {
  return (
    <span className={`batch-cost-cut${wide ? " wide" : ""}`} title={text}>
      {text}
    </span>
  );
}
const unique = (list: string[]) => [...new Set(list)];
/** An item's own batch when it has only one: that batch is shown on the item's line. */
const only = (item: ItemRow) => (item.batches.length === 1 ? item.batches[0] : null);
const pending = (item: ItemRow) => item.batches.filter((b) => b.status !== "final").length;

/** Reports › Stock › Batch Cost: one line per item, ▸ for its batches and ▸ on a batch for its cost
 * steps (Sidharth, 2026-12-14, preview mockups/batch-cost/5), as the Stock Summary. */
export function BatchCostPage({ companyId }: { companyId: number }) {
  const [from, setFrom] = useKept("BatchCost.from", monthStart());
  const [to, setTo] = useKept("BatchCost.to", today());
  const [show, setShow] = useKept("BatchCost.show", "received");
  const [branch, setBranch] = useKept("BatchCost.branch", "");
  const [group, setGroup] = useKept("BatchCost.group", "");
  const [brand, setBrand] = useKept("BatchCost.brand", "");
  const [notFinal, setNotFinal] = useKept("BatchCost.notFinal", false);
  const [withBatches, setWithBatches] = useKept("BatchCost.showBatches", false);
  const [page, setPage] = useKept("BatchCost.page", 1);
  /** Items folded the other way from the last "Expand All" / "Collapse All". */
  const [flipped, setFlipped] = useState<Record<string, boolean>>({});
  const [open, setOpen] = useState("");
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;
  const received = show === "received";

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "item",
        label: "Item",
        fixed: true,
        search: "item",
        cell: ({ item, batch }) =>
          batch ? (
            <span className="batch-cost-sub">└</span>
          ) : (
            <span className="batch-cost-name">
              <Link href={`#/items?view=${item.item_id}`}>{item.code}</Link> <Cut text={item.name} wide />
            </span>
          ),
        text: ({ item, batch }) => (batch ? "" : `${item.code} ${item.name}`.trim()),
      },
      {
        key: "batch",
        label: "Batch",
        standard: true,
        search: "batch",
        sort: false,
        nowrap: true,
        cell: ({ item, batch }) => {
          const b = batch ?? only(item);
          return b ? <BatchLink id={b.id} number={b.number} /> : <span className="grey">{plural(item.batches.length, "batch", "batches")}</span>;
        },
        text: ({ item, batch }) => (batch ?? only(item))?.number ?? plural(item.batches.length, "batch", "batches"),
      },
      {
        key: "received",
        label: "Received",
        standard: true,
        sort: false,
        nowrap: true,
        cell: ({ item, batch }) => dmy((batch ?? only(item))?.received ?? null),
        text: ({ item, batch }) => dmy((batch ?? only(item))?.received ?? null),
      },
      {
        key: "supplier",
        label: "Supplier",
        standard: true,
        search: "supplier",
        sort: false,
        nowrap: true,
        cell: ({ item, batch }) => {
          const names = unique((batch ? [batch] : item.batches).flatMap((b) => b.suppliers));
          return names.length > 1 && !batch ? <span className="grey">{plural(names.length, "supplier", "suppliers")}</span> : <Cut text={names.join("; ")} />;
        },
        text: ({ item, batch }) => unique((batch ? [batch] : item.batches).flatMap((b) => b.suppliers)).join("; "),
      },
      {
        key: "store",
        label: "Store",
        search: "store",
        sort: false,
        nowrap: true,
        cell: ({ item, batch }) => unique((batch ? [batch] : item.batches).flatMap((b) => b.stores)).join(", "),
        text: ({ item, batch }) => unique((batch ? [batch] : item.batches).flatMap((b) => b.stores)).join(", "),
      },
      {
        key: "qty",
        label: "Qty Received",
        standard: received,
        num: true,
        cell: ({ item, batch }) => (batch ? qtyText(batch.qty_in, batch.unit) : <b>{qtyText(item.qty_in, item.unit)}</b>),
        text: ({ item, batch }) => (batch ? qtyText(batch.qty_in, batch.unit) : qtyText(item.qty_in, item.unit)),
      },
      {
        key: "left",
        label: "Qty Left",
        standard: !received,
        num: true,
        cell: ({ item, batch }) => (batch ? qtyText(batch.qty_left, batch.unit) : <b>{qtyText(item.qty_left, item.unit)}</b>),
        text: ({ item, batch }) => (batch ? qtyText(batch.qty_left, batch.unit) : qtyText(item.qty_left, item.unit)),
      },
      {
        key: "rate",
        label: "Purchase Rate ₹",
        standard: true,
        num: true,
        cell: ({ item, batch }) => (batch ? batch.rate : <b title={only(item) ? undefined : "average, weighted by quantity"}>{item.rate}</b>),
        text: ({ item, batch }) => (batch ? batch.rate : item.rate),
      },
      { key: "charges", label: "Charges ₹", num: true, sort: false, cell: ({ item, batch }) => blankOf((batch ?? only(item))?.charges), text: ({ item, batch }) => blankOf((batch ?? only(item))?.charges) },
      { key: "duty", label: "Duty ₹", num: true, sort: false, cell: ({ item, batch }) => blankOf((batch ?? only(item))?.duty), text: ({ item, batch }) => blankOf((batch ?? only(item))?.duty) },
      {
        key: "bill",
        label: "Bill Diff & Notes ₹",
        num: true,
        sort: false,
        cell: ({ item, batch }) => {
          const b = batch ?? only(item);
          return b ? <span className={tone(diffOf(b))}>{signed(diffOf(b))}</span> : "";
        },
        text: ({ item, batch }) => {
          const b = batch ?? only(item);
          return b ? signed(diffOf(b)) : "";
        },
      },
      {
        key: "cost",
        label: "Cost / Unit ₹",
        standard: true,
        num: true,
        cell: ({ item, batch }) =>
          batch ? (
            <b>{batch.cost}</b>
          ) : (
            <>
              <b className="batch-cost-avg">{item.cost}</b>
              {item.batches.length > 1 && Number(item.low) !== Number(item.high) && (
                <span className="small batch-cost-range" title="cheapest and dearest batch">
                  {item.low} – {item.high}
                </span>
              )}
            </>
          ),
        text: ({ item, batch }) => (batch ? batch.cost : item.cost),
      },
      {
        key: "over",
        label: "Over",
        standard: true,
        num: true,
        cell: (r) => {
          const v = r.batch ? r.batch.over : r.item.over;
          return (
            <span className={tone(v)} title="cost per unit over the purchase rate">
              {pctText(v)}
            </span>
          );
        },
        text: (r) => pctText(r.batch ? r.batch.over : r.item.over),
      },
      {
        key: "value",
        label: "Value ₹",
        standard: received,
        num: true,
        cell: ({ item, batch }) => (batch ? rupees(batch.value) : <b>{rupees(item.value)}</b>),
        text: ({ item, batch }) => rupees(batch ? batch.value : item.value),
      },
      {
        key: "value_left",
        label: "Value Left ₹",
        standard: !received,
        num: true,
        cell: ({ item, batch }) => (batch ? rupees(batch.value_left) : <b>{rupees(item.value_left)}</b>),
        text: ({ item, batch }) => rupees(batch ? batch.value_left : item.value_left),
      },
      {
        key: "status",
        label: "Cost",
        standard: true,
        sort: false,
        nowrap: true,
        cell: ({ item, batch }) => {
          const b = batch ?? only(item);
          if (b) return <span className={`pill ${STATUS[b.status][1]}`}>{STATUS[b.status][0]}</span>;
          const n = pending(item);
          return n ? <span className="pill warn">{n} Pending</span> : <span className="pill on">Final</span>;
        },
        text: ({ item, batch }) => {
          const b = batch ?? only(item);
          if (b) return STATUS[b.status][0];
          const n = pending(item);
          return n ? `${n} Pending` : "Final";
        },
      },
    ],
    [received],
  );
  const columns = useColumns<Row>("batch-cost", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("BatchCost", shown, setPage);
  // A batch search opens the items so the matching batches show.
  const opened = withBatches || !!searches.batch;

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (from) q.set("from", from);
    if (to) q.set("to", to);
    q.set("show", show);
    if (branch) q.set("branch", branch);
    if (group) q.set("group", group);
    if (brand) q.set("brand", brand);
    if (notFinal) q.set("not_final", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [from, to, show, branch, group, brand, notFinal, columns.sort, searches]);
  const base = `v1/companies/${companyId}/batch-cost/`;
  useEffect(() => {
    setError("");
    api<Report>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page]);

  const title = "Batch Cost";
  const scope = [data?.company_name, `${dmy(from) || "start"} to ${dmy(to) || "today"}`].filter(Boolean).join(" · ");
  // An item with one batch already shows it on its own line.
  const flatten = (items: ItemRow[]): Row[] => items.flatMap((item) => [{ item, batch: null }, ...(opened && !only(item) ? item.batches.map((batch) => ({ item, batch })) : [])]);
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${base}?${filters}&all=1`);
    const rows = flatten(d.results).map((r) => shown.map((c) => c.text(r)));
    rows.push(shown.map((c, i) => (i === 0 ? `Total: ${plural(d.totals.items, "item", "items")}, ${plural(d.totals.batches, "batch", "batches")}` : c.key === "value" ? rupees(d.totals.value) : c.key === "value_left" ? rupees(d.totals.value_left) : "")));
    return [{ title, columns: shown.map((c) => c.label), rows, text: shown.map((c, i) => (c.num ? -1 : i)).filter((i) => i >= 0), right: shown.map((c) => !!c.num) }];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, filters, shown, opened]);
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
      setOpen("");
    };
  const cols = shown.length + 1;
  // A batch's ▸ sits before its number, or beside the └ when the Batch column is hidden.
  const foldAt = shown.some((c) => c.key === "batch") ? "batch" : "item";
  const cell = (c: ReportColumn<Row>) => (c.num ? "num" : c.nowrap ? "nowrap" : undefined);
  const steps = (batch: BatchRow) => <StepsRow url={`${base}?batch=${batch.id}&to=${to}${branch ? `&branch=${branch}` : ""}`} cols={cols} companyId={companyId} batch={batch} />;
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: ${received ? `batches received from ${dmy(from) || "the start"} to ${dmy(to) || "today"}` : `batches in stock on ${dmy(to) || "today"}`}, one line per item; open an item for its batches and a batch for how its cost was built up.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            Received From
            <input type="date" value={from} max="9999-12-31" disabled={!received} onChange={(e) => change(setFrom)(e.target.value)} />
          </label>
          <label>
            To
            <input type="date" value={to} max="9999-12-31" onChange={(e) => change(setTo)(e.target.value)} />
          </label>
          <label>
            Store
            <Combobox ariaLabel="Store" options={options(data?.branches)} value={branch} empty="All stores" onChange={change(setBranch)} />
          </label>
          <label>
            Item Group
            <Combobox ariaLabel="Item Group" options={options(data?.groups)} value={group} empty="All groups" onChange={change(setGroup)} />
          </label>
          <label>
            Brand
            <Combobox ariaLabel="Brand" options={options(data?.brands)} value={brand} empty="All brands" onChange={change(setBrand)} />
          </label>
          <label>
            Show
            <Combobox ariaLabel="Show" options={SHOWS} value={show} onChange={(v) => change(setShow)(v || "received")} />
          </label>
          <label className="report-tick">
            <input type="checkbox" checked={notFinal} onChange={(e) => change(setNotFinal)(e.target.checked)} /> Cost Not Final Only
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">{received ? "Batches Received" : "Batches in Stock"}</span>
            <span className="stat-value">{s.batches.toLocaleString("en-IN")}</span>
            <span className="stat-note">of {plural(s.items, "item", "items")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">{received ? "Value Received ₹" : "Value Left ₹"}</span>
            <span className="stat-value">{rupees(received ? s.value : s.value_left)}</span>
            <span className="stat-note">{received ? `at landed cost (purchase ₹${rupees(s.purchase)})` : "at each batch's own cost"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Added Over Purchase Rate ₹</span>
            <span className="stat-value">{rupees(s.added)}</span>
            <span className="stat-note">{s.added_pct ? `${pctText(s.added_pct)}: ` : ""}freight, duty, bill differences, less debit notes</span>
          </div>
          <div className="stat bad">
            <span className="stat-label">Cost Not Final</span>
            <span className="stat-value bad">{s.not_final}</span>
            <span className="stat-note">batches with a bill or duty still to come</span>
          </div>
        </div>
      )}
      <div className="report-scroll">
        <table className="report pick batch-cost" data-title={title}>
          <thead>
            <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={(values) => onSearch(values.slice(1))} />
            <tr>
              <th className="no-print fold-all-cell" data-no-search="">
                <FoldAll
                  onExpand={() => {
                    setWithBatches(true);
                    setFlipped({});
                  }}
                  onCollapse={() => {
                    setWithBatches(false);
                    setFlipped({});
                    setOpen("");
                  }}
                />
              </th>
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
                  {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : received ? "No batch was received in these dates." : "No batch is in stock on this day."}
                </td>
              </tr>
            )}
            {data?.results.map((item) => {
              const one = only(item);
              const folded = one ? open !== one.key : opened === !!flipped[item.key];
              const fold = () => (one ? setOpen(folded ? one.key : "") : setFlipped({ ...flipped, [item.key]: !flipped[item.key] }));
              const what = one ? "the cost steps" : "its batches";
              return (
                <Fragment key={item.key}>
                  <tr className={`batch-cost-item${folded ? "" : " open"}`}>
                    <td className="no-print">
                      <button type="button" className="fold" aria-label={folded ? `Show ${what}` : `Hide ${what}`} aria-expanded={!folded} onClick={fold}>
                        {folded ? "▸" : "▾"}
                      </button>
                    </td>
                    {shown.map((c) => (
                      <td key={c.key} className={cell(c)}>
                        {c.cell({ item, batch: null })}
                      </td>
                    ))}
                  </tr>
                  {one && !folded && steps(one)}
                  {!one &&
                    !folded &&
                    item.batches.map((batch) => (
                      <Fragment key={batch.key}>
                        <tr className={`batch-cost-line${open === batch.key ? " open" : ""}`}>
                          <td className="no-print" />
                          {shown.map((c) => (
                            <td key={c.key} className={cell(c)}>
                              {c.key === foldAt && (
                                <button type="button" className="fold batch-cost-fold no-print" aria-label={open === batch.key ? "Hide the cost steps" : "Show the cost steps"} aria-expanded={open === batch.key} onClick={() => setOpen(open === batch.key ? "" : batch.key)}>
                                  {open === batch.key ? "▾" : "▸"}
                                </button>
                              )}
                              {c.cell({ item, batch })}
                            </td>
                          ))}
                        </tr>
                        {open === batch.key && steps(batch)}
                      </Fragment>
                    ))}
                </Fragment>
              );
            })}
            {data && data.results.length > 0 && (
              <tr className="report-total">
                <td className="no-print" />
                {shown.map((c, i) => (
                  <td key={c.key} className={c.num ? "num" : "nowrap"}>
                    {i === 0 ? `Total: ${plural(data.totals.items, "item", "items")}, ${plural(data.totals.batches, "batch", "batches")}` : c.key === "value" ? rupees(data.totals.value) : c.key === "value_left" ? rupees(data.totals.value_left) : ""}
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="items" onPage={setPage} />
      {s && (
        <div className="tds-boxes">
          <Section title="Where the Extra Cost Came From">
            <table className="report batch-cost-box">
              <thead>
                <tr>
                  <th>Cost Step</th>
                  <th className="num">Batches</th>
                  <th className="num">Amount ₹</th>
                  <th className="num">Per Cent of Purchase</th>
                  <th className="num">Of Which Went to Purchase Price Difference ₹</th>
                </tr>
              </thead>
              <tbody>
                {s.steps.map((x) => (
                  <tr key={x.step}>
                    <td>{x.name}</td>
                    <td className="num">{x.batches}</td>
                    <td className={`num ${x.step === "notes" ? (tone(x.amount) ?? "") : ""}`}>{nil(x.amount) ? "—" : rupees(x.amount)}</td>
                    <td className="num">{nil(x.amount) ? "" : pctText(x.pct)}</td>
                    <td className="num">{nil(x.ppd) ? "—" : rupees(x.ppd)}</td>
                  </tr>
                ))}
                <tr className="report-total">
                  <td>Total</td>
                  <td />
                  <td className="num">{rupees(s.added)}</td>
                  <td className="num">{pctText(s.added_pct)}</td>
                  <td className="num">{rupees(s.steps.reduce((t, x) => t + Number(x.ppd), 0).toFixed(2))}</td>
                </tr>
              </tbody>
            </table>
          </Section>
          <Section title="Watch">
            <table className="report batch-cost-box watch">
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
            <p className="small">Batches whose bill or customs duty is still to come, items dearer than in the period before, items whose batches cost far apart, and cost that came after part of a batch was used.</p>
          </Section>
        </div>
      )}
      <p className="small no-print">
        One line per item with batches received between "Received From" and "To" (goods receipts, opening stock); "Show" can also be "Batches in stock on To date". The item line gives the average for the period: purchase rate and cost per unit, each weighted by quantity received, with the cheapest and dearest batch. Click ▸ on an
        item for its batches (an item with one batch shows it on its own line), or "Expand All" to open every item; click ▸ on a batch for the store, the receipt, the supplier and each cost step with the entry that made it. The batch number opens Batch Trace. "Cost" says "Bill Pending" until the receipt is billed
        and "Duty Pending" until an import's Bill of Entry is submitted. "Choose Columns…" in "Actions" adds Store, Charges, Duty, Bill Diff &amp; Notes, Qty Left or Value Left. Items that are not batch-tracked are not in this report.
      </p>
    </section>
  );
}
