import { useEffect, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { SidePanel, SideRows } from "./Master";

/** The customer's "Customer Item Stock Report" (Sidharth, 2026-12-05, mockups/customer-stock-report):
 * the stock of every item marked with them, grouped by Item Group, mailed daily, weekly or monthly
 * from one company's mailbox, one mail for the whole group. */
type Settings = {
  enabled: boolean;
  frequency: "daily" | "weekly" | "monthly";
  weekday: number;
  month_day: number;
  hour: number;
  send_to: string[];
  send_from: number | null;
  send_from_name: string | null;
  last_sent_at: string | null;
  last_error: string;
  contacts: { name: string; email: string }[];
  companies: { id: number; name: string; mail_ready: boolean }[];
  item_count: number;
};

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const FREQUENCIES = [
  { value: "daily", label: "Daily" },
  { value: "weekly", label: "Weekly" },
  { value: "monthly", label: "Monthly" },
];
const hourLabel = (h: number) => `${h % 12 === 0 ? 12 : h % 12}:00 ${h < 12 ? "AM" : "PM"}`;
const nth = (d: number) => `${d}${d % 10 === 1 && d !== 11 ? "st" : d % 10 === 2 && d !== 12 ? "nd" : d % 10 === 3 && d !== 13 ? "rd" : "th"}`;

export function scheduleText(s: Pick<Settings, "frequency" | "weekday" | "month_day" | "hour">): string {
  const time = hourLabel(s.hour);
  if (s.frequency === "weekly") return `Weekly, ${DAYS[s.weekday]} ${time}`;
  if (s.frequency === "monthly") return `Monthly, ${nth(s.month_day)} ${time}`;
  return `Daily, ${time}`;
}

const stamp = (iso: string) =>
  new Date(iso).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" });

function save(path: string) {
  const a = document.createElement("a");
  a.href = `/api/${path}`;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export function CustomerStockReportBox({ partyId, canEdit }: { partyId: number; canEdit: boolean }) {
  const [s, setS] = useState<Settings | null>(null);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const link = `v1/parties/${partyId}/stock-report/`;
  useEffect(() => {
    setS(null);
    setDraft(null);
    setNote("");
    setError(null);
    api<Settings>(link).then(setS, setError);
  }, [link]);
  if (!s) return error ? <SidePanel title="Customer Item Stock Report"><ErrorNote error={error} /></SidePanel> : null;

  const put = () => {
    if (!draft) return;
    setBusy(true);
    setError(null);
    const { enabled, frequency, weekday, month_day, hour, send_to, send_from } = draft;
    api<Settings>(link, { enabled, frequency, weekday, month_day, hour, send_to, send_from }, "PUT")
      .then((got) => {
        setS(got);
        setDraft(null);
        setNote("Saved.");
      }, setError)
      .finally(() => setBusy(false));
  };
  const sendNow = () => {
    setBusy(true);
    setError(null);
    setNote("");
    api<Settings>(`${link}send/`, {}, "POST")
      .then((got) => {
        setS(got);
        setNote("Sent.");
      })
      .catch((e) => {
        setError(e);
        api<Settings>(link).then(setS, () => undefined);
      })
      .finally(() => setBusy(false));
  };
  const actions = (
    <div className="side-buttons">
      <button type="button" className="link" onClick={() => save(`${link}pdf/`)}>
        Preview Report
      </button>
      <button type="button" className="link" onClick={() => save(`${link}xlsx/`)}>
        Excel
      </button>
      {canEdit && s.enabled && (
        <button type="button" className="link" disabled={busy} onClick={sendNow}>
          Send Now
        </button>
      )}
      {canEdit && (
        <button type="button" className="link" onClick={() => { setDraft({ ...s }); setNote(""); }}>
          {s.enabled ? "Edit" : "Set Up"}
        </button>
      )}
    </div>
  );

  if (!draft)
    return (
      <SidePanel title="Customer Item Stock Report">
        <SideRows
          rows={[
            ["Send By Email", s.enabled ? "Yes" : "No"],
            ["How Often", s.enabled ? scheduleText(s) : ""],
            ["Send To", s.enabled ? s.send_to.join(", ") : ""],
            ["Send From", s.enabled ? s.send_from_name ?? "" : ""],
            ["Items Marked", `${s.item_count} ${s.item_count === 1 ? "item" : "items"}`],
            ["Last Sent", s.last_sent_at ? stamp(s.last_sent_at) : ""],
            ["Last Failed", s.last_error],
          ]}
        />
        <p className="small">Lists every item marked with this customer: white-label packs ("Stock Report Customer" on the item) and their "Customer Provided" goods.</p>
        {note && <p className="small">{note}</p>}
        <ErrorNote error={error} />
        {actions}
      </SidePanel>
    );

  const d = draft;
  const set = (patch: Partial<Settings>) => setDraft({ ...d, ...patch });
  const fromCompany = s.companies.find((c) => c.id === d.send_from);
  return (
    <SidePanel title="Customer Item Stock Report">
      <label className="check">
        <input type="checkbox" checked={d.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> Send Stock Report by email
      </label>
      <label>
        How Often
        <Combobox value={d.frequency} onChange={(v) => set({ frequency: (v || "daily") as Settings["frequency"] })} options={FREQUENCIES} />
      </label>
      {d.frequency === "weekly" && (
        <label>
          Day
          <Combobox value={String(d.weekday)} onChange={(v) => set({ weekday: Number(v || 0) })} options={DAYS.map((label, i) => ({ value: String(i), label }))} />
        </label>
      )}
      {d.frequency === "monthly" && (
        <label>
          Date
          <Combobox
            value={String(d.month_day)}
            onChange={(v) => set({ month_day: Number(v || 1) })}
            options={Array.from({ length: 28 }, (_, i) => ({ value: String(i + 1), label: nth(i + 1) }))}
          />
        </label>
      )}
      <label>
        Time
        <Combobox value={String(d.hour)} onChange={(v) => set({ hour: Number(v || 9) })} options={Array.from({ length: 24 }, (_, h) => ({ value: String(h), label: hourLabel(h) }))} />
      </label>
      <fieldset>
        <legend>Send To</legend>
        {s.contacts.length === 0 ? (
          <p className="small">No contact of this party has an email. Add one on the party's "Contacts" first.</p>
        ) : (
          s.contacts.map((c) => (
            <label key={c.email} className="check">
              <input
                type="checkbox"
                checked={d.send_to.some((e) => e.toLowerCase() === c.email.toLowerCase())}
                onChange={(e) =>
                  set({ send_to: e.target.checked ? [...d.send_to, c.email] : d.send_to.filter((x) => x.toLowerCase() !== c.email.toLowerCase()) })
                }
              />{" "}
              {c.name} · {c.email}
            </label>
          ))
        )}
      </fieldset>
      <label>
        Send From
        <Combobox
          value={d.send_from == null ? "" : String(d.send_from)}
          onChange={(v) => set({ send_from: v ? Number(v) : null })}
          empty="Not picked"
          options={s.companies.map((c) => ({ value: String(c.id), label: c.name, hint: c.mail_ready ? undefined : "mail account not set up" }))}
        />
        <span className="small">
          The company whose mail account sends it. One mail for the whole group: the stock of every group company together.
          {fromCompany && !fromCompany.mail_ready && " This company's mail account is not set up yet."}
        </span>
      </label>
      <ErrorNote error={error} />
      <p>
        <button type="button" disabled={busy} onClick={put}>
          Save
        </button>{" "}
        <button type="button" className="secondary" onClick={() => { setDraft(null); setError(null); }}>
          Cancel
        </button>
      </p>
    </SidePanel>
  );
}
