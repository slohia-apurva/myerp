# 0002 Stock valuation: FIFO per item-warehouse

- Status: decided, Nov 2026
- Decision: FIFO for all items. Each item-warehouse keeps a queue of incoming lots (qty, rate, date); issues consume the oldest lots; transfers carry lot rates; backdated entries trigger a background repost for that item.

## Change, 1 Dec 2026: batch-wise cost (Sidharth)

Each batch, in each bin, keeps the rate it came in at ("batch wise bin wise rate and amount"). An issue of a batch from a bin takes, in order: the lots it names (a purchase return goes out of its receipt's own lots), the lots that came in as that batch into that bin, that batch's lots in other bins of the branch, and only then the oldest other lots of the item (FIFO). An item without batches takes its own bin's lots first. Transfers carry the lot's value to the new place, so a batch keeps its cost wherever it moves. This is `_lot_order` in `posting/service.py`.
