import { useCallback, useEffect, useState } from "react";
import { StockEntries } from "./StockEntries";
import { api, type SignedIn } from "./api";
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
import { LedgerPosting, MissingLedgersPopup, missingLedgersOf, type MissingLedgers } from "./LedgerPosting";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";

/** Entry > Stock > Stock Adjustment: our own goods counted more ("Gain") or less ("Shortage") than
 * the books show (Sidharth, 2026-12-08, mockups/stock-adjustment/2). Each line is one batch in one
 * bin. The rate comes from the stock itself and is greyed out: an existing batch's own cost, an
 * unbatched item's latest cost in the store; only a new batch's rate is typed, starting from the
 * item's last batch cost. Gains less shortages post Dr/Cr the item group's Stock Ledger against the
 * company's "Stock Adjustment" ledger. Only an Owner makes, submits or cancels it. */

type Line = {
  id: number;
  position: number;
  direction: "gain" | "short";
  item: number;
  item_name: string;
  item_number: string;
  hsn: string;
  batch_tracked: boolean;
  unit_name: string;
  location: number;
  location_name: string;
  batch: number | null;
  batch_number: string;
  new_batch: boolean;
  mfg_date: string | null;
  expiry_date: string | null;
  in_books: string | null;
  qty: string;
  rate: string;
  amount: string;
};
type Entry = {
  id: number;
  company: number;
  number: string;
  status: string;
  status_label: string;
  branch: number;
  branch_name: string;
  entry_date: string;
  reason: string;
  notes: string;
  value: string;
  gain?: string;
  short?: string;
  cancel_reason: string;
  created_by_name: string;
  created_at: string;
  submitted_at: string | null;
  submitted_by_name: string;
  line_count?: number;
  lines?: Line[];
};
type FormItem = { id: number; name: string; item_number: string; hsn: string; stock_unit_name: string; batch_tracked: boolean };
type Place = { id: number; name: string; kind: string };
type Setup = { books_start: string | null; reasons: string[]; branches: { id: number; name: string; is_active: boolean; places: Place[] }[]; items: FormItem[] };
type BatchRow = { id: number; number: string; mfg_date: string | null; expiry_date: string | null };
type Look = { in_books: string | null; rate: string | null; rate_from: string; rate_fixed: boolean };

const VIEWS: [string, string][] = [
  ["all", "All"],
  ["draft", "Draft"],
  ["submitted", "Submitted"],
  ["cancelled", "Cancelled"],
];
const DIRECTIONS = [
  { value: "gain", label: "Gain" },
  { value: "short", label: "Shortage" },
];
export const stockAdjustmentBase = (companyId: number) => `#/companies/${companyId}/stock-adjustments`;
const CRUMB = "Entry › Stock › Stock Adjustment";
const today = () => new Date().toLocaleDateString("en-CA");
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("-") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pillClass = (s: string) => (s === "submitted" ? "pill on" : s === "draft" ? "pill warn" : "pill");
const pdf = (id: number, download = false) => openTab(`/api/v1/stock-adjustments/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (id: number) => [
  { label: "Stock Adjustment Sheet", onClick: () => pdf(id) },
  { label: "Download PDF", onClick: () => pdf(id, true) },
];
const net = (v: string | number) => {
  const n = Number(v);
  return n < 0 ? `−${money(-n)}` : money(n);
};

export function StockAdjustmentPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <EntryView companyId={companyId} id={view} session={session} />;
  if (hashParam("form") === "new") return <EntryView companyId={companyId} id={0} session={session} />;
  return <EntryList companyId={companyId} session={session} />;
}

const COLUMNS: Column<Entry>[] = [
  { key: "number", label: "Entry No", fixed: true, text: (e) => e.number || "Draft", cell: (e) => <b>{e.number || "Draft"}</b> },
  { key: "entry_date", label: "Date", standard: true, text: (e) => shortDate(e.entry_date), cell: (e) => shortDate(e.entry_date) },
  { key: "branch", label: "Store", standard: true, text: (e) => e.branch_name, cell: (e) => e.branch_name },
  { key: "reason", label: "Reason", standard: true, text: (e) => e.reason, cell: (e) => e.reason },
  { key: "lines", label: "Lines", standard: true, num: true, sort: false, text: (e) => String(e.line_count ?? ""), cell: (e) => e.line_count ?? "" },
  { key: "value", label: "Net ₹", standard: true, num: true, text: (e) => net(e.value), cell: (e) => net(e.value) },
  { key: "status", label: "Status", standard: true, text: (e) => e.status_label, cell: (e) => <span className={pillClass(e.status)}>{e.status_label}</span> },
];

function EntryList({ companyId, session }: { companyId: number; session: SignedIn }) {
  const [view, setView] = useKept("StockAdjustment.view", hashParam("status") ?? "all");
  const list = useEntryList<Entry>({
    name: "StockAdjustment",
    list: "stock-adjustments",
    url: `v1/companies/${companyId}/stock-adjustments/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("StockAdjustment.selectedId", null);
  useCreated("stock_adjustment_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: "Stock adjustments", scope: "", load: list.load });
  const open = (id: number) => openTab(`${stockAdjustmentBase(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Stock Adjustment"
        crumbs={[{ label: "Entry › Stock", href: stockAdjustmentBase(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"} · our own goods counted more or less than the books`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {session.user.is_owner && (
              <button type="button" onClick={() => openTab(`${stockAdjustmentBase(companyId)}?form=new`)}>
                New Stock Adjustment
              </button>
            )}
          </>
        }
      />
      {list.error && <p className="error">{list.error}</p>}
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
                    No stock adjustments match.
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
          {!session.user.is_owner && <p className="small no-print">Only an Owner can make, submit or cancel a stock adjustment.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Stock adjustment details">
            <SidePanel title={selected.number || "Draft"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Store", selected.branch_name],
                  ["Date", shortDate(selected.entry_date)],
                  ["Reason", selected.reason],
                  ["Net", `₹${net(selected.value)}`],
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
              <ChangeLog company={companyId} type="stock_adjustment" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One entry ------------------------------------------------------------------------

/** batch: "" (none), "b<id>" (one in the Batches master) or "n<number>" (new, made on Submit).
 * inBooks, rateFixed and rateFrom come from the server's look-up for the line's item, batch and bin. */
type DraftLine = {
  key: number;
  direction: "gain" | "short";
  item: string;
  batch: string;
  mfg: string;
  expiry: string;
  location: string;
  qty: string;
  rate: string;
  inBooks: string | null;
  rateFixed: boolean;
  rateFrom: string;
};
let nextKey = 1;
const emptyLine = (): DraftLine => ({ key: nextKey++, direction: "gain", item: "", batch: "", mfg: "", expiry: "", location: "", qty: "", rate: "", inBooks: null, rateFixed: false, rateFrom: "" });
const linesOf = (e: Entry): DraftLine[] =>
  (e.lines ?? []).map((l) => ({
    key: nextKey++,
    direction: l.direction,
    item: String(l.item),
    batch: l.batch ? `b${l.batch}` : l.batch_number ? `n${l.batch_number}` : "",
    mfg: l.new_batch ? (l.mfg_date ?? "") : "",
    expiry: l.new_batch ? (l.expiry_date ?? "") : "",
    location: String(l.location),
    qty: l.qty,
    rate: l.rate,
    inBooks: l.in_books,
    rateFixed: l.direction === "short" || !l.new_batch,
    rateFrom: "",
  }));
const amountOf = (l: DraftLine) => Math.round(Number(l.qty || 0) * Number(l.rate || 0) * 100) / 100;
const signedAmount = (l: DraftLine) => (l.direction === "short" ? -amountOf(l) : amountOf(l));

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
  const base = stockAdjustmentBase(companyId);
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  const [branch, setBranch] = useState("");
  const [date, setDate] = useState(today());
  const [why, setWhy] = useState("Physical Count");
  const [notes, setNotes] = useState("");
  const [lines, setLines] = useState<DraftLine[]>(() => [emptyLine()]);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [saved, setSaved] = useState(0);
  const [busy, setBusy] = useState(false);
  const take = useCallback((x: Entry) => {
    setE(x);
    setBranch(String(x.branch));
    setDate(x.entry_date);
    setWhy(x.reason);
    setNotes(x.notes);
    setLines(linesOf(x));
  }, []);
  useEffect(() => {
    if (id) api<Entry>(`v1/stock-adjustments/${id}/`).then(take, (err) => setError(err));
  }, [id, take]);
  const draft = !e || e.status === "draft";
  const mayEdit = draft && session.user.is_owner;
  const setupUrl = `v1/companies/${companyId}/stock-adjustments/form/`;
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

  /** What the bin holds of the line's batch, and the rate: the stock's own cost (greyed out), or for
   * a new batch the item's last batch cost as a start. */
  const look = useCallback(
    (l: DraftLine) => {
      if (!l.item || !branch) return;
      const batch = l.batch.startsWith("b") ? l.batch.slice(1) : "";
      const q = `branch=${branch}&item=${l.item}&location=${l.location}&batch=${batch}&date=${date}`;
      api<Look>(`v1/companies/${companyId}/stock-adjustments/look/?${q}`).then(
        (got) =>
          setLines((ls) =>
            ls.map((x) => {
              if (x.key !== l.key || x.item !== l.item || x.batch !== l.batch || x.location !== l.location) return x;
              const fixed = got.rate_fixed || x.direction === "short";
              const rate = fixed ? (got.rate ?? "") : x.rate || (got.rate ?? "");
              return { ...x, inBooks: got.in_books, rate, rateFixed: fixed, rateFrom: got.rate_from };
            }),
          ),
        () => undefined,
      );
    },
    [branch, companyId, date],
  );
  const lookKey = lines.map((l) => `${l.key}:${l.item}:${l.batch}:${l.location}:${l.direction}`).join("|");
  useEffect(() => {
    if (mayEdit) lines.forEach(look);
    // Look again when a line's item, batch, bin or direction changes, or the store or date.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mayEdit, lookKey, look]);

  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Entry) => {
    take(x);
    setCancelling(false);
    setSaved((k) => k + 1);
    announceSaved("stock_adjustment_saved", { id: x.id, name: x.number || "Draft" });
    if (!id) window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base}?view=${x.id}`);
  };
  const refusal = (err: unknown) => {
    const missing = missingLedgersOf(err);
    if (missing) return setNoLedgers(missing);
    setError(err);
  };
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      branch: Number(branch) || null,
      entry_date: date,
      reason: why,
      notes,
      lines: lines
        .filter((l) => l.item)
        .map((l) => ({
          direction: l.direction,
          item: Number(l.item),
          location: Number(l.location) || null,
          batch: l.batch.startsWith("b") ? Number(l.batch.slice(1)) : null,
          batch_number: l.batch.startsWith("n") ? l.batch.slice(1) : "",
          mfg_date: l.batch.startsWith("n") && l.mfg ? l.mfg : null,
          expiry_date: l.batch.startsWith("n") && l.expiry ? l.expiry : null,
          qty: l.qty || "0",
          rate: l.direction === "short" || l.rate === "" ? null : l.rate,
        })),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/stock-adjustments/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/stock-adjustments/`, body));
    } catch (err) {
      refusal(err);
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!e) return;
    setError("");
    setBusy(true);
    try {
      done(await api<Entry>(`v1/stock-adjustments/${e.id}/cancel/`, { reason }));
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  if (id && !e)
    return (
      <section className="page">
        <PageHeader title="Stock Adjustment" crumbs={[{ label: CRUMB, href: base }]} />
        <ErrorNote error={error} />
      </section>
    );
  const status = e?.status ?? "draft";
  const branches = setup?.branches ?? [];
  const places = branches.find((b) => String(b.id) === branch)?.places ?? [];
  const placeOptions = places.map((p) => ({ value: String(p.id), label: p.name, hint: p.kind === "area" ? "Area" : "Bin" }));
  const itemOf = (v: string) => items.find((i) => String(i.id) === v);
  const savedLines = e?.lines ?? [];
  const filled = lines.filter((l) => l.item);
  const gain = filled.filter((l) => l.direction === "gain").reduce((s, l) => s + amountOf(l), 0);
  const short = filled.filter((l) => l.direction === "short").reduce((s, l) => s + amountOf(l), 0);
  const total = filled.reduce((s, l) => s + signedAmount(l), 0);
  const title = e?.number ? `Stock Adjustment ${e.number}` : e ? "Stock Adjustment (Draft)" : "New Stock Adjustment";
  const shownNet = mayEdit ? total : Number(e?.value ?? 0);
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
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <p className="doc-title">{e ? `${e.branch_name} · ${shortDate(e.entry_date)} · ${e.reason}` : "Stock Adjustment"}</p>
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
              <p className="small">{status === "submitted" ? "The goods and the ledger entries are reversed. This is refused once gained goods have been used." : "The draft is set aside."}</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" disabled={busy} onClick={cancel}>
                  Cancel Stock Adjustment
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Stock Adjustment" open summary={e ? `${e.branch_name} · ${shortDate(e.entry_date)}` : ""}>
            {mayEdit ? (
              <div className="item-fields">
                <label>
                  <span className="req">Store</span>
                  <Combobox value={branch} onChange={setBranch} required options={branches.filter((b) => b.is_active || String(b.id) === branch).map((b) => ({ value: String(b.id), label: b.name }))} />
                </label>
                <label>
                  <span className="req">Date</span>
                  <input type="date" value={date} min={setup?.books_start ?? undefined} onChange={(ev) => setDate(ev.target.value)} />
                </label>
                <label>
                  <span className="req">Reason</span>
                  <input list="sa-reasons" value={why} placeholder="e.g. Physical Count" onChange={(ev) => setWhy(ev.target.value)} />
                  <datalist id="sa-reasons">
                    {(setup?.reasons ?? []).map((r) => (
                      <option key={r} value={r} />
                    ))}
                  </datalist>
                </label>
                <label className="wide">
                  Notes
                  <input value={notes} placeholder="e.g. Count of godown 1 on 07-12-2026; two bags found behind rack A-02" onChange={(ev) => setNotes(ev.target.value)} />
                </label>
              </div>
            ) : (
              e && (
                <dl className="kv">
                  {(
                    [
                      ["Store", e.branch_name],
                      ["Date", shortDate(e.entry_date)],
                      ["Reason", e.reason],
                      ["Notes", e.notes],
                      ["Net", `₹${net(e.value)}`],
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
          <Fold title="Items, Batches and Bins" open summary={`${mayEdit ? filled.length : savedLines.length} lines · net ₹${net(shownNet)}`}>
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
                        <th style={{ minWidth: 120 }}>Gain / Short</th>
                        <th className="num">In Books</th>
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
                        const short = l.direction === "short";
                        const batchOptions = [...known.map((b) => ({ value: `b${b.id}`, label: b.number })), ...(isNew ? [{ value: l.batch, label: l.batch.slice(1) }] : [])];
                        return (
                          <tr key={l.key} id={`sa-line-${k + 1}`}>
                            <td>{k + 1}</td>
                            <td className="po-item">
                              <Combobox
                                value={l.item}
                                ariaLabel={`Item on line ${k + 1}`}
                                placeholder="Type to search items…"
                                onChange={(v) => setLine({ item: v, batch: "", mfg: "", expiry: "", rate: "", inBooks: null, rateFixed: false, rateFrom: "" })}
                                options={items.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))}
                                onType={findItems}
                              />
                              {item && (
                                <span className="small">
                                  {item.item_number}
                                  {item.hsn ? ` · HSN ${item.hsn}` : ""}
                                </span>
                              )}
                            </td>
                            <td>
                              {item?.batch_tracked ? (
                                <>
                                  <Combobox
                                    value={l.batch}
                                    onChange={(v) => setLine({ batch: v, rate: "" })}
                                    ariaLabel={`Batch on line ${k + 1}`}
                                    placeholder={short ? "Pick the batch…" : "Pick or type a new one…"}
                                    options={batchOptions}
                                    createHere={short ? undefined : { label: "New batch", pick: (typed) => setLine({ batch: `n${typed}`, rate: "" }) }}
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
                            <td>
                              <Combobox
                                value={l.direction}
                                onChange={(v) => setLine(v === "short" && isNew ? { direction: "short", batch: "", mfg: "", expiry: "", rate: "" } : { direction: v as DraftLine["direction"] })}
                                ariaLabel={`Gain or shortage on line ${k + 1}`}
                                options={DIRECTIONS}
                              />
                            </td>
                            <td className="num">{l.inBooks ?? ""}</td>
                            <td className="num">
                              <input className={short ? "num error" : "num"} inputMode="decimal" aria-label={`Qty on line ${k + 1}`} value={l.qty} onChange={(ev) => setLine({ qty: ev.target.value })} />
                            </td>
                            <td>{item?.stock_unit_name ?? ""}</td>
                            <td className="num">
                              <input
                                className="num"
                                inputMode="decimal"
                                aria-label={`Rate on line ${k + 1}`}
                                value={l.rate}
                                readOnly={l.rateFixed || short}
                                disabled={l.rateFixed || short}
                                onChange={(ev) => setLine({ rate: ev.target.value })}
                              />
                              {l.rateFrom && <span className="small">{short ? `${l.rateFrom}, fixed on Submit` : l.rateFrom}</span>}
                            </td>
                            <td className={short ? "num error" : "num"}>{net(signedAmount(l))}</td>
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
                        <td colSpan={11} className="num">
                          <b>Net</b>
                          <span className="small">
                            {" "}
                            (gain {money(gain)} · short {money(short)})
                          </span>
                        </td>
                        <td className="num">
                          <b>{net(total)}</b>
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
                  One line per batch per bin, in the item's stock unit. "Gain" adds stock found; "Shortage" takes out stock that is missing. "In Books" is what the bin holds of that batch on the date. The rate comes from the stock and is greyed out: an existing
                  batch's own cost, or an item without batches at its latest cost in the store. Only a new batch (type its number in "Batch No") takes a typed rate, starting from the item's last batch cost. A shortage's exact cost is fixed on Submit.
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
                      <th>Gain / Short</th>
                      <th className="num">Qty</th>
                      <th>Unit</th>
                      <th className="num">Rate ₹</th>
                      <th className="num">Amount ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {savedLines.map((l) => (
                      <tr key={l.id} id={`sa-line-${l.position}`}>
                        <td>{l.position}</td>
                        <td>
                          <b>{l.item_name}</b>
                          <div className="small">
                            {l.item_number}
                            {l.hsn ? ` · HSN ${l.hsn}` : ""}
                          </div>
                        </td>
                        <td>
                          {l.batch_number}
                          {l.new_batch && <span className="tag">New batch</span>}
                        </td>
                        <td>{shortDate(l.mfg_date)}</td>
                        <td>{shortDate(l.expiry_date)}</td>
                        <td>{l.location_name}</td>
                        <td>{l.direction === "short" ? <span className="error">Shortage</span> : "Gain"}</td>
                        <td className="num">{l.direction === "short" ? `−${l.qty}` : l.qty}</td>
                        <td>{l.unit_name}</td>
                        <td className="num">{money(l.rate)}</td>
                        <td className={l.direction === "short" ? "num error" : "num"}>{l.direction === "short" ? `−${money(l.amount)}` : money(l.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td colSpan={10} className="num">
                        <b>Net</b>
                        {e?.gain !== undefined && (
                          <span className="small">
                            {" "}
                            (gain {money(e.gain)} · short {money(e.short ?? "0")})
                          </span>
                        )}
                      </td>
                      <td className="num">
                        <b>{net(e?.value ?? "0")}</b>
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            )}
          </Fold>
          {e && <LedgerPosting url={`v1/stock-adjustments/${e.id}/ledger-posting/`} stamp={`${saved}-${e.status}`} />}
          {e && <StockEntries companyId={companyId} kind="stock_adjustment" id={e.id} stamp={e.status} />}
        </div>
        <DocSide type="stock_adjustment" id={e?.id ?? null} onChange={() => setFiles((n) => n + 1)}>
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
                <ChangeLog company={companyId} type="stock_adjustment" id={e.id} stamp={JSON.stringify(e) + files} />
              </SidePanel>
            </>
          )}
        </DocSide>
      </div>
      {noLedgers && <MissingLedgersPopup refusal={noLedgers} document="the stock adjustment" onClose={() => setNoLedgers(null)} />}
    </section>
  );
}
