import { ItemLink } from "./ItemLink";
import { useCallback, useEffect, useState } from "react";
import { StockEntries } from "./StockEntries";
import { api, ApiError, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { money } from "./Companies";
import { announceSaved, closeThisTab, itemCreatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { LedgerPosting, MissingLedgersPopup, missingLedgersOf, type MissingLedgers } from "./LedgerPosting";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { PackagesBox, type PackageRow } from "./GoodsReceipts";
import { BAG_PRINT, BagLabelPrint, labelSize, RetentionSamplePrint, retainUntil, SAMPLE_PRINT, type LabelSize, type SampleRow } from "./GrnPrint";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Stock > Stock Adjustment: our own goods counted more ("Gain") or less ("Shortage") than
 * the books show (Sidharth, 2026-12-08, mockups/stock-adjustment/2). Each line is one batch in one
 * bin. The rate comes from the stock itself and is greyed out: an existing batch's own cost, an
 * unbatched item's latest cost in the store; only a new batch's rate is typed, starting from the
 * item's last batch cost. Gains less shortages post Dr/Cr the item group's Stock Ledger against the
 * company's "Stock Adjustment" ledger. Only an Owner makes, submits or cancels it. */

type Bin = {
  id: number;
  location: number;
  location_name: string;
  batch: number | null;
  batch_number: string;
  new_batch: boolean;
  mfg_date: string | null;
  expiry_date: string | null;
  in_books: string | null;
  packages: number | null;
  package_type: string;
  package_type_label: string;
  package_qty: string | null;
  package: number | null;
  package_number: string;
  package_text: string;
  qty: string;
  rate: string;
  amount: string;
};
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
  qty: string;
  rate: string;
  amount: string;
  bins: Bin[];
};
type Entry = {
  id: number;
  company: number;
  company_name?: string;
  branch_title?: string;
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
  packages?: PackageRow[];
};
type FormItem = { id: number; name: string; item_number: string; hsn: string; stock_unit_name: string; batch_tracked: boolean };
type Place = { id: number; name: string; kind: string };
type Setup = { books_start: string | null; reasons: string[]; package_types: { id: string; name: string }[]; branches: { id: number; name: string; is_active: boolean; places: Place[] }[]; items: FormItem[] };
type BatchRow = { id: number; number: string; mfg_date: string | null; expiry_date: string | null };
type Bag = { id: number; number: string; label: string; left: string; text: string };
type Look = { in_books: string | null; bags: Bag[]; rate: string | null; rate_from: string; rate_fixed: boolean };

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
const net = (v: string | number) => {
  const n = Number(v);
  return n < 0 ? `−${money(-n)}` : money(n);
};

export function StockAdjustmentPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  const print = hashParam("print");
  const bagSize = labelSize(print, BAG_PRINT);
  const sampleSize = labelSize(print, SAMPLE_PRINT);
  if (view > 0 && bagSize) return <Labels id={view} size={bagSize} />;
  if (view > 0 && sampleSize) return <Samples id={view} size={sampleSize} />;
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

// Bag labels ---------------------------------------------------------------------------

/** The Goods Receipt's bag labels for the bags this adjustment numbered; `only` = ticked bags. */
function Labels({ id, size }: { id: number; size: LabelSize }) {
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Entry>(`v1/stock-adjustments/${id}/`).then(setE, setError);
  }, [id]);
  if (!e)
    return (
      <section className="page">
        <ErrorNote error={error} />
      </section>
    );
  const only = (hashParam("only") ?? "").split(",").map(Number).filter(Boolean);
  const bags = (e.packages ?? []).filter((k) => !only.length || only.includes(k.id));
  return <BagLabelPrint size={size} co={`${e.company_name ?? ""} (${e.branch_name})`} foot={`${shortDate(e.entry_date)} · ${e.number}`} number={e.number} bags={bags} />;
}

/** The batches this adjustment made (new batches found), one row per item and batch. */
export function newBatchRows(e: Entry, sampledOn: string): SampleRow[] {
  const rows: SampleRow[] = [];
  for (const l of e.lines ?? []) {
    if (l.direction !== "gain") continue;
    for (const b of l.bins) {
      const key = `${l.item_number}|${b.batch_number}`;
      if (!b.new_batch || !b.batch_number || rows.some((x) => x.key === key)) continue;
      rows.push({ key, item_name: l.item_name, item_number: l.item_number, batch: b.batch, batch_number: b.batch_number, mfg: b.mfg_date, expiry: b.expiry_date, order: "", tick: true, retain: retainUntil(b.expiry_date, sampledOn) });
    }
  }
  return rows;
}

/** The Goods Receipt's retention sample labels, for the new batches this adjustment made. */
function Samples({ id, size }: { id: number; size: LabelSize }) {
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Entry>(`v1/stock-adjustments/${id}/`).then(setE, setError);
  }, [id]);
  useEffect(() => {
    document.body.classList.add("printing-doc");
    return () => document.body.classList.remove("printing-doc");
  }, []);
  useEffect(() => {
    if (e) document.title = `Retention sample labels ${e.number}`;
  }, [e]);
  if (!e)
    return (
      <section className="page">
        <ErrorNote error={error} />
      </section>
    );
  return (
    <RetentionSamplePrint
      size={size}
      co={e.branch_title || e.company_name || ""}
      number={e.number}
      from={e.reason ? `Stock Adjustment · ${e.reason}` : "Stock Adjustment"}
      start={(on) => newBatchRows(e, on)}
      facts={() => [["Entry", `Stock Adjustment ${e.number}`], ...(e.reason ? [["Reason", e.reason] as [string, string]] : [])]}
    />
  );
}

// One entry ------------------------------------------------------------------------

/** One bin row, as on the Goods Receipt's "Put away into bins". batch: "" (none), "b<id>" (in the
 * Batches master) or "n<number>" (new, made on Submit). A gain gives its bags (pkgs × pkgType ×
 * pkgQty = qty); a shortage names the bag it is missing from (bag) and how much (qty). inBooks,
 * bags, rate and rateFixed come from the server's look-up of the row's bin and batch. */
type DraftBin = {
  key: number;
  location: string;
  batch: string;
  mfg: string;
  expiry: string;
  pkgs: string;
  pkgType: string;
  pkgQty: string;
  bag: string;
  qty: string;
  inBooks: string | null;
  bags: Bag[];
  rate: string;
  rateFixed: boolean;
  rateFrom: string;
};
type DraftLine = { key: number; direction: "gain" | "short"; item: string; rate: string; bins: DraftBin[] };
let nextKey = 1;
const emptyBin = (from?: DraftBin): DraftBin => ({
  key: nextKey++,
  location: from?.location ?? "",
  batch: from?.batch ?? "",
  mfg: "",
  expiry: "",
  pkgs: "",
  pkgType: from?.pkgType ?? "bag",
  pkgQty: "",
  bag: "",
  qty: "",
  inBooks: from?.inBooks ?? null,
  bags: from?.bags ?? [],
  rate: from?.rate ?? "",
  rateFixed: from?.rateFixed ?? false,
  rateFrom: from?.rateFrom ?? "",
});
const emptyLine = (): DraftLine => ({ key: nextKey++, direction: "gain", item: "", rate: "", bins: [emptyBin()] });
const linesOf = (e: Entry): DraftLine[] =>
  (e.lines ?? []).map((l) => ({
    key: nextKey++,
    direction: l.direction,
    item: String(l.item),
    rate: l.direction === "gain" && l.bins.some((b) => b.new_batch) ? l.rate : "",
    bins: l.bins.map((b) => ({
      key: nextKey++,
      location: String(b.location),
      batch: b.batch ? `b${b.batch}` : b.batch_number ? `n${b.batch_number}` : "",
      mfg: b.new_batch ? (b.mfg_date ?? "") : "",
      expiry: b.new_batch ? (b.expiry_date ?? "") : "",
      pkgs: b.packages ? String(b.packages) : "",
      pkgType: b.package_type || "bag",
      pkgQty: b.package_qty ?? "",
      bag: b.package ? String(b.package) : "",
      qty: b.qty,
      inBooks: b.in_books,
      bags: [],
      rate: b.rate,
      rateFixed: !b.new_batch,
      rateFrom: "",
    })),
  }));
const num = (v: string) => Number(v || 0);
const round6 = (n: number) => Math.round(n * 1e6) / 1e6;
const q3 = (n: number | string) => Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
/** A gain row's quantity is its bags; a shortage row's is what is missing. */
const binQty = (l: DraftLine, b: DraftBin) => (l.direction === "gain" ? round6(num(b.pkgs) * num(b.pkgQty)) : num(b.qty));
const binRate = (l: DraftLine, b: DraftBin) => (l.direction === "short" || b.rateFixed ? num(b.rate) : num(l.rate));
const binAmount = (l: DraftLine, b: DraftBin) => Math.round(binQty(l, b) * binRate(l, b) * 100) / 100;
const lineQty = (l: DraftLine) => round6(l.bins.reduce((s, b) => s + binQty(l, b), 0));
const lineAmount = (l: DraftLine) => Math.round(l.bins.reduce((s, b) => s + binAmount(l, b), 0) * 100) / 100;
const signedAmount = (l: DraftLine) => (l.direction === "short" ? -lineAmount(l) : lineAmount(l));
/** A line's rate is typed only for a new batch (or an item never in stock); else it comes from the stock. */
const typedRate = (l: DraftLine) => l.direction === "gain" && l.bins.some((b) => !b.rateFixed);
/** What is wrong with a line's bins, for its folded row ("" when fine). */
function binProblem(l: DraftLine, batchTracked: boolean): string {
  if (!l.bins.length) return "no bins";
  if (l.bins.some((b) => !b.location)) return "Bin missing";
  if (batchTracked && l.bins.some((b) => !b.batch)) return "Batch No missing";
  if (l.direction === "gain" && l.bins.some((b) => !(num(b.pkgs) > 0 && b.pkgType && num(b.pkgQty) > 0))) return "bags missing";
  if (l.direction === "short" && l.bins.some((b) => !(num(b.qty) > 0))) return "missing quantity not given";
  if (l.direction === "short" && l.bins.some((b) => b.bags.length > 0 && !b.bag)) return "tick the bag";
  return "";
}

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
  const [openBins, setOpenBins] = useState<number | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [saved, setSaved] = useState(0);
  const [ticked, setTicked] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  const take = useCallback((x: Entry) => {
    setE(x);
    setBranch(String(x.branch));
    setDate(x.entry_date);
    setWhy(x.reason);
    setNotes(x.notes);
    setLines(linesOf(x));
    setOpenBins(null);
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
  const itemOf = (v: string) => items.find((i) => String(i.id) === v);

  /** A bin row's look-up: what the bin holds of its batch, its bags, and the rate (the stock's own
   * cost, greyed out; or for a new batch the item's last batch cost as the line's starting rate). */
  const look = useCallback(
    (l: DraftLine, b: DraftBin) => {
      if (!l.item || !branch) return;
      const batch = b.batch.startsWith("b") ? b.batch.slice(1) : "";
      const q = `branch=${branch}&item=${l.item}&location=${b.location}&batch=${batch}&date=${date}`;
      api<Look>(`v1/companies/${companyId}/stock-adjustments/look/?${q}`).then(
        (got) =>
          setLines((ls) =>
            ls.map((x) => {
              if (x.key !== l.key || x.item !== l.item) return x;
              const bins = x.bins.map((y) =>
                y.key !== b.key || y.batch !== b.batch || y.location !== b.location
                  ? y
                  : { ...y, inBooks: got.in_books, bags: got.bags, rate: got.rate ?? "", rateFixed: got.rate_fixed, rateFrom: got.rate_from, bag: got.bags.some((k) => String(k.id) === y.bag) ? y.bag : "" },
              );
              const rate = !got.rate_fixed && !x.rate && x.direction === "gain" ? (got.rate ?? "") : x.rate;
              return { ...x, rate, bins };
            }),
          ),
        () => undefined,
      );
    },
    [branch, companyId, date],
  );
  const lookKey = lines.map((l) => `${l.key}:${l.item}:${l.direction}:` + l.bins.map((b) => `${b.key}/${b.location}/${b.batch}`).join(",")).join("|");
  useEffect(() => {
    if (mayEdit) lines.forEach((l) => l.bins.forEach((b) => look(l, b)));
    // Look again when a row's bin or batch changes, or the line's item, or the store or date.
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
          rate: typedRate(l) && l.rate !== "" ? l.rate : null,
          bins: l.bins.map((b) => ({
            location: Number(b.location) || null,
            batch: b.batch.startsWith("b") ? Number(b.batch.slice(1)) : null,
            batch_number: b.batch.startsWith("n") ? b.batch.slice(1) : "",
            mfg_date: b.batch.startsWith("n") && b.mfg ? b.mfg : null,
            expiry_date: b.batch.startsWith("n") && b.expiry ? b.expiry : null,
            ...(l.direction === "gain"
              ? { packages: Number(b.pkgs) || null, package_type: b.pkgType, package_qty: b.pkgQty || null }
              : { package: Number(b.bag) || null, qty: b.qty || null }),
          })),
        })),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/stock-adjustments/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/stock-adjustments/`, body));
    } catch (err) {
      // A refused Submit (missing ledgers, attachments) still saved the draft: read it again, so
      // pressing Submit once more submits that draft and does not make a second one (2026-12-09).
      const kept = err instanceof ApiError ? (err.data as { id?: number } | undefined)?.id : undefined;
      if (submit && (kept || current)) api<Entry>(`v1/stock-adjustments/${kept || current}/`).then(done, () => undefined);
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
  const typeOptions = (setup?.package_types ?? []).map((t) => ({ value: t.id, label: t.name }));
  const typeName = (v: string) => (setup?.package_types ?? []).find((t) => t.id === v)?.name ?? v;
  const savedLines = e?.lines ?? [];
  const filled = lines.filter((l) => l.item);
  const gain = filled.filter((l) => l.direction === "gain").reduce((s, l) => s + lineAmount(l), 0);
  const short = filled.filter((l) => l.direction === "short").reduce((s, l) => s + lineAmount(l), 0);
  const total = filled.reduce((s, l) => s + signedAmount(l), 0);
  const title = e?.number ? `Stock Adjustment ${e.number}` : e ? "Stock Adjustment (Draft)" : "New Stock Adjustment";
  const shownNet = mayEdit ? total : Number(e?.value ?? 0);
  const bagsMade = e?.packages ?? [];
  const labels = (size: LabelSize) => openTab(`${base}?view=${e?.id}&print=${BAG_PRINT[size]}${ticked.length ? `&only=${ticked.join(",")}` : ""}`);
  // Retention samples are kept of each NEW batch found, once Submit has made it (Sidharth, 2026-12-08).
  const newBatches = !!e && e.status === "submitted" && newBatchRows(e, "").length > 0;
  const noSamples = e?.status !== "submitted" ? "Labels print after Submit" : "Only for a new batch found";
  const samples = (size: LabelSize) => openTab(`${base}?view=${e?.id}&print=${SAMPLE_PRINT[size]}`);
  const printItems = e
    ? [
        { label: "Stock Adjustment Sheet", onClick: () => pdf(e.id) },
        { label: "Bag Labels (label printer, 100 × 50 mm)", onClick: () => labels("big"), disabled: !bagsMade.length, title: bagsMade.length ? undefined : "Bags are numbered on Submit" },
        { label: "Bag Labels (small label printer, 38 × 25 mm)", onClick: () => labels("small"), disabled: !bagsMade.length, title: bagsMade.length ? undefined : "Bags are numbered on Submit" },
        { label: "Bag Labels (A4 sheet, 24 a page)", onClick: () => labels("sheet"), disabled: !bagsMade.length, title: bagsMade.length ? undefined : "Bags are numbered on Submit" },
        { label: "Retention Sample Labels (label printer, 100 × 50 mm)", onClick: () => samples("big"), disabled: !newBatches, title: newBatches ? undefined : noSamples },
        { label: "Retention Sample Labels (small label printer, 38 × 25 mm)", onClick: () => samples("small"), disabled: !newBatches, title: newBatches ? undefined : noSamples },
        { label: "Retention Sample Labels (A4 sheet, 24 per page)", onClick: () => samples("sheet"), disabled: !newBatches, title: newBatches ? undefined : noSamples },
        { label: "Download PDF", onClick: () => pdf(e.id, true) },
      ]
    : [];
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
            {e && <ActionsMenu label="Print" items={printItems} />}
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
            <FoldAllBoxes />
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
              <p className="small">{status === "submitted" ? "The goods, the bags and the ledger entries are reversed. This is refused once gained goods have been used." : "The draft is set aside."}</p>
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
          <Fold title="Items" open summary={`${mayEdit ? filled.length : savedLines.length} lines · net ₹${net(shownNet)}`}>
            {mayEdit ? (
              <>
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th style={{ minWidth: 240 }}>Item</th>
                        <th style={{ minWidth: 130 }}>Gain / Short</th>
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
                        const shortLine = l.direction === "short";
                        const typed = typedRate(l);
                        const avg = lineQty(l) ? lineAmount(l) / lineQty(l) : 0;
                        const fixedFrom = l.bins.find((b) => b.rateFrom)?.rateFrom ?? "";
                        return [
                          <tr key={l.key} id={`sa-line-${k + 1}`} className={shortLine ? "row-short" : undefined}>
                            <td>{k + 1}</td>
                            <td className="po-item">
                              <Combobox
                                value={l.item}
                                ariaLabel={`Item on line ${k + 1}`}
                                placeholder="Type to search items…"
                                onChange={(v) => {
                                  setLine({ item: v, rate: "", bins: [emptyBin()] });
                                  setOpenBins(l.key);
                                }}
                                options={items.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))}
                                onType={findItems}
                                create={session.permissions.includes("masters.edit") ? itemCreatable(() => undefined) : undefined}
                              />
                              {item && (
                                <span className="small">
                                  {item.item_number}
                                  {item.hsn ? ` · HSN ${item.hsn}` : ""}
                                  {item.batch_tracked ? " · batch-tracked" : ""}
                                </span>
                              )}
                            </td>
                            <td>
                              <Combobox
                                value={l.direction}
                                onChange={(v) => {
                                  setLine({ direction: v as DraftLine["direction"], rate: "", bins: [emptyBin()] });
                                  setOpenBins(l.key);
                                }}
                                ariaLabel={`Gain or shortage on line ${k + 1}`}
                                options={DIRECTIONS}
                              />
                            </td>
                            <td className={shortLine ? "num error" : "num"}>
                              <b>{shortLine ? `−${q3(lineQty(l))}` : q3(lineQty(l))}</b>
                            </td>
                            <td>{item?.stock_unit_name ?? ""}</td>
                            <td className="num">
                              {typed ? (
                                <>
                                  <input className="num" inputMode="decimal" aria-label={`Rate on line ${k + 1}`} value={l.rate} onChange={(ev) => setLine({ rate: ev.target.value })} />
                                  <span className="small">new batch: last batch's cost</span>
                                </>
                              ) : (
                                <>
                                  <input className="num" aria-label={`Rate on line ${k + 1}`} value={avg ? avg.toFixed(2) : ""} readOnly disabled />
                                  {fixedFrom && <span className="small">{shortLine ? `${fixedFrom}, fixed on Submit` : fixedFrom}</span>}
                                </>
                              )}
                            </td>
                            <td className={shortLine ? "num error" : "num"}>{net(signedAmount(l))}</td>
                            <td>
                              <button type="button" className="link danger" aria-label="Remove line" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}>
                                ×
                              </button>
                            </td>
                          </tr>,
                          item && (
                            <tr key={`${l.key}-bins`} className="grn-put-row">
                              <td />
                              <td colSpan={7}>
                                {openBins === l.key ? (
                                  <BinsEditor
                                    line={l}
                                    item={item}
                                    batches={batches[l.item] ?? []}
                                    placeOptions={placeOptions}
                                    typeOptions={typeOptions}
                                    onChange={(key, patch) => setLine({ bins: l.bins.map((b) => (b.key === key ? { ...b, ...patch } : b)) })}
                                    onAdd={() => setLine({ bins: [...l.bins, emptyBin(l.bins[l.bins.length - 1])] })}
                                    onRemove={(key) => setLine({ bins: l.bins.filter((b) => b.key !== key) })}
                                    onDone={() => setOpenBins(null)}
                                  />
                                ) : (
                                  <BinsFolded line={l} item={item} batches={batches[l.item] ?? []} typeName={typeName} onEdit={() => setOpenBins(l.key)} />
                                )}
                              </td>
                            </tr>
                          ),
                        ];
                      })}
                    </tbody>
                    <tfoot>
                      <tr>
                        <td colSpan={6} className="num">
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
                  <button
                    type="button"
                    className="link"
                    onClick={() => {
                      const l = emptyLine();
                      setLines((ls) => [...ls, l]);
                      setOpenBins(l.key);
                    }}
                  >
                    + Add Line
                  </button>
                </div>
                <p className="small">
                  One line per item, "Gain" for stock found or "Shortage" for stock missing; "Edit bins" says where, as on the Goods Receipt. A gain's bags are required: Packages × Package Type × Qty per Package give the quantity, and bags of
                  another weight are another row. A shortage ticks the bag the goods are missing from (all of it, or type the part missing). The rate comes from the stock and is greyed out; only a new batch takes the typed rate, starting from
                  the item's last batch cost.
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
                      <th>Bin</th>
                      <th>Bags</th>
                      <th>Gain / Short</th>
                      <th className="num">Qty</th>
                      <th>Unit</th>
                      <th className="num">Rate ₹</th>
                      <th className="num">Amount ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {savedLines.flatMap((l) =>
                      l.bins.map((b, n) => {
                        const sh = l.direction === "short";
                        return (
                          <tr key={b.id} id={n === 0 ? `sa-line-${l.position}` : undefined}>
                            <td>{n === 0 ? l.position : ""}</td>
                            <td>
                              {n === 0 && (
                                <>
                                  <ItemLink id={l.item} name={l.item_name} />
                                  <div className="small">
                                    {l.item_number}
                                    {l.hsn ? ` · HSN ${l.hsn}` : ""}
                                  </div>
                                </>
                              )}
                            </td>
                            <td>
                              {b.batch_number}
                              {b.new_batch && <span className="tag">New batch</span>}
                            </td>
                            <td>{b.location_name}</td>
                            <td>{b.packages ? `${b.packages} × ${b.package_type_label} × ${q3(b.package_qty ?? "0")} ${l.unit_name}` : b.package_text}</td>
                            <td>{n === 0 ? sh ? <span className="error">Shortage</span> : "Gain" : ""}</td>
                            <td className={sh ? "num error" : "num"}>{sh ? `−${q3(b.qty)}` : q3(b.qty)}</td>
                            <td>{l.unit_name}</td>
                            <td className="num">{money(b.rate)}</td>
                            <td className={sh ? "num error" : "num"}>{sh ? `−${money(b.amount)}` : money(b.amount)}</td>
                          </tr>
                        );
                      }),
                    )}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td colSpan={9} className="num">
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
          {bagsMade.length > 0 && <PackagesBox rows={bagsMade} ticked={ticked} onTick={setTicked} />}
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

/** A line's bins folded to one row, as on the Goods Receipt (Sidharth, 2026-11-17). */
function BinsFolded(props: { line: DraftLine; item: FormItem; batches: BatchRow[]; typeName: (v: string) => string; onEdit: () => void }) {
  const { line: l, item } = props;
  const problem = binProblem(l, item.batch_tracked);
  const unit = item.stock_unit_name;
  const bins = new Set(l.bins.map((b) => b.location).filter(Boolean)).size;
  const names = [...new Set(l.bins.map((b) => (b.batch.startsWith("b") ? props.batches.find((x) => `b${x.id}` === b.batch)?.number : b.batch.slice(1))).filter(Boolean))];
  const bagCount = l.direction === "gain" ? l.bins.reduce((s, b) => s + num(b.pkgs), 0) : l.bins.filter((b) => b.bag).length;
  const facts = [bins && `${bins} ${bins === 1 ? "bin" : "bins"}`, names.length && (names.length > 2 ? `${names.length} batches` : names.join(", ")), bagCount && `${bagCount} ${bagCount === 1 ? "bag" : "bags"}`].filter(Boolean);
  const what = `${q3(lineQty(l))} ${unit} ${l.direction === "gain" ? "found" : "short"}`;
  return (
    <div className={problem ? "grn-bins-line bad" : "grn-bins-line"}>
      <span className={problem ? "bad-note" : "ok-note"}>{problem ? `Bins: ${what} · ${problem}` : `✓ Bins: ${what}`}</span>
      <span className="small-inline">
        {facts.join(" · ")}
        <button type="button" className="link" onClick={props.onEdit}>
          Edit bins
        </button>
      </span>
    </div>
  );
}

/** The Goods Receipt's "Put away into bins" for a gain; "Take from bins" for a shortage, picking the
 * bag ("PK-000414 · 25.000 Kg") the goods are missing from. */
function BinsEditor(props: {
  line: DraftLine;
  item: FormItem;
  batches: BatchRow[];
  placeOptions: { value: string; label: string; hint?: string }[];
  typeOptions: { value: string; label: string }[];
  onChange: (key: number, patch: Partial<DraftBin>) => void;
  onAdd: () => void;
  onRemove: (key: number) => void;
  onDone: () => void;
}) {
  const { line: l, item } = props;
  const gain = l.direction === "gain";
  const unit = item.stock_unit_name;
  const problem = binProblem(l, item.batch_tracked);
  const typedNew = [...new Set(l.bins.filter((b) => b.batch.startsWith("n")).map((b) => b.batch.slice(1)))];
  const batchOptions = [
    ...props.batches.map((b) => ({ value: `b${b.id}`, label: b.number, hint: b.expiry_date ? `exp ${shortDate(b.expiry_date)}` : undefined })),
    ...(gain ? typedNew.filter((n) => !props.batches.some((b) => b.number.toLowerCase() === n.toLowerCase())).map((n) => ({ value: `n${n}`, label: n, hint: "New batch" })) : []),
  ];
  const bagCount = gain ? l.bins.reduce((s, b) => s + num(b.pkgs), 0) : l.bins.filter((b) => b.bag).length;
  return (
    <div className={gain ? "grn-put" : "grn-put grn-take"}>
      <div className="grn-put-head">
        <b>{gain ? "Put away into bins" : "Take from bins"}</b>{" "}
        <span className="small-inline">{gain ? `· split the quantity found across bins${item.batch_tracked ? ", batches" : ""} and packages` : "· pick the bag the goods are missing from; for part of a bag, type what is missing"}</span>
      </div>
      <div className="grn-put-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th>Bin</th>
              {item.batch_tracked && (
                <>
                  <th>Batch No</th>
                  {gain && <th>Mfg Date / Expiry</th>}
                </>
              )}
              <th className="num">In Books</th>
              {gain ? (
                <>
                  <th className="num">
                    <span className="req">Packages</span>
                  </th>
                  <th>
                    <span className="req">Package Type</span>
                  </th>
                  <th className="num">
                    <span className="req">Qty per Package</span>
                  </th>
                  <th className="num">Qty ({unit})</th>
                </>
              ) : (
                <>
                  <th>Bag</th>
                  <th className="num">Missing ({unit})</th>
                </>
              )}
              <th />
            </tr>
          </thead>
          <tbody>
            {l.bins.map((b, n) => {
              const existing = b.batch.startsWith("b") ? props.batches.find((x) => `b${x.id}` === b.batch) : undefined;
              const isNew = b.batch.startsWith("n");
              const bag = b.bags.find((k) => String(k.id) === b.bag);
              return (
                <tr key={b.key}>
                  <td className="grn-bin">
                    <Combobox value={b.location} onChange={(v) => props.onChange(b.key, { location: v, bag: "" })} ariaLabel={`Bin ${n + 1}`} placeholder="Bin or area…" options={props.placeOptions} />
                  </td>
                  {item.batch_tracked && (
                    <>
                      <td className="grn-batch">
                        <Combobox
                          value={b.batch}
                          onChange={(v) => props.onChange(b.key, { batch: v, bag: "" })}
                          ariaLabel={`Batch ${n + 1}`}
                          placeholder={gain ? "Pick or type a new one…" : "Pick the batch…"}
                          options={batchOptions}
                          createHere={gain ? { label: "New batch", pick: (typed) => props.onChange(b.key, { batch: `n${typed}` }) } : undefined}
                        />
                        {isNew && <span className="tag">New batch</span>}
                      </td>
                      {gain && (
                        <td>
                          <div className="grn-dates">
                            {isNew ? (
                              <>
                                <input type="date" aria-label={`Mfg date ${n + 1}`} title="Mfg Date" value={b.mfg} onChange={(ev) => props.onChange(b.key, { mfg: ev.target.value })} />
                                <input type="date" aria-label={`Expiry ${n + 1}`} title="Expiry" value={b.expiry} min={b.mfg || undefined} onChange={(ev) => props.onChange(b.key, { expiry: ev.target.value })} />
                              </>
                            ) : (
                              <>
                                <span>{shortDate(existing?.mfg_date ?? null)}</span>
                                <span>{shortDate(existing?.expiry_date ?? null)}</span>
                              </>
                            )}
                          </div>
                        </td>
                      )}
                    </>
                  )}
                  <td className="num">{b.inBooks !== null ? `${q3(b.inBooks)} ${unit}` : ""}</td>
                  {gain ? (
                    <>
                      <td className="num grn-pk-n">
                        <input inputMode="numeric" aria-label={`Packages ${n + 1}`} value={b.pkgs} onChange={(ev) => props.onChange(b.key, { pkgs: ev.target.value.replace(/\D/g, "") })} />
                      </td>
                      <td className="grn-pk-type">
                        <Combobox value={b.pkgType} onChange={(v) => props.onChange(b.key, { pkgType: v })} ariaLabel={`Package type ${n + 1}`} options={props.typeOptions} />
                      </td>
                      <td className="num">
                        <input inputMode="decimal" aria-label={`Qty per package ${n + 1}`} value={b.pkgQty} onChange={(ev) => props.onChange(b.key, { pkgQty: ev.target.value })} />
                      </td>
                      <td className="num">
                        <b>{q3(binQty(l, b))}</b>
                      </td>
                    </>
                  ) : (
                    <>
                      <td style={{ minWidth: 240 }}>
                        {b.bags.length ? (
                          <Combobox
                            value={b.bag}
                            onChange={(v) => {
                              const k = b.bags.find((x) => String(x.id) === v);
                              props.onChange(b.key, { bag: v, qty: k ? k.left : b.qty });
                            }}
                            ariaLabel={`Bag ${n + 1}`}
                            placeholder="Pick the bag…"
                            options={b.bags.map((k) => ({ value: String(k.id), label: k.text, hint: k.label }))}
                          />
                        ) : (
                          <span className="small">{b.location ? "No bags here: loose stock" : ""}</span>
                        )}
                      </td>
                      <td className="num">
                        <input inputMode="decimal" aria-label={`Missing ${n + 1}`} value={b.qty} onChange={(ev) => props.onChange(b.key, { qty: ev.target.value })} />
                        {bag && num(b.qty) > 0 && num(b.qty) < num(bag.left) && <span className="small">part of the bag; {q3(num(bag.left) - num(b.qty))} {unit} stays in it</span>}
                      </td>
                    </>
                  )}
                  <td>
                    {l.bins.length > 1 && (
                      <button type="button" className="link danger" title="Remove this bin" onClick={() => props.onRemove(b.key)}>
                        ×
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="grn-put-foot">
        <button type="button" className="link" onClick={props.onAdd}>
          + Add bin
        </button>
        <span className={problem ? "bad-note" : "ok-note"}>
          {problem ? "" : "✓ "}
          {bagCount} {bagCount === 1 ? "bag" : "bags"} · {q3(lineQty(l))} {unit} {gain ? "found" : "short"}
          {problem && ` · ${problem}`}
          <button type="button" className="grn-done" onClick={props.onDone}>
            Done
          </button>
        </span>
      </div>
    </div>
  );
}
