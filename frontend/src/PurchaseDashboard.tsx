import { useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { dmy, rupees } from "./Reports";

/** The purchase home page (Sidharth, 2026-12-06, preview mockups/purchase-mis/2): the first page
 * after sign-in for anyone whose role works in purchase; an Owner sees it as the "Purchase" tab
 * beside "Overview". No "New Goods Receipt" here: goods receipt belongs to the stock keeper. */

type Todo = { key: string; count: number; text: string; link: string; button: string };
type Goods = { order_id: number; number: string; supplier: string; item: string; pending: string; unit: string; expected: string | null; late: number; days: number | null; status: "risk" | "late" | "today" | "" };
type Home = {
  today: string;
  mine: boolean;
  linked: boolean;
  company_name: string;
  branches: { id: number; name: string }[];
  figures: {
    today_lines: number;
    today_value: string;
    late_lines: number;
    late_orders: number;
    run_out: number;
    receipts: number;
    unbilled: string;
    recover: string;
    recover_lines: number;
    pay_week: string;
    pay_overdue: string;
    pay_msme: number;
    bought: string;
    bought_last: string;
    last_month: string;
  };
  todo: Todo[];
  goods: Goods[];
  goods_more: number;
  payments: { total: string; overdue: string; msme: number; count: number; rows: { name: string; msme: boolean; note: string; amount: string }[] };
  price_watch: { name: string; change: string; note: string }[];
  months: { short: string; value: string; part: boolean }[];
  notices: { id: number; at: string; title: string; link: string }[];
  suppliers: { id: number; name: string; value: string; on_time: string | null; grade: string }[];
};

export const lakh = (v: string | number) => (Number(v) / 100000).toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
export const plural = (n: number, one: string, many: string) => `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`;
export const whole = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });
const STATUS: Record<string, [string, string]> = { risk: ["solid-bad", "Runs out first"], late: ["warn", "Late"], today: ["info", "Today"] };
const GRADE: Record<string, string> = { A: "on", B: "warn", C: "solid-bad" };
const RED_TODO = new Set(["reorder", "remind", "gstr2b"]);

export function greeting(): string {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

export function Go({ href, children, className }: { href: string; children: React.ReactNode; className?: string }) {
  return (
    <a
      className={className}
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

export function Box({ title, link, href, children }: { title: string; link?: string; href?: string; children: React.ReactNode }) {
  return (
    <div className="panel-card mis-box">
      <div className="mis-head">
        <h4>{title}</h4>
        {link && href && <Go href={href}>{link} ›</Go>}
      </div>
      {children}
    </div>
  );
}

export function MonthBars({ months, label = "Purchases by month" }: { months: { short: string; value: string; part: boolean }[]; label?: string }) {
  const W = 420;
  const H = 150;
  const left = 40;
  const pad = 20;
  const peak = Math.max(1, ...months.map((m) => Number(m.value)));
  const step = Math.pow(10, Math.floor(Math.log10(peak)));
  const top = Math.ceil(peak / step / 2) * step * 2 || 1;
  const slot = (W - left) / Math.max(months.length, 1);
  const bw = Math.min(64, slot * 0.6);
  const y = (v: number) => pad + H - (v / top) * H;
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label={label}>
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={left} x2={W} y1={y(f * top)} y2={y(f * top)} stroke="#e7ebef" />
          <text x={left - 6} y={y(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
            {lakh(f * top)} L
          </text>
        </g>
      ))}
      {months.map((m, i) => {
        const x = left + slot * i + (slot - bw) / 2;
        const v = Number(m.value);
        return (
          <g key={m.short}>
            <rect x={x} y={y(v)} width={bw} height={Math.max(y(0) - y(v), v ? 1 : 0)} fill={m.part ? "#8fd0a9" : "#2e9e62"} />
            {v > 0 && (
              <text x={x + bw / 2} y={y(v) - 5} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
                {lakh(v)}
              </text>
            )}
            <text x={x + bw / 2} y={pad + H + 16} fontSize="12" textAnchor="middle" fill="#3e4c59">
              {m.short}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/** The purchase home page. `tabs` is the Purchase / Overview switch, when the person has both. */
export function PurchaseDashboard({ session, companyId, tabs }: { session: SignedIn; companyId: number; tabs?: React.ReactNode }) {
  const [mine, setMine] = useKept("PurchaseHome.mine", false);
  const [branch, setBranch] = useKept("PurchaseHome.branch", "");
  const [data, setData] = useState<Home | null>(null);
  const [error, setError] = useState<unknown>("");
  const canCreate = session.permissions.includes("purchase.create");
  useEffect(() => {
    setError("");
    const q = new URLSearchParams();
    if (mine) q.set("mine", "1");
    if (branch) q.set("branch", branch);
    api<Home>(`v1/companies/${companyId}/purchase-dashboard/?${q}`).then(setData, setError);
  }, [companyId, mine, branch]);
  const base = `#/companies/${companyId}`;
  const f = data?.figures;
  const day = data ? new Date(`${data.today}T00:00:00`).toLocaleDateString("en-GB", { weekday: "long" }) : "";
  const todo = (data?.todo ?? []).filter((t) => t.count > 0);
  return (
    <section className="page purchase-home">
      <PageHeader title={`${greeting()}, ${session.user.name}`} sub={["Purchase", data?.company_name, data ? `${day} ${dmy(data.today)}` : ""].filter(Boolean).join(" · ")} />
      <div className="home-bar">
        {tabs}
        <span style={{ flex: 1 }} />
        <label className="report-tick">
          <input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />
          My Orders Only (I am the purchaser)
        </label>
        <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={setBranch} />
      </div>
      <div className="buttons home-quick">
        {canCreate && <button onClick={() => openTab(`${base}/purchase-orders?form=new`)}>New Purchase Order</button>}
        {canCreate && (
          <button className="secondary" onClick={() => openTab(`${base}/purchase-invoices?form=new`)}>
            New Purchase Invoice
          </button>
        )}
        <button className="secondary" onClick={() => openTab(`${base}/stock-check`)}>
          Stock Check
        </button>
        <button className="secondary" onClick={() => openTab(`${base}/purchase-mis`)}>
          Purchase MIS
        </button>
      </div>
      <ErrorNote error={error} />
      {data && mine && !data.linked && <p className="small warn">You are not linked to a purchaser in Masters › Salesmen and Purchasers, so only the orders you made are counted.</p>}
      {!data && !error && <p className="small">Loading…</p>}
      {data && f && (
        <>
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Goods Due Today</span>
              <span className="stat-value">{f.today_lines}</span>
              <span className="stat-note">
                ₹{lakh(f.today_value)} L · {plural(f.late_lines, "line", "lines")} already late
              </span>
            </div>
            <div className={`stat ${f.late_orders ? "bad" : ""}`}>
              <span className="stat-label">Late Orders</span>
              <span className={`stat-value ${f.late_orders ? "bad" : ""}`}>{f.late_orders}</span>
              <span className="stat-note">{f.run_out ? `${plural(f.run_out, "item runs", "items run")} out first` : "no item runs out first"}</span>
            </div>
            <div className="stat warn">
              <span className="stat-label">Receipts to Bill</span>
              <span className="stat-value warn">{f.receipts}</span>
              <span className="stat-note">₹{lakh(f.unbilled)} L received, not billed</span>
            </div>
            <div className="stat warn">
              <span className="stat-label">To Recover ₹</span>
              <span className="stat-value warn">{whole(f.recover)}</span>
              <span className="stat-note">bill lines above order rate · {f.recover_lines}</span>
            </div>
            <div className={`stat ${Number(f.pay_overdue) ? "bad" : ""}`}>
              <span className="stat-label">To Pay This Week ₹</span>
              <span className={`stat-value ${Number(f.pay_overdue) ? "bad" : ""}`}>{whole(f.pay_week)}</span>
              <span className="stat-note">
                with ₹{lakh(f.pay_overdue)} L overdue{f.pay_msme ? ` · ${f.pay_msme} MSME` : ""}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Bought This Month ₹</span>
              <span className="stat-value">{whole(f.bought)}</span>
              <span className="stat-note">
                to date · {f.last_month} ₹{lakh(f.bought_last)} L
              </span>
            </div>
          </div>
          <div className="mis-grid two">
            <Box title="To Do">
              {todo.length === 0 ? (
                <p className="small">Nothing to do. All clear.</p>
              ) : (
                <table className="report home-todo">
                  <tbody>
                    {todo.map((t) => (
                      <tr key={t.key}>
                        <td className="todo-count">
                          <span className={RED_TODO.has(t.key) ? "bad" : t.key === "drafts" || t.key === "stock_check" ? "ok" : "warn"}>{t.count}</span>
                        </td>
                        <td>{t.text}</td>
                        <td className="num">
                          {t.link && (
                            <button type="button" className={t.key === "drafts" ? undefined : "secondary"} onClick={() => openTab(`${base}/${t.link}`)}>
                              {t.button}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title={`Goods Due: Late, Today and Next 7 Days`} link="Goods Due and Reorder" href={`${base}/goods-due-reorder`}>
              {data.goods.length === 0 ? (
                <p className="small">No goods due in the next 7 days.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Order</th>
                      <th>Supplier</th>
                      <th>Item</th>
                      <th className="num">Still to Come</th>
                      <th>Expected</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {data.goods.map((g, i) => (
                      <tr key={`${g.order_id}-${i}`}>
                        <td className="nowrap">
                          <Go href={`${base}/purchase-orders?view=${g.order_id}`}>{g.number}</Go>
                        </td>
                        <td>{g.supplier}</td>
                        <td>{g.item}</td>
                        <td className="num nowrap">
                          {Number(g.pending).toLocaleString("en-IN")} {g.unit}
                        </td>
                        <td className="nowrap">
                          {g.expected ? dmy(g.expected).slice(0, 5) : ""}
                          <div className="small">{g.late ? `${plural(g.late, "day", "days")} late` : g.days === 0 ? "today" : g.days !== null ? `in ${plural(g.days, "day", "days")}` : ""}</div>
                        </td>
                        <td>{STATUS[g.status] && <span className={`pill ${STATUS[g.status][0]}`}>{STATUS[g.status][1]}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.goods_more > 0 && <p className="small">and {plural(data.goods_more, "more line", "more lines")}.</p>}
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Payments Due This Week ₹" link="Payment Due and Cash Outflow" href={`${base}/payment-due-cash-outflow`}>
              {data.payments.rows.length === 0 ? (
                <p className="small">Nothing to pay this week.</p>
              ) : (
                <table className="report">
                  <tbody>
                    {data.payments.rows.map((p) => (
                      <tr key={p.name}>
                        <td>
                          {p.name} {p.msme && <span className="pill info msme-tag">MSME</span>}
                          <div className="small">{p.note}</div>
                        </td>
                        <td className="num">{rupees(p.amount)}</td>
                      </tr>
                    ))}
                    <tr className="report-total">
                      <td>All {plural(data.payments.count, "payment", "payments")} this week, with overdue</td>
                      <td className="num">{rupees(data.payments.total)}</td>
                    </tr>
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Price Watch" link="Purchase Price History" href={`${base}/purchase-price-history`}>
              {data.price_watch.length === 0 ? (
                <p className="small">No average rate moved more than 5% in the last 30 days.</p>
              ) : (
                <table className="report">
                  <tbody>
                    {data.price_watch.map((w) => (
                      <tr key={w.name}>
                        <td>
                          {w.name}
                          <div className="small">{w.note}, last 30 days</div>
                        </td>
                        <td className={`num nowrap ${w.change.startsWith("-") ? "rate-down" : "rate-up"}`}>{w.change.startsWith("-") ? `▼ ${w.change.slice(1)}%` : `▲ ${w.change}%`}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Purchases by Month ₹ (lakh)" link="Purchase MIS" href={`${base}/purchase-mis`}>
              <MonthBars months={data.months} />
            </Box>
          </div>
          <div className="mis-grid two">
            <Box title="Latest Notices">
              {data.notices.length === 0 ? (
                <p className="small">No notices.</p>
              ) : (
                <table className="report">
                  <tbody>
                    {data.notices.map((n) => (
                      <tr key={n.id}>
                        <td className="nowrap small">
                          {dmy(n.at.slice(0, 10))} {new Date(n.at).toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit" })}
                        </td>
                        <td>{n.link ? <Go href={n.link}>{n.title}</Go> : n.title}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="My Suppliers This Month" link="Supplier Performance" href={`${base}/supplier-performance`}>
              {data.suppliers.length === 0 ? (
                <p className="small">No bills this month yet.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Supplier</th>
                      <th className="num">Bought</th>
                      <th className="num">On Time</th>
                      <th>Grade</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.suppliers.map((s) => (
                      <tr key={s.id}>
                        <td>{s.name}</td>
                        <td className="num">{lakh(s.value)} L</td>
                        <td className="num">{s.on_time !== null ? `${s.on_time}%` : ""}</td>
                        <td>{s.grade && <span className={`pill ${GRADE[s.grade]}`}>{s.grade}</span>}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
          </div>
        </>
      )}
      <p className="small no-print">
        "Purchase" is the first page after sign-in for anyone whose role works in purchase (an Owner sees it as a tab beside "Overview"). Every count comes from the purchase reports, and each line's button or link opens the list or report that holds the work. "My Orders Only" keeps the orders whose Purchaser is linked to you (Masters › Salesmen and
        Purchasers) or that you made. Goods receipts are not made here: they belong to the stock keeper at the warehouse.
      </p>
    </section>
  );
}
