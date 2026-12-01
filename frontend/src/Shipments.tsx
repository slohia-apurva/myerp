import { useCallback, useEffect, useState } from "react";
import { useItemSearch } from "./ItemSearch";
import { api } from "./api";
import { PageHeader } from "./Brand";
import { type Company, type Contact } from "./Companies";
import { useOnReturn } from "./Refresh";

/** Couriers and transporters (spec 06): the shared types and pickers. Shipments and their
 * tracking live on the Sales Invoice since 2026-12-01 (SalesInvoices.tsx). */

export type Carrier = {
  id: number;
  name: string;
  kind: string;
  kind_label: string;
  awb_hint: string;
  integration: string;
  credential_fields: { key: string; label: string; secret: boolean }[];
  is_active: boolean;
};

export type CourierAccount = Contact & {
  id: number;
  carrier_id: number | null;
  carrier_name: string;
  name: string;
  gstin: string;
  state_code: string;
  service: string;
  service_label: string;
  account_code: string;
  notes: string;
  credential_fields?: { key: string; label: string; secret: boolean; saved: boolean; value: string }[];
  is_active: boolean;
};

export const SERVICES: [string, string][] = [
  ["b2c", "B2C (parcel / express)"],
  ["b2b", "B2B (freight)"],
  ["aggregator", "Aggregator"],
];

export function useCarriers() {
  const [carriers, setCarriers] = useState<Carrier[]>([]);
  useEffect(() => {
    api<Carrier[]>("v1/carriers/").then(setCarriers);
  }, []);
  return carriers;
}

export function useCourierAccounts(companyId: number) {
  const [accounts, setAccounts] = useState<CourierAccount[]>([]);
  const refresh = useCallback(
    () =>
      api<CourierAccount[]>(`v1/companies/${companyId}/courier-accounts/`).then(
        setAccounts,
      ),
    [companyId],
  );
  const reload = useCallback(() => {
    refresh();
  }, [refresh]);
  useEffect(reload, [reload]);
  useOnReturn(reload);
  return { accounts, reload, refresh };
}

/** The transporters an entry form's picker offers, asked from the server as the person
 * types (courier-accounts/?search=1, ItemSearch.ts) instead of loading all of them (5,000
 * trial transporters, Sidharth 2026-11-25). `ids` are those the form already has. */
export function useTransporterSearch(companyId: number | null, ids: (string | number | null | undefined)[], again?: number) {
  const { items, onType } = useItemSearch<{ id: number; name: string; is_active: boolean }>(companyId ? `v1/companies/${companyId}/courier-accounts/` : null, ids, again);
  return { transporters: items, onType };
}

type Branch = { id: number; name: string };

function useCompanyDetail(companyId: number) {
  const [detail, setDetail] = useState<{
    company: Company;
    branches: Branch[];
  } | null>(null);
  useEffect(() => {
    api<{ company: Company; branches: Branch[] }>(
      `v1/companies/${companyId}/`,
    ).then(setDetail);
  }, [companyId]);
  return detail;
}

export function useCompany(companyId: number) {
  return useCompanyDetail(companyId)?.company ?? null;
}

export function NoSales({ company }: { company: Company }) {
  return (
    <section className="page">
      <PageHeader title="Transporters" sub={company.name} />
      <p className="card">
        {company.name} does not use the Sales module. An Owner can switch it on
        under "Admin", "Company", "Modules".
      </p>
    </section>
  );
}
