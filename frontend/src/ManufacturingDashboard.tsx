import { useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Box, Go, greeting, plural } from "./PurchaseDashboard";
import { Donut, GREY } from "./PurchaseMis";
import { dmy } from "./Reports";

/** The manufacturing home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/5): the
 * first page after sign-in for the production supervisor; others who may see production have it
 * as the "Manufacturing" tab. The person's own orders (Supervisor linked to them, made by them,
 * shared with them) and drafts nobody supervises yet; an Owner sees every order. "Made This
 * Month" and the output box wait for Material Issue and Production Entry. */

type Status = "late" | "waiting" | "in_process" | "not_started" | "draft";
type Todo = { key: string; count: number; text: string; link: string; button: string };
type Order = { id: number; number: string; item: string; qty: string; unit: string; for: string; due: string; days: number; status: Status };
type Done = { kind: "" | "po" | "mo" | "st"; id: number | null; number: string; status: string; draft: boolean; by: string | null };
type Short = { mo_id: number; mo: string; item: string; unit: string; need: string; free: string; done: Done };
type Home = {
  today: string;
  everyone: boolean;
  linked: boolean;
  company_name: string;
  branches: { id: number; name: string }[];
  figures: {
    drafts: number;
    drafts_from_sales: number;
    drafts_today: number;
    due_week: number;
    due_week_sales: number;
    late: number;
    waiting: number;
    ready: number;
    materials_short: number;
    in_process: number;
    not_started: number;
  };
  todo: Todo[];
  orders: Order[];
  orders_more: number;
  shorts: Short[];
  shorts_more: number;
  weeks: { key: string; label: string; count: number }[];
  statuses: { key: Status; count: number }[];
  notices: { id: number; at: string; title: string; link: string }[];
};

const STATUS: Record<Status, [string, string, string]> = {
  late: ["solid-bad", "Late", "#b42318"],
  waiting: ["warn", "Waiting for Inputs", "#c9a227"],
  in_process: ["info", "In Process", "#1e7a4c"],
  not_started: ["", "Not Started", "#a6dbbd"],
  draft: ["", "Draft", GREY],
};
const RED_TODO = new Set(["late", "no_bom"]);
const GREEN_TODO = new Set(["drafts"]);
const PAGE: Record<string, string> = { po: "purchase-orders", mo: "manufacturing-orders", st: "stock-transfers" };
const num = (v: string) => Number(v).toLocaleString("en-IN");

/** Open orders by Due Date: late, this week, next week, later. */
function WeekBars({ weeks }: { weeks: Home["weeks"] }) {
  const W = 420;
  const H = 140;
  const pad = 20;
  const peak = Math.max(1, ...weeks.map((w) => w.count));
  const top = Math.ceil(peak / 2) * 2 || 2;
  // Room for the widest axis figure, however large.
  const left = Math.max(30, String(top).length * 6.5 + 10);
  const slot = (W - left) / weeks.length;
  const bw = Math.min(56, slot * 0.6);
  const y = (v: number) => pad + H - (v / top) * H;
  const fill = (k: string) => (k === "late" ? "#b42318" : k === "later" ? "#8fd0a9" : "#2e9e62");
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Open orders by week">
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={left} x2={W} y1={y(f * top)} y2={y(f * top)} stroke="#e7ebef" />
          <text x={left - 6} y={y(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
            {Math.round(f * top)}
          </text>
        </g>
      ))}
      {weeks.map((w, i) => {
        const x = left + slot * i + (slot - bw) / 2;
        return (
          <g key={w.key}>
            <rect x={x} y={y(w.count)} width={bw} height={Math.max(y(0) - y(w.count), w.count ? 1 : 0)} fill={fill(w.key)} />
            {w.count > 0 && (
              <text x={x + bw / 2} y={y(w.count) - 5} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
                {w.count}
              </text>
            )}
            <text x={x + bw / 2} y={pad + H + 16} fontSize="12" textAnchor="middle" fill="#3e4c59">
              {w.label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function ManufacturingDashboard({ session, companyId, tabs }: { session: SignedIn; companyId: number; tabs?: React.ReactNode }) {
  const [branch, setBranch] = useKept("ManufacturingHome.branch", "");
  const [data, setData] = useState<Home | null>(null);
  const [error, setError] = useState<unknown>("");
  const may = (p: string) => session.permissions.includes(p);
  useEffect(() => {
    setError("");
    const q = new URLSearchParams();
    if (branch) q.set("branch", branch);
    api<Home>(`v1/companies/${companyId}/manufacturing-dashboard/?${q}`).then(setData, setError);
  }, [companyId, branch]);
  const base = `#/companies/${companyId}`;
  const f = data?.figures;
  const day = data ? new Date(`${data.today}T00:00:00`).toLocaleDateString("en-GB", { weekday: "long" }) : "";
  const todo = (data?.todo ?? []).filter((t) => t.count > 0);
  const href = (link: string) => (link.startsWith("#") ? link : `${base}/${link}`);
  return (
    <section className="page purchase-home">
      <PageHeader title={`${greeting()}, ${session.user.name}`} sub={["Manufacturing", data?.company_name, data ? `${day} ${dmy(data.today)}` : ""].filter(Boolean).join(" · ")} />
      <div className="home-bar">
        {tabs}
        <span style={{ flex: 1 }} />
        <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={setBranch} />
      </div>
      <div className="buttons home-quick">
        {may("production.create") && <button onClick={() => openTab(`${base}/manufacturing-orders?form=new`)}>New Manufacturing Order</button>}
        <button className="secondary" onClick={() => openTab(`${base}/manufacturing-orders`)}>
          Manufacturing Orders
        </button>
        {may("masters.view") && (
          <button className="secondary" onClick={() => openTab("#/boms")}>
            BOMs
          </button>
        )}
        {may("purchase.view") && (
          <button className="secondary" onClick={() => openTab(`${base}/stock-check`)}>
            Stock Check
          </button>
        )}
        {may("stock.view") && (
          <button className="secondary" onClick={() => openTab(`${base}/stock-summary`)}>
            Stock Summary
          </button>
        )}
      </div>
      <ErrorNote error={error} />
      {data && !data.linked && <p className="small warn">You are not linked to a person in Masters › People, so only the orders you made, that were shared with you or that nobody supervises yet are counted.</p>}
      {!data && !error && <p className="small">Loading…</p>}
      {data && f && (
        <>
          <div className="stats">
            <div className={`stat ${f.drafts ? "warn" : ""}`}>
              <span className="stat-label">Drafts to Check</span>
              <span className={`stat-value ${f.drafts ? "warn" : ""}`}>{f.drafts}</span>
              <span className="stat-note">
                {f.drafts_from_sales} made from sales orders · {f.drafts_today} today
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Due This Week</span>
              <span className="stat-value">{f.due_week}</span>
              <span className="stat-note">
                {plural(f.due_week, "order", "orders")} · {f.due_week_sales} for sales orders
              </span>
            </div>
            <div className={`stat ${f.late ? "bad" : ""}`}>
              <span className="stat-label">Late Orders</span>
              <span className={`stat-value ${f.late ? "bad" : ""}`}>{f.late}</span>
              <span className="stat-note">past Due Date, not completed</span>
            </div>
            <div className={`stat ${f.waiting ? "warn" : ""}`}>
              <span className="stat-label">Waiting for Inputs</span>
              <span className={`stat-value ${f.waiting ? "warn" : ""}`}>{f.waiting}</span>
              <span className="stat-note">
                {plural(f.waiting, "order", "orders")} · {plural(f.materials_short, "material", "materials")} short · {f.ready} ready for production
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">In Process</span>
              <span className="stat-value">{f.in_process}</span>
              <span className="stat-note">started · {f.not_started} not started yet</span>
            </div>
            <div className="stat" style={{ opacity: 0.55, borderColor: "#c8cfd6" }}>
              <span className="stat-label">Made This Month</span>
              <span className="stat-value">–</span>
              <span className="stat-note">after Production Entry</span>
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
                          <span className={RED_TODO.has(t.key) ? "bad" : GREEN_TODO.has(t.key) ? "ok" : "warn"}>{t.count}</span>
                        </td>
                        <td>{t.text}</td>
                        <td className="num">
                          <button type="button" className={GREEN_TODO.has(t.key) ? undefined : "secondary"} onClick={() => openTab(href(t.link))}>
                            {t.button}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Orders Due: Late, Today and Next 7 Days" link="Manufacturing Orders" href={`${base}/manufacturing-orders`}>
              {data.orders.length === 0 ? (
                <p className="small">No orders due in the next 7 days.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Order · Item · For</th>
                      <th className="num">Qty</th>
                      <th>Due</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.orders.map((o) => (
                      <tr key={o.id}>
                        <td>
                          <Go className="nowrap" href={`${base}/manufacturing-orders?view=${o.id}`}>{o.number}</Go>
                          <div>{o.item}</div>
                          {o.for && <div className="small">{o.for}</div>}
                        </td>
                        <td className="num nowrap">
                          {num(o.qty)} {o.unit}
                        </td>
                        <td className="nowrap">
                          {dmy(o.due).slice(0, 5)}
                          <div className="small">{o.days < 0 ? `${plural(-o.days, "day", "days")} late` : o.days === 0 ? "today" : `in ${plural(o.days, "day", "days")}`}</div>
                        </td>
                        <td>
                          <span className={`pill ${STATUS[o.status][0]}`}>{STATUS[o.status][1]}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.orders_more > 0 && <p className="small">and {plural(data.orders_more, "more order", "more orders")}.</p>}
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Materials Short" link="Stock Check" href={`${base}/stock-check`}>
              {data.shorts.length === 0 ? (
                <p className="small">Every open order's materials are picked.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Material</th>
                      <th className="num">Needed</th>
                      <th className="num">Picked</th>
                      <th>What Was Done</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.shorts.map((s, i) => (
                      <tr key={`${s.mo_id}-${i}`}>
                        <td>
                          {s.item}
                          <div className="small">
                            for <Go href={`${base}/manufacturing-orders?view=${s.mo_id}`}>{s.mo}</Go>
                          </div>
                        </td>
                        <td className="num nowrap">
                          {num(s.need)} {s.unit}
                        </td>
                        <td className="num" style={{ color: "var(--red)" }}>
                          {num(s.free)}
                        </td>
                        <td>
                          {s.done.id ? (
                            <>
                              <Go href={`${base}/${PAGE[s.done.kind]}?view=${s.done.id}`}>{s.done.number}</Go>{" "}
                              {s.done.status && <span className={`pill ${s.done.draft ? "warn" : "on"}`}>{s.done.status}</span>}
                              {s.done.by && <div className="small">due {dmy(s.done.by).slice(0, 5)}</div>}
                            </>
                          ) : (
                            <span className="small">{s.done.status}</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.shorts_more > 0 && <p className="small">and {plural(data.shorts_more, "more material", "more materials")}.</p>}
            </Box>
            <Box title="Orders by Week (to make)" link="Manufacturing Orders" href={`${base}/manufacturing-orders?show=open`}>
              <WeekBars weeks={data.weeks} />
              <p className="small">Open orders by Due Date (count).</p>
            </Box>
            <Box title="Open Orders by Status">
              <Donut
                slices={data.statuses.map((s) => ({ label: STATUS[s.key][1], value: s.count, colour: STATUS[s.key][2], right: String(s.count) }))}
                middle={String(data.statuses.reduce((t, s) => t + s.count, 0))}
                note="open"
                empty="No open or draft orders."
              />
            </Box>
          </div>
          <div className="mis-grid two">
            <div style={{ opacity: 0.55 }}>
              <Box title="Output and Yield This Month">
                <p className="small">Made vs planned, yield and loss by item, and work in progress fill in here once Material Issue and Production Entry are built.</p>
              </Box>
            </div>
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
          </div>
        </>
      )}
      <p className="small no-print">
        "Manufacturing" is the first page after sign-in for anyone whose role works in production (others who may see production have it as a tab). Only your own orders are counted: those whose Supervisor is linked to you (Masters › People), that you made or that were shared with you ("Share With" on the order), and drafts
        nobody supervises yet. An Owner sees every order. Picking the materials stays with the stock keeper (Warehouse page).
      </p>
    </section>
  );
}
