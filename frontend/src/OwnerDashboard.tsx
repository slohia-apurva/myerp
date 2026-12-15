import { useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { openTab } from "./Master";
import { useKept } from "./Keep";
import { Box, greeting, lakh, plural, whole } from "./PurchaseDashboard";
import { Donut, GREY, shortMoney, SLICES } from "./PurchaseMis";
import { dmy } from "./Reports";

/** The Owner's home page (Sidharth, 2026-12-09, preview mockups/role-dashboards/3): the whole
 * business on one page, everyone's data, for "This Company" or "All Group Companies". The
 * department tabs beside it (Sales, Purchase) show everyone's data too for an Owner. */

type Home = {
  today: string;
  scope: "company" | "group";
  companies: number;
  company_name: string;
  figures: {
    sold: string;
    sold_last: string;
    sold_last_year: string;
    last_month: string;
    bought: string;
    bought_last: string;
    owed_in: string;
    overdue_in: string;
    overdue_customers: number;
    owed_out: string;
    overdue_out: string;
    msme: number;
    stock: string;
    cash: string;
  };
  departments: {
    sales?: { today: number; to_bill: number; late: number; waiting: number };
    purchase?: { today: number; receipts: number; recover: number; late: number };
    warehouse?: { picks: number; despatch: number; transfers: number; receipts: number; notes: number };
    manufacturing?: { open: number; drafts: number; late: number };
  };
  attention: Record<string, number>;
  months: { short: string; sold: string; bought: string; part: boolean }[];
  ages: { labels: string[]; in: string[]; out: string[] };
  groups: { name: string; value: string; share: number }[];
  margin: string | null;
  customers: { name: string; value: string; overdue: string; salesman: string }[];
  suppliers: { name: string; value: string; on_time: string | null; grade: string }[];
  people: { id: number; name: string; roles: string; entries: number; value: string }[];
};

const GREEN = "#1e7a4c";
const GOLD = "#c9a227";
const RED = "#b42318";
const GRADE: Record<string, string> = { A: "on", B: "warn", C: "solid-bad" };

/** Two lines over the months: sales and purchases, ₹ lakh. A hollow dot is a month not yet over. */
function TwoLines({ months }: { months: Home["months"] }) {
  const W = 420;
  const H = 150;
  const pad = 20;
  const peak = Math.max(1, ...months.flatMap((m) => [Number(m.sold), Number(m.bought)]));
  const step = Math.pow(10, Math.floor(Math.log10(peak)));
  const top = Math.ceil(peak / step / 2) * step * 2 || 1;
  // Room on the left for the widest axis figure ("1,500.0 L") and on the right for the last bar's figure.
  const left = Math.max(40, `${lakh(top)} L`.length * 6.5 + 8);
  const right = 14;
  const slot = (W - left - right) / Math.max(months.length, 1);
  const x = (i: number) => left + slot * i + slot / 2;
  const y = (v: number) => pad + H - (v / top) * H;
  const line = (key: "sold" | "bought") => months.map((m, i) => `${x(i)},${y(Number(m[key]))}`).join(" ");
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Sales and purchases by month">
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line x1={left} x2={W} y1={y(f * top)} y2={y(f * top)} stroke="#e7ebef" />
          <text x={left - 6} y={y(f * top) + 4} fontSize="11" textAnchor="end" fill="#8a96a3">
            {lakh(f * top)} L
          </text>
        </g>
      ))}
      {(["bought", "sold"] as const).map((key) => (
        <g key={key}>
          <polyline points={line(key)} fill="none" stroke={key === "sold" ? GREEN : GOLD} strokeWidth="2.6" />
          {months.map((m, i) => (
            <circle key={m.short} cx={x(i)} cy={y(Number(m[key]))} r="4.5" fill={m.part ? "#fff" : key === "sold" ? GREEN : GOLD} stroke={key === "sold" ? GREEN : GOLD} strokeWidth="2" />
          ))}
        </g>
      ))}
      {months.map((m, i) => (
        <text key={m.short} x={x(i)} y={pad + H + 18} fontSize="12" textAnchor="middle" fill="#3e4c59">
          {m.short}
        </text>
      ))}
    </svg>
  );
}

/** Money owed by age: what customers owe us beside what we owe suppliers, ₹ lakh. */
function AgeBars({ ages }: { ages: Home["ages"] }) {
  const W = 420;
  const H = 150;
  const pad = 20;
  const peak = Math.max(1, ...ages.in.map(Number), ...ages.out.map(Number));
  const slot = W / ages.labels.length;
  const bw = Math.min(28, slot * 0.32);
  const h = (v: number) => (Math.max(v, 0) / peak) * H;
  return (
    <svg className="rate-chart" viewBox={`0 0 ${W} ${H + pad + 24}`} role="img" aria-label="Money owed by age">
      <line x1={0} x2={W} y1={pad + H} y2={pad + H} stroke="#e7ebef" />
      {ages.labels.map((label, i) => {
        const cx = slot * i + slot / 2;
        const vin = Number(ages.in[i]);
        const vout = Number(ages.out[i]);
        return (
          <g key={label}>
            <rect x={cx - bw - 1} y={pad + H - h(vin)} width={bw} height={h(vin)} fill={i >= 2 ? RED : GREEN}>
              <title>{`Customers owe ₹${lakh(vin)} L`}</title>
            </rect>
            <rect x={cx + 1} y={pad + H - h(vout)} width={bw} height={h(vout)} fill={GOLD}>
              <title>{`We owe ₹${lakh(vout)} L`}</title>
            </rect>
            {vin > 0 && (
              <text x={cx - bw / 2} y={pad + H - h(vin) - 5} fontSize="10.5" textAnchor="middle" fill="#3e4c59">
                {lakh(vin)}
              </text>
            )}
            {vout > 0 && (
              <text x={cx + bw / 2 + 1} y={pad + H - h(vout) - 5} fontSize="10.5" textAnchor="middle" fill="#3e4c59">
                {lakh(vout)}
              </text>
            )}
            <text x={cx} y={pad + H + 16} fontSize="11.5" textAnchor="middle" fill="#3e4c59">
              {label}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function Legend({ rows }: { rows: [string, string][] }) {
  return (
    <p className="small owner-legend">
      {rows.map(([colour, label]) => (
        <span key={label}>
          <i style={{ background: colour }} /> {label}
        </span>
      ))}
    </p>
  );
}

export function OwnerDashboard({ session, companyId, tabs, openHome }: { session: SignedIn; companyId: number; tabs?: React.ReactNode; openHome: (tab: string) => void }) {
  const [scope, setScope] = useKept("OwnerHome.scope", "company");
  const [data, setData] = useState<Home | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    setError("");
    setData(null);
    api<Home>(`v1/companies/${companyId}/owner-dashboard/?scope=${scope}`).then(setData, setError);
  }, [companyId, scope]);
  const base = `#/companies/${companyId}`;
  const f = data?.figures;
  const day = data ? new Date(`${data.today}T00:00:00`).toLocaleDateString("en-GB", { weekday: "long" }) : "";
  const d = data?.departments ?? {};
  const a = data?.attention ?? {};
  const go = (path: string) => openTab(path.startsWith("#") ? path : `${base}/${path}`);
  const attention: [string, number, string, string, string][] = [
    ["despatch", a.despatch ?? 0, "Pending Despatch: pick lists picked, no delivery note", "pending-despatch", "Pending Despatch"],
    ["hold", a.hold ?? 0, "Sales orders On Hold (below Minimum Order Value, or customer On Hold)", "sales-orders?show=hold", "Review"],
    ["parties", a.parties ?? 0, "Customers or suppliers On Hold or To Call (party verification)", "party-verification", "Party Verification"],
    ["overdue", a.overdue_customers ?? 0, "Customers with bills overdue more than 60 days", "accounts-receivable", "Accounts Receivable"],
    ["gstr2b", a.gstr2b ?? 0, "Purchase bills not in GSTR-2B (supplier to file)", "gstr-2b", "GSTR-2B"],
    ["certificates", a.certificates ?? 0, "Licences or certificates lapsed or lapsing within 90 days", `#/companies/${companyId}`, "Company"],
    ["no_brand", a.no_brand ?? 0, "Items without a brand", "#/items", "Items"],
    ["opening", a.opening ?? 0, "Opening balances do not balance", "ledgers", "Ledgers"],
  ];
  const todo = attention.filter(([, n]) => n > 0);
  const growth = f && Number(f.sold_last_year) > 0 ? Math.round(((Number(f.sold) - Number(f.sold_last_year)) * 100) / Number(f.sold_last_year)) : null;
  const deptRow = (key: string, label: string, doing: string, late: React.ReactNode, tab?: string) => (
    <tr key={key}>
      <td>
        <b>{label}</b>
      </td>
      <td>{doing}</td>
      <td>
        <span className="dept-late">{late}</span>
      </td>
      <td className="num">
        {tab && (
          <button type="button" className="secondary" onClick={() => openHome(tab)}>
            Open {label}
          </button>
        )}
      </td>
    </tr>
  );
  const pill = (n: number, text: string, cls: string) => (n > 0 ? <span className={`pill ${cls}`}>{text}</span> : null);
  return (
    <section className="page purchase-home">
      <PageHeader title={`${greeting()}, ${session.user.name}`} sub={["Owner", data?.scope === "group" ? `All ${plural(data.companies, "company", "group companies")}` : data?.company_name, data ? `${day} ${dmy(data.today)}` : ""].filter(Boolean).join(" · ")} />
      <div className="home-bar">
        {tabs}
        <span style={{ flex: 1 }} />
        <Combobox
          ariaLabel="Companies"
          options={[
            { value: "company", label: "This Company" },
            { value: "group", label: "All Group Companies" },
          ]}
          value={scope}
          onChange={(v) => v && setScope(v)}
        />
      </div>
      <div className="buttons home-quick">
        <button className="secondary" onClick={() => go("trial-balance")}>
          Trial Balance
        </button>
        <button className="secondary" onClick={() => go("accounts-receivable")}>
          Accounts Receivable
        </button>
        <button className="secondary" onClick={() => go("accounts-payable")}>
          Accounts Payable
        </button>
        <button className="secondary" onClick={() => go("stock-summary")}>
          Stock Summary
        </button>
        <button className="secondary" onClick={() => go("purchase-mis")}>
          Purchase MIS
        </button>
      </div>
      <ErrorNote error={error} />
      {!data && !error && <p className="small">Loading…</p>}
      {data && f && (
        <>
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Sold This Month ₹</span>
              <span className="stat-value">{whole(f.sold)}</span>
              <span className="stat-note">
                to date · {f.last_month} ₹{lakh(f.sold_last)} L{growth !== null ? ` · ${growth >= 0 ? "▲" : "▼"} ${Math.abs(growth)}% on last year` : ""}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Bought This Month ₹</span>
              <span className="stat-value">{whole(f.bought)}</span>
              <span className="stat-note">
                to date · {f.last_month} ₹{lakh(f.bought_last)} L
              </span>
            </div>
            <div className={`stat ${Number(f.overdue_in) ? "bad" : ""}`}>
              <span className="stat-label">Customers Owe ₹</span>
              <span className={`stat-value ${Number(f.overdue_in) ? "bad" : ""}`}>{whole(f.owed_in)}</span>
              <span className="stat-note">
                ₹{lakh(f.overdue_in)} L overdue · {f.overdue_customers} over 60 days
              </span>
            </div>
            <div className={`stat ${Number(f.overdue_out) ? "warn" : ""}`}>
              <span className="stat-label">We Owe Suppliers ₹</span>
              <span className={`stat-value ${Number(f.overdue_out) ? "warn" : ""}`}>{whole(f.owed_out)}</span>
              <span className="stat-note">
                ₹{lakh(f.overdue_out)} L overdue{f.msme ? ` · ${f.msme} MSME` : ""}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Stock Value ₹</span>
              <span className="stat-value">{whole(f.stock)}</span>
              <span className="stat-note">at cost, today</span>
            </div>
            <div className="stat">
              <span className="stat-label">Cash and Bank ₹</span>
              <span className="stat-value">{whole(f.cash)}</span>
              <span className="stat-note">all cash and bank ledgers today</span>
            </div>
          </div>
          <div className="mis-grid two">
            <Box title="Departments Today">
              <table className="report owner-depts">
                <thead>
                  <tr>
                    <th>Department</th>
                    <th>Needs Doing</th>
                    <th>Late</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {d.sales &&
                    deptRow(
                      "sales",
                      "Sales",
                      `${plural(d.sales.today, "order", "orders")} to despatch today · ${plural(d.sales.to_bill, "note", "notes")} to bill`,
                      <>
                        {pill(d.sales.late, plural(d.sales.late, "late order", "late orders"), "solid-bad")}
                        {pill(d.sales.waiting, `${d.sales.waiting} waiting for stock`, "warn")}
                      </>,
                      "sales",
                    )}
                  {d.purchase &&
                    deptRow(
                      "purchase",
                      "Purchase",
                      `${plural(d.purchase.today, "line", "lines")} due today · ${plural(d.purchase.receipts, "receipt", "receipts")} to bill · ${plural(d.purchase.recover, "bill line", "bill lines")} above order rate`,
                      pill(d.purchase.late, plural(d.purchase.late, "late PO", "late POs"), "solid-bad"),
                      "purchase",
                    )}
                  {d.warehouse &&
                    deptRow(
                      "warehouse",
                      "Warehouse",
                      `${plural(d.warehouse.picks, "pick list", "pick lists")} open · ${d.warehouse.despatch} picked, not despatched · ${plural(d.warehouse.transfers, "transfer", "transfers")} on the way`,
                      <>
                        {pill(d.warehouse.receipts, plural(d.warehouse.receipts, "draft receipt", "draft receipts"), "warn")}
                        {pill(d.warehouse.notes, plural(d.warehouse.notes, "draft delivery note", "draft delivery notes"), "warn")}
                      </>,
                    )}
                  {d.manufacturing &&
                    deptRow(
                      "manufacturing",
                      "Manufacturing",
                      `${plural(d.manufacturing.open, "order", "orders")} open · ${plural(d.manufacturing.drafts, "draft", "drafts")}`,
                      pill(d.manufacturing.late, `${d.manufacturing.late} past due date`, "solid-bad"),
                    )}
                </tbody>
              </table>
            </Box>
            <Box title="Needs Your Attention (Owner)">
              {todo.length === 0 ? (
                <p className="small">Nothing needs you. All clear.</p>
              ) : (
                <table className="report home-todo">
                  <tbody>
                    {todo.map(([key, n, text, link, button]) => (
                      <tr key={key}>
                        <td className="todo-count">
                          <span className={key === "no_brand" || key === "certificates" ? "warn" : "bad"}>{key === "opening" ? "!" : n}</span>
                        </td>
                        <td>{text}</td>
                        <td className="num">
                          <button type="button" className="secondary" onClick={() => go(link)}>
                            {button}
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Sales and Purchases by Month ₹ (lakh)" link="Purchase MIS" href={`${base}/purchase-mis`}>
              <TwoLines months={data.months} />
              <Legend
                rows={[
                  [GREEN, "Sales"],
                  [GOLD, "Purchases"],
                ]}
              />
            </Box>
            <Box title="Money Owed by Age ₹ (lakh)" link="Accounts Receivable" href={`${base}/accounts-receivable`}>
              <AgeBars ages={data.ages} />
              <Legend
                rows={[
                  [GREEN, "Customers owe us (red when over 30 days late)"],
                  [GOLD, "We owe suppliers"],
                ]}
              />
            </Box>
            <Box title="This Month by Item Group">
              <Donut
                slices={data.groups.map((g, i) => ({ label: g.name, value: Number(g.value), colour: g.name === "Others" ? GREY : SLICES[i % SLICES.length], right: `${g.share}%` }))}
                middle={shortMoney(data.groups.reduce((t, g) => t + Number(g.value), 0))}
                note="sold"
                empty="Nothing billed this month yet."
              />
              {data.margin !== null && <p className="small">Gross margin on sales this month: {data.margin}%.</p>}
            </Box>
          </div>
          <div className="mis-grid three">
            <Box title="Top Customers This Month" link="Accounts Receivable" href={`${base}/accounts-receivable`}>
              {data.customers.length === 0 ? (
                <p className="small">No bills this month yet.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th className="num">Sold</th>
                      <th className="num">Overdue</th>
                      <th>Salesman</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.customers.map((c) => (
                      <tr key={c.name}>
                        <td>{c.name}</td>
                        <td className="num">{lakh(c.value)} L</td>
                        <td className="num" style={Number(c.overdue) ? { color: "var(--red)" } : undefined}>
                          {Number(c.overdue) ? `${lakh(c.overdue)} L` : ""}
                        </td>
                        <td>{c.salesman}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </Box>
            <Box title="Top Suppliers This Month" link="Supplier Performance" href={`${base}/supplier-performance`}>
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
                      <tr key={s.name}>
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
            <Box title="People This Month">
              {data.people.length === 0 ? (
                <p className="small">No entries submitted this month yet.</p>
              ) : (
                <table className="report">
                  <thead>
                    <tr>
                      <th>Person</th>
                      <th>Role</th>
                      <th className="num">Entries</th>
                      <th className="num">Invoiced</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.people.map((p) => (
                      <tr key={p.id}>
                        <td>{p.name}</td>
                        <td>{p.roles}</td>
                        <td className="num">{p.entries}</td>
                        <td className="num">{Number(p.value) ? `${lakh(p.value)} L` : ""}</td>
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
        "Owner" is the Owner's first page: the whole business, with everyone's entries. Pick "All Group Companies" to add up every company of the group. "Sales" and "Purchase" beside it show those pages with everyone's entries; "Overview" keeps the company's setup at a glance. People This Month counts the
        orders, notes, receipts and invoices each person submitted this month, and "Invoiced" the taxable value of their sales and purchase invoices.
      </p>
    </section>
  );
}
