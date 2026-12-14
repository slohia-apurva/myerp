import { useCallback, useEffect, useRef, useState } from "react";
import { StockEntries } from "./StockEntries";
import { api, ApiError, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { BatchLink } from "./BatchLink";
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
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Production > Material Issue and Material Return (Sidharth, 2026-12-12, previews 4 and 5
 * in mockups/manufacturing, approved "Ok then proceed with this").
 *
 * Material Issue: materials going out to a submitted Manufacturing Order, one entry per day or trip.
 * The store keeper scans each package label (or types its number and presses Enter); the server
 * checks it against the order's pick list and fills in item, bin, batch and quantity. A package of a
 * material of the order that is not on the pick list comes from free stock as "Extra". Over-issue is
 * not stopped: what is over comes back with a Material Return.
 *
 * Material Return: what went out to the order and was not used, back to the store. A scanned package
 * comes back with what is left in it (typed), keeps its number and goes back to a bin; loose goods go
 * into a new package numbered on Submit. Both post at the issue cost: Dr Work in Progress / Cr Stock,
 * and back. A customer's goods (job work) move as quantity only. */

type Kind = "issue" | "return";
type Pick = { id: number; location: number; location_name: string; batch: number | null; batch_number: string; package: number | null; package_number: string; qty: string };
type Material = { item: number; item_name: string; item_number: string; unit_name: string; required: string; issued: string; over: string; to_go: string; customer_goods: boolean; picks: Pick[] };
type Out = {
  item: number;
  item_name: string;
  item_number: string;
  unit_name: string;
  batch: number | null;
  batch_number: string;
  package: number | null;
  package_number: string;
  location: number;
  location_name: string;
  out: string;
  customer_goods: boolean;
};
type Row = {
  id: number;
  position: number;
  item: number;
  item_name: string;
  item_number: string;
  unit_name: string;
  location: number;
  location_name: string;
  batch: number | null;
  batch_number: string;
  package: number | null;
  package_number: string;
  qty: string;
  cost: string;
  customer_goods: boolean;
  extra?: boolean;
  package_type?: string;
  package_type_label?: string;
  made_package_number?: string;
};
type Entry = {
  id: number;
  company: number;
  number: string;
  status: string;
  status_label: string;
  branch_name: string;
  order: number;
  order_number: string;
  order_status: string;
  order_item_name: string;
  order_qty: string;
  order_unit_name: string;
  customer_name: string;
  materials_from_name: string;
  date: string;
  person: number | null;
  person_name: string;
  notes: string;
  value: string;
  cancel_reason: string;
  created_by_name: string;
  created_at: string;
  submitted_at: string | null;
  submitted_by_name: string;
  items?: string;
  packages?: number;
  rows?: Row[];
  materials?: Material[];
  others?: { id: number; number: string; date: string; count: number }[];
  out?: Out[];
};
type Now = {
  order: number;
  order_number: string;
  order_status: string;
  order_item_name: string;
  order_qty: string;
  order_unit_name: string;
  customer_name: string;
  materials_from_name: string;
  supervisor: number | null;
  supervisor_name: string;
  materials: Material[];
  out: Out[];
  bins: { id: number; name: string; kind: string }[];
};
/** One row on the form, as the scan (or the out list) filled it in. */
type Draft = {
  key: number;
  item: number;
  item_name: string;
  item_number: string;
  unit_name: string;
  location: string;
  location_name: string;
  batch: number | null;
  batch_number: string;
  package: number | null;
  package_number: string;
  in_package: string;
  qty: string;
  extra: boolean;
  package_type: string;
  customer_goods: boolean;
};
type Scanned = Omit<Draft, "key" | "location" | "package_type" | "customer_goods"> & { location: number };

const TEXT = {
  issue: {
    title: "Material Issue",
    plural: "Material Issues",
    noun: "issue",
    list: "material-issues",
    type: "material_issue",
    saved: "material_issue_saved",
    person: "Issued To",
    crumb: "Entry › Production › Material Issue",
    slip: "Material Issue Slip",
    sub: "materials sent to the shop floor for a manufacturing order",
  },
  return: {
    title: "Material Return",
    plural: "Material Returns",
    noun: "return",
    list: "material-returns",
    type: "material_return",
    saved: "material_return_saved",
    person: "Returned By",
    crumb: "Entry › Production › Material Return",
    slip: "Material Return Slip",
    sub: "materials not used, back from the shop floor to the store",
  },
} as const;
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
export const materialIssuesBase = (companyId: number) => `#/companies/${companyId}/material-issues`;
export const materialReturnsBase = (companyId: number) => `#/companies/${companyId}/material-returns`;
const baseOf = (kind: Kind, companyId: number) => (kind === "issue" ? materialIssuesBase(companyId) : materialReturnsBase(companyId));
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pillClass = (s: string) => (s === "submitted" ? "pill on" : s === "draft" ? "pill warn" : "pill");
const plain = (n: number) => String(Number(n.toFixed(3)));
const can = (session: SignedIn, action: string) => session.permissions.includes(`production.${action}`);
const today = () => new Date().toLocaleDateString("en-CA");
const pdf = (kind: Kind, id: number, download = false) => openTab(`/api/v1/${TEXT[kind].list}/${id}/pdf/${download ? "?download=1" : ""}`);
const printItems = (kind: Kind, id: number) => [
  { label: TEXT[kind].slip, onClick: () => pdf(kind, id) },
  { label: "Download PDF", onClick: () => pdf(kind, id, true) },
];
let nextKey = 1;

export function MaterialIssuesPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  return <Page kind="issue" companyId={companyId} session={session} />;
}

export function MaterialReturnsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  return <Page kind="return" companyId={companyId} session={session} />;
}

function Page({ kind, companyId, session }: { kind: Kind; companyId: number; session: SignedIn }) {
  const view = Number(hashParam("view"));
  if (view > 0) return <EntryView key={`${kind}-${view}`} kind={kind} companyId={companyId} id={view} session={session} />;
  if (hashParam("form") === "new") return <EntryView key={`${kind}-new`} kind={kind} companyId={companyId} id={0} session={session} />;
  return <EntryList key={kind} kind={kind} companyId={companyId} session={session} />;
}

const cost = (e: Entry) => (e.status === "draft" ? "" : money(e.value));
const columnsOf = (kind: Kind): Column<Entry>[] => [
  { key: "number", label: "Entry No", fixed: true, text: (e) => e.number || "Draft", cell: (e) => <b>{e.number || "Draft"}</b> },
  { key: "date", label: "Date", standard: true, nowrap: true, text: (e) => shortDate(e.date), cell: (e) => shortDate(e.date) },
  { key: "order", label: "Manufacturing Order", standard: true, text: (e) => `${e.order_number} · ${e.order_item_name}`, cell: (e) => `${e.order_number} · ${e.order_item_name}` },
  { key: "items", label: "Materials", standard: true, sort: false, text: (e) => e.items ?? "", cell: (e) => e.items },
  { key: "packages", label: "Rows", standard: true, num: true, sort: false, text: (e) => String(e.packages ?? ""), cell: (e) => e.packages },
  { key: "person", label: TEXT[kind].person, standard: true, text: (e) => e.person_name, cell: (e) => e.person_name },
  { key: "value", label: "Value ₹", standard: true, num: true, text: cost, cell: cost },
  { key: "status", label: "Status", standard: true, text: (e) => e.status_label, cell: (e) => <span className={pillClass(e.status)}>{e.status_label}</span> },
];

function EntryList({ kind, companyId, session }: { kind: Kind; companyId: number; session: SignedIn }) {
  const t = TEXT[kind];
  const name = kind === "issue" ? "MaterialIssues" : "MaterialReturns";
  const [view, setView] = useKept(`${name}.view`, hashParam("status") ?? "all");
  const list = useEntryList<Entry>({
    name,
    list: t.list,
    url: `v1/companies/${companyId}/${t.list}/?view=${view}`,
    all: columnsOf(kind),
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>(`${name}.selectedId`, null);
  useCreated(t.saved, (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({ title: `${t.plural}: ${VIEWS.find(([v]) => v === view)?.[1] ?? ""}`, scope: "", load: list.load });
  const base = baseOf(kind, companyId);
  const open = (id: number) => openTab(`${base}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title={t.plural}
        crumbs={[{ label: "Entry › Production", href: base }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "entry" : "entries"} · ${t.sub}`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {can(session, "create") && (
              <button type="button" onClick={() => openTab(`#/companies/${companyId}/manufacturing-orders?status=open`)} title="Open the manufacturing order, then Create ▾">
                New {t.title}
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
                    No {t.plural.toLowerCase()} match.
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
          {shown.length > 0 && <p className="small no-print">Click an entry to see it at the right; double-click or press Enter to open it. A new {t.noun} is made from its manufacturing order: "Create ▾ › {t.title}".</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label={`${t.title} details`}>
            <SidePanel title={selected.number || "Draft"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Order", `${selected.order_number} · ${selected.order_item_name}`],
                  ["Date", shortDate(selected.date)],
                  [t.person, selected.person_name],
                  ["Value", selected.status === "draft" ? "" : `₹${money(selected.value)}`],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
                <button type="button" className="link" onClick={() => pdf(kind, selected.id)}>
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog company={companyId} type={t.type} id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One entry ------------------------------------------------------------------------

const draftOf = (r: Row): Draft => ({
  key: nextKey++,
  item: r.item,
  item_name: r.item_name,
  item_number: r.item_number,
  unit_name: r.unit_name,
  location: String(r.location),
  location_name: r.location_name,
  batch: r.batch,
  batch_number: r.batch_number,
  package: r.package,
  package_number: r.package_number,
  in_package: "",
  qty: r.qty,
  extra: !!r.extra,
  package_type: r.package_type ?? "",
  customer_goods: r.customer_goods,
});
const fromOut = (o: Out): Draft => ({
  key: nextKey++,
  item: o.item,
  item_name: o.item_name,
  item_number: o.item_number,
  unit_name: o.unit_name,
  location: String(o.location),
  location_name: o.location_name,
  batch: o.batch,
  batch_number: o.batch_number,
  package: o.package,
  package_number: o.package_number,
  in_package: o.out,
  qty: o.out,
  extra: false,
  package_type: "",
  customer_goods: o.customer_goods,
});
const PK = /^\s*PK-?(\d{1,9})\s*$/i;
/** "PK-123", "pk123" and "123" all read as PK-000123, as the server does. */
const packageCode = (code: string) => {
  const m = PK.exec(code) ?? /^\s*(\d{1,9})\s*$/.exec(code);
  return m ? `PK-${m[1].padStart(6, "0")}` : code.trim().toUpperCase();
};
const rowOf = (text: string) => Number(/^Row (\d+):/.exec(text)?.[1] ?? 0) || null;

function EntryView({ kind, companyId, id, session }: { kind: Kind; companyId: number; id: number; session: SignedIn }) {
  const t = TEXT[kind];
  const base = baseOf(kind, companyId);
  const mo = Number(hashParam("mo")) || 0;
  const [e, setE] = useState<Entry | null>(null);
  const [now, setNow] = useState<Now | null>(null);
  const [error, setError] = useState<unknown>("");
  const [date, setDate] = useState(today());
  const [person, setPerson] = useState("");
  const [notes, setNotes] = useState("");
  const [rows, setRows] = useState<Draft[]>([]);
  const [code, setCode] = useState("");
  const [toasts, setToasts] = useState<{ key: number; text: string; bad: boolean }[]>([]);
  const [problems, setProblems] = useState<string[] | null>(null);
  const [noLedgers, setNoLedgers] = useState<MissingLedgers | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [saved, setSaved] = useState(0);
  const [busy, setBusy] = useState(false);
  const scanBox = useRef<HTMLInputElement>(null);
  const take = useCallback((x: Entry) => {
    setE(x);
    setDate(x.date);
    setPerson(x.person ? String(x.person) : "");
    setNotes(x.notes);
    setRows((x.rows ?? []).map(draftOf));
  }, []);
  useEffect(() => {
    if (id) api<Entry>(`v1/${t.list}/${id}/`).then(take, (err) => setError(err));
  }, [id, t.list, take]);
  const order = e?.order ?? mo;
  const draft = !e || e.status === "draft";
  const mayEdit = draft && can(session, "create");
  useEffect(() => {
    if (!order || !mayEdit) return;
    api<Now>(`v1/manufacturing-orders/${order}/materials-now/`).then(
      (x) => {
        setNow(x);
        if (!id && x.supervisor) setPerson((p) => p || String(x.supervisor));
      },
      (err) => setError(err),
    );
  }, [order, mayEdit, id, saved]);
  const { people, onType: findPeople } = usePeopleSearch("", [person]);
  const toast = (text: string, bad: boolean) => setToasts((ts) => [{ key: nextKey++, text, bad }, ...ts].slice(0, 4));
  // What may come back: on a saved draft the server leaves this draft out of what is "out".
  const outList: Out[] = (e && e.status === "draft" ? e.out : now?.out) ?? [];
  const materials: Material[] = (mayEdit ? now?.materials : e?.materials) ?? e?.materials ?? [];
  const bins = now?.bins ?? [];

  const scan = async () => {
    const typed = code.trim();
    if (!typed || !order) return;
    setCode("");
    const number = packageCode(typed);
    if (rows.some((r) => r.package_number === number)) return toast(`${number} is already on this ${t.noun}.`, true);
    if (kind === "return") {
      const o = outList.find((x) => x.package_number === number);
      if (!o) return toast(`${number} did not go out to ${now?.order_number ?? e?.order_number ?? "this order"}, or is back already. Not added.`, true);
      setRows((rs) => [...rs, fromOut(o)]);
      return toast(`${number}: ${o.item_name}, ${o.out} ${o.unit_name} went out. Type what is left in it.`, false);
    }
    try {
      const s = await api<Scanned>(`v1/manufacturing-orders/${order}/scan/?code=${encodeURIComponent(typed)}`);
      setRows((rs) => [...rs, { ...s, key: nextKey++, location: String(s.location), package_type: "", customer_goods: false }]);
      toast(`${s.package_number}: ${s.item_name}, ${s.qty} ${s.unit_name}${s.extra ? " · Extra (not on the pick list)" : ""}.`, false);
    } catch (err) {
      toast(err instanceof Error ? err.message : String(err), true);
    }
    scanBox.current?.focus();
  };
  /** Every package still on the order's pick list, as if each were scanned. */
  const addPicked = async () => {
    if (!order) return;
    const have = new Set(rows.map((r) => r.package_number).filter(Boolean));
    const added: Draft[] = [];
    for (const m of materials)
      for (const p of m.picks) {
        if (p.package) {
          if (have.has(p.package_number)) continue;
          try {
            const s = await api<Scanned>(`v1/manufacturing-orders/${order}/scan/?code=${encodeURIComponent(p.package_number)}`);
            added.push({ ...s, key: nextKey++, location: String(s.location), package_type: "", customer_goods: m.customer_goods });
          } catch (err) {
            toast(err instanceof Error ? err.message : String(err), true);
          }
        } else {
          const loose = rows.some((r) => !r.package && r.item === m.item && String(r.location) === String(p.location) && r.batch === p.batch);
          if (loose) continue;
          added.push({
            key: nextKey++,
            item: m.item,
            item_name: m.item_name,
            item_number: m.item_number,
            unit_name: m.unit_name,
            location: String(p.location),
            location_name: p.location_name,
            batch: p.batch,
            batch_number: p.batch_number,
            package: null,
            package_number: "",
            in_package: "",
            qty: p.qty,
            extra: false,
            package_type: "",
            customer_goods: m.customer_goods,
          });
        }
      }
    setRows((rs) => [...rs, ...added]);
    toast(added.length ? `${added.length} picked ${added.length === 1 ? "row" : "rows"} added.` : "Nothing more on the pick list.", !added.length);
  };
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Entry) => {
    take(x);
    setCancelling(false);
    setSaved((k) => k + 1);
    announceSaved(t.saved, { id: x.id, name: x.number || "Draft" });
    if (!id) window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base}?view=${x.id}`);
  };
  const refusal = (err: unknown) => {
    const missing = missingLedgersOf(err);
    if (missing) return setNoLedgers(missing);
    const data = err instanceof ApiError ? (err.data as { problems?: string[] } | undefined) : undefined;
    if (data?.problems?.length) return setProblems(data.problems);
    setError(err);
  };
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      order,
      date,
      person: Number(person) || null,
      notes,
      rows: rows.map((r) => ({ item: r.item, location: Number(r.location), batch: r.batch, package: r.package, package_type: r.package ? "" : r.package_type, qty: r.qty || "0" })),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/${t.list}/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/${t.list}/`, body));
    } catch (err) {
      // A refused Submit still saved the draft: read it again.
      const kept = err instanceof ApiError ? (err.data as { id?: number } | undefined)?.id : undefined;
      if (submit && (kept || current)) api<Entry>(`v1/${t.list}/${kept || current}/`).then(done, () => undefined);
      refusal(err);
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!e) return;
    setError("");
    setBusy(true);
    try {
      done(await api<Entry>(`v1/${t.list}/${e.id}/cancel/`, { reason }));
    } catch (err) {
      refusal(err);
    }
    setBusy(false);
  };
  const goTo = (line: number | null) => {
    setProblems(null);
    if (line) window.setTimeout(() => document.getElementById(`mi-row-${line}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 50);
  };
  if ((id && !e) || (!id && !mo))
    return (
      <section className="page">
        <PageHeader title={t.title} crumbs={[{ label: t.crumb, href: base }]} />
        {!id && !mo ? <p className="use-note">A {t.noun} is made from its manufacturing order: open the order, then "Create ▾ › {t.title}".</p> : <ErrorNote error={error} />}
      </section>
    );
  const status = e?.status ?? "draft";
  const head = e ?? now;
  const orderNumber = e?.order_number ?? now?.order_number ?? "";
  const title = e?.number ? `${t.title} ${e.number}` : e ? `${t.title} (Draft)` : `New ${t.title}`;
  const setRow = (key: number, patch: Partial<Draft>) => setRows((rs) => rs.map((x) => (x.key === key ? { ...x, ...patch } : x)));
  const total = rows.length;
  const loose = outList.filter((o) => !o.package && !rows.some((r) => !r.package && r.item === o.item && r.batch === o.batch && r.location === String(o.location)));
  const savedRows = e?.rows ?? [];
  const showCost = status === "submitted";
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={e?.submitted_at ? `Submitted as ${e.number} on ${at(e.submitted_at)}` : e ? `Draft made ${at(e.created_at)} · nothing posted yet` : "Nothing is saved until you press Save"}
        crumbs={[{ label: t.crumb, href: base }]}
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
            {e && <ActionsMenu label="Print" items={printItems(kind, e.id)} />}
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
            <p className="doc-title">{head ? `${orderNumber} · ${head.order_item_name} · ${head.order_qty} ${head.order_unit_name}` : t.title}</p>
            <p className="item-sub">
              {e?.number && <b>{e.number}</b>}
              <span className={pillClass(status)}>{e?.status_label ?? "New"}</span>
              {head?.customer_name && <span className="small">Job work for {head.customer_name}</span>}
            </p>
          </div>
          <FoldAllBoxes />
          {e?.status === "cancelled" && <p className="use-note">Cancelled: {e.cancel_reason}</p>}
          {cancelling && e && (
            <div className="use-note no-print">
              <label>
                <b>Why is this entry cancelled?</b>
                <input autoFocus value={reason} onChange={(ev) => setReason(ev.target.value)} placeholder="e.g. Scanned the wrong order" />
              </label>
              <p className="small">
                {status === "submitted"
                  ? kind === "issue"
                    ? "The packages go back into the bins they came from, the order counts them as not issued, and the ledger entries are reversed."
                    : "The goods go out to the order again, packages made by this return are cancelled, and the ledger entries are reversed."
                  : "The draft is set aside."}
              </p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" disabled={busy} onClick={cancel}>
                  Cancel {t.title}
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title="Details" open summary={`${orderNumber} · ${shortDate(date)}`}>
            {mayEdit ? (
              <div className="item-fields">
                <label>
                  Manufacturing Order
                  <a href={`#/companies/${companyId}/manufacturing-orders?view=${order}`}>{orderNumber || "…"}</a>
                  {head?.materials_from_name && <span className="small">Materials from {head.materials_from_name}</span>}
                </label>
                <label>
                  <span className="req">{kind === "issue" ? "Issue Date" : "Return Date"}</span>
                  <input type="date" required value={date} onChange={(ev) => setDate(ev.target.value)} />
                </label>
                <label>
                  {t.person}
                  <Combobox value={person} onChange={setPerson} onType={findPeople} options={people.map((p) => ({ value: String(p.id), label: p.name }))} />
                  {kind === "issue" && now?.supervisor_name && <span className="small">The order's supervisor to start with</span>}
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
                    [kind === "issue" ? "Issue Date" : "Return Date", shortDate(e.date)],
                    [t.person, e.person_name],
                    ["Branch", e.branch_name],
                    ["Notes", e.notes],
                    ["Value", status === "submitted" ? `₹${money(e.value)}` : ""],
                  ]}
                />
              )
            )}
          </Fold>
          <Fold title={kind === "issue" ? "Scan Packages" : "Scan Packages Coming Back"} open summary={`${mayEdit ? total : savedRows.length} rows${showCost && e ? ` · ₹${money(e.value)}` : ""}`}>
            {mayEdit && (
              <>
                <div className="row no-print" style={{ gap: 10, alignItems: "center" }}>
                  <input
                    ref={scanBox}
                    autoFocus
                    style={{ flex: 1, fontSize: 17, borderWidth: 2 }}
                    aria-label="Scan a package"
                    placeholder="Scan a package or type its number (PK-…) and press Enter"
                    value={code}
                    onChange={(ev) => setCode(ev.target.value)}
                    onKeyDown={(ev) => {
                      if (ev.key === "Enter") {
                        ev.preventDefault();
                        scan();
                      }
                    }}
                  />
                  <button type="button" className="link" onClick={scan}>
                    Add
                  </button>
                  {kind === "issue" && (
                    <button type="button" className="link" onClick={addPicked} title="Every package still on the order's pick list">
                      Add All Picked
                    </button>
                  )}
                </div>
                {toasts.map((x) => (
                  <p key={x.key} className={x.bad ? "use-note error" : "small"}>
                    {x.bad ? "✕ " : "✓ "}
                    {x.text}
                  </p>
                ))}
              </>
            )}
            <div className="table-scroll">
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Package</th>
                    <th style={{ minWidth: 200 }}>Item</th>
                    <th>{kind === "issue" ? "Bin" : "Back To Bin"}</th>
                    <th>Batch No</th>
                    <th className="num">{kind === "issue" ? "In Package" : "Went Out"}</th>
                    <th className="num">{kind === "issue" ? "Issue Qty" : "Coming Back"}</th>
                    <th>Unit</th>
                    <th>{kind === "issue" ? "Check" : "Package"}</th>
                    {showCost && <th className="num">Amount ₹</th>}
                    {mayEdit && <th />}
                  </tr>
                </thead>
                <tbody>
                  {mayEdit
                    ? rows.map((r, k) => (
                        <tr key={r.key} id={`mi-row-${k + 1}`} className={r.extra ? "warn-row" : ""}>
                          <td>{k + 1}</td>
                          <td>
                            <b>{r.package_number || "Loose"}</b>
                          </td>
                          <td>
                            {r.item_name} <span className="small">{r.item_number}</span>
                            {r.customer_goods && <div className="small">Customer's goods: quantity only</div>}
                          </td>
                          <td>
                            {kind === "issue" ? (
                              r.location_name
                            ) : (
                              <Combobox value={r.location} ariaLabel={`Bin on row ${k + 1}`} onChange={(v) => setRow(r.key, { location: v })} options={bins.map((b) => ({ value: String(b.id), label: b.name }))} />
                            )}
                          </td>
                          <td>
                            <BatchLink id={r.batch} number={r.batch_number} newTab />
                          </td>
                          <td className="num">{r.in_package}</td>
                          <td className="num">
                            <input className="num" inputMode="decimal" aria-label={`Qty on row ${k + 1}`} value={r.qty} onChange={(ev) => setRow(r.key, { qty: ev.target.value })} />
                          </td>
                          <td>{r.unit_name}</td>
                          <td>
                            {kind === "issue" ? (
                              r.extra ? (
                                <span className="pill warn" title="Not on the pick list: taken from free stock">
                                  ⚠ Extra
                                </span>
                              ) : (
                                <span className="pill on">✓ On pick list</span>
                              )
                            ) : r.package ? (
                              <span className="small">Keeps its number</span>
                            ) : (
                              <Combobox
                                value={r.package_type}
                                ariaLabel={`Package type on row ${k + 1}`}
                                placeholder="Package Type"
                                onChange={(v) => setRow(r.key, { package_type: v })}
                                options={PACKAGE_TYPES.map(([value, label]) => ({ value, label }))}
                              />
                            )}
                          </td>
                          <td>
                            <button type="button" className="link danger" aria-label="Remove row" onClick={() => setRows((rs) => rs.filter((x) => x.key !== r.key))}>
                              ✕
                            </button>
                          </td>
                        </tr>
                      ))
                    : savedRows.map((r) => (
                        <tr key={r.id} id={`mi-row-${r.position}`} className={r.extra ? "warn-row" : ""}>
                          <td>{r.position}</td>
                          <td>
                            <b>{r.package_number || r.made_package_number || "Loose"}</b>
                          </td>
                          <td>
                            {r.item_name} <span className="small">{r.item_number}</span>
                          </td>
                          <td>{r.location_name}</td>
                          <td>
                            <BatchLink id={r.batch} number={r.batch_number} />
                          </td>
                          <td />
                          <td className="num">{r.qty}</td>
                          <td>{r.unit_name}</td>
                          <td>
                            {kind === "issue" ? (
                              r.extra ? (
                                <span className="pill warn">⚠ Extra</span>
                              ) : (
                                <span className="pill on">✓ On pick list</span>
                              )
                            ) : r.made_package_number ? (
                              <span className="small">New {r.package_type_label}</span>
                            ) : r.package_type_label ? (
                              <span className="small">New {r.package_type_label} on Submit</span>
                            ) : (
                              <span className="small">Keeps its number</span>
                            )}
                          </td>
                          {showCost && <td className="num">{r.customer_goods ? "Qty only" : money(r.cost)}</td>}
                        </tr>
                      ))}
                  {(mayEdit ? rows : savedRows).length === 0 && (
                    <tr>
                      <td colSpan={10} className="small">
                        Nothing scanned yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            {mayEdit && (
              <p className="small">
                {kind === "issue"
                  ? "A package goes out whole: type a smaller Issue Qty if only part of it is taken. A package of a material of the order that is not on its pick list comes from free stock as \"Extra\". Issuing more than the order needs is allowed: send back what is left with a Material Return."
                  : "Type what is left in each opened package; it keeps its number and goes back to the bin shown (change it if it goes elsewhere). Loose goods go into a new package, numbered on Submit: pick its Package Type."}
              </p>
            )}
          </Fold>
          {kind === "return" && mayEdit && loose.length > 0 && (
            <Fold title="Loose Goods Out With The Order" open summary={`${loose.length} rows`}>
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>Item</th>
                    <th>Batch No</th>
                    <th>Went Out From</th>
                    <th className="num">Out</th>
                    <th>Unit</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {loose.map((o) => (
                    <tr key={`${o.item}-${o.batch}-${o.location}`}>
                      <td>{o.item_name}</td>
                      <td>{o.batch_number}</td>
                      <td>{o.location_name}</td>
                      <td className="num">{o.out}</td>
                      <td>{o.unit_name}</td>
                      <td>
                        <button type="button" className="link" onClick={() => setRows((rs) => [...rs, { ...fromOut(o), in_package: "" }])}>
                          Bring Back
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Fold>
          )}
          {e && <LedgerPosting url={`v1/${t.list}/${e.id}/ledger-posting/`} stamp={`${saved}-${e.status}`} />}
          {e && <StockEntries companyId={companyId} kind={t.type} id={e.id} stamp={`${saved}-${e.status}`} />}
        </div>
        <DocSide type={t.type} id={e?.id ?? null} onChange={() => setFiles((n) => n + 1)}>
          {materials.length > 0 && (
            <SidePanel title="Pick List Check">
              <table className="grid small">
                <thead>
                  <tr>
                    <th>Material</th>
                    <th className="num">Needed</th>
                    <th className="num">Issued</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {materials.map((m) => {
                    const here = mayEdit && kind === "issue" ? rows.filter((r) => r.item === m.item).reduce((s, r) => s + Number(r.qty || 0), 0) : 0;
                    const back = mayEdit && kind === "return" ? rows.filter((r) => r.item === m.item).reduce((s, r) => s + Number(r.qty || 0), 0) : 0;
                    const issued = Number(m.issued) + here - back;
                    const diff = issued - Number(m.required);
                    return (
                      <tr key={m.item}>
                        <td>{m.item_name}</td>
                        <td className="num">{m.required}</td>
                        <td className="num">{plain(issued)}</td>
                        <td>{Math.abs(diff) < 0.0005 ? <span className="pill on">✓</span> : diff > 0 ? <span className="pill warn">+{plain(diff)}</span> : <span className="pill bad">{plain(-diff)} to go</span>}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              <p className="small">
                Whole order, {mayEdit ? `with this ${t.noun}` : "now"}, in each material's stock unit. Over-issue is not stopped: what is over comes back with a Material Return.
              </p>
            </SidePanel>
          )}
          {e && (
            <>
              {kind === "issue" && (e.others?.length ?? 0) > 0 && (
                <SidePanel title="Issues On This Order">
                  <SideRows rows={(e.others ?? []).map((x) => [x.number, `${shortDate(x.date)} · ${x.count} rows`] as [string, string])} />
                </SidePanel>
              )}
              <SidePanel title="Details">
                <SideRows
                  rows={[
                    ["Made By", e.created_by_name],
                    ["Submitted By", e.submitted_by_name],
                  ]}
                />
              </SidePanel>
              <SidePanel title="Activity">
                <ChangeLog company={companyId} type={t.type} id={e.id} stamp={JSON.stringify(e) + files} />
              </SidePanel>
            </>
          )}
        </DocSide>
      </div>
      {problems && <ProblemsPopup problems={problems} onGo={goTo} onClose={() => setProblems(null)} />}
      {noLedgers && <MissingLedgersPopup refusal={noLedgers} document={`the ${t.title.toLowerCase()}`} onClose={() => setNoLedgers(null)} />}
    </section>
  );
}

/** Read-only facts in the one look (label over value); empty ones are left out. */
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

/** Everything that stopped Submit, each with "Go to line". */
function ProblemsPopup(props: { problems: string[]; onGo: (line: number | null) => void; onClose: () => void }) {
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
                <td>
                  {rowOf(p) && (
                    <button type="button" className="link" onClick={() => props.onGo(rowOf(p))}>
                      Go to line
                    </button>
                  )}
                </td>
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
