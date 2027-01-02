// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { pictureName, rowsOf } from "../src/picture.ts";

test("a picture's file has the chart's title for its name, without what a system takes for more than a name", () => {
  assert.equal(pictureName("Federal Funds Rate"), "Federal Funds Rate.png");
  assert.equal(pictureName('Rates: 10Y/2Y "spread" <US>?\n'), "Rates 10Y 2Y spread US.png");
  assert.equal(pictureName("../../.ssh"), "ssh.png");
  assert.equal(pictureName("Inflación & crecimiento"), "Inflación & crecimiento.png");
  assert.equal(pictureName("a\u202egnp.exe"), "a gnp.exe.png");
  assert.equal(pictureName("x".repeat(300)).length, 104);
  for (const none of ["", "...", undefined]) assert.equal(pictureName(none), "chart.png");
});

test("a long note goes on in rows, and no word is lost", () => {
  const rows = rowsOf("one two three four fivefivefivefive six", 9, (row) => row.length);
  assert.deepEqual(rows, ["one two", "three", "four", "fivefivefivefive", "six"]);
});
