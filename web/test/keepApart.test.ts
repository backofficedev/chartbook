// Run with `npm test`. The boxes that come of it are measured in tests/test_a_charts_words_keep_apart_in_a_browser.py.
import assert from "node:assert/strict";
import { test } from "node:test";
import { keepApart, rowsOf } from "../../src/chartbook/keep_apart.js";

const letters = (text: string, size = 10) => (text.length * size) / 10;

test("a long text goes on in rows, a word is broken only where it is wider than one, and no letter is lost", () => {
  assert.deepEqual(rowsOf("one two three four fivefivefivefive six", 9, letters), ["one two", "three", "four", "fivefivef", "ivefive", "six"]);
  assert.deepEqual(rowsOf("Industrial production, percent change from 3 months earlier", 39, letters), ["Industrial production, percent change", "from 3 months earlier"]);
  assert.deepEqual(rowsOf("10-year", 39, letters), ["10-year"]);
  assert.deepEqual(rowsOf("  ", 39, letters), []);
});

test("every name of a legend is there whole, whatever the room, and a narrower drawing never takes less room for its words", () => {
  const wide = (text: string, size: number) => 0.55 * size * text.length;
  for (const names of [["10-year", "2-year"], Array.from({ length: 10 }, (_, i) => `Nominal rate on Treasury securities at constant maturity, number ${i}`)]) {
    let before = 0;
    for (const room of [1200, 900, 576, 320, 200, 90, 10]) {
      const found = keepApart({ title: "The curve", names, units: ["Percent", "index of all that is traded (the year 2015 = 100)"] }, room, wide);
      assert.deepEqual(found.names.map((rows) => rows.join("").replaceAll(" ", "")), names.map((name) => name.replaceAll(" ", "")));
      if (room > 60) assert.ok([...found.title.map((row) => wide(row, 17)), ...found.names.flat().map((row) => wide(row, 12) + 40)].every((one) => one <= room), String(room));
      if (found.units[0].length === 1 && found.units[1].length === 1) assert.ok(wide(found.units.flat().join(""), 12) + 16 <= room, String(room));
      const high = found.high.title + found.high.legend + found.high.units;
      assert.ok(high >= before, `${room}: ${high} after ${before}`);
      before = high;
    }
  }
});

test("a chart without a legend, a title or a unit has no room for them", () => {
  assert.deepEqual(keepApart({}, 500, letters).high, { title: 0, legend: 0, units: 0 });
  assert.equal(keepApart({ names: ["a", "b"] }, 500, letters).high.legend, 29); // one row, as Plotly has it
});
