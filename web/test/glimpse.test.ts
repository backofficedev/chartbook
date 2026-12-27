import assert from "node:assert/strict";
import { test } from "node:test";
import { firstRows } from "../src/glimpse.ts";

const named = (...names: string[]) => names.map((name) => ({ name }));
const LONG = "n".repeat(60);

// lines of polars' own glimpse of three rows, one column of each type (chartbook.utils.glimpse_text); it cut the long name
const EVERY_TYPE = [
  "Rows: 3",
  "Columns: 20",
  "$ a b                    <i64> 1, null, 3",
  `$ s                      <str> "it's", 'a, b', null`,
  `$ q                      <str> "x', 'y", '"d"', 'new\\nline'`,
  "$ d             <datetime[μs]> 2020-01-01 05:03:00, null, 2021-01-01 00:00:00",
  "$ b                     <bool> True, False, null",
  "$ l                <list[i64]> [1, 2], [], null",
  "$ st               <struct[2]> {'x': 1, 'y': 'z'}, {'x': 1, 'y': 'z'}, {'x': 1, 'y': 'z'}",
  "$ c                      <cat> u, v, u",
  "$ dur           <duration[μs]> 1 day, 0:00:00, 0:00:03, -2 days, 1:00:00",
  "$ t                     <time> 01:02:00, 01:02:00, 01:02:00",
  "$ by                  <binary> b'ab, c', b'ab, c', b'ab, c'",
  "$ f                      <f64> 1e-09, nan, inf",
  "$ dec          <decimal[10,2]> 1.20, 2.30, null",
  `$ ${"n".repeat(49)}…     <str> 'y', 'y', 'y'`,
  "$ nul                   <null> null, null, null",
  "$ x<y>                   <i64> 1, 2, 3",
  "$ tz       <datetime[μs, UTC]> 2020-01-01 00:00:00+00:00, 2020-01-01 00:00:00+00:00, 2020-01-01 00:00:00+00:00",
  "$ en                    <enum> u, v, u",
  `$ ls               <list[str]> ['a, b', 'c'], null, ["'"]`,
  "$ e                      <str> '', '…', ' '",
  "",
  "",
].join("\n");
const NAMES = ["a b", "s", "q", "d", "b", "l", "st", "c", "dur", "t", "by", "f", "dec", LONG, "nul", "x<y>", "tz", "en", "ls", "e"];

test("a glimpse of every type is a table: strings with commas and quotes, lists, durations, nulls, a cut name, a name with <", () => {
  const got = firstRows(EVERY_TYPE, named(...NAMES))!;
  assert.deepEqual([got.rowCount, got.columnCount, got.columns.length, got.rows.length], [3, 20, 20, 3]);
  const column = (name: string) => got.rows.map((r) => r[got.columns.findIndex((c) => c.name === name)]);
  assert.deepEqual(column("a b"), [1, null, 3]);
  assert.deepEqual(column("s"), ["it's", "a, b", null]);
  assert.deepEqual(column("q"), ["x', 'y", '"d"', "new\nline"]);
  assert.deepEqual(column("b"), [true, false, null]);
  assert.deepEqual(column("l"), ["[1, 2]", "[]", null]);
  assert.deepEqual(column("dur"), ["1 day, 0:00:00", "0:00:03", "-2 days, 1:00:00"]);
  assert.deepEqual(column("ls"), ["['a, b', 'c']", null, `["'"]`]);
  assert.deepEqual(column("f"), [1e-9, "nan", "inf"]);
  assert.deepEqual(column("x<y>"), [1, 2, 3]);
  assert.deepEqual(column("e"), ["", "…", " "]);
  assert.deepEqual(column(LONG), ["y", "y", "y"]);
  assert.equal(got.columns.find((c) => c.name === "d")!.dtype, "datetime[μs]");
});

test("a text cut in the middle of a column shows the columns before it", () => {
  const lines = ["Rows: 9", "Columns: 3", "$ a <i64> 1, 2", "$ b <i64> 3, 4", "$ c <i64> 5"];
  const cut = [...lines, "... (cut at 20,000 characters)"].join("\n");
  assert.deepEqual(firstRows(cut, named("a", "b", "c"))?.columns.map((c) => c.name), ["a", "b"]);
  // the note itself cut away too
  assert.deepEqual(firstRows(lines.slice(0, 4).join("\n").slice(0, -3), named("a", "b", "c"))?.columns.map((c) => c.name), ["a"]);
});

test("the table polars draws of a query's rows is a table here too", () => {
  const box = [
    "A query in source 'local' (duckdb): 3107 rows, 2 columns.", "", "First rows:", "shape: (2, 2)",
    "┌────────────┬──────┐", "│ date       ┆ s    │", "│ ---        ┆ ---  │", "│ date       ┆ f64  │", "╞════════════╪══════╡",
    "│ 2015-01-02 ┆ 0.65 │", "│ 2015-01-05 ┆ null │", "└────────────┴──────┘",
  ];
  const got = firstRows(box.join("\n"), named("date", "s"), 3107)!;
  assert.deepEqual(got.rows, [["2015-01-02", 0.65], ["2015-01-05", null]]);
  assert.equal(got.rowCount, 3107);
  // a value that wraps makes a line of its own, and which row it is of is not sure
  assert.equal(firstRows([...box.slice(0, -1), "│            ┆ more │", ...box.slice(-1)].join("\n")), undefined);
});

test("what does not read surely is no table", () => {
  const of = (...lines: string[]) => firstRows(["Rows: 9", `Columns: ${lines.length}`, ...lines].join("\n"), named(...lines.map((_, i) => "abc"[i])));
  assert.ok(of("$ a <i64> 1, 2", "$ b <cat> u, v"));
  assert.equal(of("$ a <i64> 1, 2", "$ b <cat> u, v, w"), undefined, "a category with a comma in it");
  assert.equal(of("$ a <cat> u, v, w"), undefined, "nothing says how many rows");
  assert.equal(of("$ a <str> 'x"), undefined, "a string with no end");
  assert.equal(of("$ a <str> 'x' 'y'"), undefined);
  assert.equal(of("$ a <str> 'x'y"), undefined);
  assert.equal(of("$ a <i64> one"), undefined);
  assert.equal(of("$ z <i64> 1"), undefined, "another column than the record names");
  assert.equal(of("$ a <list[i64]> [1, 2"), undefined);
  assert.equal(firstRows("Error reading file: x.csv is not there."), undefined);
  assert.equal(firstRows(undefined), undefined);
  assert.equal(firstRows("Rows: 3\nColumns: 1\n$ a<b <i64> 1"), undefined);
});
