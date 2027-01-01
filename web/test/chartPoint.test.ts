import assert from "node:assert/strict";
import { test } from "node:test";
import { addressOf, findPoint, withPoint } from "../src/chartPoint.ts";
import { themeFigure } from "../src/plotTheme.ts";

const fig = () => ({
  data: [
    { type: "scatter", name: "10-year", x: ["2026-12-30", "2026-12-31"], y: [4.1, 4.18], line: { color: "#2a78d6", width: 2 }, meta: { series: "dgs10", unit: "pct" } },
    { type: "scatter", name: "2-year", x: ["2026-12-30", "2026-12-31"], y: [null, 3.5], line: { color: "#eb6834", width: 2 }, meta: { series: "dgs2" } },
  ],
  layout: { meta: { chartbook: "text" } },
});

test("an address names one point, and a point gives its address back", () => {
  const point = findPoint(fig(), "dgs10/2026-12-31")!;
  assert.deepEqual([point.y, point.name, point.unit], [4.18, "10-year", "pct"]);
  assert.equal(addressOf(fig(), point.trace, point.index), "dgs10/2026-12-31");
});

test("a time has no colon in an address, which takes none", () => {
  const timed = { data: [{ x: ["2026-12-31T09:30:00"], y: [1], meta: { series: "a" } }], layout: { meta: { chartbook: "text" } } };
  assert.equal(addressOf(timed, 0, 0), "a/2026-12-31T09-30-00");
  assert.equal(findPoint(timed, "a/2026-12-31T09-30-00")?.y, 1);
});

test("nothing is found where the chart has no value, no such line, or was drawn by a script", () => {
  for (const address of ["dgs2/2026-12-30", "dgs10/2020-01-01", "dgs30/2026-12-31", "dgs10", ""]) assert.equal(findPoint(fig(), address), null, address);
  assert.equal(addressOf(fig(), 1, 0), undefined);
  assert.equal(addressOf(fig(), 2, 0), undefined); // the dot itself
  assert.equal(findPoint({ ...fig(), layout: {} }, "dgs10/2026-12-31"), null);
});

test("the lines of a chart ChartBook drew take the site's colours, in the dark too, and the dot its line's", () => {
  const palette = { ink: "#fff", ink2: "#ccc", ink3: "#999", line: "#333", lineStrong: "#555", surface: "#111110", series: ["#aaa111", "#bbb222", "#ccc333"] };
  const drawn = themeFigure(fig(), false, palette);
  assert.deepEqual(drawn.data.map((t) => t.line.color), ["#aaa111", "#bbb222"]);
  const marked = withPoint(drawn, findPoint(fig(), "dgs2/2026-12-31")!, palette.surface);
  assert.equal(marked.data[2].marker.color, "#bbb222");
  assert.equal(drawn.data.length, 2);
});
