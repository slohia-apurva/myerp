import { FormEvent, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { closeThisTab } from "./Create";
import { Combobox } from "./Combobox";
import { FormPage } from "./Master";

/** Masters › Mail › Collection Schedule (Sidharth, 2026-12-19, preview collection-agent/3): the
 * Collection Agent's mails to customers with money due. Steps count from the due date of each
 * customer's oldest unpaid bill; one schedule for every company in the group, each mailing from
 * its own mailbox. Sent once a day by the scheduler (selling/collection_agent.py). */
type Step = { days: number; before: boolean; template: number | null };
type Schedule = {
  id: number;
  is_on: boolean;
  send_hour: number;
  skip_sundays: boolean;
  copy_salesman: boolean;
  min_due: string;
  repeat_days: number;
  repeat_max: number;
  repeat_template: number | null;
  call_broken_promise: boolean;
  call_after_final: boolean;
  call_after_final_days: number;
  call_over_limit: boolean;
  call_slow_payer: boolean;
  slow_payer_above: string;
  call_mail_failed: boolean;
  suggest_hold: boolean;
  hold_after_days: number;
  morning_list: boolean;
  morning_hour: number;
  last_morning_on: string | null;
  steps: Step[];
  templates: { id: number; name: string; is_default: boolean; is_active: boolean }[];
  example: { due: string; dates: { on: string; label: string }[] };
  last_run_on: string;
};
type Preview = {
  as_on: string;
  rows: { customer: number; name: string; step: string; template: string; oldest_due: string; late: number; bills: number; amount: string; to: string[] }[];
};

const ordinal = (n: number) => `${n}${n % 100 >= 11 && n % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[n % 10] ?? "th"}`;
const hourLabel = (h: number) => `${h % 12 === 0 ? 12 : h % 12}:00 ${h < 12 ? "am" : "pm"}`;
const HOURS = Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: hourLabel(h) }));
const SIDES = [
  { value: "before", label: "before" },
  { value: "after", label: "after" },
];
const rupees = (v: string) => Number(v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function CollectionSchedulePage({ session, companyId }: { session: SignedIn; companyId?: number }) {
  const canEdit = session.permissions.includes("masters.edit");
  const isOwner = session.user.is_owner;
  const [s, setS] = useState<Schedule | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState("");
  useEffect(() => {
    api<Schedule>("v1/collection-schedule/").then(setS, setError);
  }, []);
  if (!s)
    return (
      <section className="page">
        <PageHeader title="Collection Schedule" />
        {error ? <p className="error">{String((error as Error).message ?? error)}</p> : null}
      </section>
    );
  const set = (patch: Partial<Schedule>) => {
    setSaved("");
    setS({ ...s, ...patch });
  };
  const setStep = (i: number, patch: Partial<Step>) => set({ steps: s.steps.map((st, j) => (j === i ? { ...st, ...patch } : st)) });
  const defaultName = s.templates.find((t) => t.is_default)?.name;
  const templateOptions = (current: number | null) =>
    s.templates.filter((t) => t.is_active || t.id === current).map((t) => ({ value: String(t.id), label: t.is_active ? t.name : `${t.name} (disabled)` }));
  const empty = `Default${defaultName ? ` (${defaultName})` : ""}`;
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const out = await api<Schedule>("v1/collection-schedule/", s, "PUT");
      setS(out);
      setSaved(`Saved at ${new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}.`);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const num = (v: string) => Math.max(0, Math.min(365, Number(v.replace(/\D/g, "")) || 0));
  return (
    <FormPage
      title="Collection Schedule"
      sub="The Collection Agent: mails to customers with money due, by themselves. One schedule for every company in the group."
      formId="collection-schedule"
      onSubmit={save}
      onCancel={() => closeThisTab(() => (window.location.hash = "#/"))}
      busy={busy}
      error={error}
      readOnly={!canEdit}
      switches={
        <>
          <label className="check">
            <input type="checkbox" checked={s.is_on} disabled={!isOwner} onChange={(e) => set({ is_on: e.target.checked })} />
            Automatic Collection Mails On
          </label>
          <p className="small">Only the Owner may switch the mails on or off.{s.last_run_on ? ` Last run ${s.last_run_on}.` : ""}</p>
        </>
      }
      tips={
        <>
          <p className="fact-label">Who Gets It</p>
          <p className="small">The customer's contacts ticked "Accounts", else its main contact, with a copy to its salesman. Replies go to the salesman.</p>
          <p className="fact-label">Leave Out</p>
          <p className="small">A customer: tick "No Automatic Collection Mails" on its ledger (Salesman And Transport).</p>
          <p className="small">No mail account for the company, or no contact with an email: nothing is sent and the salesman (else Accounts) gets a bell notice.</p>
        </>
      }
      activity={<ChangeLog type="collection_schedule" id={s.id} stamp={JSON.stringify(s)} />}
    >
      {saved && <p className="use-note">{saved}</p>}
      <Section title="Steps">
        <table className="grid reminder-steps">
          <thead>
            <tr>
              <th>Step</th>
              <th>When</th>
              <th>Template</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {s.steps.map((st, i) => (
              <tr key={i}>
                <td className="nowrap">{ordinal(i + 1)} mail</td>
                <td>
                  <span className="inline-fields">
                    <input className="days" inputMode="numeric" aria-label={`Days, step ${i + 1}`} value={st.days} onChange={(e) => setStep(i, { days: num(e.target.value) })} />
                    days
                    <Combobox
                      ariaLabel={`Before or after, step ${i + 1}`}
                      value={st.before ? "before" : "after"}
                      options={SIDES}
                      onChange={(v) => setStep(i, { before: v === "before" })}
                    />
                    Due Date
                  </span>
                </td>
                <td>
                  <Combobox
                    ariaLabel={`Template, step ${i + 1}`}
                    value={st.template == null ? "" : String(st.template)}
                    empty={empty}
                    options={templateOptions(st.template)}
                    onChange={(v) => setStep(i, { template: v ? Number(v) : null })}
                  />
                </td>
                <td>
                  {s.steps.length > 1 && (
                    <button type="button" className="link danger" onClick={() => set({ steps: s.steps.filter((_, j) => j !== i) })}>
                      Remove
                    </button>
                  )}
                </td>
              </tr>
            ))}
            <tr>
              <td>
                <b>Then</b>
              </td>
              <td>
                <span className="inline-fields">
                  every
                  <input className="days" inputMode="numeric" aria-label="Then every (days)" value={s.repeat_days} onChange={(e) => set({ repeat_days: num(e.target.value) })} />
                  days, up to
                  <input className="days" inputMode="numeric" aria-label="Up to (more mails)" value={s.repeat_max} onChange={(e) => set({ repeat_max: Math.min(52, num(e.target.value)) })} />
                  more mails
                </span>
              </td>
              <td>
                <Combobox
                  ariaLabel="Then template"
                  value={s.repeat_template == null ? "" : String(s.repeat_template)}
                  empty={empty}
                  options={templateOptions(s.repeat_template)}
                  onChange={(v) => set({ repeat_template: v ? Number(v) : null })}
                />
              </td>
              <td />
            </tr>
          </tbody>
        </table>
        <div className="buttons">
          <button type="button" className="link" onClick={() => set({ steps: [...s.steps, { days: 7, before: false, template: null }] })}>
            Add Step
          </button>
        </div>
        <p className="small">
          Example for a customer whose oldest unpaid bill fell due on {s.example.due} (as last saved):{" "}
          {s.example.dates.map((d) => `${d.on} (${d.label.replace(" reminder", "")})`).join(", ")}, unless it is paid first. A customer gets at most one mail a day, listing
          all its bills due by then; when the oldest is paid the steps count again from the next one. A step missed (switched on late, mailbox down) is not sent later: only
          the latest one goes.
        </p>
      </Section>
      <Section title="Sending">
        <div className="item-fields">
          <label>
            Send At
            <Combobox ariaLabel="Send At" value={String(s.send_hour)} options={HOURS} onChange={(v) => set({ send_hour: Number(v) })} />
            <span className="small">Checked once a day.</span>
          </label>
          <label>
            Leave Out Due Below ₹
            <input inputMode="decimal" value={s.min_due} onChange={(e) => set({ min_due: e.target.value.replace(/[^\d.]/g, "") })} />
            <span className="small">After any advance the customer has with us.</span>
          </label>
          <div>
            <span className="fact-label">Copy To</span>
            <label className="check">
              <input type="checkbox" checked={s.copy_salesman} onChange={(e) => set({ copy_salesman: e.target.checked })} />
              The customer's salesman
            </label>
          </div>
          <div>
            <span className="fact-label">Skip Days</span>
            <label className="check">
              <input type="checkbox" checked={s.skip_sundays} onChange={(e) => set({ skip_sundays: e.target.checked })} />
              Sundays (send on Monday)
            </label>
          </div>
        </div>
      </Section>
      <Section title="Call Today When">
        <p className="small">These customers go on the "Call Today" list of Entry › Accounts › Collections, unless someone logged a call with them in the last 7 days.</p>
        <label className="check">
          <input type="checkbox" checked={s.call_broken_promise} onChange={(e) => set({ call_broken_promise: e.target.checked })} />
          A promise to pay was broken
        </label>
        <label className="check">
          <input type="checkbox" checked={s.call_after_final} onChange={(e) => set({ call_after_final: e.target.checked })} />
          Still unpaid{" "}
          <input
            className="inline-num"
            aria-label="Days after the final reminder"
            inputMode="numeric"
            value={s.call_after_final_days}
            onChange={(e) => set({ call_after_final_days: num(e.target.value) })}
          />{" "}
          days after the final reminder
        </label>
        <label className="check">
          <input type="checkbox" checked={s.call_over_limit} onChange={(e) => set({ call_over_limit: e.target.checked })} />
          Over its credit limit
        </label>
        <label className="check">
          <input type="checkbox" checked={s.call_slow_payer} onChange={(e) => set({ call_slow_payer: e.target.checked })} />
          Slow payer with more than ₹{" "}
          <input
            className="inline-num"
            aria-label="Slow payer overdue above"
            inputMode="decimal"
            value={s.slow_payer_above}
            onChange={(e) => set({ slow_payer_above: e.target.value.replace(/[^\d.]/g, "") })}
          />{" "}
          overdue
        </label>
        <label className="check">
          <input type="checkbox" checked={s.call_mail_failed} onChange={(e) => set({ call_mail_failed: e.target.checked })} />
          A reminder mail could not be sent
        </label>
      </Section>
      <Section title="Suggest Hold">
        <label className="check">
          <input type="checkbox" checked={s.suggest_hold} onChange={(e) => set({ suggest_hold: e.target.checked })} />
          Suggest putting a customer On Hold when a bill is{" "}
          <input
            className="inline-num"
            aria-label="Days past due"
            inputMode="numeric"
            value={s.hold_after_days}
            onChange={(e) => set({ hold_after_days: Math.max(1, num(e.target.value)) })}
          />{" "}
          days past due
        </label>
        <p className="small">
          The agent only suggests: the Owner gets a bell "Put … on hold?" and chooses "Hold" or "Not Now" on Collections. It uses the same On Hold as Party Verification (no new sales orders or invoices). "Not Now" asks again after 30 days if still unpaid.
        </p>
      </Section>
      <Section title="Salesman's Morning List">
        <label className="check">
          <input type="checkbox" checked={s.morning_list} onChange={(e) => set({ morning_list: e.target.checked })} />
          Mail each salesman their calls and promises due today
        </label>
        <div className="item-fields">
          <label>
            Send At
            <Combobox ariaLabel="Morning list at" value={String(s.morning_hour)} options={HOURS} onChange={(v) => set({ morning_hour: Number(v) })} />
            <span className="small">Working days{s.skip_sundays ? " (not Sundays)" : ""}.{s.last_morning_on ? ` Last sent ${s.last_morning_on}.` : ""}</span>
          </label>
        </div>
        <p className="small">One mail and a bell per salesman: "Please call" (the Call Today customers, with contact and why), "Promised today", and what the agent mailed yesterday. Customers with no salesman go to Accounts. Sent even while the automatic customer mails are off.</p>
      </Section>
      {companyId ? <WouldSend companyId={companyId} stamp={JSON.stringify(s.steps) + s.min_due + s.repeat_days} /> : null}
    </FormPage>
  );
}

/** "If Switched On Today": what the agent would mail today for the company picked at the top,
 * so the steps can be checked before the mails are switched on. Nothing is sent. */
function WouldSend({ companyId, stamp }: { companyId: number; stamp: string }) {
  const [data, setData] = useState<Preview | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    setError("");
    api<Preview>(`v1/companies/${companyId}/collection-schedule/preview/`).then(setData, setError);
  }, [companyId, stamp]);
  return (
    <Section title="If Switched On Today">
      {error ? (
        <p className="small">The list could not be loaded.</p>
      ) : !data ? (
        <p className="small">Loading…</p>
      ) : data.rows.length === 0 ? (
        <p className="small">No customer of this company would get a mail today ({data.as_on}).</p>
      ) : (
        <>
          <p className="small">
            {data.rows.length} customer{data.rows.length === 1 ? "" : "s"} of the company picked at the top would get a mail today ({data.as_on}), as last saved. Nothing is sent
            from here.
          </p>
          <table className="grid">
            <thead>
              <tr>
                <th>Customer</th>
                <th>Mail</th>
                <th>Oldest Due</th>
                <th className="num">Days Late</th>
                <th className="num">Bills</th>
                <th className="num">To Pay ₹</th>
                <th>To</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.customer}>
                  <td>
                    <a href={`#/companies/${companyId}/ledgers?open=${r.customer}`}>{r.name}</a>
                  </td>
                  <td>
                    {r.template}
                    <span className="small"> · {r.step.replace("reminder", "mail")}</span>
                  </td>
                  <td className="nowrap">{r.oldest_due}</td>
                  <td className="num">{r.late || ""}</td>
                  <td className="num">{r.bills}</td>
                  <td className="num">{rupees(r.amount)}</td>
                  <td>{r.to.length ? r.to.join(", ") : <span className="pill bad">No email</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Section>
  );
}
