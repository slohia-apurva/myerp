/** How a purchase charge is spread into the cost of the goods received. Its own small file so the
 * Purchase Order screen does not load the whole Items screen just for this list. */
export const STOCK_COST: [string, string][] = [
  ["no", "No"],
  ["qty", "By Quantity"],
  ["value", "By Value"],
];
