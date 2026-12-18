import { Combobox } from "./Combobox";
import { announceCreated, announceSaved, closeOrStay, closeThisTab, useCreated, useNewName } from "./Create";
import { useOpenParam, ErrorNote } from "./ErrorNote";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, type SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { useExchange } from "./Exchange";
import { Cells, useColumns, type Column } from "./Columns";
import { ActionCells, ActionHeads } from "./RowActions";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { ColumnSearch } from "./ColumnSearch";
import { useOnReturn } from "./Refresh";
import { useKept } from "./Keep";

/** Masters › Quality Check Lists (Sidharth, 2026-12-12, mockups/quality-receiving/1): named lists
 * of the checks made on goods received. An item ticked "Quality check on receipt" uses its own
 * list or its item group's; a supplier may add Extra Checks; Admin › Quality Settings picks each
 * company's Receipt Checks. Only an Owner adds or changes a list. */
export type QualityCheck = {
  name: string;
  kind: string;
  description: string;
  min_value: string | null;
  max_value: string | null;
  unit: string;
  choices: string;
  each_package: boolean;
  must_pass: boolean;
  photo: boolean;
};
export type QualityCheckList = {
  id: number;
  name: string;
  sample_rule: string;
  sample_value: string | null;
  checked_by_role: number | null;
  checked_by_role_name: string | null;
  notes: string;
  is_active: boolean;
  checks: QualityCheck[];
  item_count: number;
  group_count: number;
};

export const CHECK_KINDS: [string, string][] = [
  ["pass_fail", "Pass / Fail"],
  ["reading", "Reading"],
  ["choice", "Choice"],
  ["document", "Document"],
];
export const SAMPLE_RULES: [string, string][] = [
  ["root", "√n + 1 (n = packages received)"],
  ["all", "All packages"],
  ["fixed", "A fixed number"],
  ["percent", "A share of the packages (%)"],
];
const kindLabel = (k: string) => CHECK_KINDS.find(([v]) => v === k)?.[1] ?? k;
const ruleLabel = (l: QualityCheckList) => {
  if (l.sample_rule === "fixed") return `${Number(l.sample_value)} packages`;
  if (l.sample_rule === "percent") return `${Number(l.sample_value)}% of packages`;
  return SAMPLE_RULES.find(([v]) => v === l.sample_rule)?.[1] ?? "";
};
const num = (v: string | null) => (v === null || v === "" ? "" : String(Number(v)));
/** "Max 7 %", "Min 330 · Max 370 g/m²", "As ordered · One grade off", "File attached". */
export function limitsOf(c: QualityCheck): string {
  if (c.kind === "reading") {
    const parts = [c.min_value !== null && c.min_value !== "" ? `Min ${num(c.min_value)}` : "", c.max_value !== null && c.max_value !== "" ? `Max ${num(c.max_value)}` : ""];
    return [parts.filter(Boolean).join(" · "), c.unit].filter(Boolean).join(" ");
  }
  if (c.kind === "choice") return c.choices.split(",").map((s) => s.trim()).filter(Boolean).join(" · ");
  if (c.kind === "document") return "File attached";
  return "";
}

/** Every list, for pickers (items, item groups, suppliers, Quality Settings). */
export function useCheckLists() {
  const [lists, setLists] = useState<QualityCheckList[]>([]);
  const refresh = useCallback(() => api<QualityCheckList[]>("v1/quality-check-lists/").then(setLists), []);
  const reload = useCallback(() => {
    refresh().catch(() => undefined);
  }, [refresh]);
  useEffect(reload, [reload]);
  useOnReturn(reload);
  return { lists, reload, refresh };
}

/** Picker options: active lists, plus the one already chosen even if disabled. */
export function checkListOptions(lists: QualityCheckList[], chosen: string) {
  return lists.filter((l) => l.is_active || String(l.id) === chosen).map((l) => ({ value: String(l.id), label: l.name }));
}

const formParam = () => hashParam("form");

const LIST_COLUMNS: Column<QualityCheckList>[] = [
  {
    key: "name",
    label: "Name",
    fixed: true,
    cell: (l) => (
      <>
        {l.name}
        {!l.is_active && <span className="pill">Inactive</span>}
      </>
    ),
  },
  { key: "checks", label: "Checks", standard: true, num: true, cell: (l) => l.checks.length },
  { key: "sample", label: "Packages To Open", standard: true, cell: (l) => ruleLabel(l) },
  { key: "role", label: "Checked By (Role)", standard: true, cell: (l) => l.checked_by_role_name || "Quality rights" },
  { key: "items", label: "Items", standard: true, num: true, cell: (l) => l.item_count || "" },
  { key: "groups", label: "Item Groups", standard: true, num: true, cell: (l) => l.group_count || "" },
  { key: "notes", label: "Notes", cell: (l) => <span className="small">{l.notes}</span> },
];

export function QualityCheckListsPage({ session }: { session: SignedIn }) {
  const canEdit = session.user.is_owner;
  const { lists, reload } = useCheckLists();
  const form = formParam();
  if (form) return <ListFormTab form={form} canEdit={canEdit} />;
  return <ListPage session={session} canEdit={canEdit} lists={lists} reload={reload} />;
}

function ListPage(props: { session: SignedIn; canEdit: boolean; lists: QualityCheckList[]; reload: () => void }) {
  const { lists, canEdit, reload } = props;
  const [selectedId, setSelected] = useKept<number | null>("QualityCheckLists.selectedId", null);
  useCreated("quality_check_list_saved", (c) => {
    reload();
    setSelected(c.id);
  });
  const startName = useNewName();
  useEffect(() => {
    if (startName && canEdit) window.location.hash = `#/quality-check-lists?form=new&new=${encodeURIComponent(startName)}`;
  }, [startName, canEdit]);
  const columns = useColumns("quality-check-lists", LIST_COLUMNS, { sort: false });
  const io = useExchange({ master: "quality-check-lists", noun: "quality check lists", session: props.session, onImported: reload, extra: [columns.item] });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (openId && lists.some((l) => l.id === openId)) {
      setSelected(openId);
      opened();
    }
  }, [openId, lists, opened]);
  const selected = lists.find((l) => l.id === selectedId) ?? null;
  return (
    <section className="page">
      <PageHeader
        title="Quality Check Lists"
        sub="The checks made on goods received. One list for every company in the group; only an Owner adds or changes one."
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => openTab("#/quality-check-lists?form=new")}>Add Check List</button>}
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
              {lists.map((l) => (
                <tr
                  key={l.id}
                  data-id={l.id}
                  className={`${l.is_active ? "" : "off"}${selectedId === l.id ? " selected" : ""}`}
                  onClick={() => setSelected(l.id)}
                  onDoubleClick={() => openTab(`#/quality-check-lists?form=${l.id}`)}
                >
                  <Cells shown={columns.shown} row={l} />
                  <ActionCells
                    canEdit={canEdit}
                    onOpen={() => openTab(`#/quality-check-lists?form=${l.id}`)}
                    onDuplicate={() => openTab(`#/quality-check-lists?form=copy-${l.id}`)}
                  />
                </tr>
              ))}
            </tbody>
          </table>
          {lists.length === 0 && <p className="small">No check lists yet.</p>}
        </div>
        <div className="side-col">
          <SidePanel title="Check List Details">
            {selected ? (
              <>
                <SideRows
                  rows={[
                    ["Name", selected.name],
                    ["Packages To Open", ruleLabel(selected)],
                    ["Checked By (Role)", selected.checked_by_role_name || "Anyone with Quality rights"],
                    ["Items", String(selected.item_count)],
                    ["Item Groups", String(selected.group_count)],
                    ["Disabled", selected.is_active ? "No" : "Yes"],
                    ["Notes", selected.notes],
                  ]}
                />
                <ol className="small">
                  {selected.checks.map((c) => (
                    <li key={c.name}>
                      {c.name} ({kindLabel(c.kind)}
                      {limitsOf(c) ? `: ${limitsOf(c)}` : ""}){c.must_pass ? ", must pass" : ""}
                    </li>
                  ))}
                </ol>
              </>
            ) : (
              <p className="small">Click a row to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog type="quality_check_list" id={selected?.id} stamp={JSON.stringify(selected ?? lists.length)} />
          </SidePanel>
        </div>
      </div>
    </section>
  );
}

function ListFormTab(props: { form: string; canEdit: boolean }) {
  const copy = props.form.startsWith("copy-");
  const key = Number(props.form.replace("copy-", ""));
  const [loaded, setLoaded] = useState(props.form === "new");
  const [lists, setLists] = useState<QualityCheckList[]>([]);
  useEffect(() => {
    if (props.form === "new") return;
    api<QualityCheckList[]>("v1/quality-check-lists/").then((l) => {
      setLists(l);
      setLoaded(true);
    });
  }, [props.form]);
  const startName = useNewName();
  const target = props.form === "new" ? null : (lists.find((l) => l.id === key) ?? null);
  const finish = (saved?: { id: number; name: string }) => {
    if (saved) announceSaved("quality_check_list_saved", saved);
    closeOrStay(saved, () => {
      window.location.hash = "#/quality-check-lists";
    });
  };
  const editing = props.form !== "new" && !copy;
  const readOnly = !props.canEdit;
  const title = props.form === "new" ? "Add Quality Check List" : copy ? "Duplicate Quality Check List" : readOnly ? "View Quality Check List" : "Edit Quality Check List";
  if (!loaded) return <section className="page"><PageHeader title={title} /></section>;
  if (props.form !== "new" && target === null)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">That check list was not found.</p>
      </section>
    );
  if (!props.canEdit && !editing) return <section className="page"><PageHeader title={title} /><p className="error">Only an Owner adds quality check lists.</p></section>;
  return (
    <ListForm
      title={title}
      list={editing ? target : null}
      copyOf={copy ? target : null}
      startName={props.form === "new" ? (startName ?? undefined) : undefined}
      readOnly={readOnly}
      onDone={finish}
      onCancel={() => finish()}
    />
  );
}

const blankCheck = (): QualityCheck => ({
  name: "",
  kind: "pass_fail",
  description: "",
  min_value: null,
  max_value: null,
  unit: "",
  choices: "",
  each_package: false,
  must_pass: false,
  photo: false,
});

function ListForm(props: {
  title: string;
  list: QualityCheckList | null;
  copyOf?: QualityCheckList | null;
  startName?: string;
  readOnly?: boolean;
  onDone: (saved?: { id: number; name: string }) => void;
  onCancel: () => void;
}) {
  const l = props.list;
  const from = l ?? props.copyOf;
  const [name, setName] = useState(props.startName ?? (props.copyOf ? `${props.copyOf.name} (copy)` : (l?.name ?? "")));
  const [notes, setNotes] = useState(from?.notes ?? "");
  const [rule, setRule] = useState(from?.sample_rule ?? "root");
  const [ruleValue, setRuleValue] = useState(from?.sample_value ? String(Number(from.sample_value)) : "");
  const [role, setRole] = useState(from?.checked_by_role ? String(from.checked_by_role) : "");
  const [checks, setChecks] = useState<QualityCheck[]>(from?.checks.map((c) => ({ ...c })) ?? [blankCheck()]);
  const [disabled, setDisabled] = useState(l ? !l.is_active : false);
  const [roles, setRoles] = useState<{ id: number; name: string; is_active: boolean }[]>([]);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    api<{ roles: { id: number; name: string; is_active: boolean }[] }>("v1/roles/").then((got) => setRoles(got.roles), () => setRoles([]));
  }, []);
  const setCheck = (i: number, change: Partial<QualityCheck>) => setChecks(checks.map((c, j) => (j === i ? { ...c, ...change } : c)));
  const move = (i: number, by: number) => {
    const j = i + by;
    if (j < 0 || j >= checks.length) return;
    const next = [...checks];
    [next[i], next[j]] = [next[j], next[i]];
    setChecks(next);
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    const body = {
      name,
      notes,
      sample_rule: rule,
      sample_value: rule === "fixed" || rule === "percent" ? ruleValue || null : null,
      checked_by_role: role ? Number(role) : null,
      checks: checks.map((c) => ({ ...c, min_value: c.min_value === "" ? null : c.min_value, max_value: c.max_value === "" ? null : c.max_value })),
    };
    try {
      if (l) {
        await api(`v1/quality-check-lists/${l.id}/`, { ...body, is_active: !disabled }, "PATCH");
        props.onDone({ id: l.id, name });
      } else {
        const made = await api<{ id: number; name: string }>("v1/quality-check-lists/", body);
        announceCreated("quality_check_list", made);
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
      sub={l ? l.name : undefined}
      formId="quality-list-form"
      onSubmit={save}
      onCancel={props.onCancel}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      disabled={l ? { value: disabled, set: setDisabled } : undefined}
      tips={
        <p className="small">
          "Each Package": a reading for every package opened. "Must Pass": if it fails, only an Owner can release the goods, with a reason. A
          Choice's first answer is the one that passes.
        </p>
      }
      activity={l ? <ChangeLog type="quality_check_list" id={l.id} stamp={JSON.stringify(l)} /> : undefined}
      share={l ? { type: "quality_check_list", id: l.id, master: true } : undefined}
    >
      <Section title="Details">
        <p className="small">
          <span className="req-star">*</span> Required
        </p>
        <div className="item-fields">
          <label>
            <span className="req">Name</span>
            <input required autoFocus value={name} placeholder="e.g. Raw Tea Receiving" onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Packages To Open
            <Combobox value={rule} onChange={setRule} options={SAMPLE_RULES.map(([value, label]) => ({ value, label }))} />
          </label>
          {(rule === "fixed" || rule === "percent") && (
            <label>
              <span className="req">{rule === "fixed" ? "Number Of Packages" : "Share (%)"}</span>
              <input required className="num" inputMode="decimal" value={ruleValue} onChange={(e) => setRuleValue(e.target.value)} />
            </label>
          )}
          <label>
            Checked By (Role)
            <Combobox
              value={role}
              onChange={setRole}
              empty="Anyone with Quality rights"
              options={roles.filter((r) => r.is_active || String(r.id) === role).map((r) => ({ value: String(r.id), label: r.name }))}
            />
          </label>
          <label>
            Notes
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
        </div>
      </Section>
      <Section title="Checks">
        <table className="grid">
          <thead>
            <tr>
              <th>#</th>
              <th>Check</th>
              <th>How Checked</th>
              <th>Limits Or Answers</th>
              <th>Unit</th>
              <th>Each Package</th>
              <th>Must Pass</th>
              <th>Photo</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {checks.map((c, i) => (
              <tr key={i}>
                <td>{i + 1}</td>
                <td>
                  <input required aria-label="Check" value={c.name} placeholder="e.g. Moisture" onChange={(e) => setCheck(i, { name: e.target.value })} />
                  <input aria-label="How to check it" className="small" value={c.description} placeholder="How to check it (optional)" onChange={(e) => setCheck(i, { description: e.target.value })} />
                </td>
                <td>
                  <Combobox
                    ariaLabel="How Checked"
                    value={c.kind}
                    onChange={(v) => setCheck(i, { kind: v, ...(v === "document" ? { each_package: false } : {}) })}
                    options={CHECK_KINDS.map(([value, label]) => ({ value, label }))}
                  />
                </td>
                <td>
                  {c.kind === "reading" ? (
                    <span style={{ display: "flex", gap: 6 }}>
                      <input aria-label="Min" className="num" inputMode="decimal" placeholder="Min" value={c.min_value ?? ""} onChange={(e) => setCheck(i, { min_value: e.target.value })} />
                      <input aria-label="Max" className="num" inputMode="decimal" placeholder="Max" value={c.max_value ?? ""} onChange={(e) => setCheck(i, { max_value: e.target.value })} />
                    </span>
                  ) : c.kind === "choice" ? (
                    <input aria-label="Answers" value={c.choices} placeholder="As ordered, One grade off, Wrong grade" onChange={(e) => setCheck(i, { choices: e.target.value })} />
                  ) : (
                    <span className="small">{c.kind === "document" ? "File must be attached" : "Pass or Fail"}</span>
                  )}
                </td>
                <td>{c.kind === "reading" && <input aria-label="Unit" value={c.unit} placeholder="%" onChange={(e) => setCheck(i, { unit: e.target.value })} />}</td>
                <td>
                  <input type="checkbox" aria-label="Each Package" disabled={c.kind === "document"} checked={c.each_package} onChange={(e) => setCheck(i, { each_package: e.target.checked })} />
                </td>
                <td>
                  <input type="checkbox" aria-label="Must Pass" checked={c.must_pass} onChange={(e) => setCheck(i, { must_pass: e.target.checked })} />
                </td>
                <td>
                  <input type="checkbox" aria-label="Photo" checked={c.photo} onChange={(e) => setCheck(i, { photo: e.target.checked })} />
                </td>
                <td className="nowrap">
                  <button type="button" className="link" title="Move up" disabled={i === 0} onClick={() => move(i, -1)}>
                    ↑
                  </button>{" "}
                  <button type="button" className="link" title="Move down" disabled={i === checks.length - 1} onClick={() => move(i, 1)}>
                    ↓
                  </button>{" "}
                  {checks.length > 1 && (
                    <button type="button" className="link danger" onClick={() => setChecks(checks.filter((_, j) => j !== i))}>
                      Remove
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!props.readOnly && (
          <button type="button" className="link" onClick={() => setChecks([...checks, blankCheck()])}>
            Add Check
          </button>
        )}
        <p className="small">
          How Checked: "Pass / Fail"; "Reading" with a Min, a Max or both (e.g. Moisture, Max 7 %); "Choice" with answers separated by commas,
          the first one passing; "Document" needs a file attached (e.g. the supplier's certificate of analysis).
        </p>
      </Section>
    </FormPage>
  );
}

/** Admin › Quality Settings: each company's "Receipt Checks", answered on every goods receipt
 * (vehicle clean, seal intact, no pests, cartons dry). Owner only. */
export function QualitySettingsPage() {
  type Row = { id: number; name: string; receipt_check_list: number | null; receipt_check_list_name: string };
  const [rows, setRows] = useState<Row[]>([]);
  const { lists } = useCheckLists();
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => {
    api<{ companies: Row[] }>("v1/quality-settings/").then(
      (got) => setRows(got.companies),
      (err) => setError((err as Error).message),
    );
  }, []);
  const pick = async (company: number, value: string) => {
    setError("");
    setNote("");
    try {
      const got = await api<{ companies: Row[] }>("v1/quality-settings/", { company, receipt_check_list: value ? Number(value) : null }, "PUT");
      setRows(got.companies);
      setNote("Saved.");
    } catch (err) {
      setError((err as Error).message);
    }
  };
  return (
    <section className="page">
      <PageHeader title="Quality Settings" sub="Checks answered on every goods receipt, per company. Owner only." actions={<button type="button" className="link" onClick={() => closeThisTab(() => (window.location.hash = "#/"))}>Close</button>} />
      <Section title="Receipt Checks (Every Goods Receipt)">
        <p className="small">
          Pick a quality check list for each company, e.g. "Vehicle Clean And Dry", "Seal Intact", "No Pests Or Smell", "Cartons / Bags Dry,
          Not Crushed". The store keeper answers them while unloading. Make the list in Masters › Quality Check Lists.
        </p>
        <table className="grid">
          <thead>
            <tr>
              <th>Company</th>
              <th>Receipt Checks</th>
              <th>Checks In It</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const chosen = lists.find((l) => l.id === r.receipt_check_list);
              return (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td>
                    <Combobox
                      ariaLabel={`Receipt Checks for ${r.name}`}
                      value={r.receipt_check_list ? String(r.receipt_check_list) : ""}
                      onChange={(v) => pick(r.id, v)}
                      empty="None"
                      options={checkListOptions(lists, r.receipt_check_list ? String(r.receipt_check_list) : "")}
                    />
                  </td>
                  <td className="small">{chosen ? chosen.checks.map((c) => c.name).join(", ") : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {note && <p className="small">{note}</p>}
        <ErrorNote error={error} />
      </Section>
    </section>
  );
}
