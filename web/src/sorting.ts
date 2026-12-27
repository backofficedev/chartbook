// A list sorted by one of its columns, as the address keeps it: "rows" least first, "-rows" most first.
// Pure, tested by Node (test/sorting.test.ts).

export type Order = "ascending" | "descending" | "none";
type Sortable = string | number | null | undefined;

/** How a list asked for by *sort* is ordered by *column*: what its head says to a screen reader (aria-sort). */
export const orderOf = (sort: string | undefined, column: string): Order => (sort === column ? "ascending" : sort === `-${column}` ? "descending" : "none");

/** What a click on a column's head asks for next: its usual way round first, then the other, then the list's own order. */
export function nextSort(sort: string | undefined, column: string, mostFirst = false): string | undefined {
  const ways = mostFirst ? [`-${column}`, column] : [column, `-${column}`];
  return sort === ways[0] ? ways[1] : sort === ways[1] ? undefined : ways[0];
}

/** *list* in the order *sort* asks for. What has no value in that column comes last either way; equal ones keep their order. */
export function sorted<T>(list: T[], sort: string | undefined, columns: Record<string, (item: T) => Sortable>): T[] {
  const column = sort?.replace(/^-/, "") ?? "";
  const of = Object.hasOwn(columns, column) ? columns[column] : undefined;
  if (!of) return list;
  const way = sort!.startsWith("-") ? -1 : 1;
  const none = (v: Sortable) => v == null || v === "";
  return [...list].sort((a, b) => {
    const [x, y] = [of(a), of(b)];
    if (none(x) || none(y)) return Number(none(x)) - Number(none(y));
    if (typeof x === "number" && typeof y === "number") return way * (x - y);
    return way * String(x).localeCompare(String(y), "en", { numeric: true, sensitivity: "base" });
  });
}
