import { Fragment } from "react";
import { linkOf } from "../data";
import type { Found } from "../search";

/** Where a search result leads: to the record's page, and for one found by a column or by the key of a value to that part there. */
export function linkOfFound(r: Found): { to: string; params: Record<string, string>; search?: Record<string, string> } {
  const link = linkOf(r);
  if (r._column) return { ...link, search: { tab: "columns", part: r._column.name } };
  if (r._by && (r._by.what === "Row" || r._by.what === "Value")) return { ...link, search: { part: r._by.name } };
  return r._key ? { ...link, search: { part: r._key.name } } : link;
}

/** What a record was found by: the column, value, row, source or person a search names, and how many more have it in their name. */
export function ColumnFound({ column, what = "Column" }: { column: NonNullable<Found["_column"]>; what?: string }) {
  return (
    <>
      {what} <mark className="rounded-sm bg-accent-soft px-0.5 font-mono text-[0.95em] text-ink">{column.name}</mark>
      {column.more > 0 && ` and ${column.more} more`}
    </>
  );
}

/** The words around what a search found in a record's text, marked where they say it (search.ts decides where). */
export function SnippetFound({ snippet }: { snippet: NonNullable<Found["_snippet"]> }) {
  return (
    <>
      {snippet.pieces.map((piece, i) =>
        piece.marked ? <mark key={i} className="rounded-sm bg-accent-soft px-0.5 text-ink">{piece.text}</mark> : <Fragment key={i}>{piece.text}</Fragment>,
      )}
    </>
  );
}
