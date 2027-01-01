import assert from "node:assert/strict";
import { test } from "node:test";
import { addressOf, findPoint, inRows, ticksOf, upright, withAxes, withPoint } from "../src/chartPoint.ts";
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

test("a bar over a name has an address of its words, and is marked by paling the others", () => {
  const bars = { data: [{ type: "bar", x: ["Banks", "Foreign & other", "日本"], y: [1, 2, 3], meta: { series: "y2026" } }, { type: "bar", x: ["Banks"], y: [4], meta: { series: "y2025" } }], layout: { meta: { chartbook: "text" } } };
  assert.equal(addressOf(bars, 0, 1), "y2026/Foreign-other");
  assert.equal(addressOf(bars, 0, 2), undefined);
  const point = findPoint(bars, "y2026/Foreign-other")!;
  assert.deepEqual([point.y, point.x], [2, "Foreign & other"]);
  assert.equal(findPoint(bars, "y2026/"), null);
  const marked = withPoint(bars, point, "#fff");
  assert.deepEqual(marked.data.map((t) => t.marker.opacity), [[0.35, 1, 0.35], [0.35]]);
  assert.equal(bars.data[0].marker, undefined);
});

test("the dot of a point that is read on the right stands by that axis", () => {
  const right = { ...fig(), data: [fig().data[0], { ...fig().data[1], yaxis: "y2" }] };
  assert.equal(withPoint(right, findPoint(right, "dgs2/2026-12-31")!, "#fff").data[2].yaxis, "y2");
  assert.equal("yaxis" in withPoint(right, findPoint(right, "dgs10/2026-12-31")!, "#fff").data[2], false);
});

test("an axis is asked for the ticks that a paper has, and a claim's own limits keep the chart's for its All", () => {
  // As chartbook.textcharts.vertical counts them (tests/test_text_charts.py)
  assert.deepEqual([[0, 7], [-1, 4], [0, 25], [-1, 2], [0, 6.53]].map((ends) => ticksOf(ends as [number, number])), [8, 6, 6, 7, 6]);
  const whole = { ...fig(), layout: { ...fig().layout, yaxis: { range: [0, 7] }, shapes: [{ name: "top", y0: 7, y1: 7 }] } };
  const shown = withAxes(whole, { xaxis: ["2026-12-30", "2026-12-31"], yaxis: [-1, 4] });
  assert.deepEqual([shown.layout.yaxis.range, shown.layout.yaxis.nticks, shown.layout.yaxis.zeroline, shown.layout.shapes[0].y0], [[-1, 4], 6, true, 4]);
  assert.deepEqual(shown.layout.meta.whole.yaxis, [0, 7]);
  assert.equal(withAxes(whole, { yaxis: [0, 6.53] }).layout.shapes[0].visible, false); // ends that are on no tick
  assert.deepEqual(upright("yaxis", [-1, 4]), { "yaxis.range": [-1, 4], "yaxis.nticks": 6, "yaxis.zeroline": true, "shapes[0].y0": 4, "shapes[0].y1": 4, "shapes[0].visible": true });
});

test("a zoom that Plotly writes into the axis it was given does not change the chart's own", () => {
  const own = { ...fig(), layout: { ...fig().layout, yaxis: { range: [0, 7] }, yaxis2: { range: [0, 14] } } };
  const given = themeFigure(own, false, { ink: "#000000", ink2: "#333333", ink3: "#666666", line: "#dddddd", lineStrong: "#aaaaaa", surface: "#ffffff", series: Array(8).fill("#123456") });
  for (const axis of ["yaxis", "yaxis2"]) given.layout[axis].range[0] = 3;
  const told = upright("yaxis", own.layout.yaxis.range as [number, number]);
  (told["yaxis.range"] as number[])[0] = 3;
  assert.deepEqual([own.layout.yaxis.range, own.layout.yaxis2.range], [[0, 7], [0, 14]]);
});

test("the unit over an axis has room where no legend makes it", () => {
  const unit = { annotations: [{ name: "unit of yaxis", text: "Percent" }] };
  const palette = { ink: "#000000", ink2: "#333333", ink3: "#666666", line: "#dddddd", lineStrong: "#aaaaaa", surface: "#ffffff", series: Array(8).fill("#123456") };
  const room = (showlegend: boolean) => themeFigure({ ...fig(), layout: { ...fig().layout, ...unit, showlegend } }, false, palette).layout.margin.t;
  assert.deepEqual([room(false), room(true)], [28, 8]);
});

test("a log axis is shown with its own ticks, and goes back to those it had; what is shaded stays", () => {
  const top = { name: "top", type: "line", y0: 1000, y1: 1000, visible: true };
  const band = { name: "Recession", type: "rect", yref: "paper", x0: "2020-02-01", x1: "2020-05-01", y0: 0, y1: 1 };
  const log = { data: [], layout: { meta: { chartbook: "text" }, yaxis: { type: "log", range: [0, 3], tickvals: [1, 10, 100, 1000] }, shapes: [top, band] } } as any;
  const part = withAxes(log, { yaxis: [5, 200], yticks: [5, 10, 20, 50, 100, 200] }).layout;
  assert.deepEqual(part.yaxis.range, [Math.log10(5), Math.log10(200)]);
  assert.deepEqual(part.yaxis.tickvals, [5, 10, 20, 50, 100, 200]);
  assert.deepEqual([part.shapes[0].y0, part.shapes[0].visible], [200, true]);
  assert.deepEqual(part.shapes[1], band);
  assert.deepEqual(part.meta.whole.yticks, [1, 10, 100, 1000]);
  assert.equal(withAxes(log, { yaxis: [3, 300], yticks: [5, 10] }).layout.shapes[0].visible, false);
  assert.deepEqual(upright("yaxis", [0, 3], [1, 10, 100, 1000]), { "yaxis.range": [0, 3], "yaxis.tickvals": [1, 10, 100, 1000], "shapes[0].y0": 1000, "shapes[0].y1": 1000, "shapes[0].visible": true });
});

test("a long name goes on in a second row, and no word is cut", () => {
  assert.deepEqual(inRows("Industrial production, percent change from 3 months earlier, annual rate", 39), ["Industrial production, percent change", "from 3 months earlier, annual rate"]);
  assert.deepEqual(inRows("10-year", 39), ["10-year"]);
  assert.deepEqual(inRows("Donaudampfschifffahrt", 5), ["Donaudampfschifffahrt"]);
});
