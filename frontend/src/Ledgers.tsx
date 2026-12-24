import { TdsSectionPicker } from "./Tds";
import { HoldBanner, useHold } from "./HoldBanner";
import { Combobox } from "./Combobox";
import { announceCreated, announceSaved, closeOrStay, closeThisTab, creatable, useCreated, useNewName, type Creatable } from "./Create";
import { type FieldPlace, useOpenParam, ErrorNote } from "./ErrorNote";
import { FormEvent, KeyboardEvent, ReactNode, useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, SignedIn } from "./api";
import { ChangeLog } from "./Audit";
import { priceBody } from "./PriceLines";
import { blankParty, GstinField, LeiSearch, PartyFields, PartyNumber, PartySummary, type Party, type PartyTab } from "./Parties";
import { longDate, money, useStates, type Company, type Group } from "./Companies";
import { FormPage, hashParam, openTab, SidePanel, SideRows, useFoldTop } from "./Master";
import { Chevron, Field, FieldBoxes, Fields, LevelPicker, PageHeader, Section } from "./Brand";
import { exportSearch, useExchange } from "./Exchange";
import { InUseNote, isLocked, Locked, type LockInfo } from "./Lock";
import { useOnReturn } from "./Refresh";
import { ColumnSearch } from "./ColumnSearch";
import { Pager, ShowInactive, useShowInactive, type Paged } from "./Pager";
import { useKept } from "./Keep";
import { Connections } from "./Connections";
import { FoldAll, useSectionsOpen } from "./FoldAll";

export type Ledger = {
  id: number;
  name: string;
  group: number;
  group_name: string;
  nature: string;
  is_active: boolean;
  lock?: LockInfo;
  /** "fixed": one of the six fixed system ledgers; "system": another ledger MyERP posts to; "": added by a person. */
  system?: string;
  notes: string;
  /** The TDS section a purchase bill line booked to this expense ledger deducts under. */
  tds_section?: string;
  bank_name: string;
  account_number: string;
  ifsc: string;
  swift_code: string;
  /** Exports (Sidharth, 2026-12-17): the bank's AD code and the bank abroad that receives foreign currency for it. */
  ad_code?: string;
  correspondent_bank?: string;
  correspondent_swift?: string;
  correspondent_account?: string;
  bank_branch: string;
  opening_amount: string;
  opening_side: Side;
  bill_wise: boolean;
  opening_bills: Bill[];
  currency: string | null;
  opening_fc_amount: string;
  opening_rate: string | null;
  party: Party | null;
};
type Currency = { code: string; name: string; symbol: string };
type Side = "dr" | "cr";
const SIDES = [
  { value: "dr", label: "Dr" },
  { value: "cr", label: "Cr" },
];
type Bill = {
  ref: string;
  bill_date: string;
  due_date: string | null;
  amount: string;
  side: Side;
  fc_amount?: string | null;
  rate?: string | null;
};
type Detail = { company: Company; ledger_groups: Group[] };

const NATURE: Record<string, string> = { asset: "Asset", liability: "Liability", income: "Income", expense: "Expense" };

// Groups in tree order, each with its depth, for indented pickers.
function treeOrder(groups: Group[]): { group: Group; depth: number }[] {
  const children = new Map<number | null, Group[]>();
  for (const g of groups) children.set(g.parent, [...(children.get(g.parent) ?? []), g]);
  const out: { group: Group; depth: number }[] = [];
  const walk = (parent: number | null, depth: number) => {
    for (const g of children.get(parent) ?? []) {
      out.push({ group: g, depth });
      walk(g.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

function GroupSelect(props: {
  groups: { group: Group; depth: number }[];
  value: string;
  onChange: (v: string) => void;
  all?: string;
  create?: Creatable;
}) {
  return (
    <Combobox
      value={props.value}
      required={!props.all}
      empty={props.all}
      placeholder="Type to search groups…"
      options={props.groups
        .filter(({ group }) => group.is_active || props.all !== undefined || String(group.id) === props.value)
        .map(({ group, depth }) => ({ value: String(group.id), label: group.name, indent: depth }))}
      onChange={props.onChange}
      create={props.create}
    />
  );
}


/** `#/companies/<id>/ledgers?form=new`, `new-in-<group id>`, `<ledger id>` or `copy-<ledger id>`: this tab
 * was opened to add, change, view or duplicate one ledger (Sidharth, 2026-11-14). */
const formParam = () => hashParam("form");
const ledgersHash = (company: number, query = "") => `#/companies/${company}/ledgers${query}`;

/** Masters > Ledgers: the group tree on the left, the selected ledger's panels on the right.
 * Add, Edit, View and Duplicate each open in a new tab. */
export function LedgersPage(props: { companyId: number; groupId?: number; session: SignedIn }) {
  const form = formParam();
  if (form) return <LedgerFormTab companyId={props.companyId} form={form} session={props.session} />;
  return <LedgerList {...props} />;
}

/** One group's share of the paged list: how many ledgers it holds directly, their opening
 * total, and the page of them shown. */
type GroupPage = Paged<Ledger> & { net: string };
type LedgerPages = { count: number; groups: Record<string, GroupPage> };

function LedgerList(props: { companyId: number; groupId?: number; session: SignedIn }) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [data, setData] = useState<LedgerPages | null>(null);
  const [typed, setTyped] = useKept("Ledgers.typed", "");
  const [name, setName] = useKept("Ledgers.name", "");
  const [pages, setPages] = useKept<Record<number, number>>("Ledgers.pages", {});
  const [inactive, setInactive] = useShowInactive();
  const [groupFilter, setGroupFilter] = useState(props.groupId ? String(props.groupId) : "");
  const [selectedId, setSelectedId] = useKept<number | null>("Ledgers.selectedId", null);
  const [error, setError] = useState("");
  const canEdit = props.session.permissions.includes("masters.edit");
  const ordered = useMemo(() => treeOrder(detail?.ledger_groups ?? []), [detail]);
  const edit = (what: number | string) => openTab(ledgersHash(props.companyId, `?form=${what}`));

  const loadDetail = useCallback(
    () =>
      api<Detail>(`v1/companies/${props.companyId}/`)
        .then(setDetail)
        .catch((err: Error) => setError(err.message)),
    [props.companyId],
  );
  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  // The search box over the heading asks the server, a moment after typing stops.
  useEffect(() => {
    const timer = window.setTimeout(() => {
      setName(typed.trim());
      setPages({});
    }, 250);
    return () => window.clearTimeout(timer);
  }, [typed]);
  const onSearch = useCallback((values: string[]) => setTyped(values[0] ?? ""), []);

  const reload = useCallback(() => {
    const params = new URLSearchParams({ paged: "1" });
    if (name) params.set("name", name);
    if (groupFilter) params.set("group", groupFilter);
    if (inactive) params.set("inactive", "1");
    const chosen = Object.entries(pages).filter(([, n]) => n > 1);
    if (chosen.length) params.set("pages", chosen.map(([g, n]) => `${g}:${n}`).join(","));
    return api<LedgerPages>(`v1/companies/${props.companyId}/ledgers/?${params}`)
      .then((d) => {
        setData(d);
        setError("");
      })
      .catch((err: Error) => setError(err.message));
  }, [props.companyId, name, groupFilter, inactive, pages]);
  useEffect(() => {
    reload();
  }, [reload]);
  useOnReturn(reload);
  const ledgers = useMemo(() => Object.values(data?.groups ?? {}).flatMap((g) => g.results), [data]);

  // The list leaves out each ledger's "in use" lock (a dozen queries a ledger, far too slow
  // for thousands of customers); the selected one is read on its own, with it. That also shows
  // a ledger that is not on the page in view (just saved, or opened by a link).
  const [full, setFull] = useState<Ledger | null>(null);
  const show = useCallback((id: number) => {
    setSelectedId(id);
    api<Ledger>(`v1/ledgers/${id}/`).then(setFull, () => undefined);
  }, []);
  // A ledger saved in the tab that Add, Edit or Duplicate opened: refresh and select it.
  useCreated("ledger_saved", (c) => {
    reload();
    show(c.id);
  });
  const io = useExchange({
    master: "ledgers",
    noun: "ledgers",
    session: props.session,
    company: props.companyId,
    onImported: reload,
    filter: {
      search: exportSearch({ name }, { group: groupFilter, inactive }),
      count: data?.count ?? 0,
      active: !!(name || groupFilter),
    },
  });
  const [openId, opened] = useOpenParam();
  useEffect(() => {
    if (!openId) return;
    show(openId);
    opened();
  }, [openId, opened, show]);

  // The list follows the group tree: each group with ledgers (directly or below it)
  // gets a heading row, a page of its own ledgers comes next (page buttons under them when
  // there are more than 25), then its sub-groups. With one group chosen, that group and
  // the ones under it show even when empty, so a ledger can be added.
  const [folded, setFolded] = useState<Set<number>>(new Set());
  const [level, setLevel] = useState<number | null>(Infinity);
  const tree = useMemo(() => {
    const groups = detail?.ledger_groups ?? [];
    const page = data?.groups ?? {};
    const count = new Map<number, number>();
    const net = new Map<number, number>();
    const fill = (g: Group): [number, number] => {
      let c = page[g.id]?.count ?? 0;
      let n = Number(page[g.id]?.net ?? 0);
      for (const k of groups.filter((x) => x.parent === g.id)) {
        const [kc, kn] = fill(k);
        c += kc;
        n += kn;
      }
      count.set(g.id, c);
      net.set(g.id, n);
      return [c, n];
    };
    groups.filter((g) => g.parent === null).forEach(fill);
    const byId = new Map(groups.map((g) => [g.id, g]));
    const inFilter = (g: Group): boolean => {
      if (!groupFilter) return false;
      for (let x: Group | undefined = g; x; x = x.parent === null ? undefined : byId.get(x.parent)) {
        if (String(x.id) === groupFilter) return true;
      }
      return false;
    };
    type Row =
      | { kind: "group"; group: Group; depth: number }
      | { kind: "ledger"; ledger: Ledger; depth: number }
      | { kind: "pager"; group: Group; page: GroupPage; depth: number };
    const rows: Row[] = [];
    let hideBelow: number | null = null;
    for (const { group, depth } of ordered) {
      if (hideBelow !== null && depth > hideBelow) continue;
      hideBelow = null;
      if (!count.get(group.id) && !(inFilter(group) && group.is_active)) continue;
      rows.push({ kind: "group", group, depth });
      if (folded.has(group.id)) {
        hideBelow = depth;
        continue;
      }
      const own = page[group.id];
      for (const l of own?.results ?? []) rows.push({ kind: "ledger", ledger: l, depth: depth + 1 });
      if (own && own.pages > 1) rows.push({ kind: "pager", group, page: own, depth: depth + 1 });
    }
    return { rows, count, net };
  }, [data, detail, ordered, folded, groupFilter]);
  const visible = tree.rows.flatMap((r) => (r.kind === "ledger" ? [r.ledger] : []));
  const deepest = Math.max(0, ...ordered.map((o) => o.depth));
  const showLevels = (n: number) => {
    setLevel(n);
    setFolded(new Set(ordered.filter((o) => o.depth >= n - 1).map((o) => o.group.id)));
  };
  const toggle = (id: number) =>
    setFolded((f) => {
      setLevel(null);
      const next = new Set(f);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  // Keep a ledger selected: the first in the list until the person picks one.
  const listed = ledgers.find((l) => l.id === selectedId) ?? (selectedId === null ? visible[0] : undefined) ?? null;
  useEffect(() => {
    if (listed && full?.id !== listed.id) api<Ledger>(`v1/ledgers/${listed.id}/`).then(setFull, () => undefined);
  }, [listed, full]);
  const selected = full && full.id === (listed?.id ?? selectedId) ? full : listed;
  const pick = (l: Ledger) => setSelectedId(l.id);
  const onListKey = (e: KeyboardEvent<HTMLTableSectionElement>) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    e.preventDefault();
    const at = selected ? visible.findIndex((l) => l.id === selected.id) : -1;
    const next = visible[Math.min(visible.length - 1, Math.max(0, at + (e.key === "ArrowDown" ? 1 : -1)))];
    if (next) {
      pick(next);
      document.getElementById(`ledger-${next.id}`)?.focus();
    }
  };
  const dc = (n: number) => (n === 0 ? "" : `${money(Math.abs(n))} ${n > 0 ? "Dr" : "Cr"}`);
  const stop = (fn: () => void) => (e: { stopPropagation: () => void }) => {
    e.stopPropagation();
    fn();
  };
  const total = data?.count ?? 0;
  const filterName = ordered.find((o) => String(o.group.id) === groupFilter)?.group.name;

  if (!detail) return <section className="page">{error ? <p className="error">{error}</p> : <p>Loading…</p>}</section>;
  return (
    <section className="page">
      <PageHeader
        title="Ledgers"
        crumbs={[
          { label: "Companies", href: "#/companies" },
          { label: detail.company.name, href: `#/companies/${props.companyId}` },
        ]}
        sub={
          data === null
            ? "Loading…"
            : `${total.toLocaleString("en-IN")}${inactive ? "" : " active"} ${total === 1 ? "ledger" : "ledgers"}${name ? " match" : ""}`
        }
        actions={
          <>
            {io.buttons}
            {canEdit && <button onClick={() => edit("new")}>Add ledger</button>}
          </>
        }
      />
      <ErrorNote error={error} />
      {io.panel}
      <div className="side-layout">
        <div className="side-main">
          <FoldAll onExpand={() => showLevels(Infinity)} onCollapse={() => showLevels(1)} />
          <div className="list-tools">
            <LevelPicker levels={deepest + 1} value={level} onPick={showLevels} />
            {filterName && (
              <span className="small">
                Only {filterName} and the groups under it ·{" "}
                <button className="link" onClick={() => setGroupFilter("")}>
                  Show all groups
                </button>
              </span>
            )}
          </div>
          <table className="pick by-group">
            <thead>
              <ColumnSearch onSearch={onSearch} />
              <tr>
                <th>Group / Ledger</th>
                <th className="num" data-no-search="">
                  Opening
                </th>
                <th />
              </tr>
            </thead>
            <tbody onKeyDown={onListKey}>
              {data !== null && tree.rows.length === 0 && (
                <tr>
                  <td colSpan={3} className="small">
                    No ledgers match.
                  </td>
                </tr>
              )}
              {tree.rows.map((r) =>
                r.kind === "pager" ? (
                  <tr key={`p${r.group.id}`} className="pager-row no-print">
                    <td colSpan={3}>
                      <div style={{ paddingLeft: r.depth * 18 + 26 }}>
                        <Pager
                          data={r.page}
                          noun={`ledgers in ${r.group.name}`}
                          onPage={(n) => setPages((p) => ({ ...p, [r.group.id]: n }))}
                        />
                      </div>
                    </td>
                  </tr>
                ) : r.kind === "group" ? (
                  <tr
                    key={`g${r.group.id}`}
                    className={`group-row depth-${Math.min(r.depth, 2)}`}
                    onClick={() => toggle(r.group.id)}
                  >
                    <td>
                      <span className="group-name" style={{ paddingLeft: r.depth * 18 }}>
                        <button
                          className="fold"
                          aria-expanded={!folded.has(r.group.id)}
                          aria-label={`${folded.has(r.group.id) ? "Show" : "Hide"} ledgers under ${r.group.name}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            toggle(r.group.id);
                          }}
                        >
                          <Chevron open={!folded.has(r.group.id)} />
                        </button>
                        {r.group.name}
                        <span className="small">({(tree.count.get(r.group.id) ?? 0).toLocaleString("en-IN")})</span>
                      </span>
                    </td>
                    <td className="num">{dc(tree.net.get(r.group.id) ?? 0)}</td>
                    <td className="row-actions">
                      {canEdit && r.group.is_active && (
                        <button className="link" onClick={stop(() => edit(`new-in-${r.group.id}`))}>
                          + Ledger
                        </button>
                      )}
                    </td>
                  </tr>
                ) : (
                  <tr
                    key={r.ledger.id}
                    id={`ledger-${r.ledger.id}`}
                    tabIndex={0}
                    aria-selected={selected?.id === r.ledger.id}
                    className={["ledger-row", r.ledger.is_active ? "" : "inactive", selected?.id === r.ledger.id ? "selected" : ""].join(" ")}
                    onClick={() => pick(r.ledger)}
                    onDoubleClick={() => edit(r.ledger.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") pick(r.ledger);
                    }}
                  >
                    <td>
                      <span style={{ paddingLeft: r.depth * 18 + 26, display: "inline-block" }}>
                        {r.ledger.name}
                        {!r.ledger.is_active && <span className="pill">Disabled</span>}
                      </span>
                    </td>
                    <td className="num">
                      {Number(r.ledger.opening_amount) === 0 ? <span className="small">—</span> : dc(Number(r.ledger.opening_amount) * (r.ledger.opening_side === "dr" ? 1 : -1))}
                    </td>
                    <td className="row-actions">
                      <button className="link" onClick={stop(() => edit(r.ledger.id))}>
                        {canEdit ? "Edit" : "View"}
                      </button>
                      {canEdit && (
                        <button className="link quiet" onClick={stop(() => edit(`copy-${r.ledger.id}`))}>
                          Duplicate
                        </button>
                      )}
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
          <div className="pager no-print">
            <span className="pager-left">
              <ShowInactive
                noun="Ledgers"
                on={inactive}
                onChange={(on) => {
                  setInactive(on);
                  setPages({});
                }}
              />
            </span>
          </div>
          {visible.length > 1 && <p className="small">Tip: click a ledger, then use ↑ and ↓ to move through the list.</p>}
        </div>
        <div className="side-col">
          {selected ? (
            <LedgerPanels ledger={selected} companyId={props.companyId} />
          ) : (
            <SidePanel title="Ledger Details">
              <p className="small">Click a ledger to see its details here.</p>
            </SidePanel>
          )}
        </div>
      </div>
    </section>
  );
}

/** Party lists that have no label of their own, for "Go to field" in the save error popup. */
const PARTY_FIELDS: Record<string, FieldPlace> = {
  addresses: { label: "Addresses", section: "addresses" },
  contacts: { label: "Contacts", section: "contacts" },
  bank_accounts: { label: "Bank Details", section: "banks" },
  credit_term: { label: "Credit Terms", section: "details" },
  salesman: { label: "Salesman", section: "details" },
};

/** The form of one ledger, alone in its own tab: Save and Cancel close the tab. */
function LedgerFormTab(props: { companyId: number; form: string; session: SignedIn }) {
  const copy = props.form.startsWith("copy-");
  const inGroup = props.form.startsWith("new-in-");
  // `new-customer` / `new-supplier`: "Create …" in a customer or supplier picker that is not tied
  // to one company's ledgers (an item's customer, say): the Add form under Sundry Debtors or Creditors.
  const sideCode = ({ "new-customer": "sundry_debtors", "new-supplier": "sundry_creditors" } as Record<string, string | undefined>)[props.form];
  const key = Number(props.form.replace(/^(copy-|new-in-)/, ""));
  const [detail, setDetail] = useState<Detail | null>(null);
  // The ledger to edit or copy, read on its own (with its "in use" lock), not the whole list.
  const [found, setFound] = useState<Ledger | null | undefined>(undefined);
  const loadDetail = useCallback(() => api<Detail>(`v1/companies/${props.companyId}/`).then(setDetail), [props.companyId]);
  useEffect(() => {
    loadDetail();
  }, [loadDetail]);
  useOnReturn(loadDetail); // a ledger group added in another tab joins the Group list
  const canEdit = props.session.permissions.includes("masters.edit");
  // `&new=<name>`: opened by "Create …" in a picker (a purchase order's supplier, say).
  const startName = useNewName();
  const adding = props.form === "new" || inGroup || !!sideCode;
  const editing = !adding && !copy;
  useEffect(() => {
    if (adding) return setFound(null);
    api<Ledger>(`v1/ledgers/${key}/`).then(setFound, () => setFound(null));
  }, [adding, key]);
  const target = adding ? null : (found ?? null);
  const ordered = useMemo(() => treeOrder(detail?.ledger_groups ?? []), [detail]);
  const toList = () => {
    window.location.hash = ledgersHash(props.companyId);
  };
  const title = editing ? (canEdit ? "Edit ledger" : "View ledger") : copy ? "Duplicate ledger" : "Add ledger";
  if (!detail || found === undefined)
    return (
      <section className="page">
        <PageHeader title={title} />
      </section>
    );
  if (!adding && target === null)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">That ledger was not found.</p>
      </section>
    );
  if (!canEdit && !editing)
    return (
      <section className="page">
        <PageHeader title={title} />
        <p className="error">You may only view ledgers.</p>
      </section>
    );
  return (
    <LedgerForm
      title={title}
      companyId={props.companyId}
      ledger={editing ? target : null}
      copyOf={copy ? target : null}
      groups={ordered}
      createGroup={creatable("ledger_group", `companies/${props.companyId}/groups`, loadDetail)}
      defaultGroup={inGroup ? String(key) : sideCode ? String(detail.ledger_groups.find((g) => g.code === sideCode)?.id ?? "") : ""}
      startName={adding ? (startName ?? undefined) : undefined}
      booksStart={detail.company.books_start}
      multiCurrency={detail.company.multi_currency}
      companyState={detail.company.state_code}
      readOnly={!canEdit}
      owner={props.session.user.is_owner}
      onDone={(saved) => {
        if (saved) announceSaved("ledger_saved", saved);
        if (saved && adding && startName) {
          // Pickers of customers or suppliers shared by all companies hold the party, not the ledger.
          if (saved.party) announceSaved("party", { id: saved.party, name: saved.name });
          announceCreated("ledger", saved);
        }
        closeOrStay(saved, toList);
      }}
      onCancel={() => closeThisTab(toList)}
    />
  );
}


/** The selected ledger's panels at the right of the list: details, party details, opening bills, activity. */
function LedgerPanels(props: { ledger: Ledger; companyId: number }) {
  const { ledger: l } = props;
  const states = useStates();
  const hold = useHold(props.companyId, l.party ? l.id : null);
  const opening = Number(l.opening_amount);
  const openingText = opening === 0 ? "Nil" : `${money(l.opening_amount)} ${l.opening_side === "dr" ? "Dr" : "Cr"}`;
  return (
    <>
      <HoldBanner companyId={props.companyId} {...hold} />
      <SidePanel title="Ledger Details">
        <SideRows
          rows={[
            ["Name", l.name],
            ["Type", l.system === "fixed" ? "Fixed System Ledger" : l.system === "system" ? "System Ledger" : ""],
            ["Group", l.group_name],
            ["Nature", NATURE[l.nature] ?? ""],
            ["Opening Balance", openingText],
            [
              "In Foreign Currency",
              l.currency && opening !== 0
                ? `${l.currency} ${money(l.opening_fc_amount)}${l.opening_rate ? ` at ${Number(l.opening_rate)}` : ""}`
                : "",
            ],
            ["Currency", l.currency || "INR"],
            ["Bill-Wise", l.bill_wise ? "Yes" : "No"],
            ["Bank", l.bank_name],
            ["Account Number", l.account_number],
            ["IFSC", l.ifsc],
            ["SWIFT Code", l.swift_code],
            ["AD Code", l.ad_code ?? ""],
            [
              "Correspondent Bank",
              [l.correspondent_bank, l.correspondent_swift && `SWIFT ${l.correspondent_swift}`, l.correspondent_account && `A/c ${l.correspondent_account}`]
                .filter(Boolean)
                .join(" · "),
            ],
            ["Branch", l.bank_branch],
            ["In Use", l.lock?.in_use.join(", ") ?? ""],
            ["Disabled", l.is_active ? "No" : "Yes"],
            ...(l.nature === "expense" ? ([["TDS Section", l.tds_section || "None"]] as [string, string][]) : []),
            ["Notes", l.notes],
          ]}
        />
      </SidePanel>
      {l.party && <PartySummary party={l.party} states={states} supplier={l.nature === "liability"} />}
      {l.party?.id && <Connections companyId={props.companyId} kind="party" id={l.party.id} />}
      {l.bill_wise && l.opening_bills.length > 0 && (
        <SidePanel title="Opening Bills">
          <table>
            <thead>
              <tr>
                <th>Bill</th>
                <th>Date</th>
                <th>Due</th>
                <th className="num">Amount</th>
              </tr>
            </thead>
            <tbody>
              {l.opening_bills.map((b, i) => (
                <tr key={i}>
                  <td>{b.ref}</td>
                  <td>{longDate(b.bill_date)}</td>
                  <td>{b.due_date ? longDate(b.due_date) : "—"}</td>
                  <td className="num">
                    {money(b.amount)} {b.side === "dr" ? "Dr" : "Cr"}
                    {b.fc_amount && Number(b.fc_amount) !== 0 && (
                      <>
                        <br />
                        <span className="small">
                          {l.currency} {money(b.fc_amount)}
                        </span>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </SidePanel>
      )}
      <SidePanel title="Activity">
        <ChangeLog company={props.companyId} type="ledger" id={l.id} stamp={JSON.stringify(l)} />
      </SidePanel>
    </>
  );
}

/** One folding section of the ledger and party form; opening it brings its title strip to the top. */
function LedgerFold(props: { code: string; open: boolean; order: number; title: string; summary: string; onToggle: () => void; children: ReactNode }) {
  const top = useFoldTop<HTMLDivElement>(props.open);
  return (
    <div ref={top} className={"fold" + (props.open ? " open" : "")} style={{ order: props.order }}>
      <button type="button" className="fold-head" aria-expanded={props.open} onClick={props.onToggle}>
        <span className="fold-title">{props.title}</span>
        {!props.open && <span className="fold-summary">{props.summary}</span>}
      </button>
      <div className="fold-body" data-fold={props.code} hidden={!props.open}>
        {props.children}
      </div>
    </div>
  );
}

function LedgerForm(props: {
  companyId: number;
  ledger: Ledger | null;
  /** Duplicate: start as a copy of this ledger, saved as a new one. */
  copyOf?: Ledger | null;
  title: string;
  readOnly?: boolean;
  groups: { group: Group; depth: number }[];
  createGroup?: Creatable;
  defaultGroup: string;
  booksStart: string;
  multiCurrency: boolean;
  companyState: string;
  /** Supplier › Quality (extra checks) is the Owner's. */
  owner?: boolean;
  onDone: (saved?: { id: number; name: string; party?: number | null }) => void;
  onCancel: () => void;
  startName?: string;
}) {
  const l = props.ledger;
  // A duplicate copies the setup, not the name, account number, party numbers or balances.
  const c = props.copyOf;
  const from = l ?? c;
  const [name, setName] = useState(l?.name ?? (c ? `${c.name} (copy)` : (props.startName ?? "")));
  const [group, setGroup] = useState(from ? String(from.group) : props.defaultGroup);
  const [notes, setNotes] = useState(from?.notes ?? "");
  const [tdsSection, setTdsSection] = useState(from?.tds_section ?? "");
  const [disabled, setDisabled] = useState(l ? !l.is_active : false);
  const locked = (field: string) => isLocked(l?.lock, field);
  const [tab, setTab] = useState<PartyTab>("general");
  const sections = useSectionsOpen<PartyTab>(tab, setTab, "none" as PartyTab);
  useEffect(() => {
    // A required field left empty on a hidden tab: open that tab and point at it.
    const el = document.getElementById("ledger-form");
    if (!el) return;
    const onInvalid = (e: Event) => {
      const target = e.target as HTMLInputElement;
      const panel = target.closest<HTMLElement>("[data-fold]");
      if (panel?.hidden) {
        setTab(panel.dataset.fold as PartyTab);
        requestAnimationFrame(() => target.reportValidity());
      }
    };
    el.addEventListener("invalid", onInvalid, true);
    return () => el.removeEventListener("invalid", onInvalid, true);
  }, []);
  const [bankName, setBankName] = useState(from?.bank_name ?? "");
  const [accountNumber, setAccountNumber] = useState(l?.account_number ?? "");
  const [ifsc, setIfsc] = useState(from?.ifsc ?? "");
  const [bankBranch, setBankBranch] = useState(from?.bank_branch ?? "");
  const [swiftCode, setSwiftCode] = useState(from?.swift_code ?? "");
  const [adCode, setAdCode] = useState(from?.ad_code ?? "");
  const [corrBank, setCorrBank] = useState(from?.correspondent_bank ?? "");
  const [corrSwift, setCorrSwift] = useState(from?.correspondent_swift ?? "");
  const [corrAccount, setCorrAccount] = useState(from?.correspondent_account ?? "");
  const [openingAmount, setOpeningAmount] = useState(l && Number(l.opening_amount) ? l.opening_amount : "");
  const [openingSide, setOpeningSide] = useState<Side>(l?.opening_side ?? "dr");
  const groupOf = (id: string) => props.groups.find((g) => String(g.group.id) === id)?.group;
  const [billWise, setBillWise] = useState(
    l ? l.bill_wise : (groupOf(from ? String(from.group) : props.defaultGroup)?.bill_wise_default ?? false),
  );
  const [bills, setBills] = useState<Bill[]>(l?.opening_bills ?? []);
  const [currency, setCurrency] = useState(from?.currency ?? "");
  const [currencies, setCurrencies] = useState<Currency[]>([]);
  const [fcAmount, setFcAmount] = useState(l && Number(l.opening_fc_amount) ? l.opening_fc_amount : "");
  const [rate, setRate] = useState(l?.opening_rate ?? "");
  const [party, setParty] = useState<Party>(
    l?.party ??
      (c?.party
        ? {
            ...c.party,
            id: undefined,
            name: undefined,
            companies: undefined,
            customer_number: "",
            vendor_number: "",
            // Quality settings are the Owner's: anyone else's duplicate starts without them.
            ...(props.owner ? {} : { qc_extra_checks: null, qc_extra_until: null }),
          }
        : blankParty(props.companyState)),
  );
  // A customer or supplier another company already has (decision 0020).
  const [partyId, setPartyId] = useState<number | null>(null);
  const [alsoIn, setAlsoIn] = useState<number[]>([]);
  const [existing, setExisting] = useState<Party[]>([]);
  useEffect(() => {
    if (props.multiCurrency) api<Currency[]>("v1/currencies/").then(setCurrencies);
  }, [props.multiCurrency]);
  const foreign = currency !== "" && currency !== "INR";
  const inr = (fc: string | null | undefined, r: string | null | undefined) =>
    Math.round((Number(fc) || 0) * (Number(r) || 0) * 100) / 100;
  const [error, setError] = useState<unknown>("");
  const chosen = groupOf(group);
  // In use, a ledger moves only within its standard group (Sidharth, 2026-11-30).
  const within = l?.lock?.group_within ? groupOf(String(l.lock.group_within)) : undefined;
  const moveTo = useMemo(() => {
    if (!within) return props.groups;
    const keep = new Set([within.id]);
    // Tree order lists parents before children, so one pass finds every group under it.
    for (const { group: g } of props.groups) if (g.parent !== null && keep.has(g.parent)) keep.add(g.id);
    return props.groups.filter(({ group: g }) => keep.has(g.id));
  }, [props.groups, within]);
  // Only customers have the "Labels" tab: leave it if the group is changed to suppliers.
  useEffect(() => {
    if (chosen?.nature === "liability" && tab === "labels") setTab("general");
  }, [chosen?.nature, tab]);
  const isBank = chosen?.is_bank ?? false;
  // Ledgers under Sundry Debtors or Creditors are customers and suppliers.
  const isParty = chosen?.bill_wise_default ?? false;
  // A firm can have one customer ledger and one supplier ledger in a company.
  const side = !isParty ? "" : chosen?.nature === "liability" ? "supplier" : "customer";
  useEffect(() => {
    if (!l && side) api<Party[]>(`v1/parties/?not_in=${props.companyId}&side=${side}`).then(setExisting);
  }, [l, props.companyId, side]);
  const pickExisting = (picked: Party | undefined) => {
    setPartyId(picked?.id ?? null);
    if (picked) {
      // Its ledger on the other side here already has the plain name.
      const here = picked.companies?.some((c) => c.id === props.companyId);
      setName(here ? `${picked.name} (${side === "supplier" ? "Supplier" : "Customer"})` : (picked.name ?? ""));
      setParty({ ...picked, credit_limit: "", min_order_value: "", invoice_discount_pct: "", salesman: null, preferred_transporter: null });
    } else setParty(blankParty(props.companyState));
  };
  // `&party=<id>` ("Fix ›" on an item's "Supplier Has No Ledger Here"): that supplier comes picked.
  const askedParty = Number(hashParam("party")) || null;
  useEffect(() => {
    if (!askedParty || l) return;
    const picked = existing.find((x) => x.id === askedParty);
    if (picked) pickExisting(picked);
  }, [existing, askedParty]);
  const usualSide: Side = chosen?.nature === "asset" || chosen?.nature === "expense" ? "dr" : "cr";

  const pickGroup = (id: string) => {
    setGroup(id);
    // A new ledger under Sundry Debtors or Creditors is bill-wise by default.
    if (!l) {
      const g = groupOf(id);
      setBillWise(g?.bill_wise_default ?? false);
      setOpeningSide(g?.nature === "asset" || g?.nature === "expense" ? "dr" : "cr");
    }
  };
  // For a bill-wise ledger the opening balance is the total of its bills.
  const billInr = (b: Bill) => (foreign ? inr(b.fc_amount, b.rate) : Number(b.amount) || 0);
  const billsTotal = bills.reduce((t, b) => t + billInr(b) * (b.side === "dr" ? 1 : -1), 0);
  const billsFcTotal = bills.reduce((t, b) => t + (Number(b.fc_amount) || 0) * (b.side === "dr" ? 1 : -1), 0);
  const setBill = (i: number, change: Partial<Bill>) => setBills(bills.map((b, j) => (j === i ? { ...b, ...change } : b)));

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    // A customer needs its credit terms and salesman (Sidharth 2026-12-23).
    if (isParty && chosen?.nature !== "liability") {
      const missing: Record<string, string[]> = {};
      if (!party.credit_term) missing.credit_term = ["Pick the customer's credit terms."];
      if (!party.salesman) missing.salesman = ["Pick the customer's salesman."];
      if (Object.keys(missing).length) {
        setError(new ApiError("Fill in the missing fields.", 400, undefined, undefined, { party: missing }, l ? "PATCH" : "POST"));
        return;
      }
    }
    const body = {
      name,
      group: Number(group),
      ...(l ? { is_active: !disabled } : {}),
      notes,
      tds_section: chosen?.nature === "expense" ? tdsSection : "",
      bank_name: bankName,
      account_number: accountNumber,
      ifsc,
      bank_branch: bankBranch,
      swift_code: swiftCode,
      ad_code: adCode,
      correspondent_bank: corrBank,
      correspondent_swift: corrSwift,
      correspondent_account: corrAccount,
      bill_wise: billWise,
      currency: foreign ? currency : null,
      ...(isParty
        ? {
            party: { ...party, item_prices: undefined, credit_limit: party.credit_limit || "0", min_order_value: party.min_order_value || "0", invoice_discount_pct: party.invoice_discount_pct || "0" },
            also_in: alsoIn,
            ...(partyId ? { party_id: partyId } : {}),
          }
        : {}),
      ...(billWise
        ? {
            opening_amount: Math.abs(billsTotal).toFixed(2),
            opening_side: billsTotal < 0 ? "cr" : "dr",
            opening_bills: bills.map((b) =>
              foreign
                ? { ...b, due_date: b.due_date || null, amount: undefined }
                : { ...b, due_date: b.due_date || null, fc_amount: null, rate: null },
            ),
          }
        : foreign
          ? { opening_fc_amount: fcAmount || "0", opening_rate: rate || null, opening_side: openingSide }
          : { opening_amount: openingAmount || "0", opening_side: openingSide }),
    };
    try {
      const saved = l
        ? await api<Ledger>(`v1/ledgers/${l.id}/`, body, "PATCH")
        : await api<Ledger>(`v1/companies/${props.companyId}/ledgers/`, body);
      // A customer's own item prices are one set of data kept apart from the party.
      const partyIdNow = saved?.party?.id ?? party.id;
      if (isParty && party.item_prices !== undefined && partyIdNow) {
        const side = chosen?.nature === "liability" ? "buying" : "selling";
        await api(`v1/parties/${partyIdNow}/item-prices/?side=${side}`, priceBody(party.item_prices), "PUT");
      }
      props.onDone(saved ? { id: saved.id, name: saved.name, party: saved.party?.id ?? null } : undefined);
    } catch (err) {
      setError(err);
    }
  };
  const openingFields = (
    <>
        {billWise ? (
          <>
            <table className="grid">
              <thead>
                <tr>
                  <th>Bill reference</th>
                  <th>Bill date</th>
                  <th>Due date</th>
                  {foreign && <th className="num">Amount ({currency})</th>}
                  {foreign && <th className="num">Rate</th>}
                  <th className="num">Amount (₹)</th>
                  <th>Dr/Cr</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {bills.map((b, i) => (
                  <tr key={i}>
                    <td>
                      <input required value={b.ref} onChange={(e) => setBill(i, { ref: e.target.value })} />
                    </td>
                    <td>
                      <input required type="date" value={b.bill_date} onChange={(e) => setBill(i, { bill_date: e.target.value })} />
                    </td>
                    <td>
                      <input type="date" value={b.due_date ?? ""} onChange={(e) => setBill(i, { due_date: e.target.value })} />
                    </td>
                    {foreign && (
                      <td>
                        <input
                          required
                          className="num"
                          inputMode="decimal"
                          value={b.fc_amount ?? ""}
                          onChange={(e) => setBill(i, { fc_amount: e.target.value })}
                        />
                      </td>
                    )}
                    {foreign && (
                      <td>
                        <input
                          required
                          className="num"
                          inputMode="decimal"
                          value={b.rate ?? ""}
                          onChange={(e) => setBill(i, { rate: e.target.value })}
                        />
                      </td>
                    )}
                    <td>
                      {foreign ? (
                        <div className="num">{money(billInr(b))}</div>
                      ) : (
                        <input
                          required
                          className="num"
                          inputMode="decimal"
                          value={b.amount}
                          onChange={(e) => setBill(i, { amount: e.target.value })}
                        />
                      )}
                    </td>
                    <td>
                      <Combobox
                        value={b.side}
                        onChange={(v) => setBill(i, { side: v as Side })}
                        options={SIDES}
                      />
                    </td>
                    <td>
                      <button type="button" className="link danger" onClick={() => setBills(bills.filter((_, j) => j !== i))}>
                        Remove
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr>
                  <td colSpan={3}>
                    <button
                      type="button"
                      className="link"
                      onClick={() =>
                        setBills([...bills, { ref: "", bill_date: "", due_date: null, amount: "", side: usualSide, fc_amount: "", rate: "" }])
                      }
                    >
                      Add bill
                    </button>
                  </td>
                  {foreign && (
                    <td className="num">
                      <strong>{money(Math.abs(billsFcTotal))}</strong>
                    </td>
                  )}
                  {foreign && <td />}
                  <td className="num">
                    <strong>{money(Math.abs(billsTotal))}</strong>
                  </td>
                  <td>
                    <strong>{billsTotal < 0 ? "Cr" : "Dr"}</strong>
                  </td>
                  <td />
                </tr>
              </tfoot>
            </table>
            <p className="small">
              The opening balance is the total of the bills. Bills must be dated before {longDate(props.booksStart)}.
            </p>
          </>
        ) : (
          <Fields inset>
            <Field name="As At" hint="The day the books begin: the balance brought forward from before.">
              <span className="lf-read">{longDate(props.booksStart)}</span>
            </Field>
            {foreign ? (
              <>
                <Field name={`Amount (${currency})`} short>
                  <input className="num" inputMode="decimal" placeholder="0.00" value={fcAmount} onChange={(e) => setFcAmount(e.target.value)} />
                </Field>
                <Field name={`Rate (₹ per ${currency})`} short>
                  <input className="num" inputMode="decimal" value={rate} onChange={(e) => setRate(e.target.value)} />
                </Field>
                <Field name="Amount (₹)" short>
                  <input className="num" readOnly value={money(inr(fcAmount, rate))} />
                </Field>
              </>
            ) : (
              <Field name="Amount" short>
                <input
                  className="num"
                  inputMode="decimal"
                  placeholder="0.00"
                  value={openingAmount}
                  onChange={(e) => setOpeningAmount(e.target.value)}
                />
              </Field>
            )}
            <Field name="Dr/Cr" short>
              <Combobox value={openingSide} onChange={(v) => setOpeningSide(v as Side)} options={SIDES} />
            </Field>
          </Fields>
        )}
    </>
  );
  const dis = props.readOnly;
  // Folding sections, one open at a time, in the order shown (Sidharth, 2026-11-14).
  const ORDER: Record<string, number> = { general: 1, bank: 2, extra: 3, details: 4, addresses: 5, contacts: 6, banks: 7, documents: 8, products: 9, prices: 10, labels: 11 };
  const TITLE: Record<string, string> = {
    general: "Ledger",
    bank: "Bank Details",
    extra: "Opening Balance",
    details: "GST And Credit",
    addresses: "Addresses",
    contacts: "Contacts",
    banks: "Bank Details",
    documents: "Documents",
    products: "Products",
    prices: "Item Prices",
    labels: "Labels",
  };
  const openingText = billWise
    ? Math.abs(billsTotal) === 0
      ? "Nil"
      : `${money(Math.abs(billsTotal))} ${billsTotal < 0 ? "Cr" : "Dr"}`
    : foreign
      ? `${currency} ${money(fcAmount || 0)}`
      : Number(openingAmount) === 0
        ? "Nil"
        : `${money(openingAmount)} ${openingSide === "dr" ? "Dr" : "Cr"}`;
  const SUMMARY: Record<string, string> = {
    general: [name, chosen?.name].filter(Boolean).join(" · "),
    bank: bankName,
    extra: openingText,
    details: party.gstin || "",
    addresses: `${party.addresses.length} ${party.addresses.length === 1 ? "address" : "addresses"}`,
    contacts:
      `${party.contacts.length} ${party.contacts.length === 1 ? "contact" : "contacts"}` +
      (party.contacts.some((c) => c.email) ? "" : " · no email"),
    banks: (party.bank_accounts ?? []).length
      ? `${(party.bank_accounts ?? []).length} ${(party.bank_accounts ?? []).length === 1 ? "account" : "accounts"}`
      : "Missing",
    documents: `${party.document_count ?? 0} documents`,
    products: (party.products ?? []).length ? `${(party.products ?? []).length} items` : "Any item",
    prices: (party.item_prices ?? []).length ? `${(party.item_prices ?? []).length} prices` : "",
    labels: "",
  };
  const fold = (code: string, body: ReactNode) => (
    <LedgerFold
      key={code}
      code={code}
      open={sections.isOpen(code as PartyTab)}
      order={ORDER[code]}
      title={TITLE[code]}
      summary={SUMMARY[code]}
      onToggle={() => sections.toggle(code as PartyTab)}
    >
      {body}
    </LedgerFold>
  );
  const openingBody = (
    <>
      {billWise && <p className="small">As at {longDate(props.booksStart)}, the day the books begin.</p>}
      {openingFields}
    </>
  );
  return (
    <FormPage
      title={props.title}
      sub={l ? l.name : undefined}
      formId="ledger-form"
      onSubmit={save}
      fields={PARTY_FIELDS}
      onSection={(code) => setTab(code as PartyTab)}
      onCancel={props.onCancel}
      error={error}
      readOnly={dis}
      disabled={l && !l.system ? { value: disabled, set: setDisabled } : undefined}
      switches={
        <label className="check">
          <Locked on={locked("bill_wise")}>
            <input type="checkbox" disabled={dis} checked={billWise} onChange={(e) => setBillWise(e.target.checked)} />
            Bill-Wise
          </Locked>
        </label>
      }
      activity={l ? <ChangeLog company={props.companyId} type="ledger" id={l.id} stamp={JSON.stringify(l)} /> : undefined}
      share={l ? { type: "ledger", id: l.id } : undefined}
    >
      <InUseNote lock={l?.lock} />
      {l?.system === "fixed" && (
        <div className="use-note">
          <b>Fixed system ledger.</b> MyERP posts to it itself, so its name stays and it cannot be disabled. Its group can be changed at any time; past entries move with it.
        </div>
      )}
      <FoldAll onExpand={() => sections.expand(Object.keys(ORDER) as PartyTab[])} onCollapse={sections.collapse} />
      {fold(
        "general",
        <Fields inset>
          {/* Name first, then the group; a party's number and GSTIN on the right (Sidharth, 2026-12-22,
              mockups/form-layout/5). */}
          <Field name="Name" required span={2}>
            {isParty && party.gst_type === "overseas" ? (
              <span className="inline lei-anchor">
                <Locked on={locked("name")}>
                  <input required autoFocus value={name} onChange={(e) => setName(e.target.value)} />
                </Locked>
                <LeiSearch
                  name={name}
                  party={party}
                  onChange={setParty}
                  onName={(found) => !locked("name") && setName(found)}
                />
              </span>
            ) : (
              <Locked on={locked("name")}>
                <input required autoFocus value={name} onChange={(e) => setName(e.target.value)} />
              </Locked>
            )}
          </Field>
          {isParty && <PartyNumber party={party} supplier={chosen?.nature === "liability"} />}
          <Field
            name="Under Group"
            required
            hint={within && `In use: can move only to ${within.name} or a group under it.`}
          >
            <GroupSelect groups={moveTo} value={group} onChange={pickGroup} create={props.createGroup} />
          </Field>
          {isParty && !l && existing.length > 0 ? (
            <Field name="Existing Party" hint="Pick a customer or supplier that another group company already has, to share it.">
              <Combobox
                value={partyId === null ? "" : String(partyId)}
                empty="None: a new customer or supplier"
                placeholder="Type a name, number or GSTIN…"
                options={existing.map((x) => ({
                  value: String(x.id),
                  label: `${[x.customer_number, x.vendor_number].filter(Boolean).join(" ")} ${x.name}`.trim(),
                  hint: `${x.gstin ? `· ${x.gstin}` : ""}${x.companies?.length ? ` (in ${x.companies.map((c) => c.name).join(", ")})` : ""}`,
                }))}
                onChange={(v) => pickExisting(existing.find((x) => x.id === Number(v)))}
              />
            </Field>
          ) : null}
          {isParty && (
            <GstinField
              party={party}
              onChange={setParty}
              // The name typed in a 'Create "…"' picker gives way to the GST record's.
              onName={(found) => (name.trim() === "" || name === props.startName) && setName(found)}
            />
          )}
          {props.multiCurrency && (
            <Field name="Currency">
              <Locked on={locked("currency")}>
                <Combobox
                  required
                  value={currency || "INR"}
                  placeholder="Type a currency code or name…"
                  options={currencies.map((c) => ({ value: c.code, label: `${c.code} · ${c.name}${c.code === "INR" ? " (base)" : ""}` }))}
                  onChange={(v) => setCurrency(v === "INR" ? "" : v)}
                />
              </Locked>
            </Field>
          )}
          {chosen?.nature === "expense" && (
            <Field name="TDS Section" hint={'e.g. 194I(b) for "Office Rent"; used on purchase bills without goods receipt'}>
              <TdsSectionPicker value={tdsSection} onChange={setTdsSection} empty="None" />
            </Field>
          )}
          <Field name="Notes" span={3}>
            <input value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
        </Fields>,
      )}
      {isParty && (
        <PartyFields
          tab={tab}
          fold={fold}
          supplier={chosen?.nature === "liability"}
          alsoIn={alsoIn}
          onAlsoIn={setAlsoIn}
          value={party}
          onChange={setParty}
          companyId={props.companyId}
          canEdit={!dis}
          owner={props.owner}
          extraTab={{ label: "Opening Balance", content: openingBody }}
          // The name typed in a 'Create "…"' picker gives way to the register's.
          onName={(found) => !locked("name") && (name.trim() === "" || name === props.startName) && setName(found)}
        />
      )}
      {/* The orders, bills and payments of this customer or supplier (Sidharth 2026-12-23). */}
      {isParty && l?.party?.id && (
        <div style={{ order: 12 }}>
          <Connections companyId={props.companyId} kind="party" id={l.party.id} columns />
        </div>
      )}
      {isBank &&
        fold(
          "bank",
          // Three small boxes side by side, like GST And Credit on a customer (Sidharth 2026-12-24).
          <FieldBoxes>
            <Section title="Account">
              <Fields one>
                <Field name="Bank">
                  <input value={bankName} onChange={(e) => setBankName(e.target.value)} placeholder="e.g. HDFC Bank" />
                </Field>
                <Field name="Branch">
                  <input value={bankBranch} onChange={(e) => setBankBranch(e.target.value)} />
                </Field>
                <Field name="IFSC" short>
                  <input value={ifsc} maxLength={11} onChange={(e) => setIfsc(e.target.value.toUpperCase())} />
                </Field>
                <Field name="Account Number">
                  <input value={accountNumber} onChange={(e) => setAccountNumber(e.target.value)} />
                </Field>
              </Fields>
            </Section>
            <Section title="For Exports">
              <Fields one>
                <Field name="SWIFT Code" short>
                  <input value={swiftCode} maxLength={11} onChange={(e) => setSwiftCode(e.target.value.toUpperCase())} />
                </Field>
                <Field name="AD Code" short hint="The authorised dealer code the bank gives for exports (7 or 14 digits).">
                  <input value={adCode} maxLength={14} inputMode="numeric" onChange={(e) => setAdCode(e.target.value.replace(/\D/g, ""))} />
                </Field>
              </Fields>
            </Section>
            <Section title="Correspondent Bank Abroad">
              <Fields one>
                <Field name="Bank" hint="The bank abroad that receives foreign currency for this account; printed for buyers who pay by wire.">
                  <input value={corrBank} maxLength={100} placeholder="Citibank N.A. New York" onChange={(e) => setCorrBank(e.target.value)} />
                </Field>
                <Field name="SWIFT Code" short>
                  <input value={corrSwift} maxLength={11} onChange={(e) => setCorrSwift(e.target.value.toUpperCase())} />
                </Field>
                <Field name="Our Account There">
                  <input value={corrAccount} maxLength={34} onChange={(e) => setCorrAccount(e.target.value)} />
                </Field>
              </Fields>
            </Section>
          </FieldBoxes>,
        )}
      {!isParty && fold("extra", openingBody)}
    </FormPage>
  );
}
