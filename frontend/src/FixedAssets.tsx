import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { announceCreated, announceSaved, closeOrStay, useCreated, useNewName, type Creatable } from "./Create";
import { api, type SignedIn } from "./api";
import { Attachments } from "./Attachments";
import { ShareWith } from "./ShareWith";
import { ChangeLog } from "./Audit";
import { Field, Fields, FieldTicks, PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { money } from "./Companies";
import { useOpenParam, ErrorNote } from "./ErrorNote";
import { exportSearch, useExchange } from "./Exchange";
import { ActionCells, ActionHeads } from "./RowActions";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { ColumnSearch } from "./ColumnSearch";
import { useOnReturn, useReturns } from "./Refresh";
import { useItemSearch } from "./ItemSearch";
import { useColumns } from "./Columns";
import { InUseNote, isLocked, Locked, type LockInfo } from "./Lock";
import { Pager, ShowInactive, useShowInactive, type Paged } from "./Pager";
import { useKept } from "./Keep";

/** Masters › Accounts › Fixed Assets (Sidharth, 2026-12-07, preview
 * mockups/fixed-assets/1-fixed-asset-register-preview): the basic register, one line per
 * machine, vehicle or other asset of the company. Kept apart from items; its bills will post
 * straight to its Asset Group ledger (no Capital Work-in-Progress). Only an Owner adds or
 * changes an asset. Depreciation comes later. Served by backend/fixed_assets/api.py. */
export type FixedAsset = {
  id: number;
  company: number;
  number: string;
  name: string;
  group: number;
  group_name: string;
  branch: number;
  branch_name: string;
  place: string;
  make_model: string;
  serial_no: string;
  supplier: number | null;
  supplier_name: string;
  custodian: string;
  bought_on: string | null;
  opening_cost: string | null;
  put_to_use_on: string | null;
  status: string;
  status_label: string;
  notes: string;
  /** GST on buying it cannot be claimed back: added to its cost (Sidharth, 2026-12-24). */
  gst_not_eligible?: boolean;
  is_active: boolean;
  lock: LockInfo | null;
  /** Opening cost plus what submitted bills booked to the asset. */
  cost: string;
  bills_cost: string;
  /** Only when one asset is fetched: the bills that built up its cost. */
  cost_lines?: CostLine[];
  /** Open purchase orders still to bill it (fixed-assets preview 3): shown, never cost. */
  on_order?: OnOrder[];
};

type OnOrder = { order: number; number: string; date: string; supplier: string; what: string; currency: string; ordered: string };

/** A bill, or a bill of entry (customs duty on an imported asset). */
type CostLine = { kind?: string; invoice: number; number: string; date: string; supplier: string; bill_no: string; what: string; added: string };

type Pick = { id: number; name: string; is_active: boolean };
type Setup = { groups: Pick[]; branches: Pick[]; can_edit: boolean; asset_group: number | null; supplier_group: number | null };

const STATUSES = [
  { value: "being_installed", label: "Being Installed" },
  { value: "in_use", label: "In Use" },
  { value: "sold", label: "Sold" },
  { value: "scrapped", label: "Scrapped" },
];

const pageHash = (company: number, query = "") => `#/companies/${company}/fixed-assets${query}`;
const day = (d: string | null) => (d ? d.split("-").reverse().join("-") : "");

function useSetup(companyId: number) {
  const [setup, setSetup] = useState<Setup | null>(null);
  const load = useCallback(() => api<Setup>(`v1/companies/${companyId}/fixed-assets/setup/`).then(setSetup), [companyId]);
  useEffect(() => {
    load();
  }, [load]);
  useOnReturn(load);
  return { setup, load };
}

export function FixedAssetsPage({ companyId, session }: { companyId: number; session: SignedIn }) {
  const form = hashParam("form");
  const { setup, load } = useSetup(companyId);
  if (form) return <AssetFormTab companyId={companyId} form={form} setup={setup} reloadSetup={load} />;
  return <AssetList companyId={companyId} session={session} canEdit={!!setup?.can_edit} />;
}

function AssetList(props: { companyId: number; session: SignedIn; canEdit: boolean }) {
  const { companyId, canEdit } = props;
  const [data, setData] = useState<Paged<FixedAsset> | null>(null);
  const [page, setPage] = useKept("FixedAssets.page", 1);
  const [searches, setSearches] = useKept<Record<string, string>>("FixedAssets.searches", {});
  const [typed, setTyped] = useKept<Record<string, string>>("FixedAssets.typed", {});
  const [inactive, setInactive] = useShowInactive();
  const [selected, setSelected] = useState<FixedAsset | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (JSON.stringify(typed) === JSON.stringify(searches)) return;
    const wait = setTimeout(() => {
      setSearches(typed);
      setPage(1);
      setSelected(null);
    }, 300);
    return () => clearTimeout(wait);
  }, [typed, searches]);
  const turnPage = (p: number) => {
    setPage(p);
    setSelected(null);
  };
  const columns = useColumns<FixedAsset>("fixed-assets", [
    { key: "number", label: "Asset No", fixed: true, search: "number", cell: (a) => a.number },
    {
      key: "name",
      label: "Asset Name",
      fixed: true,
      search: "name",
      cell: (a) => (
        <>
          {a.name}
          {!a.is_active && <span className="pill">Disabled</span>}
        </>
      ),
    },
    { key: "group", label: "Asset Group", standard: true, search: "group", cell: (a) => a.group_name },
    { key: "place", label: "Branch · Place", standard: true, search: "place", cell: (a) => [a.branch_name, a.place].filter(Boolean).join(" · ") },
    { key: "put_to_use_on", label: "Put To Use", standard: true, search: "put_to_use_on", cell: (a) => day(a.put_to_use_on) || <span className="small">not yet</span> },
    { key: "status", label: "Status", standard: true, search: "status", cell: (a) => a.status_label },
    { key: "cost", label: "Cost ₹", standard: true, num: true, cell: (a) => money(a.cost) },
    { key: "supplier", label: "Supplier", search: "supplier", cell: (a) => a.supplier_name },
    { key: "bought_on", label: "Bought On", search: "bought_on", cell: (a) => day(a.bought_on) },
    { key: "opening_cost", label: "Opening Cost ₹", num: true, search: "opening_cost", cell: (a) => (a.opening_cost ? money(a.opening_cost) : "") },
    { key: "custodian", label: "Custodian", search: "custodian", cell: (a) => a.custodian },
  ]);
  const sortKey = columns.sort;
  const reload = useCallback(() => {
    const q = new URLSearchParams({ page: String(page) });
    Object.entries(searches).forEach(([k, v]) => {
      if (v.trim()) q.set(k, v.trim());
    });
    if (inactive) q.set("inactive", "1");
    if (sortKey) q.set("sort", sortKey);
    return api<Paged<FixedAsset>>(`v1/companies/${companyId}/fixed-assets/?${q}`)
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((err: Error) => setError(err.message));
  }, [companyId, page, searches, inactive, sortKey]);
  useEffect(() => {
    reload();
  }, [reload]);
  useOnReturn(reload);
  const shown = columns.shown;
  const onSearch = useCallback(
    (values: string[]) => {
      const next: Record<string, string> = {};
      shown.forEach((c, i) => {
        if (c.search && values[i]?.trim()) next[c.search] = values[i];
      });
      setTyped((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
    },
    [shown],
  );
  const assets = useMemo(() => data?.results ?? [], [data]);
  const show = useCallback((id: number) => {
    api<FixedAsset>(`v1/fixed-assets/${id}/`).then(setSelected, () => undefined);
  }, []);
  useCreated("fixed_asset_saved", (c) => {
    reload();
    show(c.id);
  });
  const startName = useNewName();
  useEffect(() => {
    // Opened by "Create …" in a dropdown: go straight to the Add page.
    if (startName && canEdit) window.location.hash = pageHash(companyId, `?form=new&new=${encodeURIComponent(startName)}`);
  }, [startName, canEdit, companyId]);
  const io = useExchange({
    master: "fixed-assets",
    noun: "fixed assets",
    session: props.session,
    company: companyId,
    onImported: () => void reload(),
    printScreen: { title: "Fixed Assets" },
    extra: [columns.item],
    filter: {
      search: exportSearch(searches, { inactive }),
      count: data?.count ?? 0,
      active: Object.values(searches).some((v) => v.trim()),
    },
  });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (openId) {
      show(openId);
      opened();
    }
  }, [openId, opened, show]);
  const current = selected ?? assets[0] ?? null;
  const edit = (what: number | string) => openTab(pageHash(companyId, `?form=${what}`));
  const filtered = Object.values(searches).some((v) => v.trim());
  const count = data?.count ?? 0;
  return (
    <section className="page">
      <PageHeader
        title="Fixed Assets"
        sub={`${data === null ? "Loading…" : `${count.toLocaleString("en-IN")}${inactive ? "" : " active"} ${count === 1 ? "asset" : "assets"}${filtered ? " match" : ""} · `}one line per machine, vehicle or other asset of the company.`}
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => edit("new")}>Add asset</button>}
          </>
        }
      />
      <ErrorNote error={error} />
      {io.panel}
      {columns.panel}
      <div className="side-layout">
        <div className="side-main">
          <table className="pick">
            <thead>
              <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
              <tr>
                {shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                    {columns.heading(c)}
                  </th>
                ))}
                <ActionHeads />
              </tr>
            </thead>
            <tbody>
              {assets.map((a) => (
                <tr
                  key={a.id}
                  className={`${a.is_active ? "" : "off"}${current?.id === a.id ? " selected" : ""}`}
                  onClick={() => setSelected(a)}
                  onDoubleClick={() => edit(a.id)}
                >
                  {shown.map((c) => (
                    <td key={c.key} className={c.num ? "num" : undefined}>
                      {c.cell(a)}
                    </td>
                  ))}
                  <ActionCells canEdit={canEdit} onOpen={() => edit(a.id)} onDuplicate={() => edit(`copy-${a.id}`)} />
                </tr>
              ))}
              {data !== null && assets.length === 0 && (
                <tr>
                  <td colSpan={shown.length + 2} className="small">
                    {filtered ? "No asset matches." : canEdit ? 'No assets yet. Click "Add asset".' : "No assets yet."}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <Pager data={data} noun="assets" onPage={turnPage}>
            <ShowInactive
              noun="Assets"
              on={inactive}
              onChange={(v) => {
                setInactive(v);
                turnPage(1);
              }}
            />
          </Pager>
        </div>
        <div className="side-col">
          <SidePanel title="Asset Details">
            {current ? (
              <SideRows
                rows={[
                  ["Asset No", current.number],
                  ["Asset Name", current.name],
                  ["Asset Group", current.group_name],
                  ["Branch · Place", [current.branch_name, current.place].filter(Boolean).join(" · ")],
                  ["Make · Model", current.make_model],
                  ["Serial No", current.serial_no],
                  ["Supplier", current.supplier_name],
                  ["Custodian", current.custodian],
                  ["Bought On", day(current.bought_on)],
                  ["Opening Cost ₹", current.opening_cost ? money(current.opening_cost) : ""],
                  ["Cost ₹", money(current.cost)],
                  ["Put To Use On", day(current.put_to_use_on)],
                  ["Status", current.status_label],
                  ["Not Eligible for GST Input", current.gst_not_eligible ? "Yes: its GST on bills is added to its cost" : "No"],
                  ["Disabled", current.is_active ? "No" : "Yes"],
                  ["Notes", current.notes],
                ]}
              />
            ) : (
              <p className="small">Click a row to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="fixed_asset" id={current?.id} stamp={JSON.stringify(current ?? assets.length)} />
          </SidePanel>
        </div>
      </div>
    </section>
  );
}

/** The form of one asset, alone on its page: Save and Cancel go back to the list. */
function AssetFormTab(props: { companyId: number; form: string; setup: Setup | null; reloadSetup: () => unknown }) {
  const copy = props.form.startsWith("copy-");
  const key = Number(props.form.replace("copy-", ""));
  const [loaded, setLoaded] = useState(props.form === "new");
  const [target, setTarget] = useState<FixedAsset | null>(null);
  useEffect(() => {
    if (props.form === "new") return;
    api<FixedAsset>(`v1/fixed-assets/${key}/`)
      .then(setTarget, () => setTarget(null))
      .finally(() => setLoaded(true));
  }, [props.form, key]);
  const startName = useNewName();
  const finish = (saved?: { id: number; name: string }) => {
    if (saved) announceSaved("fixed_asset_saved", saved);
    closeOrStay(saved, () => {
      window.location.hash = pageHash(props.companyId);
    });
  };
  const editing = props.form !== "new" && !copy;
  const readOnly = !props.setup?.can_edit;
  const title = props.form === "new" ? "Add asset" : copy ? "Duplicate asset" : readOnly ? "View asset" : "Edit asset";
  if (!loaded || props.setup === null) return <section className="page"><PageHeader title={title} /></section>;
  if (props.form !== "new" && target === null)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">That asset was not found.</p>
      </section>
    );
  if (readOnly && !editing)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">Only an Owner can add a fixed asset.</p>
      </section>
    );
  return (
    <AssetForm
      title={title}
      companyId={props.companyId}
      setup={props.setup}
      reloadSetup={props.reloadSetup}
      asset={editing ? target : null}
      copyOf={copy ? target : null}
      startName={props.form === "new" ? (startName ?? undefined) : undefined}
      readOnly={readOnly}
      onDone={finish}
      onCancel={() => finish()}
    />
  );
}

function AssetForm(props: {
  title: string;
  companyId: number;
  setup: Setup;
  reloadSetup: () => unknown;
  asset: FixedAsset | null;
  copyOf: FixedAsset | null;
  startName?: string;
  readOnly: boolean;
  onDone: (saved?: { id: number; name: string }) => void;
  onCancel: () => void;
}) {
  const a = props.asset;
  const from = a ?? props.copyOf;
  const { setup, companyId } = props;
  const [name, setName] = useState(props.startName ?? (props.copyOf ? `${props.copyOf.name} (copy)` : (a?.name ?? "")));
  const [group, setGroup] = useState(from ? String(from.group) : "");
  const [branch, setBranch] = useState(from ? String(from.branch) : "");
  const [place, setPlace] = useState(from?.place ?? "");
  const [makeModel, setMakeModel] = useState(from?.make_model ?? "");
  const [serial, setSerial] = useState(a?.serial_no ?? "");
  const [supplier, setSupplier] = useState(from?.supplier ? String(from.supplier) : "");
  const [custodian, setCustodian] = useState(from?.custodian ?? "");
  const [boughtOn, setBoughtOn] = useState(a?.bought_on ?? "");
  const [openingCost, setOpeningCost] = useState(a?.opening_cost ?? "");
  const [putToUse, setPutToUse] = useState(a?.put_to_use_on ?? "");
  const [status, setStatus] = useState(a?.status ?? "being_installed");
  const [notes, setNotes] = useState(from?.notes ?? "");
  const [gstNotEligible, setGstNotEligible] = useState(!!from?.gst_not_eligible);
  const [disabled, setDisabled] = useState(a ? !a.is_active : false);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState(0);
  const visits = useReturns();
  const { items: suppliers, onType: findSuppliers } = useItemSearch<Pick>(`v1/companies/${companyId}/fixed-assets/suppliers/`, [supplier], visits);
  const ledgerCreate = (groupId: number | null): Creatable | undefined =>
    groupId
      ? {
          kind: "ledger",
          href: (n) => `${window.location.pathname}${window.location.search}#/companies/${companyId}/ledgers?form=new-in-${groupId}&new=${encodeURIComponent(n)}`,
          reload: props.reloadSetup,
        }
      : undefined;
  const lock = a?.lock ?? undefined;

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    const body = {
      name,
      group: group ? Number(group) : null,
      branch: branch ? Number(branch) : null,
      place,
      make_model: makeModel,
      serial_no: serial,
      supplier: supplier ? Number(supplier) : null,
      custodian,
      bought_on: boughtOn || null,
      opening_cost: openingCost === "" ? null : openingCost,
      put_to_use_on: putToUse || null,
      status,
      gst_not_eligible: gstNotEligible,
      notes,
    };
    try {
      if (a) {
        await api(`v1/fixed-assets/${a.id}/`, { ...body, is_active: !disabled }, "PATCH");
        props.onDone({ id: a.id, name });
      } else {
        const made = await api<FixedAsset>(`v1/companies/${companyId}/fixed-assets/`, body);
        announceCreated("fixed_asset", { id: made.id, name: `${made.number} ${made.name}` });
        props.onDone({ id: made.id, name: made.name });
      }
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  const opts = (rows: Pick[], keep: string) => rows.filter((r) => r.is_active || String(r.id) === keep).map((r) => ({ value: String(r.id), label: r.name }));
  return (
    <FormPage
      title={props.title}
      sub={a ? `${a.number} · ${a.name}` : undefined}
      formId="fixed-asset-form"
      onSubmit={save}
      onCancel={props.onCancel}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      disabled={a ? { value: disabled, set: setDisabled } : undefined}
      tips={<p className="small">Bills for the asset will post straight to its Asset Group ledger, also while it is being installed.</p>}
      activity={a ? <ChangeLog company={companyId} type="fixed_asset" id={a.id} stamp={JSON.stringify(a) + files} /> : undefined}
    >
      <InUseNote lock={lock} />
      <Section title="General" required>
        <Fields>
          <Field name="Asset Name" required span={2}>
            <input required autoFocus value={name} placeholder="e.g. Tea Bag Machine PT 221B #1" onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field name="Asset No" place="right" short>
            <input value={a?.number ?? ""} placeholder="Given on Save" readOnly />
          </Field>
          <Field name="Group" required hint="A ledger under Fixed Assets, such as Plant & Machinery.">
            <Locked on={isLocked(lock, "group")}>
              <Combobox value={group} onChange={setGroup} options={opts(setup.groups, group)} placeholder="Type to search…" create={props.readOnly ? undefined : ledgerCreate(setup.asset_group)} />
            </Locked>
          </Field>
          <Field name="Branch" required>
            <Combobox value={branch} onChange={setBranch} options={opts(setup.branches, branch)} placeholder="Type to search…" />
          </Field>
          <Field name="Place">
            <input value={place} placeholder="e.g. Line 3" onChange={(e) => setPlace(e.target.value)} />
          </Field>
          <Field name="Make · Model">
            <input value={makeModel} onChange={(e) => setMakeModel(e.target.value)} />
          </Field>
          <Field name="Serial No">
            <input value={serial} onChange={(e) => setSerial(e.target.value)} />
          </Field>
          <Field name="Custodian">
            <input value={custodian} placeholder="who looks after it" onChange={(e) => setCustodian(e.target.value)} />
          </Field>
          <Field name="Supplier" span={2}>
            <Combobox
              value={supplier}
              onChange={setSupplier}
              onType={findSuppliers}
              empty="None"
              options={opts(suppliers, supplier)}
              placeholder="Type to search suppliers…"
              create={props.readOnly ? undefined : ledgerCreate(setup.supplier_group)}
            />
          </Field>
        </Fields>
      </Section>
      <Section title="Dates And Status">
        <Fields>
          <Field name="Bought On" short>
            <input type="date" value={boughtOn} onChange={(e) => setBoughtOn(e.target.value)} />
          </Field>
          <Field name="Put To Use On" short>
            <input type="date" value={putToUse} onChange={(e) => setPutToUse(e.target.value)} />
          </Field>
          <Field name="Status" required>
            <Combobox value={status} onChange={setStatus} options={STATUSES} />
          </Field>
          <Field name="Opening Cost ₹" short hint="Only for an asset bought before the books began in MyERP.">
            <input className="num" inputMode="decimal" value={openingCost} onChange={(e) => setOpeningCost(e.target.value)} />
          </Field>
          <Field name="Notes" span={2}>
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          <FieldTicks
            name="GST Input"
            span={3}
            hint={'Tick for an asset whose GST cannot be claimed back (blocked credit, CGST section 17(5)): a motor car, works for a building. Its GST on bills and the IGST on its bill of entry are added to its cost instead of Input GST, and left out of "ITC to Claim in 3B". Fixed once a bill is booked to the asset.'}
          >
            <Locked on={isLocked(lock, "gst_not_eligible")}>
              <label className="check">
                <input type="checkbox" checked={gstNotEligible} onChange={(e) => setGstNotEligible(e.target.checked)} />
                Not Eligible for GST Input
              </label>
            </Locked>
          </FieldTicks>
        </Fields>
      </Section>
      {a && <CostBuiltUp asset={a} companyId={companyId} />}
      {a ? (
        <>
          <Attachments type="fixed_asset" id={a.id} onChange={() => setFiles((n) => n + 1)} />
          <ShareWith type="fixed_asset" id={a.id} onChange={() => setFiles((n) => n + 1)} />
        </>
      ) : (
        <Section title="Attachments">
          <p className="small">Save the asset first, then add its installation certificate, invoice copy or photos here.</p>
        </Section>
      )}
    </FormPage>
  );
}

/** The bills that built up the asset's cost (Sidharth, 2026-12-07, mockups/fixed-assets/2). */
function CostBuiltUp({ asset, companyId }: { asset: FixedAsset; companyId: number }) {
  const lines = asset.cost_lines ?? [];
  const bill = (l: CostLine) => `#/companies/${companyId}/${l.kind === "bill_of_entry" ? "bills-of-entry" : "purchase-invoices"}?view=${l.invoice}`;
  return (
    <Section title="Cost Built Up">
      <table className="pick">
        <thead>
          <tr>
            <th>Bill</th>
            <th>Date</th>
            <th>Supplier</th>
            <th>What</th>
            <th className="num">Added To Cost ₹</th>
          </tr>
        </thead>
        <tbody>
          {asset.opening_cost && (
            <tr>
              <td colSpan={4}>Opening cost (bought before the books began in MyERP)</td>
              <td className="num">{money(asset.opening_cost)}</td>
            </tr>
          )}
          {lines.map((l, i) => (
            <tr key={i}>
              <td>
                <a
                  href={bill(l)}
                  onClick={(e) => {
                    e.preventDefault();
                    openTab(bill(l));
                  }}
                >
                  {l.number}
                </a>
                {l.bill_no && <span className="small"> · {l.bill_no}</span>}
              </td>
              <td>{day(l.date)}</td>
              <td>{l.supplier}</td>
              <td>{l.what}</td>
              <td className="num">{money(l.added)}</td>
            </tr>
          ))}
          {(asset.on_order ?? []).map((o) => {
            const href = `#/companies/${companyId}/purchase-orders?view=${o.order}`;
            return (
              <tr key={`o${o.order}`}>
                <td>
                  <a
                    href={href}
                    onClick={(e) => {
                      e.preventDefault();
                      openTab(href);
                    }}
                  >
                    {o.number}
                  </a>{" "}
                  <span className="tag">On Order</span>
                </td>
                <td>{day(o.date)}</td>
                <td>{o.supplier}</td>
                <td>{o.what}</td>
                <td className="num small">
                  {o.currency !== "INR" ? `${o.currency} ` : ""}
                  {money(o.ordered)} ordered
                </td>
              </tr>
            );
          })}
          {lines.length === 0 && !asset.opening_cost && (
            <tr>
              <td colSpan={5} className="small">
                No bills yet. A purchase order or bill line that picks this asset (the machine, its freight, erection and other costs) adds to its cost here, and so does the customs duty on its bill of entry when it is imported.
              </td>
            </tr>
          )}
          <tr className="total">
            <td colSpan={4}>Cost of {asset.number}</td>
            <td className="num">{money(asset.cost)}</td>
          </tr>
        </tbody>
      </table>
    </Section>
  );
}
