import assert from "node:assert/strict";
import { test } from "node:test";
import { chartWords, linesDrawn } from "../src/chartLines.ts";
import { claimHolds } from "../src/claimValues.ts";

test("each line of a chart says the column or the formula it is drawn from", () => {
  const lines = [
    { key: "dgs10", column: "dgs10" },
    { key: "two", column: "dgs2", label: "2-year" },
    { key: "slope", formula: "100 * (dgs10 - dgs2)", unit: "bps" },
  ];
  assert.deepEqual(linesDrawn({ lines, traces: ["10-year Treasury yield", "2-year", "slope"] }), [
    { name: "10-year Treasury yield", of: "dgs10" },
    { name: "2-year", of: "dgs2" },
    { name: "slope", of: "100 * (dgs10 - dgs2)", unit: "bps" },
  ]);
  // with no figure read, by what the entry says; and a line named as its column says it once
  assert.deepEqual(linesDrawn({ lines }).map((line) => [line.name, line.of]), [["dgs10", undefined], ["2-year", "dgs2"], ["slope", "100 * (dgs10 - dgs2)"]]);
  assert.deepEqual(linesDrawn({}), []);
});

test("a search reads a chart's note, its bands and its lines, each once", () => {
  assert.deepEqual(chartWords({ caption: "Daily.", bands: ["Recessions"], traces: ["2-year"], lines: [{ label: "2-year", column: "dgs2" }, { formula: "a - b" }] }), ["Daily.", "Recessions", "2-year", "dgs2", "a - b"]);
  for (const odd of [{}, { caption: 5, bands: "x", traces: [null], lines: [null, 3] }]) assert.deepEqual(chartWords(odd), []);
});

test("a claim that cites a checked number is never said to be words only", () => {
  assert.equal(claimHolds({}), "words only");
  assert.equal(claimHolds({ values: {} }), "words only");
  assert.equal(claimHolds({ numbers_cited: 1 }), "cites 1 number");
  assert.equal(claimHolds({ numbers_cited: 3, values: {} }), "cites 3 numbers");
  assert.equal(claimHolds({ numbers_cited: 3, values: { a: 1, b: 2 } }), "2 values");
  assert.equal(claimHolds({ table: { rows: [{}, {}], row_count: 1200 } }), "1,200 rows");
});
