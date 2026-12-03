import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, upload } from "./api";
import { Logo, PageHeader, Section } from "./Brand";
import { CentralListsPage, OwnerRequestsPage } from "./Central";
import { ColumnSearch } from "./ColumnSearch";
import { ErrorNote } from "./ErrorNote";
import { Combobox } from "./Combobox";
import { usePrintMenu } from "./Exchange";
import { SignIn } from "./Login";
import { HelpPage } from "./help/Help";
import { FormPage } from "./Master";
import { Pager, type Paged } from "./Pager";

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
        ) : page === "customers" && sub ? (
          <CustomerPage key={sub} slug={sub} />
        ) : (
          <Customers />
        )}
      </main>
    </>
  );
}

const DONE_KEY = "owner-console-done";

type Usage = {
  companies: number;
  users: number;
  active_users: number;
  signed_in_this_month: number;
  last_sign_in: string | null;
  last_sign_in_by: string;
  entries_this_month: number;
  entries_last_month: number;
  database_bytes: number;
  attachment_bytes: number;
  attachments: number;
  gst_calls_this_month: number;
  gst_calls_last_month: number;
};
type Totals = {
  customers: number;
  active: number;
  users: number;
  signed_in_this_month: number;
  entries_this_month: number;
  entries_last_month: number;
  database_bytes: number;
  attachment_bytes: number;
  gst_calls_this_month: number;
  gst_calls_last_month: number;
};
type Row = Customer & { usage: Usage };
type CustomerList = Paged<Row> & { totals: Totals };

const n = (v: number) => v.toLocaleString("en-IN");

/** 2,412,000,000 → "2.25 GB". */
function bytes(v: number): string {
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let i = 0;
  let x = v;
  while (x >= 1024 && i < units.length - 1) {
    x /= 1024;
    i += 1;
  }
  return i === 0 ? `${x} bytes` : `${x.toFixed(x < 10 ? 2 : x < 100 ? 1 : 0)} ${units[i]}`;
}

/** "Today 22:31", "Yesterday 17:45" or "28-11-2026 11:05". */
function when(iso: string | null): string {
  if (!iso) return "Never";
  const at = new Date(iso);
  const day = (d: Date) => d.toDateString();
  const time = at.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" });
  const now = new Date();
  const yesterday = new Date(now.getTime() - 86400000);
  if (day(at) === day(now)) return `Today ${time}`;
  if (day(at) === day(yesterday)) return `Yesterday ${time}`;
  const pad = (x: number) => String(x).padStart(2, "0");
  return `${pad(at.getDate())}-${pad(at.getMonth() + 1)}-${at.getFullYear()} ${time}`;
}

function monthName(offset: number): string {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() + offset);
  return d.toLocaleString("en-GB", { month: "short" });
}

const SUSPENDED_KEY = "owner-console-show-suspended";

/** Owner Console › Customers: every customer with how much it uses MyERP. */
function Customers() {
  const [data, setData] = useState<CustomerList | null>(null);
  const [error, setError] = useState("");
  const [page, setPage] = useState(1);
  const [search, setSearch] = useState<string[]>([]);
  const [suspended, setSuspended] = useState(() => {
    try {
      return localStorage.getItem(SUSPENDED_KEY) === "1";
    } catch {
      return false;
    }
  });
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
  const reload = useCallback(() => {
    const q = new URLSearchParams({ page: String(page) });
    ["name", "slug", "contact"].forEach((key, i) => search[i] && q.set(key, search[i]));
    if (suspended) q.set("inactive", "1");
    return api<CustomerList>(`v1/central/customers/?${q}`).then(setData, (e: ApiError) => setError(e.message));
  }, [page, search, suspended]);
  useEffect(() => {
    reload();
  }, [reload]);
  const showSuspended = (on: boolean) => {
    setSuspended(on);
    setPage(1);
    try {
      localStorage.setItem(SUSPENDED_KEY, on ? "1" : "0");
    } catch {
      /* only a convenience */
    }
  };
  const setTools = (c: Customer, on: boolean) =>
    api(`v1/central/tenants/${c.slug}/`, { migration_tools: on }, "PATCH").then(reload, (e: ApiError) => setError(e.message));
  const t = data?.totals;
  return (
    <section className="page">
      <PageHeader
        title="Customers"
        sub="Every customer (group of companies) on MyERP, with how much each one uses."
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
      {t && (
        <div className="panel-card owner-stats">
          <div className="stats">
            <div className="stat">
              <span className="stat-label">Customers</span>
              <span className="stat-value">{n(t.customers)}</span>
              <span className="stat-note">
                {n(t.active)} active · {n(t.customers - t.active)} suspended
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">People Signed In ({monthName(0)})</span>
              <span className="stat-value">{n(t.signed_in_this_month)}</span>
              <span className="stat-note">of {n(t.users)} users</span>
            </div>
            <div className="stat">
              <span className="stat-label">Entries ({monthName(0)})</span>
              <span className="stat-value">{n(t.entries_this_month)}</span>
              <span className="stat-note">
                {monthName(-1)}: {n(t.entries_last_month)}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Database Space</span>
              <span className="stat-value">{bytes(t.database_bytes)}</span>
              <span className="stat-note">of it {bytes(t.attachment_bytes)} attachments</span>
            </div>
            <div className="stat">
              <span className="stat-label">GST Portal Calls ({monthName(0)})</span>
              <span className="stat-value">{n(t.gst_calls_this_month)}</span>
              <span className="stat-note">
                {monthName(-1)}: {n(t.gst_calls_last_month)}
              </span>
            </div>
          </div>
        </div>
      )}
      <table className="list owner-table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Short Name</th>
            <th>Contact</th>
            <th data-no-search>Status</th>
            <th className="num" data-no-search>
              Companies
            </th>
            <th className="num" data-no-search>
              Users
            </th>
            <th data-no-search>Last Sign-in</th>
            <th className="num" data-no-search>
              Entries ({monthName(0)})
            </th>
            <th className="num" data-no-search>
              Database
            </th>
            <th className="num" data-no-search>
              GST Calls ({monthName(0)})
            </th>
            <th data-no-search>Start Date</th>
            <th data-no-search>Migration Tools</th>
          </tr>
          <ColumnSearch
            onSearch={(values) => {
              setSearch(values);
              setPage(1);
            }}
          />
        </thead>
        <tbody>
          {data?.results.length === 0 && (
            <tr>
              <td colSpan={12} className="small">
                No customers match.
              </td>
            </tr>
          )}
          {data?.results.map((c) => (
            <tr key={c.slug} className={c.status === "Active" ? "" : "inactive"}>
              <td>
                <a href={`#/owner/customers/${c.slug}`}>{c.name}</a>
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
              <td className="num">{n(c.usage.companies)}</td>
              <td className="num">{n(c.usage.active_users)}</td>
              <td className="nowrap">
                {when(c.usage.last_sign_in)}
                {c.usage.last_sign_in_by && <div className="small">{c.usage.last_sign_in_by}</div>}
              </td>
              <td className="num">{n(c.usage.entries_this_month)}</td>
              <td className="num">{bytes(c.usage.database_bytes)}</td>
              <td className="num">{n(c.usage.gst_calls_this_month)}</td>
              <td className="nowrap">{showDate(c.start_date ?? c.created)}</td>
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
      <Pager data={data} noun="customers" onPage={setPage}>
        <label className="show-inactive">
          <input type="checkbox" checked={suspended} onChange={(e) => showSuspended(e.target.checked)} /> Show Suspended
        </label>
      </Pager>
      <p className="small no-print">
        "Entries" counts submitted entries (vouchers, orders, receipts, invoices, stock entries) on the day they were
        submitted. "Database" is the size of the customer's own database, attachments included. "Migration Tools"
        shows Admin › Migration Tools to that customer; untick it after the cutover.
      </p>
    </section>
  );
}

type Detail = Row & {
  months: string[];
  daily: { date: string; count: number }[];
  entries_by_month: { label: string; months: number[] }[];
  companies: { name: string; gstin: string; modules: string[]; branches: number; entries_this_month: number }[];
  users: { name: string; email: string; roles: string; last_sign_in: string | null; is_active: boolean }[];
  gst_by_month: { label: string; months: number[] }[];
  events: { at: string; by: string; action: string; note: string }[];
  documents: KycDoc[];
  document_kinds: Choice[];
};

type KycDoc = {
  id: number;
  kind: string;
  kind_name: string;
  filename: string;
  size: number;
  added_by: string;
  added_at: string;
  checked_by: string;
  checked_at: string | null;
};

/** The documents asked of every customer, in this order; "Other" is never "missing". */
const KYC_KINDS: Choice[] = [
  { code: "gst_certificate", name: "GST Registration Certificate" },
  { code: "pan_card", name: "PAN Card" },
  { code: "incorporation", name: "Certificate of Incorporation" },
  { code: "signatory_id", name: "Signatory's ID (Aadhaar / Passport)" },
  { code: "agreement", name: "Signed MyERP Agreement" },
  { code: "other", name: "Other" },
];
const KYC_ACCEPT = ".pdf,.jpg,.jpeg,.png,.webp,.heic,.doc,.docx,.xls,.xlsx";

function addKyc(slug: string, kind: string, file: File) {
  const form = new FormData();
  form.append("kind", kind);
  form.append("file", file);
  return upload<KycDoc>(`v1/central/tenants/${slug}/documents/`, form);
}

/** Pick the document, then drop or choose its file. */
function KycDrop(props: { kind: string; setKind: (k: string) => void; onFiles: (files: FileList | null) => void; busy?: string }) {
  return (
    <div className="kyc-add no-print">
      <label>
        Document
        <Combobox
          options={KYC_KINDS.map((k) => ({ value: k.code, label: k.name }))}
          value={props.kind}
          onChange={props.setKind}
          ariaLabel="Document"
        />
      </label>
      <div
        className="drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          props.onFiles(e.dataTransfer.files);
        }}
      >
        <span>
          Drop files here, or{" "}
          <label className="attach-pick">
            choose files
            <input
              className="sr-only"
              type="file"
              multiple
              accept={KYC_ACCEPT}
              onChange={(e) => {
                props.onFiles(e.target.files);
                e.target.value = "";
              }}
            />
          </label>
        </span>
        <span className="small">{props.busy || "PDF, images, Word or Excel, up to 10 MB each"}</span>
      </div>
    </div>
  );
}

/** Customer page › KYC Documents: kept on MyERP's side, seen only by the software owner. */
function KycDocuments(props: { slug: string; docs: KycDoc[]; onChange: () => void }) {
  const [kind, setKind] = useState("gst_certificate");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState<unknown>("");
  const base = `v1/central/tenants/${props.slug}/documents/`;
  const add = async (files: FileList | null) => {
    if (!files?.length) return;
    setError("");
    try {
      for (const file of Array.from(files)) {
        setBusy(`Adding ${file.name}…`);
        await addKyc(props.slug, kind, file);
      }
    } catch (err) {
      setError(err);
    } finally {
      setBusy("");
      props.onChange();
    }
  };
  const act = (p: Promise<unknown>) => p.then(props.onChange, setError);
  const rows: { kind: Choice; doc?: KycDoc }[] = [];
  for (const k of KYC_KINDS) {
    const mine = props.docs.filter((d) => d.kind === k.code);
    if (mine.length) mine.forEach((doc) => rows.push({ kind: k, doc }));
    else if (k.code !== "other") rows.push({ kind: k });
  }
  return (
    <Section title="KYC Documents">
      <table className="owner-table">
        <thead>
          <tr>
            <th>Document</th>
            <th>File</th>
            <th>Added By</th>
            <th>Added On</th>
            <th>Checked</th>
            <th className="no-print" />
          </tr>
        </thead>
        <tbody>
          {rows.map(({ kind: k, doc }) => (
            <tr key={doc ? doc.id : k.code}>
              <td>{k.name}</td>
              {doc ? (
                <>
                  <td>
                    <a href={`/api/${base}${doc.id}/`} target="_blank" rel="noreferrer">
                      {doc.filename}
                    </a>
                    <div className="small">{bytes(doc.size)}</div>
                  </td>
                  <td>{doc.added_by}</td>
                  <td className="nowrap">{when(doc.added_at)}</td>
                  <td>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={Boolean(doc.checked_at)}
                        onChange={(e) => act(api(`${base}${doc.id}/`, { checked: e.target.checked }, "PATCH"))}
                      />
                      <span className={`pill ${doc.checked_at ? "on" : "warn"}`}>{doc.checked_at ? "Checked" : "To check"}</span>
                    </label>
                    {doc.checked_at && <div className="small">{doc.checked_by}</div>}
                  </td>
                  <td className="no-print">
                    <button type="button" className="link danger" onClick={() => act(api(`${base}${doc.id}/`, undefined, "DELETE"))}>
                      Remove
                    </button>
                  </td>
                </>
              ) : (
                <td colSpan={5} className="small">
                  Not added
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      <KycDrop kind={kind} setKind={setKind} onFiles={add} busy={busy} />
      <ErrorNote error={error} />
      <p className="small">Kept on MyERP's side and seen only by the software owner; the customer never sees them.</p>
    </Section>
  );
}

/** Owner Console › one customer: usage, companies, users, GST calls, switches, Activity. */
function CustomerPage({ slug }: { slug: string }) {
  const [c, setC] = useState<Detail | null>(null);
  const [error, setError] = useState<unknown>("");
  const [userPage, setUserPage] = useState(1);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const printing = usePrintMenu({ title: c ? c.name : "Customer" });
  const reload = useCallback(() => api<Detail>(`v1/central/tenants/${slug}/`).then(setC, setError), [slug]);
  useEffect(() => {
    reload();
  }, [reload]);
  const change = (body: Record<string, unknown>) =>
    api(`v1/central/tenants/${slug}/`, body, "PATCH").then(
      () => {
        setAsking(false);
        setReason("");
        setError("");
        return reload();
      },
      setError,
    );
  if (!c) return error ? <ErrorNote error={error} /> : <p>Loading…</p>;
  const u = c.usage;
  const active = c.status === "Active";
  const top = Math.max(1, ...c.daily.map((d) => d.count));
  const month = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleString("en-GB", { month: "short" });
  const users = c.users.slice((userPage - 1) * 25, userPage * 25);
  const userPaged: Paged<unknown> = {
    count: c.users.length,
    page: userPage,
    pages: Math.max(1, Math.ceil(c.users.length / 25)),
    page_size: 25,
    results: users,
  };
  const sum = (rows: { months: number[] }[], i: number) => rows.reduce((t, r) => t + r.months[i], 0);
  return (
    <section className="page">
      <PageHeader
        title={c.name}
        crumbs={[{ label: "Customers", href: "#/owner" }]}
        sub={`${c.slug} · ${c.status} · started ${showDate(c.start_date ?? c.created)}`}
        actions={
          <>
            {active ? (
              <button type="button" className="link danger" onClick={() => setAsking(true)}>
                Suspend
              </button>
            ) : (
              <button type="button" onClick={() => change({ status: "active" })}>
                Reactivate
              </button>
            )}
            {active && (
              <button
                type="button"
                className="link"
                title="On an address shared by several customers (no domain yet), open this customer's MyERP here; sign in as one of its users"
                onClick={() => (window.location.href = `/api/group/${c.slug}/`)}
              >
                Open This Customer
              </button>
            )}
            {printing.buttons}
            <button type="button" className="link" onClick={() => (window.location.hash = "#/owner")}>
              Close
            </button>
          </>
        }
      />
      {printing.panel}
      <ErrorNote error={error} />
      {asking && (
        <Section title="Suspend This Customer">
          <p className="small">
            Nobody at {c.name} can sign in while it is suspended. Their data stays, and "Reactivate" lets them back in.
          </p>
          <label>
            <span className="req">Reason</span>
            <input autoFocus value={reason} maxLength={300} onChange={(e) => setReason(e.target.value)} />
          </label>
          <div className="buttons">
            <button type="button" className="link danger" onClick={() => change({ status: "suspended", reason })}>
              Suspend
            </button>
            <button type="button" className="link" onClick={() => setAsking(false)}>
              Cancel
            </button>
          </div>
        </Section>
      )}
      <div className="side-layout">
        <div className="side-main">
          <Section title="Usage">
            <div className="stats">
              <div className="stat">
                <span className="stat-label">Entries ({monthName(0)})</span>
                <span className="stat-value">{n(u.entries_this_month)}</span>
                <span className="stat-note">
                  {monthName(-1)}: {n(u.entries_last_month)}
                </span>
              </div>
              <div className="stat">
                <span className="stat-label">People Signed In ({monthName(0)})</span>
                <span className="stat-value">{n(u.signed_in_this_month)}</span>
                <span className="stat-note">of {n(u.active_users)} users</span>
              </div>
              <div className="stat">
                <span className="stat-label">GST Portal Calls ({monthName(0)})</span>
                <span className="stat-value">{n(u.gst_calls_this_month)}</span>
                <span className="stat-note">
                  {monthName(-1)}: {n(u.gst_calls_last_month)}
                </span>
              </div>
            </div>
            <p className="small">Entries per day, last 14 days</p>
            <div className="day-bars" role="img" aria-label="Entries per day, last 14 days">
              {c.daily.map((d) => (
                <div key={d.date} className="day-bar">
                  <span className="small">{n(d.count)}</span>
                  <i style={{ height: `${Math.round((d.count / top) * 120)}px` }} />
                  <span className="small">{Number(d.date.slice(8))}</span>
                </div>
              ))}
            </div>
          </Section>
          <Section title="Entries by Month">
            <table className="owner-table">
              <thead>
                <tr>
                  <th>Entry</th>
                  {c.months.map((m) => (
                    <th key={m} className="num">
                      {month(m)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {c.entries_by_month.map((g) => (
                  <tr key={g.label}>
                    <td>{g.label}</td>
                    {g.months.map((v, i) => (
                      <td key={i} className="num">
                        {n(v)}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr className="total">
                  <td>Total</td>
                  {c.months.map((m, i) => (
                    <td key={m} className="num">
                      {n(sum(c.entries_by_month, i))}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
          </Section>
          <Section title="Companies">
            <table className="owner-table">
              <thead>
                <tr>
                  <th>Company</th>
                  <th>GSTIN</th>
                  <th>Modules</th>
                  <th className="num">Branches</th>
                  <th className="num">Entries ({monthName(0)})</th>
                </tr>
              </thead>
              <tbody>
                {c.companies.length === 0 && (
                  <tr>
                    <td colSpan={5} className="small">
                      No companies yet: the customer's Owner adds them.
                    </td>
                  </tr>
                )}
                {c.companies.map((co) => (
                  <tr key={co.name}>
                    <td>{co.name}</td>
                    <td>{co.gstin}</td>
                    <td>{co.modules.join(", ")}</td>
                    <td className="num">{n(co.branches)}</td>
                    <td className="num">{n(co.entries_this_month)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Section>
          <KycDocuments slug={c.slug} docs={c.documents} onChange={reload} />
          <Section title="Users">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Sign-in Email</th>
                  <th>Roles</th>
                  <th>Last Sign-in</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {users.map((p) => (
                  <tr key={p.email} className={p.is_active ? "" : "inactive"}>
                    <td>{p.name}</td>
                    <td>{p.email}</td>
                    <td>{p.roles}</td>
                    <td>{when(p.last_sign_in)}</td>
                    <td>
                      <span className={`pill ${p.is_active ? "on" : ""}`}>{p.is_active ? "Active" : "Disabled"}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pager data={userPaged} noun="users" onPage={setUserPage}>
              <span className="small">Read only here: the customer's Owner adds and changes users.</span>
            </Pager>
          </Section>
          <Section title="GST Portal Calls">
            <table className="owner-table">
              <thead>
                <tr>
                  <th>Call</th>
                  {c.months.map((m) => (
                    <th key={m} className="num">
                      {month(m)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {c.gst_by_month.map((g) => (
                  <tr key={g.label}>
                    <td>{g.label}</td>
                    {g.months.map((v, i) => (
                      <td key={i} className="num">
                        {n(v)}
                      </td>
                    ))}
                  </tr>
                ))}
                <tr className="total">
                  <td>Total</td>
                  {c.months.map((m, i) => (
                    <td key={m} className="num">
                      {n(sum(c.gst_by_month, i))}
                    </td>
                  ))}
                </tr>
              </tbody>
            </table>
            <p className="small">Failed calls are counted too (the GSP bills them).</p>
          </Section>
        </div>
        <div className="side-col">
          <Section title="Switches">
            <label className="check">
              <input type="checkbox" checked={c.migration_tools} onChange={(e) => change({ migration_tools: e.target.checked })} />
              Migration Tools
            </label>
            <p className="small">Shows Admin › Migration Tools to this customer. Untick after cutover.</p>
          </Section>
          <Section title="Details">
            <dl className="kv">
              <div>
                <dt>Short Name</dt>
                <dd>{c.slug}</dd>
              </div>
              <div>
                <dt>Status</dt>
                <dd>{c.status}</dd>
              </div>
              <div>
                <dt>Start Date</dt>
                <dd>{showDate(c.start_date ?? c.created)}</dd>
              </div>
              <div>
                <dt>Contact</dt>
                <dd>
                  {c.contact_name || "—"}
                  {c.contact_email && <div className="small">{c.contact_email}</div>}
                  {c.contact_mobile && <div className="small">{c.contact_mobile}</div>}
                </dd>
              </div>
              {c.legal_name && (
                <div>
                  <dt>Legal Name</dt>
                  <dd>{c.legal_name}</dd>
                </div>
              )}
              {c.gstin && (
                <div>
                  <dt>GSTIN</dt>
                  <dd>{c.gstin}</dd>
                </div>
              )}
              {c.pan && (
                <div>
                  <dt>PAN</dt>
                  <dd>{c.pan}</dd>
                </div>
              )}
              {c.address && (
                <div>
                  <dt>Address</dt>
                  <dd>{[c.address, c.city, c.pincode, c.state_name].filter(Boolean).join(", ")}</dd>
                </div>
              )}
              <div>
                <dt>Database</dt>
                <dd>{bytes(u.database_bytes)}</dd>
              </div>
              <div>
                <dt>Attachments</dt>
                <dd>
                  {bytes(u.attachment_bytes)} · {n(u.attachments)} files
                </dd>
              </div>
              <div>
                <dt>Companies</dt>
                <dd>{n(u.companies)}</dd>
              </div>
              <div>
                <dt>Users</dt>
                <dd>
                  {n(u.users)} ({n(u.active_users)} active)
                </dd>
              </div>
            </dl>
          </Section>
          <Section title="Activity">
            {c.events.length === 0 && <p className="small">Nothing yet.</p>}
            {c.events.map((e, i) => (
              <div key={i} className="owner-event">
                <b>{e.action}</b>
                {e.note && <span>: {e.note}</span>}
                <div className="small">
                  {e.by} · {when(e.at)}
                </div>
              </div>
            ))}
          </Section>
        </div>
      </div>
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

/** While Add Customer builds the customer's database (Sidharth, 2026-12-02: "when i click save it
 * just stays there"): one request of about 20-40 seconds, so the bar follows the clock, stops
 * short of the end until the answer comes, and the seconds show it is still working. */
function MakingProgress(props: { name: string }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const started = Date.now();
    window.scrollTo({ top: 0, behavior: "smooth" });
    const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - started) / 1000)), 500);
    return () => window.clearInterval(timer);
  }, []);
  const share = Math.min(95, (seconds / 40) * 100);
  return (
    <Section title="Making the Customer">
      <p>
        Making the database for {props.name || "the customer"} and its Owner. This takes about half a minute;
        keep this page open.
      </p>
      <div className="progress" role="progressbar" aria-valuenow={Math.round(share)} aria-valuemin={0} aria-valuemax={100}>
        <i style={{ width: `${share}%` }} />
      </div>
      <div className="progress-text">
        <span>{seconds < 60 ? "Working…" : "Still working, nearly there…"}</span>
        <span>{seconds} s</span>
      </div>
    </Section>
  );
}

/** Owner Console › Add Customer: makes the customer's own database and its Owner (super user). */
function AddCustomer() {
  const [setup, setSetup] = useState<Setup | null>(null);
  const [form, setForm] = useState<Form>(BLANK);
  const [sameOwner, setSameOwner] = useState(true);
  const [migration, setMigration] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>("");
  const [lookup, setLookup] = useState("");
  const [kycKind, setKycKind] = useState("gst_certificate");
  const [kyc, setKyc] = useState<{ kind: string; file: File }[]>([]);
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
      const failed: string[] = [];
      for (const k of kyc) {
        await addKyc(made.slug, k.kind, k.file).catch((e: ApiError) => failed.push(`${k.file.name}: ${e.message}`));
      }
      const note = failed.length ? ` These KYC files were not added; add them on its page: ${failed.join("; ")}` : "";
      try {
        sessionStorage.setItem(DONE_KEY, `${made.name} is ready. ${made.owner} can sign in with Google.${note}`);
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
      {busy && <MakingProgress name={form.name} />}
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
      <Section title="KYC Documents">
        {kyc.length > 0 && (
          <table className="owner-table">
            <thead>
              <tr>
                <th>Document</th>
                <th>File</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {kyc.map((k, i) => (
                <tr key={i}>
                  <td>{KYC_KINDS.find((x) => x.code === k.kind)?.name}</td>
                  <td>
                    {k.file.name} <span className="small">{bytes(k.file.size)}</span>
                  </td>
                  <td>
                    <button type="button" className="link danger" onClick={() => setKyc(kyc.filter((_, j) => j !== i))}>
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <KycDrop
          kind={kycKind}
          setKind={setKycKind}
          onFiles={(files) => files && setKyc([...kyc, ...Array.from(files).map((file) => ({ kind: kycKind, file }))])}
        />
        <p className="small">
          The GST certificate, PAN card, incorporation certificate, signatory's ID and signed agreement. Added when you
          click "Save"; they can also be added later on the customer's page. Seen only by the software owner.
        </p>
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
