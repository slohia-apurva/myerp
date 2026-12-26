import { useCallback, useEffect, useState } from "react";
import { BatchLink } from "./BatchLink";
import { api, type SignedIn, API_ROOT } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { longDate } from "./Companies";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { makeInvoiceFromPick } from "./SalesInvoices";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useOnReturn } from "./Refresh";
import { useKept } from "./Keep";
import type { Check } from "./ScanPicking";
import { Connections, draftOr, useSavedDrafts } from "./Connections";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Sales > Pick List: where the stores take a sales order's goods from,
 * bin and batch per item (Sidharth, 2026-11-19, preview 6). Made by itself when
 * the order is submitted; an open list can be changed; Submit makes it final. */

type Row = {
  id?: number;
  location: number;
  location_name: string;
  batch: number | null;
  batch_number: string;
  expiry: string | null;
  area?: number | null;
  area_name?: string;
  package?: number | null;
  package_number?: string;
  package_label?: string;
  package_left?: string;
  /** In the item's stock unit. */
  qty: string;
  qty_unit?: string;
  /** What Scan Picking checked of this row. */
  verified?: { done: boolean; got: string; how: string } | null;
};
type PickItem = {
  order_line: number;
  position: number;
  item: number;
  item_name: string;
  unit_name: string;
  stock_unit_name: string;
  factor: string;
  ordered: string;
  picked: string;
  picked_stock: string;
  short: string;
  short_stock: string;
  rows: Row[];
};
export type PickBrief = {
  id: number;
  number: string;
  status: string;
  status_label: string;
  all_in: boolean;
  full_count: number;
  item_count: number;
  text: string;
  despatch_from: string;
};
type PickList = PickBrief & {
  order: number;
  order_number: string;
  customer_name: string;
  delivery_date: string | null;
  branch: number;
  area: number | null;
  order_place: string;
  notes: string;
  cancel_reason: string;
  created_at: string;
  created_by_name: string;
  submitted_at: string | null;
  submitted_by_name: string;
  items?: PickItem[];
  check?: Check;
};
type Place = { value: string; label: string; full: number; count: number };
type Spot = {
  location: number;
  location_name: string;
  area: number | null;
  area_name: string;
  batch: number | null;
  batch_number: string;
  package: number | null;
  package_number: string;
  package_label: string;
  expiry: string | null;
  free: string;
};

const VIEWS: [string, string][] = [
  ["open", "Open"],
  ["picked", "Picked"],
  ["delivered", "Delivered"],
  ["cancelled", "Cancelled"],
  ["all", "All"],
];
const base = (companyId: number) => `#/companies/${companyId}/pick-lists`;
const CRUMB = "Entry › Sales › Pick List";
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pillClass = (s: string) => (s === "open" || s === "picked" || s === "delivered" ? "pill on" : "pill");
const plain = (n: number) => String(Number(n.toFixed(3)));
const can = (session: SignedIn, action: string) => session.permissions.includes(`sales.${action}`) || session.permissions.includes(`stock.${action}`);

export const pickPdf = (id: number, download = false) => openTab(`${API_ROOT}/v1/pick-lists/${id}/pdf/${download ? "?download=1" : ""}`);

export function PickListsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <PickView companyId={companyId} id={view} session={session} />;
  return <PickListList companyId={companyId} />;
}

const COLUMNS: Column<PickList>[] = [
  { key: "number", label: "Pick List No", fixed: true, text: (p) => p.number, cell: (p) => <b>{p.number}</b> },
  { key: "date", label: "Made On", standard: true, nowrap: true, text: (p) => shortDate(p.created_at), cell: (p) => shortDate(p.created_at) },
  { key: "order", label: "Sales Order", standard: true, text: (p) => p.order_number, cell: (p) => p.order_number },
  { key: "customer", label: "Customer", standard: true, text: (p) => p.customer_name, cell: (p) => p.customer_name },
  { key: "despatch", label: "Despatch From", standard: true, text: (p) => p.despatch_from, cell: (p) => p.despatch_from },
  {
    key: "stock",
    label: "Stock",
    standard: true,
    sort: false,
    text: (p) => (p.all_in ? "All in stock" : "Short"),
    cell: (p) => <span className={p.all_in ? "pill on" : "pill warn"}>{p.all_in ? "All in stock" : "Short"}</span>,
  },
  { key: "status", label: "Status", standard: true, text: (p) => p.status_label, cell: (p) => <span className={pillClass(p.status)}>{p.status_label}</span> },
];

function PickListList({ companyId }: { companyId: number }) {
  const [view, setView] = useKept("PickLists.view", "open");
  // 25 a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<PickList>({
    name: "PickLists",
    list: "pick-lists",
    url: `v1/companies/${companyId}/pick-lists/?view=${view}`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("PickLists.selectedId", null);
  useCreated("pick_list_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `Pick lists: ${VIEWS.find(([v]) => v === view)?.[1] ?? ""}`, scope: "", load: list.load });
  const open = (id: number) => openTab(`${base(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Pick List"
        crumbs={[{ label: "Entry › Sales", href: base(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "pick list" : "pick lists"} · made when a sales order is submitted`}
        actions={printing.menu([...printing.items, columns.item])}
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
                    No pick lists match.
                  </td>
                </tr>
              )}
              {shown.map((p) => (
                <tr
                  key={p.id}
                  tabIndex={0}
                  className={selected?.id === p.id ? "selected" : ""}
                  onClick={() => setSelectedId(selected?.id === p.id ? null : p.id)}
                  onDoubleClick={() => open(p.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") open(p.id);
                  }}
                >
                  <Cells shown={columns.shown} row={p} />
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={list.data} noun="pick lists" onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click a pick list to see it at the right; double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label="Pick list details">
            <SidePanel title={selected.number} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Sales Order", selected.order_number],
                  ["Customer", selected.customer_name],
                  ["Despatch From", selected.despatch_from],
                  ["Made On", at(selected.created_at)],
                  ["Stock", `${selected.full_count} of ${selected.item_count} items fully picked`],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pickPdf(selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type="pick_list" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One list --------------------------------------------------------------------

function PickView({ companyId, id, session }: { companyId: number; id: number; session: SignedIn }) {
  const [pick, setPick] = useState<PickList | null>(null);
  const drafts = useSavedDrafts(companyId, "pick_list", pick && pick.status !== "open" ? pick.id : null, pick);
  const [error, setError] = useState<unknown>("");
  const [editing, setEditing] = useState(false);
  const [ticks, setTicks] = useState<Record<number, Ticks>>({});
  const [spots, setSpots] = useState<Record<number, Spot[]>>({});
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [busy, setBusy] = useState(false);
  const [unchecked, setUnchecked] = useState(0);
  const reload = useCallback(() => {
    api<PickList>(`v1/pick-lists/${id}/`)
      .then(setPick)
      .catch((err) => setError(err));
  }, [id]);
  useEffect(reload, [reload]);
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base(companyId);
    });
  const done = (p: PickList) => {
    setPick(p);
    setEditing(false);
    setCancelling(false);
    announceSaved("pick_list_saved", { id: p.id, name: p.number });
  };
  const act = async (path: string, body: object = {}) => {
    setError("");
    setBusy(true);
    try {
      done(await api<PickList>(`v1/pick-lists/${id}/${path}/`, body));
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const startEdit = () => {
    if (!pick?.items) return;
    const start: Record<number, Ticks> = {};
    for (const i of pick.items) {
      const mine: Ticks = {};
      for (const r of i.rows) mine[spotKey(r)] = plain(Number(mine[spotKey(r)] ?? 0) + Number(r.qty));
      start[i.order_line] = mine;
    }
    setTicks(start);
    setSpots({});
    for (const i of pick.items)
      api<Spot[]>(`v1/pick-lists/${id}/places/?item=${i.item}`).then((s) => setSpots((all) => ({ ...all, [i.item]: s })), () => undefined);
    setEditing(true);
  };
  const save = async () => {
    setError("");
    setBusy(true);
    try {
      const body = {
        rows: Object.entries(ticks).flatMap(([line, mine]) =>
          Object.entries(mine)
            .filter(([, qty]) => Number(qty) > 0)
            .map(([key, qty]) => {
              const [location, batch, pkg] = key.split(":");
              return { order_line: Number(line), location: Number(location), batch: batch ? Number(batch) : null, package: pkg ? Number(pkg) : null, qty };
            }),
        ),
      };
      done(await api<PickList>(`v1/pick-lists/${id}/`, body, "PATCH"));
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  if (!pick)
    return (
      <section className="page">
        <PageHeader title="Pick List" crumbs={[{ label: CRUMB, href: base(companyId) }]} />
        <ErrorNote error={error} />
      </section>
    );
  const isOpen = pick.status === "open";
  const ticksAddUp = (pick.items ?? []).every((i) => i.item in spots && !tally(i, ticks[i.order_line] ?? {}, spots[i.item]).bad);
  const printItems = [
    { label: "Pick list", onClick: () => pickPdf(pick.id) },
    { label: "Download PDF", onClick: () => pickPdf(pick.id, true) },
  ];
  return (
    <section className="page">
      <PageHeader
        title={`Pick List ${pick.number}`}
        sub={pick.submitted_at ? `Submitted on ${at(pick.submitted_at)} by ${pick.submitted_by_name}` : undefined}
        crumbs={[{ label: CRUMB, href: base(companyId) }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {isOpen && can(session, "create") && !editing && (
              <button type="button" className="link" onClick={startEdit}>
                Edit
              </button>
            )}
            {editing && (
              <button type="button" className="link" onClick={() => setEditing(false)}>
                Discard changes
              </button>
            )}
            {pick.status !== "cancelled" && can(session, "cancel") && !cancelling && (
              <button type="button" className="link danger" onClick={() => setCancelling(true)}>
                Cancel
              </button>
            )}
            <ActionsMenu label="Print" items={printItems} />
            {editing && (
              <button
                type="button"
                disabled={busy || !ticksAddUp}
                title={ticksAddUp ? undefined : "The ticked packages must add up to what is ordered"}
                onClick={save}
              >
                Save
              </button>
            )}
            {isOpen && !editing && can(session, "create") && (
              <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/scan-picking?list=${pick.id}`)}>
                Scan to Pick
              </button>
            )}
            {isOpen && !editing && can(session, "submit") && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  const left = pick.check ? pick.check.total - pick.check.done : 0;
                  if (left > 0) setUnchecked(left);
                  else act("submit");
                }}
              >
                Submit
              </button>
            )}
            {(pick.status === "picked" || pick.status === "delivered") && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  // Pick List straight to Sales Invoice (Sidharth, 2026-12-17): the invoice makes the
                  // delivery note behind it and sends the goods on its Submit.
                  draftOr(companyId, drafts, "sales_invoice", {
                    label: "Sales Invoice",
                    onClick: () => makeInvoiceFromPick(companyId, pick.id).catch((err) => setError(err)),
                    disabled: pick.status !== "picked" || !session.permissions.includes("sales.create"),
                    title: pick.status === "delivered" ? "This list has gone out and is billed" : undefined,
                  }),
                ]}
              />
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          <div className="item-head doc-head">
            <FoldAllBoxes />
            <p className="doc-title">{pick.customer_name}</p>
            <p className="item-sub">
              <b>
                Made from Sales Order{" "}
                <a href={`#/companies/${companyId}/sales-orders?view=${pick.order}`}>
                  {pick.order_number}
                </a>{" "}
                on {at(pick.created_at)}
              </b>
              <span className={pillClass(pick.status)}>{pick.status_label}</span>
              <span className="tag">{pick.despatch_from}</span>
            </p>
          </div>
          {pick.status === "cancelled" && <p className="use-note">Cancelled: {pick.cancel_reason}</p>}
          {cancelling && (
            <div className="use-note no-print">
              <label>
                <b>Why is this pick list cancelled?</b>
                <input autoFocus value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Order on hold" />
              </label>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" onClick={() => act("cancel", { reason })}>
                  Cancel pick list
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          {pick.status !== "cancelled" && <p className={pick.all_in ? "ok-note" : "use-note"}>{pick.text}</p>}
          {isOpen && !editing && can(session, "create") && (
            <DespatchFrom pick={pick} busy={busy} onPick={(place) => act("despatch", { place })} />
          )}
          <Fold title="What to Pick" open>
            {editing ? (
              <ChooseRows pick={pick} ticks={ticks} setTicks={setTicks} spots={spots} />
            ) : (
              <div className="table-scroll">
                <table className="grid">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th className="num">Ordered</th>
                      <th>Area</th>
                      <th>Bin</th>
                      <th>Batch</th>
                      <th>Expiry</th>
                      <th>Package</th>
                      <th className="num">Pick Qty</th>
                      <th className="num">In Stock Unit</th>
                      <th>Status</th>
                      <th>Verified</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(pick.items ?? []).flatMap((i) => {
                      const status =
                        Number(i.short) > 0 ? <b className="error">Short {i.short} {i.unit_name}</b> : <span className="ok-note">✓ Full</span>;
                      const rowsHere = i.rows.length ? i.rows : [null];
                      return rowsHere.map((r, n) => (
                        <tr key={`${i.order_line}-${r?.id ?? "none"}`}>
                          <td>{n === 0 ? i.position : ""}</td>
                          <td>{n === 0 ? i.item_name : ""}</td>
                          <td className="num">{n === 0 ? `${i.ordered} ${i.unit_name}` : ""}</td>
                          <td>{r?.area_name}</td>
                          <td>{r ? r.location_name : <span className="small">Nothing found</span>}</td>
                          <td>{r && <BatchLink id={r.batch} number={r.batch_number} />}</td>
                          <td>{shortDate(r?.expiry ?? null)}</td>
                          <td>
                            {r?.package_number ? (
                              <>
                                <b>{r.package_number}</b>
                                {Number(r.qty) < Number(r.package_left) && (
                                  <span className="small">
                                    {" "}
                                    · opened: {r.qty} of {r.package_left} {i.stock_unit_name}
                                  </span>
                                )}
                              </>
                            ) : r ? (
                              <span className="small">No package</span>
                            ) : (
                              ""
                            )}
                          </td>
                          <td className="num">{r ? `${r.qty_unit} ${i.unit_name}` : ""}</td>
                          <td className="num">{r ? `${r.qty} ${i.stock_unit_name}` : ""}</td>
                          <td>{n === 0 ? status : ""}</td>
                          <td>
                            {r?.verified?.done ? (
                              <span className="ok-note">✓ {r.verified.how}</span>
                            ) : r?.verified ? (
                              <span className="small">○{Number(r.verified.got) > 0 ? ` ${r.verified.got} of ${r.qty}` : ""}</span>
                            ) : (
                              ""
                            )}
                          </td>
                        </tr>
                      ));
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <p className="small">
              Chosen automatically on Submit of the sales order: only bins in the Despatch From area (or the whole branch), earliest expiry first, then
              oldest received. Numbered packages are taken whole, lowest number first, and only the last one is opened. A batch held back (Quarantine
              or Rejected) is never picked. Stock and packages on an open or picked pick list are kept aside, so the next order does not pick the same
              bags.
            </p>
          </Fold>
          <Connections companyId={companyId} kind="pick_list" id={pick.id} stamp={pick.status} />
        </div>
        <DocSide type="pick_list" id={pick.id} onChange={() => setFiles((n) => n + 1)}>
          {pick.check && pick.status !== "cancelled" && (
            <SidePanel title="Picking Check" tag={`${pick.check.done} of ${pick.check.total}`}>
              <SideRows
                rows={[
                  ["Scanned", String(pick.check.scanned)],
                  ["By Item Barcode", String(pick.check.by_barcode)],
                  ["By Hand", String(pick.check.by_hand)],
                  ["Wrong Scans", String(pick.check.wrong)],
                ]}
              />
              {isOpen && <p className="small">&quot;Scan to Pick&quot; checks each package as it is picked. Submit asks first when lines are not checked.</p>}
            </SidePanel>
          )}
          <SidePanel title="Details">
            <SideRows
              rows={[
                ["Sales Order", pick.order_number],
                ["Delivery Date", pick.delivery_date ? longDate(pick.delivery_date) : ""],
                ["Despatch From", pick.despatch_from],
                ["Made By", pick.created_by_name],
                ["Items", `${pick.full_count} of ${pick.item_count} fully picked`],
              ]}
            />
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="pick_list" id={pick.id} stamp={JSON.stringify(pick) + files} />
          </SidePanel>
        </DocSide>
      </div>
      {unchecked > 0 && (
        <div className="popup-back" role="presentation">
          <div className="popup" role="dialog" aria-modal="true" aria-label="Lines not checked">
            <h3>
              {unchecked} {unchecked === 1 ? "line is" : "lines are"} not checked
            </h3>
            <p>Scan Picking has not checked every line of this list. Submit it as Picked anyway?</p>
            <div className="popup-actions">
              <button type="button" className="link" onClick={() => setUnchecked(0)}>
                Go back
              </button>
              <button type="button" className="link" onClick={() => openTab(`#/companies/${companyId}/scan-picking?list=${pick.id}`)}>
                Scan to Pick
              </button>
              <button
                type="button"
                onClick={() => {
                  setUnchecked(0);
                  act("submit");
                }}
              >
                Submit anyway
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

/** "Despatch From" on an open list (Sidharth, 2026-11-20, preview 10): any
 * stock-keeping branch or area of one, each showing how many of the order's
 * items it holds in full; "Pick again" chooses bins and batches there by the
 * same rule. The order's Bill From does not change. */
function DespatchFrom({ pick, busy, onPick }: { pick: PickList; busy: boolean; onPick: (place: string) => void }) {
  const here = pick.area ? `a${pick.area}` : `b${pick.branch}`;
  const [places, setPlaces] = useState<Place[]>([]);
  const [place, setPlace] = useState(here);
  const load = useCallback(() => {
    api<Place[]>(`v1/pick-lists/${pick.id}/despatch/`).then(setPlaces, () => undefined);
  }, [pick.id]);
  useEffect(load, [load, pick]);
  useOnReturn(load);
  useEffect(() => setPlace(here), [here]);
  const chosen = places.find((p) => p.value === place);
  const options = places.map((p) => ({
    value: p.value,
    label: p.label,
    hint: `${p.value === pick.order_place ? "(the order's) · " : ""}${p.full} of ${p.count} items${p.count && p.full === p.count ? " ✓" : ""}`,
  }));
  return (
    <Fold title="Despatch From" open={!pick.all_in} summary={pick.despatch_from}>
      <div className="item-fields">
        <label>
          <span>Despatch From</span>
          <Combobox value={place} onChange={setPlace} ariaLabel="Despatch From" options={options} />
        </label>
        <div className="buttons">
          {/* Also in the same place: stock that came in after the list was made, e.g. a Stock
              Adjustment, is taken (Sidharth, 2026-12-09). */}
          <button type="button" disabled={busy || !chosen} onClick={() => onPick(place)}>
            {chosen && place !== here ? `Pick again from ${chosen.label}` : "Pick again"}
          </button>
          <p className="small">
            Chooses bins and batches again by the same rule, in the place shown (the same place too, to take stock that came in since). The sales order&apos;s Bill From does not change.
          </p>
        </div>
      </div>
    </Fold>
  );
}

/** Where a row takes from: "location:batch:package" ("" for no batch or package). */
const spotKey = (s: { location: number; batch: number | null; package?: number | null }) => `${s.location}:${s.batch ?? ""}:${s.package ?? ""}`;
const ROWS_A_PAGE = 10;

/** What is ticked on one item of the list: spot key → quantity to take (stock unit). */
type Ticks = Record<string, string>;

/** How an item's ticks add up against what is still to go. */
function tally(i: PickItem, ticks: Ticks, all: Spot[] | undefined) {
  const want = Number(i.ordered) * Number(i.factor);
  const keys = Object.keys(ticks);
  const got = keys.reduce((t, k) => t + (Number(ticks[k]) || 0), 0);
  const bags = keys.filter((k) => !k.endsWith(":") && Number(ticks[k]) > 0).length;
  const freeLeft = (all ?? []).some((s) => !(spotKey(s) in ticks) && Number(s.free) > 0);
  const over = got - want > 0.0005;
  const short = want - got > 0.0005;
  // Short is fine only when nothing free is left to tick (Sidharth, 2026-12-09, preview 2).
  const bad = over || (short && freeLeft);
  return { want, got, bags, over, short, freeLeft, bad };
}

/** "Edit" on an open list (Sidharth, 2026-12-09, preview
 * mockups/pick-list-tick/2): per item, a grid of its free packages in the
 * Despatch From, 10 rows a page, searched by package number and filtered by
 * Show, Bin and Batch; the packages the rule chose come ticked. Untick one and
 * tick another to change it; "Tick range" does PK-… to PK-… at once. Take Qty is
 * the whole package, or less to open it. */
function ChooseRows(p: { pick: PickList; ticks: Record<number, Ticks>; setTicks: (f: (t: Record<number, Ticks>) => Record<number, Ticks>) => void; spots: Record<number, Spot[]> }) {
  return (
    <div className="table-scroll">
      <table className="grid po-lines">
        <thead>
          <tr>
            <th>#</th>
            <th>Item</th>
            <th className="num">Ordered</th>
            <th className="num">Ticked</th>
            <th>Status</th>
          </tr>
        </thead>
        {(p.pick.items ?? []).map((i) => {
          const ticks = p.ticks[i.order_line] ?? {};
          const all = p.spots[i.item];
          const t = tally(i, ticks, all);
          const free = (all ?? []).reduce((s, x) => s + Number(x.free), 0);
          const u = i.stock_unit_name;
          return (
            <tbody key={i.order_line}>
              <tr>
                <td>{i.position}</td>
                <td>
                  <b>{i.item_name}</b>
                  {all && (
                    <span className="small">
                      {" "}
                      · {all.filter((s) => s.package).length} free packages · {plain(free)} {u}
                    </span>
                  )}
                </td>
                <td className="num">
                  {i.ordered} {i.unit_name}
                  {Number(i.factor) !== 1 && <span className="small"> ({plain(t.want)} {u})</span>}
                </td>
                <td className="num">
                  {plain(t.got)} {u}
                </td>
                <td>{t.over ? <b className="error">Over {plain(t.got - t.want)} {u}</b> : t.short ? <b className="error">Short {plain(t.want - t.got)} {u}</b> : <span className="ok-note">✓ Full</span>}</td>
              </tr>
              <tr className="grn-put-row">
                <td />
                <td colSpan={4}>
                  {all ? (
                    <PackageGrid
                      item={i}
                      spots={all}
                      ticks={ticks}
                      onChange={(f) => p.setTicks((tt) => ({ ...tt, [i.order_line]: f(tt[i.order_line] ?? {}) }))}
                      total={t}
                    />
                  ) : (
                    <p className="small">Loading packages…</p>
                  )}
                </td>
              </tr>
            </tbody>
          );
        })}
      </table>
    </div>
  );
}

function PackageGrid(p: { item: PickItem; spots: Spot[]; ticks: Ticks; onChange: (f: (t: Ticks) => Ticks) => void; total: ReturnType<typeof tally> }) {
  const [search, setSearch] = useState("");
  const [show, setShow] = useState("all");
  const [bin, setBin] = useState("");
  const [batch, setBatch] = useState("");
  const [page, setPage] = useState(1);
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const u = p.item.stock_unit_name;
  const placeName = (s: Spot) => (s.area_name && s.area_name !== s.location_name ? `${s.area_name} › ${s.location_name}` : s.location_name);
  const uniq = (list: { value: string; label: string }[]) => list.filter((o, n) => list.findIndex((x) => x.value === o.value) === n);
  const bins = uniq(p.spots.map((s) => ({ value: String(s.location), label: placeName(s) })));
  const batches = uniq(p.spots.map((s) => ({ value: String(s.batch ?? "none"), label: s.batch_number || "No batch" })));
  const words = search.trim().toLowerCase();
  const rows = p.spots.filter(
    (s) =>
      (!words || (s.package_number || "no package").toLowerCase().includes(words)) &&
      (show === "all" || (show === "ticked") === spotKey(s) in p.ticks) &&
      (!bin || String(s.location) === bin) &&
      (!batch || String(s.batch ?? "none") === batch),
  );
  const pages = Math.max(1, Math.ceil(rows.length / ROWS_A_PAGE));
  const at = Math.min(page, pages);
  const shown = rows.slice((at - 1) * ROWS_A_PAGE, at * ROWS_A_PAGE);
  const remaining = () => Math.max(p.total.want - p.total.got, 0);
  /** A package is taken whole; stock with no package number takes what is still short. */
  const take = (s: Spot) => (s.package ? s.free : plain(Math.min(Number(s.free), remaining()) || Number(s.free)));
  const tick = (list: Spot[], on: boolean) =>
    p.onChange((t) => {
      const next = { ...t };
      for (const s of list) {
        const k = spotKey(s);
        if (on && !(k in next)) next[k] = take(s);
        if (!on) delete next[k];
      }
      return next;
    });
  const pageAllTicked = shown.length > 0 && shown.every((s) => spotKey(s) in p.ticks);
  const numeric = { numeric: true, sensitivity: "base" } as const;
  const inRange = (s: Spot) =>
    !!s.package_number && (!from.trim() || s.package_number.localeCompare(from.trim(), undefined, numeric) >= 0) && (!to.trim() || s.package_number.localeCompare(to.trim(), undefined, numeric) <= 0);
  const reset = (f: () => void) => {
    f();
    setPage(1);
  };
  const t = p.total;
  return (
    <div className="grn-put pick-choose">
      <div className="grn-put-head">
        <b>Choose packages</b> <span className="small-inline">· ticked packages are picked; search, then untick one and tick another of the same item</span>
      </div>
      <div className="pick-choose-tools no-print">
        <input type="search" aria-label={`Search package no for ${p.item.item_name}`} placeholder="Search package no" value={search} onChange={(e) => reset(() => setSearch(e.target.value))} />
        <Combobox
          value={show}
          onChange={(v) => reset(() => setShow(v || "all"))}
          ariaLabel="Show"
          options={[
            { value: "all", label: "Show: All" },
            { value: "ticked", label: "Show: Ticked" },
            { value: "not", label: "Show: Not ticked" },
          ]}
        />
        {bins.length > 1 && <Combobox value={bin} onChange={(v) => reset(() => setBin(v))} ariaLabel="Bin" placeholder="Bin: All" options={[{ value: "", label: "Bin: All" }, ...bins]} />}
        {batches.length > 1 && <Combobox value={batch} onChange={(v) => reset(() => setBatch(v))} ariaLabel="Batch" placeholder="Batch: All" options={[{ value: "", label: "Batch: All" }, ...batches]} />}
        <span className="pick-range">
          <span className="small">Tick range</span>
          <input aria-label="Range from package" placeholder="PK-…" value={from} onChange={(e) => setFrom(e.target.value)} />
          <span className="small">to</span>
          <input aria-label="Range to package" placeholder="PK-…" value={to} onChange={(e) => setTo(e.target.value)} />
          <button type="button" className="link" disabled={!from.trim() && !to.trim()} onClick={() => tick(p.spots.filter(inRange), true)}>
            Tick
          </button>
          <button type="button" className="link" disabled={!from.trim() && !to.trim()} onClick={() => tick(p.spots.filter(inRange), false)}>
            Untick
          </button>
        </span>
      </div>
      <div className="grn-put-scroll">
        <table className="grid">
          <thead>
            <tr>
              <th className="pick-tick">
                <input type="checkbox" aria-label="Tick the rows shown" checked={pageAllTicked} disabled={!shown.length} onChange={() => tick(shown, !pageAllTicked)} />
              </th>
              <th>Package</th>
              <th>Area › Bin</th>
              <th>Batch</th>
              <th>Expiry</th>
              <th className="num">In Package</th>
              <th className="num">Take Qty ({u})</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && (
              <tr>
                <td colSpan={7} className="small">
                  {p.spots.length ? "No packages match." : "Nothing free in the Despatch From."}
                </td>
              </tr>
            )}
            {shown.map((s) => {
              const k = spotKey(s);
              const on = k in p.ticks;
              return (
                <tr key={k} className={on ? "pick-on" : ""}>
                  <td className="pick-tick">
                    <input type="checkbox" aria-label={`Pick ${s.package_number || "no package"}`} checked={on} onChange={() => tick([s], !on)} />
                  </td>
                  <td>
                    {s.package_number ? (
                      <>
                        <b>{s.package_number}</b> <span className="small">· {s.package_label}</span>
                      </>
                    ) : (
                      <span className="small">No package</span>
                    )}
                  </td>
                  <td>{placeName(s)}</td>
                  <td>
                    <BatchLink id={s.batch} number={s.batch_number} />
                  </td>
                  <td>{shortDate(s.expiry)}</td>
                  <td className="num">
                    {s.free} {u}
                  </td>
                  <td className="num">
                    {on ? (
                      <input
                        className="num"
                        inputMode="decimal"
                        aria-label={`Take qty from ${s.package_number || "no package"}`}
                        value={p.ticks[k]}
                        onChange={(e) => p.onChange((tt) => ({ ...tt, [k]: e.target.value }))}
                      />
                    ) : (
                      <span className="small">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div className="grn-put-foot">
        <span className="small">
          Rows {rows.length ? (at - 1) * ROWS_A_PAGE + 1 : 0}–{Math.min(at * ROWS_A_PAGE, rows.length)} of {rows.length}{" "}
          {pages > 1 && (
            <>
              <button type="button" className="link" disabled={at <= 1} onClick={() => setPage(at - 1)}>
                ‹ Previous
              </button>{" "}
              Page {at} of {pages}{" "}
              <button type="button" className="link" disabled={at >= pages} onClick={() => setPage(at + 1)}>
                Next ›
              </button>
            </>
          )}
        </span>
        <span className={t.bad ? "error" : "ok-note"}>
          {t.bad ? "" : "✓ "}
          {t.bags} {t.bags === 1 ? "package" : "packages"} · {plain(t.got)} {u} of {plain(t.want)} {u}
          {t.over && ` — ${plain(t.got - t.want)} ${u} over: untick one, or type less in the last one`}
          {t.short && t.freeLeft && ` — ${plain(t.want - t.got)} ${u} short: tick another`}
          {t.short && !t.freeLeft && ` — ${plain(t.want - t.got)} ${u} short: nothing more is free`}
        </span>
      </div>
    </div>
  );
}
