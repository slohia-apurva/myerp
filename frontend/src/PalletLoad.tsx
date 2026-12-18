import { useEffect, useState } from "react";
import { Combobox } from "./Combobox";
import { Fold } from "./Master";

/** Pallet Load on the Delivery Note (Sidharth, 2026-12-09, preview
 * mockups/pallet-load/2). Bins, batches and packages are chosen on the lines as
 * before; here each pallet gets rows of item and quantity. One item may spread
 * over several pallets and one pallet may carry several items. Cartons and kg
 * come from the item's units (selling/pallets.py). */

export type PalletLoadData = {
  per_unit: Record<string, { cartons: string | null; carton_name: string; net_kg: string | null; gross_kg: string | null }>;
  pallet_kg: string;
  rows: { pallet_no: number; line: number; qty: string }[];
};
export type PalletRow = { key: number; pallet: number; line: string; qty: string };
export type PalletLine = { id: number; position: number; item_name: string; unit_name: string; sent: number };

let nextKey = 1;
export const palletRowsOf = (load: PalletLoadData | undefined): PalletRow[] =>
  (load?.rows ?? []).map((r) => ({ key: nextKey++, pallet: r.pallet_no, line: String(r.line), qty: r.qty }));
export const palletBody = (rows: PalletRow[], palletKg: string) => ({
  pallet_kg: palletKg || null,
  rows: rows.filter((r) => r.line && Number(r.qty) > 0).map((r) => ({ pallet_no: r.pallet, line: Number(r.line), qty: r.qty })),
});
const tag = (n: number) => `P-${String(n).padStart(2, "0")}`;
const fmt = (n: number, places = 3) => n.toLocaleString("en-IN", { minimumFractionDigits: places, maximumFractionDigits: places });
const qtyText = (n: number) => n.toLocaleString("en-IN", { maximumFractionDigits: 3 });

/** The weights a set of rows comes to; null where an item has no weights. */
export function palletTotals(load: PalletLoadData | undefined, rows: PalletRow[], palletKg: string) {
  const per = load?.per_unit ?? {};
  const row = (r: PalletRow) => {
    const p = per[r.line];
    const q = Number(r.qty) || 0;
    return {
      cartons: p?.cartons != null ? q * Number(p.cartons) : null,
      net: p?.net_kg != null ? q * Number(p.net_kg) : null,
      gross: p?.gross_kg != null ? q * Number(p.gross_kg) : null,
    };
  };
  const numbers = [...new Set(rows.filter((r) => r.line).map((r) => r.pallet))].sort((a, b) => a - b);
  const pallets = numbers.map((no) => {
    const mine = rows.filter((r) => r.pallet === no && r.line).map(row);
    return {
      no,
      cartons: mine.reduce((s, x) => s + (x.cartons ?? 0), 0),
      net: mine.reduce((s, x) => s + (x.net ?? 0), 0),
      gross: mine.reduce((s, x) => s + (x.gross ?? 0), 0) + (Number(palletKg) || 0),
    };
  });
  return {
    row,
    pallets,
    cartons: pallets.reduce((s, p) => s + p.cartons, 0),
    net: pallets.reduce((s, p) => s + p.net, 0),
    gross: pallets.reduce((s, p) => s + p.gross, 0),
  };
}

export function PalletLoadBox(props: {
  load: PalletLoadData | undefined;
  lines: PalletLine[];
  rows: PalletRow[];
  palletKg: string;
  onChange?: (rows: PalletRow[], palletKg: string) => void;
  /** After Submit: the box saves by itself. */
  onSave?: () => void;
  saving?: boolean;
  dirty?: boolean;
}) {
  const { load, lines, rows, palletKg, onChange } = props;
  const edit = !!onChange;
  const set = (next: PalletRow[]) => onChange?.(next, palletKg);
  const sent = new Map(lines.map((l) => [String(l.id), l]));
  const onPallets = (line: string, except?: number) =>
    rows.filter((r) => r.line === line && r.key !== except).reduce((s, r) => s + (Number(r.qty) || 0), 0);
  const leftOf = (line: string, except?: number) => (sent.get(line)?.sent ?? 0) - onPallets(line, except);
  const numbers = [...new Set(rows.map((r) => r.pallet))].sort((a, b) => a - b);
  const totals = palletTotals(load, rows, palletKg);
  const byNo = new Map(totals.pallets.map((p) => [p.no, p]));
  const firstLeft = () => lines.find((l) => leftOf(String(l.id)) > 0);
  const addRow = (pallet: number) => {
    const l = firstLeft();
    set([...rows, { key: nextKey++, pallet, line: l ? String(l.id) : "", qty: l ? String(+leftOf(String(l.id)).toFixed(3)) : "" }]);
  };
  const addPallet = () => addRow((numbers.length ? Math.max(...numbers) : 0) + 1);
  const change = (key: number, patch: Partial<PalletRow>) =>
    set(
      rows.map((r) => {
        if (r.key !== key) return r;
        const next = { ...r, ...patch };
        // A new item fills with what is still left of it.
        if (patch.line !== undefined && patch.line) next.qty = String(Math.max(+leftOf(patch.line, key).toFixed(3), 0));
        return next;
      }),
    );
  const removePallet = (no: number) => set(rows.filter((r) => r.pallet !== no));
  const options = lines.filter((l) => l.sent > 0).map((l) => ({ value: String(l.id), label: `${l.position}. ${l.item_name}` }));
  const check = lines.filter((l) => l.sent > 0 || onPallets(String(l.id)) > 0);
  const allDone = check.every((l) => Math.abs(leftOf(String(l.id))) < 1e-9);
  const summary = numbers.length
    ? `${numbers.length} ${numbers.length === 1 ? "pallet" : "pallets"} · ${fmt(totals.gross)} kg gross${allDone ? "" : " · not all loaded"}`
    : "No pallets (goods go loose)";
  return (
    <Fold title="Pallet Load" open={numbers.length > 0 || props.dirty} summary={summary}>
      {numbers.length > 0 && (
        <div className="table-scroll">
          <table className="grid po-lines pallet-load">
            <thead>
              <tr>
                <th>Pallet</th>
                <th>Item</th>
                <th className="num">Qty</th>
                <th className="num">Cartons</th>
                <th className="num">Net Kg</th>
                <th className="num">Gross Kg</th>
                {edit && <th />}
              </tr>
            </thead>
            <tbody>
              {numbers.map((no, k) => {
                const mine = rows.filter((r) => r.pallet === no);
                const p = byNo.get(no);
                return [
                  ...mine.map((r, i) => {
                    const w = totals.row(r);
                    const l = sent.get(r.line);
                    return (
                      <tr key={r.key}>
                        {i === 0 && (
                          <td rowSpan={mine.length + (edit ? 1 : 0)} className="pallet-cell">
                            <b>{tag(k + 1)}</b>
                            {p && <div className="small">gross {fmt(p.gross)} kg</div>}
                            {edit && (
                              <button type="button" className="link danger" onClick={() => removePallet(no)}>
                                Remove Pallet
                              </button>
                            )}
                          </td>
                        )}
                        <td>
                          {edit ? (
                            <Combobox value={r.line} onChange={(v) => change(r.key, { line: v })} options={options} ariaLabel={`Item on ${tag(k + 1)}`} />
                          ) : (
                            l?.item_name
                          )}
                        </td>
                        <td className="num">
                          {edit ? (
                            <input className="num" inputMode="decimal" value={r.qty} onChange={(e) => change(r.key, { qty: e.target.value })} />
                          ) : (
                            qtyText(Number(r.qty))
                          )}{" "}
                          {l?.unit_name}
                        </td>
                        <td className="num">{w.cartons == null ? "–" : qtyText(w.cartons)}</td>
                        <td className="num">{w.net == null ? "–" : fmt(w.net)}</td>
                        <td className="num">{w.gross == null ? "–" : fmt(w.gross)}</td>
                        {edit && (
                          <td>
                            <button type="button" className="link danger" title="Remove this item from the pallet" onClick={() => set(rows.filter((x) => x.key !== r.key))}>
                              ✕
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  }),
                  ...(edit
                    ? [
                        <tr key={`add-${no}`}>
                          <td colSpan={6}>
                            <button type="button" className="link" onClick={() => addRow(no)}>
                              + Add Item to {tag(k + 1)}
                            </button>
                          </td>
                        </tr>,
                      ]
                    : []),
                ];
              })}
              <tr className="total">
                <td>
                  <b>
                    {numbers.length} {numbers.length === 1 ? "pallet" : "pallets"}
                  </b>
                </td>
                <td />
                <td />
                <td className="num">
                  <b>{qtyText(totals.cartons)}</b>
                </td>
                <td className="num">
                  <b>{fmt(totals.net)}</b>
                </td>
                <td className="num">
                  <b>{fmt(totals.gross)}</b>
                </td>
                {edit && <td />}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {edit ? (
        <div className="item-fields">
          <label>
            Pallet Weight Kg
            <input className="num" inputMode="decimal" value={palletKg} onChange={(e) => onChange?.(rows, e.target.value)} />
            <span className="small">The empty pallet's own weight, added to each pallet's gross</span>
          </label>
        </div>
      ) : (
        palletKg && <p className="small">Pallet weight {palletKg} kg each, in the gross.</p>
      )}
      {edit && (
        <p>
          <button type="button" className="link" onClick={addPallet} disabled={!firstLeft() && options.length === 0}>
            + Add Pallet
          </button>
          {props.onSave && (
            <>
              {" "}
              <button type="button" disabled={props.saving} onClick={props.onSave}>
                {props.saving ? "Saving…" : "Save Pallet Load"}
              </button>
            </>
          )}
        </p>
      )}
      {check.length > 0 && numbers.length > 0 && (
        <div className="table-scroll">
          <table className="grid">
            <thead>
              <tr>
                <th>Item</th>
                <th className="num">Sent</th>
                <th className="num">On Pallets</th>
                <th className="num">Left</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {check.map((l) => {
                const on = onPallets(String(l.id));
                const left = l.sent - on;
                const where = numbers.filter((no) => rows.some((r) => r.pallet === no && r.line === String(l.id))).map((no) => tag(numbers.indexOf(no) + 1));
                return (
                  <tr key={l.id}>
                    <td>
                      {l.position}. {l.item_name}
                    </td>
                    <td className="num">
                      {qtyText(l.sent)} {l.unit_name}
                    </td>
                    <td className="num">
                      {qtyText(on)} {l.unit_name}
                      {where.length > 0 && <span className="small"> ({where.join(", ")})</span>}
                    </td>
                    <td className={left < -1e-9 ? "num error" : "num"}>{qtyText(left)}</td>
                    <td>{Math.abs(left) < 1e-9 ? <span className="pill on">✓</span> : left < 0 ? <span className="error">more than sent</span> : ""}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <p className="small">
        {edit
          ? '"+ Add Pallet", then pick the item and its quantity: it fills with what is still left of that item; change it when the item spreads over another pallet. "+ Add Item to …" puts another item on the same pallet. Cartons and kg come from the item\'s units (Items › Units). Pallets fill "Packages" and "Gross Weight" under Transport. Leave the box empty when goods go loose.'
          : "Cartons and kg come from the item's units (Items › Units). Print the Packing List or Pallet Labels from Print ▾."}
        {totals.pallets.length > 0 && lines.some((l) => !load?.per_unit[String(l.id)]?.gross_kg) && " Items with no weight in Items › Units show –."}
      </p>
    </Fold>
  );
}

/** Pallet Load on the Sales Invoice (Sidharth, 2026-12-17, previews
 * mockups/export-docs/10-12), moved here from the Delivery Note. Rows put so
 * much of a line, from one of its batches, on a pallet (or, stuffed loose, a
 * loading line); quantities in the item's stock unit. Carton numbers run 1, 2,
 * 3 … in pallet order (selling/invoice_pallets.py). Saves by itself: it posts
 * nothing, so it stays open after Submit. */
export type InvoiceLoad = {
  load_type: "pallet" | "loose";
  pallet_kg: string;
  sizes: Record<string, string>;
  lines: Record<
    string,
    {
      position: number;
      item_name: string;
      item_number: string;
      unit_name: string;
      sent: string;
      batches: { id: number; number: string; qty: string }[];
      cartons: string | null;
      carton_name: string;
      net_kg: string | null;
      gross_kg: string | null;
    }
  >;
  rows: { pallet_no: number; line: number; batch: number | null; qty: string; carton_nos: string }[];
  pallets: { pallet_no: number; gross_kg: string }[];
};
type LoadRow = { key: number; pallet: number; line: string; batch: string; qty: string; cartonNos: string };

export function InvoicePalletLoad(props: { load: InvoiceLoad; edit: boolean; onSave: (body: object) => Promise<boolean> }) {
  const { load, edit } = props;
  const fromLoad = (l: InvoiceLoad): LoadRow[] =>
    l.rows.map((r) => ({ key: nextKey++, pallet: r.pallet_no, line: String(r.line), batch: r.batch ? String(r.batch) : "", qty: r.qty, cartonNos: r.carton_nos }));
  const [rows, setRows] = useState<LoadRow[]>(() => fromLoad(load));
  const [loose, setLoose] = useState(load.load_type === "loose");
  const [palletKg, setPalletKg] = useState(load.pallet_kg);
  const [sizes, setSizes] = useState<Record<string, string>>(load.sizes);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    setRows(fromLoad(load));
    setLoose(load.load_type === "loose");
    setPalletKg(load.pallet_kg);
    setSizes(load.sizes);
    setDirty(false);
  }, [load]);
  const lines = load.lines;
  const ids = Object.keys(lines).sort((a, b) => lines[a].position - lines[b].position);
  const change = (next: LoadRow[]) => {
    setRows(next);
    setDirty(true);
  };
  const letter = loose ? "L" : "P";
  const one = loose ? "Loading Line" : "Pallet";
  const tagOf = (k: number) => `${letter}-${String(k).padStart(2, "0")}`;
  const numbers = [...new Set(rows.map((r) => r.pallet))].sort((a, b) => a - b);
  const loaded = (line: string, batch: string | null, except?: number) =>
    rows.filter((r) => r.line === line && (batch === null || r.batch === batch) && r.key !== except).reduce((s, r) => s + (Number(r.qty) || 0), 0);
  const leftOf = (line: string, batch: string, except?: number) => {
    const l = lines[line];
    if (!l) return 0;
    const b = l.batches.find((x) => String(x.id) === batch);
    return (b ? Number(b.qty) - loaded(line, batch, except) : Number(l.sent) - loaded(line, null, except));
  };
  /** The first line and batch with something still to load. */
  const firstLeft = (): { line: string; batch: string } | null => {
    for (const id of ids) {
      const l = lines[id];
      if (l.batches.length) {
        for (const b of l.batches) if (leftOf(id, String(b.id)) > 1e-9) return { line: id, batch: String(b.id) };
      } else if (leftOf(id, "") > 1e-9) return { line: id, batch: "" };
    }
    return null;
  };
  const addRow = (pallet: number) => {
    const f = firstLeft();
    change([...rows, { key: nextKey++, pallet, line: f?.line ?? "", batch: f?.batch ?? "", qty: f ? String(+leftOf(f.line, f.batch).toFixed(3)) : "", cartonNos: "" }]);
  };
  const addPallet = () => addRow((numbers.length ? Math.max(...numbers) : 0) + 1);
  const patch = (key: number, p: Partial<LoadRow>) =>
    change(
      rows.map((r) => {
        if (r.key !== key) return r;
        const next = { ...r, ...p };
        if (p.line !== undefined) next.batch = lines[p.line]?.batches[0] ? String(lines[p.line].batches[0].id) : "";
        if (p.line !== undefined || p.batch !== undefined) next.qty = String(Math.max(+leftOf(next.line, next.batch, key).toFixed(3), 0));
        return next;
      }),
    );
  const per = (r: LoadRow) => {
    const l = lines[r.line];
    const q = Number(r.qty) || 0;
    return {
      cartons: l?.cartons != null ? q * Number(l.cartons) : null,
      net: l?.net_kg != null ? q * Number(l.net_kg) : null,
      gross: l?.gross_kg != null ? q * Number(l.gross_kg) : null,
    };
  };
  const kgEach = loose ? 0 : Number(palletKg) || 0;
  const palletGross = (no: number) => rows.filter((r) => r.pallet === no).reduce((s, r) => s + (per(r).gross ?? 0), 0) + kgEach;
  const total = rows.reduce(
    (s, r) => {
      const w = per(r);
      return { cartons: s.cartons + (w.cartons ?? 0), net: s.net + (w.net ?? 0), gross: s.gross + (w.gross ?? 0) };
    },
    { cartons: 0, net: 0, gross: numbers.length * kgEach },
  );
  const check = ids.map((id) => ({ id, l: lines[id], on: loaded(id, null), left: Number(lines[id].sent) - loaded(id, null) }));
  const allDone = check.every((c) => Math.abs(c.left) < 1e-9);
  const save = async () => {
    setSaving(true);
    const ok = await props.onSave({
      load_type: loose ? "loose" : "pallet",
      pallet_kg: palletKg || null,
      sizes: Object.fromEntries(numbers.map((no) => [String(no), sizes[String(no)] ?? ""])),
      rows: rows.filter((r) => r.line && Number(r.qty) > 0).map((r) => ({ pallet_no: r.pallet, line: Number(r.line), batch: r.batch ? Number(r.batch) : null, qty: r.qty })),
    });
    setSaving(false);
    if (ok) setDirty(false);
  };
  const lineOptions = ids.map((id) => ({ value: id, label: `${lines[id].position}. ${lines[id].item_name}` }));
  const many = loose ? "loading lines" : "pallets";
  const summary = numbers.length
    ? `${numbers.length} ${numbers.length === 1 ? one.toLowerCase() : many} · ${qtyText(total.cartons)} cartons · ${fmt(total.gross)} kg gross${allDone ? "" : " · not all loaded"}`
    : "Nothing loaded yet";
  return (
    <Fold title="Pallet Load" open={numbers.length > 0 || dirty} summary={summary}>
      {edit ? (
        <div className="item-fields">
          <label>
            Load Type
            <Combobox
              value={loose ? "loose" : "pallet"}
              onChange={(v) => {
                setLoose(v === "loose");
                setDirty(true);
              }}
              options={[
                { value: "pallet", label: "Palletised (P-01 …)" },
                { value: "loose", label: "Loose, in loading lines (L-01 …)" },
              ]}
              ariaLabel="Load Type"
            />
          </label>
          {!loose && (
            <label>
              Pallet Weight Kg
              <input
                className="num"
                inputMode="decimal"
                value={palletKg}
                onChange={(e) => {
                  setPalletKg(e.target.value);
                  setDirty(true);
                }}
              />
              <span className="small">The empty pallet's own weight, added to each pallet's gross</span>
            </label>
          )}
        </div>
      ) : (
        <p className="small">
          {loose ? "Loose, in loading lines." : `Palletised${palletKg ? `, pallet weight ${palletKg} kg each, in the gross` : ""}.`}
        </p>
      )}
      {numbers.length > 0 && (
        <div className="table-scroll">
          <table className="grid po-lines pallet-load">
            <thead>
              <tr>
                <th>{one}</th>
                <th>Item</th>
                <th>Batch</th>
                <th className="num">Qty</th>
                <th>Carton Nos</th>
                <th className="num">Cartons</th>
                <th className="num">Net Kg</th>
                <th className="num">Gross Kg</th>
                {edit && <th />}
              </tr>
            </thead>
            <tbody>
              {numbers.map((no, k) => {
                const mine = rows.filter((r) => r.pallet === no);
                return [
                  ...mine.map((r, i) => {
                    const w = per(r);
                    const l = lines[r.line];
                    const batchOptions = (l?.batches ?? []).map((b) => ({ value: String(b.id), label: `${b.number} (${qtyText(Number(b.qty))} ${l.unit_name})` }));
                    return (
                      <tr key={r.key}>
                        {i === 0 && (
                          <td rowSpan={mine.length + (edit ? 1 : 0)} className="pallet-cell">
                            <b>{tagOf(k + 1)}</b>
                            <div className="small">gross {fmt(palletGross(no))} kg</div>
                            {!loose &&
                              (edit ? (
                                <input
                                  aria-label={`Size of ${tagOf(k + 1)}`}
                                  placeholder="Size cm, 120x80x150"
                                  value={sizes[String(no)] ?? ""}
                                  onChange={(e) => {
                                    setSizes({ ...sizes, [String(no)]: e.target.value });
                                    setDirty(true);
                                  }}
                                />
                              ) : (
                                sizes[String(no)] && <div className="small">{sizes[String(no)]} cm</div>
                              ))}
                            {edit && (
                              <button type="button" className="link danger" onClick={() => change(rows.filter((x) => x.pallet !== no))}>
                                Remove {one}
                              </button>
                            )}
                          </td>
                        )}
                        <td>{edit ? <Combobox value={r.line} onChange={(v) => patch(r.key, { line: v })} options={lineOptions} ariaLabel={`Item on ${tagOf(k + 1)}`} /> : l?.item_name}</td>
                        <td>
                          {edit && batchOptions.length > 0 ? (
                            <Combobox value={r.batch} onChange={(v) => patch(r.key, { batch: v })} options={batchOptions} ariaLabel={`Batch on ${tagOf(k + 1)}`} />
                          ) : (
                            (l?.batches.find((b) => String(b.id) === r.batch)?.number ?? "")
                          )}
                        </td>
                        <td className="num">
                          {edit ? (
                            <input className="num" inputMode="decimal" value={r.qty} onChange={(e) => change(rows.map((x) => (x.key === r.key ? { ...x, qty: e.target.value } : x)))} />
                          ) : (
                            qtyText(Number(r.qty))
                          )}{" "}
                          {l?.unit_name}
                        </td>
                        <td>{dirty ? "" : r.cartonNos}</td>
                        <td className="num">
                          {w.cartons == null ? "–" : qtyText(w.cartons)} {l?.carton_name}
                        </td>
                        <td className="num">{w.net == null ? "–" : fmt(w.net)}</td>
                        <td className="num">{w.gross == null ? "–" : fmt(w.gross)}</td>
                        {edit && (
                          <td>
                            <button type="button" className="link danger" title={`Remove this row from the ${one.toLowerCase()}`} onClick={() => change(rows.filter((x) => x.key !== r.key))}>
                              ✕
                            </button>
                          </td>
                        )}
                      </tr>
                    );
                  }),
                  ...(edit
                    ? [
                        <tr key={`add-${no}`}>
                          <td colSpan={8}>
                            <button type="button" className="link" onClick={() => addRow(no)}>
                              + Add Item to {tagOf(k + 1)}
                            </button>
                          </td>
                        </tr>,
                      ]
                    : []),
                ];
              })}
              <tr className="total">
                <td>
                  <b>
                    {numbers.length} {numbers.length === 1 ? one.toLowerCase() : many}
                  </b>
                </td>
                <td />
                <td />
                <td />
                <td />
                <td className="num">
                  <b>{qtyText(total.cartons)}</b>
                </td>
                <td className="num">
                  <b>{fmt(total.net)}</b>
                </td>
                <td className="num">
                  <b>{fmt(total.gross)}</b>
                </td>
                {edit && <td />}
              </tr>
            </tbody>
          </table>
        </div>
      )}
      {edit && (
        <p>
          <button type="button" className="link" onClick={addPallet} disabled={!firstLeft()}>
            + Add {one}
          </button>{" "}
          <button type="button" disabled={saving || !dirty} onClick={save}>
            {saving ? "Saving…" : "Save Pallet Load"}
          </button>
        </p>
      )}
      {numbers.length > 0 && (
        <div className="table-scroll">
          <table className="grid">
            <thead>
              <tr>
                <th>Item</th>
                <th className="num">Going Out</th>
                <th className="num">Loaded</th>
                <th className="num">Left</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {check.map(({ id, l, on, left }) => (
                <tr key={id}>
                  <td>
                    {l.position}. {l.item_name}
                  </td>
                  <td className="num">
                    {qtyText(Number(l.sent))} {l.unit_name}
                  </td>
                  <td className="num">
                    {qtyText(on)} {l.unit_name}
                  </td>
                  <td className={left < -1e-9 ? "num error" : "num"}>{qtyText(left)}</td>
                  <td>{Math.abs(left) < 1e-9 ? <span className="pill on">✓</span> : left < 0 ? <span className="error">more than going out</span> : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small">
        {edit
          ? `"+ Add ${one}", then pick the item and batch: the quantity fills with what is still left of that batch; lower it when the batch spreads over another ${one.toLowerCase()}. Quantities are in the item's stock unit. Carton numbers run 1, 2, 3 … in ${one.toLowerCase()} order and show after "Save Pallet Load". Cartons and kg come from the item's units (Items › Units).`
          : "Cartons and kg come from the item's units (Items › Units). Print the Packing List, Unloading Sheet or Pallet Labels from Print ▾."}
      </p>
    </Fold>
  );
}
