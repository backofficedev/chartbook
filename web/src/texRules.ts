// Where the lines and page breaks of a .tex table go, from its rows as chartbook.texir read them.
// Pure, tested by Node (test/texRules.test.ts).
import type { TexRow } from "./data";

/** A line above part of a row, over one cell: how far in from the cell's sides it begins and ends (0 to 1), and at which ends it is trimmed. */
export interface CellRule {
  from: number;
  to: number;
  trimLeft: boolean;
  trimRight: boolean;
}

const widthOf = (c: { colspan?: number }) => Math.max(1, c.colspan ?? 1);

/** The column each cell of *rows* begins at, from 0: a cell of several rows takes its place in the rows under it. */
export function columnsOf(rows: TexRow[]): number[][] {
  let taken = new Map<number, number>(); // a column, and how many more rows a cell above still fills there
  return rows.map((row) => {
    const next = new Map<number, number>();
    for (const [c, n] of taken) if (n > 1) next.set(c, n - 1);
    let at = 0;
    const starts = row.cells.map((cell) => {
      while (taken.has(at)) at++;
      const start = at;
      const width = widthOf(cell);
      if ((cell.rowspan ?? 1) > 1) for (let c = start; c < start + width; c++) next.set(c, cell.rowspan! - 1);
      at += width;
      return start;
    });
    taken = next;
    return starts;
  });
}

/** The columns the partial rules above row *i* are under, from 1: as recorded, else (an older snapshot's) under each spanning head above it. */
function partialOf(rows: TexRow[], starts: number[][], i: number): [number, number, string][] {
  if (rows[i].partial) return rows[i].partial!;
  if (rows[i].rule !== "partial" || i === 0) return [];
  const above = rows[i - 1].cells.map((cell, k) => ({ cell, start: starts[i - 1][k] })).filter(({ cell }) => cell.runs.length > 0);
  const spanning = above.filter(({ cell }) => widthOf(cell) > 1);
  return spanning.map(({ cell, start }) => [start + 1, start + widthOf(cell), "lr"]);
}

/** For each row, for each of its cells, the lines \cmidrule and \cline draw over it. A line over the columns of several cells is a piece in each. */
export function partialRules(rows: TexRow[]): CellRule[][][] {
  const starts = columnsOf(rows);
  return rows.map((row, i) => {
    const partial = partialOf(rows, starts, i);
    return row.cells.map((cell, k) => {
      const [first, width] = [starts[i][k] + 1, widthOf(cell)];
      const last = first + width - 1;
      return partial
        .filter(([a, b]) => a <= last && b >= first)
        .map(([a, b, trim]) => ({
          from: Math.max(0, a - first) / width,
          to: (Math.min(last, b) - first + 1) / width,
          trimLeft: trim.includes("l") && a >= first,
          trimRight: trim.includes("r") && b <= last,
        }));
    });
  });
}

/**
 * For each row, whether a page may not break under it: the row under it has no words of its own in its first
 * column, as the t-statistics under their coefficients have not.
 */
export function keptWithNext(rows: TexRow[]): boolean[] {
  const starts = columnsOf(rows);
  const named = (i: number) => rows[i].cells.some((cell, k) => starts[i][k] === 0 && cell.runs.some((run) => run.v.trim()));
  return rows.map((_, i) => i + 1 < rows.length && rows[i + 1].cells.length > 0 && !named(i + 1));
}
