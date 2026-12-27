import { linkOf } from "../data";
import type { Found } from "../search";

/** Where a search result leads: to the record's page, and for a dataset found by a column to that column there. */
export function linkOfFound(r: Found): { to: string; params: Record<string, string>; search?: Record<string, string> } {
  const link = linkOf(r);
  return r._column ? { ...link, search: { tab: "columns", part: r._column.name } } : link;
}

/** What a dataset was found by: the column a search names, and how many more have it in their name. */
export function ColumnFound({ column }: { column: NonNullable<Found["_column"]> }) {
  return (
    <>
      Column <mark className="rounded-sm bg-accent-soft px-0.5 font-mono text-[0.95em] text-ink">{column.name}</mark>
      {column.more > 0 && ` and ${column.more} more`}
    </>
  );
}
