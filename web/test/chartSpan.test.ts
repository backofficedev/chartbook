import assert from "node:assert/strict";
import { test } from "node:test";
import { isoMs } from "../src/chartPoint.ts";
import { lastYears, spansOf, standsAt } from "../src/chartSpan.ts";

const DAY = 86_400_000;
const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10);
/** Dates so many months apart, on that day of the month or its last, through the newest one. */
const every = (months: number, count: number, day: number | "last") =>
  Array.from({ length: count }, (_, i) => {
    const month = 2026 * 12 + 9 - (9 % months) - (count - 1 - i) * months;
    return iso(Date.UTC(Math.floor(month / 12), (month % 12) + (day === "last" ? 1 : 0), day === "last" ? 0 : day));
  });
const DATES: Record<string, { x: string[]; months?: number }> = {
  days: { x: Array.from({ length: 3000 }, (_, i) => iso(Date.UTC(2026, 11, 31) - (2999 - i) * DAY)) },
  weeks: { x: Array.from({ length: 700 }, (_, i) => iso(Date.UTC(2026, 11, 30) - (699 - i) * 7 * DAY)) },
  "months, first day": { x: every(1, 150, 1), months: 1 },
  "months, last day": { x: every(1, 150, "last"), months: 1 },
  "quarters, first day": { x: every(3, 60, 1), months: 3 },
  "quarters, last day": { x: every(3, 60, "last"), months: 3 },
  years: { x: every(12, 30, 1), months: 12 },
  "a few years": { x: every(3, 9, 1), months: 3 },
};
const trace = (type: string, x: unknown[], more = {}) => ({ type, x, y: x.map(() => 1), ...more });
/** What ChartBook draws (chartbook.textcharts): a bar of a month, a quarter or a year over the whole of it; and what Plotly makes of plain dates. */
const KINDS: Record<string, (d: { x: string[]; months?: number }) => any[]> = {
  lines: ({ x }) => [trace("scatter", x)],
  "plain bars": ({ x }) => [trace("bar", x)],
  "whole bars": ({ x, months }) => [trace("bar", x, months && { xperiod: `M${months}`, xperiodalignment: "middle" })],
  "whole bars and a line": ({ x, months }) => [trace("bar", x, months && { xperiod: `M${months}`, xperiodalignment: "middle" }), trace("scatter", x, { yaxis: "y2", ...(months && { xperiod: `M${months}`, xperiodalignment: "middle" }) })],
};

const halfAGap = (all: string[]) => Math.min(...all.slice(1).map((one, i) => isoMs(one) - isoMs(all[i]))) / 2;
/** The bar of one of a span of months, or the point of a line, from its left to its right. */
function edges(kind: string, x: string, half: number, months?: number): [number, number] {
  const at = isoMs(x);
  if (kind === "lines") return [at, at];
  if (kind === "plain bars" || !months) return [at - half, at + half];
  const first = Math.floor((new Date(at).getUTCFullYear() * 12 + new Date(at).getUTCMonth()) / months) * months;
  return [Date.UTC(Math.floor(first / 12), first % 12), Date.UTC(Math.floor((first + months) / 12), (first + months) % 12)];
}

for (const [kind, drawn] of Object.entries(KINDS))
  for (const [step, dates] of Object.entries(DATES))
    test(`1Y, 5Y and 10Y of ${kind} over ${step}: the newest is whole, none is cut, and no room is empty`, () => {
      const half = halfAGap(dates.x);
      const marks = dates.x.map((x) => edges(kind, x, half, dates.months));
      for (const years of [1, 5, 10]) {
        const ends = lastYears({ data: drawn(dates), layout: {} }, years);
        assert.ok(ends, `${years}`);
        const [from, to] = ends.map(isoMs);
        assert.equal(to, marks.at(-1)![1], "it ends where the newest one does");
        assert.ok(from >= marks[0][0], "it begins no earlier than the data");
        for (const [left, right] of marks) assert.ok(right <= from || left >= from, `${iso(left)} to ${iso(right)} is cut at ${ends[0]}`);
        const shown = marks.filter(([left]) => left >= from).length;
        const wanted = kind === "lines" || !dates.months ? marks.filter(([left]) => left >= to - years * 365 * DAY).length : Math.min(dates.x.length, (years * 12) / dates.months);
        assert.ok(shown >= wanted, `${shown} of ${wanted} in ${years}`);
      }
    });

test("a number of years is offered only where it shows less than the whole", () => {
  const offered = (...data: any[]) => spansOf({ data, layout: {} }, [1, 5, 10].map((years) => ({ years }))).map((r) => r.years);
  const daily = (count: number) => Array.from({ length: count }, (_, i) => iso(Date.UTC(2026, 11, 31) - (count - 1 - i) * DAY));
  for (const type of ["scatter", "bar"]) {
    const of = (x: string[]) => offered(trace(type, x));
    assert.deepEqual(of(daily(60)), []);
    assert.deepEqual(of(["2026-01-05T09:30:00", "2026-01-05T09:35:00", "2026-01-05T16:00:00"]), []);
    assert.deepEqual(of(["2026-01-05"]), []);
    assert.deepEqual(of(daily(365)), []);
    assert.deepEqual(of(daily(400)), [1]);
    assert.deepEqual(of(daily(365 * 8)), [1, 5]);
    assert.deepEqual(of(daily(365 * 12)), [1, 5, 10]);
  }
  assert.deepEqual(offered(trace("bar", every(12, 10, 1), { xperiod: "M12", xperiodalignment: "middle" })), [1, 5]);
  assert.deepEqual(offered(trace("bar", every(12, 11, 1), { xperiod: "M12", xperiodalignment: "middle" })), [1, 5, 10]);
  assert.deepEqual(offered(trace("scatter", daily(60)), trace("scatter", daily(700))), [1], "the longest of its lines decides");
  for (const none of [[], [trace("scatter", ["x", null])], [{ type: "pie" }]]) assert.deepEqual(offered(...none), []);
});

test("a year back from the end of February is the end of February", () => {
  const ends = (x: string[]) => lastYears({ data: [trace("scatter", x)], layout: {} }, 1);
  assert.deepEqual(ends(["2022-01-31", "2023-02-28", "2024-02-29"]), ["2023-02-28", "2024-02-29"]);
});

test("the newest date is found wherever it stands, and a date that is not read counts for nothing", () => {
  const ends = (...data: any[]) => lastYears({ data, layout: {} }, 1);
  assert.deepEqual(ends(trace("scatter", ["2026-06-01", null, "2020-01-01"]), trace("scatter", ["2026-09-01", "2019-01-01"])), ["2025-09-01", "2026-09-01"]);
  assert.deepEqual(ends(trace("scatter", ["2024-01", "2026-03"])), ["2025-03-01", "2026-03-01"]);
  for (const none of [[], [trace("scatter", [])], [trace("scatter", ["x"])], [trace("scatter", ["2026-01-01"])], [{ type: "pie" }]]) assert.equal(ends(...none), undefined);
});

test("a point of a line beside bars stands in the middle of its month, and any other at its date", () => {
  assert.equal(standsAt({ xperiod: "M12", xperiodalignment: "middle" }, "2025-12-31"), "2025-07-02T12:00:00");
  assert.equal(standsAt({}, "2025-12-31"), "2025-12-31");
  assert.equal(standsAt(undefined, 2.5), 2.5);
});
