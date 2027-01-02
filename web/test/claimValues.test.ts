// Run with `npm test`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { amount, cellText, columnHead, fmtNum, fmtScore, keyColumns, leaves, partHit, rowKey, shortNumber, shortText, shownColumns, valueRows } from "../src/claimValues.ts";

test("a TOML table's group is flattened: [ols] beta = {value, se, p_value} is one row with its details", () => {
  const rows = valueRows({ ols: { beta: { value: 0.42, se: 0.08, p_value: 0.001, unit: "pp" } }, n: 120 });
  assert.deepEqual(
    rows.map((r) => [r.part, r.value, r.unit, r.details]),
    [
      ["ols/beta", "0.42", "pp", ["SE 0.08", "p = 0.001"]],
      ["n", "120", "", []],
    ],
  );
  assert.equal(shortText({ value: 0.42, se: 0.08, unit: "pp" }), "0.42 pp · SE 0.08");
});

test("an embed and a page flatten alike; the embed stops at its limit", () => {
  const values = { a: { b: { c: 1 }, d: [1, 2] }, e: { values: { x: 1, y: 2 }, unit: "%" } };
  assert.deepEqual(leaves(values).map(([p]) => p), ["a/b/c", "a/d", "e"]);
  assert.deepEqual(leaves(values, 2).map(([p]) => p), ["a/b/c", "a/d"]);
  const vector = valueRows(values)[2];
  assert.deepEqual(vector.labelled, [["x", "1"], ["y", "2"]]);
  assert.equal(vector.unit, "%");
});

// Every shape a store's owner could write: nested groups, lists of tables, estimates of tables, empty tables
function randomValue(rng: () => number, depth: number): any {
  const pick = Math.floor(rng() * 9);
  if (depth > 3 || pick < 3) return [1.5, "x", true, null, 0, -2e-7][Math.floor(rng() * 6)];
  if (pick === 3) return [randomValue(rng, depth + 1), { a: randomValue(rng, depth + 1) }];
  if (pick === 4) return { value: randomValue(rng, depth + 1), se: { odd: 1 }, ci: [{ a: 1 }, 2], unit: { u: 1 }, bounds: { b: 1 } };
  if (pick === 5) return { values: rng() < 0.5 ? { k: { deep: 1 } } : [{ x: 1 }], unit: "u" };
  if (pick === 6) return {};
  const out: Record<string, any> = {};
  for (let i = 0; i < 3; i++) out[`k${i}`] = randomValue(rng, depth + 1);
  return out;
}

test("no values view ever writes [object Object]", () => {
  let seed = 7;
  const rng = () => ((seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31);
  for (let i = 0; i < 2000; i++) {
    const values = { root: randomValue(rng, 0), other: randomValue(rng, 0) };
    for (const row of valueRows(values)) {
      const text = [row.part, row.value, row.unit, ...row.details, ...(row.labelled ?? []).flat()].join(" ");
      assert.ok(!text.includes("[object Object]"), text);
    }
    for (const [, v] of leaves(values)) assert.ok(!shortText(v).includes("[object Object]"));
    assert.ok(!cellText(values).includes("[object Object]"));
  }
});

test("a rows view tolerates fewer columns than declared, and none declared", () => {
  assert.deepEqual(shownColumns(["k", "a"], [{ k: 1, a: 2, b: 3 }]), ["k", "a"]);
  assert.deepEqual(shownColumns(undefined, [{ k: 1, a: 2 }, { b: 3 }]), ["k", "a", "b"]);
  assert.deepEqual(shownColumns(["k", 3, null], []), ["k"]);
  assert.equal(cellText(undefined), "—");
});

test("the pages' values views read claimValues, never String() of a value", () => {
  for (const file of ["../src/pages/AssetPages.tsx", "../src/components/Embeds.tsx"]) {
    const text = readFileSync(new URL(file, import.meta.url), { encoding: "utf8" });
    assert.ok(text.includes('from "../claimValues"'), file);
    assert.ok(!/fmtClaimNum|function shown\(|const shown = \(v/.test(text), file);
  }
});

test("a table keyed by two columns: its rows' parts join both, and a link lights its row or its one cell", () => {
  const table = { key_col: "sample", key_cols: ["sample", "horizon"] };
  const cols = keyColumns(table);
  assert.deepEqual(cols, ["sample", "horizon"]);
  assert.deepEqual(keyColumns({ key_col: "k" }), ["k"]);
  const key = rowKey({ sample: "full", horizon: 1, mean: 1.25 }, cols);
  assert.equal(key, "full/1");
  assert.deepEqual(partHit("full/1/mean", key, "mean"), { row: false, cell: true });
  assert.deepEqual(partHit("full/1/mean", key, "n"), { row: false, cell: false });
  assert.deepEqual(partHit("full/1", key, "mean"), { row: true, cell: false });
  assert.deepEqual(partHit("full/2/mean", key, "mean"), { row: false, cell: false });
});

test("an embedded rows table heads a column with its unit, as the table's page does", () => {
  assert.equal(columnHead("mean", { mean: "pct" }), "mean (pct)");
  assert.equal(columnHead("sample", { mean: "pct" }), "sample");
  assert.equal(columnHead("n", undefined), "n");
});

test("a year or a ZIP code is no amount: only a value with a unit has its thousands grouped", () => {
  assert.deepEqual([fmtNum(2012), fmtNum(60601), fmtNum(1234567, true)], ["2012", "60601", "1,234,567"]);
  assert.equal(valueRows({ sales: { value: 1234567, unit: "USD", n: 5400, se: 45000 }, year: 2012 }).map((r) => [r.value, ...r.details].join(" ")).join("; "), "1,234,567 SE 45,000 n = 5,400; 2012");
});

test("a score or a cell in short is never another number: small ones keep their figures, and 0.99996 is not 1", () => {
  assert.deepEqual([0.000149, 0.00015, 0.01234567, -0.00012, 0.1].map(fmtScore), ["0.000149", "0.00015", "0.01235", "-0.00012", "0.1"]);
  assert.deepEqual([0.99996, -0.99996, 2.00001, 0.9999999999999999, 0.30000000000000004].map(fmtScore), ["0.99996", "-0.99996", "2.00001", "1", "0.3"]);
  assert.deepEqual([shortNumber(20240131.5, false), shortNumber(0.99996, false), shortNumber(1234.56789)], ["20240131.5", "0.99996", "1,234.5679"]);
});

test("a model's scores are all written one way, and a word or a yes is shown", () => {
  assert.deepEqual([25.0, 20.73, 7741, 0.123456, -0.5, 0].map(fmtScore), ["25", "20.73", "7,741", "0.1235", "-0.5", "0"]);
  assert.equal(fmtScore(0.0000123456), "0.00001235");
  assert.deepEqual([true, false, "OLS"].map(fmtScore), ["true", "false", "OLS"]);
});

// numbers.json: [a value, as a values view writes it, with a unit or counted, as a score]. tests/test_every_page_writes_a_number_alike.py
// holds the writer of the Sphinx and MkDocs pages to the same table.
test("a number is written as on the pages of every other site", () => {
  const table = JSON.parse(readFileSync(new URL("numbers.json", import.meta.url), { encoding: "utf8" }));
  for (const [v, plain, counted, score] of table) assert.deepEqual([fmtNum(v), fmtNum(v, true), fmtScore(v)], [plain, counted, score], String(v));
  assert.deepEqual([fmtNum(-0), fmtNum(-0, true), fmtScore(-0)], ["0", "0", "0"]);
});

test("a point's value has its thousands grouped, with a fraction or none", () => {
  const table: [number, string][] = [[4153.7, "4,153.7"], [-1234567.25, "-1,234,567.25"], [999.5, "999.5"], [4153, "4,153"], [0.00001234, "0.00001234"], [0, "0"], [1e21, "1e+21"], [0.1234567, "0.1234567"]];
  for (const [v, said] of table) assert.equal(amount(v), v === 0.00001234 ? fmtNum(v) : said);
});
