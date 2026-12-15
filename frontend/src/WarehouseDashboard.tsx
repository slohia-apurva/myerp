import { useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { deliveryBase, makeDeliveryNote } from "./DeliveryNotes";
import { ErrorNote } from "./ErrorNote";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Box, Go, greeting, plural } from "./PurchaseDashboard";
import { Donut, GREY, SLICES } from "./PurchaseMis";
import { dmy } from "./Reports";

/** The warehouse home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/4): the first
 * page after sign-in for the stock keeper; others who may see stock have it as the "Warehouse"
 * tab. It shows the stores on the person's People record ("Stores"), plus what they made or what
 * was shared with them; an Owner sees every store. */

type Todo = { key: string; count: number; text: string; link: string; button: string };
type Goods = { order_id: number; number: string; supplier: string; item: string; pending: string; unit: string; expected: string; late: number; days: number; status: "late" | "today" | "soon"; draft: number | null };
type Production = { id: number; number: string; item: string; short: number; lines: number; start: string; days: number; picked: boolean; draft: number | null };
type Pick = { id: number; number: string; order_id: number; order: string; customer: string; lines: number; delivery: string | null; days: number | null; status: string; draft: number | null };
type Moving = { key: string; id: number; number: string; page: string; from: string; bags: number; status: string; pill: string; note: string };
type BagDay = { day: string; short: string; in: number; out: number; part: boolean };
type BatchRow = { id: number; number: string; item: string; expiry: string | null; days: number | null; status: string; kind: "bad" | "warn"; label: string };
type Home = {
  today: string;
  everyone: boolean;
  linked: boolean;
  company_name: string;
  stores: { id: number; name: string }[];
  figures: {
    goods_today: number;
    goods_late: number;
    to_pick: number;
    pick_today: number;
    picked: number;
    arriving: number;
    arriving_from: string[];
    arriving_bags: number;
    mo: number;
    expiring: number;
    quarantine: number;
  };
  todo: Todo[];
  goods: Goods[];
  goods_more: number;
  picks: Pick[];
  production: Production[];
  production_more: number;
  moving: Moving[];
  moving_more: number;
  bags: BagDay[];
  groups: { name: string; bags: number; share: number }[];
  batches: BatchRow[];
  batches_more: number;
};

const RED_TODO = new Set(["quarantine"]);
const GREEN_TODO = new Set(["grn_drafts"]);
const IN = "#2e9e62";
const OUT = "#c9a227";

/** Bags in (green) and out (gold) for each of the last 7 days; today lighter. */
function BagBars({ days }: { days: BagDay[] }) {
  const W = 420;
  const H = 140;
  const pad = 18;
  const peak = Math.max(1, ...days.flatMap((d) => [d.in, d.out]));
  const top = Math.ceil(peak / 5) * 5 || 5;
  // Room for the widest axis figure, however large.
  const left = Math.max(30, String(top).length * 6.5 + 10);
  const slot = (W - left) / Math.max(days.length, 1);
  const bw = Math.min(22, slot * 0.3);
  const y = (v: number) => pad + H - (v / top) * H;
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Bags in and out, last 7 days">
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={left} x2={W} y1={y(f * top)} y2={y(f * top)} stroke="#e7ebef" />
          <text x={left - 6} y={y(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
            {Math.round(f * top)}
          </text>
        </g>
      ))}
      {days.map((d, i) => {
        const x = left + slot * i + slot / 2 - bw;
        return (
          <g key={d.day} opacity={d.part ? 0.55 : 1}>
            <rect x={x} y={y(d.in)} width={bw} height={Math.max(y(0) - y(d.in), d.in ? 1 : 0)} fill={IN}>
              <title>{`${d.short}: ${d.in} in`}</title>
            </rect>
            <rect x={x + bw} y={y(d.out)} width={bw} height={Math.max(y(0) - y(d.out), d.out ? 1 : 0)} fill={OUT}>
              <title>{`${d.short}: ${d.out} out`}</title>
            </rect>
            <text x={x + bw} y={pad + H + 16} fontSize="12" textAnchor="middle" fill="#3e4c59">
              {d.short}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

export function WarehouseDashboard({ session, companyId, tabs }: { session: SignedIn; companyId: number; tabs?: React.ReactNode }) {
  const [store, setStore] = useKept("WarehouseHome.store", "");
  const [data, setData] = useState<Home | null>(null);
  const [error, setError] = useState<unknown>("");
  const may = (p: string) => session.permissions.includes(p);
  useEffect(() => {
    setError("");
    const q = new URLSearchParams();
    if (store) q.set("store", store);
    api<Home>(`v1/companies/${companyId}/warehouse-dashboard/?${q}`).then(setData, (err) => {
      // A store that is no longer theirs: back to all their stores.
      if (store) setStore("");
      else setError(err);
    });
  }, [companyId, store]);
  const base = `#/companies/${companyId}`;
  const f = data?.figures;
  const day = data ? new Date(`${data.today}T00:00:00`).toLocaleDateString("en-GB", { weekday: "long" }) : "";
  const todo = (data?.todo ?? []).filter((t) => t.count > 0);
  const storeName = data?.stores.find((s) => String(s.id) === store)?.name;
  const href = (link: string) => (link.startsWith("#") ? link : `${base}/${link}`);
  const canReceive = may("stock.create") || may("purchase.create");
  return (
    <section className="page purchase-home">
      <PageHeader title={`${greeting()}, ${session.user.name}`} sub={["Warehouse", data?.company_name, storeName, data ? `${day} ${dmy(data.today)}` : ""].filter(Boolean).join(" · ")} />
      <div className="home-bar">
        {tabs}
        <span style={{ flex: 1 }} />
        {data && data.stores.length > 0 && (
          <Combobox
            ariaLabel="Store"
            options={data.stores.map((s) => ({ value: String(s.id), label: s.name }))}
            value={store}
            empty={data.everyone ? "All stores" : `My Stores (${data.stores.map((s) => s.name).join(", ")})`}
            onChange={setStore}
          />
        )}
      </div>
      <div className="buttons home-quick">
        {canReceive && <button onClick={() => openTab(`${base}/goods-receipts?form=new`)}>New Goods Receipt</button>}
        <button className="secondary" onClick={() => openTab(`${base}/scan-picking`)}>
          Scan Picking
        </button>
        {may("stock.create") && (
          <button className="secondary" onClick={() => openTab(`${base}/stock-transfers?form=new`)}>
            New Stock Transfer
          </button>
        )}
        <button className="secondary" onClick={() => openTab(`${base}/stock-summary`)}>
          Stock Summary
        </button>
        {may("masters.view") && (
          <button className="secondary" onClick={() => openTab(`${base}/warehouses`)}>
            Racks and Bins
          </button>
        )}
      </div>
      <ErrorNote error={error} />
      {data && !data.linked && (
        <p className="small warn">No stores are picked for you in Masters › People (tick "Stores" and pick them under "Stores Looked After"), so only the entries you made or that were shared with you are counted.</p>
      )}
      {!data && !error && <p className="small">Loading…</p>}
      {data && f && (
        <>
          <div className="stats">
            <div className={`stat ${f.goods_late ? "bad" : ""}`}>
              <span className="stat-label">Goods Coming Today</span>
              <span className="stat-value">{f.goods_today}</span>
              <span className="stat-note">PO lines · {f.goods_late} already late</span>
            </div>
            <div className={`stat ${f.to_pick ? "warn" : ""}`}>
              <span className="stat-label">To Pick</span>
              <span className={`stat-value ${f.to_pick ? "warn" : ""}`}>{f.to_pick}</span>
              <span className="stat-note">
                {plural(f.to_pick, "pick list", "pick lists")} · {f.pick_today} due today
              </span>
            </div>
            <div className={`stat ${f.picked ? "warn" : ""}`}>
              <span className="stat-label">Pending Despatch</span>
              <span className={`stat-value ${f.picked ? "warn" : ""}`}>{f.picked}</span>
              <span className="stat-note">picked, no delivery note yet</span>
            </div>
            <div className="stat">
              <span className="stat-label">Transfers Arriving</span>
              <span className="stat-value">{f.arriving}</span>
              <span className="stat-note">{f.arriving ? `from ${f.arriving_from.join(", ")} · ${plural(f.arriving_bags, "bag", "bags")}` : "none on the way"}</span>
            </div>
            <div className="stat">
              <span className="stat-label">MO Materials to Pick</span>
              <span className="stat-value">{f.mo}</span>
              <span className="stat-note">manufacturing orders</span>
            </div>
            <div className={`stat ${f.expiring || f.quarantine ? "bad" : ""}`}>
              <span className="stat-label">Batches Expiring</span>
              <span className={`stat-value ${f.expiring ? "bad" : ""}`}>{f.expiring}</span>
              <span className="stat-note">within 30 days · {f.quarantine} in Quarantine</span>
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
            <Box title="Goods Coming In: Late, Today and Next 3 Days" link="Goods Due and Reorder" href={`${base}/goods-due-reorder`}>
              {data.goods.length === 0 ? (
                <p className="small">No goods due in the next 3 days.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Order · Supplier · Item</th>
                      <th className="num">Still to Come</th>
                      <th>Expected</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {data.goods.map((g, i) => (
                      <tr key={`${g.order_id}-${i}`}>
                        <td>
                          <Go className="nowrap" href={`${base}/purchase-orders?view=${g.order_id}`}>{g.number}</Go>
                          <div className="home-party">{g.supplier}</div>
                          <div className="home-item">{g.item}</div>
                        </td>
                        <td className="num nowrap">
                          {Number(g.pending).toLocaleString("en-IN")} {g.unit}
                        </td>
                        <td className="nowrap">
                          {dmy(g.expected).slice(0, 5)}
                          <div className="small">{g.late ? `${plural(g.late, "day", "days")} late` : g.days === 0 ? "today" : g.days === 1 ? "tomorrow" : `in ${g.days} days`}</div>
                        </td>
                        <td className="home-actions">
                          {g.status === "late" && <span className="pill solid-bad">Late</span>}
                          {g.status === "today" && <span className="pill info">Today</span>}
                          {canReceive && (
                            <button
                              type="button"
                              className="secondary"
                              title={g.draft ? "A draft is already saved: open it to finish and Submit" : undefined}
                              onClick={() => openTab(g.draft ? `${base}/goods-receipts?view=${g.draft}` : `${base}/goods-receipts?form=new&order=${g.order_id}`)}
                            >
                              {g.draft ? "Open Saved Draft" : "Receive"}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.goods_more > 0 && <p className="small">and {plural(data.goods_more, "more line", "more lines")}.</p>}
              <p className="small">"Receive" opens a new Goods Receipt for that order ("Open Saved Draft" when one is already saved).</p>
            </Box>
          </div>
          <div className="mis-grid two">
            <Box title="Pick Lists for Despatch" link="Pick Lists" href={`${base}/pick-lists`}>
              {data.picks.length === 0 ? (
                <p className="small">No pick lists open.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Pick List</th>
                      <th>Order · Customer</th>
                      <th className="num">Lines</th>
                      <th>Delivery By</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.picks.map((p) => (
                      <tr key={p.id}>
                        <td className="nowrap">
                          <Go href={`${base}/pick-lists?view=${p.id}`}>{p.number}</Go>
                        </td>
                        <td>
                          {p.order} · {p.customer}
                        </td>
                        <td className="num">{p.lines}</td>
                        <td className="nowrap">
                          {p.delivery ? dmy(p.delivery).slice(0, 5) : ""}
                          <div className="small">{p.days === null ? "" : p.days < 0 ? `${plural(-p.days, "day", "days")} late` : p.days === 0 ? "today" : `in ${p.days} days`}</div>
                        </td>
                        <td className="home-actions">
                          <span className={`pill ${p.status === "picked" ? "on" : "info"}`}>{p.status === "picked" ? "Picked" : "Open"}</span>
                          {p.status === "picked" &&
                            (p.draft ? (
                              <button type="button" className="secondary" title="A draft is already saved: open it to finish and Submit" onClick={() => openTab(`${deliveryBase(companyId)}?view=${p.draft}`)}>
                                Open Saved Draft
                              </button>
                            ) : (
                              (may("sales.create") || may("stock.create")) && (
                                <button type="button" onClick={() => makeDeliveryNote(companyId, p.id).catch((err) => setError(err))}>
                                  Make Delivery Note
                                </button>
                              )
                            ))}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Materials to Pick for Production" link="Manufacturing Orders" href={`${base}/manufacturing-orders?show=open`}>
              {data.production.length === 0 ? (
                <p className="small">No manufacturing orders waiting for materials.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Order · Makes</th>
                      <th className="num">Lines Short</th>
                      <th>Start By</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {data.production.map((m) => (
                      <tr key={m.id}>
                        <td>
                          <Go className="nowrap" href={`${base}/manufacturing-orders?view=${m.id}`}>{m.number}</Go>
                          <div className="home-item">{m.item}</div>
                        </td>
                        <td className="num nowrap">
                          {m.short} of {m.lines}
                        </td>
                        <td className="nowrap">
                          {dmy(m.start).slice(0, 5)}
                          <div className="small">{m.days < 0 ? `${plural(-m.days, "day", "days")} late` : m.days === 0 ? "today" : m.days === 1 ? "tomorrow" : `in ${m.days} days`}</div>
                        </td>
                        <td className="home-actions">
                          <span className={`pill ${m.picked ? "on" : "info"}`}>{m.picked ? "Picked" : "To Pick"}</span>
                          {m.draft ? (
                            <button type="button" className="secondary" title="A draft is already saved: open it to finish and Submit" onClick={() => openTab(`${base}/material-issues?view=${m.draft}`)}>
                              Open Saved Draft
                            </button>
                          ) : (
                            may("production.create") && (
                              <button type="button" className="secondary" onClick={() => openTab(`${base}/material-issues?form=new&mo=${m.id}`)}>
                                Material Issue
                              </button>
                            )
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.production_more > 0 && <p className="small">and {plural(data.production_more, "more order", "more orders")}.</p>}
            </Box>
          </div>
          <div className="mis-grid two">
            <Box title="Transfers and Customer Goods" link="Stock Transfers" href={`${base}/stock-transfers`}>
              {data.moving.length === 0 ? (
                <p className="small">No transfers on the way and no customer goods waiting.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Entry</th>
                      <th>From / Customer</th>
                      <th className="num">Bags</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.moving.map((m) => (
                      <tr key={m.key}>
                        <td className="nowrap">
                          <Go href={`${base}/${m.page}?view=${m.id}`}>{m.number}</Go>
                        </td>
                        <td>{m.from}</td>
                        <td className="num">{m.bags}</td>
                        <td>
                          <span className={`pill ${m.pill}`}>{m.status}</span>
                          {m.note && <div className="small">{m.note}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.moving_more > 0 && <p className="small">and {plural(data.moving_more, "more entry", "more entries")}.</p>}
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Bags In and Out, Last 7 Days" link="Stock Ledger" href={`${base}/stock-ledger`}>
              <BagBars days={data.bags} />
              <div className="chart-legend">
                <span>
                  <i style={{ background: IN, height: 10, width: 10 }} />
                  Bags in
                </span>
                <span>
                  <i style={{ background: OUT, height: 10, width: 10 }} />
                  Bags out
                </span>
                <span className="small">light = today so far</span>
              </div>
            </Box>
            <Box title={data.everyone ? "Stock by Item Group" : "Stock in My Stores by Item Group"} link="Stock Summary" href={`${base}/stock-summary`}>
              <Donut
                slices={data.groups.map((g, i) => ({ label: g.name, value: g.bags, colour: g.name === "Others" ? GREY : SLICES[i % SLICES.length], right: `${g.share}% · ${plural(g.bags, "bag", "bags")}` }))}
                middle={data.groups.reduce((t, g) => t + g.bags, 0).toLocaleString("en-IN")}
                note="bags in stock"
                empty="No numbered bags in stock."
              />
            </Box>
            <Box title="Batches Expiring or Held" link="Batches" href="#/batches">
              {data.batches.length === 0 ? (
                <p className="small">No batch expires within 30 days and none is held.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Batch</th>
                      <th>Item</th>
                      <th>Status · Expiry</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.batches.map((b) => (
                      <tr key={b.id}>
                        <td className="nowrap">
                          <Go href={`#/batches/${b.id}/trace`}>{b.number}</Go>
                        </td>
                        <td>{b.item}</td>
                        <td>
                          <span className={`pill ${b.kind === "bad" ? "solid-bad" : "warn"}`}>{b.label}</span>
                          {b.expiry && <div className="small">{dmy(b.expiry)}</div>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {data.batches_more > 0 && <p className="small">and {plural(data.batches_more, "more batch", "more batches")}.</p>}
            </Box>
          </div>
        </>
      )}
      <p className="small no-print">
        "Warehouse" is the first page after sign-in for the stock keeper (others who may see stock have it as a tab). It shows the stores picked for you in Masters › People ("Stores Looked After"), plus the entries you made or that were shared with you ("Share With" on the entry); an Owner sees every store. Goods receipts
        are made here, not on the Purchase page. Each line's button or link opens the list that holds the work.
      </p>
    </section>
  );
}
