/** A batch number that opens Batch Trace for that batch (Sidharth, 2026-12-01): wherever a
 * batch number shows, a click traces it in the same tab ("Close" there comes back), and
 * Ctrl+click opens a new tab. Inside a form being filled, pass `newTab` so the form is kept.
 * With no batch id (a new batch not yet saved) it is plain text. */
export function BatchLink({ id, number, newTab }: { id: number | null | undefined; number: string; newTab?: boolean }) {
  if (!number) return null;
  if (!id) return <>{number}</>;
  return (
    <a href={`#/batches/${id}/trace`} title={`Trace batch ${number}`} target={newTab ? "_blank" : undefined} rel={newTab ? "noopener" : undefined}>
      {number}
    </a>
  );
}

/** "Batch 2611-A · 2611-B" under an item on an entry line, each number a Batch Trace link. */
export function BatchesLine({ batches, newTab }: { batches?: { id: number; number: string }[]; newTab?: boolean }) {
  if (!batches?.length) return null;
  return (
    <span className="small batch-line">
      Batch{" "}
      {batches.map((b, n) => (
        <span key={b.id}>
          {n > 0 && " · "}
          <BatchLink id={b.id} number={b.number} newTab={newTab} />
        </span>
      ))}
    </span>
  );
}
