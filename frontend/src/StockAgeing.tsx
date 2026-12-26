import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { BatchLink } from "./BatchLink";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, type MenuItem, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { excelItem, useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy, rupees } from "./Reports";

/** Reports › Stock › Stock Ageing (Sidharth, 2026-12-19, preview mockups/stock-ageing/1): how old
 * the stock is on a day, at FIFO cost, by age bucket and store, with the oldest stock first. */

type Row = {
  key: string;
  item: number;
  item_number: string;
  item_name: string;
  item_group: string;
  brand: string;
  batch: string;
  batch_id: number | null;
  store: string;
  branch: number;
  bin: string;
  received: string | null;
  age: number;
  bucket: number;
  qty: string;
  unit: string;
  value: string;
  last_out: string | null;
  best_before: string | null;
  status: string;
  status_label: string;
};
type Store = { id: number; name: string; buckets: string[]; total: string; avg_age: number; old_share: string };
type Summary = {
  total: string;
  items: number;
  batches: number;
  stores: number;
  old_value: string;
  old_share: string;
  old_lines: number;
  avg_age: number;
  oldest: number;
  slow_items: number;
  slow_value: string;
  slow_days: number;
  buckets: { label: string; value: string; share: string }[];
  by_store: Store[];
  totals: { buckets: string[]; total: string; avg_age: number; old_share: string };
};
type Pick = { id: number; name: string };
type Report = Paged<Row> & { company_name: string; branches: Pick[]; groups: Pick[]; brands: Pick[]; summary: Summary };

/** Age buckets: one green, lighter to darker as stock gets older, and red for 180+. */
const COLOURS = ["#b7dfc5", "#7cc39a", "#3f9e6b", "#1e6b45", "#b54a2e"];
const BUCKETS = ["0–30", "31–60", "61–90", "91–180", "180+"];
const SLOW = ["30", "60", "90", "120", "180", "365"].map((d) => ({ value: d, label: `${d} days` }));
const STATUSES = [
  { value: "past", label: "Past Best Before" },
  { value: "soon", label: "Best Before Soon" },
  { value: "none", label: "No Stock Out" },
  { value: "slow", label: "Slow Moving" },
];
const PILL: Record<string, string> = { past: "bad", soon: "bad", none: "bad", slow: "warn" };
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const options = (list: Pick[] | undefined) => (list ?? []).map((x) => ({ value: String(x.id), label: x.name }));
const lakh = (v: string) => `₹${(Number(v) / 100000).toLocaleString("en-IN", { maximumFractionDigits: 1 })}L`;
const whole = (v: string) => Math.round(Number(v)).toLocaleString("en-IN");
/** A round step for the chart's lines: 1, 2 or 5 × a power of ten. */
const niceStep = (peak: number) => {
  const raw = peak / 4;
  const ten = 10 ** Math.floor(Math.log10(raw || 1));
  return ([1, 2, 5, 10].find((m) => m * ten >= raw) ?? 10) * ten;
};
const qty = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

function Link({ href, title, children }: { href: string; title?: string; children: React.ReactNode }) {
  return (
    <a
      href={href}
      title={title}
      onClick={(e) => {
        if (e.ctrlKey || e.metaKey) return;
        e.preventDefault();
        openTab(href);
      }}
    >
      {children}
    </a>
  );
}

/** Value in each age bucket; a click on a bar narrows "Oldest Stock" to it. */
function AgeBars({ buckets, picked, onPick }: { buckets: Summary["buckets"]; picked: string; onPick: (b: string) => void }) {
  const W = 540;
  const H = 180;
  const top = 34;
  const left = 56;
  const values = buckets.map((b) => Number(b.value));
  const most = Math.max(1, ...values);
  const step = niceStep(most);
  const peak = Math.ceil(most / step) * step;
  const marks = Array.from({ length: Math.round(peak / step) + 1 }, (_, k) => k);
  const y = (v: number) => top + H - (v / peak) * H;
  const slot = (W - left - 10) / buckets.length;
  const bw = Math.min(64, slot * 0.7);
  return (
    <svg className="rate-chart ageing-chart" viewBox={`0 0 ${W} ${top + H + 44}`} role="img" aria-label="Stock value by age">
      {marks.map((k) => (
        <g key={k}>
          <line x1={left} x2={W - 10} y1={y(k * step)} y2={y(k * step)} stroke="#eef1f3" />
          <text x={left - 8} y={y(k * step) + 4} fontSize="11" textAnchor="end" fill="#55606b">
            {lakh(String(k * step))}
          </text>
        </g>
      ))}
      {buckets.map((b, i) => {
        const v = values[i];
        const x = left + slot * i + (slot - bw) / 2;
        const h = Math.max(y(0) - y(v), v > 0 ? 1 : 0);
        const dim = picked !== "" && picked !== String(i);
        return (
          <g key={b.label} className="ageing-bar" onClick={() => onPick(picked === String(i) ? "" : String(i))} opacity={dim ? 0.35 : 1}>
            <rect x={left + slot * i} y={top - 30} width={slot} height={H + 60} fill="transparent" />
            <path d={h > 4 ? `M${x},${y(0)} V${y(v) + 4} Q${x},${y(v)} ${x + 4},${y(v)} H${x + bw - 4} Q${x + bw},${y(v)} ${x + bw},${y(v) + 4} V${y(0)} Z` : `M${x},${y(0)} V${y(0) - h} H${x + bw} V${y(0)} Z`} fill={COLOURS[i]}>
              <title>{`${b.label} days: ₹${rupees(b.value)} (${b.share}%). Click to list this stock.`}</title>
            </path>
            <text x={x + bw / 2} y={y(v) - 16} fontSize="12" fontWeight="700" textAnchor="middle" fill="#1f2933">
              {lakh(b.value)}
            </text>
            <text x={x + bw / 2} y={y(v) - 4} fontSize="10.5" textAnchor="middle" fill="#55606b">
              {Math.round(Number(b.share))}%
            </text>
            <text x={x + bw / 2} y={y(0) + 18} fontSize="12" textAnchor="middle" fill="#1f2933">
              {b.label}
            </text>
          </g>
        );
      })}
      <text x={left + (W - 10 - left) / 2} y={y(0) + 36} fontSize="11" textAnchor="middle" fill="#55606b">
        Age in days, from the day the stock first came in
      </text>
    </svg>
  );
}

/** One store's value split over the buckets, as a thin bar. */
function Spread({ values }: { values: string[] }) {
  const total = values.reduce((s, v) => s + Number(v), 0);
  const W = 110;
  let x = 0;
  return (
    <svg width={W} height={16} aria-hidden="true">
      {values.map((v, i) => {
        const w = total ? (Number(v) / total) * W : 0;
        const at = x;
        x += w;
        return w > 0 ? (
          <rect key={i} x={at + 1} y={2} width={Math.max(w - 2, 1)} height={12} rx={2} fill={COLOURS[i]}>
            <title>{`${BUCKETS[i]} days: ₹${rupees(v)}`}</title>
          </rect>
        ) : null;
      })}
    </svg>
  );
}

export function StockAgeingPage({ companyId }: { companyId: number }) {
  const [asOn, setAsOn] = useKept("StockAgeing.asOn", iso(new Date()));
  const [branch, setBranch] = useKept("StockAgeing.branch", "");
  const [group, setGroup] = useKept("StockAgeing.group", "");
  const [brand, setBrand] = useKept("StockAgeing.brand", "");
  const [slow, setSlow] = useKept("StockAgeing.slow", "90");
  const [bucket, setBucket] = useKept("StockAgeing.bucket", "");
  const [store, setStore] = useKept("StockAgeing.store", "");
  const [status, setStatus] = useKept("StockAgeing.status", "");
  const [page, setPage] = useKept("StockAgeing.page", 1);
  const [data, setData] = useState<Report | null>(null);
  const [error, setError] = useState<unknown>("");
  const s = data?.summary;

  const ledgerHref = (r: Row) => {
    const p = new URLSearchParams({ item: String(r.item), to: asOn, branch: String(r.branch) });
    if (r.batch_id) p.set("batch", String(r.batch_id));
    return `#/companies/${companyId}/stock-ledger?${p}`;
  };
  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "item",
        label: "Item",
        fixed: true,
        search: "item_text",
        cell: (r) => (
          <>
            <Link href={`#/items?view=${r.item}`} title="Open this item">
              {r.item_number}
            </Link>
            <div>{r.item_name}</div>
            <div className="small">{[r.item_group, r.brand].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => `${r.item_number} ${r.item_name}`,
      },
      { key: "batch", label: "Batch", standard: true, search: "batch_text", cell: (r) => <BatchLink id={r.batch_id} number={r.batch} />, text: (r) => r.batch },
      {
        key: "store",
        label: "Store",
        standard: true,
        search: "store_text",
        cell: (r) => (
          <>
            {r.store}
            {r.bin && <div className="small">Bin {r.bin}</div>}
          </>
        ),
        text: (r) => `${r.store}${r.bin ? ` (${r.bin})` : ""}`,
      },
      { key: "received", label: "Received", standard: true, nowrap: true, cell: (r) => dmy(r.received), text: (r) => dmy(r.received) },
      { key: "age", label: "Age (Days)", standard: true, num: true, cell: (r) => <b className={r.bucket === 4 ? "late" : undefined}>{r.age}</b>, text: (r) => String(r.age) },
      { key: "qty", label: "Qty", standard: true, num: true, cell: (r) => qty(r.qty), text: (r) => qty(r.qty) },
      { key: "unit", label: "Unit", standard: true, sort: false, cell: (r) => r.unit, text: (r) => r.unit },
      {
        key: "value",
        label: "Value ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <Link href={ledgerHref(r)} title="Open the Stock Ledger of this stock">
            {rupees(r.value)}
          </Link>
        ),
        text: (r) => rupees(r.value),
      },
      { key: "last_out", label: "Last Stock Out", standard: true, nowrap: true, cell: (r) => (r.last_out ? dmy(r.last_out) : "—"), text: (r) => (r.last_out ? dmy(r.last_out) : "") },
      { key: "best_before", label: "Best Before", standard: true, nowrap: true, cell: (r) => dmy(r.best_before), text: (r) => dmy(r.best_before) },
      {
        key: "status",
        label: "Status",
        standard: true,
        sort: false,
        cell: (r) => (r.status ? <span className={`pill ${PILL[r.status] ?? ""}`}>{r.status_label}</span> : ""),
        text: (r) => r.status_label,
      },
    ],
    [companyId, asOn],
  );
  const columns = useColumns<Row>("stock-ageing", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("StockAgeing", shown, setPage);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (asOn) q.set("as_on", asOn);
    if (branch) q.set("branch", branch);
    if (group) q.set("group", group);
    if (brand) q.set("brand", brand);
    q.set("slow", slow);
    if (bucket) q.set("bucket", bucket);
    if (store) q.set("store", store);
    if (status) q.set("status", status);
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [asOn, branch, group, brand, slow, bucket, store, status, columns.sort, searches]);
  const url = `v1/companies/${companyId}/stock-ageing/`;
  useEffect(() => {
    setError("");
    api<Report>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page]);

  const title = "Stock Ageing";
  const names = (list: Pick[] | undefined, id: string) => list?.find((x) => String(x.id) === id)?.name;
  const scope = [data?.company_name, `As on ${dmy(asOn)}`, names(data?.branches, branch), names(data?.groups, group), names(data?.brands, brand)].filter(Boolean).join(" · ");
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Report>(`${url}?${filters}&all=1`);
    const t = d.summary;
    return [
      {
        title: "By Store",
        columns: ["Store", ...BUCKETS.map((b) => `${b} ₹`), "Total ₹", "Avg Age (Days)", "180+ Share %"],
        rows: [
          ...t.by_store.map((r) => [r.name, ...r.buckets.map(rupees), rupees(r.total), String(r.avg_age), r.old_share]),
          ["Total", ...t.totals.buckets.map(rupees), rupees(t.totals.total), String(t.totals.avg_age), t.totals.old_share],
        ],
        text: [0],
        right: [false, true, true, true, true, true, true, true, true],
      },
      { title: "Oldest Stock", columns: shown.map((c) => c.label), rows: d.results.map((r) => shown.map((c) => c.text(r))), text: [0], right: shown.map((c) => !!c.num) },
    ];
  }, [url, filters, shown]);
  const pdfUrl = (download = false) => `${API_ROOT}/${url}pdf/?${filters}${download ? "&download=1" : ""}`;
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
    };
  const narrow = (b: string, st: string) => {
    setBucket(b);
    setStore(st);
    setPage(1);
  };
  const narrowed = [bucket !== "" ? `${BUCKETS[Number(bucket)]} days` : "", store ? (s?.by_store.find((x) => String(x.id) === store)?.name ?? "one store") : ""].filter(Boolean).join(" · ");
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: how old the stock is on ${dmy(asOn)}, valued at FIFO cost, by store, with the oldest stock to clear first.`}
        actions={<ActionsMenu items={menu} />}
      />
      {columns.panel}
      <Section title="Show">
        <div className="row report-filters narrow">
          <label>
            As On
            <input type="date" value={asOn} max="9999-12-31" onChange={(e) => change(setAsOn)(e.target.value)} />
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
            Slow Moving After
            <Combobox ariaLabel="Slow Moving After" options={SLOW} value={slow} onChange={(v) => change(setSlow)(v || "90")} />
          </label>
        </div>
      </Section>
      <ErrorNote error={error} />
      {s && (
        <div className="stats ageing-stats">
          <div className="stat">
            <span className="stat-label">FIFO Stock Value ₹</span>
            <span className="stat-value">{rupees(s.total)}</span>
            <span className="stat-note">
              {s.items.toLocaleString("en-IN")} items · {s.batches.toLocaleString("en-IN")} batches in {s.stores} {s.stores === 1 ? "store" : "stores"}
            </span>
          </div>
          <div className={`stat ${Number(s.old_value) ? "bad" : ""}`}>
            <span className="stat-label">Value Older Than 180 Days ₹</span>
            <span className={`stat-value ${Number(s.old_value) ? "bad" : ""}`}>{rupees(s.old_value)}</span>
            <span className="stat-note">
              {s.old_share}% of stock · {s.old_lines.toLocaleString("en-IN")} lines
            </span>
          </div>
          <div className="stat">
            <span className="stat-label">Weighted Average Age</span>
            <span className="stat-value">{s.avg_age} days</span>
            <span className="stat-note">oldest {s.oldest} days</span>
          </div>
          <div className={`stat ${s.slow_items ? "warn" : ""}`}>
            <span className="stat-label">Slow Moving Items</span>
            <span className="stat-value">{s.slow_items.toLocaleString("en-IN")}</span>
            <span className="stat-note">
              ₹{rupees(s.slow_value)} · no stock out in {s.slow_days} days
            </span>
          </div>
        </div>
      )}
      {s && (
        <div className="ageing-boxes">
          <Section title="Value by Age">
            <AgeBars buckets={s.buckets} picked={bucket} onPick={(b) => narrow(b, store)} />
          </Section>
          <Section title="By Store">
            <div className="report-scroll">
              <table className="report ageing-stores">
                <thead>
                  <tr>
                    <th>Store</th>
                    {BUCKETS.map((b) => (
                      <th key={b} className="num">
                        {b}
                      </th>
                    ))}
                    <th className="num">Total ₹</th>
                    <th className="num">Avg Age</th>
                    <th className="num">180+ Share</th>
                    <th className="no-print">Spread</th>
                  </tr>
                </thead>
                <tbody>
                  {s.by_store.length === 0 && (
                    <tr>
                      <td colSpan={10} className="small">
                        No stock on this day.
                      </td>
                    </tr>
                  )}
                  {s.by_store.map((r) => (
                    <tr key={r.id}>
                      <td className="nowrap">
                        <a
                          href="#"
                          title="List this store's stock"
                          onClick={(e) => {
                            e.preventDefault();
                            narrow("", store === String(r.id) ? "" : String(r.id));
                          }}
                        >
                          <b>{r.name}</b>
                        </a>
                      </td>
                      {r.buckets.map((v, i) => (
                        <td key={i} className="num">
                          {Number(v) ? (
                            <a
                              href="#"
                              title={`List this store's ${BUCKETS[i]} days stock`}
                              onClick={(e) => {
                                e.preventDefault();
                                narrow(String(i), String(r.id));
                              }}
                            >
                              {whole(v)}
                            </a>
                          ) : (
                            "0"
                          )}
                        </td>
                      ))}
                      <td className="num">
                        <b>{whole(r.total)}</b>
                      </td>
                      <td className="num">{r.avg_age}</td>
                      <td className={`num${Number(r.old_share) > 12 ? " late" : ""}`}>{r.old_share}%</td>
                      <td className="no-print">
                        <Spread values={r.buckets} />
                      </td>
                    </tr>
                  ))}
                  {s.by_store.length > 1 && (
                    <tr className="report-total">
                      <td>Total</td>
                      {s.totals.buckets.map((v, i) => (
                        <td key={i} className="num">
                          {whole(v)}
                        </td>
                      ))}
                      <td className="num">{whole(s.totals.total)}</td>
                      <td className="num">{s.totals.avg_age}</td>
                      <td className="num">{s.totals.old_share}%</td>
                      <td className="no-print">
                        <Spread values={s.totals.buckets} />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <p className="small ageing-legend">
              {BUCKETS.map((b, i) => (
                <span key={b}>
                  <i style={{ background: COLOURS[i] }} />
                  {b} days
                </span>
              ))}
            </p>
          </Section>
        </div>
      )}
      <Section title="Oldest Stock">
        <div className="row report-filters narrow no-print">
          <label>
            Status
            <Combobox ariaLabel="Status" options={STATUSES} value={status} empty="All" onChange={change(setStatus)} />
          </label>
          {narrowed && (
            <p className="small ageing-narrowed">
              Showing {narrowed} only.{" "}
              <button type="button" className="link" onClick={() => narrow("", "")}>
                Show All
              </button>
            </p>
          )}
        </div>
        <div className="report-scroll">
          <table className="report pick ageing-oldest" data-title="Oldest Stock">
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
              {data && data.results.length === 0 && (
                <tr>
                  <td colSpan={shown.length} className="small">
                    {Object.values(searches).some(Boolean) || narrowed || status ? "Nothing matches." : "No stock on this day."}
                  </td>
                </tr>
              )}
              {data?.results.map((r) => (
                <tr key={r.key}>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Pager data={data} noun="lines" onPage={setPage} />
      </Section>
      <p className="small no-print">
        Age counts from the day the stock first came in to the company: a batch from its first Goods Receipt, Production Entry or Opening Stock; a Stock Transfer to another store keeps that day. Stock with no
        batch is the newest of what came in (oldest goes out first). Values are the FIFO cost of what is left, so the total matches Stock Summary. "Slow Moving" items have stock older than "Slow Moving
        After" and nothing out of the store(s) shown in those days ("No Stock Out" when nothing has ever gone out). A click on a bar, a store or a store's figure lists that stock below.
      </p>
    </section>
  );
}
