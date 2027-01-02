import assert from "node:assert/strict";
import { test } from "node:test";
import { labelShift, yearsWithRoom, yearTicks } from "../src/coverage.ts";

test("a year is written at its 1 January, not at its place in the list of years", () => {
  const ticks = yearTicks("2015-12-01", "2018-01-01");
  assert.deepEqual(ticks.map((t) => t.year), [2016, 2017, 2018]);
  assert.ok(Math.abs(ticks[0].at - 31 / 762) < 1e-9, "a month in, where the list of years had it a third of the way");
  assert.equal(ticks[2].at, 1);
});

test("no label is outside the bars, and many years are written in steps", () => {
  for (const [from, to] of [["1926-07-01", "2024-12-31"], ["1990-01-31", "2026-11-30"], ["2015-01-02", "2026-11-30"], ["2020-02-01", "2020-05-01"]]) {
    const ticks = yearTicks(from, to);
    assert.ok(ticks.length >= 1 && ticks.length <= 9, `${from} ${ticks.length}`);
    assert.ok(ticks.every((t) => t.at >= 0 && t.at <= 1));
  }
  assert.deepEqual(yearTicks("2020-02-01", "2020-05-01"), [{ year: 2020, at: 0 }], "a span with no 1 January has the year it is in");
  assert.deepEqual(yearTicks("x", "2020-01-01"), []);
});

test("no two years are written over each other, however narrow the bars are", () => {
  for (const [from, to] of [["2019-01-01", "2026-12-31"], ["2020-02-01", "2026-06-01"], ["1926-07-01", "2024-12-31"], ["2015-12-01", "2018-01-01"]])
    for (const width of [40, 106, 160, 300, 700]) {
      const ticks = yearsWithRoom(yearTicks(from, to), width);
      assert.ok(ticks.length >= 1);
      const left = ticks.map((t) => t.at * width - labelShift(t.at) * 26);
      left.slice(1).forEach((at, i) => assert.ok(at - left[i] > 26, `${from} ${width}: ${ticks.map((t) => t.year)}`));
    }
  assert.equal(yearsWithRoom(yearTicks("2019-01-01", "2026-12-31"), 700).length, yearTicks("2019-01-01", "2026-12-31").length);
});
