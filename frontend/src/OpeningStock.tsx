import { ItemLink } from "./ItemLink";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { StockEntries } from "./StockEntries";
import { api, ApiError, upload, type SignedIn } from "./api";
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
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { PackagesBox, type PackageRow } from "./GoodsReceipts";
import { BAG_PRINT, BagLabelPrint, labelSize, type LabelSize } from "./GrnPrint";
import { batchNumberOf, emptyPut, newKey, PutAwayEditor, PutAwayFolded, putsAmount, putsQty, q3, savedBatch, useBatches, type PutRow } from "./PutAway";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Stock > Opening Stock: the stock each store holds on the day the books begin (Sidharth,
 * 2026-12-01, mockups/opening-stock). Each line is one batch in one bin at its own rate, and that
 * rate stays with the batch when it is issued. It posts stock only: the Stock-in-Hand ledgers hold
 * their opening balances on the ledger, and "Check Against Opening Balances" shows any difference.
 * Only an Owner makes, submits or cancels it. Goods go in as on the Goods Receipt (Sidharth,
 * 2026-12-08, mockups/bags-everywhere/2): one line per item, its "Put away into bins" rows give
 * Bin, Batch, Packages × Package Type × Qty per Package and Rate; every bag is numbered on Submit
 * and gets its label. */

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
  packages: number | null;
  package_type: string;
  package_type_label: string;
  package_qty: string | null;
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
  company_name: string;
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
  packages?: PackageRow[];
};
type FormItem = { id: number; name: string; item_number: string; hsn: string; stock_unit_name: string; batch_tracked: boolean; customer_goods: boolean; customer_name: string };
type Place = { id: number; name: string; kind: string };
type Setup = { books_start: string; package_types: { id: string; name: string }[]; branches: { id: number; name: string; is_active: boolean; places: Place[] }[]; items: FormItem[] };
type Imported = { lines: { item: number; location: number; batch: number | null; batch_number: string; mfg_date: string | null; expiry_date: string | null; packages: number | null; package_type: string; package_qty: string | null; qty: string; rate: string }[]; errors: string[]; error_count: number };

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
const printItems = (e: Entry, base: string, ticked: number[]) => {
  const bags = e.packages ?? [];
  const only = ticked.length ? `&only=${ticked.join(",")}` : "";
  const why = bags.length ? undefined : "Bags are numbered on Submit";
  return [
    { label: "Opening Stock Sheet", onClick: () => pdf(e.id) },
    { label: "Bag Labels (label printer, 100 × 50 mm)", onClick: () => openTab(`${base}?view=${e.id}&print=labels${only}`), disabled: !bags.length, title: why },
    { label: "Bag Labels (small label printer, 38 × 25 mm)", onClick: () => openTab(`${base}?view=${e.id}&print=small${only}`), disabled: !bags.length, title: why },
    { label: "Bag Labels (A4 sheet, 24 a page)", onClick: () => openTab(`${base}?view=${e.id}&print=sheet${only}`), disabled: !bags.length, title: why },
    { label: "Download PDF", onClick: () => pdf(e.id, true) },
  ];
};
const signed = (v: string) => {
  const n = Number(v);
  return `${money(Math.abs(n))}${n > 0 ? " Dr" : n < 0 ? " Cr" : ""}`;
};

export function OpeningStockPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  const print = hashParam("print");
  const bagSize = labelSize(print, BAG_PRINT);
  if (view > 0 && bagSize) return <Labels id={view} size={bagSize} />;
  if (view > 0) return <EntryView companyId={companyId} id={view} session={session} />;
  if (hashParam("form") === "new") return <EntryView companyId={companyId} id={0} session={session} />;
  return <EntryList companyId={companyId} session={session} />;
}

function Labels({ id, size }: { id: number; size: LabelSize }) {
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Entry>(`v1/opening-stock/${id}/`).then(setE, setError);
  }, [id]);
  if (!e)
    return (
      <section className="page">
        <ErrorNote error={error} />
      </section>
    );
  const only = (hashParam("only") ?? "").split(",").map(Number).filter(Boolean);
  const bags = (e.packages ?? []).filter((k) => !only.length || only.includes(k.id));
  return <BagLabelPrint size={size} co={e.company_name} foot={`Opening stock ${shortDate(e.entry_date)} · ${e.number}`} number={e.number} bags={bags} />;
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
      <ErrorNote error={list.error} />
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

/** One line per item; its put-away rows (PutAway.tsx) are the lines the server keeps. */
type DraftLine = { key: number; item: string; puts: PutRow[]; open: boolean };
const emptyLine = (): DraftLine => ({ key: newKey(), item: "", puts: [emptyPut()], open: true });
type Flat = { item: number; location: number | null; batch: number | null; batch_number: string; mfg_date: string | null; expiry_date: string | null; packages: number | null; package_type: string; package_qty: string | null; qty: string; rate: string };
const putOf = (l: Flat, customer: boolean): PutRow => ({
  key: newKey(),
  location: l.location ? String(l.location) : "",
  batch: savedBatch(l.batch, l.batch_number),
  mfg: !l.batch && l.batch_number ? (l.mfg_date ?? "") : "",
  expiry: !l.batch && l.batch_number ? (l.expiry_date ?? "") : "",
  pkgs: l.packages ? String(l.packages) : "",
  pkgType: l.package_type || "bag",
  // Lines saved before bags were a must: one package holding the whole quantity, to be corrected.
  pkgQty: l.package_qty ?? (l.packages ? "" : l.qty),
  rate: customer || l.rate === "0" ? "" : l.rate,
});
/** Flat lines grouped by item, in the order the items first come. */
const grouped = (flat: Flat[], customer: (l: Flat) => boolean): DraftLine[] => {
  const out: DraftLine[] = [];
  for (const l of flat) {
    const row = putOf(l, customer(l));
    const had = out.find((d) => d.item === String(l.item));
    if (had) had.puts.push(row);
    else out.push({ key: newKey(), item: String(l.item), puts: [row], open: false });
  }
  return out;
};
const linesOf = (e: Entry): DraftLine[] => grouped((e.lines ?? []) as Flat[], (l) => !!(e.lines ?? []).find((x) => x.item === l.item)?.customer_name);
const packed = (l: Line) => (l.packages ? `${l.packages} × ${l.package_type_label} of ${Number(l.package_qty)}` : "");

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
  const [ticked, setTicked] = useState<number[]>([]);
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
      // Each put-away row is one line on the server: one batch in one bin, its bags and rate.
      lines: lines
        .filter((l) => l.item)
        .flatMap((l) =>
          l.puts.map((r) => {
            const isNew = r.batch.startsWith("n");
            return {
              item: Number(l.item),
              location: Number(r.location) || null,
              batch: r.batch.startsWith("b") ? Number(r.batch.slice(1)) : null,
              batch_number: isNew ? batchNumberOf(r, batches[l.item] ?? []) : "",
              mfg_date: isNew && r.mfg ? r.mfg : null,
              expiry_date: isNew && r.expiry ? r.expiry : null,
              packages: Number(r.pkgs) || null,
              package_type: r.pkgType,
              package_qty: r.pkgQty || null,
              rate: r.rate === "" ? null : r.rate,
            };
          }),
        ),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/opening-stock/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/opening-stock/`, body));
    } catch (err) {
      // A refused Submit (missing ledgers, attachments) still saved the draft: read it again, so
      // pressing Submit once more submits that draft and does not make a second one (2026-12-09).
      const kept = err instanceof ApiError ? (err.data as { id?: number } | undefined)?.id : undefined;
      if (submit && (kept || current)) api<Entry>(`v1/opening-stock/${kept || current}/`).then(done, () => undefined);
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
      const added = grouped(got.lines, () => false);
      setLines((ls) => {
        const kept = ls.filter((l) => l.item).map((l) => ({ ...l, puts: [...l.puts] }));
        for (const a of added) {
          const had = kept.find((l) => l.item === a.item);
          if (had) had.puts.push(...a.puts);
          else kept.push(a);
        }
        return kept;
      });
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
  const total = lines.reduce((s, l) => s + putsAmount(l.puts), 0);
  const putProps = {
    needBin: true,
    placeEmpty: branch ? undefined : "Pick the Store first",
    placeOptions,
    typeOptions: (setup?.package_types ?? []).map((p) => ({ value: p.id, label: p.name })),
  };
  const bags = e?.packages ?? [];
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
            {e && <ActionsMenu label="Print" items={printItems(e, base, ticked)} />}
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
            <FoldAllBoxes />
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
                        <th style={{ minWidth: 260 }}>Item</th>
                        <th className="num">Qty</th>
                        <th>Unit</th>
                        <th className="num">Amount ₹</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {lines.map((l, k) => {
                        const item = itemOf(l.item);
                        const setLine = (patch: Partial<DraftLine>) => setLines((ls) => ls.map((x) => (x.key === l.key ? { ...x, ...patch } : x)));
                        const unit = item?.stock_unit_name ?? "";
                        const common = { ...putProps, rows: l.puts, unit, batchTracked: !!item?.batch_tracked, batches: batches[l.item] ?? [], rate: !item?.customer_goods };
                        return (
                          <Fragment key={l.key}>
                            <tr id={`os-line-${k + 1}`}>
                              <td>{k + 1}</td>
                              <td className="po-item">
                                <Combobox
                                  value={l.item}
                                  ariaLabel={`Item on line ${k + 1}`}
                                  placeholder="Type to search items…"
                                  onChange={(v) => setLine({ item: v, puts: l.puts.map((r) => ({ ...r, batch: "", mfg: "", expiry: "" })), open: true })}
                                  options={items.map((i) => ({ value: String(i.id), label: i.name, hint: i.item_number }))}
                                  onType={findItems}
                                  create={session.permissions.includes("masters.edit") ? itemCreatable(() => undefined) : undefined}
                                />
                                {item && (
                                  <span className="small">
                                    {item.item_number}
                                    {item.hsn ? ` · HSN ${item.hsn}` : ""}
                                    {item.customer_goods ? ` · ${item.customer_name || "customer"}'s goods, quantity only` : ""}
                                  </span>
                                )}
                              </td>
                              <td className="num">
                                <b>{q3(putsQty(l.puts))}</b>
                              </td>
                              <td>{unit}</td>
                              <td className="num">{item?.customer_goods ? "" : money(putsAmount(l.puts))}</td>
                              <td>
                                <button type="button" className="link danger" aria-label="Remove line" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}>
                                  Remove
                                </button>
                              </td>
                            </tr>
                            {l.item && (
                              <tr className="grn-put-row">
                                <td />
                                <td colSpan={5}>
                                  {l.open ? (
                                    <PutAwayEditor
                                      {...common}
                                      onChange={(key, patch) => setLine({ puts: l.puts.map((r) => (r.key === key ? { ...r, ...patch } : r)) })}
                                      onAdd={() => setLine({ puts: [...l.puts, emptyPut(l.puts[l.puts.length - 1])] })}
                                      onRemove={(key) => setLine({ puts: l.puts.filter((r) => r.key !== key) })}
                                      onDone={() => setLine({ open: false })}
                                    />
                                  ) : (
                                    <PutAwayFolded {...common} onEdit={() => setLine({ open: true })} />
                                  )}
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                    <tfoot>
                      <tr>
                        <td colSpan={4} className="num">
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
                  One line per item; under it, "Put away into bins" takes one row per batch per bin and bag weight: Packages × Package Type × Qty per Package, in the item's stock unit (all a must: every bag is numbered on Submit and gets its label). "Batch No" lists the item's batches; type a new number to add it with its Mfg and
                  Expiry dates (blank Expiry is worked out from the item's best-before). Rate is per stock unit; each batch in each bin keeps its own rate, and goes out later at that rate. A customer's own goods take no rate. "Actions ▾" reads rows from an Excel sheet with the columns of "Download Blank Sheet"; at most 1,000 rows per entry.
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
                      <th>Packages</th>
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
                          <ItemLink id={l.item} name={l.item_name} />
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
                        <td>{packed(l)}</td>
                        <td className="num">{l.qty}</td>
                        <td>{l.unit_name}</td>
                        <td className="num">{l.customer_name ? "" : money(l.rate)}</td>
                        <td className="num">{l.customer_name ? "" : money(l.amount)}</td>
                      </tr>
                    ))}
                  </tbody>
                  <tfoot>
                    <tr>
                      <td colSpan={10} className="num">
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
          {bags.length > 0 && <PackagesBox rows={bags} ticked={ticked} onTick={setTicked} />}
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
