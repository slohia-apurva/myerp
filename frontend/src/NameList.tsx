import { FormEvent, useCallback, useEffect, useState } from "react";
import { announceCreated, announceSaved, closeOrStay, useCreated, useNewName } from "./Create";
import { api, type SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { Field, Fields, PageHeader, Section } from "./Brand";
import { useOpenParam } from "./ErrorNote";
import { useExchange } from "./Exchange";
import { Cells, useColumns, type Column } from "./Columns";
import { ActionCells, ActionHeads } from "./RowActions";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { ColumnSearch } from "./ColumnSearch";
import { useOnReturn } from "./Refresh";
import { useKept } from "./Keep";

/** A plain list of names shared by every company in the group, that items pick from: Origins and
 * Certifications (Sidharth, 2026-12-24). Works as Brands do: list with details on the right,
 * Add/Edit/Duplicate in the same tab, never deleted, only disabled. */
export type NamedRecord = { id: number; name: string; notes: string; is_active: boolean; item_count: number; needs_tc?: boolean };

type ListKind = {
  /** Record type for Activity, Share With, "Create …" and duplicate links: "origin". */
  kind: string;
  /** Page and API path: "origins". */
  path: string;
  title: string;
  /** One record, in lower case: "origin". */
  noun: string;
  sub: string;
  placeholder: string;
  /** What the count column counts ("Items" when not given). */
  counted?: string;
  /** Certifications: the "Needs Transaction Certificate" tick. */
  needsTc?: boolean;
};

export const ORIGINS: ListKind = {
  kind: "origin",
  path: "origins",
  title: "Origins",
  noun: "origin",
  sub: "Where an item's goods come from (Darjeeling, Assam…). An item picks one in its General section; items that are not teas keep \"Not Applicable\". One list for every company in the group.",
  placeholder: "e.g. Darjeeling",
};

export const CERTIFICATIONS: ListKind = {
  kind: "certification",
  path: "certifications",
  title: "Certifications",
  noun: "certification",
  sub: "Certifications an item can carry (NPOP Organic, Fairtrade…). Each shows as a tick box in the item's Certifications section. One list for every company in the group.",
  placeholder: "e.g. NPOP Organic",
  needsTc: true,
};

export const CERTIFICATION_BODIES: ListKind = {
  kind: "certification_body",
  path: "certification-bodies",
  title: "Certification Bodies",
  noun: "certification body",
  sub: "The bodies that issue Transaction Certificates (OneCert, Control Union…), picked on each certificate. One supplier may use several. One list for every company in the group.",
  placeholder: "e.g. OneCert International Pvt Ltd",
  counted: "Certificates",
};

const LISTS = { origins: ORIGINS, certifications: CERTIFICATIONS, "certification-bodies": CERTIFICATION_BODIES };
export type NameListName = keyof typeof LISTS;

export function useNamedList(path: string) {
  const [rows, setRows] = useState<NamedRecord[]>([]);
  // refresh returns the request, so "Create …" can wait for the new record.
  const refresh = useCallback(() => api<NamedRecord[]>(`v1/${path}/`).then(setRows), [path]);
  const reload = useCallback(() => {
    refresh();
  }, [refresh]);
  useEffect(reload, [reload]);
  useOnReturn(reload);
  return { rows, reload, refresh };
}

/** Masters › Origins (`page` "origins"), Certifications ("certifications") or Certification Bodies. */
export function NameListPage({ session, page }: { session: SignedIn; page: NameListName }) {
  const list = LISTS[page];
  const canEdit = session.permissions.includes("masters.edit");
  const { rows, reload } = useNamedList(list.path);
  const form = hashParam("form");
  if (form) return <NameFormTab key={list.path + form} list={list} form={form} canEdit={canEdit} />;
  return <NameListView key={list.path} list={list} session={session} canEdit={canEdit} rows={rows} reload={reload} />;
}

function NameListView(props: { list: ListKind; session: SignedIn; canEdit: boolean; rows: NamedRecord[]; reload: () => void }) {
  const { list, rows, canEdit, reload } = props;
  const [selectedId, setSelected] = useKept<number | null>(`${list.title}.selectedId`, null);
  useCreated(`${list.kind}_saved`, (c) => {
    reload();
    setSelected(c.id);
  });
  const startName = useNewName();
  useEffect(() => {
    // Opened by "Create …" in a dropdown: go straight to the Add page.
    if (startName && canEdit) window.location.hash = `#/${list.path}?form=new&new=${encodeURIComponent(startName)}`;
  }, [startName, canEdit, list.path]);
  const columnList: Column<NamedRecord>[] = [
    {
      key: "name",
      label: list.title.replace(/ies$/, "y").replace(/s$/, ""),
      fixed: true,
      cell: (r) => (
        <>
          {r.name}
          {!r.is_active && <span className="pill">Disabled</span>}
        </>
      ),
    },
    { key: "notes", label: "Notes", standard: true, cell: (r) => <span className="small">{r.notes}</span> },
    ...(list.needsTc ? [{ key: "needs_tc", label: "Needs TC", standard: true, cell: (r: NamedRecord) => (r.needs_tc ? "Yes" : "") }] : []),
    { key: "items", label: list.counted ?? "Items", standard: true, num: true, cell: (r) => (r.item_count > 0 ? r.item_count : <span className="small">—</span>) },
  ];
  const columns = useColumns(list.path, columnList, { sort: false });
  const io = useExchange({ master: list.path, noun: list.title.toLowerCase(), session: props.session, onImported: reload, extra: [columns.item] });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    // Opened from a link (for example a duplicate-name refusal): select that row.
    if (openId && rows.some((r) => r.id === openId)) {
      setSelected(openId);
      opened();
    }
  }, [openId, rows, opened, setSelected]);
  const selected = rows.find((r) => r.id === selectedId) ?? null;
  const edit = (what: number | string) => openTab(`#/${list.path}?form=${what}`);
  return (
    <section className="page">
      <PageHeader
        title={list.title}
        sub={list.sub}
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => edit("new")}>Add {list.noun}</button>}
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
              {rows.map((r) => (
                <tr
                  key={r.id}
                  data-id={r.id}
                  className={`${r.is_active ? "" : "off"}${selectedId === r.id ? " selected" : ""}`}
                  onClick={() => setSelected(r.id)}
                  onDoubleClick={() => edit(r.id)}
                >
                  <Cells shown={columns.shown} row={r} />
                  <ActionCells canEdit={canEdit} onOpen={() => edit(r.id)} onDuplicate={() => edit(`copy-${r.id}`)} />
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length + 2} className="small">
                    No {list.title.toLowerCase()} yet. Click "Add {list.noun}".
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="side-col">
          <SidePanel title={`${list.title.replace(/ies$/, "y").replace(/s$/, "")} Details`}>
            {selected ? (
              <SideRows
                rows={[
                  ["Name", selected.name],
                  [list.counted ?? "Items", String(selected.item_count)],
                  ...(list.needsTc ? [["Needs Transaction Certificate", selected.needs_tc ? "Yes" : "No"] as [string, string]] : []),
                  ["Disabled", selected.is_active ? "No" : "Yes"],
                  ["Notes", selected.notes],
                ]}
              />
            ) : (
              <p className="small">Click a row to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog type={list.kind} id={selected?.id} stamp={JSON.stringify(selected ?? rows.length)} />
          </SidePanel>
        </div>
      </div>
    </section>
  );
}

function NameFormTab(props: { list: ListKind; form: string; canEdit: boolean }) {
  const { list } = props;
  const copy = props.form.startsWith("copy-");
  const key = Number(props.form.replace("copy-", ""));
  const [loaded, setLoaded] = useState(props.form === "new");
  const [rows, setRows] = useState<NamedRecord[]>([]);
  useEffect(() => {
    if (props.form === "new") return;
    api<NamedRecord[]>(`v1/${list.path}/`).then((got) => {
      setRows(got);
      setLoaded(true);
    });
  }, [props.form, list.path]);
  const startName = useNewName();
  const target = props.form === "new" ? null : (rows.find((r) => r.id === key) ?? null);
  const toList = () => {
    window.location.hash = `#/${list.path}`;
  };
  const finish = (saved?: { id: number; name: string }) => {
    if (saved) announceSaved(`${list.kind}_saved`, saved);
    closeOrStay(saved, toList);
  };
  const editing = props.form !== "new" && !copy;
  const readOnly = !props.canEdit;
  const title = props.form === "new" ? `Add ${list.noun}` : copy ? `Duplicate ${list.noun}` : readOnly ? `View ${list.noun}` : `Edit ${list.noun}`;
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
        <p className="error">That {list.noun} was not found.</p>
      </section>
    );
  if (readOnly && !editing)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">You may only view {list.title.toLowerCase()}.</p>
      </section>
    );
  return (
    <NameForm
      list={list}
      title={title}
      record={editing ? target : null}
      copyOf={copy ? target : null}
      startName={props.form === "new" ? (startName ?? undefined) : undefined}
      readOnly={readOnly}
      onDone={finish}
      onCancel={() => finish()}
    />
  );
}

function NameForm(props: {
  list: ListKind;
  title: string;
  record: NamedRecord | null;
  copyOf?: NamedRecord | null;
  startName?: string;
  readOnly?: boolean;
  onDone: (saved?: { id: number; name: string }) => void;
  onCancel: () => void;
}) {
  const { list } = props;
  const r = props.record;
  const [name, setName] = useState(props.startName ?? (props.copyOf ? `${props.copyOf.name} (copy)` : (r?.name ?? "")));
  const [notes, setNotes] = useState(props.copyOf?.notes ?? r?.notes ?? "");
  const [needsTc, setNeedsTc] = useState(props.copyOf?.needs_tc ?? r?.needs_tc ?? false);
  const [disabled, setDisabled] = useState(r ? !r.is_active : false);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);

  const extra = list.needsTc ? { needs_tc: needsTc } : {};
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (r) {
        await api(`v1/${list.path}/${r.id}/`, { name, notes, is_active: !disabled, ...extra }, "PATCH");
        props.onDone({ id: r.id, name });
      } else {
        const made = await api<{ id: number; name: string }>(`v1/${list.path}/`, { name, notes, ...extra });
        announceCreated(list.kind, made);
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
      formId={`${list.kind}-form`}
      onSubmit={save}
      onCancel={props.onCancel}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      disabled={r ? { value: disabled, set: setDisabled } : undefined}
      activity={r ? <ChangeLog type={list.kind} id={r.id} stamp={JSON.stringify(r)} /> : undefined}
      share={r ? { type: list.kind, id: r.id, master: true } : undefined}
    >
      <Section title="General" required>
        <Fields>
          <Field name="Name" required>
            <input required autoFocus value={name} placeholder={list.placeholder} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field name="Notes" span={2}>
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
          {list.needsTc && (
            <Field
              name="Needs Transaction Certificate"
              hint="Goods bought under it come with a Transaction Certificate (organic NPOP, EU, NOP). Their bills wait in Entry › Purchase › Transaction Certificates until it is entered."
            >
              <input type="checkbox" checked={needsTc} disabled={props.readOnly} onChange={(e) => setNeedsTc(e.target.checked)} />
            </Field>
          )}
        </Fields>
      </Section>
    </FormPage>
  );
}
