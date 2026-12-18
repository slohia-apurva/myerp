import { useState } from "react";
import type { SignedIn } from "./api";
import { PageHeader } from "./Brand";
import { usePrintMenu } from "./Exchange";
import { Cells, useColumns, type Column } from "./Columns";
import { SidePanel, SideRows } from "./Master";
import { openRequestAddition } from "./RequestAddition";
import { ColumnSearch } from "./ColumnSearch";

import { usePorts, type Port } from "./ExportMasters";

// The list's columns; "Choose Columns…" in Actions ▾ picks and orders them for each person.
const PORT_COLUMNS: Column<Port>[] = [
  { key: "code", label: "Code", fixed: true, cell: (p) => p.code },
  { key: "name", label: "Port", standard: true, cell: (p) => p.name },
  { key: "country", label: "Country", standard: true, cell: (p) => p.country },
  { key: "kind", label: "Type", standard: true, cell: (p) => p.kind_label },
];

/** Masters > ImExp > Ports (Sidharth, 2026-12-17): the central list of sea ports, airports and
 * container depots that export documents name. The details of the clicked row are on the right.
 * Nobody changes a port here: MyERP keeps the list. */
export function PortsPage({ session }: { session: SignedIn }) {
  const rows = usePorts();
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<string | null>(null);
  const columns = useColumns("ports", PORT_COLUMNS, { sort: false });
  const printing = usePrintMenu({ title: "Ports", scope: q ? `Search: ${q}` : "" });
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = rows.filter((c) => words.every((w) => `${c.code} ${c.name} ${c.country} ${c.kind_label}`.toLowerCase().includes(w)));
  const chosen = rows.find((c) => c.code === selected) ?? null;
  return (
    <section className="page">
      <PageHeader
        title="Ports"
        actions={
          <>
            {session.permissions.includes("masters.edit") && (
              <button type="button" onClick={() => openRequestAddition("port")}>
                Request Addition
              </button>
            )}
            {printing.menu([...printing.items, columns.item])}
          </>
        }
        sub={`${rows.length} port${rows.length === 1 ? "" : "s"} · kept centrally by MyERP, the same for every company. Picked on an overseas customer and printed on export documents.`}
      />
      {printing.panel}
      {columns.panel}
      <div className="side-layout">
        <div className="side-main">
          <input
            type="search"
            placeholder="Search by code, port or country"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <table className="pick">
            <thead>
              <ColumnSearch key={columns.shown.map((c) => c.key).join(",")} />
              <tr>
                {columns.shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined}>
                    {c.label}
                  </th>
                ))}
                </tr>
            </thead>
            <tbody>
              {shown.map((c) => (
                <tr key={c.code} className={selected === c.code ? "selected" : ""} onClick={() => setSelected(c.code)}>
                  <Cells shown={columns.shown} row={c} />
                </tr>
              ))}
              {shown.length === 0 && (
                <tr>
                  <td colSpan={columns.shown.length} className="small">
                    Nothing matches.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <div className="side-col">
          <SidePanel title="Port Details">
            {chosen ? (
              <SideRows
                rows={[
                  ["Code", chosen.code],
                  ["Port", chosen.name],
                  ["Country", chosen.country],
                  ["Type", chosen.kind_label],
                ]}
              />
            ) : (
              <p className="small">Click a port to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="About This List">
            <p className="small">
              MyERP keeps this list for every company, so ports cannot be added or changed here. Indian ports carry
              their customs code (INCCU1 Kolkata Sea), others their UN/LOCODE (DEHAM Hamburg). If one is missing,
              click "Request Addition".
            </p>
          </SidePanel>
        </div>
      </div>
    </section>
  );
}
