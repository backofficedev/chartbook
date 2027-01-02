// A claim's or table's values as rows: nested TOML tables flattened by "/", an estimate
// ({value, se, p_value, …}) or a vector ({values}) one row. The values views of the claim and
// table pages and of an embed all read them so; tested by Node (test/claimValues.test.ts).
import { own } from "./own.ts";
import { counted } from "./text.ts";

/** Whether a value is an estimate: a table with a `value`. */
export const isEstimate = (v: unknown): v is Record<string, any> => !!v && typeof v === "object" && !Array.isArray(v) && "value" in v;
/** Whether a value is a vector: a table with `values`. */
export const isVector = (v: unknown): v is Record<string, any> => !!v && typeof v === "object" && !Array.isArray(v) && "values" in v;

/** Each `part = value` of *values*, a group (a table that is neither an estimate nor a vector) flattened by "/"; at most *limit*. */
export function leaves(values: Record<string, any>, limit = Infinity, prefix = "", out: [string, any][] = []): [string, any][] {
  for (const [k, v] of Object.entries(values ?? {})) {
    if (out.length >= limit) break;
    const part = prefix ? `${prefix}/${k}` : k;
    if (v && typeof v === "object" && !Array.isArray(v) && !isEstimate(v) && !isVector(v) && Object.keys(v).length) leaves(v, limit, part, out);
    else out.push([part, v]);
  }
  return out;
}

/** A whole number so large that a page has it as text (a script rounds it): counted, it is grouped as any other. */
const LONG_WHOLE = /^-?[1-9][0-9]{15,399}$/;

/**
 * A number without the noise of binary arithmetic: 310.4 for a stored 310.40000000000003, as every message of the
 * command line and `\cbval` in a paper give it (units.py as_stored). Rounded to 12 figures only where that changes it
 * by less than one part in ten million million and it has more than 15, so that no real digit goes; a whole one has none.
 */
export function withoutNoise(v: number): number {
  if (!Number.isFinite(v) || Number.isInteger(v)) return v;
  const figures = String(Math.abs(v)).split("e")[0].replace(".", "").replace(/^0+/, "").length;
  const short = Number(v.toPrecision(12));
  return figures > 15 && Math.abs(v - short) <= Math.abs(v) * 1e-13 ? short : v;
}

/** A number as a values view writes it. A whole one has its thousands grouped only where it is *counted*, or has a unit: a year or a ZIP code is no amount. */
export function fmtNum(v: unknown, counted = false): string {
  if (v == null) return "—";
  if (typeof v === "boolean") return v ? "true" : "false";
  if (typeof v === "number") {
    if (v === 0) return "0"; // and not "-0"
    if (Number.isInteger(v)) return (counted && Math.abs(v) < 1e21 ? v.toLocaleString("en-US") : String(v));
    if (Math.abs(v) > 0 && Math.abs(v) < 1e-4) return v.toPrecision(4);
    return String(withoutNoise(v));
  }
  if (counted && typeof v === "string" && LONG_WHOLE.test(v)) return BigInt(v).toLocaleString("en-US");
  return cellText(v);
}

/** The value of a chart's point, its thousands grouped as the pointer has them, with a fraction too: 4,153.7. */
export const amount = (v: number): string => fmtNum(v, true).replace(/^(-?)(\d{4,})(?=\.)/, (_, sign: string, whole: string) => sign + Number(whole).toLocaleString("en-US"));

/** Any value as text: a scalar as written, a list in brackets, an estimate its value, any other table its JSON. Never "[object Object]". */
export function cellText(v: unknown): string {
  if (v == null) return "—";
  if (Array.isArray(v)) return `[${v.map(cellText).join(", ")}]`;
  if (typeof v === "object") {
    if (isEstimate(v)) return cellText(v.value);
    if (isVector(v)) return cellText(v.values);
    try {
      return JSON.stringify(v) ?? "—";
    } catch {
      return "—";
    }
  }
  return String(typeof v === "number" ? withoutNoise(v) : v);
}

/** What a claim has for its numbers, as a list says it: the rows of its table, its values, or the numbers in its words that link to the value they are. */
export function claimHolds(r: { table?: { row_count?: number; rows: unknown[] }; values?: Record<string, any>; numbers_cited?: number }): string {
  if (r.table) return counted(r.table.row_count ?? r.table.rows.length, "row");
  const values = r.values && typeof r.values === "object" ? Object.keys(r.values).length : 0;
  if (values) return counted(values, "value");
  return r.numbers_cited ? `cites ${counted(r.numbers_cited, "number")}` : "words only";
}

/** One row of a values view: its part, the value as text, its unit, and its details (SE, CI, p, n, bounds). */
export interface ValueRow {
  part: string;
  value: string;
  unit: string;
  details: string[];
  /** A vector's labelled values, each `label: value`, for the page to draw one by one */
  labelled?: [string, string][];
}

/** A leaf as a row of a values view. */
export function valueRow(part: string, v: unknown): ValueRow {
  const details: string[] = [];
  if (isEstimate(v)) {
    const amount = !!v.unit;
    if (v.se != null) details.push(`SE ${fmtNum(v.se, amount)}`);
    if (Array.isArray(v.ci) && v.ci.length === 2) details.push(`CI [${fmtNum(v.ci[0], amount)}, ${fmtNum(v.ci[1], amount)}]`);
    if (v.p_value != null) details.push(`p = ${fmtNum(v.p_value)}`);
    if (v.n != null) details.push(`n = ${fmtNum(v.n, true)}`);
    if (v.bounds) details.push(`bounds ${cellText(v.bounds)}`);
    return { part, value: fmtNum(v.value, amount), unit: typeof v.unit === "string" ? v.unit : "", details };
  }
  if (isVector(v)) {
    if (v.bounds) details.push(`bounds ${cellText(v.bounds)}`);
    const unit = typeof v.unit === "string" ? v.unit : "";
    const vec = v.values;
    if (vec && typeof vec === "object" && !Array.isArray(vec)) {
      const labelled = Object.entries(vec).map(([label, val]) => [label, fmtNum(val, !!unit)] as [string, string]);
      return { part, value: labelled.map(([l, x]) => `${l}: ${x}`).join(", "), unit, details, labelled };
    }
    return { part, value: Array.isArray(vec) ? `[${vec.map((x: unknown) => fmtNum(x, !!unit)).join(", ")}]` : fmtNum(vec, !!unit), unit, details };
  }
  if (Array.isArray(v)) return { part, value: `[${v.map((x: unknown) => fmtNum(x)).join(", ")}]`, unit: "", details };
  return { part, value: fmtNum(v), unit: "", details };
}

/** Every row of a values view, at most *limit*. */
export function valueRows(values: Record<string, any>, limit = Infinity): ValueRow[] {
  return leaves(values, limit).map(([part, v]) => valueRow(part, v));
}

/** An embed's one-line text of a leaf: `value unit`, and an estimate's SE and p after it. */
export function shortText(v: unknown): string {
  const row = valueRow("", v);
  const unit = row.unit ? ` ${row.unit}` : "";
  return [`${row.value}${unit}`, ...row.details].join(" · ");
}

/** The columns a rows view shows: those declared that are text, and any a row has that the declaration left out none. */
export function shownColumns(columns: unknown, rows: unknown[]): string[] {
  const declared = Array.isArray(columns) ? columns.filter((c): c is string => typeof c === "string") : [];
  if (declared.length) return declared;
  // none declared (a truncated or odd record): the keys of the rows, in the order first met
  const seen: string[] = [];
  for (const row of rows ?? []) {
    if (row && typeof row === "object" && !Array.isArray(row)) for (const k of Object.keys(row)) if (!seen.includes(k)) seen.push(k);
  }
  return seen;
}

/** A keyed table's key columns: `key_cols`, else `key_col` as a list of one (writers/values.py key_columns). */
export function keyColumns(table: { key_col?: unknown; key_cols?: unknown } | undefined): string[] {
  const cols = Array.isArray(table?.key_cols) ? table!.key_cols.filter((c): c is string => typeof c === "string") : [];
  if (cols.length) return cols;
  return typeof table?.key_col === "string" ? [table.key_col] : [];
}

/** A row's part: its key columns' values joined by "/" (`full/1`), as a link names it: each number whole (writers/values.py row_key). */
export function rowKey(row: Record<string, any> | undefined, keyCols: string[]): string {
  const text = (v: unknown) => (typeof v === "number" ? String(v) : cellText(v));
  return keyCols.map((c) => text(own(row, c))).join("/");
}

/** What a link's part lights in a keyed table: the row (`full/1`), or one cell of it (`full/1/mean`). */
export function partHit(activePart: string | undefined, key: string, col: string): { row: boolean; cell: boolean } {
  if (!activePart) return { row: false, cell: false };
  return { row: activePart === key, cell: activePart === `${key}/${col}` };
}

/** A column's head with its unit, as a table's page shows it: `mean (pct)` (sphinx.py _column_head). */
export function columnHead(col: string, units: Record<string, unknown> | undefined): string {
  const unit = own(units, col);
  return typeof unit === "string" && unit ? `${col} (${unit})` : col;
}

/**
 * A number in short, for a score or a cell of a dataset: to four decimals, with no zeros it does not need; to four
 * figures where four decimals leave fewer (0.000149, not 0.0001); and never as a whole number it is not (an R² of
 * 0.99996 is not 1).
 */
export function shortNumber(v: number, useGrouping = true): string {
  const size = Math.abs(v);
  if (!size || size >= 1e21) return String(v); // 0 (and not "-0"); 1.5e+300, not its 301 digits; NaN
  let places = size < 0.1 ? Math.min(3 - Math.floor(Math.log10(size)), 20) : 4;
  if (!Number.isInteger(v)) while (places < 8 && Number.isInteger(Number(v.toFixed(places)))) places++;
  return v.toLocaleString("en-US", { maximumFractionDigits: places, useGrouping });
}

/** A model's score: a number in short; a word, or true or false, as it is. */
export function fmtScore(v: unknown): string {
  if (typeof v !== "number") return fmtNum(v, true);
  if (v && Math.abs(v) < 1e-4) return String(Number(v.toPrecision(4)));
  return shortNumber(v);
}
