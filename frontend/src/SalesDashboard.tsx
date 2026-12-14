import { useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Box, Go, greeting, lakh, MonthBars, plural, whole } from "./PurchaseDashboard";
import { Donut, GREY, shortMoney, SLICES } from "./PurchaseMis";
import { dmy, rupees } from "./Reports";

/** The sales home page (Sidharth, 2026-12-08, preview mockups/role-dashboards/1): the first page
 * after sign-in for anyone whose role works in sales; an Owner sees it as the "Sales" tab beside
 * "Purchase" and "Overview". Only the person's own records count; an Owner sees everyone's. */

type Todo = { key: string; count: number; text: string; link: string; button: string };
type OrderLine = { order_id: number; number: string; customer: string; item: string; pending: string; unit: string; delivery: string; late: number; days: number; status: "waiting" | "picking" | "picked" | "balance"; part?: boolean; ordered?: string };
type Home = {
  today: string;
  everyone: boolean;
  linked: boolean;
  company_name: string;
  branches: { id: number; name: string }[];
  figures: {
    today_orders: number;
    today_value: string;
    today_picked: number;
    late_orders: number;
    late_lines: number;
    waiting_orders: number;
    waiting_lines: number;
    part_orders?: number;
    part_value?: string;
    not_billed: string;
    not_billed_notes: number;
    collect: string;
    collect_overdue: string;
    collect_customers: number;
    sold: string;
    sold_last: string;
    last_month: string;
  };
  todo: Todo[];
  orders: OrderLine[];
  orders_more: number;
  collections: { total: string; overdue: string; count: number; rows: { name: string; note: string; amount: string }[] };
  months: { short: string; value: string; part: boolean }[];
  groups: { name: string; value: string; share: number }[];
  shipments: { invoice_id: number | null; invoice: string; customer: string; transporter: string; awb: string; kind: "bad" | "info" | "on"; status: string; note: string }[];
  customers: { id: number; name: string; value: string; orders: number; overdue: string }[];
  notices: { id: number; at: string; title: string; link: string }[];
};

/** What is next for an order line; a late line that is on a pick list reads "Late · …" in red
 * (Sidharth, 2026-12-14, preview mockups/so-pending/3). */
const STATUS: Record<OrderLine["status"], [string, string]> = {
  waiting: ["warn", "Waiting for Stock"],
  picking: ["info", "To Pick"],
  picked: ["on", "Picked"],
  balance: ["on", "Balance Picked"],
};
const statusPill = (o: OrderLine): [string, string] => {
  const [pill, label] = STATUS[o.status];
  return o.late && o.status !== "waiting" ? ["solid-bad", `Late · ${label}`] : [pill, label];
};
const PILL: Record<string, string> = { bad: "solid-bad", info: "info", on: "on" };
const RED_TODO = new Set(["hold", "irn", "overdue"]);
const GREEN_TODO = new Set(["drafts"]);

export function SalesDashboard({ session, companyId, tabs }: { session: SignedIn; companyId: number; tabs?: React.ReactNode }) {
  const [branch, setBranch] = useKept("SalesHome.branch", "");
  const [data, setData] = useState<Home | null>(null);
  const [error, setError] = useState<unknown>("");
  const canCreate = session.permissions.includes("sales.create");
  useEffect(() => {
    setError("");
    const q = new URLSearchParams();
    if (branch) q.set("branch", branch);
    api<Home>(`v1/companies/${companyId}/sales-dashboard/?${q}`).then(setData, setError);
  }, [companyId, branch]);
  const base = `#/companies/${companyId}`;
  const f = data?.figures;
  const day = data ? new Date(`${data.today}T00:00:00`).toLocaleDateString("en-GB", { weekday: "long" }) : "";
  const todo = (data?.todo ?? []).filter((t) => t.count > 0);
  return (
    <section className="page purchase-home">
      <PageHeader title={`${greeting()}, ${session.user.name}`} sub={["Sales", data?.company_name, data ? `${day} ${dmy(data.today)}` : ""].filter(Boolean).join(" · ")} />
      <div className="home-bar">
        {tabs}
        <span style={{ flex: 1 }} />
        <Combobox ariaLabel="Branch" options={(data?.branches ?? []).map((b) => ({ value: String(b.id), label: b.name }))} value={branch} empty="All branches" onChange={setBranch} />
      </div>
      <div className="buttons home-quick">
        {canCreate && <button onClick={() => openTab(`${base}/sales-orders?form=new`)}>New Sales Order</button>}
        <button className="secondary" onClick={() => openTab(`${base}/sales-invoices`)}>
          Sales Invoices
        </button>
        <button className="secondary" onClick={() => openTab(`${base}/accounts-receivable`)}>
          Accounts Receivable
        </button>
        {session.permissions.includes("stock.view") && (
          <button className="secondary" onClick={() => openTab(`${base}/stock-summary`)}>
            Stock Summary
          </button>
        )}
      </div>
      <ErrorNote error={error} />
      {data && !data.linked && <p className="small warn">You are not linked to a salesman in Masters › People, so only the entries you made or that were shared with you are counted.</p>}
      {!data && !error && <p className="small">Loading…</p>}
      {data && f && (
        <>
          <div className="stats">
            <div className="stat">
              <span className="stat-label">To Despatch Today</span>
              <span className="stat-value">{f.today_orders}</span>
              <span className="stat-note">
                {plural(f.today_orders, "order", "orders")} · ₹{lakh(f.today_value)} L · {f.today_picked} picked
              </span>
            </div>
            <div className={`stat ${f.late_orders ? "bad" : ""}`}>
              <span className="stat-label">Late Orders</span>
              <span className={`stat-value ${f.late_orders ? "bad" : ""}`}>{f.late_orders}</span>
              <span className="stat-note">past Delivery By, not sent · {plural(f.late_lines, "line", "lines")}</span>
            </div>
            <div className={`stat ${f.waiting_orders ? "warn" : ""}`}>
              <span className="stat-label">Waiting for Stock</span>
              <span className={`stat-value ${f.waiting_orders ? "warn" : ""}`}>{f.waiting_orders}</span>
              <span className="stat-note">orders with no pick list · {plural(f.waiting_lines, "line", "lines")}</span>
            </div>
            <div className="stat">
              <span className="stat-label">Part Delivered</span>
              <span className="stat-value">{f.part_orders ?? 0}</span>
              <span className="stat-note">orders with a balance · ₹{lakh(f.part_value ?? "0")} L</span>
            </div>
            <div className={`stat ${Number(f.not_billed) ? "warn" : ""}`}>
              <span className="stat-label">Delivered, Not Billed ₹</span>
              <span className={`stat-value ${Number(f.not_billed) ? "warn" : ""}`}>{whole(f.not_billed)}</span>
              <span className="stat-note">{plural(f.not_billed_notes, "delivery note", "delivery notes")}</span>
            </div>
            <div className={`stat ${Number(f.collect_overdue) ? "bad" : ""}`}>
              <span className="stat-label">To Collect This Week ₹</span>
              <span className={`stat-value ${Number(f.collect_overdue) ? "bad" : ""}`}>{whole(f.collect)}</span>
              <span className="stat-note">
                with ₹{lakh(f.collect_overdue)} L overdue · {plural(f.collect_customers, "customer", "customers")}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Sold This Month ₹</span>
              <span className="stat-value">{whole(f.sold)}</span>
              <span className="stat-note">
                to date · {f.last_month} ₹{lakh(f.sold_last)} L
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
                          <span className={RED_TODO.has(t.key) ? "bad" : GREEN_TODO.has(t.key) ? "ok" : "warn"}>{t.count}</span>
                        </td>
                        <td>{t.text}</td>
                        <td className="num">
                          <button type="button" className={GREEN_TODO.has(t.key) ? undefined : "secondary"} onClick={() => openTab(`${base}/${t.link}`)}>
                            {t.button}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Orders Due: Late, Today and Next 7 Days" link="Pending Sales Orders" href={`${base}/pending-sales-orders`}>
              {data.orders.length === 0 ? (
                <p className="small">No order lines due in the next 7 days.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Order · Customer · Item</th>
                      <th className="num">Still to Send</th>
                      <th>Delivery By</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {data.orders.map((o, i) => (
                      <tr key={`${o.order_id}-${i}`}>
                        <td>
                          <Go className="nowrap" href={`${base}/sales-orders?view=${o.order_id}`}>{o.number}</Go>
                          {o.part && <span className="pill warn">Part delivered</span>}
                          <div className="home-party">{o.customer}</div>
                          <div className="home-item">{o.item}</div>
                        </td>
                        <td className="num nowrap">
                          {Number(o.pending).toLocaleString("en-IN")} {o.unit}
                          {o.part && o.ordered && <div className="small">of {Number(o.ordered).toLocaleString("en-IN")}</div>}
                        </td>
                        <td className="nowrap">
                          {dmy(o.delivery).slice(0, 5)}
                          <div className="small">{o.late ? `${plural(o.late, "day", "days")} late` : o.days === 0 ? "today" : `in ${plural(o.days, "day", "days")}`}</div>
                        </td>
                        <td>
                          <span className={`pill ${statusPill(o)[0]}`}>{statusPill(o)[1]}</span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.orders_more > 0 && <p className="small">and {plural(data.orders_more, "more line", "more lines")}.</p>}
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Collections Due This Week ₹" link="Accounts Receivable" href={`${base}/accounts-receivable`}>
              {data.collections.rows.length === 0 ? (
                <p className="small">Nothing due this week.</p>
              ) : (
                <table className="report">
                  <tbody>
                    {data.collections.rows.map((p) => (
                      <tr key={p.name}>
                        <td>
                          {p.name}
                          <div className="small">{p.note}</div>
                        </td>
                        <td className="num">{rupees(p.amount)}</td>
                      </tr>
                    ))}
                    <tr className="report-total">
                      <td>All {plural(data.collections.count, "bill", "bills")} this week, with overdue</td>
                      <td className="num">{rupees(data.collections.total)}</td>
                    </tr>
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Sales by Month ₹ (lakh)" link="Sales Invoices" href={`${base}/sales-invoices`}>
              <MonthBars months={data.months} label="Sales by month" />
              <p className="small">Taxable value less credit notes. A light bar is a month not yet over.</p>
            </Box>
            <Box title="This Month by Item Group">
              <Donut
                slices={data.groups.map((g, i) => ({ label: g.name, value: Number(g.value), colour: g.name === "Others" ? GREY : SLICES[i % SLICES.length], right: `${g.share}% · ₹${lakh(g.value)} L` }))}
                middle={shortMoney(data.groups.reduce((t, g) => t + Number(g.value), 0))}
                note="sold"
                empty="Nothing billed this month yet."
              />
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Shipments On The Way" link="Sales Invoices" href={`${base}/sales-invoices?show=in_transit`}>
              {data.shipments.length === 0 ? (
                <p className="small">No shipments on the way.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Invoice · Customer</th>
                      <th>Transporter</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.shipments.map((s) => (
                      <tr key={`${s.awb}-${s.invoice}`}>
                        <td>
                          {s.invoice_id ? <Go className="nowrap" href={`${base}/sales-invoices?view=${s.invoice_id}`}>{s.invoice}</Go> : <span className="nowrap">{s.invoice}</span>}
                          <div className="home-party">{s.customer}</div>
                        </td>
                        <td>
                          {s.transporter}
                          <div className="small">{s.awb}</div>
                        </td>
                        <td>
                          <span className={`pill ${PILL[s.kind]}`}>{s.status}</span>
                          <div className="small">{s.note}</div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title={data.everyone ? "Customers This Month" : "My Customers This Month"} link="Accounts Receivable" href={`${base}/accounts-receivable`}>
              {data.customers.length === 0 ? (
                <p className="small">No bills this month yet.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th className="num">Sold</th>
                      <th className="num">Orders</th>
                      <th className="num">Overdue</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.customers.map((c) => (
                      <tr key={c.id}>
                        <td>{c.name}</td>
                        <td className="num">{lakh(c.value)} L</td>
                        <td className="num">{c.orders}</td>
                        <td className="num" style={Number(c.overdue) ? { color: "var(--red)" } : undefined}>{Number(c.overdue) ? `${lakh(c.overdue)} L` : ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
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
        "Sales" is the first page after sign-in for anyone whose role works in sales (an Owner sees it as a tab beside "Purchase" and "Overview"). Only your own entries are counted: orders whose Salesman is linked to you (Masters › People), that you made or that were shared with you ("Share With" on the entry), with their pick lists,
        delivery notes and invoices, and the bills of customers you are the salesman of. An Owner sees everyone's. Each line's button or link opens the list that holds the work. Picking and despatch are done by the stock keeper.
      </p>
    </section>
  );
}
