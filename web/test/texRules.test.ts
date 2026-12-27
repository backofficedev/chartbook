import assert from "node:assert/strict";
import { test } from "node:test";
import { columnsOf, keptWithNext, partialRules } from "../src/texRules.ts";

const cell = (v: string, over = {}) => ({ runs: v ? [{ t: "text", v }] : [], ...over });
const row = (cells: any[], over = {}) => ({ section: "body", cells, ...over }) as any;

test("\\cmidrule(lr){3-5} is over columns 3 to 5 of the row under it, trimmed at its two ends", () => {
  const rows = [
    row([cell(""), cell(""), cell("Loadings", { colspan: 3 }), cell("")]),
    row(["Portfolio", "a", "b", "s", "h", "R2"].map((v) => cell(v)), { rule: "partial", partial: [[3, 5, "lr"]] }),
  ];
  const rules = partialRules(rows)[1];
  assert.deepEqual(rules.map((r) => r.length), [0, 0, 1, 1, 1, 0]);
  assert.deepEqual(rules[2][0], { from: 0, to: 1, trimLeft: true, trimRight: false });
  assert.deepEqual(rules[4][0], { from: 0, to: 1, trimLeft: false, trimRight: true });
});

test("a snapshot of an older ChartBook, which says only that there is a partial line, has one under each spanning head", () => {
  const rows = [row([cell(""), cell("One", { colspan: 2 }), cell("Two", { colspan: 2 })]), row(["", "a", "b", "c", "d"].map((v) => cell(v)), { rule: "partial" })];
  assert.deepEqual(partialRules(rows)[1].map((r) => r.map((x) => [x.trimLeft, x.trimRight])), [[], [[true, false]], [[false, true]], [[true, false]], [[false, true]]]);
});

test("a cell of two rows takes its place in the row under it", () => {
  const rows = [row([cell("Year", { rowspan: 2 }), cell("Both", { colspan: 2 })]), row([cell("a"), cell("b")], { partial: [[2, 2, ""]] })];
  assert.deepEqual(columnsOf(rows), [[0, 1], [1, 2]]);
  assert.deepEqual(partialRules(rows)[1].map((r) => r.length), [1, 0]);
});

test("a line that ends inside a spanning cell covers its part of it", () => {
  const rows = [row([cell("x", { colspan: 4 })], { partial: [[2, 3, "r"]] })];
  assert.deepEqual(partialRules(rows)[0][0], [{ from: 0.25, to: 0.75, trimLeft: false, trimRight: true }]);
});

test("a coefficient's row is kept with its t-statistic's", () => {
  const rows = [row([cell("Small"), cell("0.45")]), row([cell(""), cell("(5.05)")]), row([cell("Big"), cell("0.1")])];
  assert.deepEqual(keptWithNext(rows), [true, false, false]);
});
