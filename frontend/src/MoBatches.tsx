import { useEffect, useState } from "react";
import { api } from "./api";
import { BatchLink } from "./BatchLink";
import { ErrorNote } from "./ErrorNote";

/** "Free Stock By Batch" under a material line of a draft Manufacturing Order (Sidharth, 2026-12-14,
 * preview 11b in mockups/manufacturing): the material's free stock one row per bin and batch, in the
 * pick rule's order (earliest expiry, then oldest received). A tick takes the batch's whole free
 * quantity; unticked, the typed quantity is taken, whole bags first. What is chosen is held for the
 * order from Save; other orders and pick lists holding stock show greyed with who holds it.
 * Quantities are in the item's stock unit. */

export type ChosenRow = {
  location: number;
  batch: number | null;
  package: number | null;
  qty: string;
};
type Spot = {
  location: number;
  location_name: string;
  area_name: string;
  batch: number | null;
  batch_number: string;
  expiry: string | null;
  package: number | null;
  package_number: string;
  free: string;
};
type Held = {
  location_name: string;
  area_name: string;
  batch_number: string;
  expiry: string | null;
  qty: string;
  held_for: string;
};
type Found = {
  spots: Spot[];
  held: Held[];
  factor: string;
  stock_unit_name: string;
};
type Group = { key: string; first: Spot; spots: Spot[]; free: number };

const plain = (n: number) => String(Number(n.toFixed(3)));
const shortDate = (iso: string | null) =>
  iso ? iso.slice(0, 10).split("-").reverse().join("-") : "";
const keyOf = (r: { location: number; batch: number | null }) =>
  `${r.location}|${r.batch ?? ""}`;
const where = (area: string, bin: string) =>
  [area, bin].filter((x, n, all) => x && all.indexOf(x) === n).join(" › ");

function groups(spots: Spot[]): Group[] {
  const out: Group[] = [];
  for (const s of spots) {
    const k = keyOf(s);
    let g = out.find((x) => x.key === k);
    if (!g) out.push((g = { key: k, first: s, spots: [], free: 0 }));
    g.spots.push(s);
    g.free += Number(s.free);
  }
  return out;
}

/** Take `qty` from a group: whole bags first, in the rule's order, then part of the next. */
function spread(g: Group, qty: number): ChosenRow[] {
  const rows: ChosenRow[] = [];
  let left = qty;
  for (const s of g.spots) {
    if (left <= 1e-9) break;
    const take = Math.min(Number(s.free), left);
    left -= take;
    rows.push({
      location: s.location,
      batch: s.batch,
      package: s.package,
      qty: plain(take),
    });
  }
  return rows;
}

export const chosenTotal = (rows: ChosenRow[] | undefined) =>
  (rows ?? []).reduce((t, r) => t + (Number(r.qty) || 0), 0);

export function MoBatches(props: {
  companyId: number;
  query: string; // item, unit, branch, materials_from, customer, order
  need: number; // in the line's unit
  rows: ChosenRow[];
  onChange: (rows: ChosenRow[]) => void;
  itemName: string;
}) {
  const [found, setFound] = useState<Found | null>(null);
  const [error, setError] = useState<unknown>("");
  const [typed, setTyped] = useState<Record<string, string>>({});
  useEffect(() => {
    setError("");
    api<Found>(
      `v1/companies/${props.companyId}/manufacturing-orders/batches/?${props.query}`,
    ).then(setFound, (err) => setError(err));
  }, [props.companyId, props.query]);
  if (error) return <ErrorNote error={error} />;
  if (!found) return <p className="small">Reading the free stock…</p>;
  const unit = found.stock_unit_name;
  const needStock = props.need * Number(found.factor || 1);
  const all = groups(found.spots);
  const qtyIn = (g: Group) =>
    props.rows
      .filter((r) => keyOf(r) === g.key)
      .reduce((t, r) => t + Number(r.qty), 0);
  const setGroup = (g: Group, qty: number) =>
    props.onChange([
      ...props.rows.filter((r) => keyOf(r) !== g.key),
      ...spread(g, Math.max(0, Math.min(qty, g.free))),
    ]);
  const ticked = (g: Group) => g.free > 0 && qtyIn(g) >= g.free - 1e-9;
  const tick = (g: Group) => {
    setTyped((t) => ({ ...t, [g.key]: "" }));
    setGroup(g, ticked(g) ? 0 : g.free);
  };
  const allTicked = all.length > 0 && all.every(ticked);
  const tickAll = () => {
    setTyped({});
    props.onChange(allTicked ? [] : all.flatMap((g) => spread(g, g.free)));
  };
  const byRule = () => {
    setTyped({});
    let left = needStock;
    const rows: ChosenRow[] = [];
    for (const g of all) {
      if (left <= 1e-9) break;
      const take = Math.min(g.free, left);
      left -= take;
      rows.push(...spread(g, take));
    }
    props.onChange(rows);
  };
  const total = chosenTotal(props.rows);
  const bags = props.rows.filter((r) => r.package != null);
  const fullBags = bags.filter((r) =>
    found.spots.some(
      (s) =>
        s.package === r.package &&
        Math.abs(Number(s.free) - Number(r.qty)) < 1e-9,
    ),
  ).length;
  const gap = total - needStock;
  return (
    <div className="mo-batches">
      <div className="mo-batches-head">
        <b>Free Stock By Batch · {props.itemName}</b>
        <span className="buttons">
          <button
            type="button"
            className="link"
            onClick={byRule}
            disabled={!all.length}
          >
            Pick By Rule
          </button>
          <button
            type="button"
            className="link"
            onClick={() => (setTyped({}), props.onChange([]))}
            disabled={!props.rows.length}
          >
            Untick All
          </button>
        </span>
      </div>
      <table className="grid pick-choose">
        <thead>
          <tr>
            <th className="pick-tick">
              <input
                type="checkbox"
                aria-label="Tick all batches"
                checked={allTicked}
                disabled={!all.length}
                onChange={tickAll}
              />
            </th>
            <th>Batch</th>
            <th>Expiry</th>
            <th>Area › Bin</th>
            <th className="num">Bags</th>
            <th className="num">Free {unit}</th>
            <th className="num">Take {unit}</th>
            <th>Held For</th>
          </tr>
        </thead>
        <tbody>
          {all.length === 0 && !found.held.length && (
            <tr>
              <td colSpan={8} className="small">
                No free stock of this material here. It is picked once stock
                comes in.
              </td>
            </tr>
          )}
          {all.map((g) => {
            const got = qtyIn(g);
            const on = ticked(g);
            const inBags = g.spots.filter((s) => s.package != null);
            const takenBags = props.rows.filter(
              (r) => keyOf(r) === g.key && r.package != null,
            ).length;
            return (
              <tr key={g.key} className={got > 0 ? "pick-on" : ""}>
                <td className="pick-tick">
                  <input
                    type="checkbox"
                    aria-label={`Take all of batch ${g.first.batch_number || "without batch"}`}
                    checked={on}
                    onChange={() => tick(g)}
                  />
                </td>
                <td>
                  <BatchLink
                    id={g.first.batch}
                    number={g.first.batch_number}
                    newTab
                  />
                </td>
                <td>{shortDate(g.first.expiry)}</td>
                <td>{where(g.first.area_name, g.first.location_name)}</td>
                <td className="num">
                  {inBags.length ? `${takenBags} of ${inBags.length}` : ""}
                </td>
                <td className="num">{plain(g.free)}</td>
                <td className="num">
                  <input
                    className="num"
                    inputMode="decimal"
                    aria-label={`Take from batch ${g.first.batch_number}`}
                    disabled={on}
                    value={
                      on
                        ? plain(g.free)
                        : (typed[g.key] ?? (got ? plain(got) : ""))
                    }
                    placeholder="0"
                    onChange={(ev) => {
                      setTyped((t) => ({ ...t, [g.key]: ev.target.value }));
                      setGroup(g, Number(ev.target.value) || 0);
                    }}
                    style={{ width: 100 }}
                  />
                  {on && <div className="small">all, ticked</div>}
                </td>
                <td>
                  {got > 0 && <span className="pill on">This order</span>}
                </td>
              </tr>
            );
          })}
          {found.held.map((h, n) => (
            <tr key={`h${n}`} className="mo-batches-held">
              <td />
              <td>{h.batch_number}</td>
              <td>{shortDate(h.expiry)}</td>
              <td>{where(h.area_name, h.location_name)}</td>
              <td />
              <td className="num">{h.qty}</td>
              <td className="num">—</td>
              <td>{h.held_for}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <td colSpan={6}>
              <b>
                Chosen {fullBags} full {fullBags === 1 ? "bag" : "bags"}
                {bags.length > fullBags
                  ? ` + ${bags.length - fullBags} part ${bags.length - fullBags === 1 ? "bag" : "bags"}`
                  : ""}{" "}
                · {plain(total)} {unit} of {plain(needStock)} {unit} needed
              </b>
            </td>
            <td className="num" colSpan={2}>
              {Math.abs(gap) < 1e-9 ? (
                <b className="mo-batches-ok">✓</b>
              ) : gap > 0 ? (
                <b className="error">{plain(gap)} more than needed</b>
              ) : (
                <span className={total ? "error" : "small"}>
                  {total
                    ? `${plain(-gap)} short`
                    : "Picked by the rule on Submit"}
                </span>
              )}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
