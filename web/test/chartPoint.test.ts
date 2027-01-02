import assert from "node:assert/strict";
import { test } from "node:test";
import { addressOf, clipRects, findPoint, formatMs, hiddenBands, inRows, isoMs, shadeRelayout, ticksOf, unitWords, upright, withAxes, withHidden, withPoint, withWordsUnderThePointer } from "../src/chartPoint.ts";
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

test("the dots of a line's lone points are in its colour, take none of their own and have no address", () => {
  const palette = { ink: "#fff", ink2: "#ccc", ink3: "#999", line: "#333", lineStrong: "#555", surface: "#111110", series: ["#aaa111", "#bbb222", "#ccc333"] };
  const dots = { type: "scatter", mode: "markers", name: "10-year", x: ["2026-12-31"], y: [4.18], marker: { size: 6, color: "#2a78d6" }, showlegend: false, meta: { dots_of: "dgs10" } };
  const own = { ...fig(), data: [...fig().data, dots] };
  const drawn = themeFigure(own, false, palette);
  assert.deepEqual(drawn.data.map((t) => t.line?.color), ["#aaa111", "#bbb222", undefined]);
  assert.deepEqual([drawn.data[2].marker.color, drawn.data[2].marker.size, drawn.data[2].showlegend], ["#aaa111", 6, false]);
  assert.equal(addressOf(own, 2, 0), undefined);
  assert.equal(findPoint(own, "dgs10/2026-12-31")!.trace, 0);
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
  // A line beside bars of months goes through the middle of them, and the dot with it
  const beside = { ...right, data: right.data.map((t: any) => ({ ...t, xperiod: "M1", xperiodalignment: "middle" })) };
  const dot = withPoint(beside, findPoint(beside, "dgs2/2026-12-31")!, "#fff").data[2];
  assert.deepEqual([dot.xperiod, dot.xperiodalignment], ["M1", "middle"]);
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

test("a log axis keeps its ticks, clips vertical and horizontal shade bands in linear space, and drops ghost legends", () => {
  const top = { name: "top", type: "line", y0: 1000, y1: 1000, visible: true };
  const recOut = { name: "Recession", type: "rect", xref: "x", x0: "2019-01-01", x1: "2019-06-01", yref: "paper", y0: 0, y1: 1, showlegend: true, legendgroup: "shade-0", meta: { shade: 0 } };
  const recIn = { name: "Recession", type: "rect", xref: "x", x0: "2020-02-01", x1: "2020-05-01", yref: "paper", y0: 0, y1: 1, showlegend: false, legendgroup: "shade-0", meta: { shade: 0 } };
  const target = { name: "Target", type: "rect", xref: "paper", x0: 0, x1: 1, yref: "y", y0: 20, y1: 500, showlegend: true, legendgroup: "shade-1", meta: { shade: 1 } };
  const log = {
    data: [{ type: "scatter", name: "GDP", x: ["2019-01-01", "2021-01-01"], y: [10, 500], meta: { series: "gdp" } }],
    layout: { meta: { chartbook: "text", trace_legend: false }, showlegend: true, xaxis: { type: "date" }, yaxis: { type: "log", range: [0, 3], tickvals: [1, 10, 100, 1000] }, shapes: [top, recOut, recIn, target] },
  } as any;

  // Zoom overlapping recIn and partially overlapping target (5..200 linear)
  const part = withAxes(log, { xaxis: ["2020-03-01", "2020-12-01"], yaxis: [5, 200], yticks: [5, 10, 20, 50, 100, 200] }).layout;
  assert.deepEqual(part.yaxis.range, [Math.log10(5), Math.log10(200)]);
  assert.deepEqual(part.yaxis.tickvals, [5, 10, 20, 50, 100, 200]);
  assert.deepEqual([part.shapes[0].y0, part.shapes[0].visible], [200, true]);
  assert.equal(part.shapes.length, 3); // top + recIn clipped + target clipped
  assert.deepEqual([part.shapes[1].x0, part.shapes[1].x1, part.shapes[1].showlegend], ["2020-03-01", "2020-05-01", true]);
  assert.deepEqual([part.shapes[2].y0, part.shapes[2].y1, part.shapes[2].showlegend], [20, 200, true]);
  assert.equal(part.showlegend, true);
  assert.deepEqual(part.meta.whole.yticks, [1, 10, 100, 1000]);
  assert.equal(part.meta.whole.shapes.length, 4);

  // Zoom completely outside all shaded bands suppresses ghost legend on a single-line chart
  const empty = withAxes(log, { xaxis: ["2020-08-01", "2020-12-01"], yaxis: [1, 10], yticks: [1, 2, 5, 10] }).layout;
  assert.equal(empty.shapes.length, 1); // only top line
  assert.equal(empty.showlegend, false);

  assert.deepEqual(upright("yaxis", [0, 3], [1, 10, 100, 1000]), { "yaxis.range": [0, 3], "yaxis.tickvals": [1, 10, 100, 1000], "shapes[0].y0": 1000, "shapes[0].y1": 1000, "shapes[0].visible": true });
});

test("two distinct shade bands keep distinct colours in light and dark themes", () => {
  const palette = { ink: "#fff", ink2: "#ccc", ink3: "#999", line: "#333", lineStrong: "#555", surface: "#111110", series: Array(8).fill("#aaa"), shades: ["#94a3b8", "#d4a373"] as [string, string] };
  const f = {
    ...fig(),
    layout: {
      ...fig().layout,
      shapes: [
        { name: "top", type: "line", y0: 5, y1: 5 },
        { name: "A", type: "rect", meta: { shade: 0 } },
        { name: "B", type: "rect", meta: { shade: 1 } },
      ],
    },
  };
  const themed = themeFigure(f, false, palette);
  assert.equal(themed.layout.shapes[1].fillcolor, "#94a3b8");
  assert.equal(themed.layout.shapes[2].fillcolor, "#d4a373");
});

test("a long name goes on in a second row, and no word is cut", () => {
  assert.deepEqual(inRows("Industrial production, percent change from 3 months earlier", 39), ["Industrial production, percent change", "from 3 months earlier"]);
  assert.deepEqual(inRows("10-year", 39), ["10-year"]);
  assert.deepEqual(inRows("Donaudampfschifffahrt", 5), ["Donaudampfschifffahrt"]);
});

test("clipRects handles space-separated timestamps, midnight dates, and invalid bounds safely", () => {
  const spaced = { name: "Event", type: "rect", xref: "x", x0: "2020-02-01 09:30:00", x1: "2020-02-03 16:00:00", yref: "paper", y0: 0, y1: 1, showlegend: true, legendgroup: "shade-0" };
  const bad = { name: "Bad", type: "rect", xref: "x", x0: "not-a-date", x1: "2020-02-03", yref: "paper", y0: 0, y1: 1, showlegend: true, legendgroup: "shade-1" };
  const out = clipRects([spaced, bad], ["2020-02-02 00:00:00", "2020-02-04 00:00:00"], undefined, "date");
  assert.equal(out.length, 1);
  assert.deepEqual([out[0].x0, out[0].x1], ["2020-02-02T00:00:00", "2020-02-03T16:00:00"]);

  // Midnight-only bounds stay clean YYYY-MM-DD
  const daily = { name: "Rec", type: "rect", xref: "x", x0: "2020-02-01", x1: "2020-04-30", yref: "paper", y0: 0, y1: 1, showlegend: true, legendgroup: "shade-0" };
  const dOut = clipRects([daily], ["2020-03-01T00:00:00", "2020-08-01T00:00:00"], undefined, "date");
  assert.deepEqual([dOut[0].x0, dOut[0].x1], ["2020-03-01", "2020-04-30"]);

  // Non-finite numeric bounds are skipped without crashing
  const nanRect = { name: "BadY", type: "rect", xref: "paper", x0: 0, x1: 1, yref: "y", y0: "nope", y1: 5, showlegend: true, legendgroup: "shade-0" };
  assert.deepEqual(clipRects([nanRect], undefined, [0, 10], "linear"), []);
});

test("shadeRelayout clips and restores shading on normal chart pages (without meta.whole) and updates margin.t via themeFigure", () => {
  const palette = { ink: "#000", ink2: "#333", ink3: "#666", line: "#ddd", lineStrong: "#aaa", surface: "#fff", series: Array(8).fill("#123456"), shades: ["#94a3b8", "#d4a373"] as [string, string] };
  const top = { name: "top", type: "line", y0: 5, y1: 5, visible: true };
  const rec = { name: "Recession", type: "rect", xref: "x", x0: "2020-02-01", x1: "2020-04-30", yref: "paper", y0: 0, y1: 1, showlegend: true, legendgroup: "shade-0", meta: { shade: 0 } };
  const normalChart = {
    data: [{ type: "scatter", name: "Rate", x: ["2020-01-01", "2022-01-01"], y: [1, 4], meta: { series: "rate" } }],
    layout: {
      meta: { chartbook: "text", trace_legend: false },
      showlegend: true,
      annotations: [{ name: "unit of yaxis", text: "Percent" }],
      xaxis: { type: "date" },
      yaxis: { range: [0, 5] },
      shapes: [top, rec],
    },
  } as any;

  // Clicking 1Y on a normal chart page (no meta.whole) drops Recession and keeps the legend, and its room over the chart
  const oneYear = shadeRelayout(normalChart, ["2021-01-01", "2022-01-01"])!;
  assert.equal(oneYear.shapes.length, 1);
  assert.equal(oneYear.showlegend, true); // it opened with a legend, which names its line: without it the drawing would move up
  const themed1Y = themeFigure({ ...normalChart, layout: { ...normalChart.layout, ...oneYear } }, false, palette);
  assert.equal(themed1Y.layout.margin.t, 8);

  // Clicking "All" restores Recession
  const backAll = shadeRelayout(normalChart)!;
  assert.equal(backAll.shapes.length, 2);
  assert.equal(backAll.showlegend, true);
  const themedAll = themeFigure({ ...normalChart, layout: { ...normalChart.layout, ...backAll } }, false, palette);
  assert.equal(themedAll.layout.margin.t, 8);
});

test("under the pointer a value has its unit, and digits that say something", () => {
  const chart = (y: unknown[], unit: string, words: string, more: object = {}) =>
    ({ data: [{ type: "scatter", x: y.map((_, i) => `202${i}-01-01`), y, meta: { series: "a", unit }, ...more }], layout: { meta: { chartbook: "text" }, annotations: [{ name: "unit of yaxis", text: words }] } }) as any;
  const said = (...of: Parameters<typeof chart>) => {
    const t = withWordsUnderThePointer(chart(...of)).data[0];
    return [t.hovertemplate, t.yhoverformat];
  };
  assert.deepEqual(said([0.595324485325, null, 1.2], "pp", "Percentage points"), ["%{y} percentage points", ",.5~r"]);
  assert.deepEqual(said([4.18, 5.33, 0.1 + 0.2], "pct", "Percent"), ["%{y} percent", undefined]);
  assert.deepEqual(said([31442.48366013072], "USD:B", "Billions of USD"), ["%{y} billions of USD", ",.5~r"]);
  assert.deepEqual(said([1234567.8901234], "USD:B", "Billions of USD"), ["%{y} billions of USD", ",.7~r"]);
  assert.deepEqual(said([1.485895664], "pct", "Percent", { yhoverformat: ",.6~r", hovertemplate: "%{x}: %{y}" }), ["%{x}: %{y} percent", ",.6~r"]);
  const script = { data: [{ y: [0.595324485325] }], layout: {} } as any;
  assert.equal(withWordsUnderThePointer(script), script);
  const dots = { mode: "markers", y: [1], meta: { dots_of: "a" }, hoverinfo: "skip" };
  const both = chart([1], "pct", "Percent");
  assert.equal(withWordsUnderThePointer({ ...both, data: [...both.data, dots] }).data[1], dots);
});

test("the dot on a point hides with its line: they are one group of the legend", () => {
  const fig = { data: [{ type: "scatter", x: ["2020-01-01"], y: [1], meta: { series: "a" }, line: { color: "#123456" } }, { type: "scatter", x: ["2020-01-01"], y: [2], meta: { series: "b" } }], layout: { meta: { chartbook: "text" } } } as any;
  const drawn = withPoint(fig, findPoint(fig, "a/2020-01-01")!, "#fff");
  assert.deepEqual(drawn.data.map((t: any) => t.legendgroup), ["a", undefined, "a"]);
});

test("clipRects and withAxes expand pre-clipped horizontal y bands via meta.raw_y when y_range widens", () => {
  const top = { name: "top", type: "line", y0: 3, y1: 3, visible: true };
  const band = { name: "Target", type: "rect", xref: "paper", x0: 0, x1: 1, yref: "y", y0: 2.1, y1: 2.5, showlegend: true, legendgroup: "shade-0", meta: { shade: 0, raw_y: [1.5, 2.5] } };
  const chart = {
    data: [{ type: "scatter", name: "Rate", x: ["2020-01-01", "2020-06-01"], y: [2.1, 2.8], meta: { series: "rate" } }],
    layout: { meta: { chartbook: "text", trace_legend: false }, showlegend: true, xaxis: { type: "date" }, yaxis: { range: [2, 3] }, shapes: [top, band] },
  } as any;

  const widened = withAxes(chart, { yaxis: [0, 4] });
  const rect = widened.layout.shapes.find((s: any) => s.type === "rect");
  assert.deepEqual([rect.y0, rect.y1], [1.5, 2.5]);
});

test("a vertical band that the data cut off goes on past them where a claim does, and a hidden one is seen there", () => {
  const top = { name: "top", type: "line", y0: 3, y1: 3, visible: true };
  const of = (x0: string, x1: string, raw_x: unknown[], visible?: boolean) => ({
    data: [{ type: "scatter", name: "Rate", x: ["2020-01-01", "2020-06-01"], y: [2.1, 2.8], meta: { series: "rate" } }],
    layout: { meta: { chartbook: "text", trace_legend: false }, showlegend: visible !== false, xaxis: { type: "date" }, yaxis: { range: [2, 3] }, shapes: [top, { name: "B", type: "rect", xref: "x", x0, x1, yref: "paper", y0: 0, y1: 1, visible, showlegend: visible !== false, legendgroup: "shade-0", meta: { shade: 0, raw_x, labeled: true } }] },
  }) as any;
  const seen = (fig: any) => withAxes(fig, { xaxis: ["2019-01-01", "2021-12-31"] }).layout.shapes.filter((s: any) => s.type === "rect").map((s: any) => [s.x0, s.x1, s.visible, s.showlegend]);
  assert.deepEqual(seen(of("2020-03-01", "2020-06-01", ["2020-03-01", "2021-06-30"])), [["2020-03-01", "2021-06-30", true, true]]);
  assert.deepEqual(seen(of("2020-03-01", "2020-06-01", ["2020-03-01", null])), [["2020-03-01", "2021-12-31", true, true]]);
  assert.deepEqual(seen(of("2020-01-01", "2020-03-31", [null, "2020-03-31"])), [["2019-01-01", "2020-03-31", true, true]]);
  assert.deepEqual(seen(of("2020-09-01", "2021-06-30", ["2020-09-01", "2021-06-30"], false)), [["2020-09-01", "2021-06-30", true, true]]);
  // and it stays hidden where only the values are limited
  assert.deepEqual(withAxes(of("2020-09-01", "2021-06-30", ["2020-09-01", "2021-06-30"], false), { yaxis: [0, 4] }).layout.shapes.filter((s: any) => s.type === "rect"), []);
});

test("shadeRelayout with useWholeTop=false preserves active shown_by top line and clips against active yEnds", () => {
  const wholeTop = { name: "top", type: "line", y0: 10, y1: 10, visible: true };
  const activeTop = { name: "top", type: "line", y0: 4, y1: 4, visible: true };
  const highBand = { name: "High", type: "rect", xref: "paper", x0: 0, x1: 1, yref: "y", y0: 5, y1: 8, showlegend: true, legendgroup: "shade-0", meta: { shade: 0, raw_y: [5, 8], labeled: true } };
  const shownByFig = {
    data: [{ type: "scatter", name: "Rate", x: ["2020-01-01", "2022-01-01"], y: [2, 9], meta: { series: "rate" } }],
    layout: {
      meta: {
        chartbook: "text",
        trace_legend: false,
        whole: { yaxis: [0, 10], shapes: [wholeTop, highBand], showlegend: true },
      },
      showlegend: false,
      xaxis: { type: "date", range: ["2020-01-01", "2021-01-01"] },
      yaxis: { range: [2, 4] },
      shapes: [activeTop],
    },
  } as any;

  const patch = shadeRelayout(shownByFig, ["2020-01-01", "2021-01-01"], [2, 4], false)!;
  assert.equal(patch.shapes.length, 1);
  assert.equal(patch.shapes[0].y0, 4); // active top line preserved, NOT overwritten with whole y0=10!
  assert.equal(patch.showlegend, false); // highBand [5, 8] stays excluded!
});

test("clipRects unhides an off-auto-range horizontal y shade band when y_range widens to include it", () => {
  const top = { name: "top", type: "line", y0: 4.5, y1: 4.5, visible: true };
  const hiddenBand = { name: "Target", type: "rect", xref: "paper", x0: 0, x1: 1, yref: "y", y0: 1.5, y1: 2.5, visible: false, showlegend: false, legendgroup: "shade-0", meta: { shade: 0, raw_y: [1.5, 2.5], labeled: true } };
  const chart = {
    data: [{ type: "scatter", name: "Rate", x: ["2020-01-01", "2020-06-01"], y: [3.2, 4.1], meta: { series: "rate" } }],
    layout: { meta: { chartbook: "text", trace_legend: false }, showlegend: false, xaxis: { type: "date" }, yaxis: { range: [3, 4.5] }, shapes: [top, hiddenBand] },
  } as any;

  const widened = withAxes(chart, { yaxis: [0, 5] });
  const rect = widened.layout.shapes.find((s: any) => s.type === "rect");
  assert.equal(rect.visible, true);
  assert.equal(rect.showlegend, true);
  assert.deepEqual([rect.y0, rect.y1], [1.5, 2.5]);
  assert.equal(widened.layout.showlegend, true);
});

test("isoMs and formatMs handle naive datetimes in UTC without local-timezone drift", () => {
  const ms = isoMs("2024-06-15T09:30:00");
  assert.equal(ms, Date.UTC(2024, 5, 15, 9, 30, 0));
  assert.equal(formatMs(ms, true), "2024-06-15T09:30:00");
  assert.equal(formatMs(isoMs("2024-06-15"), false), "2024-06-15");
});

test("shadeRelayout ignores script-drawn Plotly charts and clipRects keeps hidden rects hidden without yEnds", () => {
  const scriptFig = {
    data: [{ type: "scatter", name: "Author series", x: ["2024-01-01", "2024-12-31"], y: [1, 2] }],
    layout: {
      showlegend: true,
      shapes: [{ type: "rect", xref: "x", x0: "2024-06-01", x1: "2024-09-01", yref: "paper", y0: 0, y1: 1 }],
    },
  } as any;
  assert.equal(shadeRelayout(scriptFig, ["2024-01-01", "2024-12-31"]), null);

  // Hidden off-range rect stays hidden if yEnds is undefined
  const hidden = { name: "Target", type: "rect", xref: "paper", x0: 0, x1: 1, yref: "y", y0: 1, y1: 2, visible: false, showlegend: false, legendgroup: "shade-0", meta: { raw_y: [1, 2], labeled: true } };
  assert.deepEqual(clipRects([hidden], ["2024-01-01", "2024-12-31"], undefined, "date"), []);
});

test("a band that the legend hides stays hidden, out of view and back in it", () => {
  const [a, b] = [{ type: "rect", legendgroup: "shade-0" }, { type: "rect", legendgroup: "shade-1" }];
  const line = { type: "line" };
  const hidden = hiddenBands([line, { ...a, visible: "legendonly" }, { ...b, visible: true }]);
  assert.deepEqual([...hidden], ["shade-0"]);
  assert.deepEqual([...hiddenBands([line, b], hidden)], ["shade-0"]); // a range leaves the band out
  assert.deepEqual(withHidden([line, a, b], hidden), [line, { ...a, visible: "legendonly" }, b]);
  assert.deepEqual([...hiddenBands([line, { ...a, visible: true }, b], hidden)], []); // and shown again by a click
  assert.deepEqual([...hiddenBands(undefined, hidden)], ["shade-0"]);
});

test("a point's value is in the words that its axis has, and in its own unit where the axis has two", () => {
  const drawn = (units: string[], words: string, axes: string[] = []) => ({ data: units.map((unit, i) => ({ meta: { unit }, ...(axes[i] && { yaxis: axes[i] }) })), layout: { annotations: [{ name: "unit of yaxis", text: words }, { name: "unit of yaxis2", text: "Percent" }] } });
  assert.equal(unitWords(drawn(["USD:B"], "Billions of USD"), 0), "billions of USD");
  assert.equal(unitWords(drawn(["USD"], "USD"), 0), "USD");
  assert.equal(unitWords(drawn(["pct", "pp"], "Percent"), 1), "pp");
  assert.equal(unitWords(drawn(["USD:B", "pct"], "Billions of USD", ["", "y2"]), 1), "percent");
  // The dots on a line's lone points are of that line, and no second unit
  const dotted = drawn(["USD:B"], "Billions of USD");
  dotted.data.push({ type: "scatter", mode: "markers", meta: { dots_of: "a" } } as any);
  assert.equal(unitWords(dotted, 0), "billions of USD");
  assert.equal(unitWords({ data: [{}], layout: {} }, 0), "");
  assert.equal(unitWords({ data: [{ meta: { unit: "bps" } }], layout: {} }, 0), "bps");
});
