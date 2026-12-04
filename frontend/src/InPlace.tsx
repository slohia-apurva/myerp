/** Goods Stay in Place (Sidharth, 2026-12-04, previews mockups/inter-company): an entry of the
 * buying group company made and submitted by the selling company's Sales Invoice. */
export type MadeBy = { invoice: number; invoice_number: string; company: number; company_name: string };

/** The note at the top of a purchase order, goods receipt or purchase invoice made that way. */
export function MadeByNote({ made }: { made?: MadeBy | null }) {
  if (!made) return null;
  return (
    <p className="ok-note">
      <b>From Group Company:</b> made and submitted by Sales Invoice{" "}
      <a href={`#/companies/${made.company}/sales-invoices?view=${made.invoice}`}>{made.invoice_number}</a> of {made.company_name} (Goods Stay
      in Place: the goods were already in these bins). It goes back only when that invoice is cancelled.
    </p>
  );
}
