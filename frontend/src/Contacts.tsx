import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { announceCreated, announceSaved, closeThisTab, getWorkingCompany, useCreated, useNewName } from "./Create";
import { api, type SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { PageHeader, Section } from "./Brand";
import { Combobox } from "./Combobox";
import { ErrorNote, useOpenParam } from "./ErrorNote";
import { exportSearch, useExchange } from "./Exchange";
import { ActionCells, ActionHeads } from "./RowActions";
import { FormPage, hashParam, openTab, SidePanel, SideRows } from "./Master";
import { ColumnSearch } from "./ColumnSearch";
import { useOnReturn } from "./Refresh";
import { useColumns } from "./Columns";
import { Pager, ShowInactive, useShowInactive, type Paged } from "./Pager";
import { useKept } from "./Keep";
import { CONTACT_KINDS } from "./Parties";

/** One party a contact is linked to, with the party's ledgers (to open it). */
export type ContactParty = {
  party: number;
  name: string;
  designation: string;
  is_primary: boolean;
  kinds: string[];
  ledgers: { id: number; company: number; side: string }[];
};

/** Masters › Contacts (Sidharth, 2026-12-11, mockups/shared-contacts): one record per
 * person, shared by every customer and supplier they deal for. Name, phone and email
 * changed here change on every party; designation and contact types are set on each
 * party's own Contacts box. */
export type Contact = {
  id: number;
  name: string;
  phone: string;
  email: string;
  other_phone: string;
  notes: string;
  is_active: boolean;
  party_count: number;
  parties: ContactParty[];
};

const formParam = () => hashParam("form");
const kindLabel = (code: string) => CONTACT_KINDS.find(([k]) => k === code)?.[1] ?? code;
const types = (p: ContactParty) => [p.is_primary ? "Main" : "", ...p.kinds.map(kindLabel)].filter(Boolean).join(", ");
const sides = (p: ContactParty) =>
  [...new Set(p.ledgers.map((l) => (l.side === "customer" ? "Customer" : l.side === "supplier" ? "Supplier" : "")))].filter(Boolean).join(", ");

/** Where a party opens: its ledger in the company being worked in, else its first. */
function partyHref(p: ContactParty): string | null {
  const here = getWorkingCompany();
  const ledger = p.ledgers.find((l) => l.company === here) ?? p.ledgers[0];
  return ledger ? `#/companies/${ledger.company}/ledgers?open=${ledger.id}` : null;
}

export function ContactsPage({ session }: { session: SignedIn }) {
  const canEdit = session.permissions.includes("masters.edit");
  const form = formParam();
  if (form) return <ContactFormTab form={form} canEdit={canEdit} />;
  return <ContactList session={session} canEdit={canEdit} />;
}

function ContactList(props: { session: SignedIn; canEdit: boolean }) {
  const { canEdit } = props;
  const [data, setData] = useState<Paged<Contact> | null>(null);
  const [page, setPage] = useKept("Contacts.page", 1);
  const [searches, setSearches] = useKept<Record<string, string>>("Contacts.searches", {});
  const [typed, setTyped] = useKept<Record<string, string>>("Contacts.typed", {});
  const [inactive, setInactive] = useShowInactive();
  const [duplicates, setDuplicates] = useKept("Contacts.duplicates", false);
  const [selected, setSelected] = useState<Contact | null>(null);
  const [merging, setMerging] = useState<Contact | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (JSON.stringify(typed) === JSON.stringify(searches)) return;
    const wait = setTimeout(() => {
      setSearches(typed);
      setPage(1);
      setSelected(null);
    }, 300);
    return () => clearTimeout(wait);
  }, [typed, searches]);
  const turnPage = (p: number) => {
    setPage(p);
    setSelected(null);
  };
  const columns = useColumns<Contact>("contacts", [
    {
      key: "name",
      label: "Name",
      fixed: true,
      search: "name",
      cell: (c) => (
        <>
          {c.name}
          {!c.is_active && <span className="pill">Disabled</span>}
        </>
      ),
    },
    { key: "phone", label: "Phone", standard: true, search: "phone", cell: (c) => [c.phone, c.other_phone].filter(Boolean).join(" · ") },
    { key: "email", label: "Email", standard: true, search: "email", cell: (c) => c.email },
    {
      key: "parties",
      label: "Contact For",
      standard: true,
      search: "parties",
      cell: (c) => (c.parties.length ? c.parties.map((p) => p.name).join(", ") : <span className="small">No party yet</span>),
    },
    { key: "notes", label: "Notes", search: "notes", cell: (c) => c.notes },
  ]);
  const sortKey = columns.sort;
  const reload = useCallback(() => {
    const q = new URLSearchParams({ page: String(page) });
    Object.entries(searches).forEach(([k, v]) => {
      if (v.trim()) q.set(k, v.trim());
    });
    if (inactive) q.set("inactive", "1");
    if (duplicates) q.set("duplicates", "1");
    if (sortKey) q.set("sort", sortKey);
    return api<Paged<Contact>>(`v1/contacts/?${q}`)
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((err: Error) => setError(err.message));
  }, [page, searches, inactive, duplicates, sortKey]);
  useEffect(() => {
    reload();
  }, [reload]);
  useOnReturn(reload);
  const shown = columns.shown;
  const onSearch = useCallback(
    (values: string[]) => {
      const next: Record<string, string> = {};
      shown.forEach((c, i) => {
        if (c.search && values[i]?.trim()) next[c.search] = values[i];
      });
      setTyped((was) => (JSON.stringify(was) === JSON.stringify(next) ? was : next));
    },
    [shown],
  );
  const contacts = useMemo(() => data?.results ?? [], [data]);
  const show = useCallback((id: number) => {
    api<Contact>(`v1/contacts/${id}/`).then(setSelected, () => undefined);
  }, []);
  useCreated("contact_saved", (c) => {
    reload();
    show(c.id);
  });
  const startName = useNewName();
  useEffect(() => {
    if (startName && canEdit) window.location.hash = `#/contacts?form=new&new=${encodeURIComponent(startName)}`;
  }, [startName, canEdit]);
  const io = useExchange({
    master: "contacts",
    noun: "contacts",
    session: props.session,
    onImported: () => void reload(),
    printScreen: { title: "Contacts" },
    extra: [columns.item],
    filter: {
      search: exportSearch({ ...searches, ...(duplicates ? { duplicates: "1" } : {}) }, { inactive }),
      count: data?.count ?? 0,
      active: duplicates || Object.values(searches).some((v) => v.trim()),
    },
  });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (openId) {
      show(openId);
      opened();
    }
  }, [openId, opened, show]);
  const current = selected ?? contacts[0] ?? null;
  const edit = (what: number | string) => openTab(`#/contacts?form=${what}`);
  const filtered = duplicates || Object.values(searches).some((v) => v.trim());
  const count = data?.count ?? 0;
  return (
    <section className="page">
      <PageHeader
        title="Contacts"
        sub={`${data === null ? "Loading…" : `${count.toLocaleString("en-IN")}${duplicates ? " possible duplicates" : `${inactive ? "" : " active"} ${count === 1 ? "contact" : "contacts"}${filtered ? " match" : ""}`} · `}one record per person, shared by every customer and supplier they deal for.`}
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => edit("new")}>Add Contact</button>}
          </>
        }
      />
      {error && <p className="error">{error}</p>}
      {io.panel}
      {columns.panel}
      <div className="side-layout">
        <div className="side-main">
          <div className="list-ticks no-print">
            <label className="show-inactive">
              <input
                type="checkbox"
                checked={duplicates}
                onChange={(e) => {
                  setDuplicates(e.target.checked);
                  turnPage(1);
                }}
              />{" "}
              Show Possible Duplicates
            </label>
            {duplicates && <span className="small"> The same name, or the same email on two contacts. Merge those that are one person.</span>}
          </div>
          <table className="pick">
            <thead>
              <tr>
                {shown.map((c) => (
                  <th key={c.key} className={c.num ? "num" : undefined} data-no-search={c.search ? undefined : ""}>
                    {columns.heading(c)}
                  </th>
                ))}
                <ActionHeads />
              </tr>
              <ColumnSearch key={shown.map((c) => c.key).join(",")} onSearch={onSearch} />
            </thead>
            <tbody>
              {contacts.map((c) => (
                <tr
                  key={c.id}
                  className={`${c.is_active ? "" : "off"}${current?.id === c.id ? " selected" : ""}`}
                  onClick={() => setSelected(c)}
                  onDoubleClick={() => edit(c.id)}
                >
                  {shown.map((col) => (
                    <td key={col.key} className={col.num ? "num" : undefined}>
                      {col.cell(c)}
                    </td>
                  ))}
                  <ActionCells canEdit={canEdit} onOpen={() => edit(c.id)} />
                </tr>
              ))}
              {data !== null && contacts.length === 0 && (
                <tr>
                  <td colSpan={shown.length + 2} className="small">
                    {duplicates ? "No possible duplicates." : filtered ? "No contact matches." : 'No contacts yet. Add them on a customer or supplier, or click "Add Contact".'}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <Pager data={data} noun="contacts" onPage={turnPage}>
            <ShowInactive
              noun="Contacts"
              on={inactive}
              onChange={(v) => {
                setInactive(v);
                turnPage(1);
              }}
            />
          </Pager>
        </div>
        <div className="side-col">
          <SidePanel title="Contact Details">
            {current ? (
              <>
                <SideRows
                  rows={[
                    ["Name", current.name],
                    ["Phone", current.phone],
                    ["Other Phone", current.other_phone],
                    ["Email", current.email],
                    ["Contact For", current.parties.map((p) => p.name).join(", ") || "No party yet"],
                    ["Disabled", current.is_active ? "No" : "Yes"],
                    ["Notes", current.notes],
                  ]}
                />
                {canEdit && (
                  <button type="button" className="link" onClick={() => setMerging(current)}>
                    Merge…
                  </button>
                )}
              </>
            ) : (
              <p className="small">Click a row to see its details here.</p>
            )}
          </SidePanel>
          <SidePanel title="Activity">
            <ChangeLog type="contact" id={current?.id} stamp={JSON.stringify(current ?? contacts.length)} />
          </SidePanel>
        </div>
      </div>
      {merging && (
        <MergePopup
          keep={merging}
          near={contacts.filter((c) => c.id !== merging.id)}
          onClose={() => setMerging(null)}
          onMerged={(c) => {
            setMerging(null);
            setSelected(c);
            reload();
          }}
        />
      )}
    </section>
  );
}

/** "Merge…" (preview 3): two contacts that are one person become one. The person picks
 * which name, phone and email to keep; the parties of both stay linked. */
function MergePopup(props: { keep: Contact; near: Contact[]; onClose: () => void; onMerged: (c: Contact) => void }) {
  const { keep } = props;
  const [typed, setTyped] = useState("");
  const [found, setFound] = useState<{ id: number; name: string; phone: string; email: string; parties: { name: string }[] }[]>([]);
  const [other, setOther] = useState<Contact | null>(null);
  const [take, setTake] = useState<Record<string, "keep" | "other">>({ name: "keep", phone: "keep", email: "keep" });
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    const q = typed.trim();
    const t = setTimeout(() => {
      if (q) api<typeof found>(`v1/contacts/?q=${encodeURIComponent(q)}`).then(setFound, () => setFound([]));
      else setFound([]);
    }, 250);
    return () => clearTimeout(t);
  }, [typed]);
  // Look-alikes on the list come first, then what the search finds.
  const options = [
    ...props.near.map((c) => ({ value: String(c.id), label: c.name, hint: [c.phone, c.email].filter(Boolean).join(" · ") })),
    ...found
      .filter((c) => c.id !== keep.id && !props.near.some((n) => n.id === c.id))
      .map((c) => ({ value: String(c.id), label: c.name, hint: [c.phone, c.email].filter(Boolean).join(" · "), search: c.phone.replace(/\D/g, "") })),
  ];
  const pick = (v: string) => {
    if (!v) return setOther(null);
    api<Contact>(`v1/contacts/${v}/`).then((c) => {
      setOther(c);
      // Keep a value where only one of the two has it.
      setTake({
        name: "keep",
        phone: !keep.phone && c.phone ? "other" : "keep",
        email: !keep.email && c.email ? "other" : "keep",
      });
    });
  };
  const merge = () => {
    if (!other) return;
    setBusy(true);
    setError("");
    api<Contact>(`v1/contacts/${keep.id}/merge/`, { other: other.id, ...take })
      .then(props.onMerged)
      .catch((err) => {
        setError(err);
        setBusy(false);
      });
  };
  const where = (c: Contact) => c.parties.map((p) => p.name).join(", ") || "no party";
  const row = (field: "name" | "phone" | "email", label: string) => (
    <tr>
      <th>{label}</th>
      {(["keep", "other"] as const).map((side) => {
        const c = side === "keep" ? keep : other!;
        return (
          <td key={side}>
            <label className="check">
              <input type="radio" name={`take-${field}`} checked={take[field] === side} onChange={() => setTake({ ...take, [field]: side })} />
              {c[field] || "—"}
            </label>
          </td>
        );
      })}
    </tr>
  );
  return (
    <div className="popup-back" role="presentation">
      <div className="popup merge-contacts" role="dialog" aria-modal="true" aria-label="Merge Contacts">
        <h3>Merge Contacts</h3>
        <label>
          Merge "{keep.name}" With
          <Combobox ariaLabel="Merge With" value={other ? String(other.id) : ""} placeholder="Type a name, phone or email" options={options} onType={setTyped} onChange={pick} />
        </label>
        {other && (
          <>
            <p>
              These 2 become <strong>one contact</strong>, linked to the parties of both. Pick which value to keep:
            </p>
            <table className="grid">
              <thead>
                <tr>
                  <th />
                  <th>
                    {keep.name} ({where(keep)})
                  </th>
                  <th>
                    {other.name} ({where(other)})
                  </th>
                </tr>
              </thead>
              <tbody>
                {row("name", "Name")}
                {row("phone", "Phone")}
                {row("email", "Email")}
              </tbody>
            </table>
            <p className="small">Designation and Contact Type on each party stay as they are. The phone not kept is kept as "Other Phone".</p>
          </>
        )}
        <ErrorNote error={error} />
        <div className="popup-actions">
          <button type="button" className="link" onClick={props.onClose}>
            Cancel
          </button>
          <button type="button" disabled={!other || busy} onClick={merge}>
            Merge
          </button>
        </div>
      </div>
    </div>
  );
}

function ContactFormTab(props: { form: string; canEdit: boolean }) {
  const key = Number(props.form);
  const [loaded, setLoaded] = useState(props.form === "new");
  const [target, setTarget] = useState<Contact | null>(null);
  useEffect(() => {
    if (props.form === "new") return;
    api<Contact>(`v1/contacts/${key}/`)
      .then(setTarget, () => setTarget(null))
      .finally(() => setLoaded(true));
  }, [props.form, key]);
  const startName = useNewName();
  const finish = (saved?: { id: number; name: string }) => {
    if (saved) announceSaved("contact_saved", saved);
    closeThisTab(() => {
      window.location.hash = "#/contacts";
    });
  };
  const readOnly = !props.canEdit;
  const title = props.form === "new" ? "Add Contact" : readOnly ? "View Contact" : "Edit Contact";
  if (!loaded)
    return (
      <section className="page">
        <PageHeader title={title} />
      </section>
    );
  if (props.form !== "new" && target === null)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">That contact was not found.</p>
      </section>
    );
  return <ContactForm title={title} contact={target} startName={startName ?? undefined} readOnly={readOnly} onDone={finish} />;
}

function ContactForm(props: { title: string; contact: Contact | null; startName?: string; readOnly: boolean; onDone: (saved?: { id: number; name: string }) => void }) {
  const c = props.contact;
  const [name, setName] = useState(c?.name ?? props.startName ?? "");
  const [phone, setPhone] = useState(c?.phone ?? "");
  const [email, setEmail] = useState(c?.email ?? "");
  const [otherPhone, setOtherPhone] = useState(c?.other_phone ?? "");
  const [notes, setNotes] = useState(c?.notes ?? "");
  const [disabled, setDisabled] = useState(c ? !c.is_active : false);
  const [error, setError] = useState<unknown>("");
  const [busy, setBusy] = useState(false);
  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    setBusy(true);
    const body = { name, phone, email, other_phone: otherPhone, notes };
    try {
      if (c) {
        await api(`v1/contacts/${c.id}/`, { ...body, is_active: !disabled }, "PATCH");
        props.onDone({ id: c.id, name });
      } else {
        const made = await api<{ id: number; name: string }>("v1/contacts/", body);
        announceCreated("contact", made);
        props.onDone(made);
      }
    } catch (err) {
      setError(err);
      setBusy(false);
    }
  };
  const parties = c?.parties ?? [];
  return (
    <FormPage
      title={props.title}
      sub={c ? c.name : undefined}
      formId="contact-form"
      onSubmit={save}
      onCancel={() => props.onDone()}
      busy={busy}
      error={error}
      readOnly={props.readOnly}
      disabled={c ? { value: disabled, set: setDisabled } : undefined}
      activity={c ? <ChangeLog type="contact" id={c.id} stamp={JSON.stringify(c)} /> : undefined}
      share={c ? { type: "contact", id: c.id, master: true } : undefined}
      tips={
        c && parties.length > 1 ? (
          <p className="small">
            Name, phone and email changed here change on all {parties.length} parties this person is contact for.
          </p>
        ) : undefined
      }
    >
      <Section title="Contact Details">
        <p className="small">
          <span className="req-star">*</span> Required
        </p>
        <div className="item-fields">
          <label>
            <span className="req">Name</span>
            <input required autoFocus value={name} disabled={props.readOnly} onChange={(e) => setName(e.target.value)} />
          </label>
          <label>
            Phone
            <input value={phone} inputMode="tel" maxLength={20} disabled={props.readOnly} onChange={(e) => setPhone(e.target.value)} />
            <span className="small">No other contact may have this phone</span>
          </label>
          <label>
            Email
            <input type="email" value={email} disabled={props.readOnly} onChange={(e) => setEmail(e.target.value)} />
          </label>
          <label>
            Other Phone
            <input value={otherPhone} inputMode="tel" maxLength={20} disabled={props.readOnly} onChange={(e) => setOtherPhone(e.target.value)} />
            <span className="small">An office line; may be shared</span>
          </label>
          <label>
            Notes
            <input value={notes} maxLength={300} disabled={props.readOnly} onChange={(e) => setNotes(e.target.value)} />
          </label>
        </div>
      </Section>
      {c && (
        <Section title={`Contact For These Parties (${parties.length})`}>
          {parties.length === 0 ? (
            <p className="small">Not on any customer or supplier yet. Add this person from a party's "Contacts" box ("Add Contact").</p>
          ) : (
            <table className="row-list">
              <thead>
                <tr>
                  <th>Party</th>
                  <th>Customer / Supplier</th>
                  <th>Designation</th>
                  <th>Contact Type</th>
                </tr>
              </thead>
              <tbody>
                {parties.map((p) => {
                  const href = partyHref(p);
                  return (
                    <tr key={p.party}>
                      <td>{href ? <a href={href}>{p.name}</a> : p.name}</td>
                      <td>{sides(p)}</td>
                      <td>{p.designation}</td>
                      <td>{types(p)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
          <p className="small">Add or remove parties from each party's own "Contacts" box. Designation and Contact Type are set there.</p>
        </Section>
      )}
    </FormPage>
  );
}
