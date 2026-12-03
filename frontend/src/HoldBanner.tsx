import { useEffect, useState } from "react";
import { api } from "./api";

/** A customer or supplier On Hold till its details are verified (Sidharth, 2026-12-03,
 * preview mockups/party-verification/3): new orders, receipts, delivery notes and
 * invoices for it may be saved as drafts but not submitted (core/holds.py). */
export type Hold = { party: number; name: string; why: string; note: string };

/** The hold on this ledger's party, read again whenever the ledger changes. */
export function useHold(companyId: number, ledgerId: string | number | null | undefined) {
  const [state, setState] = useState<{ hold: Hold | null; isOwner: boolean }>({ hold: null, isOwner: false });
  useEffect(() => {
    setState({ hold: null, isOwner: false });
    if (!ledgerId) return;
    let live = true;
    api<{ hold: Hold | null; is_owner: boolean }>(`v1/companies/${companyId}/party-hold/${ledgerId}/`).then(
      (r) => live && setState({ hold: r.hold, isOwner: r.is_owner }),
      () => undefined,
    );
    return () => {
      live = false;
    };
  }, [companyId, ledgerId]);
  return state;
}

/** The red line at the top of an entry form or a party's page while its party is On Hold.
 * `entry` names what cannot be submitted ("purchase order"); left out on the party's own page. */
export function HoldBanner(props: { companyId: number; hold: Hold | null; isOwner: boolean; entry?: string }) {
  const { hold } = props;
  if (!hold) return null;
  return (
    <div className="party-hold">
      <p>
        <b>{hold.name} is On Hold</b> until its details are verified{hold.why ? ` (${hold.why})` : ""}.
      </p>
      <p>
        {props.entry ? `This ${props.entry} can be saved as a draft but not submitted.` : "New orders, receipts, delivery notes and invoices for it can be saved as drafts but not submitted."}
        {props.isOwner ? (
          <>
            {" "}
            <a href={`#/companies/${props.companyId}/party-verification?open=${hold.party}`}>Mark Verified…</a>
          </>
        ) : (
          " An Admin lifts the hold in Party Verification."
        )}
      </p>
    </div>
  );
}
