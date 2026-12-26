import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn, API_ROOT } from "./api";
import { DocSide, keptDraft } from "./Attachments";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate, money } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { LedgerPosting } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { Connections } from "./Connections";
import { FoldAllBoxes } from "./FoldAll";

/** Entry › Accounts › Contra Entry (Sidharth, 2026-12-25, previews mockups/accounts-layout/6 and 8):
 * money moved between our own bank and cash ledgers: cash deposited, cash withdrawn, one bank account
 * to another. Dr "To", Cr "From"; only bank and cash ledgers are offered and they must differ; cash
 * going out may not take the cash ledger below zero. Drafts by anyone with accounts rights, Submit
 * and Cancel by the Owner. Served by posting/contra.py; the print is posting/contra_pdf.py. */

type Contra = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  entry_date: string;
  mode: string;
  mode_label: string;
  from_ledger: number;
  from_name: string;
  to_ledger: number;
  to_name: string;
  bank: string;
  amount: string;
  reference: string;
  narration: string;
  branch_name: string;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
};
type Ledger = { id: number; name: string; cash: boolean; bank: string; balance: string };
type Setup = { ledgers: Ledger[]; modes: { value: string; label: string }[] };

const base = (companyId: number) => `#/companies/${companyId}/contra-entries`;
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const today = () => new Date().toISOString().slice(0, 10);
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const signedBalance = (v: string) => (Number(v) < 0 ? `₹${money(-Number(v))} Cr` : `₹${money(v)} Dr`);
/** "Print ▾": the Contra Voucher as a PDF made on the server, in the one print tab or downloaded. */
const pdf = (id: number, download = false) => openTab(`${API_ROOT}/v1/contra-entries/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Contra Voucher", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function ContraEntriesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const canCreate = session.user.is_owner || session.permissions.includes("accounts.create");
  const isOwner = session.user.is_owner;
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && canCreate) return <FormTab companyId={companyId} form={form} canSubmit={isOwner} />;
  if (view > 0) return <ContraView companyId={companyId} id={view} canCreate={canCreate} isOwner={isOwner} />;
  return <ContraList companyId={companyId} canCreate={canCreate} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Contra>[] = [
  { key: "number", label: "Contra No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.entry_date)} ${showDate(r.entry_date)}`, cell: (r) => dmy(r.entry_date) },
  { key: "mode", label: "Mode", standard: true, text: (r) => r.mode_label, cell: (r) => r.mode_label },
  { key: "from", label: "From", standard: true, text: (r) => r.from_name, cell: (r) => r.from_name },
  { key: "to", label: "To", standard: true, text: (r) => r.to_name, cell: (r) => r.to_name },
  { key: "reference", label: "Ref No", standard: true, text: (r) => r.reference, cell: (r) => r.reference },
  { key: "amount", label: "Amount ₹", standard: true, num: true, text: (r) => `${r.amount} ${money(r.amount)}`, cell: (r) => money(r.amount) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function ContraList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("ContraEntries.view", () => listStart("submitted").view);
  const list = useEntryList<Contra>({
    name: "ContraEntries",
    list: "contra-entries",
    url: `v1/companies/${companyId}/contra-entries/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("ContraEntries.selectedId", null);
  useCreated("contra_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Contra entries: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Contra Entry"
        crumbs={[{ label: "Entry › Accounts", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"}. Money moved between our own bank and cash ledgers.`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New Contra Entry
              </button>
            )}
          </>
        }
      />
      <ErrorNote error={list.error} />
      {printing.panel}
      {columns.panel}
      <div className={selected ? "side-layout" : "full-list"}>
        <div className="side-main">
          <div className="row filters no-print">
            <span className="po-view">
              <Combobox
                value={view}
                onChange={(v) => {
                  setView(v);
                  list.setPage(1);
                }}
                ariaLabel="Show"
                options={VIEWS}
              />
            </span>
            {list.filtered && (
              <button type="button" className="link" onClick={() => list.setSearch({})}>
                Clear searches
              </button>
            )}
          </div>
          <table className="pick po-list">
            <thead>
              <ListHeads shown={columns.shown} search={list.search} setSearch={list.setSearch} heading={columns.heading} />
            </thead>
            <tbody>
              {list.data && shown.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length} className="small">
                    No contra entries match.
                  </td>
                </tr>
              )}
              {shown.map((r) => (
                <tr
                  key={r.id}
                  tabIndex={0}
                  className={selected?.id === r.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === r.id ? null : r.id)}
                  onDoubleClick={() => openTab(`${base(companyId)}?view=${r.id}`)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") openTab(`${base(companyId)}?view=${r.id}`);
                  }}
                >
                  <Cells shown={columns.shown} row={r} />
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={list.data} noun="entries" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click an entry to see it at the right (click it again to close the panel); double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Contra entry details">
            <SidePanel title={selected.number || "Draft contra entry"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Date", showDate(selected.entry_date)],
                  ["Mode", selected.mode_label],
                  ["From", selected.from_name],
                  ["To", selected.to_name],
                  ["Amount", `₹${money(selected.amount)}`],
                  ["Made By", selected.created_by_name],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => openTab(`${base(companyId)}?view=${selected.id}`)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pdf(selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="contra" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The entries it makes ------------------------------------------------------------------------

function EntriesTable({ from, to, amount }: { from: string; to: string; amount: string }) {
  const shown = Number(amount) > 0 ? money(amount) : "";
  return (
    <div className="table-scroll">
      <table className="grid">
        <thead>
          <tr>
            <th>Ledger</th>
            <th className="num">Dr ₹</th>
            <th className="num">Cr ₹</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>{to || <span className="small">To</span>}</td>
            <td className="num">{shown}</td>
            <td />
          </tr>
          <tr>
            <td>{from || <span className="small">From</span>}</td>
            <td />
            <td className="num">{shown}</td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form, canSubmit }: { companyId: number; form: string; canSubmit: boolean }) {
  const [entry, setEntry] = useState<Contra | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Contra>(`v1/contra-entries/${Number(form)}/`).then(setEntry, setError);
  }, [form]);
  const title = form === "new" ? "New Contra Entry" : "Edit Contra Entry";
  const shell = (msg?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: "Entry › Accounts › Contra Entry", href: base(companyId) }]} />
      <ErrorNote error={msg} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && !entry) return shell();
  if (entry && entry.status !== "draft") return shell("A submitted contra entry cannot be changed. Cancel it instead.");
  return <ContraForm companyId={companyId} title={title} entry={entry} canSubmit={canSubmit} />;
}

function ContraForm(props: { companyId: number; title: string; entry: Contra | null; canSubmit: boolean }) {
  const { companyId, entry } = props;
  const [date, setDate] = useState(entry?.entry_date ?? today());
  const [mode, setMode] = useState(entry?.mode ?? "deposit");
  const [from, setFrom] = useState(entry ? String(entry.from_ledger) : "");
  const [to, setTo] = useState(entry ? String(entry.to_ledger) : "");
  const [amount, setAmount] = useState(entry?.amount ?? "");
  const [reference, setReference] = useState(entry?.reference ?? "");
  const [narration, setNarration] = useState(entry?.narration ?? "");
  const [setup, setSetup] = useState<Setup | null>(null);
  const [draftId, setDraftId] = useState<number | null>(entry?.id ?? null);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  // The bank and cash ledgers, with their balances on the entry's date.
  useEffect(() => {
    api<Setup>(`v1/companies/${companyId}/contra-entries/setup/${date ? `?date=${date}` : ""}`).then(setSetup, setError);
  }, [companyId, date]);
  const ledgers = setup?.ledgers ?? [];
  const byId = (id: string) => ledgers.find((l) => String(l.id) === id);
  const options = ledgers.map((l) => ({ value: String(l.id), label: l.name }));
  const fromLedger = byId(from);
  const toLedger = byId(to);
  // The balance on the entry's date (Dr is money held; a bank OD shows Cr).
  const note = (l: Ledger | undefined) => (l ? <span className="small">Balance {signedBalance(l.balance)}</span> : undefined);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = { entry_date: date || null, mode, from_ledger: Number(from) || null, to_ledger: Number(to) || null, amount: amount || null, reference, narration, submit };
    try {
      const done = draftId ? await api<Contra>(`v1/contra-entries/${draftId}/`, body, "PATCH") : await api<Contra>(`v1/companies/${companyId}/contra-entries/`, body);
      announceSaved("contra_saved", { id: done.id, name: done.number || "Draft" });
      if (submit) {
        window.location.hash = `${base(companyId)}?view=${done.id}`;
        return;
      }
      if (!draftId) {
        setDraftId(done.id);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${done.id}`);
      }
      setSavedAt(new Date().toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" }));
    } catch (err) {
      const kept = keptDraft(err);
      if (kept && !draftId) {
        setDraftId(kept);
        window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base(companyId)}?form=${kept}`);
      }
      setError(err);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
    setBusy(false);
  };
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    save(false);
  };
  return (
    <section className="page item-edit">
      <PageHeader
        title={draftId && !entry ? "Edit Contra Entry" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Moves money between our own bank and cash ledgers."}
        crumbs={[{ label: "Entry › Accounts › Contra Entry", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="contra-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy}>
              Save
            </button>
            {props.canSubmit && (
              <button type="button" disabled={busy} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <form id="contra-form" className="doc-page" onSubmit={onSubmit}>
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{props.title}</p>
            <p className="item-sub">
              <b>{entry?.number || "Number given on Submit"}</b>
              <span className="tag">Draft</span>
            </p>
          </div>
          <ErrorNote error={error} />
          <Fold title="Contra Entry" open required>
            <Fields>
              <Field name="Date" required>
                <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field name="Mode" required hint="Cash Deposit, Cash Withdrawal, Bank Transfer or Cheque.">
                <Combobox value={mode} onChange={setMode} required ariaLabel="Mode" options={setup?.modes ?? []} />
              </Field>
              <Field name="Amount ₹" required>
                <input className="num" type="number" step="0.01" min="0.01" required value={amount} onChange={(e) => setAmount(e.target.value)} />
              </Field>
              <Field name="From" required note={note(fromLedger)}>
                <Combobox value={from} onChange={setFrom} required ariaLabel="From" options={options.filter((o) => o.value !== to)} />
              </Field>
              <Field name="To" required note={note(toLedger)}>
                <Combobox value={to} onChange={setTo} required ariaLabel="To" options={options.filter((o) => o.value !== from)} />
              </Field>
              <Field name="Ref No" hint="The bank slip, UTR or cheque number. Not needed to Submit.">
                <input maxLength={40} value={reference} onChange={(e) => setReference(e.target.value)} />
              </Field>
              <Field name="Narration" span={3} top>
                <textarea rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
              </Field>
            </Fields>
          </Fold>
          <Fold title="Entries on Submit" open>
            <EntriesTable from={fromLedger?.name ?? ""} to={toLedger?.name ?? ""} amount={amount} />
            <p className="small">Only bank and cash ledgers are offered, and From and To must differ. Cash going out may not take the cash ledger below zero on that date.</p>
          </Fold>
        </div>
        <DocSide type="contra" id={draftId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function ContraView({ companyId, id, canCreate, isOwner }: { companyId: number; id: number; canCreate: boolean; isOwner: boolean }) {
  const [entry, setEntry] = useState<Contra | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Contra>(`v1/contra-entries/${id}/`).then(setEntry, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("contra_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Contra>(`v1/contra-entries/${id}/cancel/`, { reason });
      setEntry(done);
      setCancelling(false);
      announceSaved("contra_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!entry)
    return (
      <section className="page">
        <PageHeader title="Contra Entry" crumbs={[{ label: "Entry › Accounts › Contra Entry", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = entry.status === "draft";
  const mayCancel = entry.status !== "cancelled" && (draft ? canCreate : isOwner);
  return (
    <section className="page">
      <PageHeader
        title={entry.number ? `Contra Entry ${entry.number}` : "Contra Entry (draft)"}
        sub={
          entry.number && entry.submitted_at
            ? `Submitted as ${entry.number} on ${showDate(entry.submitted_at)} at ${new Date(entry.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Accounts › Contra Entry", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {draft && canCreate && (
              <button type="button" className="link" onClick={() => openTab(`${base(companyId)}?form=${entry.id}`)}>
                Edit
              </button>
            )}
            {mayCancel && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel entry
              </button>
            )}
            <ActionsMenu label="Print" items={printItems(id)} />
            {draft && canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=${entry.id}`)}>
                Open to Submit
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{`${entry.from_name} → ${entry.to_name}`}</p>
            <p className="item-sub">
              <b>{entry.number || "Number given on Submit"}</b>
              <span className={pillClass(entry.status)}>{entry.status_label}</span>
              <span className="tag">{entry.mode_label}</span>
            </p>
          </div>
          {entry.status === "cancelled" && <p className="use-note">Cancelled: {entry.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this contra entry cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Deposited on another day" />
              </label>
              <p className="small">{draft ? "The draft is set aside." : "The entries are reversed on the entry's own date."}</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep the entry
                </button>
                <button type="button" className="link danger" onClick={cancel}>
                  Cancel entry
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Contra Entry" open>
            <dl className="kv">
              {(
                [
                  ["Date", showDate(entry.entry_date)],
                  ["Mode", entry.mode_label],
                  ["Amount", `₹${money(entry.amount)}`],
                  ["From", entry.from_name],
                  ["To", entry.to_name],
                  ["Ref No", entry.reference],
                  ["Bank", entry.bank],
                  ["Branch", entry.branch_name],
                  ["Narration", entry.narration],
                  ["Made By", entry.created_by_name],
                ] as [string, string][]
              )
                .filter(([, v]) => v)
                .map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
            </dl>
          </Fold>
          <LedgerPosting url={`v1/contra-entries/${entry.id}/ledger-posting/`} stamp={entry.status} />
          <Connections companyId={companyId} kind="contra" id={entry.id} stamp={entry.status} />
        </div>
        <DocSide type="contra" id={entry.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="contra" id={entry.id} stamp={JSON.stringify(entry) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
