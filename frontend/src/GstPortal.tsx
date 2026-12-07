import { FormEvent, useEffect, useState } from "react";
import { api } from "./api";
import { PageHeader, Section } from "./Brand";
import { closeThisTab } from "./Create";
import { ErrorNote } from "./ErrorNote";

type Row = {
  gstin: string;
  where: string;
  username: string;
  has_password: boolean;
  eway_username: string;
  has_eway_password: boolean;
  updated_by_name: string;
  updated_at: string | null;
  last_test_ok_at: string | null;
  last_error: string;
};
type Month = { month: string; label: string; total: number; kinds: { kind: string; label: string; calls: number; failed: number }[] };
type Listing = { rows: Row[]; connected: boolean; usage: Month[] };
type Form = { gstin: string; username: string; password: string; eway_username: string; eway_password: string };

const when = (iso: string) => new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });

/** Admin › GST Portal Access (Sidharth, 2026-12-01): each GSTIN's API user for the e-invoice and
 * e-way bill portals, made by the taxpayer on the portal with our GSP (Sandbox) as provider.
 * Passwords are kept encrypted on the server and never shown again. Below, every call MyERP made
 * to the GSP, by month and kind, to match the GSP's bill. Owner only; for the chosen company. */
export function GstPortalPage({ companyId, companyName }: { companyId: number; companyName: string }) {
  const [data, setData] = useState<Listing | null>(null);
  const [form, setForm] = useState<Form | null>(null);
  const [error, setError] = useState<unknown>("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const url = `v1/companies/${companyId}/gst-portal/`;

  useEffect(() => {
    api<Listing>(url).then(setData, setError);
  }, [url]);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!form) return;
    setBusy("save");
    setError("");
    setNote("");
    try {
      setData(await api<Listing>(url, form, "PUT"));
      setForm(null);
      setNote(`Saved the login for ${form.gstin}. Click "Test Connection" to check it.`);
    } catch (err) {
      setError(err);
    }
    setBusy("");
  };
  const test = async (gstin: string) => {
    setBusy(gstin);
    setError("");
    setNote("");
    try {
      setData(await api<Listing>(`${url}test/`, { gstin }, "POST"));
      setNote(`${gstin}: signed in to the portal.`);
    } catch (err) {
      setError(err);
      api<Listing>(url).then(setData, () => undefined);
    }
    setBusy("");
  };
  const kinds = data ? Array.from(new Map(data.usage.flatMap((m) => m.kinds.map((k) => [k.kind, k.label] as const))).entries()) : [];

  return (
    <section className="page">
      <PageHeader
        title="GST Portal Access"
        sub={`${companyName} · the API logins MyERP uses to make e-invoices and e-way bills · Owner only`}
        crumbs={[{ label: "Admin", href: "#/" }]}
        actions={
          <button type="button" className="link" onClick={() => closeThisTab(() => (window.location.hash = "#/"))}>
            Close
          </button>
        }
      />
      <ErrorNote error={error} />
      {note && <p className="use-note">{note}</p>}
      {data && !data.connected && (
        <p className="use-note">Making e-invoices and e-way bills through the GST portal is not turned on on the server yet, so logins can be saved but not used.</p>
      )}
      {data && (
        <>
          <Section title="Logins by GSTIN">
            {data.rows.length === 0 && <p className="small">This company and its branches have no GSTIN yet.</p>}
            <table className="lines">
              <thead>
                <tr>
                  <th>GSTIN</th>
                  <th>Place</th>
                  <th>API User</th>
                  <th>e-Way Bill API User</th>
                  <th>Last Checked</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {data.rows.map((r) =>
                  form?.gstin === r.gstin ? (
                    <tr key={r.gstin}>
                      <td colSpan={6}>
                        <form className="item-fields" onSubmit={save}>
                          <label>
                            <span className="req">API User for {r.gstin}</span>
                            <input required value={form.username} autoComplete="off" onChange={(e) => setForm({ ...form, username: e.target.value })} />
                          </label>
                          <label>
                            <span className={r.has_password ? "" : "req"}>Password</span>
                            <input
                              type="password"
                              autoComplete="new-password"
                              required={!r.has_password}
                              placeholder={r.has_password ? "Saved · type only to change" : ""}
                              value={form.password}
                              onChange={(e) => setForm({ ...form, password: e.target.value })}
                            />
                          </label>
                          <label>
                            <span>e-Way Bill API User</span>
                            <input value={form.eway_username} placeholder="Blank: the same as above" autoComplete="off" onChange={(e) => setForm({ ...form, eway_username: e.target.value })} />
                          </label>
                          {form.eway_username && (
                            <label>
                              <span className={r.has_eway_password ? "" : "req"}>e-Way Bill Password</span>
                              <input
                                type="password"
                                autoComplete="new-password"
                                required={!r.has_eway_password}
                                placeholder={r.has_eway_password ? "Saved · type only to change" : ""}
                                value={form.eway_password}
                                onChange={(e) => setForm({ ...form, eway_password: e.target.value })}
                              />
                            </label>
                          )}
                          <div className="buttons">
                            <button type="submit" disabled={busy === "save"}>
                              Save
                            </button>
                            <button type="button" className="link" onClick={() => setForm(null)}>
                              Cancel
                            </button>
                          </div>
                        </form>
                      </td>
                    </tr>
                  ) : (
                    <tr key={r.gstin}>
                      <td>{r.gstin}</td>
                      <td>{r.where}</td>
                      <td>{r.username ? `${r.username} · password saved` : <span className="small">Not set</span>}</td>
                      <td>{r.eway_username || (r.username ? "Same" : "")}</td>
                      <td>
                        {r.last_test_ok_at ? `✓ ${when(r.last_test_ok_at)}` : r.last_error ? <span className="error">{r.last_error}</span> : ""}
                      </td>
                      <td className="no-print">
                        <button
                          type="button"
                          className="link"
                          onClick={() => setForm({ gstin: r.gstin, username: r.username, password: "", eway_username: r.eway_username, eway_password: "" })}
                        >
                          {r.username ? "Edit" : "Add Login"}
                        </button>{" "}
                        {r.has_password && (
                          <button type="button" className="link" disabled={busy === r.gstin} onClick={() => test(r.gstin)}>
                            {busy === r.gstin ? "Checking…" : "Test Connection"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
            <p className="small">
              Make the API user on einvoice1.gst.gov.in under "API Registration › Create API User", choosing "Through GSP" and Sandbox
              (Quicko) as the GSP. The same user works for e-way bills; give a separate one only if you made one on the e-way bill portal.
            </p>
          </Section>
          <Section title="API Calls">
            {data.usage.length === 0 ? (
              <p className="small">No calls to the GST portal yet.</p>
            ) : (
              <table className="lines">
                <thead>
                  <tr>
                    <th>Month</th>
                    {kinds.map(([k, label]) => (
                      <th key={k} className="num">
                        {label}
                      </th>
                    ))}
                    <th className="num">Total</th>
                  </tr>
                </thead>
                <tbody>
                  {data.usage.map((m) => (
                    <tr key={m.month}>
                      <td>{m.label}</td>
                      {kinds.map(([k]) => {
                        const got = m.kinds.find((x) => x.kind === k);
                        return (
                          <td key={k} className="num">
                            {got ? got.calls : ""}
                            {got?.failed ? <span className="small"> ({got.failed} failed)</span> : ""}
                          </td>
                        );
                      })}
                      <td className="num">
                        <b>{m.total}</b>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="small">Every call MyERP makes to the GSP, for this company's GSTINs; "GSP sign in" is MyERP's own and counted once for all companies. Failed calls are counted too, as the GSP may charge for them.</p>
          </Section>
        </>
      )}
    </section>
  );
}
