import { FormEvent, useEffect, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { closeThisTab } from "./Create";
import { ErrorNote } from "./ErrorNote";

type PartyRef = { id: number; name: string; number: string; company: number } | null;
type Other = {
  id: number;
  name: string;
  gstin: string;
  customer_here: PartyRef;
  supplier_here: PartyRef;
  customer_there: PartyRef;
  supplier_there: PartyRef;
};
type BranchRef = { id: number; name: string; company: number; company_name: string; address: string };
type Pair = {
  id: number;
  branch: BranchRef;
  partner: BranchRef;
  places: { areas: number; racks: number; bins: number; missing: number };
};
type Setup = {
  company: { id: number; name: string; gstin: string };
  others: Other[];
  premises: Pair[];
  branches: BranchRef[];
  partner_choices: BranchRef[];
};

const plural = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

function PartyCell({ p }: { p: PartyRef }) {
  if (!p) return <span className="small">Not made yet</span>;
  return (
    <>
      <a href={`#/companies/${p.company}/ledgers?open=${p.id}`}>{p.name}</a>{" "}
      <span className="small">{p.number}</span>
    </>
  );
}

/** Admin › Group Companies (Sidharth, 2026-12-04, preview mockups/inter-company/1): the group's
 * other companies as parties here and there (found by GSTIN), and branches of two companies at
 * one address ("Shared Premises"), whose bins match by name. Used when one company sells stock to
 * another and the goods stay where they are. Owner only; for the chosen company. */
export function GroupCompaniesPage({ companyId, companyName }: { companyId: number; companyName: string }) {
  const [data, setData] = useState<Setup | null>(null);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState("");
  const [branch, setBranch] = useState("");
  const [partner, setPartner] = useState("");
  const url = `v1/companies/${companyId}/group-companies/`;

  useEffect(() => {
    api<Setup>(url).then(setData, setError);
  }, [url]);

  const act = async (key: string, body: Record<string, unknown>) => {
    setBusy(key);
    setError("");
    try {
      setData(await api<Setup>(url, body, "POST"));
      return true;
    } catch (err) {
      setError(err);
      return false;
    } finally {
      setBusy("");
    }
  };
  const pair = async (e: FormEvent) => {
    e.preventDefault();
    if (await act("pair", { action: "pair", branch: Number(branch), partner: Number(partner) })) {
      setBranch("");
      setPartner("");
    }
  };

  const paired = new Set(data?.premises.map((p) => p.branch.id));
  const ready = (o: Other) => o.customer_here && o.supplier_here && o.customer_there && o.supplier_there;

  return (
    <section className="page">
      <PageHeader
        title="Group Companies and Shared Premises"
        sub={`${companyName} · used when this company sells stock to another company of the group and the goods do not move · Owner only`}
        crumbs={[{ label: "Admin", href: "#/" }]}
        actions={
          <button type="button" className="link" onClick={() => closeThisTab(() => (window.location.hash = "#/"))}>
            Close
          </button>
        }
      />
      <ErrorNote error={error} />
      {data && (
        <>
          <Section title="How a Transfer Works">
            <ol className="group-flow">
              <li>
                <b>Sales Order</b> to the other company, with "Goods Stay in Place" ticked. No pick list.
              </li>
              <li>
                <b>Delivery Note</b>: bins, batches and bags chosen as usual; no transporter and no e-way bill. Its Submit makes a draft Sales
                Invoice.
              </li>
              <li>
                <b>Sales Invoice</b>: checked and submitted by a person; e-invoice as usual.
              </li>
              <li>
                <b>In the other company, by itself</b>: a Goods Receipt into the same bins with the same batches and bag labels, and a Purchase
                Invoice whose bill number is this invoice's number, both submitted.
              </li>
            </ol>
          </Section>
          <Section title="Our Other Companies">
            {data.others.length === 0 ? (
              <p className="small">This is the only company in the group.</p>
            ) : (
              <table className="lines">
                <thead>
                  <tr>
                    <th>Company</th>
                    <th>GSTIN</th>
                    <th>As Customer Here</th>
                    <th>As Supplier Here</th>
                    <th>{data.company.name} There, as Customer</th>
                    <th>{data.company.name} There, as Supplier</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.others.map((o) => (
                    <tr key={o.id}>
                      <td>
                        <b>{o.name}</b>
                      </td>
                      <td>{o.gstin || <span className="small">No GSTIN</span>}</td>
                      <td>
                        <PartyCell p={o.customer_here} />
                      </td>
                      <td>
                        <PartyCell p={o.supplier_here} />
                      </td>
                      <td>
                        <PartyCell p={o.customer_there} />
                      </td>
                      <td>
                        <PartyCell p={o.supplier_there} />
                      </td>
                      <td className="no-print">
                        {!ready(o) && (
                          <button
                            type="button"
                            className="secondary"
                            disabled={!!busy}
                            onClick={() => act(`make-${o.id}`, { action: "make_parties", company: o.id })}
                          >
                            {busy === `make-${o.id}` ? "Making…" : "Make Missing Parties"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="small">
              Found by matching GSTINs (the company's own or its branches'). "Make Missing Parties" adds the missing customer and supplier
              ledgers, from the company's own details, in both companies.
            </p>
          </Section>
          <Section title="Shared Premises">
            {data.premises.length > 0 && (
              <table className="lines">
                <thead>
                  <tr>
                    <th>Our Branch</th>
                    <th>Their Branch at the Same Address</th>
                    <th>Address</th>
                    <th>Racks, Bins and Areas</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.premises.map((p) => (
                    <tr key={p.id}>
                      <td>
                        <b>{p.branch.name}</b>
                      </td>
                      <td>
                        {p.partner.name} <span className="small">({p.partner.company_name})</span>
                      </td>
                      <td>{p.branch.address}</td>
                      <td>
                        {plural(p.places.areas, "area")}, {plural(p.places.racks, "rack")}, {plural(p.places.bins, "bin")}
                        <br />
                        <span className="small">
                          {p.places.missing === 0
                            ? "All of them are there too, with the same names."
                            : `${plural(p.places.missing, "place")} missing there will be added when first used.`}
                        </span>
                      </td>
                      <td className="no-print">
                        <button type="button" className="link danger" disabled={!!busy} onClick={() => act(`unpair-${p.id}`, { action: "unpair", id: p.id })}>
                          Remove
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <form className="item-fields" onSubmit={pair}>
              <label>
                <span className="req">Our Branch</span>
                <Combobox
                  required
                  value={branch}
                  onChange={setBranch}
                  options={data.branches.filter((b) => !paired.has(b.id)).map((b) => ({ value: String(b.id), label: b.name }))}
                />
              </label>
              <label>
                <span className="req">Their Branch at the Same Address</span>
                <Combobox
                  required
                  value={partner}
                  onChange={setPartner}
                  options={data.partner_choices.map((b) => ({ value: String(b.id), label: `${b.name} (${b.company_name})` }))}
                />
              </label>
              <div className="buttons">
                <button type="submit" disabled={!branch || !partner || !!busy}>
                  Pair Branches
                </button>
              </div>
            </form>
            <p className="small">
              A bin is the same bin in both companies when its area, rack and bin names are the same (F01 / A-02 here is F01 / A-02 there); each
              branch's default store matches the other's. A transfer is refused from a branch with no partner here.
            </p>
          </Section>
        </>
      )}
    </section>
  );
}
