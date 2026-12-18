import { FormEvent, useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { groupPaths, useItemGroups } from "./ItemGroups";
import { useItemSearch } from "./ItemSearch";

/** A company's "Numbering" tab: the group's master numbers and the company's document series. */
type Master = { key: string; label: string; prefix: string; width: number; last: number; next: string };
type SeriesYear = { year: number; name: string; last: number };
type Series = {
  id: number;
  doc_type: string;
  doc_label: string;
  name: string;
  rule: string;
  applies_when: string;
  branch: number | null;
  branch_name: string;
  party: number | null;
  party_name: string;
  item_group: number | null;
  item_group_name: string;
  position: number;
  is_active: boolean;
  prefix: string;
  width: number;
  example: string;
  next: string;
  in_use: boolean;
  years: SeriesYear[];
};
type Choice = { value: string; label: string };
type Overview = { masters: Master[]; formats: Series[]; doc_types: Choice[]; rules: Choice[] };
type Branch = { id: number; name: string; is_active: boolean };

export function Numbering(props: { companyId: number; branches: Branch[]; canEdit: boolean; onChanged: () => void }) {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<unknown>("");
  const load = useCallback(
    () =>
      api<Overview>(`v1/companies/${props.companyId}/numbering/`)
        .then(setData)
        .catch(setError),
    [props.companyId],
  );
  useEffect(() => {
    load();
  }, [load]);
  const [master, setMaster] = useState<Master | null>(null);
  const [series, setSeries] = useState<Series | "new" | null>(null);
  const [years, setYears] = useState<number | null>(null);
  const done = () => {
    setMaster(null);
    setSeries(null);
    load();
    props.onChanged();
  };
  const [moveError, setMoveError] = useState<unknown>("");
  const move = (f: Series, direction: "up" | "down") => {
    setMoveError("");
    api<Overview>(`v1/numbering/formats/${f.id}/move/`, { direction })
      .then(setData)
      .catch(setMoveError);
  };
  if (!data) return error ? <ErrorNote error={error} /> : <p>Loading…</p>;
  return (
    <>
      <p className="small">
        A document series makes numbers like AO/SI/2627/00001: its prefix, then the number. {"{YY}"} in the prefix becomes
        the fiscal year (2627 for 2026-27; {"{FY}"} gives 2026-27), and every year counts again from 1.
      </p>
      {master && <MasterForm key={master.key} master={master} onDone={done} onCancel={() => setMaster(null)} />}
      {series && (
        <SeriesForm
          key={series === "new" ? "new" : series.id}
          series={series === "new" ? null : series}
          companyId={props.companyId}
          docTypes={data.doc_types}
          rules={data.rules}
          branches={props.branches.filter((b) => b.is_active)}
          onDone={done}
          onCancel={() => setSeries(null)}
        />
      )}
      <Section title="Master numbers (the same for every company)">
        <table>
          <thead>
            <tr>
              <th>Numbers for</th>
              <th>Prefix</th>
              <th className="num">Digits</th>
              <th className="num">Last used</th>
              <th>Next number</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.masters.map((m) => (
              <tr key={m.key}>
                <td>{m.label}</td>
                <td>{m.prefix}</td>
                <td className="num">{m.width}</td>
                <td className="num">{m.last}</td>
                <td>{m.next}</td>
                <td className="row-actions">
                  {props.canEdit && (
                    <button type="button" className="link" onClick={() => setMaster(m)}>
                      Edit
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
      <Section title="Document Series">
        <div className="page-head">
          <span className="small">
            A document can have more than one series. At Submit the first series whose rule fits the entry gives its
            number, from the top down; the Default series takes everything else. Nobody picks a series on the entry.
          </span>
          {props.canEdit && !series && (
            <button type="button" className="secondary" onClick={() => setSeries("new")}>
              Add Series
            </button>
          )}
        </div>
        <table className="by-group">
          <thead>
            <tr>
              <th className="num">Order</th>
              <th>Series Name</th>
              <th>Applies When</th>
              <th>Prefix</th>
              <th className="num">Digits</th>
              <th>Next Number</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {data.formats.flatMap((f, k) => {
              const first = k === 0 || data.formats[k - 1].doc_type !== f.doc_type;
              const ruled = data.formats.filter((x) => x.doc_type === f.doc_type && x.rule !== "");
              const at = ruled.findIndex((x) => x.id === f.id);
              const rows = [];
              if (first)
                rows.push(
                  <tr key={`d${f.doc_type}`} className="group-row">
                    <td colSpan={7}>
                      <b>{f.doc_label}</b>
                    </td>
                  </tr>,
                );
              rows.push(
                <tr key={f.id} className={f.is_active ? undefined : "inactive"}>
                  <td className="num">{f.rule ? at + 1 : ""}</td>
                  <td>
                    {f.name}
                    {!f.is_active && " (Disabled)"}
                  </td>
                  <td>{f.rule ? f.applies_when : <i>{f.applies_when}</i>}</td>
                  <td>{f.prefix}</td>
                  <td className="num">{f.width}</td>
                  <td>{f.next || f.example}</td>
                  <td className="row-actions">
                    {props.canEdit && f.rule !== "" && (
                      <>
                        <button
                          type="button"
                          className="link"
                          title="Try this rule earlier"
                          disabled={at === 0}
                          onClick={() => move(f, "up")}
                        >
                          ↑
                        </button>
                        <button
                          type="button"
                          className="link"
                          title="Try this rule later"
                          disabled={at === ruled.length - 1}
                          onClick={() => move(f, "down")}
                        >
                          ↓
                        </button>
                      </>
                    )}
                    <button type="button" className="link" onClick={() => setYears(years === f.id ? null : f.id)}>
                      {years === f.id ? "Hide Years" : "Years"}
                    </button>
                    {props.canEdit && (
                      <button type="button" className="link" onClick={() => setSeries(f)}>
                        Edit
                      </button>
                    )}
                  </td>
                </tr>,
              );
              if (years === f.id)
                rows.push(
                  <tr key={`y${f.id}`} className="form-row">
                    <td colSpan={7}>
                      <YearsTable series={f} canEdit={props.canEdit} onChanged={done} />
                    </td>
                  </tr>,
                );
              return rows;
            })}
          </tbody>
        </table>
        <ErrorNote error={moveError} />
      </Section>
    </>
  );
}

function YearsTable(props: { series: Series; canEdit: boolean; onChanged: () => void }) {
  const [editing, setEditing] = useState<number | null>(null);
  const [value, setValue] = useState("");
  const [error, setError] = useState<unknown>("");
  const save = async (event: FormEvent, year: SeriesYear) => {
    event.preventDefault();
    setError("");
    try {
      await api(`v1/numbering/formats/${props.series.id}/years/${year.year}/`, { last: Number(value) }, "PATCH");
      setEditing(null);
      props.onChanged();
    } catch (err) {
      setError(err);
    }
  };
  return (
    <>
      <table>
        <thead>
          <tr>
            <th>Fiscal year</th>
            <th className="num">Last number used</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {props.series.years.map((y) => (
            <tr key={y.year}>
              <td>{y.name}</td>
              <td className="num">
                {editing === y.year ? (
                  <form onSubmit={(e) => save(e, y)} className="inline-form">
                    <input
                      autoFocus
                      type="number"
                      min={y.last}
                      value={value}
                      aria-label={`Last number used in ${y.name}`}
                      onChange={(e) => setValue(e.target.value)}
                    />{" "}
                    <button>Save</button>{" "}
                    <button type="button" className="link" onClick={() => setEditing(null)}>
                      Cancel
                    </button>
                  </form>
                ) : (
                  y.last
                )}
              </td>
              <td className="row-actions">
                {props.canEdit && editing !== y.year && (
                  <button
                    type="button"
                    className="link"
                    onClick={() => {
                      setEditing(y.year);
                      setValue(String(y.last));
                    }}
                  >
                    Set last number
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ErrorNote error={error} />
    </>
  );
}

function MasterForm(props: { master: Master; onDone: () => void; onCancel: () => void }) {
  const m = props.master;
  const [prefix, setPrefix] = useState(m.prefix);
  const [width, setWidth] = useState(String(m.width));
  const [last, setLast] = useState(String(m.last));
  const [error, setError] = useState<unknown>("");
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    try {
      await api(`v1/numbering/masters/${m.key}/`, { prefix, width: Number(width), last: Number(last) }, "PATCH");
      props.onDone();
    } catch (err) {
      setError(err);
    }
  };
  return (
    <form className="card" onSubmit={save}>
      <h4>Edit {m.label.toLowerCase()}</h4>
      <Section title="Numbers">
        <div className="row">
          <label>
            Prefix
            <input value={prefix} maxLength={10} onChange={(e) => setPrefix(e.target.value)} />
          </label>
          <label>
            Digits
            <input required type="number" min={3} max={8} value={width} onChange={(e) => setWidth(e.target.value)} />
          </label>
          <label>
            Last number used (it can only go up)
            <input required type="number" min={m.last} value={last} onChange={(e) => setLast(e.target.value)} />
          </label>
        </div>
        <p className="small">
          A new prefix or digit count applies to numbers made from now on; numbers already given are not changed.
        </p>
      </Section>
      <ErrorNote error={error} />
      <div className="buttons">
        <button>Save</button>
        <button type="button" className="link" onClick={props.onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function SeriesForm(props: {
  series: Series | null;
  companyId: number;
  docTypes: Choice[];
  rules: Choice[];
  branches: Branch[];
  onDone: () => void;
  onCancel: () => void;
}) {
  const s = props.series;
  const isDefault = s !== null && s.rule === "";
  const locked = !!s?.in_use;
  const [docType, setDocType] = useState(s?.doc_type ?? "");
  const [name, setName] = useState(s?.name ?? "");
  const [rule, setRule] = useState(s?.rule ?? "");
  const [branch, setBranch] = useState(s?.branch ? String(s.branch) : "");
  const [party, setParty] = useState(s?.party ? String(s.party) : "");
  const [group, setGroup] = useState(s?.item_group ? String(s.item_group) : "");
  const [prefix, setPrefix] = useState(s?.prefix ?? "");
  const [width, setWidth] = useState(String(s?.width ?? 4));
  const [active, setActive] = useState(s?.is_active ?? true);
  const [error, setError] = useState<unknown>("");
  const { items: parties, onType } = useItemSearch<{ id: number; name: string }>("v1/parties/", [party]);
  const { groups } = useItemGroups();
  const paths = groupPaths(groups);
  const sample = prefix ? `${prefix.replace("{YY}", "2627").replace("{FY}", "2026-27")}${"1".padStart(Number(width) || 0, "0")}` : "";
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    const body = {
      name,
      rule,
      branch: rule === "branch" && branch ? Number(branch) : null,
      party: rule === "party" && party ? Number(party) : null,
      item_group: rule === "item_group" && group ? Number(group) : null,
      prefix,
      width: Number(width),
      is_active: active,
    };
    try {
      if (s) await api(`v1/numbering/formats/${s.id}/`, isDefault ? { prefix, width: Number(width) } : body, "PATCH");
      else await api(`v1/companies/${props.companyId}/numbering/formats/`, { ...body, doc_type: docType });
      props.onDone();
    } catch (err) {
      setError(err);
    }
  };
  return (
    <form className="card" onSubmit={save}>
      <h4>{s ? `Edit ${s.doc_label} Series: ${s.name}` : "Add Series"}</h4>
      <Section title="Series">
        <div className="row">
          {!s && (
            <label>
              Document
              <Combobox required value={docType} onChange={setDocType} empty="Pick a document" options={props.docTypes} />
            </label>
          )}
          {!isDefault && (
            <label>
              Series Name
              <input required value={name} maxLength={60} placeholder="e.g. Export" onChange={(e) => setName(e.target.value)} />
            </label>
          )}
        </div>
        {!isDefault && (
          <div className="row">
            <label>
              Applies When
              {locked ? (
                <input value={s?.applies_when ?? ""} disabled />
              ) : (
                <Combobox required value={rule} onChange={setRule} empty="Pick when this series applies" options={props.rules} />
              )}
            </label>
            {!locked && rule === "branch" && (
              <label>
                Branch
                <Combobox
                  required
                  value={branch}
                  onChange={setBranch}
                  empty="Pick a branch"
                  options={props.branches.map((b) => ({ value: String(b.id), label: b.name }))}
                />
              </label>
            )}
            {!locked && rule === "party" && (
              <label>
                Customer or Supplier
                <Combobox
                  required
                  value={party}
                  onChange={setParty}
                  onType={onType}
                  empty="Type to find a customer or supplier"
                  options={parties.map((x) => ({ value: String(x.id), label: x.name }))}
                />
              </label>
            )}
            {!locked && rule === "item_group" && (
              <label>
                Item Group
                <Combobox
                  required
                  value={group}
                  onChange={setGroup}
                  empty="Pick an item group"
                  options={groups
                    .filter((g) => g.is_active || String(g.id) === group)
                    .map((g) => ({ value: String(g.id), label: paths.get(g.id) ?? g.name }))
                    .sort((a, b) => a.label.localeCompare(b.label))}
                />
              </label>
            )}
          </div>
        )}
        {isDefault && <p className="small">The Default series gives the number when no other series' rule fits.</p>}
        {rule === "export" && <p className="small">An export is an entry whose customer or supplier has the GST type Overseas.</p>}
        {rule === "item_group" && (
          <p className="small">Every line's item must be in this group or a group under it; one other item and the next rule is tried.</p>
        )}
      </Section>
      <Section title="Number">
        <div className="row">
          <label>
            Prefix
            <input
              required
              autoFocus={!!s}
              value={prefix}
              maxLength={20}
              placeholder="e.g. AO/EXP/{YY}/"
              disabled={locked}
              onChange={(e) => setPrefix(e.target.value)}
            />
          </label>
          <label>
            Digits
            <input required type="number" min={3} max={8} value={width} disabled={locked} onChange={(e) => setWidth(e.target.value)} />
          </label>
          {sample && (
            <label>
              First Number
              <input value={sample} disabled />
            </label>
          )}
        </div>
        {!isDefault && s && (
          <label className="check">
            <input type="checkbox" checked={!active} onChange={(e) => setActive(!e.target.checked)} /> Disabled (its rule is
            no longer tried)
          </label>
        )}
        <p className="small">
          Use {"{YY}"} for the fiscal year, for example AO/SI/{"{YY}"}/. A sales invoice, credit note or debit note number
          can be at most 16 characters (letters, digits, / and -). No two series of a company can share a prefix.
          {locked && " Numbers have been given from this series, so its rule, prefix and digits can no longer change."}
        </p>
      </Section>
      <ErrorNote error={error} />
      <div className="buttons">
        <button>Save</button>
        <button type="button" className="link" onClick={props.onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}
