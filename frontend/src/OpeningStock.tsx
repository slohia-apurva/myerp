import { useCallback, useEffect, useRef, useState } from "react";
import { StockEntries } from "./StockEntries";
import { api, upload, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { money } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";

/** Entry > Stock > Opening Stock: the stock each store holds on the day the books begin (Sidharth,
 * 2026-12-01, mockups/opening-stock). Each line is one batch in one bin at its own rate, and that
 * rate stays with the batch when it is issued. It posts stock only: the Stock-in-Hand ledgers hold
 * their opening balances on the ledger, and "Check Against Opening Balances" shows any difference.
 * Only an Owner makes, submits or cancels it. */

type Line = {
  id: number;
  position: number;
  item: number;
  item_name: string;
  item_number: string;
  hsn: string;
  unit_name: string;
  location: number;
  location_name: string;
  batch: number | null;
  batch_number: string;
  new_batch: boolean;
  mfg_date: string | null;
  expiry_date: string | null;
  qty: string;
  rate: string;
  amount: string;
  customer_name: string;
};
type CheckRow = { ledger: number | null; name: string; books: string; entry: string; all: string; difference: string };
type Check = { rows: CheckRow[]; balanced: boolean; difference: string };
type Entry = {
  id: number;
  company: number;
  number: string;
  status: string;
  status_label: string;
  branch: number;
  branch_name: string;
  entry_date: string;
  notes: string;
  value: string;
  cancel_reason: string;
  created_by_name: string;
  created_at: string;
  submitted_at: string | null;
  submitted_by_name: string;
  line_count?: number;
  lines?: Line[];
  check?: Check;
};
type FormItem = { id: number; name: string; item_number: string; hsn: string; stock_unit_name: string; batch_tracked: boolean; customer_goods: boolean; customer_name: string };
type Place = { id: number; name: string; kind: string };
type Setup = { books_start: string; branches: { id: number; name: string; is_active: boolean; places: Place[] }[]; items: FormItem[] };
type BatchRow = { id: number; number: string; mfg_date: string | null; expiry_date: string | null };
type Imported = { lines: { item: number; location: number; batch: number | null; batch_number: string; mfg_date: string | null; expiry_date: string | null; qty: string; rate: string }[]; errors: string[]; error_count: number };

const VIEWS: [string, string][] = [
  ["all", "All"],
  ["draft", "Draft"],
  ["submitted", "Submitted"],
  ["cancelled", "Cancelled"],
];
export const openingStockBase = (companyId: number) => `#/companies/${companyId}/opening-stock`;
const CRUMB = "Entry › Stock › Opening Stock";
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pillClass = (s: string) => (s === "submitted" ? "pill on" : s === "draft" ? "pill warn" : "pill");
const pdf = (id: number, download = false) => openTab(`/api/v1/opening-stock/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number) => [
  { label: "Opening Stock Sheet", onClick: () => pdf(id) },
  { label: "Download PDF", onClick: () => pdf(id, true) },
];
const signed = (v: string) => {
  const n = Number(v);
  return `${money(Math.abs(n))}${n > 0 ? " Dr" : n < 0 ? " Cr" : ""}`;
};

export function OpeningStockPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <EntryView companyId={companyId} id={view} session={session} />;
  if (hashParam("form") === "new") return <EntryView companyId={companyId} id={0} session={session} />;
  return <EntryList companyId={companyId} session={session} />;
}

/** Per stock ledger: the opening balance in the books against the opening stock entered. */
function CheckBox({ check, here }: { check: Check | undefined; here: boolean }) {
  if (!check) return null;
  return (
    <Fold title="Check Against Opening Balances" open summary={check.balanced ? "Balanced" : `Difference ₹${signed(check.difference)}`}>
      <p className="small">No ledger entry is made: the stock ledgers already hold their opening balances (Masters › Ledgers). Before go-live, the opening stock of every stock ledger must equal its opening balance.</p>
      <div className="table-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Stock Ledger</th>
              <th className="num">Opening Balance in Books ₹</th>
              {here && <th className="num">This Entry ₹</th>}
              <th className="num">All Opening Stock Entries ₹</th>
              <th className="num">Difference ₹</th>
            </tr>
          </thead>
          <tbody>
            {check.rows.length === 0 && (
              <tr>
                <td colSpan={here ? 5 : 4} className="small">
                  No item group has a Stock Ledger yet (Masters › Item Groups).
                </td>
              </tr>
            )}
            {check.rows.map((r) => (
              <tr key={r.name}>
                <td>{r.ledger ? r.name : <span className="error">{r.name}</span>}</td>
                <td className="num">{signed(r.books)}</td>
                {here && <td className="num">{money(r.entry)}</td>}
                <td className="num">{money(r.all)}</td>
                <td className="num">{Number(r.difference) === 0 ? <b className="ok">0.00 ✓</b> : <b className="error">{signed(r.difference)}</b>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Fold>
  );
}

const value = (e: Entry) => money(e.value);
const COLUMNS: Column<Entry>[] = [
  { key: "number", label: "Entry No", fixed: true, text: (e) => e.number || "Draft", cell: (e) => <b>{e.number || "Draft"}</b> },
  { key: "branch", label: "Store", standard: true, text: (e) => e.branch_name, cell: (e) => e.branch_name },
  { key: "lines", label: "Lines", standard: true, num: true, sort: false, text: (e) => String(e.line_count ?? ""), cell: (e) => e.line_count ?? "" },
  { key: "notes", label: "Notes", standard: true, sort: false, text: (e) => e.notes, cell: (e) => e.notes },
  { key: "value", label: "Value ₹", standard: true, num: true, text: value, cell: value },
  { key: "status", label: "Status", standard: true, text: (e) => e.status_label, cell: (e) => <span className={pillClass(e.status)}>{e.status_label}</span> },
];

function EntryList({ companyId, session }: { companyId: number; session: SignedIn }) {
  const [view, setView] = useKept("OpeningStock.view", hashParam("status") ?? "all");
  const list = useEntryList<Entry>({
    name: "OpeningStock",
    list: "opening-stock",
    url: `v1/companies/${companyId}/opening-stock/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const extra = list.data as unknown as { check?: Check; books_start?: string } | null;
  const [selectedId, setSelectedId] = useKept<number | null>("OpeningStock.selectedId", null);
  useCreated("opening_stock_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: "Opening stock", scope: "", load: list.load });
  const open = (id: number) => openTab(`${openingStockBase(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Opening Stock"
        crumbs={[{ label: "Entry › Stock", href: openingStockBase(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"} · stock on the day the books begin${extra?.books_start ? ` (${shortDate(extra.books_start)})` : ""}`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {session.user.is_owner && (
              <button type="button" onClick={() => openTab(`${openingStockBase(companyId)}?form=new`)}>
                New Opening Stock
              </button>
            )}
          </>
        }
      />
      {list.error && <p className="error">{list.error}</p>}
      {printing.panel}
      {columns.panel}
      <div className="no-print">
        <CheckBox check={extra?.check} here={false} />
      </div>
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
                options={VIEWS.map(([v, label]) => ({ value: v, label }))}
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
                    No opening stock entries match.
                  </td>
                </tr>
              )}
              {shown.map((e) => (
                <tr
                  key={e.id}
                  tabIndex={0}
                  className={selected?.id === e.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === e.id ? null : e.id)}
                  onDoubleClick={() => open(e.id)}
                  onKeyDown={(ev) => {
                    if (ev.key === "Enter") open(e.id);
                  }}
                >
                  <Cells shown={columns.shown} row={e} />
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={list.data} noun="entries" onPage={list.setPage} />
          {!session.user.is_owner && <p className="small no-print">Only an Owner can make, submit or cancel opening stock.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Opening stock details">
            <SidePanel title={selected.number || "Draft"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Store", selected.branch_name],
                  ["As On", shortDate(selected.entry_date)],
                  ["Value", `₹${money(selected.value)}`],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pdf(selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="opening_stock" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One entry ------------------------------------------------------------------------

/** batch: "" (none), "b<id>" (one in the Batches master) or "n<number>" (new, made on Submit). */
type DraftLine = { key: number; item: string; batch: string; mfg: string; expiry: string; location: string; qty: string; rate: string };
let nextKey = 1;
const emptyLine = (): DraftLine => ({ key: nextKey++, item: "", batch: "", mfg: "", expiry: "", location: "", qty: "", rate: "" });
const linesOf = (e: Entry): DraftLine[] =>
  (e.lines ?? []).map((l) => ({
    key: nextKey++,
    item: String(l.item),
    batch: l.batch ? `b${l.batch}` : l.batch_number ? `n${l.batch_number}` : "",
    mfg: l.new_batch ? (l.mfg_date ?? "") : "",
    expiry: l.new_batch ? (l.expiry_date ?? "") : "",
    location: String(l.location),
    qty: l.qty,
    rate: l.customer_name ? "" : l.rate,
  }));
const amountOf = (l: DraftLine) => Math.round(Number(l.qty || 0) * Number(l.rate || 0) * 100) / 100;

/** Each item's batches, fetched once per item. */
function useBatches(itemIds: string[]) {
  const [batches, setBatches] = useState<Record<string, BatchRow[]>>({});
  const key = [...new Set(itemIds.filter(Boolean))].sort().join(",");
  useEffect(() => {
    key
      .split(",")
      .filter((id) => id && !(id in batches))
      .forEach((id) =>
        api<BatchRow[]>(`v1/batches/?item=${id}`).then(
          (rows) => setBatches((b) => ({ ...b, [id]: rows })),
          () => setBatches((b) => ({ ...b, [id]: [] })),
        ),
      );
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return batches;
}

function EntryView({ companyId, id, session }: { companyId: number; id: number; session: SignedIn }) {
  const base = openingStockBase(companyId);
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  const [branch, setBranch] = useState("");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftLine[]>(() => [emptyLine()]);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [busy, setBusy] = useState(false);
  const [importNote, setImportNote] = useState<Imported | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const take = useCallback((x: Entry) => {
    setE(x);
    setBranch(String(x.branch));
    setNotes(x.notes);
    setLines(linesOf(x));
  }, []);
  useEffect(() => {
    if (id) api<Entry>(`v1/opening-stock/${id}/`).then(take, (err) => setError(err));
  }, [id, take]);
  const draft = !e || e.status === "draft";
  const mayEdit = draft && session.user.is_owner;
  const setupUrl = `v1/companies/${companyId}/opening-stock/form/`;
  useEffect(() => {
    if (mayEdit) api<Setup>(`${setupUrl}?search=1`).then(setSetup, (err) => setError(err));
  }, [mayEdit, setupUrl]);
  // Items come from the server as the person types (ItemSearch.ts), never all at once.
  const { items, onType: findItems } = useItemSearch<FormItem>(
    mayEdit ? setupUrl : null,
    lines.map((l) => l.item),
    undefined,
    (a) => (a as Setup).items,
  );
  const batches = useBatches(mayEdit ? lines.map((l) => l.item) : []);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Entry) => {
    take(x);
    setCancelling(false);
    announceSaved("opening_stock_saved", { id: x.id, name: x.number || "Draft" });
    if (!id) window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base}?view=${x.id}`);
  };
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      branch: Number(branch) || null,
      notes,
      lines: lines
        .filter((l) => l.item)
        .map((l) => ({
          item: Number(l.item),
          location: Number(l.location) || null,
          batch: l.batch.startsWith("b") ? Number(l.batch.slice(1)) : null,
          batch_number: l.batch.startsWith("n") ? l.batch.slice(1) : "",
          mfg_date: l.batch.startsWith("n") && l.mfg ? l.mfg : null,
          expiry_date: l.batch.startsWith("n") && l.expiry ? l.expiry : null,
          qty: l.qty || "0",
          rate: l.rate === "" ? null : l.rate,
        })),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/opening-stock/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/opening-stock/`, body));
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!e) return;
    setError("");
    setBusy(true);
    try {
      done(await api<Entry>(`v1/opening-stock/${e.id}/cancel/`, { reason }));
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const readSheet = async (file: File) => {
    setError("");
    setImportNote(null);
    if (!branch) {
      setError("Pick the Store first: bins are looked up in it.");
      return;
    }
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("branch", branch);
    try {
      const got = await upload<Imported>(`v1/companies/${companyId}/opening-stock/import/`, form);
      const added = got.lines.map((l) => ({
        key: nextKey++,
        item: String(l.item),
        batch: l.batch ? `b${l.batch}` : l.batch_number ? `n${l.batch_number}` : "",
        mfg: !l.batch && l.mfg_date ? l.mfg_date : "",
        expiry: !l.batch && l.expiry_date ? l.expiry_date : "",
        location: String(l.location),
        qty: l.qty,
        rate: l.rate === "0" ? "" : l.rate,
      }));
      setLines((ls) => [...ls.filter((l) => l.item), ...added]);
      setImportNote(got);
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  if (id && !e)
    return (
      <section className="page">
        <PageHeader title="Opening Stock" crumbs={[{ label: CRUMB, href: base }]} />
        <ErrorNote error={error} />
      </section>
    );
  const status = e?.status ?? "draft";
  const branches = setup?.branches ?? [];
  const places = branches.find((b) => String(b.id) === branch)?.places ?? [];
  const placeOptions = places.map((p) => ({ value: String(p.id), label: p.name, hint: p.kind === "area" ? "Area" : "Bin" }));
  const itemOf = (v: string) => items.find((i) => String(i.id) === v);
  const savedLines = e?.lines ?? [];
  const total = lines.reduce((s, l) => s + amountOf(l), 0);
  const title = e?.number ? `Opening Stock ${e.number}` : e ? "Opening Stock (Draft)" : "New Opening Stock";
  const asOn = e?.entry_date ?? setup?.books_start ?? "";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={e?.submitted_at ? `Submitted as ${e.number} on ${at(e.submitted_at)}` : e ? `Draft made ${at(e.created_at)} · nothing posted yet` : "Nothing is saved until you press Save"}
        crumbs={[{ label: CRUMB, href: base }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {e && status !== "cancelled" && session.user.is_owner && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel
              </button>
            )}
            {mayEdit && (
              <ActionsMenu
                items={[
                  { label: "Import Lines from Excel…", onClick: () => fileInput.current?.click() },
                  { label: "Download Blank Sheet", onClick: () => openTab(`/api/v1/companies/${companyId}/opening-stock/sheet/`) },
                ]}
              />
            )}
            {e && <ActionsMenu label="Print" items={printItems(e.id)} />}
            {mayEdit && (
              <button type="button" className="link" disabled={busy} onClick={() => save(false)}>
                Save
              </button>
            )}
            {mayEdit && (
              <button type="button" disabled={busy} onClick={() => save(true)}>
                Submit
              </button>
            )}
          </>
        }
      />
      <input
        ref={fileInput}
        type="file"
        accept=".xlsx"
        hidden
        onChange={(ev) => {
          const f = ev.target.files?.[0];
          ev.target.value = "";
          if (f) readSheet(f);
        }}
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <p className="doc-title">{e ? `${e.branch_name} · as on ${shortDate(e.entry_date)}` : "Opening Stock"}</p>
            <p className="item-sub">
              {e?.number && <b>{e.number}</b>}
              <span className={pillClass(status)}>{e?.status_label ?? "New"}</span>
            </p>
          </div>
          {e?.status === "cancelled" && <p className="use-note">Cancelled: {e.cancel_reason}</p>}
          {cancelling && e && (
            <div className="use-note no-print">
              <label>
                <b>Why is this entry cancelled?</b>
                <input autoFocus value={reason} onChange={(ev) => setReason(ev.target.value)} placeholder="e.g. Counted again" />
              </label>
              <p className="small">{status === "submitted" ? "The stock comes out of the bins again. This is refused once any of it has been used." : "The draft is set aside."}</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" disabled={busy} onClick={cancel}>
                  Cancel Opening Stock
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          {importNote && (
            <div className="use-note no-print">
              <b>
                {importNote.lines.length} {importNote.lines.length === 1 ? "line" : "lines"} added from the sheet
                {importNote.error_count ? `; ${importNote.error_count} ${importNote.error_count === 1 ? "row was" : "rows were"} left out:` : "."}
              </b>
              {importNote.errors.length > 0 && (
                <ul className="small">
                  {importNote.errors.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ul>
              )}
              <p className="small">Nothing is saved until you press Save. Fix the rows left out in the sheet and import just those again.</p>
            </div>
          )}
          <Fold title="Opening Stock" open summary={e ? `${e.branch_name} · ${shortDate(e.entry_date)}` : ""}>
            {mayEdit ? (
              <div className="item-fields">
                <label>
                  <span className="req">Store</span>
                  <Combobox value={branch} onChange={setBranch} required options={branches.filter((b) => b.is_active || String(b.id) === branch).map((b) => ({ value: String(b.id), label: b.name }))} />
                </label>
                <label>
                  As On
                  <input value={asOn ? `${shortDate(asOn)} (Books Beginning From)` : ""} readOnly disabled />
                </label>
                <label className="wide">
                  Notes
                  <input value={notes} placeholder="e.g. Physical count 30-11-2026, Godown 1" onChange={(ev) => setNotes(ev.target.value)} />
                </label>
              </div>
            ) : (
              e && (
                <dl className="kv">
                  {(
                    [
                      ["Store", e.branch_name],
                      ["As On", shortDate(e.entry_date)],
                      ["Notes", e.notes],
                      ["Value", `₹${money(e.value)}`],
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
              )
            )}
          </Fold>
          <Fold title="Items, Batches and Bins" open summary={`${mayEdit ? lines.filter((l) => l.item).length : savedLines.length} lines · ₹${money(mayEdit ? total : Number(e?.value ?? 0))}`}>
            {mayEdit ? (
              <>
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th style={{ minWidth: 200 }}>Item</th>
                        <th style={{ minWidth: 150 }}>Batch No</th>
                        <th>Mfg Date</th>
                        <th>Expiry Date</th>
                        <th style={{ minWidth: 130 }}>Bin</th>
                        <th className="num">Qty</th>
                        <th>Unit</th>
                        <th className="num">Rate ₹</th>
                        <th className="num">Amount ₹</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {lines.map((l, k) => {
                        const item = itemOf(l.item);
                        const setLine = (patch: Partial<DraftLine>) => setLines((ls) => ls.map((x) => (x.key === l.key ? { ...x, ...patch } : x)));
                        const known = batches[l.item] ?? [];
                        const existing = l.batch.startsWith("b") ? known.find((b) => `b${b.id}` === l.batch) : undefined;
                        const isNew = l.batch.startsWith("n");
                        const batchOptions = [...known.map((b) => ({ value: `b${b.id}`, label: b.number })), ...(isNew ? [{ value: l.batch, label: l.batch.slice(1) }] : [])];
                        return (
                          <tr key={l.key} id={`os-line-${k + 1}`}>
                            <td>{k + 1}</td>
                            <td className="po-item">
                              <Combobox
                                value={l.item}
                                ariaLabel={`Item on line ${k + 1}`}
                                placeholder="Type to search items…"
                                onChange={(v) => setLine({ item: v, batch: "", mfg: "", expiry: "" })}
                                options={items.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))}
                                onType={findItems}
                              />
                              {item && (
                                <span className="small">
                                  {item.item_number}
                                  {item.hsn ? ` · HSN ${item.hsn}` : ""}
                                  {item.customer_goods ? ` · ${item.customer_name || "customer"}'s goods, quantity only` : ""}
                                </span>
                              )}
                            </td>
                            <td>
                              {item?.batch_tracked ? (
                                <>
                                  <Combobox
                                    value={l.batch}
                                    onChange={(v) => setLine({ batch: v })}
                                    ariaLabel={`Batch on line ${k + 1}`}
                                    placeholder="Pick or type a new one…"
                                    options={batchOptions}
                                    createHere={{ label: "New batch", pick: (typed) => setLine({ batch: `n${typed}` }) }}
                                  />
                                  {isNew && <span className="tag">New batch</span>}
                                </>
                              ) : (
                                item && <span className="small">No batches</span>
                              )}
                            </td>
                            <td>{isNew ? <input type="date" aria-label={`Mfg date on line ${k + 1}`} value={l.mfg} onChange={(ev) => setLine({ mfg: ev.target.value })} /> : shortDate(existing?.mfg_date ?? null)}</td>
                            <td>{isNew ? <input type="date" aria-label={`Expiry date on line ${k + 1}`} value={l.expiry} min={l.mfg || undefined} onChange={(ev) => setLine({ expiry: ev.target.value })} /> : shortDate(existing?.expiry_date ?? null)}</td>
                            <td>
                              <Combobox value={l.location} onChange={(v) => setLine({ location: v })} ariaLabel={`Bin on line ${k + 1}`} placeholder={branch ? "Bin or area…" : "Pick the Store first"} options={placeOptions} />
                            </td>
                            <td className="num">
                              <input className="num" inputMode="decimal" aria-label={`Qty on line ${k + 1}`} value={l.qty} onChange={(ev) => setLine({ qty: ev.target.value })} />
                            </td>
                            <td>{item?.stock_unit_name ?? ""}</td>
                            <td className="num">
                              {item?.customer_goods ? (
                                <span className="small">—</span>
                              ) : (
                                <input className="num" inputMode="decimal" aria-label={`Rate on line ${k + 1}`} value={l.rate} onChange={(ev) => setLine({ rate: ev.target.value })} />
                              )}
                            </td>
                            <td className="num">{money(amountOf(l))}</td>
                            <td>
                              <button type="button" className="link danger" aria-label="Remove line" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}>
                                Remove
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                    <tfoot>
                      <tr>
                        <td colSpan={9} className="num">
                          <b>Total</b>
                        </td>
                        <td className="num">
                          <b>{money(total)}</b>
                        </td>
                        <td />
                      </tr>
                    </tfoot>
                  </table>
                </div>
                <div className="buttons">
                  <button type="button" className="link" onClick={() => setLines((ls) => [...ls, emptyLine()])}>
                    + Add Line
                  </button>
                </div>
                <p className="small">
                  One line per batch per bin, in the item's stock unit. "Batch No" lists the item's batches; type a new number to add it with its Mfg and Expiry dates (blank Expiry is worked out from the item's best-before). Rate is per stock unit; each
                  batch in each bin keeps its own rate, and goes out later at that rate. A customer's own goods take no rate. "Actions ▾" reads lines from an Excel sheet with the columns of "Download Blank Sheet"; at most 1,000 lines per entry.
                </p>
              </>
            ) : (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th>Batch No</th>
                      <th>Mfg Date</th>
                      <th>Expiry Date</th>
                      <th>Bin</th>
                      <th className="num">Qty</th>
                      <th>Unit</th>
                      <th className="num">Rate ₹</th>
                      <th className="num">Amount ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {savedLines.map((l) => (
                      <tr key={l.id} id={`os-line-${l.position}`}>
                        <td>{l.position}</td>
                        <td>
                          <b>{l.item_name}</b>
                          <div className="small">
                            {l.item_number}
                            {l.hsn ? ` · HSN ${l.hsn}` : ""}
                            {l.customer_name ? ` · ${l.customer_name}'s goods` : ""}
                          </div>
                        </td>
                        <td>
                          {l.batch_number}
                          {l.new_batch && <span className="tag">New batch</span>}
                        </td>
                        <td>{shortDate(l.mfg_date)}</td>
                        <td>{shortDate(l.expiry_date)}</td>
                        <td>{l.location_name}</td>
                        <td className="num">{l.qty}</td>
                        <td>{l.unit_name}</td>
                        <td className="num">{l.customer_name ? "" : money(l.rate)}</td>
                        <td className="num">{l.customer_name ? "" : money(l.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td colSpan={9} className="num">
                        <b>Total</b>
                      </td>
                      <td className="num">
                        <b>{money(e?.value ?? "0")}</b>
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </Fold>
          {e && <StockEntries companyId={companyId} kind="opening_stock" id={e.id} stamp={e.status} />}
          {e ? <CheckBox check={e.check} here /> : <p className="small">Save the draft to see it checked against the opening balances of the stock ledgers.</p>}
        </div>
        <DocSide type="opening_stock" id={e?.id ?? null} onChange={() => setFiles((n) => n + 1)}>
          {e && (
            <>
              <SidePanel title="Details">
                <SideRows
                  rows={[
                    ["Made By", e.created_by_name],
                    ["Submitted By", e.submitted_by_name],
                  ]}
                />
              </SidePanel>
              <SidePanel title="Activity">
                <ChangeLog company={companyId} type="opening_stock" id={e.id} stamp={JSON.stringify(e) + files} />
              </SidePanel>
            </>
          )}
        </DocSide>
      </div>
    </section>
  );
}
