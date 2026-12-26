import { useCallback, useEffect, useMemo, useState } from "react";
import { api, API_ROOT } from "./api";
import { PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote, useOpenParam } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { openTab, SidePanel, SideRows } from "./Master";
import { Pager, type Paged } from "./Pager";
import { useServerSearch, type ReportColumn } from "./PurchaseReports";
import { rupees } from "./Reports";
import { Hint } from "./Hint";

/** Entry › Accounts › Collections (Sidharth, 2026-12-19, previews collection-agent/1-2): the
 * Collection Agent's work list. The agent mails reminders by itself (Masters › Mail › Collection
 * schedule); people call, record promises, mark disputes and pause reminders here. Served by
 * selling/collections.py. */

type Reason = { kind: string; label: string; note: string };
type Row = {
  id: number;
  name: string;
  salesman: string;
  term: string;
  limit: string;
  overdue: string;
  not_due: string;
  disputed: string;
  advance: string;
  bills: number;
  late: number;
  status: "call" | "promised" | "reminded" | "paused" | "";
  reasons: Reason[];
  promise: { pay_by: string; amount: string; parts: number } | null;
  paused_until: string;
  last_step: string;
  why: string;
};
type Tiles = {
  overdue: string;
  customers: number;
  bills: number;
  counts: Record<string, number>;
  call_kinds: { label: string; count: number }[];
  promised_week: string;
  promised_count: number;
  promised_today: string;
  mailed_today: number;
  failed_today: number;
  collected_month: string;
};
type List = Paged<Row> & { company_name: string; as_on: string; tiles: Tiles; mails_on: boolean; can_act: boolean; is_owner?: boolean; totals: { overdue: string } };
type Bill = { key: string; no: string; date: string; due: string; late: number; balance: string; dispute: { id: number; reason: string; amount: string } | null };
type Panel = {
  id: number;
  name: string;
  salesman: string;
  term: string;
  overdue: string;
  not_due: string;
  advance: string;
  pays_in: number | null;
  slow: boolean;
  contact: { name: string; phone: string; email: string } | null;
  contacts: string[];
  left_out: boolean;
  paused: { id: number; until: string; reason: string } | null;
  bills: Bill[];
  promises: { id: number; pay_by: string; amount: string; bills: string[] }[];
  activity: { day: string; title: string; by: string; note: string }[];
  outcomes: { value: string; label: string }[];
  reasons: string[];
  sent_to?: string[];
  suggestion: { id: number; late: number; overdue: string; made_on: string } | null;
  on_hold: { for_payment: boolean; since: string } | null;
};

const TABS: [string, string][] = [
  ["call", "Call Today"],
  ["promised", "Promised"],
  ["reminded", "Being Reminded"],
  ["disputed", "Disputed"],
  ["paused", "Paused"],
  ["all", "All"],
];
const PILL: Record<string, string> = { broken: "bad", final: "bad", mail: "bad", limit: "warn", slow: "warn" };
const STATUS: Record<string, [string, string]> = {
  call: ["Call Today", "bad"],
  promised: ["Promised", "on"],
  reminded: ["Being Reminded", ""],
  paused: ["Paused", ""],
};
const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const whole = (v: string) => rupees(v).replace(/\.00$/, "");

export function CollectionsPage({ companyId }: { companyId: number }) {
  const [tab, setTab] = useKept("Collections.tab", "call");
  const [page, setPage] = useKept("Collections.page", 1);
  const [picked, setPicked] = useKept<number | null>("Collections.picked", null);
  const [opened, doneOpen] = useOpenParam();
  const [data, setData] = useState<List | null>(null);
  const [error, setError] = useState<unknown>("");
  const [stamp, setStamp] = useState(0);
  useEffect(() => {
    // A bell notice ("Promise broken") opens its customer here.
    if (opened) {
      setPicked(opened);
      setTab("all");
      doneOpen();
    }
  }, [opened]);

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "customer",
        label: "Customer",
        fixed: true,
        search: "customer_text",
        cell: (r) => (
          <>
            <b>{r.name}</b>
            <div className="small-inline">{[r.term, Number(r.limit) ? `limit ${whole(r.limit)}` : ""].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => r.name,
      },
      { key: "salesman", label: "Salesman", standard: true, search: "salesman_text", cell: (r) => r.salesman, text: (r) => r.salesman },
      {
        key: "overdue",
        label: "Overdue ₹",
        standard: true,
        num: true,
        cell: (r) => (
          <>
            <b>{rupees(r.overdue)}</b>
            <div className="small-inline">
              {r.bills} bill{r.bills === 1 ? "" : "s"}
              {Number(r.disputed) ? ` · ${whole(r.disputed)} disputed` : ""}
            </div>
          </>
        ),
        text: (r) => rupees(r.overdue),
      },
      { key: "late", label: "Oldest (Days)", standard: true, num: true, cell: (r) => (r.late ? <span className="late">{r.late}</span> : ""), text: (r) => String(r.late || "") },
      {
        key: "why",
        label: "Where It Stands",
        standard: true,
        search: "why_text",
        cell: (r) => (
          <>
            {r.reasons.map((x) => (
              <div key={x.kind}>
                <span className={`pill ${PILL[x.kind] ?? ""}`}>{x.label}</span> <span className="small">{x.note}</span>
              </div>
            ))}
            {r.promise && (
              <div>
                <span className="pill on">Promised</span>{" "}
                <span className="small">
                  ₹{whole(r.promise.amount)} by {r.promise.pay_by}
                  {r.promise.parts > 1 ? ` (${r.promise.parts} parts)` : ""}
                </span>
              </div>
            )}
            {r.status === "paused" && (
              <div>
                <span className="pill">Paused</span> <span className="small">{r.paused_until}</span>
              </div>
            )}
            {r.status === "reminded" && !r.reasons.length && <span className="pill">Being Reminded</span>}
          </>
        ),
        text: (r) => [r.why, r.promise ? `Promised ${r.promise.amount} by ${r.promise.pay_by}` : "", STATUS[r.status]?.[0] ?? ""].filter(Boolean).join("; "),
      },
      { key: "last", label: "Last Step", standard: true, sort: false, cell: (r) => <span className="small">{r.last_step}</span>, text: (r) => r.last_step },
    ],
    [],
  );
  const columns = useColumns<Row>("collections", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("Collections", shown, setPage);
  const filters = useMemo(() => {
    const q = new URLSearchParams({ tab });
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [tab, columns.sort, searches]);
  const url = `v1/companies/${companyId}/collections/`;
  useEffect(() => {
    setError("");
    api<List>(`${url}?${filters}&page=${page}`).then(setData, setError);
  }, [url, filters, page, stamp]);

  const title = "Collections";
  const tabName = TABS.find(([k]) => k === tab)?.[1] ?? "";
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<List>(`${url}?${filters}&all=1`);
    const cols = shown;
    return [{ title: tabName, columns: cols.map((c) => c.label), rows: d.results.map((r) => cols.map((c) => c.text(r))), right: cols.map((c) => !!c.num) }];
  }, [url, filters, shown, tabName]);
  const print = usePrintMenu({ title: `${title}: ${tabName}`, scope: data?.company_name, load });
  const t = data?.tiles;
  const changeTab = (k: string) => {
    setTab(k);
    setPage(1);
  };
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: customers with money overdue. The Collection Agent mails them by itself; call, record promises and mark disputes here.`}
        actions={
          <>
            <button type="button" className="link" onClick={() => openTab("#/collection-schedule")}>
              Collection Schedule
            </button>
            <ActionsMenu items={print.items} />
            {print.panel}
          </>
        }
      />
      {data && !data.mails_on && (
        <p className="use-note">The automatic mails are switched off (Masters › Mail › Collection schedule). The lists below still work.</p>
      )}
      <ErrorNote error={error} />
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Overdue ₹</span>
            <span className="stat-value">{whole(t.overdue)}</span>
            <span className="stat-note">
              {t.customers} customers · {t.bills} bills
            </span>
          </div>
          <div className={`stat ${t.counts.call ? "bad" : ""}`}>
            <span className="stat-label">Call Today</span>
            <span className="stat-value">{t.counts.call}</span>
            <span className="stat-note">{t.call_kinds.map((k) => `${k.count} ${k.label.toLowerCase()}`).join(" · ")}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Promised This Week ₹</span>
            <span className="stat-value">{whole(t.promised_week)}</span>
            <span className="stat-note">
              {t.promised_count} promises{Number(t.promised_today) ? ` · ₹${whole(t.promised_today)} due today` : ""}
            </span>
          </div>
          <div className={`stat ${t.failed_today ? "warn" : ""}`}>
            <span className="stat-label">Mailed Today</span>
            <span className="stat-value">{t.mailed_today}</span>
            <span className="stat-note">{t.failed_today ? `${t.failed_today} could not go` : "by the agent and by hand"}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Collected This Month ₹</span>
            <span className="stat-value">{whole(t.collected_month)}</span>
            <span className="stat-note">receipts, with TDS</span>
          </div>
        </div>
      )}
      <div className="recon-tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" role="tab" aria-selected={tab === key} className={tab === key ? "on" : ""} onClick={() => changeTab(key)}>
            {label}
            {t ? ` (${(t.counts[key] ?? 0).toLocaleString("en-IN")})` : ""}
          </button>
        ))}
      </div>
      {columns.panel}
      <div className={picked ? "side-layout" : "full-list"}>
        <div className="side-main">
          <table className="report pick" data-title={tabName}>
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
                    {Object.values(searches).some(Boolean) ? "Nothing matches the column searches." : tab === "call" ? "Nobody to call today." : "No customers here."}
                  </td>
                </tr>
              )}
              {data?.results.map((r) => (
                <tr key={r.id} tabIndex={0} className={picked === r.id ? "selected" : ""} onClick={() => setPicked(picked === r.id ? null : r.id)}>
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                      {c.cell(r)}
                    </td>
                  ))}
                </tr>
              ))}
              {data && data.results.length > 0 && (
                <tr className="report-total">
                  {shown.map((c, i) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {i === 0 ? `Total: ${data.count} customers` : c.key === "overdue" ? rupees(data.totals.overdue) : ""}
                    </td>
                  ))}
                </tr>
              )}
            </tbody>
          </table>
          <Pager data={data} noun="customers" onPage={setPage} />
          <p className="small no-print">
            Click a customer to see its bills and everything sent and said to it, and to log a call, a promise or a dispute. "Call Today" lists customers whose promise was not kept,
            whose final reminder went some days ago, who are over their credit limit, who pay late with a big amount overdue, or whose reminder mail could not go (as ticked on the
            Collection Schedule). A call logged in the last 7 days takes a customer off it.
          </p>
        </div>
        {picked && (
          <CustomerPanel
            key={picked}
            companyId={companyId}
            id={picked}
            canAct={!!data?.can_act}
            isOwner={!!data?.is_owner}
            onChange={() => setStamp((n) => n + 1)}
            onClose={() => setPicked(null)}
          />
        )}
      </div>
    </section>
  );
}

function CustomerPanel(props: { companyId: number; id: number; canAct: boolean; isOwner: boolean; onChange: () => void; onClose: () => void }) {
  const { companyId, id } = props;
  const base = `v1/companies/${companyId}/collections/${id}/`;
  const [p, setP] = useState<Panel | null>(null);
  const [error, setError] = useState<unknown>("");
  const [open, setOpen] = useState<"" | "call" | "dispute" | "pause">("");
  const [note, setNote] = useState("");
  useEffect(() => {
    api<Panel>(base).then(setP, setError);
  }, [base]);
  const done = (out: Panel, words = "") => {
    setP(out);
    setOpen("");
    setNote(words);
    props.onChange();
  };
  const act = async (path: string, body: unknown, method: "POST" | "DELETE" = "POST", words = "") => {
    setError("");
    try {
      done(await api<Panel>(`${base}${path}`, body, method), words);
    } catch (err) {
      setError(err);
    }
  };
  if (!p)
    return (
      <div className="side-col">
        <SidePanel title="Customer">{error ? <ErrorNote error={error} /> : <p className="small">Loading…</p>}</SidePanel>
      </div>
    );
  const statement = `${API_ROOT}/v1/companies/${companyId}/accounts-receivable/customers/${id}/pdf/`;
  return (
    <div className="side-col" aria-label="Customer collections">
      <SidePanel title={p.name}>
        <SideRows
          rows={[
            ["Overdue", `₹${rupees(p.overdue)}`],
            ["Not Yet Due", `₹${rupees(p.not_due)}`],
            ["Advance On Account", Number(p.advance) ? `₹${rupees(p.advance)}` : ""],
            ["Pays In (Avg, 12 Months)", p.pays_in != null ? `${p.pays_in} days${p.slow ? " (slow)" : ""}` : ""],
            ["Credit Term", p.term],
            ["Salesman", p.salesman],
            ["Contact", p.contact ? [p.contact.name, p.contact.phone, p.contact.email].filter(Boolean).join(" · ") : "No contact with an email"],
            ["Reminders", p.left_out ? "Left out on the ledger" : p.paused ? `Paused${p.paused.until ? ` till ${p.paused.until}` : ""}: ${p.paused.reason}` : ""],
          ]}
        />
        {p.suggestion && !p.on_hold && (
          <div className="party-hold" aria-label="Suggest Hold">
            <p>
              <b>Put {p.name} on hold?</b> A bill is {p.suggestion.late} days past due; ₹{rupees(p.suggestion.overdue)} is overdue.
            </p>
            <p>On Hold stops new sales orders, delivery notes and invoices for it; receipts go on.</p>
            {props.isOwner ? (
              <div className="buttons">
                <button type="button" onClick={() => act("hold/", { action: "hold" }, "POST", "Put on hold.")}>
                  Hold
                </button>
                <button type="button" className="link" onClick={() => act("hold/", { action: "not_now" }, "POST", "Not now: asked again in 30 days if still unpaid.")}>
                  Not Now
                </button>
              </div>
            ) : (
              <p className="small">The Owner decides.</p>
            )}
          </div>
        )}
        {p.on_hold && (
          <div className="party-hold" aria-label="On Hold">
            <p>
              <b>On Hold</b> {p.on_hold.for_payment ? "for overdue payments" : "until its details are verified"}
              {p.on_hold.since ? ` since ${p.on_hold.since}` : ""}.
            </p>
            {props.isOwner && p.on_hold.for_payment ? (
              <div className="buttons">
                <button type="button" className="link" onClick={() => act("hold/", { action: "lift" }, "POST", "Hold lifted.")}>
                  Lift Hold
                </button>
              </div>
            ) : !p.on_hold.for_payment ? (
              <p className="small">Lifted in Masters › Accounts › Party Verification.</p>
            ) : null}
          </div>
        )}
        {note && <p className="use-note">{note}</p>}
        <ErrorNote error={error} />
        {props.canAct && (
          <div className="buttons">
            <button type="button" onClick={() => setOpen("call")}>
              Log Call
            </button>
            <button type="button" className="link" onClick={() => setOpen("dispute")}>
              Mark Disputed
            </button>
            {p.paused ? (
              <button type="button" className="link" onClick={() => act("pause/", undefined, "DELETE", "Reminders resumed.")}>
                Resume Reminders
              </button>
            ) : (
              <button type="button" className="link" onClick={() => setOpen("pause")}>
                Pause Reminders
              </button>
            )}
            <button
              type="button"
              className="link"
              onClick={async () => {
                setError("");
                try {
                  const out = await api<Panel>(`${base}email/`, {});
                  done(out, `Reminder mailed to ${(out.sent_to ?? []).join(", ")}.`);
                } catch (err) {
                  setError(err);
                }
              }}
            >
              Email Now
            </button>
          </div>
        )}
        <div className="buttons">
          <button type="button" className="link" onClick={() => openTab(statement)}>
            Outstanding Bills
          </button>
          <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/ledgers?open=${id}`)}>
            Open Customer
          </button>
          <button type="button" className="link" onClick={props.onClose}>
            Close
          </button>
        </div>
      </SidePanel>
      {p.promises.length > 0 && (
        <SidePanel title="Promised">
          <SideRows rows={p.promises.map((x): [string, string] => [`By ${x.pay_by}${x.bills.length ? ` (${x.bills.join(", ")})` : ""}`, `₹${rupees(x.amount)}`])} />
        </SidePanel>
      )}
      <SidePanel title="Open Bills">
        <table className="grid">
          <thead>
            <tr>
              <th>Bill</th>
              <th>Due</th>
              <th className="num">Late</th>
              <th className="num">Balance ₹</th>
            </tr>
          </thead>
          <tbody>
            {p.bills.length === 0 && (
              <tr>
                <td colSpan={4} className="small">
                  Nothing open.
                </td>
              </tr>
            )}
            {p.bills.map((b) => (
              <tr key={b.key}>
                <td>
                  {b.no}
                  {b.dispute && (
                    <div className="small-inline">
                      <span className="pill">Disputed</span> {b.dispute.reason}, ₹{rupees(b.dispute.amount)}{" "}
                      {props.canAct && (
                        <button type="button" className="link" onClick={() => act(`disputes/${b.dispute!.id}/clear/`, {}, "POST", `Dispute on ${b.no} cleared.`)}>
                          Clear Dispute
                        </button>
                      )}
                    </div>
                  )}
                </td>
                <td className="nowrap">{b.due}</td>
                <td className="num">{b.late ? <span className="late">{b.late}</span> : ""}</td>
                <td className="num">{rupees(b.balance)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </SidePanel>
      <SidePanel title="Collection Activity">
        {p.activity.length === 0 ? (
          <p className="small">Nothing sent or said yet.</p>
        ) : (
          <table className="grid">
            <tbody>
              {p.activity.map((a, i) => (
                <tr key={i}>
                  <td className="nowrap">{a.day}</td>
                  <td>
                    <b>{a.title}</b> <span className="small">by {a.by}</span>
                    {a.note && <div className="small-inline">{a.note}</div>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </SidePanel>
      {open === "call" && <CallPopup panel={p} onSave={(body) => act("calls/", body, "POST", "Call logged.")} onClose={() => setOpen("")} error={error} />}
      {open === "dispute" && <DisputePopup panel={p} onSave={(body) => act("disputes/", body, "POST", "Bill marked disputed.")} onClose={() => setOpen("")} error={error} />}
      {open === "pause" && <PausePopup name={p.name} onSave={(body) => act("pause/", body, "POST", "Reminders paused.")} onClose={() => setOpen("")} error={error} />}
    </div>
  );
}

type Part = { pay_by: string; amount: string; bills: string };

/** "Log Call" (preview collection-agent/2): what was said, and the promise if one was made. */
function CallPopup(props: { panel: Panel; onSave: (body: unknown) => void; onClose: () => void; error: unknown }) {
  const today = iso(new Date());
  const [day, setDay] = useState(today);
  const [spoke, setSpoke] = useState(props.panel.contacts[0] ?? "");
  const [outcome, setOutcome] = useState("");
  const [notes, setNotes] = useState("");
  const [parts, setParts] = useState<Part[]>([{ pay_by: "", amount: "", bills: "" }]);
  const promised = outcome === "promised";
  const setPart = (i: number, patch: Partial<Part>) => setParts(parts.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const save = () =>
    props.onSave({
      called_on: day,
      spoke_to: spoke,
      outcome,
      notes,
      promises: promised
        ? parts
            .filter((x) => x.pay_by || x.amount)
            .map((x) => ({
              pay_by: x.pay_by,
              amount: x.amount.replace(/,/g, ""),
              bills: x.bills
                .split(",")
                .map((b) => b.trim())
                .filter(Boolean),
            }))
        : [],
    });
  return (
    <div className="popup-back" role="presentation">
      <div className="popup" role="dialog" aria-modal="true" aria-label="Log Call">
        <h3>Log Call · {props.panel.name}</h3>
        <div className="item-fields">
          <label>
            Date
            <input type="date" value={day} max={today} onChange={(e) => setDay(e.target.value)} />
          </label>
          <label>
            Spoke To
            <Combobox ariaLabel="Spoke To" value={spoke} options={props.panel.contacts.map((c) => ({ value: c, label: c }))} empty="Someone else" onChange={setSpoke} />
          </label>
          <label>
            Outcome <span className="req" />
            <Combobox ariaLabel="Outcome" value={outcome} options={props.panel.outcomes} empty="Pick one" onChange={setOutcome} />
          </label>
        </div>
        <label className="wide">
          Notes
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
        {promised && (
          <Section title="Promise">
            <table className="grid">
              <thead>
                <tr>
                  <th>Pay By</th>
                  <th className="num">Amount ₹</th>
                  <th>For Bills</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {parts.map((x, i) => (
                  <tr key={i}>
                    <td>
                      <input type="date" aria-label={`Pay by, part ${i + 1}`} value={x.pay_by} min={today} onChange={(e) => setPart(i, { pay_by: e.target.value })} />
                    </td>
                    <td>
                      <input inputMode="decimal" aria-label={`Amount, part ${i + 1}`} value={x.amount} onChange={(e) => setPart(i, { amount: e.target.value })} />
                    </td>
                    <td>
                      <Combobox
                        ariaLabel={`Bills, part ${i + 1}`}
                        value={x.bills}
                        options={[
                          { value: "", label: "Any" },
                          ...props.panel.bills.map((b) => ({ value: b.no, label: `${b.no} · ₹${rupees(b.balance)}` })),
                          ...(x.bills && !props.panel.bills.some((b) => b.no === x.bills) ? [{ value: x.bills, label: x.bills }] : []),
                        ]}
                        empty="Any"
                        onChange={(v) => setPart(i, { bills: v })}
                      />
                    </td>
                    <td>
                      {parts.length > 1 && (
                        <button type="button" className="link danger" onClick={() => setParts(parts.filter((_, j) => j !== i))}>
                          Remove
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <div className="buttons">
              <button type="button" className="link" onClick={() => setParts([...parts, { pay_by: "", amount: "", bills: "" }])}>
                Add Part
              </button>
            </div>
            <p className="small">
              Reminder mails to this customer wait until the last date. The day after each date, receipts since the call are checked: enough came in and the promise reads "Kept";
              if not, "Broken", the customer goes to "Call Today" and the salesman gets a bell notice. A new promise replaces any open one.
            </p>
          </Section>
        )}
        <ErrorNote error={props.error} />
        <div className="buttons">
          <button type="button" onClick={save} disabled={!outcome}>
            Save
          </button>
          <button type="button" className="link" onClick={props.onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

/** "Mark Disputed": one bill leaves the reminders until it is cleared or a credit note is made. */
function DisputePopup(props: { panel: Panel; onSave: (body: unknown) => void; onClose: () => void; error: unknown }) {
  const open = props.panel.bills.filter((b) => !b.dispute);
  const [bill, setBill] = useState(open[0]?.key ?? "");
  const [reason, setReason] = useState("");
  const [amount, setAmount] = useState(open[0]?.balance ?? "");
  const [notes, setNotes] = useState("");
  return (
    <div className="popup-back" role="presentation">
      <div className="popup" role="dialog" aria-modal="true" aria-label="Mark Disputed">
        <h3>Mark Disputed · {props.panel.name}</h3>
        <div className="item-fields">
          <label>
            Bill <span className="req" />
            <Combobox
              ariaLabel="Bill"
              value={bill}
              options={open.map((b) => ({ value: b.key, label: `${b.no} · ₹${rupees(b.balance)}` }))}
              onChange={(v) => {
                setBill(v);
                setAmount(open.find((b) => b.key === v)?.balance ?? "");
              }}
            />
          </label>
          <label>
            Reason <span className="req" />
            <Combobox ariaLabel="Reason" value={reason} options={props.panel.reasons.map((r) => ({ value: r, label: r }))} empty="Pick one" onChange={setReason} />
          </label>
          <label>
            Amount In Dispute ₹
            <input inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
          </label>
        </div>
        <label className="wide">
          Notes
          <textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <p className="small">Only this bill leaves the reminders; the others keep going. It clears by itself when a credit note is made against the bill or it is paid, or by "Clear Dispute".</p>
        <ErrorNote error={props.error} />
        <div className="buttons">
          <button type="button" disabled={!bill || !reason} onClick={() => props.onSave({ bill, reason, amount: amount.replace(/,/g, ""), notes })}>
            Save
          </button>
          <button type="button" className="link" onClick={props.onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

/** "Pause Reminders": no mails from the agent till the date (empty: until resumed). */
function PausePopup(props: { name: string; onSave: (body: unknown) => void; onClose: () => void; error: unknown }) {
  const [until, setUntil] = useState("");
  const [reason, setReason] = useState("");
  return (
    <div className="popup-back" role="presentation">
      <div className="popup" role="dialog" aria-modal="true" aria-label="Pause Reminders">
        <h3>Pause Reminders · {props.name}</h3>
        <div className="item-fields">
          <label>
            Until
            <input type="date" value={until} min={iso(new Date())} onChange={(e) => setUntil(e.target.value)} />
            <Hint>Empty: until "Resume Reminders".</Hint>
          </label>
          <label>
            Reason <span className="req" />
            <input value={reason} onChange={(e) => setReason(e.target.value)} />
          </label>
        </div>
        <ErrorNote error={props.error} />
        <div className="buttons">
          <button type="button" disabled={!reason.trim()} onClick={() => props.onSave({ until: until || null, reason })}>
            Save
          </button>
          <button type="button" className="link" onClick={props.onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
