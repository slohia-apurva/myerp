/** Where "Fix ›" on an item's Setup Check mark goes (Reports › Stock › Item Setup Check and the
 * item's own "Setup Check" box; Sidharth, 2026-12-10): the item form at its section, the item's
 * main group opened at its Accounts (ledgers are kept on the main group), the preferred supplier's
 * ledger in this company (its disabled ledger, or Add ledger with the supplier already picked), or
 * a new BOM for the item. */
export type SetupFix =
  | { kind: "item"; section: string }
  | { kind: "group"; id: number }
  | { kind: "party"; id: number; ledger?: number | null; group?: number | null }
  | { kind: "bom" };

export function setupFixHref(itemId: number, fix: SetupFix, companyId: number, canEdit: boolean): string {
  switch (fix.kind) {
    case "group":
      return `#/item-groups?form=${fix.id}&at=ledgers`;
    case "party":
      if (fix.ledger) return `#/companies/${companyId}/ledgers?form=${fix.ledger}`;
      if (fix.group && canEdit) return `#/companies/${companyId}/ledgers?form=new-in-${fix.group}&party=${fix.id}`;
      return `#/companies/${companyId}/ledgers`;
    case "bom":
      return `#/boms?form=new&item=${itemId}`;
    default:
      return canEdit ? `#/items?form=${itemId}&section=${fix.section}` : `#/items?view=${itemId}`;
  }
}
