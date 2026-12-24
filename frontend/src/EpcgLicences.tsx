import { ExportInvoicesBox, ExportOrdersBox, type ExportInvoiceRow, type ExportOrderRow } from "./ExportLicences";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { Attachments } from "./Attachments";
import { ShareWith } from "./ShareWith";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { money } from "./Companies";
import { canAddMasters, closeOrStay, creatable } from "./Create";
import { ErrorNote, useOpenParam } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { Cells, useColumns, type Column } from "./Columns";
import { useKept } from "./Keep";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { useOnReturn } from "./Refresh";
import { unitLabel, useUnits } from "./Units";
import { Hint } from "./Hint";

/** Masters › ImExp › EPCG Licences (Sidharth, 2026-12-07/08, previews mockups/epcg-licence/1-4): each
 * EPCG licence with the machines it lets in duty free, the export obligation (6 × the duty saved, half by
 * the end of year 4, over and above the annual average), the export products our items count for (by
 * their full HSN) and the dates. Only an Owner adds or changes one. Served by buying/epcg_licences.py. */

type Capital = {
  id?: number;
  serial: number | string;
  description: string;
  hsn: string;
  qty: string;
  unit: number | string;
  unit_name?: string;
  duty_saved_inr: string | null;
  used_qty?: string;
  duty_saved?: string;
  entries?: string;
};
type Product = { id?: number; serial: number | string; description: string; hsn: string; our_items?: number };
type Extension = { date: string; what: string; what_label?: string; letter_no: string; new_date: string; notes: string };
type Year = { year: string; from: string; part: boolean; so_far: boolean; exported: string; average: string | null; counts: string; kept: boolean | null };
type Licence = {
  id: number;
  number: string;
  licence_date: string;
  issued_by: string;
  file_no: string;
  port_code: string;
  customs_registration: string;
  notification: string;
  import_till: string;
  obligation_years: number;
  obligation_till: string;
  block_years: number;
  annual_average: string | null;
  currency: string;
  fob_inr: string | null;
  fob_fc: string | null;
  duty_saved_limit: string | null;
  bond: string;
  install_at: string;
  status: string;
  block_report_on: string | null;
  closing_applied_on: string | null;
  closing_file_no: string;
  closed_on: string | null;
  closing_letter_no: string;
  notes: string;
  duty_saved: string;
  licence_duty: string;
  obligation: string;
  obligation_basis: "actual" | "licence";
  block1: string;
  block2: string;
  block1_done: string;
  block2_done: string;
  counted: string;
  still_due: string;
  done_share: string;
  at_risk: string;
  import_valid_till: string;
  block_ends: string;
  obligation_ends: string;
  import_days_left: number;
  block_days_left: number;
  obligation_days_left: number;
  stage: string;
  stage_label: string;
  imports?: Capital[];
  products?: Product[];
  years?: Year[];
  extensions?: Extension[];
  machines?: Machine[];
  /** Machines ordered under the licence, not yet billed (fixed-assets preview 3): a note only. */
  on_order?: OnOrder[];
  /** Submitted export sales orders whose lines picked this licence (2026-12-09). */
  export_orders?: ExportOrderRow[];
  /** Submitted export invoices with a shipping bill (2026-12-09). */
  export_invoices?: ExportInvoiceRow[];
};
/** One machine bought under the licence: a bill of entry line (imported) or an Indian bill line (preview 5). */
type Machine = {
  key: "boe_line" | "bill_line";
  line: number;
  serial: number;
  kind: "imported" | "indian";
  kind_label: string;
  times: string;
  date: string | null;
  number: string;
  ref: string;
  link: string;
  asset: number | null;
  asset_label: string;
  qty: string;
  unit_name: string;
  duty_saved: string;
  obligation: string;
  install_due: string | null;
  install_till: string | null;
  extended_till: string | null;
  certificate_from: string;
  certificate_date: string | null;
  sent_on: string | null;
};
type Listing = { rows: Licence[]; totals: { open: number; obligation: string; still_due: string; at_risk: string; next_block_end: string | null } };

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
const WHAT = [
  { value: "import", label: "Import Valid Till" },
  { value: "block", label: "Block 1 Ends" },
  { value: "obligation", label: "Obligation Ends" },
];
const dmy = (iso: string | null | undefined) => (iso ? iso.split("-").reverse().join("-") : "");
const pct = (share: string | undefined) => `${(Number(share ?? 0) * 100).toFixed(1)}%`;
const days = (n: number) => (n < 0 ? `ended ${-n} day${n === -1 ? "" : "s"} ago` : `${n.toLocaleString("en-IN")} day${n === 1 ? "" : "s"}`);
const pageHash = (company: number, query = "") => `#/companies/${company}/epcg-licences${query}`;
const trim = (v: string | null | undefined) => (v == null || v === "" ? "" : String(Number(v)));
/** The same date `years` later (05-03-2026 + 2 is 05-03-2028). */
const yearsOn = (iso: string, years: number) => (iso ? `${Number(iso.slice(0, 4)) + years}${iso.slice(4)}` : "");

/** `?form=new` or `?form=<id>`: this tab shows, adds or changes one licence. */
export function EpcgLicencesPage({ companyId, session, companyName }: { companyId: number; session: SignedIn; companyName: string }) {
  const form = hashParam("form");
  if (form) return <LicenceTab companyId={companyId} form={form} owner={session.user.is_owner} />;
  return <LicenceList companyId={companyId} owner={session.user.is_owner} companyName={companyName} />;
}

/** The licence list's columns. */
const EPCG_COLUMNS: Column<Licence>[] = [
  { key: "number", label: "Licence No", fixed: true, cell: (r) => r.number },
  { key: "licence_date", label: "Licence Date", standard: true, cell: (r) => dmy(r.licence_date) },
  { key: "port", label: "Port", standard: true, cell: (r) => r.port_code },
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
    key: "block_ends",
    label: "Block 1 Ends",
    standard: true,
    cell: (r) => (
      <>
        <span className={r.block_days_left <= 180 && r.status === "open" && Number(r.block1_done) < Number(r.block1) ? "error" : undefined}>{dmy(r.block_ends)}</span>
        {r.status === "open" && <div className="small">{days(r.block_days_left)}</div>}
      </>
    ),
  },
  { key: "obligation_ends", label: "Obligation Ends", standard: true, cell: (r) => dmy(r.obligation_ends) },
  { key: "obligation", label: "Obligation ₹", standard: true, num: true, cell: (r) => money(r.obligation) },
  { key: "done", label: "Done", standard: true, num: true, cell: (r) => pct(r.done_share) },
  { key: "at_risk", label: "Duty At Risk ₹", standard: true, num: true, cell: (r) => money(r.at_risk) },
  { key: "status", label: "Status", standard: true, cell: (r) => <span className="pill">{r.stage_label}</span> },
];

function LicenceList(props: { companyId: number; owner: boolean; companyName: string }) {
  const { companyId } = props;
  const [view, setView] = useKept("EpcgLicences.view", "open");
  const [selectedId, setSelected] = useKept<number | null>("EpcgLicences.selectedId", null);
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<unknown>("");
  const reload = useCallback(
    () =>
      api<Listing>(`v1/companies/${companyId}/epcg-licences/?view=${view}`).then((d) => {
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
  const title = "EPCG Licences";
  const printing = usePrintMenu({ title: `${title}: ${VIEWS.find((v) => v.value === view)?.label ?? ""}`, scope: props.companyName });
  // "Choose Columns…" picks and orders the list's columns for each person (Sidharth, 2026-12-22).
  const columns = useColumns<Licence>("epcg-licences", EPCG_COLUMNS, { sort: false });
  const shown = columns.shown;
  const rows = data?.rows ?? [];
  const selected = rows.find((r) => r.id === selectedId) ?? null;
  const t = data?.totals;
  const open = (id: number | string) => openTab(pageHash(companyId, `?form=${id}`));
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${props.companyName}: the machines each licence lets in duty free, the exports still to make, and by when.`}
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
            <span className="stat-note">{t.next_block_end ? `next Block 1 end ${dmy(t.next_block_end)}` : " "}</span>
          </div>
          <div className="stat">
            <span className="stat-label">Export Obligation</span>
            <span className="stat-value">₹{money(t.obligation)}</span>
            <span className="stat-note">on open licences</span>
          </div>
          <div className="stat">
            <span className="stat-label">Exports Still Due</span>
            <span className="stat-value">₹{money(t.still_due)}</span>
            <span className="stat-note">FOB still to export</span>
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
              No EPCG licences {view === "all" ? "yet" : `in "${VIEWS.find((v) => v.value === view)?.label}"`}.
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
            <p className="small">A bell notice and a mail go to the Owners 180, 90 and 30 days before "Import Valid Till", the end of Block 1 and the end of the obligation of an open licence.</p>
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog company={companyId} type="epcg_licence" id={selected?.id} stamp={JSON.stringify(selected ?? rows.length)} />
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
        ["Duty Saved", `₹${money(l.duty_saved)}${l.obligation_basis === "licence" ? " (no bill of entry yet)" : ""}`],
        ["Obligation", `₹${money(l.obligation)}${l.obligation_basis === "licence" ? " (as on licence)" : ""}`],
        ["Counted So Far", `₹${money(l.counted)} (${pct(l.done_share)})`],
        ["Import Valid Till", `${dmy(l.import_valid_till)} · ${days(l.import_days_left)}`],
        ["Block 1 Ends", `${dmy(l.block_ends)} · ${days(l.block_days_left)}`],
        ["Obligation Ends", `${dmy(l.obligation_ends)} · ${days(l.obligation_days_left)}`],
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
    if (!isNew) api<Licence>(`v1/epcg-licences/${props.form}/`).then(setLic, setError);
  }, [props.form, isNew]);
  const finish = (saved?: { id: number }) =>
    closeOrStay(saved, () => {
      window.location.hash = pageHash(props.companyId);
    });
  if (isNew && !props.owner)
    return (
      <section className="page">
        <PageHeader title="New EPCG Licence" />
        <p className="error">Only an Owner can add an EPCG licence.</p>
      </section>
    );
  if (!isNew && !lic)
    return (
      <section className="page">
        <PageHeader title="EPCG Licence" />
        <ErrorNote error={error} />
      </section>
    );
  return <LicenceForm companyId={props.companyId} lic={lic} readOnly={!props.owner} onSaved={setLic} onDone={finish} />;
}

const blankCapital = (serial: number): Capital => ({ serial, description: "", hsn: "", qty: "", unit: "", duty_saved_inr: "" });
const blankProduct = (serial: number): Product => ({ serial, description: "", hsn: "" });

function LicenceForm(props: { companyId: number; lic: Licence | null; readOnly: boolean; onSaved: (l: Licence) => void; onDone: (saved?: { id: number }) => void }) {
  const l = props.lic;
  const { units, refresh: refreshUnits } = useUnits();
  const [number, setNumber] = useState(l?.number ?? "");
  const [licenceDate, setLicenceDate] = useState(l?.licence_date ?? "");
  const [issuedBy, setIssuedBy] = useState(l?.issued_by ?? "");
  const [fileNo, setFileNo] = useState(l?.file_no ?? "");
  const [port, setPort] = useState(l?.port_code ?? "");
  const [customsReg, setCustomsReg] = useState(l?.customs_registration ?? "");
  const [notification, setNotification] = useState(l?.notification ?? "");
  const [importTill, setImportTill] = useState(l?.import_till ?? "");
  const [years, setYears] = useState(String(l?.obligation_years ?? 6));
  const [obligationTill, setObligationTill] = useState(l?.obligation_till ?? "");
  const [average, setAverage] = useState(trim(l?.annual_average));
  const [currency, setCurrency] = useState(l?.currency ?? "USD");
  const [fobInr, setFobInr] = useState(trim(l?.fob_inr));
  const [fobFc, setFobFc] = useState(trim(l?.fob_fc));
  const [bond, setBond] = useState(l?.bond ?? "");
  const [installAt, setInstallAt] = useState(l?.install_at ?? "");
  const [status, setStatus] = useState(l?.status ?? "open");
  const [blockReport, setBlockReport] = useState(l?.block_report_on ?? "");
  const [appliedOn, setAppliedOn] = useState(l?.closing_applied_on ?? "");
  const [closingFile, setClosingFile] = useState(l?.closing_file_no ?? "");
  const [closedOn, setClosedOn] = useState(l?.closed_on ?? "");
  const [letterNo, setLetterNo] = useState(l?.closing_letter_no ?? "");
  const [notes, setNotes] = useState(l?.notes ?? "");
  const [capital, setCapital] = useState<Capital[]>(l?.imports?.map((x) => ({ ...x, qty: trim(x.qty), duty_saved_inr: x.duty_saved_inr ?? "" })) ?? [blankCapital(1)]);
  const [products, setProducts] = useState<Product[]>(l?.products ?? [blankProduct(1)]);
  const [extensions, setExtensions] = useState<Extension[]>(l?.extensions ?? []);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState(0);

  const changeDate = (v: string) => {
    // The usual periods (24 months to import, 6 years to export) fill in until typed over.
    if (!importTill || importTill === yearsOn(licenceDate, 2)) setImportTill(yearsOn(v, 2));
    if (!obligationTill || obligationTill === yearsOn(licenceDate, Number(years) || 6)) setObligationTill(yearsOn(v, Number(years) || 6));
    setLicenceDate(v);
  };
  const savedTotal = capital.reduce((t, ln) => t + (Number(ln.duty_saved_inr) || 0), 0);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    const body = {
      number,
      licence_date: licenceDate || null,
      issued_by: issuedBy,
      file_no: fileNo,
      port_code: port,
      customs_registration: customsReg,
      notification,
      import_till: importTill || null,
      obligation_years: Number(years) || 6,
      obligation_till: obligationTill || null,
      annual_average: average || null,
      currency,
      fob_inr: fobInr || null,
      fob_fc: fobFc || null,
      bond,
      install_at: installAt,
      status,
      block_report_on: blockReport || null,
      closing_applied_on: appliedOn || null,
      closing_file_no: closingFile,
      closed_on: closedOn || null,
      closing_letter_no: letterNo,
      notes,
      imports: capital.map((ln) => ({
        serial: Number(ln.serial) || 0,
        description: ln.description,
        hsn: ln.hsn,
        qty: ln.qty || "0",
        unit: Number(ln.unit) || null,
        duty_saved_inr: ln.duty_saved_inr || null,
      })),
      products: products.map((p) => ({ serial: Number(p.serial) || 0, description: p.description, hsn: p.hsn })),
      extensions,
    };
    try {
      const saved = l ? await api<Licence>(`v1/epcg-licences/${l.id}/`, body, "PATCH") : await api<Licence>(`v1/companies/${props.companyId}/epcg-licences/`, body);
      props.onSaved(saved);
      props.onDone(saved);
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  const unitOptions = units.map((u) => ({ value: String(u.id), label: unitLabel(u) }));
  const changeCap = (i: number, patch: Partial<Capital>) => setCapital((all) => all.map((r, n) => (n === i ? { ...r, ...patch } : r)));
  const changeProd = (i: number, patch: Partial<Product>) => setProducts((all) => all.map((r, n) => (n === i ? { ...r, ...patch } : r)));
  const changeExt = (i: number, patch: Partial<Extension>) => setExtensions((all) => all.map((x, n) => (n === i ? { ...x, ...patch } : x)));
  const nextSerial = (rows: { serial: number | string }[]) => Math.max(0, ...rows.map((r) => Number(r.serial) || 0)) + 1;

  return (
    <FormPage
      title={l ? `EPCG Licence ${l.number}` : "New EPCG Licence"}
      sub={l ? `Masters › ImExp › EPCG Licences · ${l.stage_label}` : "Type it in from the DGFT copy"}
      formId="epcg-form"
      onSubmit={save}
      onCancel={() => props.onDone()}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      tips={
        <>
          {l && (
            <>
              <h4>Summary</h4>
              <Facts l={l} />
              <p className="small">
                Duty At Risk: the saved duty for the share of the obligation still not met. It is what customs would ask back, with 15% interest, if the exports were never made.
                Shown, never posted.
              </p>
            </>
          )}
          <p className="small">
            The obligation is 6 × the duty actually saved on the bills of entry under the licence (the licence's own figure until the first one). Exports of the listed products
            count once export invoices are in Sales. Only an Owner can change a licence.
          </p>
        </>
      }
      activity={l ? <ChangeLog company={props.companyId} type="epcg_licence" id={l.id} stamp={JSON.stringify(l) + files} /> : undefined}
    >
      <Section title="Licence" required>
        <div className="item-fields">
          <label>
            <span className="req">Licence No</span>
            <input required autoFocus maxLength={12} inputMode="numeric" value={number} onChange={(e) => setNumber(e.target.value)} />
            <Hint>The 10 digits on the licence</Hint>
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
            <span className="req">Port Of Registration</span>
            <input required value={port} maxLength={6} placeholder="INCCU1" onChange={(e) => setPort(e.target.value.toUpperCase())} />
          </label>
          <label>
            Customs Registration
            <input value={customsReg} maxLength={120} onChange={(e) => setCustomsReg(e.target.value)} />
            <Hint>As stamped by the Custom House</Hint>
          </label>
          <label>
            Customs Notification
            <input value={notification} maxLength={80} placeholder="26/2023 dated 01-04-2023" onChange={(e) => setNotification(e.target.value)} />
          </label>
          <label>
            <span className="req">Import Valid Till</span>
            <input type="date" required value={importTill} min={licenceDate} onChange={(e) => setImportTill(e.target.value)} />
            <span className="small">
              24 months from the licence date
              {l && l.import_valid_till !== l.import_till ? `; extended to ${dmy(l.import_valid_till)}` : ""}
            </span>
          </label>
          <label>
            <span className="req">Obligation Period (Years)</span>
            <input required inputMode="numeric" value={years} onChange={(e) => setYears(e.target.value)} />
            <Hint>Block 1 = years 1-4 (50%), Block 2 = the rest (50%)</Hint>
          </label>
          <label>
            <span className="req">Obligation Ends</span>
            <input type="date" required value={obligationTill} min={importTill} onChange={(e) => setObligationTill(e.target.value)} />
            <span className="small">{l && l.obligation_ends !== l.obligation_till ? `Extended to ${dmy(l.obligation_ends)}` : "From the licence date"}</span>
          </label>
          <label>
            Average Exports To Keep ₹
            <input inputMode="decimal" value={average} onChange={(e) => setAverage(e.target.value)} />
            <Hint>"Annual Average", a year, over and above the obligation</Hint>
          </label>
          <label>
            <span className="req">Currency</span>
            <input required value={currency} maxLength={3} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
          </label>
          <label>
            FOB On Licence ₹
            <input inputMode="decimal" value={fobInr} onChange={(e) => setFobInr(e.target.value)} />
            <Hint>The export obligation printed on the licence</Hint>
          </label>
          <label>
            FOB On Licence {currency || "USD"}
            <input inputMode="decimal" value={fobFc} onChange={(e) => setFobFc(e.target.value)} />
          </label>
          <label>
            Duty Saved On Licence ₹
            <input readOnly value={savedTotal ? money(savedTotal.toFixed(2)) : ""} />
            <Hint>The total of "Duty Saved ₹" on the capital goods; 6 × it is the obligation on the licence</Hint>
          </label>
          <label>
            Bank Guarantee / Bond
            <input value={bond} maxLength={120} onChange={(e) => setBond(e.target.value)} />
          </label>
          <label>
            Install At (Supporting Manufacturer)
            <input value={installAt} maxLength={300} onChange={(e) => setInstallAt(e.target.value)} />
          </label>
          <label>
            Notes
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
        </div>
      </Section>
      <Section title="Capital Goods Allowed">
        <p className="small">The machines on the licence, by S.No, brought in duty free. Bills of entry under the licence will show what came in against each.</p>
        <table className="grid">
          <thead>
            <tr>
              <th>S.No</th>
              <th>Item On Licence</th>
              <th>HSN</th>
              <th className="num">Qty Allowed</th>
              <th>Unit</th>
              <th className="num">Duty Saved On Licence ₹</th>
              {l && <th className="num">Imported</th>}
              {l && <th className="num">Duty Actually Saved ₹</th>}
              {!props.readOnly && <th />}
            </tr>
          </thead>
          <tbody>
            {capital.map((ln, i) => (
              <tr key={ln.id ?? `new-${i}`}>
                <td>
                  <input required inputMode="numeric" style={{ width: "4em" }} value={ln.serial} onChange={(e) => changeCap(i, { serial: e.target.value })} aria-label="S.No" />
                </td>
                <td>
                  <input required value={ln.description} maxLength={300} style={{ minWidth: "18em" }} onChange={(e) => changeCap(i, { description: e.target.value })} aria-label="Item on licence" />
                </td>
                <td>
                  <input value={ln.hsn} maxLength={8} inputMode="numeric" style={{ width: "7em" }} onChange={(e) => changeCap(i, { hsn: e.target.value })} aria-label="HSN" />
                </td>
                <td className="num">
                  <input required inputMode="decimal" value={ln.qty} onChange={(e) => changeCap(i, { qty: e.target.value })} aria-label="Qty allowed" />
                </td>
                <td style={{ minWidth: 120 }}>
                  <Combobox create={canAddMasters() ? creatable("unit", "units", refreshUnits) : undefined} ariaLabel="Unit" required value={String(ln.unit)} onChange={(v) => changeCap(i, { unit: v })} options={unitOptions} />
                </td>
                <td className="num">
                  <input inputMode="decimal" value={ln.duty_saved_inr ?? ""} onChange={(e) => changeCap(i, { duty_saved_inr: e.target.value })} aria-label="Duty saved on licence" />
                </td>
                {l && (
                  <td className="num">
                    {ln.id ? `${trim(ln.used_qty)} ${ln.unit_name ?? ""}` : ""}
                    {ln.id && <div className="small">{ln.entries === "0" ? "no bill of entry yet" : `${ln.entries} bill(s) of entry`}</div>}
                  </td>
                )}
                {l && <td className="num">{ln.id ? money(ln.duty_saved ?? "0") : ""}</td>}
                {!props.readOnly && (
                  <td>
                    <button type="button" className="link danger" onClick={() => setCapital((all) => all.filter((_, n) => n !== i))}>
                      Remove
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {!props.readOnly && (
          <p>
            <button type="button" className="link" onClick={() => setCapital((all) => [...all, blankCapital(nextSerial(all))])}>
              + Add Line
            </button>
          </p>
        )}
      </Section>
      {l && <MachinesBox companyId={props.companyId} rows={l.machines ?? []} onOrder={l.on_order ?? []} />}
      {l && (
        <Section title="Export Obligation">
          <table className="grid">
            <thead>
              <tr>
                <th>Block</th>
                <th>Period</th>
                <th className="num">To Export ₹</th>
                <th className="num">Counted So Far ₹</th>
                <th className="num">Still To Export ₹</th>
                <th>Time Left</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td>
                  <b>Block 1</b> (years 1-{l.block_years})
                </td>
                <td>
                  {dmy(l.licence_date)} to {dmy(l.block_ends)}
                </td>
                <td className="num">{money(l.block1)}</td>
                <td className="num">{money(l.block1_done)}</td>
                <td className="num">{money(String(Math.max(Number(l.block1) - Number(l.block1_done), 0)))}</td>
                <td>{days(l.block_days_left)}</td>
              </tr>
              <tr>
                <td>
                  <b>Block 2</b> (years {l.block_years + 1}-{l.obligation_years})
                </td>
                <td>to {dmy(l.obligation_ends)}</td>
                <td className="num">{money(l.block2)}</td>
                <td className="num">{money(l.block2_done)}</td>
                <td className="num">{money(String(Math.max(Number(l.block2) - Number(l.block2_done), 0)))}</td>
                <td>{days(l.obligation_days_left)}</td>
              </tr>
              <tr className="total">
                <td colSpan={2}>Total ({l.obligation_basis === "actual" ? "6 × duty actually saved" : "as on the licence"})</td>
                <td className="num">{money(l.obligation)}</td>
                <td className="num">{money(l.counted)}</td>
                <td className="num">{money(l.still_due)}</td>
                <td>{pct(l.done_share)} done</td>
              </tr>
            </tbody>
          </table>
        </Section>
      )}
      {l && (
        <Section title="Year By Year">
          <p className="small">The annual average must be kept first each year; only exports above it count towards the obligation.</p>
          <table className="grid">
            <thead>
              <tr>
                <th>Licensing Year</th>
                <th className="num">Exports Of Listed Products ₹</th>
                <th className="num">Average To Keep ₹</th>
                <th className="num">Counts To Obligation ₹</th>
                <th>Average Kept</th>
              </tr>
            </thead>
            <tbody>
              {(l.years ?? []).map((y) => (
                <tr key={y.year}>
                  <td>
                    {y.year}
                    {y.part ? ` (from ${dmy(y.from)})` : y.so_far ? " (so far)" : ""}
                  </td>
                  <td className="num">{money(y.exported)}</td>
                  <td className="num">{y.average === null ? "—" : money(y.average)}</td>
                  <td className="num">{money(y.counts)}</td>
                  <td>{y.part ? <span className="small">part year</span> : y.kept === null ? <span className="small">year not over</span> : y.kept ? "Yes" : <span className="error">No</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Section>
      )}
      <Section title="Products That Count">
        <p className="small">The export products on the licence, by S.No. Our items count for a product when their HSN is the same, all 8 digits.</p>
        <table className="grid">
          <thead>
            <tr>
              <th>S.No</th>
              <th>Export Item On Licence</th>
              <th>HSN</th>
              {l && <th className="num">Our Items</th>}
              {!props.readOnly && <th />}
            </tr>
          </thead>
          <tbody>
            {products.map((p, i) => (
              <tr key={p.id ?? `new-${i}`}>
                <td>
                  <input required inputMode="numeric" style={{ width: "4em" }} value={p.serial} onChange={(e) => changeProd(i, { serial: e.target.value })} aria-label="S.No" />
                </td>
                <td>
                  <input required value={p.description} maxLength={300} style={{ minWidth: "18em" }} onChange={(e) => changeProd(i, { description: e.target.value })} aria-label="Export item" />
                </td>
                <td>
                  <input required value={p.hsn} maxLength={8} inputMode="numeric" style={{ width: "7em" }} onChange={(e) => changeProd(i, { hsn: e.target.value })} aria-label="HSN" />
                </td>
                {l && <td className="num">{p.id ? `${p.our_items ?? 0} item${p.our_items === 1 ? "" : "s"}` : ""}</td>}
                {!props.readOnly && (
                  <td>
                    <button type="button" className="link danger" onClick={() => setProducts((all) => all.filter((_, n) => n !== i))}>
                      Remove
                    </button>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
        {!props.readOnly && (
          <p>
            <button type="button" className="link" onClick={() => setProducts((all) => [...all, blankProduct(nextSerial(all))])}>
              + Add Line
            </button>
          </p>
        )}
      </Section>
      {l && <ExportInvoicesBox companyId={props.companyId} rows={l.export_invoices ?? []} epcg />}
      {l && <ExportOrdersBox companyId={props.companyId} rows={l.export_orders ?? []} epcg />}
      {l && <InstallBox lic={l} readOnly={props.readOnly} onSaved={props.onSaved} />}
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
                  <td style={{ minWidth: 170 }}>
                    <Combobox ariaLabel="What" value={x.what} onChange={(v) => changeExt(i, { what: v || "block" })} options={WHAT} />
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
              onClick={() => setExtensions((all) => [...all, { date: new Date().toISOString().slice(0, 10), what: "block", letter_no: "", new_date: "", notes: "" }])}
            >
              + Add Extension
            </button>
          </p>
        )}
        <div className="item-fields">
          <label>
            Block 1 Report On
            <input type="date" value={blockReport} onChange={(e) => setBlockReport(e.target.value)} />
            <Hint>The online export obligation report after year 4</Hint>
          </label>
          <label>
            Status
            <Combobox ariaLabel="Status" value={status} onChange={(v) => setStatus(v || "open")} options={STATUSES} />
            <Hint>"Imports Done" and "Export Done" show by themselves while it is open</Hint>
          </label>
          {(status === "closing_applied" || status === "closed") && (
            <>
              <label>
                <span className="req">Closing Applied On</span>
                <input type="date" required={status === "closing_applied"} value={appliedOn} onChange={(e) => setAppliedOn(e.target.value)} />
                <Hint>The EODC application, within 3 months of the end</Hint>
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
                <Hint>The date of the closing letter (EODC)</Hint>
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
          <Attachments type="epcg_licence" id={l.id} onChange={() => setFiles((n) => n + 1)} />
          <ShareWith type="epcg_licence" id={l.id} onChange={() => setFiles((n) => n + 1)} />
        </>
      ) : (
        <Section title="Attachments">
          <p className="small">Save the licence first, then add its copy, the bond and DGFT letters here.</p>
        </Section>
      )}
    </FormPage>
  );
}

/** "Machines Bought Under This Licence" (preview 5): filled by itself from the submitted bills of entry
 * and Indian purchase bills picked under "EPCG Licence · S.No". */
type OnOrder = { order: number; number: string; date: string; serial: number; qty: string; unit_name: string; asset: number; asset_label: string };

function MachinesBox({ companyId, rows, onOrder }: { companyId: number; rows: Machine[]; onOrder: OnOrder[] }) {
  const total = (key: "duty_saved" | "obligation") => rows.reduce((n, m) => n + Number(m[key]), 0);
  return (
    <Section title="Machines Bought Under This Licence">
      {onOrder.length > 0 && (
        <table className="grid">
          <tbody>
            {onOrder.map((o) => (
              <tr key={`${o.order}-${o.asset}-${o.serial}`}>
                <td>
                  <a href={`#/companies/${companyId}/purchase-orders?view=${o.order}`}>{o.number}</a> <span className="tag">On Order</span>
                </td>
                <td>{dmy(o.date)}</td>
                <td>{o.serial}</td>
                <td className="num nowrap">
                  {trim(o.qty)} {o.unit_name}
                </td>
                <td>
                  <a href={`#/companies/${companyId}/fixed-assets?form=${o.asset}`}>{o.asset_label}</a>
                </td>
                <td className="small" colSpan={3}>
                  Not counted until its bill of entry or bill is submitted.
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {rows.length === 0 ? (
        <p className="small">
          None yet. Each bill of entry line (an imported machine) or Indian purchase bill line picked under "EPCG Licence · S.No" will show here with its fixed asset and the
          duty actually saved; the obligation then follows that duty (6 × it, or 6 × 75% for an Indian machine) instead of the licence's figure.
        </p>
      ) : (
        <table className="grid">
          <thead>
            <tr>
              <th>Entry</th>
              <th>Date</th>
              <th>S.No</th>
              <th className="num">Qty</th>
              <th>Fixed Asset</th>
              <th>Bought</th>
              <th className="num">Duty Saved ₹</th>
              <th className="num">Obligation ₹</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((m) => (
              <tr key={`${m.key}-${m.line}`}>
                <td>
                  <a href={`#/companies/${companyId}/${m.link}`}>
                    {m.number}
                  </a>
                  <span className="small"> {m.ref}</span>
                </td>
                <td>{dmy(m.date)}</td>
                <td>{m.serial}</td>
                <td className="num nowrap">
                  {trim(m.qty)} {m.unit_name}
                </td>
                <td>{m.asset ? <a href={`#/companies/${companyId}/fixed-assets?form=${m.asset}`}>{m.asset_label}</a> : ""}</td>
                <td>{m.kind_label}</td>
                <td className="num">{money(m.duty_saved)}</td>
                <td className="num">
                  {money(m.obligation)}
                  <span className="small"> {m.times}</span>
                </td>
              </tr>
            ))}
            <tr className="total">
              <td colSpan={6}>Total</td>
              <td className="num">{money(String(total("duty_saved")))}</td>
              <td className="num">{money(String(total("obligation")))}</td>
            </tr>
          </tbody>
        </table>
      )}
    </Section>
  );
}

type Cert = { extended_till: string; certificate_from: string; certificate_date: string; sent_on: string };
const certOf = (m: Machine): Cert => ({
  extended_till: m.extended_till ?? "",
  certificate_from: m.certificate_from,
  certificate_date: m.certificate_date ?? "",
  sent_on: m.sent_on ?? "",
});

/** "Installation Certificate" (preview 5): one row per machine, due 6 months from its bill of entry or
 * bill; an Owner types the rest and saves them with "Save Certificates". */
function InstallBox({ lic, readOnly, onSaved }: { lic: Licence; readOnly: boolean; onSaved: (l: Licence) => void }) {
  const rows = lic.machines ?? [];
  const [certs, setCerts] = useState<Cert[]>(rows.map(certOf));
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  useEffect(() => setCerts((lic.machines ?? []).map(certOf)), [lic]);
  const change = (i: number, patch: Partial<Cert>) => {
    setDone(false);
    setCerts((all) => all.map((c, n) => (n === i ? { ...c, ...patch } : c)));
  };
  const save = async () => {
    setError("");
    setBusy(true);
    try {
      const body = rows.map((m, i) => ({
        key: m.key,
        line: m.line,
        extended_till: certs[i].extended_till || null,
        certificate_from: certs[i].certificate_from,
        certificate_date: certs[i].certificate_date || null,
        sent_on: certs[i].sent_on || null,
      }));
      onSaved(await api<Licence>(`v1/epcg-licences/${lic.id}/installations/`, body, "PATCH"));
      setDone(true);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const today = new Date().toISOString().slice(0, 10);
  return (
    <Section title="Installation Certificate">
      {rows.length === 0 ? (
        <p className="small">Due 6 months from each import (DGFT may give 12 months more). Each machine will show here with its due date once it is bought under the licence.</p>
      ) : (
        <>
          <p className="small">One row per machine, due 6 months from its bill of entry or bill (DGFT may extend it). The bell reminds the Owners 30 and 7 days before it is due while the certificate date is blank.</p>
          <table className="grid">
            <thead>
              <tr>
                <th>Entry · Fixed Asset</th>
                <th>Bought On</th>
                <th>Due By</th>
                <th>Extended Till</th>
                <th>Certificate From</th>
                <th>Certificate Date</th>
                <th>Sent To DGFT</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m, i) => {
                const c = certs[i] ?? certOf(m);
                const late = !c.certificate_date && m.install_till && m.install_till < today;
                return (
                  <tr key={`${m.key}-${m.line}`}>
                    <td>
                      {m.number} · {m.asset_label}
                    </td>
                    <td>{dmy(m.date)}</td>
                    <td className={late ? "error" : undefined}>{dmy(m.install_due)}</td>
                    {readOnly ? (
                      <>
                        <td>{dmy(c.extended_till)}</td>
                        <td>{c.certificate_from}</td>
                        <td>{dmy(c.certificate_date)}</td>
                        <td>{dmy(c.sent_on)}</td>
                      </>
                    ) : (
                      <>
                        <td>
                          <input type="date" value={c.extended_till} onChange={(e) => change(i, { extended_till: e.target.value })} aria-label="Extended till" />
                        </td>
                        <td>
                          <input value={c.certificate_from} maxLength={120} placeholder="Chartered Engineer" onChange={(e) => change(i, { certificate_from: e.target.value })} aria-label="Certificate from" />
                        </td>
                        <td>
                          <input type="date" value={c.certificate_date} onChange={(e) => change(i, { certificate_date: e.target.value })} aria-label="Certificate date" />
                        </td>
                        <td>
                          <input type="date" value={c.sent_on} onChange={(e) => change(i, { sent_on: e.target.value })} aria-label="Sent to DGFT" />
                        </td>
                      </>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <ErrorNote error={error} />
          {!readOnly && (
            <p>
              <button type="button" disabled={busy} onClick={save}>
                Save Certificates
              </button>{" "}
              {done && <span className="small ok-note">Saved</span>}
            </p>
          )}
        </>
      )}
    </Section>
  );
}
