import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import { Combobox } from "./Combobox";
import { ErrorNote } from "./ErrorNote";
import { SidePanel } from "./Master";
import { remembered } from "./MastersMenu";
import { dmy } from "./Reports";

/** The "Share With" box (Sidharth, 2026-12-08, preview mockups/role-dashboards/2): on every
 * entry, under Attachments. A person it is shared with gets a bell notice and counts the entry
 * as their own on their home page. Sharing only shows; it never lets anyone change the entry. */

type Share = { id: number; user: number; name: string; shared_by_name: string; shared_at: string };
type Listing = { rows: Share[]; people: { id: number; name: string; roles: string }[] };

/** On a master shared by every company (an item, a unit) the share belongs to the company
 * being worked in (the picker at the top right); company masters (a ledger) carry their own. */
export function ShareWith(props: { type: string; id: number | null; onChange?: () => void; master?: boolean }) {
  const { type, id, onChange, master } = props;
  const company = master ? remembered() : null;
  const where = company ? `&company=${company}` : "";
  const [data, setData] = useState<Listing | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => {
    if (id === null) return;
    api<Listing>(`v1/shares/?type=${type}&id=${id}${where}`).then(setData, setError);
  }, [type, id, where]);
  useEffect(load, [load]);

  const act = async (run: () => Promise<Listing>) => {
    setBusy(true);
    setError("");
    try {
      setData(await run());
      onChange?.();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const add = (user: string) =>
    user && act(() => api<Listing>("v1/shares/", { type, id, user: Number(user), ...(company ? { company } : {}) }));
  const remove = (s: Share) => act(() => api<Listing>(`v1/shares/${s.id}/`, undefined, "DELETE"));

  const rows = data?.rows ?? [];
  return (
    <SidePanel title="Share With" tag={id === null ? "" : rows.length ? `${rows.length} ${rows.length === 1 ? "person" : "people"}` : "None"}>
      {id === null ? (
        <p className="small">Save first, then share it with the people who should see it on their home page.</p>
      ) : (
        <>
          {rows.map((s) => (
            <div key={s.id} className="share-row">
              <span>
                <b>{s.name}</b>
                <span className="small">
                  Shared{s.shared_by_name ? ` by ${s.shared_by_name}` : ""} on {dmy(s.shared_at.slice(0, 10))}
                </span>
              </span>
              <button type="button" className="link danger no-print" disabled={busy} onClick={() => remove(s)}>
                Remove
              </button>
            </div>
          ))}
          {data && (
            <label className="share-add no-print">
              Add Person
              <Combobox
                ariaLabel="Add Person"
                value=""
                placeholder="Type a name"
                options={data.people.map((p) => ({ value: String(p.id), label: p.roles ? `${p.name} · ${p.roles}` : p.name }))}
                onChange={add}
              />
            </label>
          )}
          <ErrorNote error={error} />
        </>
      )}
    </SidePanel>
  );
}
