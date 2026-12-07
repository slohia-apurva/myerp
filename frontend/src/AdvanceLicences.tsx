import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { Attachments } from "./Attachments";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { money } from "./Companies";
import { closeThisTab } from "./Create";
import { ErrorNote, useOpenParam } from "./ErrorNote";
import { usePrintMenu } from "./Exchange";
import { useItemSearch } from "./ItemSearch";
import { useKept } from "./Keep";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { useOnReturn } from "./Refresh";
import { unitLabel, useUnits } from "./Units";

/** Entry › Purchase › Advance Licences (Sidharth, 2026-12-07, previews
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
const WHAT = [
  { value: "import", label: "Import Valid Till" },
  { value: "export", label: "Export Obligation Till" },
];
const dmy = (iso: string | null | undefined) =>
  iso ? iso.split("-").reverse().join("-") : "";
const pct = (share: string | undefined) =>
  `${Math.round(Number(share ?? 0) * 100)}%`;
const qty = (v: string | undefined) =>
  v === undefined
    ? ""
    : Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const days = (n: number) =>
  n < 0
    ? `ended ${-n} day${n === -1 ? "" : "s"} ago`
    : `${n} day${n === 1 ? "" : "s"} left`;
const pageHash = (company: number, query = "") =>
  `#/companies/${company}/advance-licences${query}`;
/** The day before the same date `months` later: 15-07-2026 + 12 months is 14-07-2027. */
function monthsOn(iso: string, months: number): string {
  if (!iso) return "";
  const [y, m, d] = iso.split("-").map(Number);
  const end = new Date(Date.UTC(y, m - 1 + months, d - 1));
  return end.toISOString().slice(0, 10);
}

/** `?form=new` or `?form=<id>`: this tab shows, adds or changes one licence. */
export function AdvanceLicencesPage({
  companyId,
  session,
  companyName,
}: {
  companyId: number;
  session: SignedIn;
  companyName: string;
}) {
  const form = hashParam("form");
  if (form)
    return (
      <LicenceTab
        companyId={companyId}
        form={form}
        owner={session.user.is_owner}
      />
    );
  return (
    <LicenceList
      companyId={companyId}
      owner={session.user.is_owner}
      companyName={companyName}
    />
  );
}

function LicenceList(props: {
  companyId: number;
  owner: boolean;
  companyName: string;
}) {
  const { companyId } = props;
  const [closed, setClosed] = useKept("AdvanceLicences.closed", false);
  const [selectedId, setSelected] = useKept<number | null>(
    "AdvanceLicences.selectedId",
    null,
  );
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<unknown>("");
  const reload = useCallback(
    () =>
      api<Listing>(
        `v1/companies/${companyId}/advance-licences/${closed ? "?closed=1" : ""}`,
      ).then((d) => {
        setData(d);
        setError("");
      }, setError),
    [companyId, closed],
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
  const printing = usePrintMenu({ title, scope: props.companyName });
  const rows = data?.rows ?? [];
  const selected = rows.find((r) => r.id === selectedId) ?? null;
  const t = data?.totals;
  const cur =
    t?.currencies.length === 1
      ? t.currencies[0]
      : (t?.currencies.join("/") ?? "");
  const open = (id: number | string) =>
    openTab(pageHash(companyId, `?form=${id}`));
  return (
    <section className="page">
      <PageHeader
        title={title}
        sub={`${props.companyName}: what each licence still lets you import duty free, what you still have to export, and by when.`}
        actions={
          <>
            {printing.menu(printing.items)}
            {props.owner && (
              <button onClick={() => open("new")}>+ New Licence</button>
            )}
          </>
        }
      />
      {printing.panel}
      <ErrorNote error={error} />
      {t && (
        <div className="stats">
          <div className="stat">
            <span className="stat-label">Open Licences</span>
            <span className="stat-value">{t.open}</span>
            <span className="stat-note">
              {t.closing ? `${t.closing} waiting for the closing letter` : " "}
            </span>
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
            <span
              className={`stat-value${Number(t.at_risk) > 0 ? " warn" : ""}`}
            >
              ₹{money(t.at_risk)}
            </span>
            <span className="stat-note">
              saved duty not yet covered by exports
            </span>
          </div>
        </div>
      )}
      <Section title="Show">
        <div className="row report-filters narrow no-print">
          <label className="report-tick">
            <input
              type="checkbox"
              checked={closed}
              onChange={(e) => setClosed(e.target.checked)}
            />{" "}
            Show Closed
          </label>
        </div>
      </Section>
      <div className="side-layout">
        <div className="side-main">
          {data && rows.length === 0 ? (
            <p className="small">
              No {closed ? "" : "open "}advance licences yet.
              {props.owner
                ? ' Click "+ New Licence" and type one in from the DGFT copy.'
                : ""}
            </p>
          ) : (
            <table className="pick">
              <thead>
                <tr>
                  <th>Licence No</th>
                  <th>Licence Date</th>
                  <th>Port</th>
                  <th className="num">Imports Used</th>
                  <th className="num">Export Done</th>
                  <th>Import Valid Till</th>
                  <th>Export Obligation Till</th>
                  <th className="num">Duty Saved ₹</th>
                  <th className="num">Duty At Risk ₹</th>
                  <th>Status</th>
                  <th className="no-print" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr
                    key={r.id}
                    className={selectedId === r.id ? "selected" : undefined}
                    onClick={() => setSelected(r.id)}
                    onDoubleClick={() => open(r.id)}
                  >
                    <td>{r.number}</td>
                    <td>{dmy(r.licence_date)}</td>
                    <td>{r.port_code}</td>
                    <td className="num">{pct(r.used_share)}</td>
                    <td className="num">{pct(r.done_share)}</td>
                    <td>
                      {dmy(r.import_valid_till)}
                      {r.stage === "open" && (
                        <div className="small">{days(r.import_days_left)}</div>
                      )}
                    </td>
                    <td>
                      <span
                        className={
                          r.export_days_left <= 90 && r.status === "open"
                            ? "error"
                            : undefined
                        }
                      >
                        {dmy(r.export_valid_till)}
                      </span>
                      {r.status === "open" && r.stage !== "export_done" && (
                        <div className="small">{days(r.export_days_left)}</div>
                      )}
                    </td>
                    <td className="num">{money(r.duty_saved)}</td>
                    <td className="num">{money(r.at_risk)}</td>
                    <td>
                      <span className="pill">{r.stage_label}</span>
                    </td>
                    <td className="no-print">
                      <button
                        type="button"
                        className="link"
                        onClick={() => open(r.id)}
                      >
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
          <SidePanel title="Licence Summary">
            {selected ? (
              <Facts l={selected} />
            ) : (
              <p className="small">Click a row to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="Reminders">
            <p className="small">
              A bell notice and a mail go to the Owners 90, 30 and 7 days before
              "Import Valid Till" and "Export Obligation Till" of an open
              licence.
            </p>
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog
              company={companyId}
              type="advance_licence"
              id={selected?.id}
              stamp={JSON.stringify(selected ?? rows.length)}
            />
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
        [
          "Imports Used",
          `${l.currency} ${money(l.used_fc)} of ${money(l.allowed_fc)} (${pct(l.used_share)})`,
        ],
        [
          "Export Done",
          `${l.currency} ${money(l.done_fc)} of ${money(l.due_fc)} (${pct(l.done_share)})`,
        ],
        ["Duty Saved So Far", `₹${money(l.duty_saved)}`],
        [
          "Import Window",
          `${dmy(l.import_valid_till)}, ${days(l.import_days_left)}`,
        ],
        [
          "Export Time",
          `${dmy(l.export_valid_till)}, ${days(l.export_days_left)}`,
        ],
        ["Duty At Risk", `₹${money(l.at_risk)} + interest`],
      ]}
    />
  );
}

function LicenceTab(props: {
  companyId: number;
  form: string;
  owner: boolean;
}) {
  const [lic, setLic] = useState<Licence | null>(null);
  const [error, setError] = useState<unknown>("");
  const isNew = props.form === "new";
  useEffect(() => {
    if (!isNew)
      api<Licence>(`v1/advance-licences/${props.form}/`).then(setLic, setError);
  }, [props.form, isNew]);
  const finish = () =>
    closeThisTab(() => {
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
  return (
    <LicenceForm
      companyId={props.companyId}
      lic={lic}
      readOnly={!props.owner}
      onSaved={setLic}
      onDone={finish}
    />
  );
}

/** A saved line as typed: 50000, not 50000.000000. */
const typed = (ln: Line): Line => ({ ...ln, qty: String(Number(ln.qty)) });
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

function LicenceForm(props: {
  companyId: number;
  lic: Licence | null;
  readOnly: boolean;
  onSaved: (l: Licence) => void;
  onDone: () => void;
}) {
  const l = props.lic;
  const { units } = useUnits();
  const [number, setNumber] = useState(l?.number ?? "");
  const [licenceDate, setLicenceDate] = useState(l?.licence_date ?? "");
  const [issuedBy, setIssuedBy] = useState(l?.issued_by ?? "");
  const [fileNo, setFileNo] = useState(l?.file_no ?? "");
  const [port, setPort] = useState(l?.port_code ?? "");
  const [norms, setNorms] = useState(l?.norms ?? "");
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
  const [extensions, setExtensions] = useState<Extension[]>(
    l?.extensions ?? [],
  );
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const [files, setFiles] = useState(0);
  const lineItems = [...imports, ...exports].flatMap((ln) =>
    ln.items.map((i) => i.id),
  );
  const { items, onType } = useItemSearch<LineItem>("v1/items/", lineItems);

  const changeDate = (v: string) => {
    // The usual periods (12 months to import, 18 to export) fill in until typed over.
    if (!importTill || importTill === monthsOn(licenceDate, 12))
      setImportTill(monthsOn(v, 12));
    if (!exportTill || exportTill === monthsOn(licenceDate, 18))
      setExportTill(monthsOn(v, 18));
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
    const body = {
      number,
      licence_date: licenceDate || null,
      issued_by: issuedBy,
      file_no: fileNo,
      port_code: port,
      norms,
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
      imports: imports.map(line),
      exports: exports.map(line),
      extensions,
    };
    try {
      const saved = l
        ? await api<Licence>(`v1/advance-licences/${l.id}/`, body, "PATCH")
        : await api<Licence>(
            `v1/companies/${props.companyId}/advance-licences/`,
            body,
          );
      props.onSaved(saved);
      props.onDone();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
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
    const change = (i: number, patch: Partial<Line>) =>
      set((all) => all.map((r, n) => (n === i ? { ...r, ...patch } : r)));
    const word = kind === "imports" ? "CIF" : "FOB";
    return (
      <>
        <table className="grid">
          <thead>
            <tr>
              <th>S.No</th>
              <th>
                {kind === "imports" ? "Item On Licence" : "Item To Export"}
              </th>
              <th>HSN</th>
              <th className="num">Qty</th>
              <th>Unit</th>
              <th className="num">
                {word} {currency}
              </th>
              <th className="num">{word} ₹</th>
              {l && (
                <th className="num">
                  {kind === "imports" ? "Used So Far" : "Exported So Far"}
                </th>
              )}
              {l && (
                <th className="num">
                  {kind === "imports" ? "Balance" : "Still To Export"}
                </th>
              )}
              {!props.readOnly && <th />}
            </tr>
          </thead>
          <tbody>
            {rows.map((ln, i) => [
              <tr key={`${ln.id ?? `new-${i}`}-line`}>
                <td>
                  <input
                    required
                    inputMode="numeric"
                    style={{ width: "4em" }}
                    value={ln.serial}
                    onChange={(e) => change(i, { serial: e.target.value })}
                    aria-label="S.No"
                  />
                </td>
                <td>
                  <input
                    required
                    value={ln.description}
                    maxLength={200}
                    style={{ minWidth: "14em" }}
                    onChange={(e) => change(i, { description: e.target.value })}
                    aria-label="Item on licence"
                  />
                </td>
                <td>
                  <input
                    value={ln.hsn}
                    maxLength={8}
                    inputMode="numeric"
                    style={{ width: "7em" }}
                    onChange={(e) => change(i, { hsn: e.target.value })}
                    aria-label="HSN"
                  />
                </td>
                <td className="num">
                  <input
                    required
                    inputMode="decimal"
                    value={ln.qty}
                    onChange={(e) => change(i, { qty: e.target.value })}
                    aria-label="Qty"
                  />
                </td>
                <td>
                  <Combobox
                    ariaLabel="Unit"
                    required
                    value={String(ln.unit)}
                    onChange={(v) => change(i, { unit: v })}
                    options={unitOptions}
                  />
                </td>
                <td className="num">
                  <input
                    required
                    inputMode="decimal"
                    value={ln.value_fc}
                    onChange={(e) => change(i, { value_fc: e.target.value })}
                    aria-label={`${word} ${currency}`}
                  />
                </td>
                <td className="num">
                  <input
                    required
                    inputMode="decimal"
                    value={ln.value_inr}
                    onChange={(e) => change(i, { value_inr: e.target.value })}
                    aria-label={`${word} rupees`}
                  />
                </td>
                {l && (
                  <td className="num">
                    {ln.id
                      ? `${qty(kind === "imports" ? ln.used_qty : ln.done_qty)} ${ln.unit_name ?? ""}`
                      : ""}
                    {ln.id && (
                      <div className="small">
                        {currency}{" "}
                        {money(
                          (kind === "imports" ? ln.used_fc : ln.done_fc) ?? "0",
                        )}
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
                    <button
                      type="button"
                      className="link danger"
                      onClick={() =>
                        set((all) => all.filter((_, n) => n !== i))
                      }
                    >
                      Remove
                    </button>
                  </td>
                )}
              </tr>,
              <tr key={`${ln.id ?? `new-${i}`}-items`}>
                <td />
                <td colSpan={6 + (l ? 2 : 0) + (props.readOnly ? 0 : 1)}>
                  <span className="fact-label">Our Items</span>{" "}
                  {ln.items.map((it) => (
                    <span key={it.id} className="pill">
                      {it.item_number} {it.name}
                      {!props.readOnly && (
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
                          ×
                        </button>
                      )}
                    </span>
                  ))}
                  {!props.readOnly && (
                    <span
                      style={{
                        display: "inline-block",
                        width: "22em",
                        verticalAlign: "middle",
                      }}
                    >
                      <Combobox
                        ariaLabel="Add our item"
                        placeholder="Add an item…"
                        value=""
                        onType={onType}
                        options={itemOptions.filter(
                          (o) =>
                            !ln.items.some((x) => String(x.id) === o.value),
                        )}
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
                    </span>
                  )}
                  {props.readOnly && ln.items.length === 0 && (
                    <span className="small">none linked</span>
                  )}
                </td>
              </tr>,
            ])}
          </tbody>
        </table>
        {!props.readOnly && (
          <p>
            <button
              type="button"
              className="link"
              onClick={() =>
                set((all) => [
                  ...all,
                  blankLine(
                    Math.max(0, ...all.map((r) => Number(r.serial) || 0)) + 1,
                  ),
                ])
              }
            >
              + Add Line
            </button>
          </p>
        )}
      </>
    );
  };

  const changeExt = (i: number, patch: Partial<Extension>) =>
    setExtensions((all) =>
      all.map((x, n) => (n === i ? { ...x, ...patch } : x)),
    );

  return (
    <FormPage
      title={l ? `Advance Licence ${l.number}` : "New Advance Licence"}
      sub={
        l
          ? `Entry › Purchase › Advance Licences · ${l.stage_label}`
          : "Type it in from the DGFT copy"
      }
      formId="licence-form"
      onSubmit={save}
      onCancel={props.onDone}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      switches={
        <label className="check">
          <input
            type="checkbox"
            checked={actualUser}
            onChange={(e) => setActualUser(e.target.checked)}
          />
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
                Duty At Risk: the duty saved for the share of exports still not
                made. It is what customs would ask back, with interest, if the
                exports were never made. Shown, never posted.
              </p>
            </>
          )}
          <p className="small">
            Bills of entry under this licence use up "Imports Allowed". Exports
            will count towards the "Export Obligation" once export invoices are
            in Sales. Only an Owner can change a licence.
          </p>
        </>
      }
      activity={
        l ? (
          <ChangeLog
            company={props.companyId}
            type="advance_licence"
            id={l.id}
            stamp={JSON.stringify(l) + files}
          />
        ) : undefined
      }
    >
      <Section title="Licence">
        <p className="small">
          <span className="req-star">*</span> Required
        </p>
        <div className="item-fields">
          <label>
            <span className="req">Licence No</span>
            <input
              required
              autoFocus
              maxLength={12}
              inputMode="numeric"
              value={number}
              onChange={(e) => setNumber(e.target.value)}
            />
            <span className="small">The 10 digits on the licence</span>
          </label>
          <label>
            <span className="req">Licence Date</span>
            <input
              type="date"
              required
              value={licenceDate}
              onChange={(e) => changeDate(e.target.value)}
            />
          </label>
          <label>
            Issued By
            <input
              value={issuedBy}
              maxLength={80}
              placeholder="DGFT Kolkata"
              onChange={(e) => setIssuedBy(e.target.value)}
            />
          </label>
          <label>
            File No
            <input
              value={fileNo}
              maxLength={60}
              onChange={(e) => setFileNo(e.target.value)}
            />
          </label>
          <label>
            <span className="req">Port of Registration</span>
            <input
              required
              value={port}
              maxLength={6}
              placeholder="INCCU1"
              onChange={(e) => setPort(e.target.value.toUpperCase())}
            />
            <span className="small">
              Bills of entry under the licence are filed at this port
            </span>
          </label>
          <label>
            Norms
            <input
              value={norms}
              maxLength={80}
              placeholder='SION number, or "Own ratio"'
              onChange={(e) => setNorms(e.target.value)}
            />
          </label>
          <label>
            <span className="req">Currency</span>
            <input
              required
              value={currency}
              maxLength={3}
              onChange={(e) => setCurrency(e.target.value.toUpperCase())}
            />
          </label>
          <label>
            <span className="req">Import Valid Till</span>
            <input
              type="date"
              required
              value={importTill}
              min={licenceDate}
              onChange={(e) => setImportTill(e.target.value)}
            />
            <span className="small">
              12 months from the licence date
              {l && l.import_valid_till !== l.import_till
                ? `; extended to ${dmy(l.import_valid_till)}`
                : ""}
            </span>
          </label>
          <label>
            <span className="req">Export Obligation Till</span>
            <input
              type="date"
              required
              value={exportTill}
              min={importTill}
              onChange={(e) => setExportTill(e.target.value)}
            />
            <span className="small">
              18 months from the licence date
              {l && l.export_valid_till !== l.export_till
                ? `; extended to ${dmy(l.export_valid_till)}`
                : ""}
            </span>
          </label>
          <label>
            Bond / Bank Guarantee
            <input
              value={bond}
              maxLength={120}
              onChange={(e) => setBond(e.target.value)}
            />
          </label>
          <label>
            Duty Saved Limit ₹
            <input
              inputMode="decimal"
              value={limit}
              onChange={(e) => setLimit(e.target.value)}
            />
            <span className="small">As on the licence, if given</span>
          </label>
          <label>
            Notes
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
        </div>
      </Section>
      <Section title="Imports Allowed">
        <p className="small">
          Each import item on the licence, by its S.No, and the items of ours it
          covers. Bills of entry under the licence use these up.
        </p>
        {lineTable("imports")}
      </Section>
      <Section title="Export Obligation">
        <p className="small">
          Each export item on the licence, by its S.No. Export invoices will
          count towards it once they are in Sales.
        </p>
        {lineTable("exports")}
      </Section>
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
                    <input
                      type="date"
                      required
                      value={x.date}
                      onChange={(e) => changeExt(i, { date: e.target.value })}
                      aria-label="Date"
                    />
                  </td>
                  <td>
                    <Combobox
                      ariaLabel="What"
                      value={x.what}
                      onChange={(v) => changeExt(i, { what: v || "export" })}
                      options={WHAT}
                    />
                  </td>
                  <td>
                    <input
                      value={x.letter_no}
                      maxLength={60}
                      onChange={(e) =>
                        changeExt(i, { letter_no: e.target.value })
                      }
                      aria-label="DGFT letter"
                    />
                  </td>
                  <td>
                    <input
                      type="date"
                      required
                      value={x.new_date}
                      onChange={(e) =>
                        changeExt(i, { new_date: e.target.value })
                      }
                      aria-label="New date"
                    />
                  </td>
                  <td>
                    <input
                      value={x.notes}
                      maxLength={200}
                      onChange={(e) => changeExt(i, { notes: e.target.value })}
                      aria-label="Notes"
                    />
                  </td>
                  {!props.readOnly && (
                    <td>
                      <button
                        type="button"
                        className="link danger"
                        onClick={() =>
                          setExtensions((all) => all.filter((_, n) => n !== i))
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
            <Combobox
              ariaLabel="Status"
              value={status}
              onChange={(v) => setStatus(v || "open")}
              options={STATUSES}
            />
            <span className="small">
              "Imports Done" and "Export Done" show by themselves while it is
              open
            </span>
          </label>
          {(status === "closing_applied" || status === "closed") && (
            <>
              <label>
                <span className="req">Closing Applied On</span>
                <input
                  type="date"
                  required={status === "closing_applied"}
                  value={appliedOn}
                  onChange={(e) => setAppliedOn(e.target.value)}
                />
                <span className="small">The EODC application</span>
              </label>
              <label>
                Closing File No
                <input
                  value={closingFile}
                  maxLength={60}
                  onChange={(e) => setClosingFile(e.target.value)}
                />
              </label>
            </>
          )}
          {status === "closed" && (
            <>
              <label>
                <span className="req">Closed On</span>
                <input
                  type="date"
                  required
                  value={closedOn}
                  onChange={(e) => setClosedOn(e.target.value)}
                />
                <span className="small">
                  The date of the closing letter (EODC)
                </span>
              </label>
              <label>
                Closing Letter No
                <input
                  value={letterNo}
                  maxLength={60}
                  onChange={(e) => setLetterNo(e.target.value)}
                />
              </label>
            </>
          )}
        </div>
      </Section>
      {l ? (
        <Attachments
          type="advance_licence"
          id={l.id}
          onChange={() => setFiles((n) => n + 1)}
        />
      ) : (
        <Section title="Attachments">
          <p className="small">
            Save the licence first, then add its copy, the bond and DGFT letters
            here.
          </p>
        </Section>
      )}
    </FormPage>
  );
}
