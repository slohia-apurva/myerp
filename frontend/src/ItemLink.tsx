/** An item's name on an entry line that opens the item's own page, read only (#/items?view=ID),
 * asked by Sidharth 2026-12-19. On a saved entry it opens in the same tab ("Close" there comes
 * back); inside a form being filled pass `newTab`, so the form is kept. Ctrl+click opens a new
 * tab. With no item id it is plain bold text. */
export function ItemLink({ id, name, newTab }: { id: number | null | undefined; name: string; newTab?: boolean }) {
  if (!id) return <b>{name}</b>;
  return (
    <a className="item-link" href={`#/items?view=${id}`} title={`Open item ${name}`} target={newTab ? "_blank" : undefined} rel={newTab ? "noopener" : undefined}>
      {name}
    </a>
  );
}
