import { ExportInvoicesBox, ExportOrdersBox, type ExportInvoiceRow, type ExportOrderRow } from "./ExportLicences";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { Attachments } from "./Attachments";
import { ShareWith } from "./ShareWith";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { money } from "./Companies";
import { canAddMasters, closeOrStay, creatable, itemCreatable } from "./Create";
import { ErrorNote, useOpenParam } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { Cells, useColumns, type Column } from "./Columns";
import { useItemSearch } from "./ItemSearch";
import { useKept } from "./Keep";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { useOnReturn } from "./Refresh";
import { unitLabel, useUnits } from "./Units";

/** Masters › ImExp › Advance Licences (Sidharth, 2026-12-07, previews
 * mockups/advance-licence/1 and 3): each licence with the imports it allows duty free,
 * the export obligation it carries and their dates. Only an Owner adds or changes one.
 * Bills of entry use up its imports; export invoices (when Sales has them) meet its
 * export obligation. */

type LineItem = { id: number; name: string; item_number: string };
type Line = {
  id?: number;
  serial: number | string;
  description: string;
  hsn: string;
  qty: string;
  unit: number | string;
  unit_name?: string;
  value_fc: string;
  value_inr: string;
  items: LineItem[];
  used_qty?: string;
  used_fc?: string;
  left_qty?: string;
  left_fc?: string;
  duty_saved?: string;
  done_qty?: string;
  done_fc?: string;
  // Import lines only (preview 8): the licence's duty saved and the norm.
  duty_saved_inr?: string | null;
  duty_saved_pct?: string | null;
  export_serial?: number | string | null;
  net_per_unit?: string | null;
  wastage_pct?: string | null;
  norm?: { with_wastage: string; for_export: string; difference: string; matches: boolean } | null;
};
type Extension = {
  date: string;
  what: string;
  what_label?: string;
  letter_no: string;
  new_date: string;
  notes: string;
};
type Licence = {
  id: number;
  number: string;
  licence_date: string;
  issued_by: string;
  file_no: string;
  port_code: string;
  norms: string;
  norm_type: string;
  norm_type_label: string;
  amendment_no: string;
  export_rate: string | null;
  import_rate: string | null;
  value_addition: string | null;
  actual_user: boolean;
  currency: string;
  import_till: string;
  export_till: string;
  bond: string;
  duty_saved_limit: string | null;
  status: string;
  closing_applied_on: string | null;
  closing_file_no: string;
  closed_on: string | null;
  closing_letter_no: string;
  notes: string;
  imports: Line[];
  exports: Line[];
  extensions: Extension[];
  /** Submitted export sales orders with lines under the licence (2026-12-09). */
  export_orders?: ExportOrderRow[];
  /** Submitted export invoices with a shipping bill (2026-12-09). */
  export_invoices?: ExportInvoiceRow[];
  /** Bills of entry that took goods off the licence (preview 9). */
  bills?: {
    entry: number;
    number: string;
    boe_no: string;
    boe_date: string | null;
    port_code: string;
    boe_type_label: string;
    serial: number;
    item_name: string;
    qty: string;
    unit_name: string;
    value_fc: string;
    value_inr: string;
    duty_saved: string;
  }[];
  allowed_fc: string;
  used_fc: string;
  left_fc: string;
  used_share: string;
  due_fc: string;
  done_fc: string;
  still_due_fc: string;
  done_share: string;
  duty_saved: string;
  at_risk: string;
  import_valid_till: string;
  export_valid_till: string;
  import_days_left: number;
  export_days_left: number;
  stage: string;
  stage_label: string;
};
type Listing = {
  rows: Licence[];
  totals: {
    open: number;
    closing: number;
    left_fc: string;
    still_due_fc: string;
    at_risk: string;
    currencies: string[];
  };
};

const STATUSES = [
  { value: "open", label: "Open" },
  { value: "closing_applied", label: "Closing Applied" },
  { value: "closed", label: "Closed" },
  { value: "lapsed", label: "Lapsed" },
];
const VIEWS = [
  { value: "open", label: "Open" },
  { value: "imports_done", label: "Imports Done" },
  { value: "export_done", label: "Export Done" },
  { value: "closing_applied", label: "Closing Applied" },
  { value: "closed", label: "Closed" },
  { value: "lapsed", label: "Lapsed" },
  { value: "all", label: "All" },
];
const NORM_TYPES = [
  { value: "self", label: "No Norms / Self Declaration" },
  { value: "sion", label: "SION" },
  { value: "adhoc", label: "Ad-hoc Norms" },
];
const WHAT = [
  { value: "import", label: "Import Valid Till" },
  { value: "export", label: "Export Obligation Till" },
];
const dmy = (iso: string | null | undefined) => (iso ? iso.split("-").reverse().join("-") : "");
const pct = (share: string | undefined) => `${Math.round(Number(share ?? 0) * 100)}%`;
const qty = (v: string | undefined) => (v === undefined ? "" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 }));
const days = (n: number) => (n < 0 ? `ended ${-n} day${n === -1 ? "" : "s"} ago` : `${n} day${n === 1 ? "" : "s"} left`);
const pageHash = (company: number, query = "") => `#/companies/${company}/advance-licences${query}`;
/** The day before the same date `months` later: 15-07-2026 + 12 months is 14-07-2027. */
function monthsOn(iso: string, months: number): string {
  if (!iso) return "";
  const [y, m, d] = iso.split("-").map(Number);
  const end = new Date(Date.UTC(y, m - 1 + months, d - 1));
  return end.toISOString().slice(0, 10);
}

/** `?form=new` or `?form=<id>`: this tab shows, adds or changes one licence. */
export function AdvanceLicencesPage({ companyId, session, companyName }: { companyId: number; session: SignedIn; companyName: string }) {
  const form = hashParam("form");
  if (form) return <LicenceTab companyId={companyId} form={form} owner={session.user.is_owner} />;
  return <LicenceList companyId={companyId} owner={session.user.is_owner} companyName={companyName} />;
}

/** The licence list's columns. */
const LICENCE_COLUMNS: Column<Licence>[] = [
  { key: "number", label: "Licence No", fixed: true, cell: (r) => r.number },
  { key: "licence_date", label: "Licence Date", standard: true, cell: (r) => dmy(r.licence_date) },
  { key: "port", label: "Port", standard: true, cell: (r) => r.port_code },
  { key: "used", label: "Imports Used", standard: true, num: true, cell: (r) => pct(r.used_share) },
  { key: "done", label: "Export Done", standard: true, num: true, cell: (r) => pct(r.done_share) },
  {
    key: "import_till",
    label: "Import Valid Till",
    standard: true,
    cell: (r) => (
      <>
        {dmy(r.import_valid_till)}
        {r.stage === "open" && <div className="small">{days(r.import_days_left)}</div>}
      </>
    ),
  },
  {
    key: "export_till",
    label: "Export Obligation Till",
    standard: true,
    cell: (r) => (
      <>
        <span className={r.export_days_left <= 90 && r.status === "open" ? "error" : undefined}>{dmy(r.export_valid_till)}</span>
        {r.status === "open" && r.stage !== "export_done" && <div className="small">{days(r.export_days_left)}</div>}
      </>
    ),
  },
  { key: "duty_saved", label: "Duty Saved ₹", standard: true, num: true, cell: (r) => money(r.duty_saved) },
  { key: "at_risk", label: "Duty At Risk ₹", standard: true, num: true, cell: (r) => money(r.at_risk) },
  { key: "status", label: "Status", standard: true, cell: (r) => <span className="pill">{r.stage_label}</span> },
];

function LicenceList(props: { companyId: number; owner: boolean; companyName: string }) {
  const { companyId } = props;
  const [view, setView] = useKept("AdvanceLicences.view", "open");
  const [selectedId, setSelected] = useKept<number | null>("AdvanceLicences.selectedId", null);
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<unknown>("");
  const reload = useCallback(
    () =>
      api<Listing>(`v1/companies/${companyId}/advance-licences/?view=${view}`).then((d) => {
        setData(d);
        setError("");
      }, setError),
    [companyId, view],
  );
  useEffect(() => {
    reload();
  }, [reload]);
  useOnReturn(reload);
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (openId) {
      opened();
      openTab(pageHash(companyId, `?form=${openId}`));
    }
  }, [openId, opened, companyId]);
  const title = "Advance Licences";
  const printing = usePrintMenu({
    title: `${title}: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`,
    scope: props.companyName,
  });
  // "Choose Columns…" picks and orders the list's columns for each person (Sidharth, 2026-12-22).
  const columns = useColumns<Licence>("advance-licences", LICENCE_COLUMNS, { sort: false });
  const shown = columns.shown;
  const rows = data?.rows ?? [];
  const selected = rows.find((r) => r.id === selectedId) ?? null;
  const t = data?.totals;
  const cur = t?.currencies.length === 1 ? t.currencies[0] : (t?.currencies.join("/") ?? "");
  const open = (id: number | string) => openTab(pageHash(companyId, `?form=${id}`));
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${props.companyName}: what each licence still lets you import duty free, what you still have to export, and by when.`}
        actions={
          <>
            {printing.menu([...printing.items, columns.item])}
            {props.owner && <button onClick={() => open("new")}>+ New Licence</button>}
          </>
        }
      />
      {printing.panel}
      {columns.panel}
      <ErrorNote error={error} />
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Open Licences</span>
            <span className="stat-value">{t.open}</span>
            <span className="stat-note">{t.closing ? `${t.closing} waiting for the closing letter` : " "}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Import Balance</span>
            <span className="stat-value">
              {cur} {money(t.left_fc)}
            </span>
            <span className="stat-note">still to bring in duty free</span>
          </div>
          <div className="stat">
            <span className="stat-label">Exports Still Due</span>
            <span className="stat-value">
              {cur} {money(t.still_due_fc)}
            </span>
            <span className="stat-note">FOB to earn on open licences</span>
          </div>
          <div className="stat">
            <span className="stat-label">Duty At Risk</span>
            <span className={`stat-value${Number(t.at_risk) > 0 ? " warn" : ""}`}>₹{money(t.at_risk)}</span>
            <span className="stat-note">saved duty not yet covered by exports</span>
          </div>
        </div>
      )}
      <div className="side-layout">
        <div className="side-main">
          <div className="row filters no-print">
            <span className="po-view">
              <Combobox value={view} onChange={(v) => setView(v || "open")} ariaLabel="Show" options={VIEWS} />
            </span>
          </div>
          {data && rows.length === 0 ? (
            <p className="small">
              No advance licences {view === "all" ? "yet" : `in "${VIEWS.find((v) => v.value === view)?.label}"`}.
              {props.owner ? ' Click "+ New Licence" and type one in from the DGFT copy.' : ""}
            </p>
          ) : (
            <table className="pick">
              <thead>
                <tr>
                  {shown.map((c) => (
                    <th key={c.key} className={c.num ? "num" : undefined}>
                      {c.label}
                    </th>
                  ))}
                  <th className="no-print" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id} className={selectedId === r.id ? "selected" : undefined} onClick={() => setSelected(r.id)} onDoubleClick={() => open(r.id)}>
                    <Cells shown={shown} row={r} />
                    <td className="no-print">
                      <button type="button" className="link" onClick={() => open(r.id)}>
                        Open
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="side-col">
          <SidePanel title="Licence Summary">{selected ? <Facts l={selected} /> : <p className="small">Click a row to see its details here.</p>}</SidePanel>
          <SidePanel title="Reminders">
            <p className="small">A bell notice and a mail go to the Owners 90, 30 and 7 days before "Import Valid Till" and "Export Obligation Till" of an open licence.</p>
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="advance_licence" id={selected?.id} stamp={JSON.stringify(selected ?? rows.length)} />
          </SidePanel>
        </div>
      </div>
    </section>
  );
}

function Facts({ l }: { l: Licence }) {
  return (
    <SideRows
      rows={[
        ["Status", l.stage_label],
        ["Imports Used", `${l.currency} ${money(l.used_fc)} of ${money(l.allowed_fc)} (${pct(l.used_share)})`],
        ["Export Done", `${l.currency} ${money(l.done_fc)} of ${money(l.due_fc)} (${pct(l.done_share)})`],
        ...(l.value_addition ? [["Value Addition", `${Number(l.value_addition).toFixed(1)}%`] as [string, string]] : []),
        ["Duty Saved So Far", `₹${money(l.duty_saved)}`],
        ["Import Window", `${dmy(l.import_valid_till)}, ${days(l.import_days_left)}`],
        ["Export Time", `${dmy(l.export_valid_till)}, ${days(l.export_days_left)}`],
        ["Duty At Risk", `₹${money(l.at_risk)} + interest`],
      ]}
    />
  );
}

function LicenceTab(props: { companyId: number; form: string; owner: boolean }) {
  const [lic, setLic] = useState<Licence | null>(null);
  const [error, setError] = useState<unknown>("");
  const isNew = props.form === "new";
  useEffect(() => {
    if (!isNew) api<Licence>(`v1/advance-licences/${props.form}/`).then(setLic, setError);
  }, [props.form, isNew]);
  const finish = (saved?: { id: number }) =>
    closeOrStay(saved, () => {
      window.location.hash = pageHash(props.companyId);
    });
  if (isNew && !props.owner)
    return (
      <section className="page">
        <PageHeader title="New Advance Licence" />
        <p className="error">Only an Owner can add an advance licence.</p>
      </section>
    );
  if (!isNew && !lic)
    return (
      <section className="page">
        <PageHeader title="Advance Licence" />
        <ErrorNote error={error} />
      </section>
    );
  return <LicenceForm companyId={props.companyId} lic={lic} readOnly={!props.owner} onSaved={setLic} onDone={finish} />;
}

/** A saved line as typed: 50000, not 50000.000000. */
const trim = (v: string | null | undefined) => (v == null || v === "" ? "" : String(Number(v)));
const typed = (ln: Line): Line => ({
  ...ln,
  qty: trim(ln.qty),
  export_serial: ln.export_serial ?? "",
  net_per_unit: trim(ln.net_per_unit),
  wastage_pct: trim(ln.wastage_pct),
  duty_saved_inr: ln.duty_saved_inr ?? "",
  duty_saved_pct: ln.duty_saved_pct ?? "",
});
/** Quantities as the licence prints them, Indian grouping, up to 6 places. */
const amount = (n: number, places = 3) => n.toLocaleString("en-IN", { maximumFractionDigits: places });
const blankLine = (serial: number): Line => ({
  serial,
  description: "",
  hsn: "",
  qty: "",
  unit: "",
  value_fc: "",
  value_inr: "",
  items: [],
});

function LicenceForm(props: { companyId: number; lic: Licence | null; readOnly: boolean; onSaved: (l: Licence) => void; onDone: (saved?: { id: number }) => void }) {
  const l = props.lic;
  const { units, refresh: refreshUnits } = useUnits();
  const [number, setNumber] = useState(l?.number ?? "");
  const [licenceDate, setLicenceDate] = useState(l?.licence_date ?? "");
  const [issuedBy, setIssuedBy] = useState(l?.issued_by ?? "");
  const [fileNo, setFileNo] = useState(l?.file_no ?? "");
  const [port, setPort] = useState(l?.port_code ?? "");
  const [norms, setNorms] = useState(l?.norms ?? "");
  const [normType, setNormType] = useState(l?.norm_type ?? "self");
  const [amendmentNo, setAmendmentNo] = useState(l?.amendment_no ?? "");
  const [exportRate, setExportRate] = useState(l?.export_rate ? trim(l.export_rate) : "");
  const [importRate, setImportRate] = useState(l?.import_rate ? trim(l.import_rate) : "");
  const [actualUser, setActualUser] = useState(l?.actual_user ?? true);
  const [currency, setCurrency] = useState(l?.currency ?? "USD");
  const [importTill, setImportTill] = useState(l?.import_till ?? "");
  const [exportTill, setExportTill] = useState(l?.export_till ?? "");
  const [bond, setBond] = useState(l?.bond ?? "");
  const [limit, setLimit] = useState(l?.duty_saved_limit ?? "");
  const [status, setStatus] = useState(l?.status ?? "open");
  const [appliedOn, setAppliedOn] = useState(l?.closing_applied_on ?? "");
  const [closingFile, setClosingFile] = useState(l?.closing_file_no ?? "");
  const [closedOn, setClosedOn] = useState(l?.closed_on ?? "");
  const [letterNo, setLetterNo] = useState(l?.closing_letter_no ?? "");
  const [notes, setNotes] = useState(l?.notes ?? "");
  const [imports, setImports] = useState<Line[]>(l ? l.imports.map(typed) : [blankLine(1)]);
  const [exports, setExports] = useState<Line[]>(l ? l.exports.map(typed) : [blankLine(1)]);
  const [extensions, setExtensions] = useState<Extension[]>(l?.extensions ?? []);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState(0);
  const lineItems = [...imports, ...exports].flatMap((ln) => ln.items.map((i) => i.id));
  const { items, onType } = useItemSearch<LineItem>("v1/items/", lineItems);

  const changeDate = (v: string) => {
    // The usual periods (12 months to import, 18 to export) fill in until typed over.
    if (!importTill || importTill === monthsOn(licenceDate, 12)) setImportTill(monthsOn(v, 12));
    if (!exportTill || exportTill === monthsOn(licenceDate, 18)) setExportTill(monthsOn(v, 18));
    setLicenceDate(v);
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    const line = (ln: Line) => ({
      serial: Number(ln.serial) || 0,
      description: ln.description,
      hsn: ln.hsn,
      qty: ln.qty || "0",
      unit: Number(ln.unit) || null,
      value_fc: ln.value_fc || "0",
      value_inr: ln.value_inr || "0",
      items: ln.items.map((i) => i.id),
    });
    const importLine = (ln: Line) => ({
      ...line(ln),
      export_serial: Number(ln.export_serial) || null,
      duty_saved_inr: ln.duty_saved_inr || null,
      duty_saved_pct: ln.duty_saved_pct || null,
      net_per_unit: ln.net_per_unit || null,
      wastage_pct: ln.wastage_pct || null,
    });
    const body = {
      number,
      licence_date: licenceDate || null,
      issued_by: issuedBy,
      file_no: fileNo,
      port_code: port,
      norms: normType === "sion" ? norms : "",
      norm_type: normType,
      amendment_no: amendmentNo,
      export_rate: exportRate || null,
      import_rate: importRate || null,
      actual_user: actualUser,
      currency,
      import_till: importTill || null,
      export_till: exportTill || null,
      bond,
      duty_saved_limit: limit || null,
      status,
      closing_applied_on: appliedOn || null,
      closing_file_no: closingFile,
      closed_on: closedOn || null,
      closing_letter_no: letterNo,
      notes,
      imports: imports.map(importLine),
      exports: exports.map(line),
      extensions,
    };
    try {
      const saved = l ? await api<Licence>(`v1/advance-licences/${l.id}/`, body, "PATCH") : await api<Licence>(`v1/companies/${props.companyId}/advance-licences/`, body);
      props.onSaved(saved);
      props.onDone(saved);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  const linesSaved = imports.filter((ln) => ln.duty_saved_inr);
  const savedTotal = linesSaved.reduce((t, ln) => t + (Number(ln.duty_saved_inr) || 0), 0);
  const exportOptions = exports.filter((x) => x.serial !== "").map((x) => ({ value: String(x.serial), label: `${x.serial} ${x.description}` }));
  const unitShort = (id: number | string, fallback?: string) => {
    const u = units.find((x) => String(x.id) === String(id));
    return u ? u.short_name || u.name : (fallback ?? "");
  };

  const unitOptions = units.map((u) => ({
    value: String(u.id),
    label: unitLabel(u),
  }));
  const itemOptions = items.map((i) => ({
    value: String(i.id),
    label: `${i.item_number} ${i.name}`,
  }));

  const lineTable = (kind: "imports" | "exports") => {
    const rows = kind === "imports" ? imports : exports;
    const set = kind === "imports" ? setImports : setExports;
    const change = (i: number, patch: Partial<Line>) => set((all) => all.map((r, n) => (n === i ? { ...r, ...patch } : r)));
    const word = kind === "imports" ? "CIF" : "FOB";
    return (
      <>
        <table className="grid licence-lines">
          <thead>
            <tr>
              <th>S.No</th>
              <th>{kind === "imports" ? "Item On Licence" : "Item To Export"}</th>
              <th>HSN</th>
              <th className="num">Qty</th>
              <th>Unit</th>
              <th className="num">
                {word} {currency}
              </th>
              <th className="num">{word} ₹</th>
              {l && <th className="num">{kind === "imports" ? "Used So Far" : "Exported So Far"}</th>}
              {l && <th className="num">{kind === "imports" ? "Balance" : "Still To Export"}</th>}
              {!props.readOnly && <th />}
            </tr>
          </thead>
          <tbody>
            {rows.map((ln, i) => [
              <tr key={`${ln.id ?? `new-${i}`}-line`} className="licence-line-first">
                <td>
                  <input required inputMode="numeric" style={{ width: "3.5em" }} value={ln.serial} onChange={(e) => change(i, { serial: e.target.value })} aria-label="S.No" />
                </td>
                <td className="licence-line-desc">
                  <input
                    required
                    value={ln.description}
                    maxLength={200}
                    title={ln.description}
                    onChange={(e) => change(i, { description: e.target.value })}
                    aria-label="Item on licence"
                  />
                </td>
                <td>
                  <input value={ln.hsn} maxLength={8} inputMode="numeric" style={{ width: "7em" }} onChange={(e) => change(i, { hsn: e.target.value })} aria-label="HSN" />
                </td>
                <td className="num">
                  <input required inputMode="decimal" value={ln.qty} onChange={(e) => change(i, { qty: e.target.value })} aria-label="Qty" />
                </td>
                <td>
                  <Combobox create={canAddMasters() ? creatable("unit", "units", refreshUnits) : undefined} ariaLabel="Unit" required value={String(ln.unit)} onChange={(v) => change(i, { unit: v })} options={unitOptions} />
                </td>
                <td className="num">
                  <input required inputMode="decimal" value={ln.value_fc} onChange={(e) => change(i, { value_fc: e.target.value })} aria-label={`${word} ${currency}`} />
                </td>
                <td className="num">
                  <input required inputMode="decimal" value={ln.value_inr} onChange={(e) => change(i, { value_inr: e.target.value })} aria-label={`${word} rupees`} />
                </td>
                {l && (
                  <td className="num">
                    {ln.id ? `${qty(kind === "imports" ? ln.used_qty : ln.done_qty)} ${ln.unit_name ?? ""}` : ""}
                    {ln.id && (
                      <div className="small">
                        {currency} {money((kind === "imports" ? ln.used_fc : ln.done_fc) ?? "0")}
                      </div>
                    )}
                  </td>
                )}
                {l && (
                  <td className="num">
                    {ln.id ? `${qty(ln.left_qty)} ${ln.unit_name ?? ""}` : ""}
                    {ln.id && (
                      <div className="small">
                        {currency} {money(ln.left_fc ?? "0")}
                      </div>
                    )}
                  </td>
                )}
                {!props.readOnly && (
                  <td>
                    <button type="button" className="link danger" onClick={() => set((all) => all.filter((_, n) => n !== i))}>
                      Remove
                    </button>
                  </td>
                )}
              </tr>,
              <tr key={`${ln.id ?? `new-${i}`}-items`}>
                <td />
                <td colSpan={6 + (l ? 2 : 0) + (props.readOnly ? 0 : 1)}>
                  {kind === "imports" && (
                    <div className="licence-line-fields">
                      <label>
                        <span className="fact-label">For Export S.No</span>
                        <Combobox
                          ariaLabel="For Export S.No"
                          empty="None"
                          value={String(ln.export_serial ?? "")}
                          onChange={(v) => change(i, { export_serial: v })}
                          options={exportOptions}
                        />
                      </label>
                      <label>
                        <span className="fact-label">Duty Saved ₹</span>
                        <input
                          inputMode="decimal"
                          className="num"
                          value={ln.duty_saved_inr ?? ""}
                          onChange={(e) => change(i, { duty_saved_inr: e.target.value })}
                          aria-label="Duty Saved ₹"
                        />
                      </label>
                      <label>
                        <span className="fact-label">Duty Saved %</span>
                        <input
                          inputMode="decimal"
                          className="num"
                          value={ln.duty_saved_pct ?? ""}
                          onChange={(e) => change(i, { duty_saved_pct: e.target.value })}
                          aria-label="Duty Saved %"
                        />
                      </label>
                    </div>
                  )}
                  <div className="licence-our-items">
                    <span className="fact-label">Our Items ({ln.items.length})</span>
                    {ln.items.length > 0 && (
                      <table>
                        <tbody>
                          {ln.items.map((it) => (
                            <tr key={it.id}>
                              <td className="licence-item-code">{it.item_number}</td>
                              <td>{it.name}</td>
                              {!props.readOnly && (
                                <td className="licence-item-remove">
                                  <button
                                    type="button"
                                    className="link danger"
                                    aria-label={`Remove ${it.name}`}
                                    onClick={() =>
                                      change(i, {
                                        items: ln.items.filter((x) => x.id !== it.id),
                                      })
                                    }
                                  >
                                    Remove
                                  </button>
                                </td>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    )}
                    {!props.readOnly && (
                      <div className="licence-item-add">
                        <Combobox
                          create={canAddMasters() ? itemCreatable(() => undefined) : undefined}
                          ariaLabel="Add our item"
                          placeholder="Add an item…"
                          value=""
                          onType={onType}
                          options={itemOptions.filter((o) => !ln.items.some((x) => String(x.id) === o.value))}
                          onChange={(v) => {
                            const it = items.find((x) => String(x.id) === v);
                            if (it)
                              change(i, {
                                items: [
                                  ...ln.items,
                                  {
                                    id: it.id,
                                    name: it.name,
                                    item_number: it.item_number,
                                  },
                                ],
                              });
                          }}
                        />
                      </div>
                    )}
                    {props.readOnly && ln.items.length === 0 && <div className="small">None linked</div>}
                  </div>
                </td>
              </tr>,
            ])}
          </tbody>
        </table>
        {!props.readOnly && (
          <p>
            <button type="button" className="link" onClick={() => set((all) => [...all, blankLine(Math.max(0, ...all.map((r) => Number(r.serial) || 0)) + 1)])}>
              + Add Line
            </button>
          </p>
        )}
      </>
    );
  };

  /** The Norms box: what one unit of each export item takes of each import,
   * with wastage; Net Per Export Unit or Wastage % is typed, the other follows. */
  const normsTable = () => {
    const totalCif = imports.reduce((t, ln) => t + (Number(ln.value_fc) || 0), 0);
    const setNorm = (i: number, key: "net_per_unit" | "wastage_pct", v: string) =>
      setImports((all) =>
        all.map((ln, n) => {
          if (n !== i) return ln;
          const x = exports.find((e) => String(e.serial) === String(ln.export_serial));
          const gross = x && Number(x.qty) ? Number(ln.qty) / Number(x.qty) : 0;
          const num = Number(v);
          if (key === "net_per_unit") return { ...ln, net_per_unit: v, wastage_pct: v && num > 0 && gross ? String(Number(((gross / num - 1) * 100).toFixed(3))) : ln.wastage_pct };
          return { ...ln, wastage_pct: v, net_per_unit: v !== "" && num >= 0 && gross ? String(Number((gross / (1 + num / 100)).toFixed(6))) : ln.net_per_unit };
        }),
      );
    const groups = exports.filter((x) => x.serial !== "");
    const loose = imports.filter((ln) => !ln.export_serial);
    return (
      <>
        <table className="grid">
          <thead>
            <tr>
              <th>Import S.No</th>
              <th>Input</th>
              <th className="num">Net Per Export Unit</th>
              <th className="num">Wastage %</th>
              <th className="num">With Wastage</th>
              <th className="num">For Full Export</th>
              <th className="num">On Licence</th>
              <th className="num">Share Of CIF</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {groups.map((x) => {
              const xQty = Number(x.qty) || 0;
              const xUnit = unitShort(x.unit, x.unit_name);
              const inputs = imports.map((ln, i) => ({ ln, i })).filter(({ ln }) => String(ln.export_serial) === String(x.serial));
              return [
                <tr key={`x-${x.serial}`} className="licence-norm-group">
                  <td colSpan={9}>
                    Export S.No {x.serial} · {x.description || "…"} · {amount(xQty)} {xUnit}
                  </td>
                </tr>,
                ...inputs.map(({ ln, i }) => {
                  const u = unitShort(ln.unit, ln.unit_name);
                  const net = Number(ln.net_per_unit);
                  const each = ln.net_per_unit ? net * (1 + (Number(ln.wastage_pct) || 0) / 100) : 0;
                  const need = each * xQty;
                  const onLicence = Number(ln.qty) || 0;
                  const diff = onLicence - need;
                  const ok = ln.net_per_unit !== "" && ln.net_per_unit != null && Math.abs(diff) <= Math.max(onLicence * 0.0005, 0.001);
                  return (
                    <tr key={`n-${x.serial}-${i}`}>
                      <td>{ln.serial}</td>
                      <td>{ln.description}</td>
                      <td className="num">
                        <input
                          inputMode="decimal"
                          style={{ width: "8em" }}
                          value={ln.net_per_unit ?? ""}
                          onChange={(e) => setNorm(i, "net_per_unit", e.target.value)}
                          aria-label={`Net per export unit, S.No ${ln.serial}`}
                        />{" "}
                        {u}
                      </td>
                      <td className="num">
                        <input
                          inputMode="decimal"
                          style={{ width: "5em" }}
                          value={ln.wastage_pct ?? ""}
                          onChange={(e) => setNorm(i, "wastage_pct", e.target.value)}
                          aria-label={`Wastage %, S.No ${ln.serial}`}
                        />
                      </td>
                      <td className="num">{each ? `${amount(each, 6)} ${u}` : ""}</td>
                      <td className="num">{each ? `${amount(need)} ${u}` : ""}</td>
                      <td className="num">
                        {amount(onLicence)} {u}
                      </td>
                      <td className="num">{totalCif ? `${(((Number(ln.value_fc) || 0) / totalCif) * 100).toFixed(1)}%` : ""}</td>
                      <td>
                        {each ? (
                          ok ? (
                            <b className="ok-note">✓</b>
                          ) : (
                            <span className="error">{diff > 0 ? `${amount(diff)} ${u} more on licence` : `${amount(-diff)} ${u} short`}</span>
                          )
                        ) : (
                          ""
                        )}
                      </td>
                    </tr>
                  );
                }),
                inputs.length === 0 && (
                  <tr key={`none-${x.serial}`}>
                    <td colSpan={9} className="small">
                      No import line names this export yet; pick it under "For Export S.No" above.
                    </td>
                  </tr>
                ),
              ];
            })}
          </tbody>
        </table>
        {loose.length > 0 && <p className="small">Not linked to an export yet: S.No {loose.map((ln) => ln.serial).join(", ")}. Pick its "For Export S.No" in "Imports Allowed".</p>}
      </>
    );
  };

  const changeExt = (i: number, patch: Partial<Extension>) => setExtensions((all) => all.map((x, n) => (n === i ? { ...x, ...patch } : x)));

  return (
    <FormPage
      title={l ? `Advance Licence ${l.number}` : "New Advance Licence"}
      sub={l ? `Masters › ImExp › Advance Licences · ${l.stage_label}` : "Type it in from the DGFT copy"}
      formId="licence-form"
      onSubmit={save}
      onCancel={() => props.onDone()}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      switches={
        <label className="check">
          <input type="checkbox" checked={actualUser} onChange={(e) => setActualUser(e.target.checked)} />
          Actual User (goods for our own use)
        </label>
      }
      tips={
        <>
          {l && (
            <>
              <h4>Summary</h4>
              <Facts l={l} />
              <p className="small">
                Duty At Risk: the duty saved for the share of exports still not made. It is what customs would ask back, with interest, if the exports were never made. Shown, never
                posted.
              </p>
            </>
          )}
          <p className="small">
            Bills of entry under this licence use up "Imports Allowed". Export sales orders put under it show in "Export Orders Under This Licence"; exports will count towards the "Export Obligation" once export invoices are in Sales. Only an Owner can
            change a licence.
          </p>
        </>
      }
      activity={l ? <ChangeLog company={props.companyId} type="advance_licence" id={l.id} stamp={JSON.stringify(l) + files} /> : undefined}
    >
      <Section title="Licence" required>
        <div className="item-fields">
          <label>
            <span className="req">Licence No</span>
            <input required autoFocus maxLength={12} inputMode="numeric" value={number} onChange={(e) => setNumber(e.target.value)} />
            <span className="small">The 10 digits on the licence</span>
          </label>
          <label>
            <span className="req">Licence Date</span>
            <input type="date" required value={licenceDate} onChange={(e) => changeDate(e.target.value)} />
          </label>
          <label>
            Issued By
            <input value={issuedBy} maxLength={80} placeholder="DGFT Kolkata" onChange={(e) => setIssuedBy(e.target.value)} />
          </label>
          <label>
            File No
            <input value={fileNo} maxLength={60} onChange={(e) => setFileNo(e.target.value)} />
          </label>
          <label>
            Amendment No
            <input value={amendmentNo} maxLength={10} onChange={(e) => setAmendmentNo(e.target.value)} />
            <span className="small">The last amendment sheet applied</span>
          </label>
          <label>
            <span className="req">Port Of Registration</span>
            <input required value={port} maxLength={6} placeholder="INCCU1" onChange={(e) => setPort(e.target.value.toUpperCase())} />
            <span className="small">Bills of entry under the licence are filed at this port</span>
          </label>
          <label>
            <span className="req">Type Of Norm</span>
            <Combobox ariaLabel="Type Of Norm" required value={normType} onChange={(v) => setNormType(v || "self")} options={NORM_TYPES} />
          </label>
          {normType === "sion" && (
            <label>
              SION No
              <input value={norms} maxLength={80} placeholder="E-5" onChange={(e) => setNorms(e.target.value)} />
            </label>
          )}
          <label>
            <span className="req">Currency</span>
            <input required value={currency} maxLength={3} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
          </label>
          <label>
            Export Rate (1 {currency || "USD"})
            <input inputMode="decimal" value={exportRate} onChange={(e) => setExportRate(e.target.value)} />
            <span className="small">"Foreign Exchange Export Rate" on the licence</span>
          </label>
          <label>
            Import Rate (1 {currency || "USD"})
            <input inputMode="decimal" value={importRate} onChange={(e) => setImportRate(e.target.value)} />
            <span className="small">"Foreign Exchange Import Rate" on the licence</span>
          </label>
          <label>
            <span className="req">Import Valid Till</span>
            <input type="date" required value={importTill} min={licenceDate} onChange={(e) => setImportTill(e.target.value)} />
            <span className="small">
              12 months from the licence date
              {l && l.import_valid_till !== l.import_till ? `; extended to ${dmy(l.import_valid_till)}` : ""}
            </span>
          </label>
          <label>
            <span className="req">Export Obligation Till</span>
            <input type="date" required value={exportTill} min={importTill} onChange={(e) => setExportTill(e.target.value)} />
            <span className="small">
              18 months from the licence date
              {l && l.export_valid_till !== l.export_till ? `; extended to ${dmy(l.export_valid_till)}` : ""}
            </span>
          </label>
          <label>
            Bond / Bank Guarantee
            <input value={bond} maxLength={120} onChange={(e) => setBond(e.target.value)} />
          </label>
          <label>
            Duty Saved Limit ₹
            {linesSaved.length > 0 ? (
              <input readOnly value={money(savedTotal.toFixed(2))} />
            ) : (
              <input inputMode="decimal" value={limit} onChange={(e) => setLimit(e.target.value)} />
            )}
            <span className="small">{linesSaved.length > 0 ? 'The total of "Duty Saved ₹" on the import lines' : "As on the licence, if given"}</span>
          </label>
          <label>
            Notes
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
        </div>
      </Section>
      <Section title="Export Obligation">
        <p className="small">Each export item on the licence, by its S.No. Export invoices will count towards it once they are in Sales.</p>
        {lineTable("exports")}
      </Section>
      <Section title="Imports Allowed">
        <p className="small">Each import item on the licence, by its S.No, and the items of ours it covers. Bills of entry under the licence use these up.</p>
        {lineTable("imports")}
      </Section>
      <Section title="Norms">
        <p className="small">
          What one unit of each export item uses of each import item, as on the licence: type "Net Per Export Unit" or "Wastage %" and the other is worked out from the licence
          quantities. A ✓ shows when net × (1 + wastage) × the export quantity comes to the licence quantity.
        </p>
        {normsTable()}
      </Section>
      {l && (
        <Section title="Bills Of Entry Under This Licence">
          {(l.bills ?? []).length === 0 ? (
            <p className="small">None yet. A bill of entry line picked under "Advance Licence · S.No" takes its quantity and CIF value off the licence on Submit.</p>
          ) : (
            <table className="grid">
              <thead>
                <tr>
                  <th>Our No</th>
                  <th>BOE No · Date</th>
                  <th>Port</th>
                  <th>S.No</th>
                  <th>Item</th>
                  <th className="num">Qty Taken</th>
                  <th className="num">CIF Taken</th>
                  <th className="num">Duty Saved ₹</th>
                </tr>
              </thead>
              <tbody>
                {(l.bills ?? []).map((b, i) => (
                  <tr key={i}>
                    <td>
                      <a href={`#/companies/${props.companyId}/bills-of-entry?view=${b.entry}`}>{b.number}</a>
                      <div className="small">{b.boe_type_label}</div>
                    </td>
                    <td>
                      {b.boe_no} · {dmy(b.boe_date)}
                    </td>
                    <td>{b.port_code}</td>
                    <td>{b.serial}</td>
                    <td>{b.item_name}</td>
                    <td className="num">
                      {qty(b.qty)} {b.unit_name}
                    </td>
                    <td className="num">
                      {l.currency} {money(b.value_fc)}
                      <div className="small">₹{money(b.value_inr)}</div>
                    </td>
                    <td className="num">{money(b.duty_saved)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Section>
      )}
      {l && <ExportInvoicesBox companyId={props.companyId} rows={l.export_invoices ?? []} currency={l.currency} />}
      {l && <ExportOrdersBox companyId={props.companyId} rows={l.export_orders ?? []} />}
      <Section title="Extensions and Closing">
        {extensions.length > 0 && (
          <table className="grid">
            <thead>
              <tr>
                <th>Date</th>
                <th>What</th>
                <th>DGFT Letter</th>
                <th>New Date</th>
                <th>Notes</th>
                {!props.readOnly && <th />}
              </tr>
            </thead>
            <tbody>
              {extensions.map((x, i) => (
                <tr key={i}>
                  <td>
                    <input type="date" required value={x.date} onChange={(e) => changeExt(i, { date: e.target.value })} aria-label="Date" />
                  </td>
                  <td>
                    <Combobox ariaLabel="What" value={x.what} onChange={(v) => changeExt(i, { what: v || "export" })} options={WHAT} />
                  </td>
                  <td>
                    <input value={x.letter_no} maxLength={60} onChange={(e) => changeExt(i, { letter_no: e.target.value })} aria-label="DGFT letter" />
                  </td>
                  <td>
                    <input type="date" required value={x.new_date} onChange={(e) => changeExt(i, { new_date: e.target.value })} aria-label="New date" />
                  </td>
                  <td>
                    <input value={x.notes} maxLength={200} onChange={(e) => changeExt(i, { notes: e.target.value })} aria-label="Notes" />
                  </td>
                  {!props.readOnly && (
                    <td>
                      <button type="button" className="link danger" onClick={() => setExtensions((all) => all.filter((_, n) => n !== i))}>
                        Remove
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {!props.readOnly && (
          <p>
            <button
              type="button"
              className="link"
              onClick={() =>
                setExtensions((all) => [
                  ...all,
                  {
                    date: new Date().toISOString().slice(0, 10),
                    what: "export",
                    letter_no: "",
                    new_date: "",
                    notes: "",
                  },
                ])
              }
            >
              + Add Extension
            </button>
          </p>
        )}
        <div className="item-fields">
          <label>
            Status
            <Combobox ariaLabel="Status" value={status} onChange={(v) => setStatus(v || "open")} options={STATUSES} />
            <span className="small">"Imports Done" and "Export Done" show by themselves while it is open</span>
          </label>
          {(status === "closing_applied" || status === "closed") && (
            <>
              <label>
                <span className="req">Closing Applied On</span>
                <input type="date" required={status === "closing_applied"} value={appliedOn} onChange={(e) => setAppliedOn(e.target.value)} />
                <span className="small">The EODC application</span>
              </label>
              <label>
                Closing File No
                <input value={closingFile} maxLength={60} onChange={(e) => setClosingFile(e.target.value)} />
              </label>
            </>
          )}
          {status === "closed" && (
            <>
              <label>
                <span className="req">Closed On</span>
                <input type="date" required value={closedOn} onChange={(e) => setClosedOn(e.target.value)} />
                <span className="small">The date of the closing letter (EODC)</span>
              </label>
              <label>
                Closing Letter No
                <input value={letterNo} maxLength={60} onChange={(e) => setLetterNo(e.target.value)} />
              </label>
            </>
          )}
        </div>
      </Section>
      {l ? (
        <>
          <Attachments type="advance_licence" id={l.id} onChange={() => setFiles((n) => n + 1)} />
          <ShareWith type="advance_licence" id={l.id} onChange={() => setFiles((n) => n + 1)} />
        </>
      ) : (
        <Section title="Attachments">
          <p className="small">Save the licence first, then add its copy, the bond and DGFT letters here.</p>
        </Section>
      )}
    </FormPage>
  );
}
