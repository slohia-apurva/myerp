import type { PrintSheet } from "./Exchange";
import { openTab } from "./Master";
import { dmy, rupees } from "./Reports";

/** Purchase MIS over 2 to 5 years (Sidharth, 2026-12-07, preview mockups/purchase-mis/5): each year
 * the same days as the period picked. */

type YearRow = {
  label: string;
  start: string;
  end: string;
  has: boolean;
  net: string | null;
  growth: string | null;
  notes: string | null;
  notes_pct: string | null;
  gst: string | null;
  bills: number | null;
  suppliers: number | null;
  items: number | null;
  avg_bill: string | null;
};
export type Years = {
  count: number;
  start: string;
  end: string;
  companies: string[];
  labels: string[];
  years: YearRow[];
  first: number | null;
  growth: Record<"net" | "gst" | "bills" | "suppliers" | "items" | "avg_bill", string | null>;
  months: { short: string; label: string; values: (string | null)[]; change: string | null }[];
  top_suppliers: { name: string; values: (string | null)[]; growth: string | null; since_first: boolean }[];
};

/** The words of one side (purchase or sales), so both MIS pages share the years view. */
export type Words = {
  money: string; // "Purchases"
  net: string; // "Net Purchases ₹"
  docs: string; // "Bills"
  noDocs: string; // "No bills"
  parties: string; // "Suppliers"
  party: string; // "Supplier"
  items: string; // "Items Bought"
  notes: string; // "Debit Notes"
  gst: string; // "GST Input"
  avg: string; // "Avg Bill"
  ofMoney: string; // "of purchases"
  register: [string, string];
  partySummary: [string, string];
  callout: string;
  upIsGood: boolean;
};
export const PURCHASE_WORDS: Words = {
  money: "Purchases",
  net: "Net Purchases ₹",
  docs: "Bills",
  noDocs: "No bills",
  parties: "Suppliers",
  party: "Supplier",
  items: "Items Bought",
  notes: "Debit Notes",
  gst: "GST Input",
  avg: "Avg Bill",
  ofMoney: "of purchases",
  register: ["purchase-register", "Purchase Register"],
  partySummary: ["supplier-purchase-summary", "Supplier-wise Purchase Summary"],
  callout: 'Payables, open orders, overdue and supplier grades are as on today, so they stay on the normal MIS ("Compare With" "Same period last year").',
  upIsGood: false,
};
export const SALES_WORDS: Words = {
  money: "Sales",
  net: "Net Sales ₹",
  docs: "Invoices",
  noDocs: "No invoices",
  parties: "Customers",
  party: "Customer",
  items: "Items Sold",
  notes: "Credit Notes",
  gst: "Output GST",
  avg: "Avg Invoice",
  ofMoney: "of sales",
  register: ["sales-register", "Sales Register"],
  partySummary: ["customer-sales-summary", "Customer-wise Sales Summary"],
  callout: 'Gross margin, receivables, orders and salesmen are as on today or need cost, so they stay on the normal MIS ("Compare With" "Same period last year").',
  upIsGood: true,
};

const GREEN = "#2e9e62";
const OLD = ["#c9d3dc", "#a8b8c7", "#7f97ad", "#4f6f8f"];
const lakh = (v: string | number) => (Number(v) / 100000).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const crore = (v: string | number) => (Number(v) / 10000000).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const colour = (k: number, n: number) => (k === n - 1 ? GREEN : OLD[OLD.length - (n - 1) + k] ?? OLD[0]);
const niceTop = (peak: number) => {
  const step = Math.pow(10, Math.floor(Math.log10(Math.max(peak, 1))));
  return Math.ceil(peak / step / 2) * step * 2 || 1;
};

function Change({ value, upIsGood = false }: { value: string | null; upIsGood?: boolean }) {
  if (!value) return null;
  const up = !value.startsWith("-");
  return <span className={up === upIsGood ? "rate-down" : "rate-up"}>{up ? `▲ ${value}%` : `▼ ${value.slice(1)}%`}</span>;
}

function Spark({ values }: { values: (number | null)[] }) {
  const peak = Math.max(1, ...values.map((v) => v ?? 0));
  return (
    <span className="mis-spark" aria-hidden="true">
      {values.map((v, k) => (
        <i key={k} className={k === values.length - 1 ? "now" : undefined} style={{ height: `${Math.max(((v ?? 0) / peak) * 26, v ? 2 : 0)}px` }} />
      ))}
    </span>
  );
}

function YearLines({ y, w }: { y: Years; w: Words }) {
  const W = 900;
  const H = 230;
  const pad = 24;
  const months = y.months;
  const n = y.years.length;
  const series = y.years.map((_, k) => months.map((m) => (m.values[k] === null ? null : Number(m.values[k]))));
  const peak = Math.max(1, ...series.flat().map((v) => v ?? 0));
  const top = niceTop(peak);
  // Room for the widest axis figure, however large.
  const left = Math.max(46, `${lakh(top)} L`.length * 6.5 + 10);
  const slot = (W - left - 20) / Math.max(months.length - 1, 1);
  const x = (i: number) => (months.length === 1 ? left + (W - left) / 2 : left + 10 + slot * i);
  const yy = (v: number) => pad + H - (v / top) * H;
  return (
    <div className="outflow-chart">
      <div className="chart-legend">
        {y.labels.map((l, k) => (
          <span key={l}>
            <i style={{ background: colour(k, n) }} />
            {l}
          </span>
        ))}
      </div>
      <svg viewBox={`0 0 ${W} ${H + pad + 30}`} role="img" aria-label={`${w.money} by month, year by year`}>
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <g key={f}>
            <line x1={left} x2={W - 6} y1={yy(f * top)} y2={yy(f * top)} stroke="#e7ebef" />
            <text x={left - 8} y={yy(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
              {lakh(f * top)} L
            </text>
          </g>
        ))}
        {series.map((vals, k) => (
          <polyline
            key={k}
            points={vals
              .map((v, i) => (v === null ? null : `${x(i)},${yy(v)}`))
              .filter(Boolean)
              .join(" ")}
            fill="none"
            stroke={colour(k, n)}
            strokeWidth={k === n - 1 ? 3 : 2}
          />
        ))}
        {series[n - 1].map((v, i) =>
          v === null ? null : (
            <g key={i}>
              <circle cx={x(i)} cy={yy(v)} r="4" fill={GREEN} />
              <text x={x(i)} y={yy(v) - 9} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
                {v ? lakh(v) : ""}
              </text>
            </g>
          ),
        )}
        {months.map((m, i) => (
          <text key={m.short + i} x={x(i)} y={pad + H + 18} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
            {m.short}
          </text>
        ))}
      </svg>
      <p className="small">₹ in lakh. Each line is one year, the same months.</p>
    </div>
  );
}

function YearBars({ y, companyId, w }: { y: Years; companyId: number; w: Words }) {
  const W = 460;
  const H = 190;
  const pad = 22;
  const vals = y.years.map((r) => Number(r.net ?? 0));
  const top = niceTop(Math.max(1, ...vals));
  // Room for the widest axis figure, however large.
  const left = Math.max(46, `${crore(top)} Cr`.length * 6.5 + 10);
  const slot = (W - left - 6) / Math.max(vals.length, 1);
  const bw = Math.min(64, slot * 0.6);
  const yy = (v: number) => pad + H - (v / top) * H;
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 44}`} role="img" aria-label={`${w.money} year by year`}>
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={left} x2={W - 4} y1={yy(f * top)} y2={yy(f * top)} stroke="#e7ebef" />
          <text x={left - 6} y={yy(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
            {crore(f * top)} Cr
          </text>
        </g>
      ))}
      {y.years.map((r, i) => {
        const x = left + slot * i + (slot - bw) / 2;
        const v = vals[i];
        const href = `#/companies/${companyId}/${w.register[0]}`;
        return (
          <g key={r.label} style={{ cursor: r.has ? "pointer" : undefined }} onClick={() => r.has && openTab(href)}>
            {r.has && <rect x={x} y={yy(v)} width={bw} height={Math.max(yy(0) - yy(v), 1)} fill={i === vals.length - 1 ? GREEN : "#7fb99a"} />}
            <text x={x + bw / 2} y={r.has ? yy(v) - 6 : yy(0) - 6} fontSize="11.5" textAnchor="middle" fill="#3e4c59" fontWeight="600">
              {r.has ? crore(v) : "no books"}
            </text>
            <text x={x + bw / 2} y={pad + H + 16} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
              {r.label}
            </text>
            {r.growth && (
              <text x={x + bw / 2} y={pad + H + 32} fontSize="10.5" textAnchor="middle" fill={r.growth.startsWith("-") === w.upIsGood ? "#b42318" : "#1e7a4c"}>
                {r.growth.startsWith("-") ? `▼ ${r.growth.slice(1)}%` : `▲ ${r.growth}%`}
              </text>
            )}
          </g>
        );
      })}
    </svg>
  );
}

/** The boxes of the years view. */
export function YearsView({ y, companyId, box, w = PURCHASE_WORDS }: { y: Years; companyId: number; box: (title: string, body: React.ReactNode, report?: string, link?: string) => React.ReactNode; w?: Words }) {
  const last = y.years[y.years.length - 1];
  const firstRow = y.first !== null ? y.years[y.first] : null;
  const n = y.years.length;
  const was = (v: string | number | null | undefined, fmt: (v: string | number) => string) => (firstRow && y.first !== n - 1 && v !== null && v !== undefined ? `${fmt(v)} in ${firstRow.label}` : "");
  const a = (g: string | null) => (g ? `${g}% a year` : "");
  const join = (...parts: string[]) => parts.filter(Boolean).join(" · ");
  const spark = (k: keyof YearRow) => <Spark values={y.years.map((r) => (r[k] === null ? null : Number(r[k])))} />;
  const num = (v: number | null) => (v === null ? "" : v.toLocaleString("en-IN"));
  return (
    <>
      {y.first === null && <p className="small">{w.noDocs} in these dates in any of the years.</p>}
      <div className="stats">
        <div className="stat">
          <span className="stat-label">{w.net}</span>
          <span className="stat-value">{last.net ? rupees(last.net) : "-"}</span>
          <span className="stat-note">
            <Change upIsGood={w.upIsGood} value={last.growth} /> {join(last.growth ? "on last year" : "", y.growth.net ? `${y.growth.net}% a year over ${n} years` : "")}
          </span>
          {spark("net")}
        </div>
        <div className="stat">
          <span className="stat-label">{w.docs}</span>
          <span className="stat-value">{num(last.bills) || "-"}</span>
          <span className="stat-note">{join(was(firstRow?.bills ?? null, (v) => Number(v).toLocaleString("en-IN")), a(y.growth.bills))}</span>
          {spark("bills")}
        </div>
        <div className="stat">
          <span className="stat-label">{w.parties}</span>
          <span className="stat-value">{num(last.suppliers) || "-"}</span>
          <span className="stat-note">{join(was(firstRow?.suppliers ?? null, String), a(y.growth.suppliers))}</span>
          {spark("suppliers")}
        </div>
        <div className="stat">
          <span className="stat-label">{w.items}</span>
          <span className="stat-value">{num(last.items) || "-"}</span>
          <span className="stat-note">{join(was(firstRow?.items ?? null, String), a(y.growth.items))}</span>
          {spark("items")}
        </div>
        <div className="stat">
          <span className="stat-label">{w.gst} ₹</span>
          <span className="stat-value">{last.gst ? rupees(last.gst) : "-"}</span>
          <span className="stat-note">{join(was(firstRow?.gst ?? null, (v) => `₹${lakh(v)} L`), a(y.growth.gst))}</span>
          {spark("gst")}
        </div>
        <div className="stat warn">
          <span className="stat-label">{w.notes} ₹</span>
          <span className="stat-value warn">{last.notes ? rupees(last.notes) : "-"}</span>
          <span className="stat-note">{join(last.notes_pct ? `${last.notes_pct}% ${w.ofMoney}` : "", firstRow && y.first !== n - 1 && firstRow.notes_pct ? `${firstRow.notes_pct}% in ${firstRow.label}` : "")}</span>
          {spark("notes")}
        </div>
      </div>
      <p className="small mis-callout">{w.callout}</p>
      <div className="mis-grid wide">
        {box(`${w.money} by Month ₹ (lakh), ${n} Years`, <YearLines y={y} w={w} />, w.register[0], w.register[1])}
        {box(`Year by Year ₹ (crore, ${dmy(y.start).slice(0, 5)} to ${dmy(y.end).slice(0, 5)})`, <YearBars y={y} companyId={companyId} w={w} />)}
      </div>
      <div className="mis-grid two">
        {box(
          "Year by Year ₹ (lakh)",
          <table className="report">
            <thead>
              <tr>
                <th>Year</th>
                <th className="num">{w.money}</th>
                <th className="num">Growth</th>
                <th className="num">{w.notes}</th>
                <th className="num">{w.gst}</th>
                <th className="num">{w.docs}</th>
                <th className="num">{w.parties}</th>
                <th className="num">Items</th>
                <th className="num">{w.avg} ₹</th>
              </tr>
            </thead>
            <tbody>
              {y.years.map((r, k) => (
                <tr key={r.label} className={k === n - 1 ? "mis-current" : undefined}>
                  <td className="nowrap">{r.label}</td>
                  <td className="num">{r.net === null ? <span className="small">no books</span> : lakh(r.net)}</td>
                  <td className="num nowrap">
                    <Change upIsGood={w.upIsGood} value={r.growth} />
                  </td>
                  <td className="num">{r.notes === null ? "" : lakh(r.notes)}</td>
                  <td className="num">{r.gst === null ? "" : lakh(r.gst)}</td>
                  <td className="num">{num(r.bills)}</td>
                  <td className="num">{num(r.suppliers)}</td>
                  <td className="num">{num(r.items)}</td>
                  <td className="num">{r.avg_bill === null ? "" : rupees(r.avg_bill).replace(/\.\d+$/, "")}</td>
                </tr>
              ))}
              <tr className="report-total">
                <td>Growth a year</td>
                <td />
                <td className="num nowrap">
                  <Change upIsGood={w.upIsGood} value={y.growth.net} />
                </td>
                <td />
                <td className="num">{y.growth.gst ? `${y.growth.gst}%` : ""}</td>
                <td className="num">{y.growth.bills ? `${y.growth.bills}%` : ""}</td>
                <td className="num">{y.growth.suppliers ? `${y.growth.suppliers}%` : ""}</td>
                <td className="num">{y.growth.items ? `${y.growth.items}%` : ""}</td>
                <td className="num">{y.growth.avg_bill ? `${y.growth.avg_bill}%` : ""}</td>
              </tr>
            </tbody>
          </table>,
        )}
        {box(
          `Top ${w.parties} over ${n} Years ₹ (lakh)`,
          y.top_suppliers.length === 0 ? (
            <p className="small">{w.noDocs} in these dates this year.</p>
          ) : (
            <>
              <table className="report">
                <thead>
                  <tr>
                    <th>{w.party}</th>
                    {y.labels.map((l, k) => (
                      <th key={l} className={`num ${k === n - 1 ? "mis-current" : ""}`}>
                        {l}
                      </th>
                    ))}
                    <th className="num">A Year</th>
                  </tr>
                </thead>
                <tbody>
                  {y.top_suppliers.map((r) => (
                    <tr key={r.name}>
                      <td>{r.name}</td>
                      {r.values.map((v, k) => (
                        <td key={k} className={`num ${k === n - 1 ? "mis-current" : ""}`}>
                          {v === null ? "" : lakh(v)}
                        </td>
                      ))}
                      <td className="num nowrap">
                        <Change upIsGood={w.upIsGood} value={r.growth} />
                        {r.since_first && r.growth ? " *" : ""}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="small">* since its first year in these columns.</p>
            </>
          ),
          w.partySummary[0],
          w.partySummary[1],
        )}
      </div>
      <div className="mis-grid">
        {box(
          "Month by Month ₹ (lakh)",
          <table className="report">
            <thead>
              <tr>
                <th>Month</th>
                {y.labels.map((l, k) => (
                  <th key={l} className={`num ${k === n - 1 ? "mis-current" : ""}`}>
                    {l}
                  </th>
                ))}
                <th className="num">vs Last Year</th>
              </tr>
            </thead>
            <tbody>
              {y.months.map((m, i) => (
                <tr key={m.label + i}>
                  <td className="nowrap">{m.label}</td>
                  {m.values.map((v, k) => (
                    <td key={k} className={`num ${k === n - 1 ? "mis-current" : ""}`}>
                      {v === null ? "" : lakh(v)}
                    </td>
                  ))}
                  <td className="num nowrap">
                    <Change upIsGood={w.upIsGood} value={m.change} />
                  </td>
                </tr>
              ))}
              <tr className="report-total">
                <td>Total</td>
                {y.years.map((r) => (
                  <td key={r.label} className="num">
                    {r.net === null ? "" : lakh(r.net)}
                  </td>
                ))}
                <td className="num nowrap">
                  <Change upIsGood={w.upIsGood} value={last.growth} />
                </td>
              </tr>
            </tbody>
          </table>,
        )}
      </div>
    </>
  );
}

/** The years view's Excel: each box on its own sheet. */
export function yearSheets(y: Years, w: Words = PURCHASE_WORDS): PrintSheet["sheets"] {
  const right = (n: number) => [false, ...Array(n).fill(true)];
  const r = (v: string | null) => (v === null ? "" : rupees(v));
  return [
    {
      title: "Year by Year",
      columns: ["Year", `${w.money} ₹`, "Growth %", `${w.notes} ₹`, `${w.gst} ₹`, w.docs, w.parties, "Items", `${w.avg} ₹`],
      rows: [
        ...y.years.map((x) => [x.label, r(x.net), x.growth ?? "", r(x.notes), r(x.gst), x.bills === null ? "" : String(x.bills), x.suppliers === null ? "" : String(x.suppliers), x.items === null ? "" : String(x.items), r(x.avg_bill)]),
        ["Growth a year %", "", y.growth.net ?? "", "", y.growth.gst ?? "", y.growth.bills ?? "", y.growth.suppliers ?? "", y.growth.items ?? "", y.growth.avg_bill ?? ""],
      ],
      text: [0],
      right: right(8),
    },
    {
      title: "Month by Month",
      columns: ["Month", ...y.labels.map((l) => `${l} ₹`), "vs Last Year %"],
      rows: [...y.months.map((m) => [m.label, ...m.values.map(r), m.change ?? ""]), ["Total", ...y.years.map((x) => r(x.net)), y.years[y.years.length - 1].growth ?? ""]],
      text: [0],
      right: right(y.labels.length + 1),
    },
    {
      title: `Top ${w.parties}`,
      columns: [w.party, ...y.labels.map((l) => `${l} ₹`), "A Year %"],
      rows: y.top_suppliers.map((s) => [s.name, ...s.values.map(r), s.growth ?? ""]),
      text: [0],
      right: right(y.labels.length + 1),
    },
  ];
}
