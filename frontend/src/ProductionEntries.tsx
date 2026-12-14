import { useCallback, useEffect, useState } from "react";
import { StockEntries } from "./StockEntries";
import { api, ApiError, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { usePeopleSearch } from "./SalesPeople";
import { money } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { LedgerPosting, MissingLedgersPopup, missingLedgersOf, type MissingLedgers } from "./LedgerPosting";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { PackagesBox, type PackageRow } from "./GoodsReceipts";
import { BAG_PRINT, BagLabelPrint, labelSize, type LabelSize } from "./GrnPrint";
import { expiryOf } from "./ManufacturingOrders";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Production > Production Entry (Sidharth, 2026-12-12, preview 6 in mockups/manufacturing).
 *
 * Finished goods made on a manufacturing order, one entry per day. Each entry has its own Batch No
 * (the first from the order, then the next number), Pkd Date = the production date and Expiry from
 * the order's Best Before. The goods go into bins as Packages × Qty per Package, numbered on Submit.
 * Materials Used are the BOM quantities for what was made (nobody types them), at what they cost the
 * order; by-products come in at the BOM's rate. "Complete The Order" on the last day shows "Order
 * Closing": real use (issued less returned) against what the days took, and one cost per unit for
 * every batch of the order; Submit posts it and the order becomes Completed. */

type Bin = { id: number; name: string; kind: string };
type Put = { id?: number; position?: number; location: number; location_name: string; packages: number; package_type: string; package_type_label: string; package_qty: string; qty: string };
type Bp = Put & { item: number; item_name: string; unit_name: string; rate: string; value: string };
type Use = { item: number; item_name: string; unit_name: string; issued?: string; returned?: string; used_before?: string; qty: string; left?: string; rate: string; cost: string; customer_goods: boolean };
type ClosingBatch = {
  entry: number | null;
  number: string;
  batch_no: string;
  qty: string;
  cost_before: string;
  cost_after: string;
  adjustment: string;
  per_unit_before: string;
  per_unit_after: string;
  in_stock?: string;
  gone?: string;
  to_stock?: string;
  to_used?: string;
};
type Closing = {
  materials: { item: number; item_name: string; unit_name: string; real: string; taken: string; difference: string; said: string; rate: string; value: string; customer_goods: boolean }[];
  batches: ClosingBatch[];
  order_cost: string;
  byproducts: string;
  made: string;
  unit_name: string;
  per_unit: string;
  adjustment: string;
};
type Work = { uses: Use[]; materials: string; byproduct_value: string; value: string; per_unit?: string; problems: string[]; closing?: Closing };
type Head = {
  order: number;
  order_number: string;
  order_status: string;
  order_status_label: string;
  order_item_name: string;
  order_item_number: string;
  order_qty: string;
  order_unit_name: string;
  stock_unit_name: string;
  batch_tracked: boolean;
  customer_name: string;
  mrp: string;
  usp: string;
  usp_per_name: string;
  best_before_value: number | null;
  best_before_unit: string;
};
type Entry = Head & {
  id: number;
  company: number;
  company_name: string;
  number: string;
  status: string;
  status_label: string;
  branch_name: string;
  date: string;
  person: number | null;
  person_name: string;
  batch_no: string;
  pkd_date: string | null;
  expiry_date: string | null;
  qty: string;
  complete: boolean;
  notes: string;
  value: string;
  byproduct_value: string;
  closing_value: string;
  cancel_reason: string;
  created_by_name: string;
  created_at: string;
  submitted_at: string | null;
  submitted_by_name: string;
  puts?: Put[];
  byproducts?: Bp[];
  work?: Work;
  closing?: Closing | null;
  packages?: PackageRow[];
  others?: { id: number; number: string; date: string; batch_no: string; qty: string }[];
  made_before?: string;
};
type Now = Head & {
  supervisor: number | null;
  supervisor_name: string;
  made_before: string;
  to_make: string;
  ordered: string;
  next_batch: string;
  bins: Bin[];
  byproducts: { item: number; item_name: string; kind_label: string; unit_name: string; per_unit: string; rate: string }[];
  others: { id: number; number: string; date: string; batch_no: string; qty: string }[];
};
type Row = { key: number; item: string; location: string; packages: string; package_type: string; package_qty: string };

const PACKAGE_TYPES = [
  ["bag", "Bag"],
  ["box", "Box"],
  ["carton", "Carton"],
  ["drum", "Drum"],
  ["bale", "Bale"],
  ["chest", "Chest"],
  ["jar", "Jar"],
  ["pallet", "Pallet"],
];
const VIEWS: [string, string][] = [
  ["all", "All"],
  ["draft", "Draft"],
  ["submitted", "Submitted"],
  ["cancelled", "Cancelled"],
];
export const productionBase = (companyId: number) => `#/companies/${companyId}/production-entries`;
const CRUMB = "Entry › Production › Production Entry";
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pillClass = (s: string) => (s === "submitted" ? "pill on" : s === "draft" ? "pill warn" : "pill");
const plain = (n: number) => String(Number(n.toFixed(3)));
const can = (session: SignedIn, action: string) => session.permissions.includes(`production.${action}`);
const today = () => new Date().toLocaleDateString("en-CA");
const pdf = (id: number, download = false) => openTab(`/api/v1/production-entries/${id}/pdf/${download ? "?download=1" : ""}`);
const signed = (v: string) => (Number(v) > 0 ? `+${money(v)}` : money(v));
let nextKey = 1;
const blankRow = (item = ""): Row => ({ key: nextKey++, item, location: "", packages: "", package_type: "carton", package_qty: "" });
const rowOf = (p: Put | Bp): Row => ({ key: nextKey++, item: "item" in p ? String(p.item) : "", location: String(p.location), packages: String(p.packages), package_type: p.package_type, package_qty: p.package_qty });
const qtyOf = (r: Row) => (Number(r.packages) || 0) * (Number(r.package_qty) || 0);

export function ProductionEntriesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  const print = hashParam("print");
  const size = labelSize(print, BAG_PRINT);
  if (view > 0 && size) return <Labels id={view} size={size} />;
  if (view > 0) return <EntryView key={view} companyId={companyId} id={view} session={session} />;
  if (hashParam("form") === "new") return <EntryView key="new" companyId={companyId} id={0} session={session} />;
  return <EntryList companyId={companyId} session={session} />;
}

const cost = (e: Entry) => (e.status === "draft" ? "" : money(e.value));
const COLUMNS: Column<Entry>[] = [
  { key: "number", label: "Entry No", fixed: true, text: (e) => e.number || "Draft", cell: (e) => <b>{e.number || "Draft"}</b> },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (e) => shortDate(e.date), cell: (e) => shortDate(e.date) },
  { key: "order", label: "Manufacturing Order", standard: true, text: (e) => `${e.order_number} · ${e.order_item_name}`, cell: (e) => `${e.order_number} · ${e.order_item_name}` },
  { key: "batch", label: "Batch No", standard: true, text: (e) => e.batch_no, cell: (e) => e.batch_no },
  { key: "qty", label: "Made", standard: true, num: true, text: (e) => `${e.qty} ${e.stock_unit_name}`, cell: (e) => `${e.qty} ${e.stock_unit_name}` },
  { key: "person", label: "Made By", standard: true, text: (e) => e.person_name, cell: (e) => e.person_name },
  { key: "value", label: "Value ₹", standard: true, num: true, text: cost, cell: cost },
  { key: "status", label: "Status", standard: true, text: (e) => (e.complete && e.status === "submitted" ? "Submitted · Order Closed" : e.status_label), cell: (e) => <span className={pillClass(e.status)}>{e.complete && e.status === "submitted" ? "Submitted · Order Closed" : e.status_label}</span> },
];

function EntryList({ companyId, session }: { companyId: number; session: SignedIn }) {
  const [view, setView] = useKept("ProductionEntries.view", hashParam("status") ?? "all");
  const list = useEntryList<Entry>({ name: "ProductionEntries", list: "production-entries", url: `v1/companies/${companyId}/production-entries/?view=${view}`, all: COLUMNS, start: listStart("").search });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("ProductionEntries.selectedId", null);
  useCreated("production_entry_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Production entries: ${VIEWS.find(([v]) => v === view)?.[1] ?? ""}`, scope: "", load: list.load });
  const open = (id: number) => openTab(`${productionBase(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Production Entries"
        crumbs={[{ label: "Entry › Production", href: productionBase(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"} · finished goods made, day by day`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {can(session, "create") && (
              <button type="button" onClick={() => openTab(`#/companies/${companyId}/manufacturing-orders?status=open`)} title="Open the manufacturing order, then Create ▾">
                New Production Entry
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
                options={VIEWS.map(([value, label]) => ({ value, label }))}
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
                    No production entries match.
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
          {shown.length > 0 && <p className="small no-print">Click an entry to see it at the right; double-click or press Enter to open it. A new entry is made from its manufacturing order: "Create ▾ › Production Entry".</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Production entry details">
            <SidePanel title={selected.number || "Draft"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Order", `${selected.order_number} · ${selected.order_item_name}`],
                  ["Date", shortDate(selected.date)],
                  ["Batch No", selected.batch_no],
                  ["Made", `${selected.qty} ${selected.stock_unit_name}`],
                  ["Value", selected.status === "draft" ? "" : `₹${money(selected.value)}`],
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
              <ChangeLog company={companyId} type="production_entry" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// Package labels ------------------------------------------------------------------------

function Labels({ id, size }: { id: number; size: LabelSize }) {
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Entry>(`v1/production-entries/${id}/`).then(setE, setError);
  }, [id]);
  if (!e)
    return (
      <section className="page">
        <ErrorNote error={error} />
      </section>
    );
  const only = (hashParam("only") ?? "").split(",").map(Number).filter(Boolean);
  const bags = (e.packages ?? []).filter((k) => !only.length || only.includes(k.id));
  // A job work order's labels name the customer; our own goods name no vendor.
  const who = e.customer_name ? `Customer ${e.customer_name}` : "";
  return <BagLabelPrint size={size} co={`${e.company_name} (${e.branch_name})`} foot={`Pkd ${shortDate(e.pkd_date)} · ${e.number}`} number={e.number} bags={bags} party={who} />;
}

// One entry ------------------------------------------------------------------------

function EntryView({ companyId, id, session }: { companyId: number; id: number; session: SignedIn }) {
  const base = productionBase(companyId);
  const mo = Number(hashParam("mo")) || 0;
  const [e, setE] = useState<Entry | null>(null);
  const [now, setNow] = useState<Now | null>(null);
  const [error, setError] = useState<unknown>("");
  const [date, setDate] = useState(today());
  const [person, setPerson] = useState("");
  const [batchNo, setBatchNo] = useState("");
  const [pkd, setPkd] = useState("");
  const [expiry, setExpiry] = useState("");
  const [expiryTyped, setExpiryTyped] = useState(false);
  const [complete, setComplete] = useState(false);
  const [notes, setNotes] = useState("");
  const [puts, setPuts] = useState<Row[]>(() => [blankRow()]);
  const [bps, setBps] = useState<Row[]>([]);
  const [live, setLive] = useState<Work | null>(null);
  const [problems, setProblems] = useState<string[] | null>(null);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [ticked, setTicked] = useState<number[]>([]);
  const [files, setFiles] = useState(0);
  const [saved, setSaved] = useState(0);
  const [busy, setBusy] = useState(false);
  const take = useCallback((x: Entry) => {
    setE(x);
    setDate(x.date);
    setPerson(x.person ? String(x.person) : "");
    setBatchNo(x.batch_no);
    setPkd(x.pkd_date ?? "");
    setExpiry(x.expiry_date ?? "");
    setComplete(x.complete);
    setNotes(x.notes);
    setPuts((x.puts ?? []).length ? (x.puts ?? []).map(rowOf) : [blankRow()]);
    setBps((x.byproducts ?? []).map(rowOf));
  }, []);
  useEffect(() => {
    if (id) api<Entry>(`v1/production-entries/${id}/`).then(take, (err) => setError(err));
  }, [id, take]);
  const order = e?.order ?? mo;
  const draft = !e || e.status === "draft";
  const mayEdit = draft && can(session, "create");
  useEffect(() => {
    if (!order || !mayEdit) return;
    api<Now>(`v1/manufacturing-orders/${order}/production-now/`).then(
      (x) => {
        setNow(x);
        if (!id) {
          if (x.supervisor) setPerson((p) => p || String(x.supervisor));
          setBatchNo((b) => b || x.next_batch);
        }
      },
      (err) => setError(err),
    );
  }, [order, mayEdit, id]);
  const head: Head | null = e ?? now;
  // Pkd Date = the production date; Expiry from the order's Best Before unless typed over.
  const pkdNow = pkd || date;
  const expiryNow = expiryTyped ? expiry : expiryOf(pkdNow, String(head?.best_before_value ?? ""), head?.best_before_unit ?? "days") || expiry;
  const made = puts.reduce((s, r) => s + qtyOf(r), 0);
  const bpBody = bps.filter((r) => r.item && qtyOf(r) > 0).map((r) => ({ item: Number(r.item), qty: String(qtyOf(r)) }));
  const lookKey = JSON.stringify([made, bpBody, complete, batchNo, saved]);
  useEffect(() => {
    if (!order || !mayEdit) return;
    const timer = window.setTimeout(() => {
      api<Work>(`v1/manufacturing-orders/${order}/production-now/`, { qty: String(made), byproducts: bpBody, complete, batch_no: batchNo, entry: e?.id ?? null }).then(setLive, () => undefined);
    }, 350);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lookKey, order, mayEdit]);
  const { people, onType: findPeople } = usePeopleSearch("", [person]);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Entry) => {
    take(x);
    setCancelling(false);
    setSaved((k) => k + 1);
    announceSaved("production_entry_saved", { id: x.id, name: x.number || "Draft" });
    if (!id) window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base}?view=${x.id}`);
  };
  const refusal = (err: unknown) => {
    const missing = missingLedgersOf(err);
    if (missing) return setNoLedgers(missing);
    const data = err instanceof ApiError ? (err.data as { problems?: string[]; rows?: string[] } | undefined) : undefined;
    if (data?.problems?.length) return setProblems(data.problems);
    if (data?.rows?.length) return setProblems(data.rows);
    setError(err);
  };
  const rowBody = (r: Row) => ({ location: Number(r.location) || 0, packages: Number(r.packages) || 0, package_type: r.package_type, package_qty: r.package_qty || "0" });
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      order,
      date,
      person: Number(person) || null,
      batch_no: batchNo,
      pkd_date: pkdNow || null,
      expiry_date: expiryNow || null,
      complete,
      notes,
      puts: puts.filter((r) => r.location || r.packages || r.package_qty).map(rowBody),
      byproducts: bps.filter((r) => r.item && (r.packages || r.package_qty)).map((r) => ({ ...rowBody(r), item: Number(r.item) })),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/production-entries/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/production-entries/`, body));
    } catch (err) {
      const kept = err instanceof ApiError ? (err.data as { id?: number } | undefined)?.id : undefined;
      if (submit && (kept || current)) api<Entry>(`v1/production-entries/${kept || current}/`).then(done, () => undefined);
      refusal(err);
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!e) return;
    setError("");
    setBusy(true);
    try {
      done(await api<Entry>(`v1/production-entries/${e.id}/cancel/`, { reason }));
    } catch (err) {
      refusal(err);
    }
    setBusy(false);
  };
  if ((id && !e) || (!id && !mo))
    return (
      <section className="page">
        <PageHeader title="Production Entry" crumbs={[{ label: CRUMB, href: base }]} />
        {!id && !mo ? <p className="use-note">A production entry is made from its manufacturing order: open the order, then "Create ▾ › Production Entry".</p> : <ErrorNote error={error} />}
      </section>
    );
  const status = e?.status ?? "draft";
  const unit = head?.stock_unit_name ?? "";
  const work: Work | null = mayEdit ? live : (e?.work ?? null);
  const closing: Closing | null | undefined = mayEdit ? live?.closing : (e?.closing ?? null);
  const bins = (now?.bins ?? []).map((b) => ({ value: String(b.id), label: b.name }));
  const bpChoices = (now?.byproducts ?? []).map((b) => ({ value: String(b.item), label: b.item_name, hint: b.kind_label }));
  const others = now?.others ?? e?.others ?? [];
  const title = e?.number ? `Production Entry ${e.number}` : e ? "Production Entry (Draft)" : "New Production Entry";
  const labels = (sheet: boolean | "small") => openTab(`${base}?view=${e?.id}&print=${sheet === "small" ? "small" : sheet ? "sheet" : "labels"}${ticked.length ? `&only=${ticked.join(",")}` : ""}`);
  const packages = e?.packages ?? [];
  const printItems = e
    ? [
        { label: "Production Sheet", onClick: () => pdf(e.id) },
        { label: "Package Labels (label printer, 100 × 50 mm)", onClick: () => labels(false), disabled: !packages.length, title: packages.length ? undefined : "Packages are numbered on Submit" },
        { label: "Package Labels (small label printer, 38 × 25 mm)", onClick: () => labels("small"), disabled: !packages.length, title: packages.length ? undefined : "Packages are numbered on Submit" },
        { label: "Package Labels (A4 sheet, 24 a page)", onClick: () => labels(true), disabled: !packages.length, title: packages.length ? undefined : "Packages are numbered on Submit" },
        { label: "Download PDF", onClick: () => pdf(e.id, true) },
      ]
    : [];
  const madeBefore = Number(now?.made_before ?? e?.made_before ?? 0);
  const ordered = now ? Number(now.ordered) : 0;
  const putRows = (rows: Row[], setRows: (f: (rs: Row[]) => Row[]) => void, withItem: boolean) => (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            {withItem && <th style={{ minWidth: 200 }}>By-Product</th>}
            <th style={{ minWidth: 160 }}>Bin</th>
            <th className="num">Packages</th>
            <th style={{ minWidth: 120 }}>Package Type</th>
            <th className="num">Qty per Package</th>
            <th className="num">Qty</th>
            <th>Unit</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, k) => {
            const set = (patch: Partial<Row>) => setRows((rs) => rs.map((x) => (x.key === r.key ? { ...x, ...patch } : x)));
            const bp = now?.byproducts.find((b) => String(b.item) === r.item);
            return (
              <tr key={r.key}>
                <td>{k + 1}</td>
                {withItem && (
                  <td>
                    <Combobox value={r.item} ariaLabel={`By-product on row ${k + 1}`} onChange={(v) => set({ item: v })} options={bpChoices} />
                  </td>
                )}
                <td>
                  <Combobox value={r.location} ariaLabel={`Bin on row ${k + 1}`} onChange={(v) => set({ location: v })} options={bins} />
                </td>
                <td className="num">
                  <input className="num" inputMode="numeric" aria-label={`Packages on row ${k + 1}`} value={r.packages} onChange={(ev) => set({ packages: ev.target.value })} />
                </td>
                <td>
                  <Combobox value={r.package_type} ariaLabel={`Package type on row ${k + 1}`} onChange={(v) => set({ package_type: v })} options={PACKAGE_TYPES.map(([value, label]) => ({ value, label }))} />
                </td>
                <td className="num">
                  <input className="num" inputMode="decimal" aria-label={`Qty per package on row ${k + 1}`} value={r.package_qty} onChange={(ev) => set({ package_qty: ev.target.value })} />
                </td>
                <td className="num">{plain(qtyOf(r))}</td>
                <td>{withItem ? (bp?.unit_name ?? "") : unit}</td>
                <td>
                  <button type="button" className="link danger" aria-label="Remove row" onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}>
                    ✕
                  </button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
  const savedRows = (rows: (Put | Bp)[], withItem: boolean) => (
    <table className="grid po-lines">
      <thead>
        <tr>
          <th>#</th>
          {withItem && <th>By-Product</th>}
          <th>Bin</th>
          <th>Packages</th>
          <th className="num">Qty</th>
          {withItem && <th className="num">Value ₹</th>}
        </tr>
      </thead>
      <tbody>
        {rows.map((p) => (
          <tr key={p.id}>
            <td>{p.position}</td>
            {withItem && <td>{"item_name" in p ? p.item_name : ""}</td>}
            <td>{p.location_name}</td>
            <td>{`${p.packages} × ${p.package_type_label} × ${p.package_qty}`}</td>
            <td className="num">{`${p.qty} ${"unit_name" in p ? p.unit_name : unit}`}</td>
            {withItem && <td className="num">{"value" in p ? money(p.value) : ""}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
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
            {e && status !== "cancelled" && (status === "draft" ? can(session, "create") : session.user.is_owner) && !cancelling && (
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
            {mayEdit && can(session, "submit") && (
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
            <p className="doc-title">{head ? `${head.order_number} · ${head.order_item_name} · ${head.order_qty} ${head.order_unit_name}` : "Production Entry"}</p>
            <p className="item-sub">
              {e?.number && <b>{e.number}</b>}
              <span className={pillClass(status)}>{e?.status_label ?? "New"}</span>
              {e?.complete && status === "submitted" && <span className="pill on">Order Closed</span>}
              {head?.customer_name && <span className="small">Job work for {head.customer_name}</span>}
            </p>
          </div>
          <FoldAllBoxes />
          {e?.status === "cancelled" && <p className="use-note">Cancelled: {e.cancel_reason}</p>}
          {cancelling && e && (
            <div className="use-note no-print">
              <label>
                <b>Why is this entry cancelled?</b>
                <input autoFocus value={reason} onChange={(ev) => setReason(ev.target.value)} placeholder="e.g. Wrong quantity" />
              </label>
              <p className="small">{status === "submitted" ? "The goods leave their bins, the packages are cancelled, the ledger entries are reversed" + (e.complete ? ", the order closing is undone and the order opens again." : ".") : "The draft is set aside."}</p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" disabled={busy} onClick={cancel}>
                  Cancel Production Entry
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Details" open summary={`${head?.order_number ?? ""} · ${shortDate(date)}${batchNo ? ` · batch ${batchNo}` : ""}`}>
            {mayEdit ? (
              <div className="item-fields">
                <label>
                  Manufacturing Order
                  <a href={`#/companies/${companyId}/manufacturing-orders?view=${order}`}>{head?.order_number || "…"}</a>
                  {others.length > 0 && <span className="small">{`Entry ${others.length + 1} · last was ${others[others.length - 1].number} (batch ${others[others.length - 1].batch_no || "-"})`}</span>}
                </label>
                <label>
                  <span className="req">Production Date</span>
                  <input type="date" required value={date} onChange={(ev) => setDate(ev.target.value)} />
                </label>
                <label>
                  Made By
                  <Combobox value={person} onChange={setPerson} onType={findPeople} options={people.map((p) => ({ value: String(p.id), label: p.name }))} />
                </label>
                <label>
                  <span className={head?.batch_tracked ? "req" : undefined}>Batch No</span>
                  <input value={batchNo} maxLength={60} onChange={(ev) => setBatchNo(ev.target.value)} />
                  <span className="small">{others.length ? "The next number is suggested; type over if needed" : "From the order's Pack Details"}</span>
                </label>
                <label>
                  Pkd Date
                  <input type="date" value={pkdNow} onChange={(ev) => setPkd(ev.target.value)} />
                  <span className="small">The production date to start with</span>
                </label>
                <label>
                  Expiry Date
                  <input
                    type="date"
                    value={expiryNow}
                    onChange={(ev) => {
                      setExpiry(ev.target.value);
                      setExpiryTyped(true);
                    }}
                  />
                  <span className="small">{head?.best_before_value ? `Pkd Date + Best Before ${head.best_before_value} ${head.best_before_unit}` : "No Best Before on the order"}</span>
                </label>
                <label>
                  MRP / USP
                  <span>{[head?.mrp && `₹ ${money(head.mrp)}`, head?.usp && `₹ ${money(head.usp)}${head.usp_per_name ? ` per ${head.usp_per_name}` : ""}`].filter(Boolean).join(" / ") || "—"}</span>
                  <span className="small">From the order</span>
                </label>
                <label className="check">
                  <input type="checkbox" checked={complete} onChange={(ev) => setComplete(ev.target.checked)} />
                  Complete The Order
                  <span className="small">Last day: the order closes and gets one cost per unit</span>
                </label>
                <label className="wide">
                  Notes
                  <input value={notes} maxLength={500} onChange={(ev) => setNotes(ev.target.value)} />
                </label>
              </div>
            ) : (
              e && (
                <Facts
                  rows={[
                    ["Manufacturing Order", `${e.order_number} · ${e.order_item_name}`],
                    ["Production Date", shortDate(e.date)],
                    ["Made By", e.person_name],
                    ["Batch No", e.batch_no],
                    ["Pkd Date", shortDate(e.pkd_date)],
                    ["Expiry Date", shortDate(e.expiry_date)],
                    ["MRP / USP", [e.mrp && `₹ ${money(e.mrp)}`, e.usp && `₹ ${money(e.usp)}${e.usp_per_name ? ` per ${e.usp_per_name}` : ""}`].filter(Boolean).join(" / ")],
                    ["Notes", e.notes],
                  ]}
                />
              )
            )}
          </Fold>
          <Fold title="Goods Made" open summary={`${plain(mayEdit ? made : Number(e?.qty ?? 0))} ${unit}${status === "submitted" && e ? ` · ₹${money(e.value)}` : ""}`}>
            {now && mayEdit && (
              <p className="small">
                Ordered {now.ordered} {unit} · made before {now.made_before} · this entry {plain(made)} · {madeBefore + made > ordered ? <b>{plain(madeBefore + made - ordered)} more than ordered (a gain)</b> : `${plain(ordered - madeBefore - made)} still to make`}
              </p>
            )}
            {mayEdit ? (
              <>
                {putRows(puts, setPuts, false)}
                <div className="buttons">
                  <button type="button" className="link" onClick={() => setPuts((rs) => [...rs, blankRow()])}>
                    + Add bin
                  </button>
                </div>
                <p className="small">Packages are mandatory: each gets its number (PK-…) on Submit, with labels to print.</p>
              </>
            ) : (
              savedRows(e?.puts ?? [], false)
            )}
          </Fold>
          <Fold title="Materials Used" open summary={work ? `at BOM · ₹${money(work.materials)}` : ""}>
            {work ? (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>Material</th>
                      {mayEdit && <th className="num">Issued</th>}
                      {mayEdit && <th className="num">Returned</th>}
                      {mayEdit && <th className="num">Used Before (BOM)</th>}
                      <th className="num">Used Now (BOM)</th>
                      <th>Unit</th>
                      {mayEdit && <th className="num">Left On Floor</th>}
                      <th className="num">Rate ₹</th>
                      <th className="num">Value ₹</th>
                    </tr>
                  </thead>
                  <tbody>
                    {work.uses.map((u) => (
                      <tr key={u.item}>
                        <td>{u.item_name}</td>
                        {mayEdit && <td className="num">{u.issued}</td>}
                        {mayEdit && <td className="num">{u.returned}</td>}
                        {mayEdit && <td className="num">{u.used_before}</td>}
                        <td className="num">{u.qty}</td>
                        <td>{u.unit_name}</td>
                        {mayEdit && <td className="num">{Number(u.left) < 0 ? <b className="error">{u.left}</b> : u.left}</td>}
                        <td className="num">{u.customer_goods ? "Qty only" : money(u.rate)}</td>
                        <td className="num">{u.customer_goods ? "" : money(u.cost)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                {work.problems.map((p) => (
                  <p key={p} className="use-note error">
                    ✕ {p}
                  </p>
                ))}
                <p className="small">The BOM quantity for what is made, filled in by the system, at what each material cost the order (issued less returned). The real use is settled on the last day by "Complete The Order".</p>
              </div>
            ) : (
              <p className="small">Put the goods made into a bin to see the materials they take.</p>
            )}
          </Fold>
          {(mayEdit ? (now?.byproducts.length ?? 0) > 0 : (e?.byproducts?.length ?? 0) > 0) && (
            <Fold title="By-Products and Scrap" open summary={work ? `₹${money(work.byproduct_value)}` : ""}>
              {mayEdit ? (
                <>
                  {now && (
                    <p className="small">
                      From the BOM, for {plain(made)} {unit}:{" "}
                      {now.byproducts.map((b) => `${b.item_name} ${plain(Number(b.per_unit) * made)} ${b.unit_name} at ₹${money(b.rate)}`).join("; ")}
                    </p>
                  )}
                  {putRows(bps, setBps, true)}
                  <div className="buttons">
                    <button type="button" className="link" onClick={() => setBps((rs) => [...rs, blankRow(now?.byproducts.length === 1 ? String(now.byproducts[0].item) : "")])}>
                      + Add by-product
                    </button>
                  </div>
                </>
              ) : (
                savedRows(e?.byproducts ?? [], true)
              )}
            </Fold>
          )}
          {closing && (
            <Fold title="Order Closing" open summary={`one cost ₹${money(closing.per_unit)} per ${closing.unit_name}`}>
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>Material</th>
                    <th className="num">Real Use</th>
                    <th className="num">Taken At BOM</th>
                    <th className="num">Difference</th>
                    <th>Unit</th>
                    <th />
                    <th className="num">Rate ₹</th>
                    <th className="num">Value ₹</th>
                  </tr>
                </thead>
                <tbody>
                  {closing.materials.map((m) => (
                    <tr key={m.item}>
                      <td>{m.item_name}</td>
                      <td className="num">{m.real}</td>
                      <td className="num">{m.taken}</td>
                      <td className="num">{Number(m.difference) > 0 ? `+${m.difference}` : m.difference}</td>
                      <td>{m.unit_name}</td>
                      <td>{m.said && <span className={m.said === "Gain" ? "pill on" : "pill warn"}>{m.said}</span>}</td>
                      <td className="num">{m.customer_goods ? "Qty only" : money(m.rate)}</td>
                      <td className="num">{m.customer_goods ? "" : signed(m.value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p>
                <b>One cost for the whole order:</b> ₹{money(closing.order_cost)} ÷ {closing.made} {closing.unit_name} = ₹{money(closing.per_unit)} per {closing.unit_name}, for every batch
                {Number(closing.byproducts) ? ` (materials really used less by-products ₹${money(closing.byproducts)})` : ""}.
              </p>
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>Batch</th>
                    <th className="num">Made</th>
                    <th className="num">Cost So Far ₹</th>
                    <th className="num">At Order Cost ₹</th>
                    <th className="num">Adjustment ₹</th>
                    <th className="num">Still In Stock</th>
                    <th className="num">To Stock ₹</th>
                    <th className="num">Already Used / Sold</th>
                    <th className="num">To Where It Went ₹</th>
                    <th className="num">Per {closing.unit_name} ₹</th>
                  </tr>
                </thead>
                <tbody>
                  {closing.batches.map((b) => (
                    <tr key={`${b.entry}-${b.number}`}>
                      <td>
                        {b.batch_no || "-"} <span className="small">{b.number}</span>
                      </td>
                      <td className="num">{b.qty}</td>
                      <td className="num">{money(b.cost_before)}</td>
                      <td className="num">{money(b.cost_after)}</td>
                      <td className="num">{signed(b.adjustment)}</td>
                      <td className="num">{b.in_stock}</td>
                      <td className="num">{b.to_stock ? signed(b.to_stock) : ""}</td>
                      <td className="num">{b.gone}</td>
                      <td className="num">{b.to_used ? signed(b.to_used) : ""}</td>
                      <td className="num">
                        {money(b.per_unit_before)} → {money(b.per_unit_after)}
                      </td>
                    </tr>
                  ))}
                  <tr className="total">
                    <td>Total</td>
                    <td className="num">{closing.made}</td>
                    <td />
                    <td className="num">{money(closing.order_cost)}</td>
                    <td className="num">{signed(closing.adjustment)}</td>
                    <td colSpan={5} />
                  </tr>
                </tbody>
              </table>
              <p className="small">
                Real use = what went out to the order less what came back: send back anything still on the floor with a Material Return first, as whatever is not returned counts as used. Each batch's adjustment follows its goods: what is still in stock is
                revalued, what was sold goes to the ledger that booked the sale. Work in Progress for the order ends at nil.
              </p>
            </Fold>
          )}
          {packages.length > 0 && <PackagesBox rows={packages} ticked={ticked} onTick={setTicked} />}
          {e && <LedgerPosting url={`v1/production-entries/${e.id}/ledger-posting/`} stamp={`${saved}-${e.status}`} />}
          {e && <StockEntries companyId={companyId} kind="production_entry" id={e.id} stamp={`${saved}-${e.status}`} />}
        </div>
        <DocSide type="production_entry" id={e?.id ?? null} onChange={() => setFiles((n) => n + 1)}>
          {work && (
            <SidePanel title="Cost Of Goods Made">
              <SideRows
                rows={[
                  ["Materials At BOM", `₹${money(work.materials)}`],
                  ["Less By-Products", `₹${money(work.byproduct_value)}`],
                  ["Cost Of This Day", `₹${money(work.value)}`],
                  ...(closing ? ([["Order Cost Per Unit", `₹${money(closing.per_unit)}`]] as [string, string][]) : []),
                ]}
              />
              <p className="small">Materials only; no labour or overheads. Until the order closes each day's batch has its own cost.</p>
            </SidePanel>
          )}
          {others.length > 0 && (
            <SidePanel title="Entries On This Order">
              <SideRows rows={others.map((x) => [x.number, `${shortDate(x.date)} · ${x.batch_no || "-"} · ${x.qty} ${unit}`] as [string, string])} />
            </SidePanel>
          )}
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
                <ChangeLog company={companyId} type="production_entry" id={e.id} stamp={JSON.stringify(e) + files} />
              </SidePanel>
            </>
          )}
        </DocSide>
      </div>
      {problems && <ProblemsPopup problems={problems} onClose={() => setProblems(null)} />}
      {noLedgers && <MissingLedgersPopup refusal={noLedgers} document="the production entry" onClose={() => setNoLedgers(null)} />}
    </section>
  );
}

function Facts({ rows }: { rows: [string, string][] }) {
  return (
    <dl className="kv">
      {rows
        .filter(([, v]) => v)
        .map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
    </dl>
  );
}

function ProblemsPopup(props: { problems: string[]; onClose: () => void }) {
  return (
    <div className="popup-back" role="presentation">
      <div className="popup grn-check" role="dialog" aria-modal="true" aria-label="This entry cannot be submitted yet">
        <h3>This entry cannot be submitted yet ({props.problems.length})</h3>
        <table className="grid">
          <tbody>
            {props.problems.map((p) => (
              <tr key={p}>
                <td className="bad-note">✕</td>
                <td>{p}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="small">Nothing has been submitted; the draft is kept.</p>
        <div className="popup-actions">
          <button type="button" onClick={props.onClose}>
            OK
          </button>
        </div>
      </div>
    </div>
  );
}
