import { ItemLink } from "./ItemLink";
import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { useTransporterSearch } from "./Shipments";
import { StockEntries } from "./StockEntries";
import { api, ApiError, type SignedIn, API_ROOT } from "./api";
import { DocSide } from "./Attachments";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader } from "./Brand";
import { Combobox } from "./Combobox";
import { useItemSearch } from "./ItemSearch";
import { usePeopleSearch } from "./SalesPeople";
import { announceSaved, closeThisTab, creatable, itemCreatable, useCreated } from "./Create";
import { ErrorNote } from "./ErrorNote";
import { ActionsMenu, usePrintMenu } from "./Exchange";
import { Cells, ListHeads, type Column } from "./Columns";
import { useEntryList } from "./EntryList";
import { Pager } from "./Pager";
import { PackagesBox, type PackageRow } from "./GoodsReceipts";
import { batchNumberOf, emptyPut, newKey, PutAwayEditor, PutAwayFolded, putsQty, savedBatch, useBatches, type PutRow } from "./PutAway";
import { BAG_PRINT, BagLabelPrint, labelSize, type LabelSize } from "./GrnPrint";
import { Fold, hashParam, openTab, SidePanel, SideRows, listStart } from "./Master";
import { useKept } from "./Keep";
import { FoldAllBoxes } from "./FoldAll";

/** Entry > Stock > Stock Receipt and Stock Delivery: a customer's own goods coming in (their tea for
 * job work, their packing material, against their challan) and going back to them unused
 * (Sidharth, 2026-11-22, preview 9c in mockups/planning). Only items marked "Customer Provided";
 * quantity only, nothing in the books; held as that customer's stock and never mixed with ours.
 * Draft → Submit; Cancel moves the stock back. */

export type Kind = "receipt" | "delivery";
type Bin = {
  id: number;
  location_name: string;
  batch_number: string;
  package_number: string;
  qty: string;
  qty_unit: string;
};
/** A receipt's "Put away into bins" row, in the line's unit. */
type Put = {
  id: number;
  location: number | null;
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
};
type Line = {
  id: number;
  position: number;
  item: number;
  item_name: string;
  item_number: string;
  /** Bill and Hold: "Our Item IT-004120 (…)" the customer's item was bought as. */
  held_as?: string;
  hsn: string;
  batch_tracked: boolean;
  unit: number;
  unit_name: string;
  stock_unit_name: string;
  qty: string;
  location: number | null;
  location_name: string;
  batch_number: string;
  expiry_date: string | null;
  bags: number;
  package_type: string;
  package_type_label: string;
  picked?: string;
  short_picked?: boolean;
  bins?: Bin[];
  puts?: Put[];
};
type Entry = {
  id: number;
  company: number;
  company_name: string;
  kind: Kind;
  kind_label: string;
  number: string;
  status: string;
  status_label: string;
  customer: number;
  customer_name: string;
  branch: number;
  branch_name: string;
  area: number | null;
  place_name: string;
  entry_date: string;
  challan_no: string;
  challan_date: string | null;
  reason: string;
  /** Bill and Hold: the delivery note that made this receipt; it goes back only with that note. */
  delivery_note?: number | null;
  delivery_note_number?: string;
  /** The Material Request to Customer these goods come against (Sidharth, 2026-12-09). */
  material_request?: number | null;
  material_request_number?: string;
  transporter: number | null;
  transporter_name: string;
  vehicle_no: string;
  eway_bill_no: string;
  stores_person: number | null;
  stores_person_name: string;
  notes: string;
  cancel_reason: string;
  created_by_name: string;
  created_at: string;
  submitted_at: string | null;
  submitted_by_name: string;
  items?: string;
  lines?: Line[];
  packages?: PackageRow[];
};
type FormItem = {
  id: number;
  name: string;
  item_number: string;
  batch_tracked: boolean;
  owner_name: string;
  customer: number | null;
  stock_unit: number;
  units: {
    unit: number;
    name: string;
    whole_numbers: boolean;
    factor: string;
  }[];
  held: string | null;
};
type Setup = {
  customer_group: number | null;
  customers: { id: number; name: string; is_active: boolean; items: number }[];
  branches: {
    id: number;
    name: string;
    is_active: boolean;
    areas: { id: number; name: string; is_active: boolean }[];
    places: { id: number; label: string }[];
  }[];
  package_types: { id: string; name: string }[];
  items: FormItem[];
  /** The customer's submitted Material Requests still waiting for goods. */
  requests?: OpenRequest[];
};
type OpenRequest = {
  id: number;
  number: string;
  needed_by: string | null;
  sales_order_number: string;
  lines: { item: number; item_name: string; unit: number; unit_name: string; pending: string }[];
};
type Problem = { line: number | null; text: string };

const TEXT = {
  receipt: {
    title: "Stock Receipt",
    one: "receipt",
    many: "receipts",
    page: "stock-receipts",
    person: "Received By",
    place: "Put In",
    sub: "a customer's own goods coming in",
  },
  delivery: {
    title: "Stock Delivery",
    one: "delivery",
    many: "deliveries",
    page: "stock-deliveries",
    person: "Handed Over By",
    place: "Taken From",
    sub: "a customer's own goods going back to them",
  },
};
const VIEWS: [string, string][] = [
  ["all", "All"],
  ["draft", "Draft"],
  ["submitted", "Submitted"],
  ["cancelled", "Cancelled"],
];
export const customerStockBase = (companyId: number, kind: Kind) => `#/companies/${companyId}/${TEXT[kind].page}`;
const shortDate = (iso: string | null) => (iso ? iso.slice(0, 10).split("-").reverse().join("/") : "");
const at = (iso: string) => `${shortDate(iso)} at ${new Date(iso).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}`;
const pillClass = (s: string) => (s === "submitted" ? "pill on" : s === "draft" ? "pill warn" : "pill");
const plain = (n: number) => String(Number(n.toFixed(3)));
const can = (session: SignedIn, action: string) => session.permissions.includes(`stock.${action}`);
const today = () => new Date().toLocaleDateString("en-CA");
const pdf = (id: number, download = false, office = false) => openTab(`${API_ROOT}/v1/customer-stock/${id}/pdf/${download ? "?download=1" : office ? "?layout=office" : ""}`);
const recordType = (kind: Kind) => (kind === "receipt" ? "stock_receipt" : "stock_delivery");

export function CustomerStockPage({ companyId, session, kind }: { companyId: number; session: SignedIn; kind: Kind }) {
  const view = Number(hashParam("view"));
  const print = hashParam("print");
  const bagSize = labelSize(print, BAG_PRINT);
  if (view > 0 && bagSize) return <Labels id={view} size={bagSize} />;
  if (view > 0) return <EntryView companyId={companyId} id={view} session={session} kind={kind} />;
  if (hashParam("form") === "new") return <EntryView companyId={companyId} id={0} session={session} kind={kind} />;
  return <EntryList companyId={companyId} session={session} kind={kind} />;
}

function Labels({ id, size }: { id: number; size: LabelSize }) {
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  useEffect(() => {
    api<Entry>(`v1/customer-stock/${id}/`).then(setE, setError);
  }, [id]);
  if (!e)
    return (
      <section className="page">
        <ErrorNote error={error} />
      </section>
    );
  const only = (hashParam("only") ?? "").split(",").map(Number).filter(Boolean);
  const bags = (e.packages ?? []).filter((k) => !only.length || only.includes(k.id));
  return <BagLabelPrint size={size} party={`Customer ${e.customer_name}`} co={`${e.customer_name}'s goods · ${e.company_name}`} foot={`${shortDate(e.entry_date)} · ${e.number}`} number={e.number} bags={bags} />;
}

function listColumns(kind: Kind): Column<Entry>[] {
  return [
    { key: "number", label: kind === "receipt" ? "Receipt No" : "Delivery No", fixed: true, text: (e) => e.number || "Draft", cell: (e) => <b>{e.number || "Draft"}</b> },
    { key: "date", label: "Date", standard: true, nowrap: true, text: (e) => shortDate(e.entry_date), cell: (e) => shortDate(e.entry_date) },
    { key: "customer", label: "Customer", standard: true, search: "customer_name", text: (e) => e.customer_name, cell: (e) => e.customer_name },
    { key: "place", label: "Branch", standard: true, text: (e) => e.place_name, cell: (e) => e.place_name },
    ...(kind === "receipt" ? [{ key: "challan", label: "Customer's Challan", standard: true, text: (e: Entry) => e.challan_no, cell: (e: Entry) => e.challan_no }] : []),
    { key: "items", label: "Items", standard: true, sort: false, text: (e) => e.items ?? "", cell: (e) => e.items },
    { key: "status", label: "Status", standard: true, text: (e) => e.status_label, cell: (e) => <span className={pillClass(e.status)}>{e.status_label}</span> },
    { key: "transporter", label: "Transporter", text: (e) => e.transporter_name, cell: (e) => e.transporter_name },
    { key: "reason", label: "Reason", text: (e) => e.reason, cell: (e) => e.reason },
  ];
}

function EntryList({ companyId, session, kind }: { companyId: number; session: SignedIn; kind: Kind }) {
  const text = TEXT[kind];
  const cols = useMemo(() => listColumns(kind), [kind]);
  const [view, setView] = useKept("CustomerStock.view", () => listStart("all").view);
  // 25 a page, searched and sorted on the server (Sidharth, 2026-11-30).
  const list = useEntryList<Entry>({
    name: `CustomerStock.${kind}`,
    list: `customer-stock-${kind}`,
    url: `v1/companies/${companyId}/customer-stock/?kind=${kind}&view=${view}`,
    all: cols,
    start: listStart("").search,
  });
  const { columns, rows: shown, reload } = list;
  const [selectedId, setSelectedId] = useKept<number | null>("CustomerStock.selectedId", null);
  useCreated(`${recordType(kind)}_saved`, (c) => {
    reload();
    setSelectedId(c.id);
  });
  const selected = shown.find((e) => e.id === selectedId) ?? null;
  const count = list.data?.count ?? 0;
  const printing = usePrintMenu({
    title: `Stock ${text.many}: ${VIEWS.find(([v]) => v === view)?.[1] ?? ""}`,
    scope: "",
    load: list.load,
  });
  const base = customerStockBase(companyId, kind);
  const open = (id: number) => openTab(`${base}?view=${id}`);
  return (
    <section className="page">
      <PageHeader
        title={text.title}
        crumbs={[{ label: "Entry › Stock", href: base }]}
        sub={`${list.data ? count.toLocaleString("en-IN") : "…"} ${count === 1 ? text.one : text.many} · ${text.sub}`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {can(session, "create") && (
              <button type="button" onClick={() => openTab(`${base}?form=new`)}>
                New {text.title}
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
                    No stock {text.many} match.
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
          <Pager data={list.data} noun={text.many} onPage={list.setPage} />
          {shown.length > 0 && <p className="small no-print">Click an entry to see it at the right; double-click or press Enter to open it; "Close" there brings you back here.</p>}
        </div>
        {selected && (
          <div className="side-col" aria-label={`${text.title} details`}>
            <SidePanel title={selected.number || "Draft"} tag={selected.status_label}>
              <SideRows
                rows={[
                  ["Customer", selected.customer_name],
                  ["Branch", selected.place_name],
                  ["Date", shortDate(selected.entry_date)],
                  ...(kind === "receipt" ? [["Customer's Challan", [selected.challan_no, shortDate(selected.challan_date)].filter(Boolean).join(" · ")] as [string, string]] : []),
                  ["Transporter", selected.transporter_name],
                  ["Reason", selected.reason],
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
              <ChangeLog company={companyId} type="customer_stock" id={selected.id} stamp={JSON.stringify(selected)} />
            </SidePanel>
          </div>
        )}
      </div>
    </section>
  );
}

// One entry ------------------------------------------------------------------------

type Fields = {
  customer: string;
  branch: string;
  area: string;
  entry_date: string;
  challan_no: string;
  challan_date: string;
  reason: string;
  transporter: string;
  vehicle_no: string;
  eway_bill_no: string;
  stores_person: string;
  notes: string;
  material_request: string;
};
/** A delivery line gives its qty; a receipt line its "Put away into bins" rows (open = shown). */
type DraftLine = { key: number; item: string; unit: string; qty: string; puts: PutRow[]; open: boolean };
const emptyLine = (): DraftLine => ({ key: newKey(), item: "", unit: "", qty: "", puts: [emptyPut()], open: true });
const blank = (): Fields => ({
  customer: hashParam("customer") ?? "",
  branch: "",
  area: "",
  entry_date: today(),
  challan_no: "",
  challan_date: "",
  reason: "",
  transporter: "",
  vehicle_no: "",
  eway_bill_no: "",
  stores_person: "",
  notes: "",
  material_request: hashParam("request") ?? "",
});
const fieldsOf = (e: Entry): Fields => ({
  customer: String(e.customer),
  branch: String(e.branch),
  area: e.area ? String(e.area) : "",
  entry_date: e.entry_date,
  challan_no: e.challan_no,
  challan_date: e.challan_date ?? "",
  reason: e.reason,
  transporter: e.transporter ? String(e.transporter) : "",
  vehicle_no: e.vehicle_no,
  eway_bill_no: e.eway_bill_no,
  stores_person: e.stores_person ? String(e.stores_person) : "",
  notes: e.notes,
  material_request: e.material_request ? String(e.material_request) : "",
});
const linesOf = (e: Entry): DraftLine[] =>
  (e.lines ?? []).map((l) => ({
    key: newKey(),
    item: String(l.item),
    unit: String(l.unit),
    qty: l.qty,
    open: false,
    puts: (l.puts ?? []).map((p) => ({
      key: newKey(),
      location: p.location ? String(p.location) : "",
      batch: savedBatch(p.batch, p.batch_number),
      mfg: p.new_batch ? (p.mfg_date ?? "") : "",
      expiry: p.new_batch ? (p.expiry_date ?? "") : "",
      pkgs: p.packages ? String(p.packages) : "",
      pkgType: p.package_type || "bag",
      pkgQty: p.package_qty ?? "",
      rate: "",
    })),
  }));
/** "C-01-01 · TB-2612-03 · 20 × Bag of 50" for each put-away row. */
const putsText = (puts: Put[], area: string) =>
  puts
    .map((p) => [p.location_name || area, p.batch_number, p.packages ? `${p.packages} × ${p.package_type_label} of ${plain(Number(p.package_qty))}` : plain(Number(p.qty))].filter(Boolean).join(" · "))
    .join("; ");
/** "Organic Harvest Foods'", "Ravi's". */
const whose = (name: string) => (name.endsWith("s") ? `${name}'` : `${name}'s`);
const bagWord = (n: number, label: string) => `${n} ${label.toLowerCase()}${n === 1 ? "" : label.toLowerCase().endsWith("x") ? "es" : "s"}`;
/** One part per bin and batch: "Store · OHF-2611-A (250) · 10 bags PK-000001 to PK-000010". */
const binsText = (bins: Bin[]) => {
  const parts: { where: string; qty: number; bags: string[] }[] = [];
  for (const b of bins) {
    const where = [b.location_name, b.batch_number].filter(Boolean).join(" · ");
    let part = parts.find((x) => x.where === where);
    if (!part) parts.push((part = { where, qty: 0, bags: [] }));
    part.qty += Number(b.qty_unit);
    if (b.package_number) part.bags.push(b.package_number);
  }
  return parts
    .map((x) => `${x.where} (${plain(x.qty)})${x.bags.length === 1 ? ` · ${x.bags[0]}` : x.bags.length ? ` · ${x.bags.length} bags ${x.bags[0]} to ${x.bags[x.bags.length - 1]}` : ""}`)
    .join("; ");
};

function EntryView({ companyId, id, session, kind }: { companyId: number; id: number; session: SignedIn; kind: Kind }) {
  const text = TEXT[kind];
  const receipt = kind === "receipt";
  const base = customerStockBase(companyId, kind);
  const crumb = `Entry › Stock › ${text.title}`;
  const [e, setE] = useState<Entry | null>(null);
  const [error, setError] = useState<unknown>("");
  const [fields, setFields] = useState<Fields>(blank);
  // Transporters come from the server as the person types (useTransporterSearch), never all at once.
  const { transporters, onType: findTransporters } = useTransporterSearch(companyId, [fields.transporter]);
  const [lines, setLines] = useState<DraftLine[]>(() => [emptyLine()]);
  const [setup, setSetup] = useState<Setup | null>(null);
  const [problems, setProblems] = useState<Problem[] | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reason, setReason] = useState("");
  const [files, setFiles] = useState(0);
  const [busy, setBusy] = useState(false);
  // Ticked bags in the Packages box: only their labels print.
  const [ticked, setTicked] = useState<number[]>([]);
  const batches = useBatches(receipt ? lines.map((l) => l.item) : []);
  const take = useCallback((x: Entry) => {
    setE(x);
    setFields(fieldsOf(x));
    setLines(linesOf(x));
  }, []);
  useEffect(() => {
    if (id) api<Entry>(`v1/customer-stock/${id}/`).then(take, (err) => setError(err));
  }, [id, take]);
  const draft = !e || e.status === "draft";
  const mayEdit = draft && can(session, "create");
  const setupUrl = `v1/companies/${companyId}/customer-stock/form/?kind=${kind}&customer=${fields.customer}&branch=${fields.branch}&area=${receipt ? "" : fields.area}`;
  const refreshSetup = useCallback(() => api<Setup>(`${setupUrl}&search=1`).then(setSetup, (err) => setError(err)), [setupUrl]);
  // Items come from the server as the person types (ItemSearch.ts), never all at once.
  const { items, onType: findItems } = useItemSearch<FormItem>(mayEdit ? setupUrl : null, lines.map((l) => l.item), undefined, (a) => (a as Setup).items);
  // Stores people come from the server as the person types (usePeopleSearch), never all at once.
  const { people: storesPeople, onType: findPeople } = usePeopleSearch("stores", [fields.stores_person]);
  useEffect(() => {
    if (mayEdit) refreshSetup();
  }, [mayEdit, refreshSetup]);
  const mayAddMasters = session.permissions.includes("masters.edit");
  const newTransporter = mayAddMasters ? creatable("courier_account", `companies/${companyId}/couriers`, refreshSetup) : undefined;
  const newPerson = mayAddMasters ? creatable("sales_person", "sales-people", refreshSetup, "as=stores") : undefined;
  const newItem = mayAddMasters ? itemCreatable(refreshSetup) : undefined;
  const close = () =>
    closeThisTab(() => {
      window.location.hash = base;
    });
  const done = (x: Entry) => {
    take(x);
    setCancelling(false);
    announceSaved(`${recordType(kind)}_saved`, {
      id: x.id,
      name: x.number || "Draft",
    });
    if (!id) window.history.replaceState(window.history.state, "", `${window.location.pathname}${window.location.search}${base}?view=${x.id}`);
  };
  const refusal = (err: unknown) => {
    const data = err instanceof ApiError ? (err.data as { problems?: Problem[] } | undefined) : undefined;
    if (data?.problems?.length) return setProblems(data.problems);
    setError(err);
  };
  const save = async (submit: boolean) => {
    setError("");
    setBusy(true);
    const body = {
      ...fields,
      kind,
      customer: Number(fields.customer) || null,
      branch: Number(fields.branch) || null,
      area: Number(fields.area) || null,
      challan_date: fields.challan_date || null,
      transporter: Number(fields.transporter) || null,
      stores_person: Number(fields.stores_person) || null,
      material_request: receipt ? Number(fields.material_request) || null : null,
      lines: lines
        .filter((l) => l.item)
        .map((l) =>
          receipt
            ? {
                item: Number(l.item),
                unit: Number(l.unit),
                puts: l.puts.map((r) => {
                  const isNew = r.batch.startsWith("n");
                  return {
                    location: Number(r.location) || null,
                    batch_number: batchNumberOf(r, batches[l.item] ?? []),
                    mfg_date: isNew ? r.mfg || null : null,
                    expiry_date: isNew ? r.expiry || null : null,
                    packages: Number(r.pkgs) || null,
                    package_type: r.pkgType,
                    package_qty: r.pkgQty || null,
                  };
                }),
              }
            : { item: Number(l.item), unit: Number(l.unit), qty: l.qty || "0" },
        ),
      submit,
    };
    const current = e?.id ?? 0;
    try {
      done(current ? await api<Entry>(`v1/customer-stock/${current}/`, body, "PATCH") : await api<Entry>(`v1/companies/${companyId}/customer-stock/`, body));
    } catch (err) {
      // A refused Submit still saved the draft: read it again.
      const kept = err instanceof ApiError ? (err.data as { id?: number } | undefined)?.id : undefined;
      if (submit && (kept || current)) api<Entry>(`v1/customer-stock/${kept || current}/`).then(done, () => undefined);
      refusal(err);
    }
    setBusy(false);
  };
  const cancel = async () => {
    if (!e) return;
    setError("");
    setBusy(true);
    try {
      done(await api<Entry>(`v1/customer-stock/${e.id}/cancel/`, { reason }));
    } catch (err) {
      refusal(err);
    }
    setBusy(false);
  };
  const goTo = (position: number | null) => {
    setProblems(null);
    if (position) window.setTimeout(() => document.getElementById(`cs-line-${position}`)?.scrollIntoView({ behavior: "smooth", block: "center" }), 50);
  };
  // Whose goods: the customer is picked first, and only their items are offered
  // (Sidharth 2026-12-08: one entry, one customer's goods).
  const customerName = setup?.customers.find((c) => String(c.id) === fields.customer)?.name ?? e?.customer_name ?? "";
  const pickCustomer = (v: string) => {
    if (v === fields.customer) return;
    const filled = lines.filter((l) => l.item).length;
    if (filled && !window.confirm(`Remove the ${filled === 1 ? "line" : `${filled} lines`} of ${customerName}?`)) return;
    setFields((f) => ({ ...f, customer: v, material_request: "" }));
    if (filled) setLines([emptyLine()]);
  };
  // "Against Request": the lines start as the request's pending items, bins and bags to fill in.
  const requests = setup?.requests ?? [];
  const request = requests.find((r) => String(r.id) === fields.material_request);
  const fillFrom = (r: OpenRequest | undefined) => {
    if (!r || lines.some((l) => l.item)) return;
    setLines(r.lines.map((x) => ({ key: newKey(), item: String(x.item), unit: String(x.unit), qty: "", puts: [emptyPut()], open: true })));
  };
  const pickRequest = (v: string) => {
    setFields((f) => ({ ...f, material_request: v }));
    fillFrom(requests.find((r) => String(r.id) === v));
  };
  // Opened from the request's "Create ▾ › Stock Receipt": fill its lines once the list has come.
  useEffect(() => {
    if (!id && request) fillFrom(request);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, request?.id]);
  if (id && !e)
    return (
      <section className="page">
        <PageHeader title={text.title} crumbs={[{ label: crumb, href: base }]} />
        <ErrorNote error={error} />
      </section>
    );
  const set = (patch: Partial<Fields>) => setFields({ ...fields, ...patch });
  const status = e?.status ?? "draft";
  const branches = setup?.branches ?? [];
  const branch = branches.find((b) => String(b.id) === fields.branch);
  const itemOf = (v: string) => items.find((i) => String(i.id) === v);
  const putProps = {
    needBin: false,
    placeEmpty: "Area above",
    placeOptions: (branch?.places ?? []).map((p) => ({ value: String(p.id), label: p.label })),
    typeOptions: (setup?.package_types ?? []).map((p) => ({ value: p.id, label: p.name })),
  };
  const savedLines = e?.lines ?? [];
  const bags = e?.packages ?? [];
  const title = e?.number ? `${text.title} ${e.number}` : e ? `${text.title} (Draft)` : `New ${text.title}`;
  const printItems = e
    ? [
        {
          label: receipt ? "Receipt Slip" : "Delivery Challan",
          onClick: () => pdf(e.id),
        },
        { label: "Office Copy (with postings)", onClick: () => pdf(e.id, false, true) },
        ...(receipt
          ? [
              {
                label: "Bag Labels (label printer, 100 × 50 mm)",
                onClick: () => openTab(`${base}?view=${e.id}&print=labels${ticked.length ? `&only=${ticked.join(",")}` : ""}`),
                disabled: !bags.length,
                title: bags.length ? undefined : "Bags are numbered on Submit",
              },
              {
                label: "Bag Labels (small label printer, 38 × 25 mm)",
                onClick: () => openTab(`${base}?view=${e.id}&print=small${ticked.length ? `&only=${ticked.join(",")}` : ""}`),
                disabled: !bags.length,
                title: bags.length ? undefined : "Bags are numbered on Submit",
              },
              {
                label: "Bag Labels (A4 sheet, 24 a page)",
                onClick: () => openTab(`${base}?view=${e.id}&print=sheet${ticked.length ? `&only=${ticked.join(",")}` : ""}`),
                disabled: !bags.length,
                title: bags.length ? undefined : "Bags are numbered on Submit",
              },
            ]
          : []),
        { label: "Download PDF", onClick: () => pdf(e.id, true) },
      ]
    : [];
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={e?.submitted_at ? `Submitted as ${e.number} on ${at(e.submitted_at)}` : e ? `Draft made ${at(e.created_at)} · nothing posted yet` : "Nothing is saved until you press Save"}
        crumbs={[{ label: crumb, href: base }]}
        actions={
          <>
            <button type="button" className="link" onClick={close}>
              Close
            </button>
            {e && status !== "cancelled" && !e.delivery_note && can(session, "cancel") && !cancelling && (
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
            {status === "submitted" && receipt && (
              <ActionsMenu
                label="Create"
                main
                items={[
                  {
                    label: "Stock Delivery (send goods back)",
                    onClick: () => e && openTab(`${customerStockBase(companyId, "delivery")}?form=new&customer=${e.customer}`),
                  },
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
            <p className="doc-title">{e ? `${e.customer_name} · ${e.place_name}` : text.title}</p>
            <p className="item-sub">
              {e?.number && <b>{e.number}</b>}
              <span className={pillClass(status)}>{e?.status_label ?? "New"}</span>
            </p>
          </div>
          {e?.status === "cancelled" && <p className="use-note">Cancelled: {e.cancel_reason}</p>}
          {e?.delivery_note && (
            <p className="ok-note">
              <b>Bill and Hold:</b> made with Delivery Note{" "}
              <a href={`#/companies/${companyId}/delivery-notes?view=${e.delivery_note}`}>{e.delivery_note_number}</a>, which billed these goods to{" "}
              {e.customer_name} and kept them here. It goes back only when that note is cancelled.
            </p>
          )}
          {cancelling && e && (
            <div className="use-note no-print">
              <label>
                <b>Why is this {text.one} cancelled?</b>
                <input autoFocus value={reason} onChange={(ev) => setReason(ev.target.value)} placeholder="e.g. Entered twice" />
              </label>
              <p className="small">
                {status === "submitted"
                  ? receipt
                    ? "The goods come out of the customer's stock again; refused if any of them has been used or sent back since."
                    : "The goods go back into the customer's stock, in the bins they were taken from."
                  : "The draft is set aside."}
              </p>
              <div className="buttons">
                <button type="button" className="link" onClick={() => setCancelling(false)}>
                  Keep it
                </button>
                <button type="button" className="link danger" disabled={busy} onClick={cancel}>
                  Cancel {text.title}
                </button>
              </div>
            </div>
          )}
          <ErrorNote error={error} />
          <Fold title={receipt ? "Customer and Challan" : "Customer and Despatch"} open summary={e ? `${e.customer_name} · ${shortDate(e.entry_date)}` : ""}>
            {mayEdit ? (
              <Fields>
                <Field name="Customer" required span={2} hint={'Only customers with "Customer Provided" items are listed'}>
                  <Combobox
                    value={fields.customer}
                    onChange={pickCustomer}
                    required
                    options={(setup?.customers ?? [])
                      .filter((c) => c.is_active || String(c.id) === fields.customer)
                      .map((c) => ({ value: String(c.id), label: c.name, hint: `${c.items} ${c.items === 1 ? "item" : "items"}` }))}
                  />
                </Field>
                <Field name="Date" required>
                  <input type="date" required value={fields.entry_date} onChange={(ev) => set({ entry_date: ev.target.value })} />
                </Field>
                {receipt && (
                  <Field
                    name="Request"
                    span={2}
                    hint="The customer's Material Request these goods answer, if any. It fills the lines with what is pending."
                    note={request && <span className="small">Pending: {request.lines.map((x) => `${x.item_name} ${x.pending} ${x.unit_name}`).join("; ")}</span>}
                  >
                    <Combobox
                      value={fields.material_request}
                      onChange={pickRequest}
                      empty="None"
                      ariaLabel="Against Request"
                      options={[
                        ...(e?.material_request && !requests.some((r) => r.id === e.material_request)
                          ? [{ value: String(e.material_request), label: e.material_request_number ?? "" }]
                          : []),
                        ...requests.map((r) => ({
                          value: String(r.id),
                          label: r.number,
                          hint: `${r.lines.length} ${r.lines.length === 1 ? "item" : "items"} pending${r.sales_order_number ? ` · ${r.sales_order_number}` : ""}`,
                        })),
                      ]}
                    />
                  </Field>
                )}
                {receipt && (
                  <Field name="Challan No" hint="The customer's challan number">
                    <input value={fields.challan_no} maxLength={40} placeholder="e.g. OHF/DC/118" onChange={(ev) => set({ challan_no: ev.target.value })} />
                  </Field>
                )}
                <Field name="Branch" required>
                  <Combobox
                    value={fields.branch}
                    onChange={(v) => set({ branch: v, area: "" })}
                    required
                    options={branches.filter((b) => b.is_active || String(b.id) === fields.branch).map((b) => ({ value: String(b.id), label: b.name }))}
                  />
                </Field>
                <Field name="Area" hint={receipt ? "Where lines go unless they name a place" : "Bins and batches are picked from here (earliest expiry first)"}>
                  <Combobox
                    value={fields.area}
                    onChange={(v) => set({ area: v })}
                    empty={receipt ? "Receiving area or default store" : "Whole branch"}
                    options={(branch?.areas ?? []).filter((a) => a.is_active || String(a.id) === fields.area).map((a) => ({ value: String(a.id), label: a.name }))}
                  />
                </Field>
                {receipt ? (
                  <Field name="Challan Date">
                    <input type="date" value={fields.challan_date} onChange={(ev) => set({ challan_date: ev.target.value })} />
                  </Field>
                ) : (
                  <Field name="Handed By" hint="Who handed the goods over">
                    <Combobox
                      value={fields.stores_person}
                      onChange={(v) => set({ stores_person: v })}
                      create={newPerson}
                      onType={findPeople}
                      options={storesPeople.map((p) => ({ value: String(p.id), label: p.name }))}
                    />
                  </Field>
                )}
                <Field name="Transporter">
                  <Combobox
                    value={fields.transporter}
                    onChange={(v) => set({ transporter: v })}
                    empty="By Customer"
                    create={newTransporter}
                    onType={findTransporters}
                    options={transporters.filter((c) => c.is_active || String(c.id) === fields.transporter).map((c) => ({
                      value: String(c.id),
                      label: c.name,
                    }))}
                  />
                </Field>
                <Field name="Vehicle No">
                  <input value={fields.vehicle_no} maxLength={20} placeholder="e.g. WB11A2290" onChange={(ev) => set({ vehicle_no: ev.target.value })} />
                </Field>
                <Field name="E-way Bill No">
                  <input value={fields.eway_bill_no} maxLength={20} onChange={(ev) => set({ eway_bill_no: ev.target.value })} />
                </Field>
                {receipt && (
                  <Field name={text.person}>
                    <Combobox
                      value={fields.stores_person}
                      onChange={(v) => set({ stores_person: v })}
                      create={newPerson}
                      onType={findPeople}
                      options={storesPeople.map((p) => ({ value: String(p.id), label: p.name }))}
                    />
                  </Field>
                )}
                <Field name="Reason" span={receipt ? 2 : 3}>
                  <input
                    value={fields.reason}
                    maxLength={200}
                    placeholder={receipt ? "e.g. Tea for packing, job work order JW-14" : "e.g. Not needed, sent back"}
                    onChange={(ev) => set({ reason: ev.target.value })}
                  />
                </Field>
              </Fields>
            ) : (
              e && (
                <Facts
                  rows={[
                    ["Customer", e.customer_name],
                    ["Branch", e.place_name],
                    ["Date", shortDate(e.entry_date)],
                    ["Customer's Challan", [e.challan_no, shortDate(e.challan_date)].filter(Boolean).join(" · ")],
                    ["Transporter", e.transporter_name],
                    ["Vehicle No", e.vehicle_no],
                    ["E-way Bill No", e.eway_bill_no],
                    [text.person, e.stores_person_name],
                    ["Reason", e.reason],
                    ["Against Request", e.material_request_number ?? ""],
                  ]}
                />
              )
            )}
          </Fold>
          <Fold title="Items" open summary={`${mayEdit ? lines.filter((l) => l.item).length : savedLines.length} items`}>
            {mayEdit ? (
              <>
                <div className="table-scroll">
                  <table className="grid po-lines">
                    <thead>
                      <tr>
                        <th>#</th>
                        <th style={{ minWidth: 200 }}>Item</th>
                        <th className="num">Qty</th>
                        <th>Unit</th>
                        {receipt ? null : (
                          <>
                            <th className="num">Customer's Stock</th>
                            <th>Taken From (bin · batch)</th>
                          </>
                        )}
                        <th />
                      </tr>
                    </thead>
                    <tbody>
                      {lines.map((l, k) => {
                        const item = itemOf(l.item);
                        const unit = item?.units.find((u) => String(u.unit) === l.unit);
                        const held = item?.held != null && unit ? Number(item.held) / Number(unit.factor || 1) : null;
                        const saved = savedLines.find((s) => s.position === k + 1 && String(s.item) === l.item);
                        const setLine = (patch: Partial<DraftLine>) => setLines((ls) => ls.map((x) => (x.key === l.key ? { ...x, ...patch } : x)));
                        return (
                          <Fragment key={l.key}>
                            <tr id={`cs-line-${k + 1}`}>
                            <td>{k + 1}</td>
                            <td className="po-item">
                              <Combobox
                                value={l.item}
                                ariaLabel={`Item on line ${k + 1}`}
                                placeholder={fields.customer ? "Type to search items…" : "Pick the customer first"}
                                create={newItem}
                                onChange={(v) =>
                                  setLine({
                                    item: v,
                                    unit: String(itemOf(v)?.stock_unit ?? ""),
                                  })
                                }
                                options={items.filter((i) => (fields.customer && String(i.customer) === fields.customer) || String(i.id) === l.item).map((i) => ({
                                  value: String(i.id),
                                  label: i.name,
                                  hint: [i.item_number, i.owner_name].filter(Boolean).join(" · "),
                                }))}
                                onType={findItems}
                              />
                            </td>
                            <td className="num">
                              {receipt ? (
                                <b>{putsQty(l.puts).toLocaleString("en-IN", { minimumFractionDigits: 3, maximumFractionDigits: 3 })}</b>
                              ) : (
                                <input className="num" inputMode="decimal" aria-label={`Qty on line ${k + 1}`} value={l.qty} onChange={(ev) => setLine({ qty: ev.target.value })} />
                              )}
                            </td>
                            <td>
                              <Combobox
                                value={l.unit}
                                ariaLabel={`Unit on line ${k + 1}`}
                                onChange={(v) => setLine({ unit: v })}
                                options={(item?.units ?? []).map((u) => ({
                                  value: String(u.unit),
                                  label: u.name,
                                }))}
                              />
                            </td>
                            {receipt ? null : (
                              <>
                                <td className="num">{held == null ? "" : held < Number(l.qty || 0) ? <b className="error">{plain(held)}</b> : plain(held)}</td>
                                <td className="small">
                                  {saved?.bins ? binsText(saved.bins) || <span className="error">Nothing of theirs here</span> : "Picked on Save"}
                                  {saved?.short_picked && (saved.bins?.length ?? 0) > 0 && <span className="error"> · only {saved.picked} free</span>}
                                </td>
                              </>
                            )}
                            <td>
                              <button type="button" className="link danger" aria-label="Remove line" onClick={() => setLines((ls) => ls.filter((x) => x.key !== l.key))}>
                                ✕
                              </button>
                            </td>
                            </tr>
                            {receipt && l.item && (
                              <tr className="grn-put-row">
                                <td />
                                <td colSpan={4}>
                                  {l.open ? (
                                    <PutAwayEditor
                                      {...putProps}
                                      rows={l.puts}
                                      unit={unit?.name ?? ""}
                                      batchTracked={!!item?.batch_tracked}
                                      batches={batches[l.item] ?? []}
                                      onChange={(key, patch) => setLine({ puts: l.puts.map((r) => (r.key === key ? { ...r, ...patch } : r)) })}
                                      onAdd={() => setLine({ puts: [...l.puts, emptyPut(l.puts[l.puts.length - 1])] })}
                                      onRemove={(key) => setLine({ puts: l.puts.filter((r) => r.key !== key) })}
                                      onDone={() => setLine({ open: false })}
                                    />
                                  ) : (
                                    <PutAwayFolded {...putProps} rows={l.puts} unit={unit?.name ?? ""} batchTracked={!!item?.batch_tracked} batches={batches[l.item] ?? []} onEdit={() => setLine({ open: true })} />
                                  )}
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
                <div className="buttons">
                  <button type="button" className="link" onClick={() => setLines((ls) => [...ls, emptyLine()])}>
                    + Add item
                  </button>
                </div>
                <p className="small">
                  {customerName ? `Only ${whose(customerName)} "Customer Provided" items are listed.` : "Pick the customer first; then only their \"Customer Provided\" items are listed."}{" "}
                  {receipt
                    ? 'Put each item away into bins as on the Goods Receipt: Packages, Package Type and Qty per Package are a must; bags of another weight are another row. Each bag gets its own number (PK-…) on Submit; print their labels from "Print ▾".'
                    : "Bins and batches are picked from this customer's own stock each time the draft is saved, and again on Submit."}
                </p>
              </>
            ) : (
              <div className="table-scroll">
                <table className="grid po-lines">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Item</th>
                      <th className="num">Qty</th>
                      <th>Unit</th>
                      <th>{receipt ? "Put In (bin · batch · packages)" : "Taken From (bin · batch)"}</th>
                      {receipt && <th className="num">Bags</th>}
                    </tr>
                  </thead>
                  <tbody>
                    {savedLines.map((l) => (
                      <tr key={l.id} id={`cs-line-${l.position}`}>
                        <td>{l.position}</td>
                        <td>
                          <ItemLink id={l.item} name={l.item_name} />
                          <div className="small">{l.item_number && `${l.item_number} · `}HSN {l.hsn}</div>
                          {l.held_as && <div className="small">{l.held_as}</div>}
                        </td>
                        <td className="num">{l.qty}</td>
                        <td>{l.unit_name}</td>
                        <td className="small">
                          {receipt ? (l.puts?.length ? putsText(l.puts, e?.place_name ?? "") : [l.location_name || "Area above", l.batch_number || "–"].join(" · ")) : binsText(l.bins ?? [])}
                        </td>
                        {receipt && <td className="num">{l.puts?.length ? l.puts.reduce((n, p) => n + (p.packages ?? 0), 0) || "" : l.bags ? bagWord(l.bags, l.package_type_label) : ""}</td>}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Fold>
          <p className="small">
            No Ledger Posting: a customer's goods are quantity only and never in our books.{" "}
            {receipt ? `On Submit they are held as ${e ? whose(e.customer_name) : "the customer's"} stock at ${e?.branch_name ?? "the branch"}.` : "On Submit they leave that customer's stock."}
          </p>
          {receipt && bags.length > 0 && <PackagesBox rows={bags} ticked={ticked} onTick={setTicked} />}
          {e && <StockEntries companyId={companyId} kind={recordType(kind)} id={e.id} stamp={e.status} />}
        </div>
        <DocSide type={recordType(kind)} id={e?.id ?? null} onChange={() => setFiles((n) => n + 1)}>
          {e && (
            <>
              <SidePanel title="Details">
                <SideRows
                  rows={[
                    ["Made By", e.created_by_name],
                    ["Submitted By", e.submitted_by_name],
                    ...(receipt && bags.length ? [["Bags", `${bags.length} (${bags[0].number} to ${bags[bags.length - 1].number})`] as [string, string]] : []),
                  ]}
                />
              </SidePanel>
              <SidePanel title="Activity">
                <ChangeLog company={companyId} type="customer_stock" id={e.id} stamp={JSON.stringify(e) + files} />
              </SidePanel>
            </>
          )}
        </DocSide>
      </div>
      {problems && <ProblemsPopup problems={problems} what={text.one} onGo={goTo} onClose={() => setProblems(null)} />}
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
function ProblemsPopup(props: { problems: Problem[]; what: string; onGo: (line: number | null) => void; onClose: () => void }) {
  return (
    <div className="popup-back" role="presentation">
      <div className="popup grn-check" role="dialog" aria-modal="true" aria-label={`This ${props.what} cannot be submitted yet`}>
        <h3>
          This {props.what} cannot be submitted yet ({props.problems.length})
        </h3>
        <table className="grid">
          <tbody>
            {props.problems.map((p) => (
              <tr key={p.text}>
                <td className="bad-note">✕</td>
                <td>{p.text}</td>
                <td>
                  {p.line && (
                    <button type="button" className="link" onClick={() => props.onGo(p.line)}>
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
