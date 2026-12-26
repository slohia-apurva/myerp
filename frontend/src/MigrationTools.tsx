import { FormEvent, useEffect, useState } from "react";
import { api, type SignedIn, upload } from "./api";
import { PageHeader, Section } from "./Brand";
import type { Company } from "./Companies";
import { openTab } from "./Master";
import { ErrorNote } from "./ErrorNote";

/**
 * Admin › Migration Tools (Sidharth, 2026-11-21): imports from the program a
 * customer is leaving, kept apart from the everyday screens. Shown while the
 * customer's "Migration Tools" switch is on (Owner Console › Customers); platform
 * admins untick it after the cutover. More tools join the list as they are built.
 */
export function MigrationToolsPage(props: { session: SignedIn }) {
  const [open, setOpen] = useState(false);
  const [parties, setParties] = useState(false);
  const [companies, setCompanies] = useState<Company[]>([]);
  useEffect(() => {
    api<Company[]>("v1/companies/").then(setCompanies, () => setCompanies([]));
  }, []);
  return (
    <section className="page">
      <PageHeader
        title="Migration Tools"
        sub="Bring your masters across from the program you are leaving. Every file is checked first, row by row, and nothing is saved until every row is right."
      />
      <Section title="From ERPNext">
        <table>
          <thead>
            <tr>
              <th>What</th>
              <th>File From ERPNext</th>
              <th className="no-print" />
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Items</td>
              <td>Item list › Menu › Export: "Select All" and the child tables "UOMs" and "Taxes", Excel</td>
              <td>
                <button type="button" onClick={() => setOpen(true)}>
                  Import Items…
                </button>
              </td>
            </tr>
            <tr>
              <td>Customers and suppliers</td>
              <td>
                The Customer, Supplier, Address and Contact lists, each by Menu › Export: "Select All" and the child
                tables ("Links", and for contacts "Email IDs" and "Contact Numbers"), Excel
              </td>
              <td>
                <button type="button" onClick={() => setParties(true)}>
                  Import Customers And Suppliers…
                </button>
              </td>
            </tr>
            <tr>
              <td>Entries since the books began</td>
              <td>
                One Excel file a month, made from the ERPNext database backup, plus a name map for warehouses and
                accounts. Owner only. Each company:
              </td>
              <td>
                {companies.map((c) => (
                  <div key={c.id}>
                    <b>{c.name}</b>{" "}
                    {props.session.user.is_owner && (
                      <button type="button" className="link" onClick={() => openTab(`#/companies/${c.id}/erpnext-import`)}>
                        Import Months…
                      </button>
                    )}
                    <button type="button" className="link" onClick={() => openTab(`#/companies/${c.id}/erpnext-entries`)}>
                      See Entries
                    </button>
                  </div>
                ))}
              </td>
            </tr>
          </tbody>
        </table>
        <p className="small">
          Opening stock is entered batch by batch and bin by bin on Entry › Stock › Opening Stock (Owner only), which
          also reads an Excel sheet. More tools join this list as they are built.
        </p>
      </Section>
      {open && <ErpnextItems onClose={() => setOpen(false)} />}
      {parties && <ErpnextParties onClose={() => setParties(false)} />}
    </section>
  );
}

type Part = {
  rows: number;
  new: number;
  changed: number;
  same: number;
  errors: { sheet: string; row: number; messages: string[] }[];
  saved: boolean;
  notes?: string[];
  part: number;
  parts: number;
  items: number;
};

type Totals = { items: number; new: number; changed: number; same: number; errors: Part["errors"]; notes: string[] };

function plural(n: number, word: string) {
  return `${n.toLocaleString("en-IN")} ${word}${n === 1 ? "" : "s"}`;
}

/** ERPNext's Item export, read as it is, with a name map for groups and units,
 * checked and then imported a part at a time (the server reads 500 items per call). */
function ErpnextItems(props: { onClose: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [nameMap, setNameMap] = useState<File | null>(null);
  const [skipDisabled, setSkipDisabled] = useState(true);
  const [deliveryHsn, setDeliveryHsn] = useState("");
  const [checked, setChecked] = useState<Totals | null>(null);
  const [imported, setImported] = useState<Totals | null>(null);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");

  const changed = () => {
    setChecked(null);
    setImported(null);
  };

  const run = async (commit: boolean) => {
    if (!file) return;
    setError("");
    const totals: Totals = { items: 0, new: 0, changed: 0, same: 0, errors: [], notes: [] };
    let parts = 1;
    try {
      for (let part = 0; part < parts; part++) {
        setProgress(`${commit ? "Importing" : "Checking"} part ${part + 1}${parts > 1 ? ` of ${parts}` : ""}…`);
        const form = new FormData();
        form.append("file", file);
        if (nameMap) form.append("map", nameMap);
        form.append("source", "erpnext");
        form.append("commit", commit ? "1" : "0");
        form.append("part", String(part));
        if (skipDisabled) form.append("skip_disabled", "1");
        if (deliveryHsn.trim()) form.append("delivery_hsn", deliveryHsn.trim());
        const out = await upload<Part>("v1/exchange/items/import/", form);
        parts = out.parts;
        totals.items = out.items;
        totals.new += out.new;
        totals.changed += out.changed;
        totals.same += out.same;
        totals.errors.push(...out.errors);
        for (const n of out.notes ?? []) if (!totals.notes.includes(n)) totals.notes.push(n);
        if (commit && !out.saved) break; // a part that no longer passes: stop here, say so
      }
    } catch (err) {
      // A file that cannot be read is not "ready": show only the problem.
      setError((err as Error).message);
      setProgress("");
      setChecked(null); // after a failed import part, check again before going on
      return;
    }
    setProgress("");
    if (commit) setImported(totals);
    else setChecked(totals);
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    run(false);
  };

  const ready = checked && checked.errors.length === 0 && !imported;
  const shown = imported ?? checked;
  const summary = shown && (
    <p>
      {plural(shown.items, "item")}: {shown.new.toLocaleString("en-IN")} new, {shown.changed.toLocaleString("en-IN")}{" "}
      changed, {shown.same.toLocaleString("en-IN")} with no change
      {shown.errors.length > 0 && `, ${plural(new Set(shown.errors.map((e) => e.row)).size, "row")} with problems`}.
    </p>
  );

  return (
    <form className="card" onSubmit={submit}>
      <h4>Import Items From ERPNext</h4>
      <Section title="Files">
        <p className="small">
          Upload ERPNext's Item export as it is. Each item keeps its ERPNext code as its item number, and new items made
          in MyERP carry on after the highest. Item groups, brands and units must already be in MyERP: names that differ
          go in the name map. Description and safety stock, lead time and minimum order are left out.
        </p>
        <label>
          ERPNext Item Export
          <input
            type="file"
            required
            accept=".xlsx,.csv"
            onChange={(e) => {
              setFile(e.target.files?.[0] ?? null);
              changed();
            }}
          />
        </label>
        <label>
          Name Map (optional)
          <input
            type="file"
            accept=".xlsx"
            onChange={(e) => {
              setNameMap(e.target.files?.[0] ?? null);
              changed();
            }}
          />
        </label>
        <p className="small">
          An Excel file with a sheet "Item groups" and a sheet "Units": the ERPNext name in the first column and the
          MyERP name in the column headed "MyERP …". Names not in the map are matched as they are. Nothing is created:
          every group and unit must already be in MyERP. A group mapped to "Leave out" (or "Not to be imported") is
          not imported.
        </p>
      </Section>
      <Section title="Choices">
        <label className="check">
          <input
            type="checkbox"
            checked={skipDisabled}
            onChange={(e) => {
              setSkipDisabled(e.target.checked);
              changed();
            }}
          />
          Leave Out Disabled Items
        </label>
        <label>
          Delivery HSN For Job-Work Items
          <input
            value={deliveryHsn}
            inputMode="numeric"
            placeholder="e.g. 09024040"
            onChange={(e) => {
              setDeliveryHsn(e.target.value.replace(/\D/g, ""));
              changed();
            }}
          />
        </label>
        <p className="small">
          Given to every item with a service code (starting 99) that keeps stock. It must be in the HSN list.
        </p>
      </Section>
      {shown && (
        <Section title={imported ? "Imported" : checked!.errors.length ? "Fix these rows, then check again" : "Ready to import"}>
          {summary}
          {shown.errors.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Sheet</th>
                  <th>Row</th>
                  <th>Problem</th>
                </tr>
              </thead>
              <tbody>
                {shown.errors.slice(0, 500).map((e) => (
                  <tr key={`${e.sheet}-${e.row}`}>
                    <td>{e.sheet}</td>
                    <td>{e.row}</td>
                    <td>
                      {e.messages.map((m) => (
                        <div key={m}>{m}</div>
                      ))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {shown.errors.length > 500 && <p className="small">The first 500 problems are shown.</p>}
          {ready && <p className="small">Nothing is saved yet. Press "Import" to save the items, a part at a time.</p>}
          {shown.notes.map((n) => (
            <p key={n} className="small warn">
              ⚠ {n}
            </p>
          ))}
        </Section>
      )}
      {progress && <p className="small">{progress}</p>}
      <ErrorNote error={error} />
      <div className="buttons">
        {ready ? (
          <button type="button" disabled={!!progress} onClick={() => run(true)}>
            Import
          </button>
        ) : (
          !imported && <button disabled={!!progress || !file}>Check file</button>
        )}
        <button type="button" className="link" onClick={props.onClose}>
          {imported ? "Close" : "Cancel"}
        </button>
      </div>
    </form>
  );
}

type PartiesPart = {
  new: number;
  matched: number;
  joined: number;
  skipped: number;
  parties: number;
  part: number;
  parts: number;
  saved: boolean;
  errors: { file: string; row: number; name: string; problem: string }[];
  notes: string[];
};

type PartiesTotals = Omit<PartiesPart, "part" | "parts" | "saved">;

const PARTY_FILES = [
  { key: "customer", label: "ERPNext Customer Export" },
  { key: "supplier", label: "ERPNext Supplier Export" },
  { key: "address", label: 'ERPNext Address Export (with "Links")' },
  { key: "contact", label: 'ERPNext Contact Export (with "Links", "Email IDs", "Contact Numbers")' },
  { key: "map", label: "Name Map (optional)" },
] as const;

/** Customers and suppliers from ERPNext's four exports (preview mockups/erpnext-entries/3,
 * Sidharth 2026-12-03): checked a part at a time (100 parties per call), then imported. */
function ErpnextParties(props: { onClose: () => void }) {
  const [files, setFiles] = useState<Record<string, File | null>>({});
  const [companies, setCompanies] = useState<Company[]>([]);
  const [ticked, setTicked] = useState<number[]>([]);
  const [skipDisabled, setSkipDisabled] = useState(true);
  const [checked, setChecked] = useState<PartiesTotals | null>(null);
  const [imported, setImported] = useState<PartiesTotals | null>(null);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    api<Company[]>("v1/companies/").then((list) => {
      setCompanies(list);
      setTicked(list.map((c) => c.id));
    });
  }, []);

  const changed = () => {
    setChecked(null);
    setImported(null);
  };

  const run = async (commit: boolean) => {
    setError("");
    const totals: PartiesTotals = { new: 0, matched: 0, joined: 0, skipped: 0, parties: 0, errors: [], notes: [] };
    let parts = 1;
    try {
      for (let part = 0; part < parts; part++) {
        setProgress(
          `${commit ? "Importing" : "Checking"} part ${part + 1}${parts > 1 ? ` of ${parts}` : ""} (100 parties a part)…`,
        );
        const form = new FormData();
        for (const { key } of PARTY_FILES) {
          const file = files[key];
          if (file) form.append(key, file);
        }
        form.append("companies", ticked.join(","));
        form.append("commit", commit ? "1" : "0");
        form.append("part", String(part));
        if (skipDisabled) form.append("skip_disabled", "1");
        const out = await upload<PartiesPart>("v1/migration/erpnext/parties/", form);
        parts = out.parts;
        totals.parties = out.parties;
        totals.new += out.new;
        totals.matched += out.matched;
        totals.joined += out.joined;
        totals.skipped += out.skipped;
        totals.errors.push(...out.errors);
        for (const n of out.notes) if (!totals.notes.includes(n)) totals.notes.push(n);
        if (commit && !out.saved) break; // this part no longer passes: stop and say so
      }
    } catch (err) {
      setError((err as Error).message);
      setProgress("");
      setChecked(null);
      return;
    }
    setProgress("");
    if (commit) setImported(totals);
    else setChecked(totals);
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    run(false);
  };

  const downloadProblems = () => {
    const shown = imported ?? checked;
    if (!shown) return;
    const quote = (v: string | number) => `"${String(v).replace(/"/g, '""')}"`;
    const lines = [
      ["File", "Row", "ERPNext Name", "Problem"].map(quote).join(","),
      ...shown.errors.map((e) => [e.file, e.row, e.name, e.problem].map(quote).join(",")),
    ];
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob(["\ufeff" + lines.join("\r\n")], { type: "text/csv" }));
    link.download = "erpnext-parties-problems.csv";
    link.click();
  };

  const hasParties = !!(files.customer || files.supplier);
  const ready = checked && checked.errors.length === 0 && !imported;
  const shown = imported ?? checked;
  const title = imported
    ? imported.errors.length
      ? "Stopped: fix these rows, then check again"
      : "Imported"
    : checked?.errors.length
      ? "Fix these rows, then check again"
      : "Ready to import";

  return (
    <form className="card" onSubmit={submit}>
      <h4>Import Customers And Suppliers From ERPNext</h4>
      <Section title="Files">
        <p className="small">
          Upload ERPNext's exports as they are (each list › Menu › Export, "Select All", Excel). Addresses and contacts
          join their customer or supplier through ERPNext's "Links".
        </p>
        {PARTY_FILES.map(({ key, label }) => (
          <label key={key}>
            {label}
            <input
              type="file"
              accept=".xlsx,.csv"
              onChange={(e) => {
                setFiles((f) => ({ ...f, [key]: e.target.files?.[0] ?? null }));
                changed();
              }}
            />
          </label>
        ))}
        <p className="small">
          Name map sheets: "Customer groups" and "Supplier groups" to a MyERP ledger group (under Sundry Debtors or
          Sundry Creditors), and "Payment terms" to a MyERP credit term; the ERPNext name in the first column and the
          MyERP name in the column headed "MyERP …". A group mapped to "Leave out" is not imported. Nothing is created:
          groups and credit terms must already be in MyERP. "All Customer Groups" and "All Supplier Groups" go under
          Sundry Debtors and Sundry Creditors.
        </p>
      </Section>
      <Section title="Choices">
        <fieldset>
          <legend>Make Ledgers In</legend>
          {companies.map((c) => (
            <label key={c.id} className="check">
              <input
                type="checkbox"
                checked={ticked.includes(c.id)}
                onChange={(e) => {
                  setTicked((t) => (e.target.checked ? [...t, c.id] : t.filter((x) => x !== c.id)));
                  changed();
                }}
              />
              {c.name}
            </label>
          ))}
        </fieldset>
        <label className="check">
          <input
            type="checkbox"
            checked={skipDisabled}
            onChange={(e) => {
              setSkipDisabled(e.target.checked);
              changed();
            }}
          />
          Leave Out Disabled Customers And Suppliers
        </label>
        <p className="small">
          The same customer and supplier (same GSTIN) become ONE party with a customer ledger and a supplier ledger.
          Customers (or suppliers) sharing one GSTIN, such as one firm's units, join the first of them. A
          party already in MyERP with the same GSTIN or name is matched, not made again; its empty fields are filled,
          its own values are kept. Customer and vendor numbers: ERPNext's ID is kept when it is a code (CUST-00123);
          otherwise MyERP numbers them. The ERPNext name is kept on the party so the entries import can find it.
          Opening balances stay at zero: they come with the entries.
        </p>
      </Section>
      {shown && (
        <Section title={title}>
          <div className="stats">
            {(
              [
                [shown.new, imported ? "New parties made" : "New parties"],
                [shown.joined, "Customer and supplier joined by GSTIN"],
                [shown.matched, "Already in MyERP, matched"],
                [shown.skipped, "Disabled, left out"],
                [new Set(shown.errors.map((e) => `${e.file}-${e.row}`)).size, "Rows to fix"],
              ] as const
            ).map(([n, label]) => (
              <div className="stat" key={label}>
                <span className={`stat-value${label === "Rows to fix" && n > 0 ? " error" : ""}`}>
                  {n.toLocaleString("en-IN")}
                </span>
                <span className="stat-label">{label}</span>
              </div>
            ))}
          </div>
          {shown.errors.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>File</th>
                  <th>Row</th>
                  <th>ERPNext Name</th>
                  <th>Problem</th>
                </tr>
              </thead>
              <tbody>
                {shown.errors.slice(0, 500).map((e, i) => (
                  <tr key={`${e.file}-${e.row}-${i}`}>
                    <td>{e.file}</td>
                    <td>{e.row.toLocaleString("en-IN")}</td>
                    <td>{e.name}</td>
                    <td>{e.problem}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {shown.errors.length > 500 && <p className="small">The first 500 problems are shown; download them all.</p>}
          {shown.errors.length > 0 && (
            <p className="small">Fix them in ERPNext and export again, or fix the rows in the files, then check again.</p>
          )}
          {ready && (
            <p className="small">Nothing is saved yet. Press "Import" to save the parties, 100 at a time.</p>
          )}
          {shown.notes.map((n) => (
            <p key={n} className="small warn">
              ⚠ {n}
            </p>
          ))}
        </Section>
      )}
      {progress && <p className="small">{progress}</p>}
      <ErrorNote error={error} />
      <div className="buttons">
        {ready ? (
          <button type="button" disabled={!!progress} onClick={() => run(true)}>
            Import
          </button>
        ) : (
          <button type="submit" disabled={!!progress || !hasParties || ticked.length === 0}>
            {checked ? "Check Again" : "Check"}
          </button>
        )}
        {shown && shown.errors.length > 0 && (
          <button type="button" className="link" onClick={downloadProblems}>
            Download Problems
          </button>
        )}
        <button type="button" className="link" onClick={props.onClose}>
          Close
        </button>
      </div>
    </form>
  );
}
