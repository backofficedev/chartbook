// The first rows of a dataset as a table, read from the text a snapshot holds of them: polars' glimpse (a line
// per column: `$ DGS1MO <f64> 0.46, 0.46`), or the table polars draws of a query's rows. A catalog reads no data
// file, so this text is all it has. Whatever does not parse surely is no table: the page shows the text as it is.
// Pure, tested by Node (test/glimpse.test.ts).

export interface FirstRows {
  columns: { name: string; dtype: string }[];
  rows: (string | number | boolean | null)[][];
  /** How many rows and columns the dataset has, as the text says */
  rowCount: number;
  columnCount: number;
}

const ESCAPES: Record<string, string> = { n: "\n", r: "\r", t: "\t", "\\": "\\", "'": "'", '"': '"' };

/** A Python string's literal at *at* of *s*, and where it ends; undefined where it is not one. */
function quoted(s: string, at: number): { value: string; end: number } | undefined {
  const mark = s[at];
  let value = "";
  for (let i = at + 1; i < s.length; i++) {
    if (s[i] === mark) return { value, end: i + 1 };
    if (s[i] !== "\\") {
      value += s[i];
      continue;
    }
    const next = s[++i];
    const digits = next === "x" ? 2 : next === "u" ? 4 : next === "U" ? 8 : 0;
    if (digits) {
      const hex = s.slice(i + 1, i + 1 + digits);
      const code = parseInt(hex, 16);
      if (!new RegExp(`^[0-9a-fA-F]{${digits}}$`).test(hex) || code > 0x10ffff) return undefined;
      value += String.fromCodePoint(code);
      i += digits;
    } else if (next in ESCAPES) value += ESCAPES[next];
    else return undefined;
  }
  return undefined;
}

/** A column's values, split at the commas between them: not at one inside a string, a list or a struct. */
function valuesOf(text: string, dtype: string): FirstRows["rows"][number] | undefined {
  if (!text) return [];
  const out: FirstRows["rows"][number] = [];
  const isText = dtype === "str";
  let i = 0;
  while (i <= text.length) {
    const start = i;
    let depth = 0;
    let whole: string | undefined;
    let wholeEnd = -1;
    // a duration is written with a comma of its own: "1 day, 0:00:00"
    const ends = () => depth === 0 && text.startsWith(", ", i) && !(/^duration/.test(dtype) && /^-?\d+ days?$/.test(text.slice(start, i)));
    while (i < text.length && !ends()) {
      const c = text[i];
      if ((c === "'" || c === '"') && !/^(cat|enum)/.test(dtype)) {
        const literal = quoted(text, i);
        if (!literal) return undefined;
        if (i === start && isText) [whole, wholeEnd] = [literal.value, literal.end];
        else if (isText) return undefined;
        i = literal.end;
        continue;
      }
      if ("[{(".includes(c)) depth++;
      else if ("]})".includes(c)) depth--;
      if (depth < 0) return undefined;
      i++;
    }
    if (depth) return undefined;
    const token = text.slice(start, i);
    if (token === "null") out.push(null);
    else if (isText) {
      if (whole === undefined || wholeEnd !== i) return undefined;
      out.push(whole);
    } else if (/^[fiu]\d+$/.test(dtype)) {
      const n = Number(token);
      if (/^-?(inf|NaN|nan)$/i.test(token)) out.push(token);
      else if (!token || Number.isNaN(n)) return undefined;
      else out.push(dtype[0] === "f" || Number.isSafeInteger(n) ? n : token);
    } else if (dtype === "bool") {
      if (token !== "True" && token !== "False" && token !== "true" && token !== "false") return undefined;
      out.push(token.toLowerCase() === "true");
    } else if (dtype === "date" && !/^[+-]?\d{4,}-\d{2}-\d{2}$/.test(token)) return undefined;
    else out.push(token);
    if (i >= text.length) break;
    i += 2;
  }
  return out;
}

/** The rows of the columns' values; undefined where two columns do not have as many. */
function across(columns: FirstRows["columns"], values: FirstRows["rows"], rowCount: number, columnCount: number): FirstRows | undefined {
  const n = values[0]?.length ?? 0;
  if (!columns.length || values.some((v) => v.length !== n) || n > rowCount || (!n && rowCount)) return undefined;
  // a category is written with no quotes, so a comma in one splits it: another column has to say how many rows there are
  if (columns.every((c) => /^(cat|enum)/.test(c.dtype))) return undefined;
  return { columns, rows: Array.from({ length: n }, (_, i) => values.map((v) => v[i])), rowCount, columnCount };
}

function ofGlimpse(lines: string[], known: string[]): FirstRows | undefined {
  const count = (line: string | undefined, what: string) => {
    const said = new RegExp(`^${what}: (\\d+)$`).exec(line ?? "");
    return said ? Number(said[1]) : undefined;
  };
  const rowCount = count(lines[0], "Rows");
  const columnCount = count(lines[1], "Columns");
  if (rowCount === undefined || columnCount === undefined) return undefined;
  const cut = lines.findIndex((l) => l.startsWith("... (cut at"));
  let of = lines.slice(2, cut < 0 ? undefined : cut);
  while (of.length && !of[of.length - 1]) of = of.slice(0, -1);
  if (of.length < columnCount || cut >= 0) of = of.slice(0, -1); // the text was cut: its last column may not be whole
  if (of.length > columnCount || of.some((l) => !l.startsWith("$ "))) return undefined;
  const columns: FirstRows["columns"] = [];
  const values: FirstRows["rows"] = [];
  for (const [i, line] of of.entries()) {
    let name = known[i];
    let rest: string;
    if (name !== undefined) {
      // polars cuts a long name, and says so
      const shown = [...line.slice(2)];
      const at = shown.indexOf("…");
      const written = line.startsWith(`$ ${name}`) ? name : at > 0 && name.startsWith(shown.slice(0, at).join("")) ? shown.slice(0, at + 1).join("") : undefined;
      if (written === undefined) return undefined;
      rest = line.slice(2 + written.length);
    } else {
      const found = /^\$ (\S+)( +<.*)$/.exec(line);
      if (!found || found[1].includes("<")) return undefined;
      [, name, rest] = found;
    }
    const typed = /^ *<([^<>]+)>(?: (.*))?$/.exec(rest);
    const read = typed ? valuesOf((typed[2] ?? "").trimEnd(), typed[1]) : undefined;
    if (!typed || !read) return undefined;
    columns.push({ name, dtype: typed[1] });
    values.push(read);
  }
  return across(columns, values, rowCount, columnCount);
}

/** The table polars draws, `│ 2015-01-02 ┆ 0.65 │`: every value is the text of its cell. */
function ofBox(text: string, rowCount: number | undefined): FirstRows | undefined {
  const shape = /shape: \((\d[\d_]*), (\d[\d_]*)\)\n/.exec(text);
  if (!shape) return undefined;
  const [height, width] = [shape[1], shape[2]].map((n) => Number(n.replace(/_/g, "")));
  const lines = text.slice(shape.index + shape[0].length).trimEnd().split("\n");
  const cells = (line: string) => (line.startsWith("│ ") && line.endsWith(" │") ? line.slice(2, -2).split(" ┆ ").map((c) => c.trim()) : undefined);
  if (lines.length !== height + 6 || !lines[0].startsWith("┌") || !lines[4].startsWith("╞") || !lines[lines.length - 1].startsWith("└")) return undefined;
  const [names, dashes, types, ...rows] = [...lines.slice(1, 4), ...lines.slice(5, -1)].map(cells);
  if (!names || !types || !dashes?.every((c) => c === "---") || [names, types, ...rows].some((r) => r?.length !== width)) return undefined;
  const typed = (v: string, dtype: string) => (v === "null" ? null : /^[fiu]\d+$/.test(dtype) && v && Number.isFinite(Number(v)) && (dtype[0] === "f" || Number.isSafeInteger(Number(v))) ? Number(v) : v);
  return {
    columns: names.map((name, i) => ({ name, dtype: types[i] })),
    rows: rows.map((r) => r!.map((v, i) => typed(v, types[i]))),
    rowCount: rowCount ?? height,
    columnCount: width,
  };
}

/**
 * The first rows a stored text holds, as a table; undefined where any of it does not read surely.
 *
 * @param columns The dataset's columns as its record names them, in order: a name polars cut short is theirs, whole.
 */
export function firstRows(text: string | undefined, columns: { name: string }[] = [], rowCount?: number): FirstRows | undefined {
  if (!text) return undefined;
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  return /^Rows: \d+$/.test(lines[0]) ? ofGlimpse(lines, columns.map((c) => c.name)) : ofBox(lines.join("\n"), rowCount);
}
