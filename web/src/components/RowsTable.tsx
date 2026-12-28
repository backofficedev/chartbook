import { own } from "../own";
import { fmtNum, keyColumns, partHit, rowKey, shownColumns } from "../claimValues";
import type { Rec } from "../data";
import { cx } from "./ui";

/**
 * The rows of a keyed table (a .csv), on its own page and in a note that shows it: the same columns, sides and numbers
 * in both. The key columns are on the left and the rest on the right, a column's unit is under its name, and an
 * amount with a unit has its thousands grouped.
 *
 * @param activePart The row, or a cell of it, that a link names: marked.
 * @param anchors Whether each row is a place a link can lead to: on the table's own page, once.
 */
export function RowsTable({ table, activePart, anchors = false, limit }: { table: NonNullable<Rec["table"]>; activePart?: string; anchors?: boolean; limit?: number }) {
  const rows = (table.rows ?? []).slice(0, limit);
  const cols = shownColumns(table.columns, table.rows ?? []);
  const unitOf = (col: string) => own(table.units, col);
  const boundsOf = (col: string) => own(table.bounds, col);
  const keyCols = keyColumns(table);
  return (
    <table className="cb-embed-table tnum w-full text-[13px]">
      <thead>
        <tr className="border-b border-line text-left text-[12px] font-medium text-ink-3">
          {cols.map((col) => (
            <th key={col} scope="col" className={cx("whitespace-nowrap px-4 py-2.5 align-top font-mono font-medium", keyCols.includes(col) ? "text-left text-ink" : "text-right")}>
              <div>{col}</div>
              {(unitOf(col) || boundsOf(col)) && (
                <div className="mt-0.5 text-[11px] font-normal text-ink-3">
                  {unitOf(col) ?? ""}
                  {unitOf(col) && boundsOf(col) ? " · " : ""}
                  {boundsOf(col) ?? ""}
                </div>
              )}
            </th>
          ))}
        </tr>
      </thead>
      <tbody className="divide-y divide-line">
        {rows.map((row, idx) => {
          const rkey = keyCols.length ? rowKey(row, keyCols) : String(idx);
          const rowHit = partHit(activePart, rkey, "").row;
          return (
            <tr
              key={`${idx}:${rkey}`}
              id={anchors && keyCols.length ? `claim-part-${rkey}` : undefined}
              data-part-hit={rowHit || cols.some((c) => partHit(activePart, rkey, c).cell) || undefined}
              className={cx("hover:bg-surface-2/60", rowHit && "bg-accent-soft/40")}
            >
              {cols.map((col) => (
                <td
                  key={col}
                  className={cx(
                    "whitespace-nowrap px-4 py-2 font-mono",
                    keyCols.includes(col) ? "text-left font-medium text-ink" : "text-right text-ink-2",
                    partHit(activePart, rkey, col).cell && "bg-accent-soft font-semibold text-accent-ink",
                  )}
                >
                  {fmtNum(own(row, col), Boolean(unitOf(col)) && !keyCols.includes(col))}
                </td>
              ))}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
