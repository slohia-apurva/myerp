import { useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { announceSaved, closeThisTab, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { Connections } from "./Connections";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import {
  Fold,
  hashParam,
  openTab,
  SidePanel,
  SideRows,
  listStart,
} from "./Master";
import { useKept } from "./Keep";

/** Entry > Production > Production Plan (Sidharth, 2026-12-12, preview 8 in mockups/manufacturing).
 *
 * A project order: many products, often sharing BOM materials, in one plan. The plan explodes every
 * BOM level (products inside products), uses free stock of finished products first when ticked, and
 * shows the materials needed against stock, what other orders hold, what is coming on purchase orders
 * and the shortage. It holds and posts nothing; it is worked out again from stock each time it opens.
 * "Create ▾" makes draft manufacturing orders (inner products first) and draft purchase orders for the
 * bought shortages, one per preferred supplier. */

type Unit = {
  unit: number;
  name: string;
  whole_numbers: boolean;
  factor: string;
};
type Version = {
  id: number;
  number: string;
  version: number;
  name: string;
  is_default: boolean;
};
type Make = {
  id: number;
  name: string;
  item_number: string;
  stock_unit: number;
  sales_unit: number | null;
  units: Unit[];
  versions: Version[];
};
type Setup = {
  branches: { id: number; name: string; is_active: boolean }[];
  makes: Make[];
  sales_orders: { id: number; number: string; customer_name: string }[];
};
type Line = {
  position?: number;
  item: number;
  item_name: string;
  item_number?: string;
  bom: number;
  bom_number?: string;
  bom_version?: number;
  qty: string;
  unit: number;
  unit_name?: string;
  due_date: string | null;
};
type Product = {
  item: number;
  item_name: string;
  item_number: string;
  bom_number: string;
  bom_version: number;
  ordered: string;
  inside: string;
  inside_of: string[];
  total: string;
  free: string;
  from_stock: string;
  to_make: string;
  unit_name: string;
  circle: boolean;
};
type Material = {
  item: number;
  item_name: string;
  item_number: string;
  group_name: string;
  source: string;
  needed: string;
  in_stock: string;
  held: string;
  free: string;
  coming: string;
  shortage: string;
  unit_name: string;
  state: string;
  used_by: { name: string; qty: string }[];
  supplier_name: string;
};
type Plan = {
  id: number;
  company: number;
  number: string;
  name: string;
  plan_date: string;
  branch: number;
  branch_name: string;
  customer: number | null;
  customer_name: string;
  sales_order: number | null;
  sales_order_number: string;
  needed_by: string | null;
  notes: string;
  use_free_stock: boolean;
  product_count: number;
  created_by_name: string;
  created_at: string;
  lines?: Line[];
  products?: Product[];
  materials?: Material[];
  made_mos?: {
    id: number;
    number: string;
    status_label: string;
    item_name: string;
    qty: string;
    unit_name: string;
  }[];
  made_pos?: {
    id: number;
    number: string;
    status_label: string;
    supplier_name: string;
    line_count: number;
  }[];
  to_make_count?: number;
  to_buy_count?: number;
  left_out?: string[];
};
type Row = {
  key: number;
  item: string;
  bom: string;
  qty: string;
  unit: string;
  due_date: string;
};

export const planBase = (companyId: number) =>
  `#/companies/${companyId}/production-plans`;
const CRUMB = "Entry › Production › Production Plan";
const shortDate = (iso: string | null) =>
  iso ? iso.slice(0, 10).split("-").reverse().join("/") : "";
const at = (iso: string) =>
  `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const can = (session: SignedIn, action: string) =>
  session.permissions.includes(`production.${action}`);
const today = () => new Date().toLocaleDateString("en-CA");
const pdf = (id: number, short = false, download = false) =>
  openTab(
    `/api/v1/production-plans/${id}/pdf/?${short ? "short=1&" : ""}${download ? "download=1" : ""}`,
  );
const STATES: Record<string, [string, string]> = {
  in_stock: ["In Stock", "pill on"],
  coming: ["Coming In POs", "pill warn"],
  short: ["Short", "pill bad"],
  ask_customer: ["Ask Customer", "pill warn"],
  no_bom: ["No BOM", "pill bad"],
};
let nextKey = 1;
const blankRow = (): Row => ({
  key: nextKey++,
  item: "",
  bom: "",
  qty: "",
  unit: "",
  due_date: "",
});
const rowOf = (l: Line): Row => ({
  key: nextKey++,
  item: String(l.item),
  bom: String(l.bom),
  qty: l.qty,
  unit: String(l.unit),
  due_date: l.due_date ?? "",
});

export function ProductionPlansPage({
  companyId,
  session,
}: {
  companyId: number;
  session: SignedIn;
}) {
  const view = Number(hashParam("view"));
  if (view > 0)
    return (
      <PlanView key={view} companyId={companyId} id={view} session={session} />
    );
  if (hashParam("form") === "new")
    return (
      <PlanView key="new" companyId={companyId} id={0} session={session} />
    );
  return <PlanList companyId={companyId} session={session} />;
}

const COLUMNS: Column<Plan>[] = [
  {
    key: "number",
    label: "Plan No",
    fixed: true,
    text: (p) => p.number,
    cell: (p) => <b>{p.number}</b>,
  },
  {
    key: "name",
    label: "Plan Name",
    standard: true,
    text: (p) => p.name,
    cell: (p) => p.name,
  },
  {
    key: "date",
    label: "Date",
    standard: true,
    nowrap: true,
    text: (p) => shortDate(p.plan_date),
    cell: (p) => shortDate(p.plan_date),
  },
  {
    key: "customer",
    label: "Customer / Sales Order",
    standard: true,
    text: (p) =>
      [p.customer_name, p.sales_order_number].filter(Boolean).join(" · "),
    cell: (p) =>
      [p.customer_name, p.sales_order_number].filter(Boolean).join(" · "),
  },
  {
    key: "products",
    label: "Products",
    standard: true,
    num: true,
    text: (p) => String(p.product_count),
    cell: (p) => p.product_count,
  },
  {
    key: "branch",
    label: "Branch",
    standard: true,
    text: (p) => p.branch_name,
    cell: (p) => p.branch_name,
  },
  {
    key: "needed_by",
    label: "Needed By",
    standard: true,
    nowrap: true,
    text: (p) => shortDate(p.needed_by),
    cell: (p) => shortDate(p.needed_by),
  },
];

function PlanList({
  companyId,
  session,
}: {
  companyId: number;
  session: SignedIn;
}) {
  const list = useEntryList<Plan>({
    name: "ProductionPlans",
    list: "production-plans",
    url: `v1/companies/${companyId}/production-plans/?view=all`,
    all: COLUMNS,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>(
    "ProductionPlans.selectedId",
    null,
  );
  useCreated("production_plan_saved", (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((r) => r.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({
    title: "Production plans",
    scope: "",
    load: list.load,
  });
  const open = (id: number) => openTab(`${planBase(companyId)}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title="Production Plans"
        crumbs={[{ label: "Entry › Production", href: planBase(companyId) }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? "plan" : "plans"} · products of a project order and the materials they need`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {can(session, "create") && (
              <button
                type="button"
                onClick={() => openTab(`${planBase(companyId)}?form=new`)}
              >
                New Production Plan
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
          {list.filtered && (
            <div className="row filters no-print">
              <button
                type="button"
                className="link"
                onClick={() => list.setSearch({})}
              >
                Clear searches
              </button>
            </div>
          )}
          <table className="pick po-list">
            <thead>
              <ListHeads
                shown={columns.shown}
                search={list.search}
                setSearch={list.setSearch}
                heading={columns.heading}
              />
            </thead>
            <tbody>
              {list.data && shown.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length} className="small">
                    No production plans match.
                  </td>
                </tr>
              )}
              {shown.map((p) => (
                <tr
                  key={p.id}
                  tabIndex={0}
                  className={selected?.id === p.id ? "selected" : ""}
                  onClick={() =>
                    setSelectedId(selected?.id === p.id ? null : p.id)
                  }
                  onDoubleClick={() => open(p.id)}
                  onKeyDown={(ev) => {
                    if (ev.key === "Enter") open(p.id);
                  }}
                >
                  <Cells shown={columns.shown} row={p} />
                </tr>
              ))}
            </tbody>
          </table>
          <Pager data={list.data} noun="plans" onPage={list.setPage} />
          {shown.length > 0 && (
            <p className="small no-print">
              Click a plan to see it at the right; double-click or press Enter
              to open it.
            </p>
          )}
        </div>
        {selected && (
          <div className="side-col" aria-label="Production plan details">
            <SidePanel title={selected.number} tag={selected.name}>
              <SideRows
                rows={[
                  ["Date", shortDate(selected.plan_date)],
                  ["Customer", selected.customer_name],
                  ["Sales Order", selected.sales_order_number],
                  ["Products", String(selected.product_count)],
                  ["Needed By", shortDate(selected.needed_by)],
                ]}
              />
              <div className="side-buttons">
                <button type="button" onClick={() => open(selected.id)}>
                  Open
                </button>
                <button
                  type="button"
                  className="link"
                  onClick={() => pdf(selected.id)}
                >
                  Print
                </button>
              </div>
            </SidePanel>
            <SidePanel title="Activity">
              <ChangeLog
                company={companyId}
                type="production_plan"
                id={selected.id}
                stamp={JSON.stringify(selected)}
              />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One plan -----------------------------------------------------------------------------

function PlanView({
  companyId,
  id,
  session,
}: {
  companyId: number;
  id: number;
  session: SignedIn;
}) {
  const base = planBase(companyId);
  const [p, setP] = useState<Plan | null>(null);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [error, setError] = useState<unknown>("");
  const [name, setName] = useState("");
  const [date, setDate] = useState(today());
  const [branch, setBranch] = useState("");
  const [salesOrder, setSalesOrder] = useState("");
  const [neededBy, setNeededBy] = useState("");
  const [notes, setNotes] = useState("");
  const [useFree, setUseFree] = useState(true);
  const [rows, setRows] = useState<Row[]>(() => [blankRow()]);
  const [editing, setEditing] = useState(!id);
  const [deleting, setDeleting] = useState(false);
  const [leftOut, setLeftOut] = useState<string[]>([]);
  const [files, setFiles] = useState(0);
  const [busy, setBusy] = useState(false);
  const take = useCallback((x: Plan) => {
    setP(x);
    setName(x.name);
    setDate(x.plan_date);
    setBranch(String(x.branch));
    setSalesOrder(x.sales_order ? String(x.sales_order) : "");
    setNeededBy(x.needed_by ?? "");
    setNotes(x.notes);
    setUseFree(x.use_free_stock);
    setRows((x.lines ?? []).length ? (x.lines ?? []).map(rowOf) : [blankRow()]);
  }, []);
  useEffect(() => {
    if (id)
      api<Plan>(`v1/production-plans/${id}/`).then(take, (err) =>
        setError(err),
      );
  }, [id, take]);
  const mayEdit = can(session, "create");
  const made = (p?.made_mos?.length ?? 0) + (p?.made_pos?.length ?? 0) > 0;
  useEffect(() => {
    if (!editing || setup) return;
    api<Setup>(
      `v1/companies/${companyId}/manufacturing-orders/form/?search=1`,
    ).then(
      (s) => {
        setSetup(s);
        const live = s.branches.filter((b) => b.is_active);
        if (live.length === 1) setBranch((b) => b || String(live[0].id));
      },
      (err) => setError(err),
    );
  }, [editing, setup, companyId]);
  const makes = setup?.makes ?? [];
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Plan) => {
    take(x);
    setEditing(false);
    announceSaved("production_plan_saved", { id: x.id, name: x.number });
    if (!id)
      window.history.replaceState(
        window.history.state,
        "",
        `${window.location.pathname}${window.location.search}${base}?view=${x.id}`,
      );
  };
  const save = async () => {
    setError("");
    setBusy(true);
    const body = {
      name,
      plan_date: date,
      branch: Number(branch) || 0,
      sales_order: Number(salesOrder) || null,
      needed_by: neededBy || null,
      notes,
      use_free_stock: useFree,
      lines: rows
        .filter((r) => r.item)
        .map((r) => ({
          item: Number(r.item),
          bom: Number(r.bom) || null,
          qty: r.qty || "0",
          unit: Number(r.unit) || 0,
          due_date: r.due_date || null,
        })),
    };
    try {
      done(
        p
          ? await api<Plan>(`v1/production-plans/${p.id}/`, body, "PATCH")
          : await api<Plan>(
              `v1/companies/${companyId}/production-plans/`,
              body,
            ),
      );
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  /** "Load Products": the sales order's lines that we make, each with its ★ BOM version. */
  const load = async () => {
    if (!salesOrder) return;
    setError("");
    try {
      const got = await api<{ lines: Line[]; delivery_date: string | null }>(
        `v1/companies/${companyId}/production-plans/load/?sales_order=${salesOrder}`,
      );
      if (!got.lines.length)
        return setError("None of this sales order's products has a BOM.");
      setRows(got.lines.map(rowOf));
      if (got.delivery_date) setNeededBy((n) => n || (got.delivery_date ?? ""));
    } catch (err) {
      setError(err);
    }
  };
  const make = async (what: "mos" | "pos") => {
    if (!p) return;
    setError("");
    setBusy(true);
    try {
      const x = await api<Plan>(`v1/production-plans/${p.id}/make/`, { what });
      take(x);
      setLeftOut(x.left_out ?? []);
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  const remove = async () => {
    if (!p) return;
    setBusy(true);
    try {
      await api(`v1/production-plans/${p.id}/`, undefined, "DELETE");
      announceSaved("production_plan_saved", { id: 0, name: "" });
      close();
    } catch (err) {
      setError(err);
    }
    setBusy(false);
  };
  if (id && !p)
    return (
      <section className="page">
        <PageHeader
          title="Production Plan"
          crumbs={[{ label: CRUMB, href: base }]}
        />
        <ErrorNote error={error} />
      </section>
    );
  const products = p?.products ?? [];
  const materials = p?.materials ?? [];
  const short = materials.filter((m) => Number(m.shortage) > 0);
  const madeMos = p?.made_mos ?? [];
  const madePos = p?.made_pos ?? [];
  const title = p ? `Production Plan ${p.number}` : "New Production Plan";
  const printItems = p
    ? [
        { label: "Material Requirement", onClick: () => pdf(p.id) },
        { label: "Shortage List", onClick: () => pdf(p.id, true) },
        { label: "Download PDF", onClick: () => pdf(p.id, false, true) },
      ]
    : [];
  const createItems = p
    ? [
        madeMos.length
          ? {
              label: `Manufacturing Orders made (${madeMos.length})`,
              onClick: () => undefined,
              disabled: true,
            }
          : {
              label: `Draft Manufacturing Orders (${p.to_make_count ?? 0})`,
              onClick: () => make("mos"),
              disabled: busy || !p.to_make_count,
              title: p.to_make_count
                ? "One draft order per product to make, inner products first"
                : "Free stock covers every product",
            },
        madePos.length
          ? {
              label: `Purchase Orders made (${madePos.length})`,
              onClick: () => undefined,
              disabled: true,
            }
          : {
              label: `Draft Purchase Orders For Shortages (${p.to_buy_count ?? 0})`,
              onClick: () => make("pos"),
              disabled: busy || !p.to_buy_count,
              title: p.to_buy_count
                ? "One draft order per preferred supplier"
                : "No bought material is short",
            },
      ]
    : [];
  const branches = (setup?.branches ?? [])
    .filter((b) => b.is_active || String(b.id) === branch)
    .map((b) => ({ value: String(b.id), label: b.name }));
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={
          p
            ? `${p.name} · made ${at(p.created_at)}${p.created_by_name ? ` by ${p.created_by_name}` : ""} · worked out from stock as of now`
            : "Nothing is saved until you press Save"
        }
        crumbs={[{ label: CRUMB, href: base }]}
        actions={
          <>
            <button
              type="button"
              className="link"
              onClick={
                editing && p
                  ? () => {
                      take(p);
                      setEditing(false);
                    }
                  : close
              }
            >
              {editing && p ? "Cancel" : "Close"}
            </button>
            {p && !editing && mayEdit && !made && !deleting && (
              <button
                type="button"
                className="link danger"
                onClick={() => setDeleting(true)}
              >
                Delete
              </button>
            )}
            {p && !editing && <ActionsMenu label="Print" items={printItems} />}
            {p && !editing && mayEdit && (
              <ActionsMenu label="Create" main items={createItems} />
            )}
            {p && !editing && mayEdit && (
              <button
                type="button"
                className="link"
                onClick={() => setEditing(true)}
              >
                Edit
              </button>
            )}
            {editing && mayEdit && (
              <button type="button" disabled={busy} onClick={save}>
                Save
              </button>
            )}
          </>
        }
      />
      <div className="doc-page">
        <div className="side-main">
          {deleting && p && (
            <div className="use-note no-print">
              <b>Delete production plan {p.number}?</b>
              <p className="small">
                The plan holds and posts nothing, so nothing else changes.
              </p>
              <div className="buttons">
                <button
                  type="button"
                  className="link"
                  onClick={() => setDeleting(false)}
                >
                  Keep it
                </button>
                <button
                  type="button"
                  className="link danger"
                  disabled={busy}
                  onClick={remove}
                >
                  Delete Production Plan
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          {leftOut.length > 0 && (
            <p className="use-note">
              Left out of the purchase orders (no Preferred Supplier):{" "}
              {leftOut.join(", ")}.
            </p>
          )}
          <Fold
            title="Details"
            open
            summary={[p?.number, name, shortDate(date)]
              .filter(Boolean)
              .join(" · ")}
          >
            {editing ? (
              <div className="item-fields">
                <label>
                  <span className="req">Plan Name</span>
                  <input
                    value={name}
                    maxLength={120}
                    placeholder="e.g. Hotel Chain Gift Order"
                    onChange={(ev) => setName(ev.target.value)}
                  />
                </label>
                <label>
                  <span className="req">Plan Date</span>
                  <input
                    type="date"
                    value={date}
                    onChange={(ev) => setDate(ev.target.value)}
                  />
                </label>
                <label>
                  <span className="req">Branch</span>
                  <Combobox
                    value={branch}
                    onChange={setBranch}
                    ariaLabel="Branch"
                    options={branches}
                  />
                </label>
                <label>
                  Sales Order
                  <Combobox
                    value={salesOrder}
                    onChange={setSalesOrder}
                    empty="None"
                    ariaLabel="Sales order"
                    options={(setup?.sales_orders ?? []).map((s) => ({
                      value: String(s.id),
                      label: s.number,
                      hint: s.customer_name,
                    }))}
                  />
                  {salesOrder && (
                    <button type="button" className="link" onClick={load}>
                      Load Products
                    </button>
                  )}
                  <span className="small">
                    The customer comes from the sales order
                  </span>
                </label>
                <label>
                  Needed By
                  <input
                    type="date"
                    value={neededBy}
                    onChange={(ev) => setNeededBy(ev.target.value)}
                  />
                </label>
                <label className="check">
                  <input
                    type="checkbox"
                    checked={useFree}
                    onChange={(ev) => setUseFree(ev.target.checked)}
                  />
                  Use free stock of finished products first
                  <span className="small">
                    Products already in stock and not held for other orders are
                    not made again
                  </span>
                </label>
                <label className="wide">
                  Notes
                  <input
                    value={notes}
                    maxLength={500}
                    onChange={(ev) => setNotes(ev.target.value)}
                  />
                </label>
              </div>
            ) : (
              p && (
                <Facts
                  rows={[
                    ["Plan Name", p.name],
                    ["Plan Date", shortDate(p.plan_date)],
                    ["Branch", p.branch_name],
                    ["Customer", p.customer_name],
                    ["Sales Order", p.sales_order_number],
                    ["Needed By", shortDate(p.needed_by)],
                    [
                      "Free Stock",
                      p.use_free_stock ? "Used first" : "Not used",
                    ],
                    ["Notes", p.notes],
                  ]}
                />
              )
            )}
          </Fold>
          <Fold
            title="Products In This Project"
            open
            summary={`${editing ? rows.filter((r) => r.item).length : (p?.lines?.length ?? 0)} products`}
          >
            {editing ? (
              <>
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th style={{ minWidth: 240 }}>Product</th>
                        <th style={{ minWidth: 160 }}>BOM Version</th>
                        <th className="num">Qty</th>
                        <th style={{ minWidth: 100 }}>Unit</th>
                        <th>Due Date</th>
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {rows.map((r, k) => {
                        const set = (patch: Partial<Row>) =>
                          setRows((rs) =>
                            rs.map((x) =>
                              x.key === r.key ? { ...x, ...patch } : x,
                            ),
                          );
                        const m = makes.find((i) => String(i.id) === r.item);
                        return (
                          <tr key={r.key}>
                            <td>{k + 1}</td>
                            <td>
                              <Combobox
                                value={r.item}
                                ariaLabel={`Product on row ${k + 1}`}
                                placeholder="Items that have an active BOM…"
                                onChange={(v) => {
                                  const n = makes.find(
                                    (i) => String(i.id) === v,
                                  );
                                  set({
                                    item: v,
                                    bom: String(n?.versions[0]?.id ?? ""),
                                    unit: String(
                                      n?.sales_unit ?? n?.stock_unit ?? "",
                                    ),
                                  });
                                }}
                                options={makes.map((i) => ({
                                  value: String(i.id),
                                  label: i.name,
                                  hint: i.item_number,
                                }))}
                              />
                            </td>
                            <td>
                              <Combobox
                                value={r.bom}
                                ariaLabel={`BOM version on row ${k + 1}`}
                                onChange={(v) => set({ bom: v })}
                                options={(m?.versions ?? []).map((v) => ({
                                  value: String(v.id),
                                  label: `${v.number} v${v.version}${v.is_default ? " ★" : ""}`,
                                  hint: v.name,
                                }))}
                              />
                            </td>
                            <td className="num">
                              <input
                                className="num"
                                inputMode="decimal"
                                aria-label={`Qty on row ${k + 1}`}
                                value={r.qty}
                                onChange={(ev) => set({ qty: ev.target.value })}
                              />
                            </td>
                            <td>
                              <Combobox
                                value={r.unit}
                                ariaLabel={`Unit on row ${k + 1}`}
                                onChange={(v) => set({ unit: v })}
                                options={(m?.units ?? []).map((u) => ({
                                  value: String(u.unit),
                                  label: u.name,
                                }))}
                              />
                            </td>
                            <td>
                              <input
                                type="date"
                                aria-label={`Due date on row ${k + 1}`}
                                value={r.due_date}
                                onChange={(ev) =>
                                  set({ due_date: ev.target.value })
                                }
                              />
                            </td>
                            <td>
                              <button
                                type="button"
                                className="link danger"
                                aria-label="Remove row"
                                onClick={() =>
                                  setRows((rs) =>
                                    rs.filter((x) => x.key !== r.key),
                                  )
                                }
                              >
                                ✕
                              </button>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <div className="buttons">
                  <button
                    type="button"
                    className="link"
                    onClick={() => setRows((rs) => [...rs, blankRow()])}
                  >
                    + Add Product
                  </button>
                </div>
                <p className="small">
                  Only items with an active BOM can be planned. Products inside
                  these products (their own BOMs) are found by the plan; do not
                  add them here.
                </p>
              </>
            ) : (
              <table className="grid po-lines">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Product</th>
                    <th>BOM Version</th>
                    <th className="num">Qty</th>
                    <th>Due Date</th>
                  </tr>
                </thead>
                <tbody>
                  {(p?.lines ?? []).map((l) => (
                    <tr key={l.position}>
                      <td>{l.position}</td>
                      <td>
                        {l.item_name}
                        <div className="small">{l.item_number}</div>
                      </td>
                      <td>{`${l.bom_number} v${l.bom_version}`}</td>
                      <td className="num">{`${l.qty} ${l.unit_name}`}</td>
                      <td>{shortDate(l.due_date)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Fold>
          {p && !editing && (
            <>
              <Fold
                title="Products To Make (All Levels)"
                open
                summary={`${p.to_make_count ?? 0} to make`}
              >
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>Product</th>
                        <th>BOM</th>
                        <th className="num">Ordered</th>
                        <th className="num">Inside Others</th>
                        <th className="num">Total</th>
                        <th className="num">Free Stock</th>
                        <th className="num">From Stock</th>
                        <th className="num">To Make</th>
                        <th>Unit</th>
                      </tr>
                    </thead>
                    <tbody>
                      {products.map((r) => (
                        <tr key={r.item}>
                          <td>
                            {r.item_name}
                            {r.inside_of.length > 0 && (
                              <div className="small">
                                Goes into {r.inside_of.join(", ")}
                              </div>
                            )}
                            {r.circle && (
                              <div className="small error">
                                Its BOM uses itself (directly or further down);
                                that level is left out
                              </div>
                            )}
                          </td>
                          <td>{`${r.bom_number} v${r.bom_version}`}</td>
                          <td className="num">{r.ordered}</td>
                          <td className="num">{r.inside}</td>
                          <td className="num">{r.total}</td>
                          <td className="num">{r.free}</td>
                          <td className="num">{r.from_stock}</td>
                          <td className="num">
                            <b>{r.to_make}</b>
                          </td>
                          <td>{r.unit_name}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <p className="small">
                  Outer products first. "Inside Others" is what the products
                  above need of this one.{" "}
                  {p.use_free_stock
                    ? "Free stock (in stock less held for other orders) is used first."
                    : "Free stock is not used: everything is made."}
                </p>
              </Fold>
              <Fold
                title="Materials Required"
                open
                summary={
                  short.length ? `${short.length} short` : "nothing short"
                }
              >
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>Material</th>
                        <th>Source</th>
                        <th className="num">Needed</th>
                        <th className="num">In Stock</th>
                        <th className="num">Held For Other Orders</th>
                        <th className="num">Free</th>
                        <th className="num">Coming In POs</th>
                        <th className="num">Shortage</th>
                        <th>Unit</th>
                        <th>State</th>
                      </tr>
                    </thead>
                    <tbody>
                      {materials.map((m) => {
                        const [label, pill] = STATES[m.state] ?? [
                          m.state,
                          "pill",
                        ];
                        return (
                          <tr key={m.item}>
                            <td>
                              {m.item_name}
                              <div className="small">
                                Used in{" "}
                                {m.used_by
                                  .map((u) => `${u.name} ${u.qty}`)
                                  .join(", ")}
                                {m.supplier_name &&
                                  ` · supplier ${m.supplier_name}`}
                              </div>
                            </td>
                            <td>{m.source}</td>
                            <td className="num">{m.needed}</td>
                            <td className="num">{m.in_stock}</td>
                            <td className="num">{m.held}</td>
                            <td className="num">{m.free}</td>
                            <td className="num">{m.coming}</td>
                            <td className="num">
                              {Number(m.shortage) > 0 ? (
                                <b className="error">{m.shortage}</b>
                              ) : (
                                m.shortage
                              )}
                            </td>
                            <td>{m.unit_name}</td>
                            <td>
                              <span className={pill}>{label}</span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <p className="small">
                  All quantities in each material's stock unit, for the whole
                  plan. Shortage = Needed less Free less Coming In POs.
                  Customer's materials are asked from the customer, not bought.
                </p>
              </Fold>
              {(madeMos.length > 0 || madePos.length > 0) && (
                <Fold
                  title="Made From This Plan"
                  open
                  summary={`${madeMos.length} manufacturing, ${madePos.length} purchase`}
                >
                  <table className="grid po-lines">
                    <tbody>
                      {madeMos.map((m) => (
                        <tr key={`mo${m.id}`}>
                          <td>
                            <a
                              href={`#/companies/${companyId}/manufacturing-orders?view=${m.id}`}
                            >
                              {m.number || "Draft"}
                            </a>
                          </td>
                          <td>Manufacturing Order</td>
                          <td>{`${m.item_name} · ${m.qty} ${m.unit_name}`}</td>
                          <td>{m.status_label}</td>
                        </tr>
                      ))}
                      {madePos.map((o) => (
                        <tr key={`po${o.id}`}>
                          <td>
                            <a
                              href={`#/companies/${companyId}/purchase-orders?view=${o.id}`}
                            >
                              {o.number || "Draft"}
                            </a>
                          </td>
                          <td>Purchase Order</td>
                          <td>{`${o.supplier_name} · ${o.line_count} ${o.line_count === 1 ? "line" : "lines"}`}</td>
                          <td>{o.status_label}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <p className="small">
                    They are drafts: check and submit each one.
                  </p>
                </Fold>
              )}
              <Connections
                companyId={companyId}
                kind="production_plan"
                id={p.id}
                stamp={JSON.stringify([madeMos.length, madePos.length])}
              />
            </>
          )}
        </div>
        <DocSide
          type="production_plan"
          id={p?.id ?? null}
          onChange={() => setFiles((n) => n + 1)}
        >
          {p && (
            <>
              <SidePanel title="Plan At A Glance">
                <SideRows
                  rows={[
                    ["Products", String(p.lines?.length ?? 0)],
                    ["To Make (All Levels)", String(p.to_make_count ?? 0)],
                    ["Materials", String(materials.length)],
                    ["Short", String(short.length)],
                    ["Bought And Short", String(p.to_buy_count ?? 0)],
                  ]}
                />
                <p className="small">
                  The plan holds no stock and posts nothing.
                </p>
              </SidePanel>
              <SidePanel title="Activity">
                <ChangeLog
                  company={companyId}
                  type="production_plan"
                  id={p.id}
                  stamp={JSON.stringify(p) + files}
                />
              </SidePanel>
            </>
          )}
        </DocSide>
      </div>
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
