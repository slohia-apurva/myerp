import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError } from "./api";
import { Logo, PageHeader, Section } from "./Brand";
import { CentralListsPage, OwnerRequestsPage } from "./Central";
import { ColumnSearch } from "./ColumnSearch";
import { Combobox } from "./Combobox";
import { usePrintMenu } from "./Exchange";
import { SignIn } from "./Login";
import { HelpPage } from "./help/Help";
import { FormPage } from "./Master";

/**
 * The Owner Console (Sidharth, 2026-12-01): for the MyERP software owner, at #/owner.
 * Its own Google sign-in, checked only against the platform-admins list, so the
 * owner's account is never a user inside a customer, and it opens on an address
 * that has no customer yet. Customers, the central lists and customers' requests.
 */

type OwnerSession = { signed_in: true; email: string } | { signed_in: false; google_client_id: string };

export type Customer = {
  slug: string;
  name: string;
  status: string;
  created: string;
  start_date: string | null;
  migration_tools: boolean;
  contact_name: string;
  contact_email: string;
  contact_mobile: string;
  legal_name: string;
  constitution: string;
  gstin: string;
  pan: string;
  cin: string;
  billing_email: string;
  address: string;
  pincode: string;
  city: string;
  state_code: string;
  state_name: string;
};

type Choice = { code: string; name: string };
type Setup = { tenants: Customer[]; states: Choice[]; constitutions: Choice[] };

export function OwnerConsolePage() {
  const [session, setSession] = useState<OwnerSession | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<OwnerSession>("owner/session/").then(setSession, (e: ApiError) => setError(e.message));
  }, []);
  const onChange = useCallback((s: OwnerSession) => setSession(s), []);

  if (session?.signed_in) return <Console email={session.email} onSignOut={onChange} />;
  return (
    <main className="narrow">
      <h1 className="login-logo">
        <Logo size={40} />
      </h1>
      {error && <p className="error">{error}</p>}
      {session === null ? (
        !error && <p>Loading…</p>
      ) : (
        <SignIn<OwnerSession>
          clientId={session.google_client_id}
          onChange={onChange}
          endpoint="owner/google/"
          heading="Owner Console"
          intro="For the MyERP software owner only. Sign in with the Google account on the owner list. It does not need to be a user in any customer."
        />
      )}
      <p className="small">
        Customers sign in on the <a href="#/">normal sign-in page</a>.
      </p>
    </main>
  );
}

function route(): string[] {
  return window.location.hash.replace(/^#\/?/, "").split("?")[0].split("/").slice(1);
}

function Console(props: { email: string; onSignOut: (s: OwnerSession) => void }) {
  const [path, setPath] = useState(route);
  useEffect(() => {
    const onHash = () => setPath(route());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);
  const [page, sub] = path;
  const signOut = () => api<OwnerSession>("owner/logout/", {}).then(props.onSignOut);
  const link = (href: string, label: string, active: boolean) => (
    <a href={href} className={active ? "active" : ""}>
      {label}
    </a>
  );
  return (
    <>
      <header className="topbar">
        <a href="#/owner" className="home-link" aria-label="Owner Console home">
          <Logo />
        </a>
        <nav aria-label="Owner Console">
          {link("#/owner", "Customers", !page || page === "customers")}
          {link("#/owner/lists", "Central Lists", page === "lists")}
          {link("#/owner/requests", "Requests", page === "requests")}
        </nav>
        <span className="who">
          <span className="pill on">Software Owner</span>
          <a href="#/owner/help" className={`help-link${page === "help" ? " active" : ""}`} title="Help for the Owner Console">
            Help
          </a>
          <span className="who-name">{props.email}</span>
          <button type="button" className="link" onClick={signOut}>
            Sign out
          </button>
        </span>
      </header>
      <main>
        {page === "lists" ? (
          <CentralListsPage />
        ) : page === "help" ? (
          <HelpPage topic="central" />
        ) : page === "requests" ? (
          <OwnerRequestsPage />
        ) : page === "customers" && sub === "new" ? (
          <AddCustomer />
        ) : (
          <Customers />
        )}
      </main>
    </>
  );
}

const DONE_KEY = "owner-console-done";

/** Owner Console › Customers. Usage figures come in the next step (PR 2). */
function Customers() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [error, setError] = useState("");
  const [done] = useState(() => {
    try {
      const text = sessionStorage.getItem(DONE_KEY) ?? "";
      sessionStorage.removeItem(DONE_KEY);
      return text;
    } catch {
      return "";
    }
  });
  const printing = usePrintMenu({ title: "Customers" });
  const reload = useCallback(() => api<Setup>("v1/central/").then(setSetup, (e: ApiError) => setError(e.message)), []);
  useEffect(() => {
    reload();
  }, [reload]);
  const setTools = (c: Customer, on: boolean) =>
    api(`v1/central/tenants/${c.slug}/`, { migration_tools: on }, "PATCH").then(reload, (e: ApiError) => setError(e.message));
  return (
    <section className="page">
      <PageHeader
        title="Customers"
        sub="Every customer (group of companies) on MyERP."
        actions={
          <>
            <button type="button" onClick={() => (window.location.hash = "#/owner/customers/new")}>
              Add Customer
            </button>
            {printing.buttons}
          </>
        }
      />
      {printing.panel}
      {done && <p className="note">{done}</p>}
      {error && <p className="error">{error}</p>}
      {!setup ? (
        !error && <p>Loading…</p>
      ) : (
        <>
          <table className="list">
            <thead>
              <tr>
                <th>Name</th>
                <th>Short Name</th>
                <th>Contact</th>
                <th>Status</th>
                <th>Start Date</th>
                <th data-no-search>Migration Tools</th>
              </tr>
              <ColumnSearch />
            </thead>
            <tbody>
              {setup.tenants.map((c) => (
                <tr key={c.slug} className={c.status === "Active" ? "" : "inactive"}>
                  <td>
                    {c.name}
                    {c.legal_name && c.legal_name !== c.name && <div className="small">{c.legal_name}</div>}
                  </td>
                  <td>{c.slug}</td>
                  <td>
                    {c.contact_name}
                    {(c.contact_email || c.contact_mobile) && (
                      <div className="small">{[c.contact_email, c.contact_mobile].filter(Boolean).join(" · ")}</div>
                    )}
                  </td>
                  <td>
                    <span className={`pill ${c.status === "Active" ? "on" : "bad"}`}>{c.status}</span>
                  </td>
                  <td>{showDate(c.start_date ?? c.created)}</td>
                  <td>
                    <label className="check">
                      <input type="checkbox" checked={c.migration_tools} onChange={(e) => setTools(c, e.target.checked)} />
                      {c.migration_tools ? "On" : "Off"}
                    </label>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small no-print">
            "Migration Tools" shows Admin › Migration Tools (imports from ERPNext) to that customer. Untick it after the
            customer's cutover; tick it again any time.
          </p>
        </>
      )}
    </section>
  );
}

function showDate(iso: string): string {
  const [y, m, d] = iso.split("-");
  return d ? `${d}-${m}-${y}` : iso;
}

function today(): string {
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
}

const BLANK = {
  name: "",
  slug: "",
  start_date: today(),
  legal_name: "",
  constitution: "",
  gstin: "",
  pan: "",
  cin: "",
  billing_email: "",
  address: "",
  pincode: "",
  city: "",
  state_code: "",
  contact_name: "",
  contact_email: "",
  contact_mobile: "",
  owner_name: "",
  owner_email: "",
};
type Form = typeof BLANK;

/** Owner Console › Add Customer: makes the customer's own database and its Owner (super user). */
function AddCustomer() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [form, setForm] = useState<Form>(BLANK);
  const [sameOwner, setSameOwner] = useState(true);
  const [migration, setMigration] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>("");
  const [lookup, setLookup] = useState("");
  useEffect(() => {
    api<Setup>("v1/central/").then(setSetup, setError);
  }, []);
  const set = (key: keyof Form) => (value: string) => setForm((f) => ({ ...f, [key]: value }));
  const field = (key: keyof Form) => ({ value: form[key], onChange: (e: { target: { value: string } }) => set(key)(e.target.value) });
  const states = useMemo(() => (setup?.states ?? []).map((s) => ({ value: s.code, label: `${s.name} (${s.code})` })), [setup]);
  const kinds = useMemo(() => (setup?.constitutions ?? []).map((s) => ({ value: s.code, label: s.name })), [setup]);
  const close = () => (window.location.hash = "#/owner");

  const fetchGstin = () => {
    const gstin = form.gstin.trim().toUpperCase();
    if (gstin.length !== 15) return;
    setLookup("Looking the GSTIN up…");
    api<{ legal_name: string; address: string; pincode: string; city: string; state_code: string; pan: string }>(
      `v1/central/gstin-lookup/?gstin=${encodeURIComponent(gstin)}`,
    ).then(
      (found) => {
        setForm((f) => ({
          ...f,
          gstin,
          pan: found.pan || f.pan,
          legal_name: found.legal_name || f.legal_name,
          address: found.address || f.address,
          pincode: found.pincode || f.pincode,
          city: found.city || f.city,
          state_code: found.state_code || f.state_code,
        }));
        setLookup("Filled in from the GST database. Check before saving.");
      },
      (e: ApiError) => {
        // Without a lookup the state and PAN still come from the number itself.
        setForm((f) => ({ ...f, gstin, pan: f.pan || gstin.slice(2, 12), state_code: gstin.slice(0, 2) }));
        setLookup(e.message);
      },
    );
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    const body = {
      ...form,
      owner_name: sameOwner ? form.contact_name : form.owner_name,
      owner_email: sameOwner ? form.contact_email : form.owner_email,
      migration_tools: migration,
    };
    try {
      const made = await api<Customer & { owner: string }>("v1/central/tenants/", body);
      try {
        sessionStorage.setItem(DONE_KEY, `${made.name} is ready. ${made.owner} can sign in with Google.`);
      } catch {
        /* the note is only a convenience */
      }
      close();
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };

  return (
    <FormPage
      title="Add Customer"
      sub="Makes the customer's own database and its first user, who can sign in straight away. This can take half a minute."
      formId="customer-form"
      onSubmit={save}
      onCancel={close}
      busy={busy}
      error={error}
      switches={
        <>
          <label className="check">
            <input type="checkbox" checked={migration} onChange={(e) => setMigration(e.target.checked)} />
            Migration Tools
          </label>
          <p className="small">On while the customer brings in old data; untick after cutover.</p>
        </>
      }
    >
      <Section title="Customer">
        <p className="small">
          <span className="req-star">*</span> Required
        </p>
        <div className="item-fields">
          <label>
            <span className="req">Name</span>
            <input required autoFocus placeholder="Apurva Group of Companies" {...field("name")} />
          </label>
          <label>
            <span className="req">Short Name</span>
            <input
              required
              maxLength={40}
              placeholder="apurvam"
              value={form.slug}
              onChange={(e) => set("slug")(e.target.value.toLowerCase().replace(/[^a-z0-9-]/g, ""))}
            />
            <span className="small">Small letters, digits and "-". Later the web address {form.slug || "short-name"}.&lt;domain&gt;. Cannot change after Save.</span>
          </label>
          <label>
            <span className="req">Start Date</span>
            <input required type="date" {...field("start_date")} />
            <span className="small">The day the customer starts on MyERP. Monthly or yearly billing will count from here.</span>
          </label>
        </div>
      </Section>
      <Section title="Company Details">
        <div className="item-fields">
          <label>
            <span className="req">Legal Name</span>
            <input required {...field("legal_name")} />
          </label>
          <label>
            <span className="req">Constitution</span>
            <Combobox options={kinds} value={form.constitution} onChange={set("constitution")} required ariaLabel="Constitution" />
          </label>
          <label>
            GSTIN
            <input maxLength={15} {...field("gstin")} onBlur={fetchGstin} />
            <span className="small">{lookup || "Type it and the name, address and state fill in from the GST database."}</span>
          </label>
          <label>
            <span className="req">PAN</span>
            <input required maxLength={10} value={form.pan} onChange={(e) => set("pan")(e.target.value.toUpperCase())} />
          </label>
          <label>
            CIN / LLPIN
            <input maxLength={21} value={form.cin} onChange={(e) => set("cin")(e.target.value.toUpperCase())} />
          </label>
          <label>
            Billing Email
            <input type="email" {...field("billing_email")} />
            <span className="small">MyERP's own invoices go here.</span>
          </label>
          <label className="wide">
            <span className="req">Address</span>
            <input required maxLength={300} {...field("address")} />
          </label>
          <label>
            <span className="req">PIN Code</span>
            <input required inputMode="numeric" maxLength={6} {...field("pincode")} />
            <span className="small">City and state come from the central PIN list when the PIN is in it.</span>
          </label>
          <label>
            City
            <input {...field("city")} />
          </label>
          <label>
            State
            <Combobox options={states} value={form.state_code} onChange={set("state_code")} ariaLabel="State" />
          </label>
        </div>
      </Section>
      <Section title="Contact">
        <div className="item-fields">
          <label>
            <span className="req">Contact Person</span>
            <input required {...field("contact_name")} />
          </label>
          <label>
            <span className="req">Email</span>
            <input required type="email" {...field("contact_email")} />
          </label>
          <label>
            <span className="req">Mobile</span>
            <input required type="tel" {...field("contact_mobile")} />
            <span className="small">10-digit Indian mobile; +country code for others.</span>
          </label>
          <label className="check">
            <input type="checkbox" checked={sameOwner} onChange={(e) => setSameOwner(e.target.checked)} />
            Same person is the Owner below
          </label>
        </div>
      </Section>
      <Section title="Owner (Super User)">
        <div className="item-fields">
          <label>
            <span className="req">Name</span>
            <input required disabled={sameOwner} {...(sameOwner ? { value: form.contact_name, onChange: () => undefined } : field("owner_name"))} />
          </label>
          <label>
            <span className="req">Google Sign-in Email</span>
            <input
              required
              type="email"
              disabled={sameOwner}
              {...(sameOwner ? { value: form.contact_email, onChange: () => undefined } : field("owner_email"))}
            />
          </label>
        </div>
        <p className="small">
          Gets the "Owner" role: every screen, users and roles, opening figures and settings. This person adds the
          companies and the other users. Your software-owner account is not added as a user.
        </p>
      </Section>
    </FormPage>
  );
}
