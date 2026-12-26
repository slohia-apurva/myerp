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
import { useItemSearch } from "./ItemSearch";
import { useReturns } from "./Refresh";

/** Entry › Accounts › Journal Entry (Sidharth, 2026-12-25, previews mockups/accounts-layout/5 and 7):
 * lines of one ledger each with an amount in Dr or Cr; Dr and Cr must be equal to Submit. A customer
 * or supplier line picks the open bill it settles in "Against" (else On Account), and Accounts
 * Payable / Receivable count it. Bank, cash and stock ledgers are not offered (Payment, Receipt and
 * Contra do those). Drafts by anyone with accounts rights, Submit and Cancel by the Owner. Served by
 * posting/journal.py; the print is posting/journal_pdf.py. */

type Line = {
  ledger: number;
  ledger_name: string;
  group_name: string;
  party_side: string;
  code: string;
  debit: string;
  credit: string;
  note: string;
  against: string;
  against_label: string;
};
type Journal = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  entry_date: string;
  branch: number;
  branch_name: string;
  reference: string;
  narration: string;
  total: string;
  ledgers?: string;
  cancel_reason: string;
  created_by_name: string;
  submitted_at: string | null;
  lines?: Line[];
};
type Ledger = { id: number; name: string; group_name: string; party_side: string; code: string; balance: string };
type Bill = { key: string; label: string; balance: string };
type Row = { key: number; ledger: string; debit: string; credit: string; note: string; against: string; againstLabel: string };

const base = (companyId: number) => `#/companies/${companyId}/journal-entries`;
const showDate = (iso: string | null) => (iso ? longDate(iso.slice(0, 10)) : "");
const dmy = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const today = () => new Date().toISOString().slice(0, 10);
const pillClass = (status: string) => (status === "submitted" ? "pill on" : "pill");
const signedBalance = (v: string) => (Number(v) < 0 ? `₹${money(-Number(v))} Cr` : `₹${money(v)} Dr`);
const num = (v: string) => Number(v) || 0;
let nextKey = 1;
const blankRow = (): Row => ({ key: nextKey++, ledger: "", debit: "", credit: "", note: "", against: "", againstLabel: "" });
/** "Print ▾": the Journal Voucher as a PDF made on the server, in the one print tab or downloaded. */
const pdf = (id: number, download = false) => openTab(`${API_ROOT}/v1/journal-entries/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number | null) => {
  const why = id ? undefined : "Save it first";
  return [
    { label: "Journal Voucher", onClick: () => id && pdf(id), disabled: !id, title: why },
    { label: "Download PDF", onClick: () => id && pdf(id, true), disabled: !id, title: why },
  ];
};

export function JournalEntriesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const canCreate = session.user.is_owner || session.permissions.includes("accounts.create");
  const isOwner = session.user.is_owner;
  const form = hashParam("form");
  const view = Number(hashParam("view"));
  if (form && canCreate) return <FormTab companyId={companyId} form={form} canSubmit={isOwner} />;
  if (view > 0) return <JournalView companyId={companyId} id={view} canCreate={canCreate} isOwner={isOwner} />;
  return <JournalList companyId={companyId} canCreate={canCreate} />;
}

// The list ------------------------------------------------------------------------------------

const VIEWS = [
  { value: "submitted", label: "Submitted" },
  { value: "draft", label: "Drafts" },
  { value: "cancelled", label: "Cancelled" },
  { value: "all", label: "All" },
];
const COLUMNS: Column<Journal>[] = [
  { key: "number", label: "Journal No", fixed: true, text: (r) => r.number || "Draft", cell: (r) => (r.number ? <b>{r.number}</b> : <span className="small">Draft</span>) },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (r) => `${dmy(r.entry_date)} ${showDate(r.entry_date)}`, cell: (r) => dmy(r.entry_date) },
  { key: "ledgers", label: "Ledgers", standard: true, text: (r) => r.ledgers ?? "", cell: (r) => r.ledgers },
  { key: "reference", label: "Ref No", standard: true, text: (r) => r.reference, cell: (r) => r.reference },
  { key: "narration", label: "Narration", text: (r) => r.narration, cell: (r) => r.narration },
  { key: "total", label: "Amount ₹", standard: true, num: true, text: (r) => `${r.total} ${money(r.total)}`, cell: (r) => money(r.total) },
  { key: "status", label: "Status", standard: true, text: (r) => r.status_label, cell: (r) => <span className={pillClass(r.status)}>{r.status_label}</span> },
];

function JournalList({ companyId, canCreate }: { companyId: number; canCreate: boolean }) {
  const [view, setView] = useKept("JournalEntries.view", () => listStart("submitted").view);
  const list = useEntryList<Journal>({
    name: "JournalEntries",
    list: "journal-entries",
    url: `v1/companies/${companyId}/journal-entries/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("JournalEntries.selectedId", null);
  useCreated("journal_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Journal entries: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: "", load: list.load });
  return (
    <section className="page">
      <PageHeader
        title="Journal Entry"
        crumbs={[{ label: "Entry › Accounts", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"}. Amounts moved between ledgers, Dr and Cr equal.`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {canCreate && (
              <button type="button" onClick={() => openTab(`${base(companyId)}?form=new`)}>
                New Journal Entry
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
                    No journal entries match.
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
          <div className="side-col" aria-label="Journal entry details">
            <SidePanel title={selected.number || "Draft journal entry"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Date", showDate(selected.entry_date)],
                  ["Ledgers", selected.ledgers ?? ""],
                  ["Amount", `₹${money(selected.total)}`],
                  ["Ref No", selected.reference],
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
              <ChangeLog company={companyId} type="journal" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// The form ------------------------------------------------------------------------------------

function FormTab({ companyId, form, canSubmit }: { companyId: number; form: string; canSubmit: boolean }) {
  const [entry, setEntry] = useState<Journal | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    if (form !== "new") api<Journal>(`v1/journal-entries/${Number(form)}/`).then(setEntry, setError);
  }, [form]);
  const title = form === "new" ? "New Journal Entry" : "Edit Journal Entry";
  const shell = (msg?: unknown) => (
    <section className="page">
      <PageHeader title={title} crumbs={[{ label: "Entry › Accounts › Journal Entry", href: base(companyId) }]} />
      <ErrorNote error={msg} />
    </section>
  );
  if (error) return shell(error);
  if (form !== "new" && !entry) return shell();
  if (entry && entry.status !== "draft") return shell("A submitted journal entry cannot be changed. Cancel it instead.");
  return <JournalForm companyId={companyId} title={title} entry={entry} canSubmit={canSubmit} />;
}

/** "Against" on a customer or supplier line: its open bills on the entry's date, or On Account. */
function AgainstPicker(props: { companyId: number; ledger: string; date: string; value: string; label: string; onChange: (key: string, label: string) => void }) {
  const { companyId, ledger, date, value } = props;
  const [bills, setBills] = useState<Bill[]>([]);
  useEffect(() => {
    let live = true;
    api<Bill[]>(`v1/companies/${companyId}/journal-entries/bills/?ledger=${ledger}${date ? `&date=${date}` : ""}`).then(
      (b) => live && setBills(b),
      () => live && setBills([]),
    );
    return () => {
      live = false;
    };
  }, [companyId, ledger, date]);
  const options = bills.map((b) => ({ value: b.key, label: b.label }));
  if (value && !options.some((o) => o.value === value)) options.unshift({ value, label: props.label });
  return <Combobox value={value} empty="On Account" ariaLabel="Against" options={options} onChange={(v) => props.onChange(v, options.find((o) => o.value === v)?.label ?? "")} />;
}

function JournalForm(props: { companyId: number; title: string; entry: Journal | null; canSubmit: boolean }) {
  const { companyId, entry } = props;
  const [date, setDate] = useState(entry?.entry_date ?? today());
  const [branch, setBranch] = useState(entry ? String(entry.branch) : "");
  const [reference, setReference] = useState(entry?.reference ?? "");
  const [narration, setNarration] = useState(entry?.narration ?? "");
  const [rows, setRows] = useState<Row[]>(() => {
    const saved = (entry?.lines ?? []).map((l) => ({ key: nextKey++, ledger: String(l.ledger), debit: l.debit, credit: l.credit, note: l.note, against: l.against, againstLabel: l.against_label }));
    const blanks = Math.max(1, 3 - saved.length);
    return [...saved, ...Array.from({ length: blanks }, blankRow)];
  });
  const [branches, setBranches] = useState<{ value: string; label: string }[]>([]);
  const [draftId, setDraftId] = useState<number | null>(entry?.id ?? null);
  const [savedAt, setSavedAt] = useState("");
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const again = useReturns();

  useEffect(() => {
    api<{ branches: { value: string; label: string }[] }>(`v1/companies/${companyId}/journal-entries/setup/`).then((s) => {
      setBranches(s.branches);
      setBranch((b) => b || s.branches[0]?.value || "");
    }, setError);
  }, [companyId]);
  // The ledgers a line may take, searched on the server as the person types, with their
  // balances on the entry's date.
  const { items: ledgers, onType } = useItemSearch<Ledger>(
    `v1/companies/${companyId}/journal-entries/setup/?date=${date || today()}`,
    rows.map((r) => r.ledger),
    again,
    (a) => (a as { ledgers: Ledger[] }).ledgers,
  );
  const options = ledgers.map((l) => ({ value: String(l.id), label: l.code ? `${l.name} · ${l.code}` : l.name }));
  const byId = (id: string) => ledgers.find((l) => String(l.id) === id);
  const change = (key: number, patch: Partial<Row>) =>
    setRows((rs) => {
      const next = rs.map((r) => (r.key === key ? { ...r, ...patch } : r));
      // Always one empty line at the end to type the next one into.
      return next[next.length - 1]?.ledger ? [...next, blankRow()] : next;
    });
  const dr = rows.reduce((s, r) => s + num(r.debit), 0);
  const cr = rows.reduce((s, r) => s + num(r.credit), 0);
  const diff = Math.round((dr - cr) * 100) / 100;

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const lines = rows
      .filter((r) => r.ledger)
      .map((r) => ({ ledger: Number(r.ledger), debit: r.debit || null, credit: r.credit || null, note: r.note, against: byId(r.ledger)?.party_side ? r.against : "" }));
    const body = { entry_date: date || null, branch: Number(branch) || null, reference, narration, lines, submit };
    try {
      const done = draftId ? await api<Journal>(`v1/journal-entries/${draftId}/`, body, "PATCH") : await api<Journal>(`v1/companies/${companyId}/journal-entries/`, body);
      announceSaved("journal_saved", { id: done.id, name: done.number || "Draft" });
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
        title={draftId && !entry ? "Edit Journal Entry" : props.title}
        sub={savedAt ? `Saved as a draft at ${savedAt}. Carry on, or click "Close" and finish it later.` : "Moves an amount between ledgers: the Dr and Cr lines must be equal."}
        crumbs={[{ label: "Entry › Accounts › Journal Entry", href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            <ActionsMenu label="Print" items={printItems(draftId)} />
            <button type="submit" form="journal-form" className={props.canSubmit ? "secondary" : undefined} disabled={busy}>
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
      <form id="journal-form" className="doc-page" onSubmit={onSubmit}>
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
          <Fold title="Journal Entry" open required>
            <Fields>
              <Field name="Date" required hint="The date the lines post on. Balances under the ledgers are on this date.">
                <input type="date" required value={date} onChange={(e) => setDate(e.target.value)} />
              </Field>
              <Field name="Ref No" hint="A letter, note or statement this entry comes from. Not needed to Submit.">
                <input maxLength={60} value={reference} onChange={(e) => setReference(e.target.value)} />
              </Field>
              <Field name="Branch" required>
                <Combobox value={branch} onChange={setBranch} required ariaLabel="Branch" options={branches} />
              </Field>
              <Field name="Narration" span={3} top>
                <textarea rows={2} value={narration} onChange={(e) => setNarration(e.target.value)} />
              </Field>
            </Fields>
          </Fold>
          <Fold title="Lines" open>
            <div className="table-scroll">
              <table className="grid">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Ledger</th>
                    <th>Against</th>
                    <th className="num">Dr ₹</th>
                    <th className="num">Cr ₹</th>
                    <th>Line Note</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => {
                    const l = byId(r.ledger);
                    const last = i === rows.length - 1 && !r.ledger;
                    return (
                      <tr key={r.key}>
                        <td>{i + 1}</td>
                        <td style={{ minWidth: 240 }}>
                          <Combobox value={r.ledger} onChange={(v) => change(r.key, { ledger: v, against: "", againstLabel: "" })} onType={onType} placeholder="Pick a ledger…" ariaLabel={`Ledger, line ${i + 1}`} options={options} />
                          {l && (
                            <span className="small">
                              {l.group_name}
                              {l.party_side ? ` · Balance ${signedBalance(l.balance)}` : ""}
                            </span>
                          )}
                        </td>
                        <td style={{ minWidth: 220 }}>
                          {l?.party_side ? (
                            <AgainstPicker companyId={companyId} ledger={r.ledger} date={date} value={r.against} label={r.againstLabel} onChange={(k, lab) => change(r.key, { against: k, againstLabel: lab })} />
                          ) : r.ledger ? (
                            <span className="small">—</span>
                          ) : null}
                        </td>
                        <td>
                          <input className="num" type="number" step="0.01" min="0" aria-label={`Dr, line ${i + 1}`} value={r.debit} onChange={(e) => change(r.key, { debit: e.target.value, credit: e.target.value ? "" : r.credit })} />
                        </td>
                        <td>
                          <input className="num" type="number" step="0.01" min="0" aria-label={`Cr, line ${i + 1}`} value={r.credit} onChange={(e) => change(r.key, { credit: e.target.value, debit: e.target.value ? "" : r.debit })} />
                        </td>
                        <td>
                          <input maxLength={200} aria-label={`Line note, line ${i + 1}`} value={r.note} onChange={(e) => change(r.key, { note: e.target.value })} />
                        </td>
                        <td>
                          {!last && (
                            <button type="button" className="link danger" aria-label="Remove line" onClick={() => setRows((rs) => (rs.length > 1 ? rs.filter((x) => x.key !== r.key) : rs))}>
                              ×
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                  <tr>
                    <td />
                    <td>
                      <b>Total</b>
                    </td>
                    <td />
                    <td className="num">
                      <b>{money(dr)}</b>
                    </td>
                    <td className="num">
                      <b>{money(cr)}</b>
                    </td>
                    <td colSpan={2}>
                      {dr === 0 && cr === 0 ? null : diff === 0 ? (
                        <span className="ok-note">✓ Dr and Cr are equal</span>
                      ) : (
                        <span className="warn">
                          Difference ₹{money(Math.abs(diff))} {diff > 0 ? "more in Dr" : "more in Cr"}
                        </span>
                      )}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <p className="small">
              Each line takes one ledger and an amount in Dr or Cr. For a customer or supplier line, "Against" picks the open bill it settles; leave it as "On Account" otherwise. Bank and cash ledgers are not offered here: use Payment, Receipt or Contra. No GST and no stock: those come only from
              their own entries. "Submit" needs Dr and Cr equal and posts each line to its ledger.
            </p>
          </Fold>
        </div>
        <DocSide type="journal" id={draftId} />
      </form>
    </section>
  );
}

// The view ------------------------------------------------------------------------------------

function JournalView({ companyId, id, canCreate, isOwner }: { companyId: number; id: number; canCreate: boolean; isOwner: boolean }) {
  const [entry, setEntry] = useState<Journal | null>(null);
  const [error, setError] = useState<unknown>("");
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const reload = useCallback(() => {
    api<Journal>(`v1/journal-entries/${id}/`).then(setEntry, setError);
  }, [id]);
  useEffect(reload, [reload]);
  useCreated("journal_saved", (c) => {
    if (c.id === id) reload();
  });
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const cancel = async () => {
    setError("");
    try {
      const done = await api<Journal>(`v1/journal-entries/${id}/cancel/`, { reason });
      setEntry(done);
      setCancelling(false);
      announceSaved("journal_saved", { id, name: done.number || "Draft" });
    } catch (err) {
      setError(err);
    }
  };
  if (!entry)
    return (
      <section className="page">
        <PageHeader title="Journal Entry" crumbs={[{ label: "Entry › Accounts › Journal Entry", href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const draft = entry.status === "draft";
  const mayCancel = entry.status !== "cancelled" && (draft ? canCreate : isOwner);
  const lines = entry.lines ?? [];
  const dr = lines.reduce((s, l) => s + num(l.debit), 0);
  const cr = lines.reduce((s, l) => s + num(l.credit), 0);
  return (
    <section className="page">
      <PageHeader
        title={entry.number ? `Journal Entry ${entry.number}` : "Journal Entry (draft)"}
        sub={
          entry.number && entry.submitted_at
            ? `Submitted as ${entry.number} on ${showDate(entry.submitted_at)} at ${new Date(entry.submitted_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`
            : undefined
        }
        crumbs={[{ label: "Entry › Accounts › Journal Entry", href: base(companyId) }]}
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
            <p className="doc-title">{entry.narration || "Journal Entry"}</p>
            <p className="item-sub">
              <b>{entry.number || "Number given on Submit"}</b>
              <span className={pillClass(entry.status)}>{entry.status_label}</span>
              <span className="tag">₹{money(entry.total)}</span>
            </p>
          </div>
          {entry.status === "cancelled" && <p className="use-note">Cancelled: {entry.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this journal entry cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Wrong amount" />
              </label>
              <p className="small">{draft ? "The draft is set aside." : "The lines are reversed on the entry's own date, and any bill it settled is open again."}</p>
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
          <Fold title="Journal Entry" open>
            <dl className="kv">
              {(
                [
                  ["Date", showDate(entry.entry_date)],
                  ["Ref No", entry.reference],
                  ["Branch", entry.branch_name],
                  ["Amount", `₹${money(entry.total)}`],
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
          <Fold title="Lines" open>
            <div className="table-scroll">
              <table className="grid">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Ledger</th>
                    <th>Against</th>
                    <th className="num">Dr ₹</th>
                    <th className="num">Cr ₹</th>
                    <th>Line Note</th>
                  </tr>
                </thead>
                <tbody>
                  {lines.map((l, i) => (
                    <tr key={i}>
                      <td>{i + 1}</td>
                      <td>
                        {l.code ? `${l.ledger_name} · ${l.code}` : l.ledger_name}
                        <br />
                        <span className="small">{l.group_name}</span>
                      </td>
                      <td>{l.party_side ? l.against_label : "—"}</td>
                      <td className="num">{l.debit ? money(l.debit) : ""}</td>
                      <td className="num">{l.credit ? money(l.credit) : ""}</td>
                      <td>{l.note}</td>
                    </tr>
                  ))}
                  <tr>
                    <td />
                    <td>
                      <b>Total</b>
                    </td>
                    <td />
                    <td className="num">
                      <b>{money(dr)}</b>
                    </td>
                    <td className="num">
                      <b>{money(cr)}</b>
                    </td>
                    <td />
                  </tr>
                </tbody>
              </table>
            </div>
          </Fold>
          <LedgerPosting url={`v1/journal-entries/${entry.id}/ledger-posting/`} stamp={entry.status} />
          <Connections companyId={companyId} kind="journal" id={entry.id} stamp={entry.status} />
        </div>
        <DocSide type="journal" id={entry.id} onChange={() => setFiles((n) => n + 1)}>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="journal" id={entry.id} stamp={JSON.stringify(entry) + files} />
          </SidePanel>
        </DocSide>
      </div>
    </section>
  );
}
