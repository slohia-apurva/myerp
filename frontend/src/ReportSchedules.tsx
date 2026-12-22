import { useCallback, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import type { MenuItem } from "./Exchange";
import { useKept } from "./Keep";
import { closeThisTab } from "./Create";
import { goTo, openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { Hint } from "./Hint";

/** Report Schedules (Sidharth, 2026-12-05/06, previews mockups/report-schedules/1-3): any report mailed on a
 * schedule. "Schedule Email…" in a report's Actions menu keeps the report's filters with a name, a Period
 * that moves with each mail, How Often, Send To, Send From and PDF / Excel / Both. Any number of schedules
 * per report and per customer. Admin › Report Schedules lists them with the mails sent. The server makes each
 * mail with the rights of the person who made the schedule (core/report_schedules.py). */

export type Recipient = { kind: "user" | "role" | "contact" | "email"; id?: number | null; email?: string; label?: string };
type Setup = {
  report: string;
  title: string;
  ranged: boolean;
  group: boolean;
  periods: { value: string; label: string }[];
  recipients: Recipient[];
  senders: { id: number; name: string }[];
};
export type Schedule = {
  id: number;
  name: string;
  report: string;
  report_title: string;
  page: string;
  company: number | null;
  company_name: string;
  params: Record<string, string>;
  period: string;
  period_label: string;
  fixed_from: string | null;
  fixed_to: string | null;
  frequency: string;
  weekday: number;
  month_day: number;
  month: number;
  hour: number;
  how_often: string;
  send_to: Recipient[];
  send_to_text: string;
  send_from: number;
  send_from_name: string;
  attach: string;
  skip_empty: boolean;
  paused: boolean;
  made_by: string;
  next_due_at: string | null;
  last_sent_at: string | null;
  last_status: string;
  last_note: string;
};
type Mail = { id: number; at: string; period: string; to: number; rows: number; status: string; note: string };

const FREQUENCIES = [
  { value: "daily", label: "Daily" },
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
  { value: "quarterly", label: "Quarterly" },
  { value: "yearly", label: "Yearly" },
];
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"].map((d, i) => ({ value: String(i), label: d }));
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"].map((m, i) => ({
  value: String(i + 1),
  label: m,
}));
const DAYS = [...Array.from({ length: 28 }, (_, i) => ({ value: String(i + 1), label: String(i + 1) })), { value: "0", label: "Last day" }];
const hourLabel = (h: number) => `${((h + 11) % 12) + 1}:00 ${h < 12 ? "AM" : "PM"}`;
const HOURS = Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: hourLabel(h) }));
const ATTACH = [
  { value: "pdf", label: "PDF" },
  { value: "excel", label: "Excel" },
  { value: "both", label: "Both" },
];
const key = (r: Recipient) => `${r.kind}:${r.kind === "email" ? r.email : r.id}`;

type Form = {
  name: string;
  period: string;
  fixed_from: string;
  fixed_to: string;
  frequency: string;
  weekday: string;
  month_day: string;
  month: string;
  hour: string;
  send_to: Recipient[];
  send_from: string;
  attach: string;
  skip_empty: boolean;
  paused: boolean;
};

/** What a report screen passes: which report, for which company, its filters now (no dates), and a
 * line saying what those filters are. */
export type ScheduleTarget = { report: string; title: string; company: number | null; params: Record<string, string>; settings: string };

/** The "Schedule Email…" line of a report's Actions menu, and the dialog it opens. */
export function useScheduleEmail(target: ScheduleTarget, ready = true): { item: MenuItem; panel: JSX.Element | null } {
  const [open, setOpen] = useState(false);
  const item: MenuItem = ready
    ? { label: "Schedule Email…", onClick: () => setOpen(true) }
    : { label: "Schedule Email…", disabled: true, title: "Pick what the report shows first" };
  const panel = open ? <ScheduleDialog target={target} onClose={() => setOpen(false)} /> : null;
  return { item, panel };
}

/** The dialog, for a new schedule (from a report) or to change one (from Admin › Report Schedules). */
export function ScheduleDialog(props: { target: ScheduleTarget; schedule?: Schedule; onClose: () => void; onSaved?: (s: Schedule) => void }) {
  const { target, schedule } = props;
  const [setup, setSetup] = useState<Setup | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  const [f, setF] = useState<Form>(() => ({
    name: schedule?.name ?? "",
    period: schedule?.period ?? "",
    fixed_from: schedule?.fixed_from ?? "",
    fixed_to: schedule?.fixed_to ?? "",
    frequency: schedule?.frequency ?? "daily",
    weekday: String(schedule?.weekday ?? 0),
    month_day: String(schedule?.month_day ?? 1),
    month: String(schedule?.month ?? 4),
    hour: String(schedule?.hour ?? 9),
    send_to: schedule?.send_to ?? [],
    send_from: schedule ? String(schedule.send_from) : "",
    attach: schedule?.attach ?? "pdf",
    skip_empty: schedule?.skip_empty ?? true,
    paused: schedule?.paused ?? false,
  }));
  const set = (patch: Partial<Form>) => setF((was) => ({ ...was, ...patch }));
  useEffect(() => {
    const q = new URLSearchParams({ ...target.params, report: target.report });
    api<Setup>(`v1/report-schedules/setup/?${q}`).then((s) => {
      setSetup(s);
      setF((was) => ({
        ...was,
        period: was.period || s.periods[0]?.value || "",
        send_from: was.send_from || String(s.senders.find((x) => x.id === target.company)?.id ?? s.senders[0]?.id ?? ""),
        // A customer's report goes to that customer's contacts unless changed.
        send_to: was.send_to.length || schedule ? was.send_to : s.recipients.filter((r) => r.kind === "contact"),
      }));
    }, setError);
  }, [target.report, target.params, target.company, schedule]);

  const chosen = new Set(f.send_to.map(key));
  const options = (setup?.recipients ?? []).filter((r) => !chosen.has(key(r))).map((r) => ({ value: key(r), label: r.label ?? "" }));
  const addEmail = () => {
    const email = typed.trim().toLowerCase();
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setNote("Type a whole email address, such as name@example.com.");
      return;
    }
    setNote("");
    if (!chosen.has(`email:${email}`)) set({ send_to: [...f.send_to, { kind: "email", email, label: email }] });
    setTyped("");
  };
  const body = () => ({
    name: f.name,
    report: target.report,
    company: target.company,
    params: target.params,
    period: f.period,
    fixed_from: f.period === "fixed" && setup?.ranged ? f.fixed_from || null : null,
    fixed_to: f.period === "fixed" ? f.fixed_to || null : null,
    frequency: f.frequency,
    weekday: Number(f.weekday),
    month_day: Number(f.month_day),
    month: Number(f.month),
    hour: Number(f.hour),
    send_to: f.send_to,
    send_from: Number(f.send_from),
    attach: f.attach,
    skip_empty: f.skip_empty,
    paused: f.paused,
  });
  const save = () => {
    setBusy(true);
    setError(null);
    const call = schedule ? api<Schedule>(`v1/report-schedules/${schedule.id}/`, body(), "PUT") : api<Schedule>("v1/report-schedules/", body());
    call.then(
      (s) => {
        setBusy(false);
        if (props.onSaved) props.onSaved(s);
        else setNote(`Saved. Next mail: ${s.next_due_at ?? "none (paused)"}. See it in Admin › Report Schedules.`);
        if (props.onSaved) props.onClose();
      },
      (e) => {
        setBusy(false);
        setError(e);
      },
    );
  };
  const tryNow = () => {
    setBusy(true);
    setError(null);
    api<{ sent_to: string; period: string; rows: number }>("v1/report-schedules/test/", body()).then(
      (r) => {
        setBusy(false);
        setNote(`Sent to ${r.sent_to}: ${r.period}, ${r.rows.toLocaleString("en-IN")} line(s).`);
      },
      (e) => {
        setBusy(false);
        setError(e);
      },
    );
  };
  // On document.body, so the page band's styles (it sits beside "Actions") do not reach it.
  return createPortal(
    <div className="popup-back" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && props.onClose()}>
      <div className="popup schedule-email" role="dialog" aria-label="Schedule Email">
        <h3>Schedule Email: {target.title}</h3>
        {!setup && !error && <p className="small">Loading…</p>}
        {setup && (
          <div className="schedule-cols">
            <div>
              <label>
                <span className="req">Schedule Name</span>
                <input value={f.name} maxLength={120} onChange={(e) => set({ name: e.target.value })} placeholder="e.g. Weekly overdue suppliers" />
              </label>
              <div className="field">
                <span className="field-label">Report Settings</span>
                <div className="fixed-value">{[setup.group ? "All group companies" : "", target.settings].filter(Boolean).join(" · ") || "As the report opens"}</div>
                <span className="small">Taken from the report as it is now. To change them, open the report, change it and schedule again.</span>
              </div>
              <label>
                <span className="req">Period</span>
                <Combobox ariaLabel="Period" value={f.period} onChange={(v) => set({ period: v })} options={setup.periods} />
                <Hint>Moves with each mail, counted from the day it is sent.</Hint>
              </label>
              {f.period === "fixed" && (
                <div className="row">
                  {setup.ranged && (
                    <label>
                      From
                      <input type="date" value={f.fixed_from} max="9999-12-31" onChange={(e) => set({ fixed_from: e.target.value })} />
                    </label>
                  )}
                  <label>
                    {setup.ranged ? "To" : "As On"}
                    <input type="date" value={f.fixed_to} max="9999-12-31" onChange={(e) => set({ fixed_to: e.target.value })} />
                  </label>
                </div>
              )}
              <div className="field">
                <span className="field-label req">How Often</span>
                <div className="row schedule-when">
                  <Combobox ariaLabel="How Often" value={f.frequency} onChange={(v) => set({ frequency: v })} options={FREQUENCIES} />
                  {f.frequency === "weekly" && <Combobox ariaLabel="Day" value={f.weekday} onChange={(v) => set({ weekday: v })} options={WEEKDAYS} />}
                  {f.frequency === "yearly" && <Combobox ariaLabel="Month" value={f.month} onChange={(v) => set({ month: v })} options={MONTHS} />}
                  {(f.frequency === "monthly" || f.frequency === "quarterly" || f.frequency === "yearly") && (
                    <Combobox ariaLabel="Date" value={f.month_day} onChange={(v) => set({ month_day: v })} options={DAYS} />
                  )}
                  <Combobox ariaLabel="Time" value={f.hour} onChange={(v) => set({ hour: v })} options={HOURS} />
                </div>
                {f.frequency === "quarterly" && <span className="small">In January, April, July and October.</span>}
              </div>
            </div>
            <div>
              <div className="field">
                <span className="field-label req">Send To</span>
                <div className="sched-chips">
                  {f.send_to.map((r) => (
                    <span key={key(r)} className="sched-chip">
                      {r.label || r.email}
                      <button type="button" aria-label={`Remove ${r.label || r.email}`} onClick={() => set({ send_to: f.send_to.filter((x) => key(x) !== key(r)) })}>
                        ✕
                      </button>
                    </span>
                  ))}
                  {f.send_to.length === 0 && <span className="small">Nobody yet.</span>}
                </div>
                <Combobox
                  ariaLabel="Add a person or role"
                  value=""
                  placeholder="Add a person, role or contact…"
                  onChange={(v) => {
                    const r = setup.recipients.find((x) => key(x) === v);
                    if (r) set({ send_to: [...f.send_to, r] });
                  }}
                  options={options}
                />
                <div className="row schedule-email-add">
                  <input
                    type="email"
                    value={typed}
                    placeholder="Or type an email address"
                    onChange={(e) => setTyped(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        addEmail();
                      }
                    }}
                  />
                  <button type="button" className="link" onClick={addEmail} disabled={!typed.trim()}>
                    Add
                  </button>
                </div>
              </div>
              <label>
                <span className="req">Send From</span>
                <Combobox ariaLabel="Send From" value={f.send_from} onChange={(v) => set({ send_from: v })} options={setup.senders.map((s) => ({ value: String(s.id), label: s.name }))} />
                {setup.senders.length === 0 && <span className="small">No company has a mail account yet. An Owner sets one on the company screen, under "Mail Account".</span>}
              </label>
              <fieldset className="radio-row">
                <legend>Attach As</legend>
                {ATTACH.map((a) => (
                  <label key={a.value}>
                    <input type="radio" name="attach" checked={f.attach === a.value} onChange={() => set({ attach: a.value })} /> {a.label}
                  </label>
                ))}
              </fieldset>
              <fieldset>
                <legend>Switches</legend>
                <label className="tick">
                  <input type="checkbox" checked={f.skip_empty} onChange={(e) => set({ skip_empty: e.target.checked })} /> Skip the mail when the report is empty
                </label>
                <label className="tick">
                  <input type="checkbox" checked={f.paused} onChange={(e) => set({ paused: e.target.checked })} /> Paused
                </label>
              </fieldset>
            </div>
          </div>
        )}
        <ErrorNote error={error} />
        {note && <p className="small">{note}</p>}
        <div className="popup-actions">
          <button type="button" disabled={busy || !setup} onClick={save}>
            Save
          </button>
          <button type="button" className="link" disabled={busy || !setup} onClick={tryNow}>
            Send Now to Me
          </button>
          <button type="button" className="secondary" onClick={props.onClose}>
            {note.startsWith("Saved") ? "Close" : "Cancel"}
          </button>
        </div>
      </div>
    </div>,
    document.body,
  );
}

function Status({ status, note }: { status: string; note: string }) {
  if (status === "sent" || status === "test") return <span className="sched-ok">✓ {status === "test" ? "Test sent" : "Sent"}</span>;
  if (status === "skipped") return <span className="small">{note || "Skipped"}</span>;
  if (status === "failed")
    return (
      <span className="sched-bad" title={note}>
        ✕ {note}
      </span>
    );
  return null;
}

/** Admin › Report Schedules: every schedule (Owners) or one's own, and one opened with its mails. */
export function ReportSchedulesPage({ id }: { id?: number }) {
  return id ? <ScheduleView id={id} /> : <ScheduleList />;
}

const SEARCHES = [
  ["name", "Schedule Name"],
  ["report", "Report"],
  ["company", "Company"],
  ["send_to", "Send To"],
  ["made_by", "Made By"],
] as const;

function ScheduleList() {
  const [page, setPage] = useKept("ReportSchedules.page", 1);
  const [search, setSearch] = useKept<Record<string, string>>("ReportSchedules.search", {});
  const [paused, setPaused] = useKept("ReportSchedules.paused", false);
  const [data, setData] = useState<Paged<Schedule> | null>(null);
  const [error, setError] = useState<unknown>(null);
  const query = useMemo(() => {
    const q = new URLSearchParams({ page: String(page) });
    if (paused) q.set("paused", "1");
    Object.entries(search).forEach(([k, v]) => v.trim() && q.set(k, v.trim()));
    return q.toString();
  }, [page, search, paused]);
  useEffect(() => {
    api<typeof data>(`v1/report-schedules/?${query}`).then(setData, setError);
  }, [query]);
  const open = (s: Schedule) => openTab(`#/report-schedules/${s.id}`);
  return (
    <section className="page">
      <PageHeader title="Report Schedules" sub="Reports mailed automatically: what goes, how often and to whom. Make one with “Schedule Email…” in a report's Actions menu." />
      <ErrorNote error={error} />
      <table className="list">
        <thead>
          <tr className="col-search no-print">
            {(["name", "report", "company", "", "", "send_to", "", "", "made_by"] as const).map((k, i) =>
              k ? (
                <th key={k}>
                  <input
                    type="search"
                    aria-label={`Search ${SEARCHES.find(([x]) => x === k)?.[1]}`}
                    placeholder={`Search ${SEARCHES.find(([x]) => x === k)?.[1]}`}
                    value={search[k] ?? ""}
                    onChange={(e) => {
                      setSearch({ ...search, [k]: e.target.value });
                      setPage(1);
                    }}
                  />
                </th>
              ) : (
                <th key={i} />
              ),
            )}
          </tr>
          <tr>
            <th>Schedule Name</th>
            <th>Report</th>
            <th>Company</th>
            <th>Period</th>
            <th>How Often</th>
            <th>Send To</th>
            <th>Next Mail</th>
            <th>Last Mail</th>
            <th>Made By</th>
          </tr>
        </thead>
        <tbody>
          {data?.results.map((s) => (
            <tr key={s.id} className={s.paused ? "inactive" : undefined}>
              <td>
                <a
                  href={`#/report-schedules/${s.id}`}
                  onClick={(e) => {
                    if (e.ctrlKey || e.metaKey) return;
                    e.preventDefault();
                    open(s);
                  }}
                >
                  {s.name}
                </a>
                {s.paused && <span className="small"> · Paused</span>}
              </td>
              <td>{s.report_title}</td>
              <td>{s.company_name}</td>
              <td>{s.period_label}</td>
              <td>{s.how_often}</td>
              <td>{s.send_to_text}</td>
              <td>{s.next_due_at ?? "—"}</td>
              <td>{s.last_sent_at ? <>{s.last_sent_at} <Status status={s.last_status} note={s.last_note} /></> : "—"}</td>
              <td>{s.made_by}</td>
            </tr>
          ))}
          {data && data.results.length === 0 && (
            <tr>
              <td colSpan={9} className="small">
                No schedules{paused ? "" : " running"}. Open a report and pick “Schedule Email…” in its Actions menu.
              </td>
            </tr>
          )}
        </tbody>
      </table>
      <Pager data={data} noun="schedules" onPage={setPage}>
        <label className="show-inactive">
          <input
            type="checkbox"
            checked={paused}
            onChange={(e) => {
              setPaused(e.target.checked);
              setPage(1);
            }}
          />{" "}
          Show Paused
        </label>
      </Pager>
    </section>
  );
}

function ScheduleView({ id }: { id: number }) {
  const [s, setS] = useState<(Schedule & { mails: Mail[] }) | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState(false);
  const [sure, setSure] = useState(false);
  const load = useCallback(() => api<Schedule & { mails: Mail[] }>(`v1/report-schedules/${id}/`).then(setS, setError), [id]);
  useEffect(() => {
    load();
  }, [load]);
  if (!s) return <section className="page">{error ? <ErrorNote error={error} /> : null}</section>;
  const act = (p: Promise<unknown>, done: string) => {
    setError(null);
    setNote("");
    p.then(() => {
      setNote(done);
      return load();
    }, setError);
  };
  const reportHref = s.company ? `#/companies/${s.company}/${s.page}` : "";
  return (
    <section className="page">
      <PageHeader
        title={s.name}
        crumbs={[{ label: "Report Schedules", href: "#/report-schedules" }]}
        sub={`${s.report_title} · ${s.company_name} · ${s.how_often}${s.paused ? " · Paused" : ""}`}
      />
      <ErrorNote error={error} />
      {note && <p className="small">{note}</p>}
      <div className="row">
        {reportHref && (
          <button type="button" className="link" onClick={() => openTab(reportHref)}>
            Open Report
          </button>
        )}
        <button type="button" className="link" onClick={() => act(api(`v1/report-schedules/${s.id}/test/`, {}), "Sent to you.")}>
          Send Now to Me
        </button>
        <button type="button" className="link" onClick={() => act(api(`v1/report-schedules/${s.id}/`, { paused: !s.paused }, "PUT"), s.paused ? "Running again." : "Paused.")}>
          {s.paused ? "Resume" : "Pause"}
        </button>
        <button type="button" className="link" onClick={() => setEditing(true)}>
          Edit
        </button>
        <button
          type="button"
          className="link danger"
          onClick={() => (sure ? api(`v1/report-schedules/${s.id}/`, undefined, "DELETE").then(() => goTo("#/report-schedules"), setError) : setSure(true))}
        >
          {sure ? "Remove for good?" : "Remove"}
        </button>
        <button type="button" className="secondary" onClick={() => closeThisTab(() => goTo("#/report-schedules"))}>
          Close
        </button>
      </div>
      <Section title="Schedule">
        <dl className="facts">
          <dt>Report</dt>
          <dd>{s.report_title}</dd>
          <dt>Company</dt>
          <dd>{s.company_name}</dd>
          <dt>Period</dt>
          <dd>{s.period_label}</dd>
          <dt>How Often</dt>
          <dd>{s.how_often}</dd>
          <dt>Send To</dt>
          <dd>{s.send_to.map((r) => r.label || r.email).join(", ")}</dd>
          <dt>Send From</dt>
          <dd>{s.send_from_name} mail account</dd>
          <dt>Attach As</dt>
          <dd>{ATTACH.find((a) => a.value === s.attach)?.label}</dd>
          <dt>Next Mail</dt>
          <dd>{s.next_due_at ?? "—"}</dd>
          <dt>Made By</dt>
          <dd>{s.made_by}</dd>
        </dl>
      </Section>
      <Section title="Mails Sent">
        {s.mails.length === 0 ? (
          <p className="small">None yet.</p>
        ) : (
          <table className="list">
            <thead>
              <tr>
                <th>Sent On</th>
                <th>Period</th>
                <th className="num">To</th>
                <th className="num">Rows</th>
                <th>Result</th>
              </tr>
            </thead>
            <tbody>
              {s.mails.map((m) => (
                <tr key={m.id}>
                  <td>{m.at}</td>
                  <td>{m.period}</td>
                  <td className="num">{m.to}</td>
                  <td className="num">{m.rows.toLocaleString("en-IN")}</td>
                  <td>
                    <Status status={m.status} note={m.note} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
      {editing && (
        <ScheduleDialog
          schedule={s}
          target={{ report: s.report, title: s.report_title, company: s.company, params: s.params, settings: Object.keys(s.params).length ? "Filters kept from the report" : "" }}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setNote("Saved.");
            load();
          }}
        />
      )}
    </section>
  );
}
