import { FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { announceCreated, announceSaved, closeOrStay, useCreated, useNewName } from "./Create";
import { api, type SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { useOpenParam } from "./ErrorNote";
import { useExchange } from "./Exchange";
import { Cells, useColumns, type Column } from "./Columns";
import { ActionCells, ActionHeads } from "./RowActions";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { ColumnSearch } from "./ColumnSearch";
import { useOnReturn } from "./Refresh";
import { useKept } from "./Keep";

/** Masters > ImExp > Export Declarations (Sidharth, 2026-12-17, previews
 * mockups/export-docs/8-9): our own wording, written once, with blanks such as
 * {invoice_no} filled from the invoice. "Print With" says when it prints from an
 * export invoice ("Print ▾ › Declarations"); a customer's Export box ticks the
 * ones that buyer asks for. One list for every company; disabled, never deleted. */
export type Declaration = {
  id: number;
  name: string;
  addressed_to: string;
  print_with: string;
  countries: string;
  text: string;
  items_table: string;
  signed_by: string;
  copies: number;
  is_active: boolean;
};
type Blank = { name: string; means: string };

// Keep in step with core.models.ExportDeclaration.
export const ADDRESSED = [
  { value: "customs", label: "Customs" },
  { value: "buyer", label: "Buyer" },
  { value: "both", label: "Buyer / Customs" },
];
export const PRINT_WITH = [
  { value: "always", label: "Every export invoice" },
  { value: "asked", label: "When the customer asks" },
  { value: "factory", label: "When factory stuffed" },
  { value: "licence", label: "When a line is under a licence" },
  { value: "countries", label: "For chosen countries" },
];
const TABLES = [
  { value: "none", label: "No items table" },
  { value: "items", label: "Description, HS Code, Qty" },
  { value: "batches", label: "Description, HS Code, Qty, Batch" },
];
const SIGNED_BY = [
  { value: "signer", label: "Authorised Signatory (person who prints)" },
  { value: "blank", label: "Authorised Signatory (name left blank)" },
];
const labelOf = (list: { value: string; label: string }[], v: string) => list.find((x) => x.value === v)?.label ?? v;
const printWithText = (d: Declaration) =>
  d.print_with === "countries" ? `${labelOf(PRINT_WITH, d.print_with)}: ${d.countries.split("\n").join(", ")}` : labelOf(PRINT_WITH, d.print_with);

export function useDeclarations() {
  const [rows, setRows] = useState<Declaration[]>([]);
  const [blanks, setBlanks] = useState<Blank[]>([]);
  // refresh returns the request, so "Create …" can wait for the new record.
  const refresh = useCallback(
    () =>
      api<{ declarations: Declaration[]; blanks: Blank[] }>("v1/export-declarations/").then((r) => {
        setRows(r.declarations);
        setBlanks(r.blanks);
      }),
    [],
  );
  const reload = useCallback(() => {
    refresh();
  }, [refresh]);
  useEffect(reload, [reload]);
  useOnReturn(reload);
  return { rows, blanks, reload, refresh };
}

const COLUMNS: Column<Declaration>[] = [
  {
    key: "name",
    label: "Name",
    fixed: true,
    cell: (d) => (
      <>
        {d.name}
        {!d.is_active && <span className="pill">Disabled</span>}
      </>
    ),
  },
  { key: "addressed_to", label: "Addressed To", standard: true, cell: (d) => labelOf(ADDRESSED, d.addressed_to) },
  { key: "print_with", label: "Print With", standard: true, cell: (d) => printWithText(d) },
  { key: "copies", label: "Copies", num: true, cell: (d) => d.copies },
];

export function ExportDeclarationsPage({ session }: { session: SignedIn }) {
  const canEdit = session.permissions.includes("masters.edit");
  const data = useDeclarations();
  const form = hashParam("form");
  if (form) return <DeclarationFormTab form={form} canEdit={canEdit} />;
  return <DeclarationList session={session} canEdit={canEdit} rows={data.rows} reload={data.reload} />;
}

function DeclarationList(props: { session: SignedIn; canEdit: boolean; rows: Declaration[]; reload: () => void }) {
  const { rows, canEdit, reload } = props;
  const [selectedId, setSelected] = useKept<number | null>("ExportDeclarations.selectedId", null);
  useCreated("export_declaration_saved", (c) => {
    reload();
    setSelected(c.id);
  });
  const startName = useNewName();
  useEffect(() => {
    if (startName && canEdit) window.location.hash = `#/export-declarations?form=new&new=${encodeURIComponent(startName)}`;
  }, [startName, canEdit]);
  const columns = useColumns("export-declarations", COLUMNS, { sort: false });
  const io = useExchange({ master: "export-declarations", noun: "export declarations", session: props.session, onImported: reload, extra: [columns.item] });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (openId && rows.some((d) => d.id === openId)) {
      setSelected(openId);
      opened();
    }
  }, [openId, rows, opened]);
  const selected = rows.find((d) => d.id === selectedId) ?? null;
  const edit = (what: number | string) => openTab(`#/export-declarations?form=${what}`);
  return (
    <section className="page">
      <PageHeader
        title="Export Declarations"
        sub='Your own wording, kept once and printed from export invoices ("Print ▾ › Declarations"), one per page on the letterhead. One list for every company.'
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => edit("new")}>+ Add Declaration</button>}
          </>
        }
      />
      {io.panel}
      {columns.panel}
      <div className="side-layout">
        <div className="side-main">
          <table className="pick">
            <thead>
              <ColumnSearch key={columns.shown.map((c) => c.key).join(",")} />
              <tr>
                {columns.shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined}>
                    {c.label}
                  </th>
                ))}
                <ActionHeads />
              </tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr
                  key={d.id}
                  data-id={d.id}
                  className={`${d.is_active ? "" : "off"}${selectedId === d.id ? " selected" : ""}`}
                  onClick={() => setSelected(d.id)}
                  onDoubleClick={() => edit(d.id)}
                >
                  <Cells shown={columns.shown} row={d} />
                  <ActionCells canEdit={canEdit} onOpen={() => edit(d.id)} onDuplicate={() => edit(`copy-${d.id}`)} />
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length + 2} className="small">
                    No declarations yet. Click "+ Add Declaration" and type your wording.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="side-col">
          <SidePanel title="Declaration Details">
            {selected ? (
              <>
                <SideRows
                  rows={[
                    ["Name", selected.name],
                    ["Addressed To", labelOf(ADDRESSED, selected.addressed_to)],
                    ["Print With", printWithText(selected)],
                    ["Items Table", labelOf(TABLES, selected.items_table)],
                    ["Signed By", labelOf(SIGNED_BY, selected.signed_by)],
                    ["Copies", String(selected.copies)],
                    ["Disabled", selected.is_active ? "No" : "Yes"],
                  ]}
                />
                <p className="small" style={{ whiteSpace: "pre-wrap" }}>
                  {selected.text}
                </p>
              </>
            ) : (
              <p className="small">Click a row to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="On The Customer">
            <p className="small">
              Tick the ones a buyer asks for in that customer's "Export" box (Parties). Those print for that buyer whatever their "Print With"; "Every export invoice" ones print always, and the
              others when their rule fits.
            </p>
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog type="export_declaration" id={selected?.id} stamp={JSON.stringify(selected ?? rows.length)} />
          </SidePanel>
        </div>
      </div>
    </section>
  );
}

function DeclarationFormTab(props: { form: string; canEdit: boolean }) {
  const copy = props.form.startsWith("copy-");
  const key = Number(props.form.replace("copy-", ""));
  const [loaded, setLoaded] = useState(false);
  const [rows, setRows] = useState<Declaration[]>([]);
  const [blanks, setBlanks] = useState<Blank[]>([]);
  useEffect(() => {
    api<{ declarations: Declaration[]; blanks: Blank[] }>("v1/export-declarations/").then((r) => {
      setRows(r.declarations);
      setBlanks(r.blanks);
      setLoaded(true);
    });
  }, [props.form]);
  const startName = useNewName();
  const target = props.form === "new" ? null : (rows.find((d) => d.id === key) ?? null);
  const toList = () => {
    window.location.hash = "#/export-declarations";
  };
  const finish = (saved?: { id: number; name: string }) => {
    if (saved) announceSaved("export_declaration_saved", saved);
    closeOrStay(saved, toList);
  };
  const editing = props.form !== "new" && !copy;
  const readOnly = !props.canEdit;
  const title = props.form === "new" ? "Add Declaration" : copy ? "Duplicate Declaration" : readOnly ? "View Declaration" : "Edit Declaration";
  if (!loaded)
    return (
      <section className="page">
        <PageHeader title={title} />
      </section>
    );
  if (props.form !== "new" && target === null)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">That declaration was not found.</p>
      </section>
    );
  if (readOnly && !editing)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">You may only view export declarations.</p>
      </section>
    );
  return (
    <DeclarationForm
      key={props.form}
      title={title}
      record={editing ? target : null}
      copyOf={copy ? target : null}
      startName={props.form === "new" ? (startName ?? undefined) : undefined}
      blanks={blanks}
      readOnly={readOnly}
      onDone={finish}
      onCancel={() => finish()}
    />
  );
}

function DeclarationForm(props: {
  title: string;
  record: Declaration | null;
  copyOf: Declaration | null;
  startName?: string;
  blanks: Blank[];
  readOnly?: boolean;
  onDone: (saved?: { id: number; name: string }) => void;
  onCancel: () => void;
}) {
  const r = props.record;
  const from = r ?? props.copyOf;
  const [name, setName] = useState(props.startName ?? (props.copyOf ? `${props.copyOf.name} (copy)` : (r?.name ?? "")));
  const [addressed, setAddressed] = useState(from?.addressed_to ?? "customs");
  const [printWith, setPrintWith] = useState(from?.print_with ?? "asked");
  const [countries, setCountries] = useState(from?.countries ?? "");
  const [text, setText] = useState(from?.text ?? "");
  const [table, setTable] = useState(from?.items_table ?? "items");
  const [signedBy, setSignedBy] = useState(from?.signed_by ?? "signer");
  const [copies, setCopies] = useState(String(from?.copies ?? 1));
  const [disabled, setDisabled] = useState(r ? !r.is_active : false);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const box = useRef<HTMLTextAreaElement>(null);

  /** Puts a blank where the cursor is in the text. */
  const putBlank = (b: string) => {
    const el = box.current;
    const word = `{${b}}`;
    if (!el) return setText((t) => t + word);
    const start = el.selectionStart ?? text.length;
    const end = el.selectionEnd ?? start;
    setText(text.slice(0, start) + word + text.slice(end));
    requestAnimationFrame(() => {
      el.focus();
      el.selectionStart = el.selectionEnd = start + word.length;
    });
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    const body = {
      name,
      addressed_to: addressed,
      print_with: printWith,
      countries: printWith === "countries" ? countries : "",
      text,
      items_table: table,
      signed_by: signedBy,
      copies: Number(copies) || 1,
      ...(r ? { is_active: !disabled } : {}),
    };
    try {
      if (r) {
        await api(`v1/export-declarations/${r.id}/`, body, "PATCH");
        props.onDone({ id: r.id, name });
      } else {
        const made = await api<{ id: number; name: string }>("v1/export-declarations/", body);
        announceCreated("export_declaration", made);
        props.onDone(made);
      }
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  return (
    <FormPage
      title={props.title}
      sub={r ? r.name : undefined}
      formId="export-declaration-form"
      onSubmit={save}
      onCancel={props.onCancel}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      disabled={r ? { value: disabled, set: setDisabled } : undefined}
      activity={r ? <ChangeLog type="export_declaration" id={r.id} stamp={JSON.stringify(r)} /> : undefined}
      share={r ? { type: "export_declaration", id: r.id, master: true } : undefined}
    >
      <Section title="General">
        <p className="small">
          <span className="req-star">*</span> Required
        </p>
        <div className="item-fields">
          <label>
            <span className="req">Name</span>
            <input required autoFocus value={name} placeholder="e.g. Manufacturer's Declaration" onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Addressed To
            <Combobox value={addressed} options={ADDRESSED} onChange={setAddressed} ariaLabel="Addressed To" />
          </label>
          <label>
            <span className="req">Print With</span>
            <Combobox value={printWith} options={PRINT_WITH} onChange={setPrintWith} ariaLabel="Print With" />
          </label>
          {printWith === "countries" && (
            <label>
              <span className="req">Countries</span>
              <textarea rows={3} value={countries} placeholder={"France\nItaly"} onChange={(e) => setCountries(e.target.value)} />
              <span className="small">One per line, as the customer's country reads</span>
            </label>
          )}
        </div>
      </Section>
      <Section title="Text">
        <label className="wide">
          <span className="req">Text</span>
          <textarea ref={box} required rows={14} value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        <p className="small">Blanks you can use (click to put in where the cursor is). A blank with nothing to fill prints as a line to write on.</p>
        <p className="chips">
          {props.blanks.map((b) => (
            <button key={b.name} type="button" className="link" title={b.means} onClick={() => putBlank(b.name)} disabled={props.readOnly}>
              {`{${b.name}}`}
            </button>
          ))}
        </p>
      </Section>
      <Section title="Printing">
        <div className="item-fields">
          <label>
            Items Table Shows
            <Combobox value={table} options={TABLES} onChange={setTable} ariaLabel="Items Table Shows" />
            <span className="small">Where {"{items_table}"} stands in the text, else after it</span>
          </label>
          <label>
            Signed By
            <Combobox value={signedBy} options={SIGNED_BY} onChange={setSignedBy} ariaLabel="Signed By" />
          </label>
          <label>
            Copies
            <input className="num" inputMode="numeric" value={copies} onChange={(e) => setCopies(e.target.value)} />
          </label>
        </div>
      </Section>
    </FormPage>
  );
}
