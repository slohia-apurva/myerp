import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, upload, API_ROOT } from "./api";
import { Field, Fields, PageHeader, Section } from "./Brand";
import { ColumnSearch } from "./ColumnSearch";
import { useColumns } from "./Columns";
import { Combobox } from "./Combobox";
import { ErrorNote, useOpenParam } from "./ErrorNote";
import { ActionsMenu, usePrintMenu, type PrintSheet } from "./Exchange";
import { useKept } from "./Keep";
import { openTab } from "./Master";
import { Pager, type Paged } from "./Pager";
import { useServerSearch, type ReportColumn } from "./PurchaseReports";
import { dmy } from "./Reports";

/** Masters › Accounts › Party Verification (Sidharth, 2026-12-03, preview mockups/party-verification/1):
 * each customer and supplier is mailed its own details in Excel to confirm or correct, reminded, then
 * called, then put on hold until it is verified. Served by core/party_verification.py. */

type Row = {
  id: number;
  name: string;
  ledger: number | null;
  customer_number: string;
  vendor_number: string;
  gstin: string;
  gst_type: string;
  type: string;
  send_to: string[];
  status: string;
  status_label: string;
  sent_at: string | null;
  reminders: number;
  replied_at: string | null;
  failed: string;
  last_note: string;
  /** Some contact has an email. */
  has_email: boolean;
  /** A supplier has a bank account (null for a customer, who needs none). */
  has_bank: boolean | null;
};
type Settings = {
  remind_first: number;
  remind_second: number;
  to_call_days: number;
  auto_hold: boolean;
  hold_days: number;
  reverify_months: number | null;
  per_hour: number;
};
type Listing = Paged<Row> & {
  company_name: string;
  mail_ready: boolean;
  counts: Record<string, number>;
  settings: Settings;
  can_edit: boolean;
  is_owner: boolean;
};
type Returned = { file: string; party: string; party_id: number | null; outcome: "verified" | "to_check" | "skipped"; why: string };
type Note = {
  at: string;
  by: string;
  kind: string;
  kind_label: string;
  text: string;
};
type Detail = Row & { notes: Note[] };

const STATUSES = [
  { value: "not_sent", label: "Not Sent" },
  { value: "queued", label: "Queued To Send" },
  { value: "sent", label: "Sent, Waiting" },
  { value: "replied", label: "Replied, To Check" },
  { value: "to_call", label: "No Reply, To Call" },
  { value: "verified", label: "Verified" },
  { value: "on_hold", label: "On Hold" },
];
const PILL: Record<string, string> = {
  sent: "info",
  queued: "info",
  replied: "warn",
  to_call: "probable",
  verified: "on",
  on_hold: "bad",
};
const TILES = [
  ["all", "All Parties", ""],
  ["not_sent", "Not Sent Yet", ""],
  ["sent", "Sent, Waiting For Reply", ""],
  ["replied", "Replied, To Check", "warn"],
  ["to_call", "No Reply, To Call", "warn"],
  ["verified", "Verified", "ok"],
  ["on_hold", "On Hold", "bad"],
];
const n = (v: number) => v.toLocaleString("en-IN");
const when = (iso: string) => {
  const d = new Date(iso);
  return `${dmy(d.toLocaleDateString("en-CA"))} ${d.toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit", hour12: true }).toLowerCase()}`;
};
const localDate = (iso: string | null) => (iso ? dmy(new Date(iso).toLocaleDateString("en-CA")) : "");

function StatusPill({ row }: { row: Row }) {
  return (
    <>
      <span className={`pill ${PILL[row.status] ?? ""}`}>{row.status_label}</span>
      {row.failed && <div className="small error">Not sent: {row.failed}</div>}
    </>
  );
}

export function PartyVerificationPage({ companyId }: { companyId: number }) {
  const [page, setPage] = useKept("PartyVerification.page", 1);
  const [show, setShow] = useKept("PartyVerification.show", "");
  // Every supplier has an email and a bank account (Sidharth, 2026-12-08): those missing either.
  const [missing, setMissing] = useKept("PartyVerification.missing", false);
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<unknown>("");
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState("");
  const [results, setResults] = useState<Returned[] | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const [open, setOpen] = useState<number | null>(null);
  // "Mark Verified…" on an On Hold banner opens the party's calls and notes here.
  const [openParam, opened] = useOpenParam();
  useEffect(() => {
    if (openParam === null) return;
    setOpen(openParam);
    opened();
  }, [openParam, opened]);
  const [reload, setReload] = useState(0);

  const all: ReportColumn<Row>[] = useMemo(
    () => [
      {
        key: "party",
        label: "Party",
        fixed: true,
        search: "party",
        cell: (r) => (
          <>
            {r.ledger ? <a href={`#/companies/${companyId}/ledgers?open=${r.ledger}`}>{r.name}</a> : r.name}
            <div className="small">{[r.customer_number, r.vendor_number, r.gstin || r.gst_type].filter(Boolean).join(" · ")}</div>
          </>
        ),
        text: (r) => [r.name, r.customer_number, r.vendor_number, r.gstin].filter(Boolean).join(" · "),
      },
      {
        key: "type",
        label: "Type",
        standard: true,
        sort: false,
        cell: (r) => r.type,
        text: (r) => r.type,
      },
      {
        key: "send_to",
        label: "Send To",
        standard: true,
        search: "send_to",
        sort: false,
        cell: (r) => (r.send_to.length ? r.send_to.join(", ") : <span className="small">No email</span>),
        text: (r) => r.send_to.join(", ") || "No email",
      },
      {
        key: "has_email",
        label: "Email",
        standard: true,
        sort: false,
        cell: (r) => (r.has_email ? <span className="pill on">✓</span> : <span className="pill warn">Missing</span>),
        text: (r) => (r.has_email ? "Yes" : "Missing"),
      },
      {
        key: "has_bank",
        label: "Bank Details",
        standard: true,
        sort: false,
        cell: (r) => (r.has_bank === null ? "" : r.has_bank ? <span className="pill on">✓</span> : <span className="pill bad">Missing</span>),
        text: (r) => (r.has_bank === null ? "" : r.has_bank ? "Yes" : "Missing"),
      },
      {
        key: "status",
        label: "Status",
        standard: true,
        search: "status",
        nowrap: true,
        cell: (r) => <StatusPill row={r} />,
        text: (r) => r.status_label,
      },
      {
        key: "sent_at",
        label: "Sent On",
        standard: true,
        nowrap: true,
        cell: (r) => localDate(r.sent_at),
        text: (r) => localDate(r.sent_at),
      },
      {
        key: "reminders",
        label: "Reminders",
        standard: true,
        num: true,
        sort: false,
        cell: (r) => (r.sent_at ? r.reminders : ""),
        text: (r) => (r.sent_at ? String(r.reminders) : ""),
      },
      {
        key: "replied_at",
        label: "Reply",
        standard: true,
        nowrap: true,
        cell: (r) => localDate(r.replied_at),
        text: (r) => localDate(r.replied_at),
      },
      {
        key: "note",
        label: "Last Note",
        standard: true,
        search: "note",
        sort: false,
        cell: (r) => <span className="small">{r.last_note}</span>,
        text: (r) => r.last_note,
      },
    ],
    [companyId],
  );
  const columns = useColumns<Row>("party-verification", all);
  const shown = columns.shown as ReportColumn<Row>[];
  const { searches, onSearch } = useServerSearch("PartyVerification", shown, setPage);
  // The tick column comes first and has no search box.
  const searchColumns = useCallback((values: string[]) => onSearch(values.slice(1)), [onSearch]);

  const filters = useMemo(() => {
    const q = new URLSearchParams();
    if (show) q.set("show", show);
    if (missing) q.set("missing", "1");
    if (columns.sort) q.set("sort", columns.sort);
    Object.entries(searches).forEach(([k, v]) => v && q.set(k, v));
    return q.toString();
  }, [show, missing, columns.sort, searches]);
  const base = `v1/companies/${companyId}/party-verification/`;
  useEffect(() => {
    setError("");
    api<Listing>(`${base}?${filters}&page=${page}`).then(setData, setError);
  }, [base, filters, page, reload]);

  const title = "Party Verification";
  const load = useCallback(async (): Promise<PrintSheet["sheets"]> => {
    const d = await api<Listing>(`${base}?${filters}&page=all`);
    return [
      {
        title,
        columns: shown.map((c) => c.label),
        rows: d.results.map((r) => shown.map((c) => c.text(r))),
        right: shown.map((c) => !!c.num),
      },
    ];
  }, [base, filters, shown]);
  const printing = usePrintMenu({
    title,
    scope: data?.company_name ?? "",
    load,
  });

  const send = async (body: { parties?: number[]; all_not_sent?: boolean }) => {
    setBusy(true);
    setError("");
    setDone("");
    try {
      const r = await api<{
        sent: number;
        queued: number;
        failed: { party: string; why: string }[];
      }>(`${base}send/`, body);
      const parts = [`${n(r.sent)} sent`];
      if (r.queued) parts.push(`${n(r.queued)} queued, going out at up to ${n(data?.settings.per_hour ?? 200)} an hour`);
      if (r.failed.length)
        parts.push(
          `${n(r.failed.length)} not sent (${r.failed
            .slice(0, 3)
            .map((f) => `${f.party}: ${f.why}`)
            .join("; ")}${r.failed.length > 3 ? "; …" : ""})`,
        );
      setDone(`${parts.join(", ")}.`);
      setTicked(new Set());
      setReload((x) => x + 1);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };

  const counts = data?.counts ?? {};
  const canEdit = !!data?.can_edit;
  const rows = data?.results ?? [];
  const allTicked = rows.length > 0 && rows.every((r) => ticked.has(r.id));
  const tick = (id: number, on: boolean) =>
    setTicked((t) => {
      const next = new Set(t);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  const takeFiles = async (files: FileList | null) => {
    if (!files?.length) return;
    const form = new FormData();
    Array.from(files).forEach((f) => form.append("files", f));
    setBusy(true);
    setError("");
    setResults(null);
    try {
      setResults((await upload<{ results: Returned[] }>(`${base}replies/`, form)).results);
      setReload((x) => x + 1);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      if (picker.current) picker.current.value = "";
    }
  };
  const sendMenu = canEdit ? (
    <ActionsMenu
      label="Send Verification Email"
      main
      disabled={busy || !data?.mail_ready}
      title={data?.mail_ready ? undefined : "The company's mail account is not set up"}
      items={[
        {
          label: "Send To Ticked Parties",
          detail: ticked.size ? n(ticked.size) : undefined,
          disabled: !ticked.size,
          onClick: () => send({ parties: [...ticked] }),
        },
        {
          label: "Send To All Not Sent Yet",
          detail: n(counts.not_sent ?? 0),
          disabled: !counts.not_sent,
          onClick: () => send({ all_not_sent: true }),
        },
      ]}
    />
  ) : null;

  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${data?.company_name ?? ""}: each customer and supplier gets its own details in Excel by email, confirms or corrects them, and sends the file back.`}
        actions={
          <>
            {sendMenu}
            {canEdit && (
              <button type="button" disabled={busy} onClick={() => picker.current?.click()}>
                Upload Returned Files…
              </button>
            )}
            {printing.menu([columns.item, ...printing.items])}
          </>
        }
      />
      {printing.panel}
      {columns.panel}
      <input ref={picker} type="file" multiple accept=".xlsx" hidden onChange={(e) => takeFiles(e.target.files)} />
      {results && (
        <Section title="Returned Files Read">
          <table className="report">
            <thead>
              <tr>
                <th>File</th>
                <th>Party</th>
                <th>Result</th>
                <th className="no-print" />
              </tr>
            </thead>
            <tbody>
              {results.map((x, i) => (
                <tr key={i}>
                  <td>{x.file}</td>
                  <td>{x.party || "—"}</td>
                  <td className={x.outcome === "skipped" ? "error" : undefined}>
                    {x.outcome === "verified" ? "Verified" : x.outcome === "to_check" ? "To check" : "Skipped"}
                    {x.why ? `: ${x.why}` : ""}
                  </td>
                  <td className="no-print">
                    {x.outcome === "to_check" && x.party_id && (
                      <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/party-verification/${x.party_id}`)}>
                        Check Reply
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small">Save the files from the replies in the mailbox, then choose them all at once. Each file finds its party by a hidden code, even if renamed.</p>
        </Section>
      )}
      {data && !data.mail_ready && (
        <p className="error">
          The company's mail account is not set up, so nothing can be sent yet. An Owner sets it on the <a href={`#/companies/${companyId}`}>company screen</a>, under "Mail Account".
        </p>
      )}
      <ErrorNote error={error} />
      {done && (
        <p className="ok-note" role="status">
          {done}
        </p>
      )}
      <Section title="Where Parties Stand">
        <div className="stats">
          {TILES.map(([key, label, tone]) => (
            <div className="stat" key={key}>
              <span className="stat-label">{label}</span>
              <span className={`stat-value ${tone}`}>{n(counts[key] ?? 0)}</span>
            </div>
          ))}
        </div>
        <div className="row report-filters narrow">
          <label>
            Show Only
            <Combobox
              ariaLabel="Show Only"
              options={STATUSES}
              value={show}
              empty="All parties"
              onChange={(v) => {
                setShow(v);
                setPage(1);
              }}
            />
          </label>
          <label className="check">
            <input
              type="checkbox"
              checked={missing}
              onChange={(e) => {
                setMissing(e.target.checked);
                setPage(1);
              }}
            />
            Missing Bank Or Email Only
          </label>
        </div>
      </Section>
      <div className="report-scroll">
        <table className="report pick" data-title={title}>
          <thead>
            <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={searchColumns} />
            <tr>
              <th className="no-print" data-no-search="">
                {canEdit && <input type="checkbox" aria-label="Tick every party on this page" checked={allTicked} onChange={(e) => rows.forEach((r) => tick(r.id, e.target.checked))} />}
              </th>
              {shown.map((c) => (
                <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                  {columns.heading(c)}
                </th>
              ))}
              <th className="no-print" />
            </tr>
          </thead>
          <tbody>
            {data && rows.length === 0 && (
              <tr>
                <td colSpan={shown.length + 2} className="small">
                  {Object.values(searches).some(Boolean) || show || missing ? "Nothing matches." : "This company has no customers or suppliers yet."}
                </td>
              </tr>
            )}
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="no-print">{canEdit && <input type="checkbox" aria-label={`Tick ${r.name}`} checked={ticked.has(r.id)} onChange={(e) => tick(r.id, e.target.checked)} />}</td>
                {shown.map((c) => (
                  <td key={c.key} className={c.num ? "num" : c.nowrap ? "nowrap" : undefined}>
                    {c.cell(r)}
                  </td>
                ))}
                <td className="no-print">
                  {r.status === "replied" ? (
                    <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/party-verification/${r.id}`)}>
                      Check Reply
                    </button>
                  ) : (
                    <button type="button" className="link" onClick={() => setOpen(r.id)}>
                      Open
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Pager data={data} noun="parties" onPage={setPage} />
      {data && <SettingsBox settings={data.settings} owner={data.is_owner} onSaved={() => setReload((x) => x + 1)} />}
      <p className="small no-print">
        The mail goes from the company's own mailbox to the party's contacts ticked "Accounting", else its primary contact; its wording is the "Party Verification" mail template. A party with no email
        address goes straight to "No Reply, To Call". Statuses are shared by every company: a party verified once is verified for all. "Open" on a line shows its calls and notes, sends its mail on its
        own, and downloads its Excel file to send another way.
      </p>
      {open !== null && (
        <NotesPopup
          path={`${base}${open}/`}
          canEdit={canEdit}
          owner={!!data?.is_owner}
          canSend={canEdit && !!data?.mail_ready && !busy}
          onSend={(id) => send({ parties: [id] })}
          onExcel={(id) => openTab(`${API_ROOT}/${base}${id}/sheet/?download=1`)}
          onClose={(changed) => {
            setOpen(null);
            if (changed) setReload((x) => x + 1);
          }}
        />
      )}
    </section>
  );
}

/** The rules for chasing parties that have not replied; only an Owner changes them. */
function SettingsBox(props: { settings: Settings; owner: boolean; onSaved: () => void }) {
  const [s, setS] = useState(props.settings);
  const [error, setError] = useState<unknown>("");
  const [saved, setSaved] = useState(false);
  useEffect(() => setS(props.settings), [props.settings]);
  const num = (key: keyof Settings, label: string, hint?: string) => (
    <Field name={label} short hint={hint}>
      <input
        className="num"
        type="number"
        min={1}
        value={s[key] === null ? "" : String(s[key])}
        disabled={!props.owner}
        onChange={(e) => {
          setSaved(false);
          setS({
            ...s,
            [key]: e.target.value === "" ? null : Number(e.target.value),
          });
        }}
      />
    </Field>
  );
  const save = async () => {
    setError("");
    try {
      setS(await api<Settings>("v1/party-verification-settings/", s, "PUT"));
      setSaved(true);
      props.onSaved();
    } catch (e) {
      setError(e);
    }
  };
  return (
    <Section title="Verification Settings">
      <Fields>
        {num("remind_first", "1st Reminder", "Days after the first mail.")}
        {num("remind_second", "2nd Reminder", "Days after the first mail.")}
        {num("to_call_days", "To Call After", 'Days after the first mail before the party moves to "No Reply, To Call".')}
        {num("hold_days", "On Hold After", "Days after the first mail before the party is put on hold.")}
        {num("reverify_months", "Verify Again", "Months after which a verified party is asked again; leave empty for never.")}
        {num("per_hour", "Mails An Hour", "The most verification mails sent in one hour.")}
        <Field name="Hold By Itself" hint="Untick to put parties on hold only by hand.">
          <span className="check">
            <input
              type="checkbox"
              checked={s.auto_hold}
              disabled={!props.owner}
              onChange={(e) => {
                setSaved(false);
                setS({ ...s, auto_hold: e.target.checked });
              }}
            />
            Yes
          </span>
        </Field>
      </Fields>
      <ErrorNote error={error} />
      {props.owner ? (
        <div className="buttons">
          <button type="button" onClick={save}>
            Save
          </button>
          {saved && <span className="small">Saved.</span>}
        </div>
      ) : (
        <p className="small">Only an Owner changes these. Days count from the first mail; reminders go between 9 am and 7 pm. Leave "Verify Again Every" empty for never.</p>
      )}
    </Section>
  );
}

const MARKS = [
  { value: "verified", label: "Verified" },
  { value: "to_call", label: "No Reply, To Call" },
  { value: "on_hold", label: "On Hold" },
];

/** A party's calls and notes, newest first, and a form to add one (and change its status). */
function NotesPopup(props: {
  path: string;
  canEdit: boolean;
  owner: boolean;
  canSend: boolean;
  onSend: (id: number) => Promise<void>;
  onExcel: (id: number) => void;
  onClose: (changed: boolean) => void;
}) {
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<unknown>("");
  const [kind, setKind] = useState("call");
  const [spokeTo, setSpokeTo] = useState("");
  const [phone, setPhone] = useState("");
  const [text, setText] = useState("");
  const [mark, setMark] = useState("");
  const [changed, setChanged] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<Detail>(props.path).then(setD, setError);
  }, [props.path]);
  const held = d?.status === "on_hold";
  // Only an Owner puts a party on hold or takes it off hold.
  const marks = MARKS.filter((m) => m.value !== d?.status && (props.owner || (m.value !== "on_hold" && !held)));
  const save = async () => {
    setBusy(true);
    setError("");
    try {
      setD(
        await api<Detail>(props.path, {
          kind,
          spoke_to: spokeTo,
          phone,
          text,
          mark,
        }),
      );
      setChanged(true);
      setSpokeTo("");
      setPhone("");
      setText("");
      setMark("");
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="popup-back" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && props.onClose(changed)}>
      <div className="popup" role="dialog" aria-modal="true" aria-label="Calls And Notes">
        <h3>Calls And Notes{d ? `: ${d.name}` : ""}</h3>
        {d && (
          <>
            <p>
              <span className={`pill ${PILL[d.status] ?? ""}`}>{d.status_label}</span> <span className="small">{d.send_to.join(", ") || "No email"}</span>
            </p>
            <p className="buttons">
              {props.canSend && d.status !== "verified" && d.status !== "queued" && d.send_to.length > 0 && (
                <button
                  type="button"
                  className="link"
                  onClick={async () => {
                    await props.onSend(d.id);
                    setChanged(true);
                    api<Detail>(props.path).then(setD, setError);
                  }}
                >
                  {d.status === "sent" ? "Send Reminder Now" : d.sent_at ? "Send Again" : "Send Verification Email"}
                </button>
              )}
              <button type="button" className="link" onClick={() => props.onExcel(d.id)}>
                Download Excel
              </button>
            </p>
          </>
        )}
        {props.canEdit && d && (
          <>
            <Fields one>
              <Field name="Kind" short>
                <Combobox
                  ariaLabel="Kind"
                  options={[
                    { value: "call", label: "Call" },
                    { value: "note", label: "Note" },
                  ]}
                  value={kind}
                  onChange={(v) => setKind(v || "call")}
                />
              </Field>
              {kind === "call" && (
                <>
                  <Field name="Spoke To" required>
                    <input value={spokeTo} onChange={(e) => setSpokeTo(e.target.value)} placeholder="e.g. Mr Rakesh Gupta, owner" autoFocus />
                  </Field>
                  <Field name="Phone" short>
                    <input value={phone} onChange={(e) => setPhone(e.target.value)} />
                  </Field>
                </>
              )}
              <Field name="What Was Said" top hint="What was confirmed or changed. Change the details themselves on the party's ledger.">
                <textarea rows={3} value={text} onChange={(e) => setText(e.target.value)} />
              </Field>
              <Field name="New Status">
                <Combobox ariaLabel="Change Status To" options={marks} value={mark} empty="Keep as it is" onChange={setMark} />
              </Field>
            </Fields>
            {held && !props.owner && <p className="small">This party is on hold: only an Owner can mark it verified or take it off hold.</p>}
          </>
        )}
        <ErrorNote error={error} />
        <div className="popup-actions">
          <button type="button" className="link" onClick={() => props.onClose(changed)}>
            Close
          </button>
          {props.canEdit && (
            <button type="button" disabled={busy || !d || (!text.trim() && !mark)} onClick={save}>
              {mark === "verified" ? "Save And Mark Verified" : "Save"}
            </button>
          )}
        </div>
        {d && d.notes.length > 0 && (
          <table className="report">
            <thead>
              <tr>
                <th>When</th>
                <th>By</th>
                <th>Note</th>
              </tr>
            </thead>
            <tbody>
              {d.notes.map((x, i) => (
                <tr key={i}>
                  <td className="nowrap small">{when(x.at)}</td>
                  <td className="small">{x.by}</td>
                  <td>{x.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
