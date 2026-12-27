import assert from "node:assert/strict";
import { test } from "node:test";
import { nextSort, orderOf, sorted } from "../src/sorting.ts";

const data = [
  { n: "Yields 10", rows: 5 },
  { n: "yields 9", rows: undefined },
  { n: "Alpha", rows: 5 },
  { n: "Beta", rows: 40 },
];
const by = { name: (d: any) => d.n, rows: (d: any) => d.rows };
const names = (sort?: string) => sorted(data, sort, by).map((d) => d.n);

test("a list is sorted by a column either way, and what has no value is last both times", () => {
  assert.deepEqual(names("-rows"), ["Beta", "Yields 10", "Alpha", "yields 9"]);
  assert.deepEqual(names("rows"), ["Yields 10", "Alpha", "Beta", "yields 9"]);
  assert.deepEqual(names("name"), ["Alpha", "Beta", "yields 9", "Yields 10"]);
});

test("an address that names no column leaves the list as it is", () => {
  for (const sort of [undefined, "", "-", "nothing", "constructor", "-__proto__"]) assert.deepEqual(names(sort), data.map((d) => d.n), String(sort));
});

test("a column's head goes one way, the other, and back, and says which", () => {
  assert.equal(nextSort(undefined, "rows", true), "-rows");
  assert.equal(nextSort("-rows", "rows", true), "rows");
  assert.equal(nextSort("rows", "rows", true), undefined);
  assert.equal(nextSort("-rows", "name"), "name");
  assert.deepEqual([orderOf("-rows", "rows"), orderOf("rows", "rows"), orderOf("rows", "name")], ["descending", "ascending", "none"]);
});
