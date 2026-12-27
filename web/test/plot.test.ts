// Run with `npm test`.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { plainTitle, themeFigure } from "../src/plotTheme.ts";

const PALETTE = {
  ink: "#0a0a0a",
  ink2: "#525252",
  ink3: "#808080",
  line: "#e5e5e5",
  lineStrong: "#d4d4d4",
  surface: "#ffffff",
  series: ["#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f"],
};

test("modebar background stays transparent when paper_bgcolor is transparent", () => {
  const themedDefault = themeFigure(
    { data: [{ x: ["2025-01-01"], y: [2.5], type: "scatter" }], layout: {} },
    false,
    PALETTE,
  );
  assert.equal(themedDefault.layout.paper_bgcolor, "rgba(0,0,0,0)");
  assert.equal(themedDefault.layout.modebar.bgcolor, "rgba(0,0,0,0)");
  assert.equal(themedDefault.layout.modebar.color, PALETTE.ink3);
  assert.equal(themedDefault.layout.modebar.activecolor, PALETTE.ink);

  const themedOverride = themeFigure(
    {
      data: [{ x: ["2025-01-01"], y: [2.5], type: "scatter" }],
      layout: { modebar: { bgcolor: "rgba(0,0,0,0.5)", color: "#000" } },
    },
    false,
    PALETTE,
  );
  assert.equal(themedOverride.layout.modebar.bgcolor, "rgba(0,0,0,0)");
});

test("index.css clears both .modebar and .modebar-group backgrounds", () => {
  const cssPath = path.resolve(import.meta.dirname, "../src/index.css");
  const css = fs.readFileSync(cssPath, "utf8");
  assert.match(css, /\.js-plotly-plot\s+\.modebar[\s\S]*?\.js-plotly-plot\s+\.modebar-group[\s\S]*?\{[^}]*transparent\s*!important/);
});

test("annotations, shapes, hoverlabel, and integer year axes are cleanly themed", () => {
  const themed = themeFigure(
    {
      data: [{ x: [2020, 2021, 2022], y: [1, 2, 3], type: "scatter" }],
      layout: {
        width: 800,
        height: 500,
        title: { text: "Old Title" },
        template: { layout: {} },
        annotations: [{ text: "2% target", x: 2022, y: 2 }],
        shapes: [{ type: "line", x0: 2020, x1: 2022, y0: 2, y1: 2 }],
      },
    },
    false,
    PALETTE,
  );
  assert.equal(themed.layout.width, undefined);
  assert.equal(themed.layout.height, undefined);
  assert.equal(themed.layout.title, undefined);
  assert.equal(themed.layout.template, undefined);
  assert.equal(themed.layout.xaxis.tickformat, "d");
  assert.equal(themed.layout.annotations[0].bgcolor, "rgba(0,0,0,0)");
  assert.equal(themed.layout.hoverlabel.bgcolor, PALETTE.surface);
  assert.equal(themed.layout.hoverlabel.font.color, PALETTE.ink);
});

test("preserves bubble marker size arrays, string axis titles, and heatmap/hbar hovermode", () => {
  const bubble = themeFigure(
    {
      data: [{ x: [1, 2], y: [3, 4], type: "scatter", mode: "markers", marker: { size: [12, 24] } }],
      layout: { xaxis: { title: "Year" } },
    },
    false,
    PALETTE,
  );
  assert.deepEqual(bubble.data[0].marker.size, [12, 24]);
  assert.equal(bubble.layout.xaxis.title.text, "Year");
  assert.equal(bubble.layout.hovermode, "x unified");

  const heatmap = themeFigure(
    { data: [{ z: [[1, 2], [3, 4]], type: "heatmap" }], layout: {} },
    false,
    PALETTE,
  );
  assert.equal(heatmap.layout.hovermode, undefined);

  const hbar = themeFigure(
    { data: [{ x: [1, 2], y: ["A", "B"], type: "bar", orientation: "h" }], layout: {} },
    false,
    PALETTE,
  );
  assert.equal(hbar.layout.hovermode, undefined);
});

test("bars that plotly.py 5 stacks are not set side by side", () => {
  const bar = { type: "bar", x: [1], y: [2], alignmentgroup: "True" };
  const figure = (barmode: string) => ({ data: [{ ...bar, offsetgroup: "A" }, { ...bar, offsetgroup: "B" }], layout: { barmode } });
  for (const mode of ["relative", "stack"]) assert.ok(themeFigure(figure(mode), false, PALETTE).data.every((t: any) => !("offsetgroup" in t)));
  assert.deepEqual(themeFigure(figure("group"), false, PALETTE).data.map((t: any) => t.offsetgroup), ["A", "B"]);
});

test("a figure's own title is given as words", () => {
  assert.equal(plainTitle({ text: "<b>All stations</b><br>by day" }), "All stations by day");
  assert.equal(plainTitle("a < b, c > d"), "a < b, c > d");
  assert.equal(plainTitle("Bikes &amp; rain"), "Bikes & rain");
  for (const none of [undefined, null, {}, { text: 3 }]) assert.equal(plainTitle(none), "");
});

test("a size or a colour given for each point is data, and stays as the author made it", () => {
  // plotly.py 6 and later write a list of numbers as `bdata`
  const people = { bdata: "6AOghgEAoLsNAA==", dtype: "i4" };
  const bubbles = themeFigure(
    {
      data: [
        { type: "scatter", mode: "markers", x: [1, 2, 3], y: [1, 2, 3], marker: { size: people, sizemode: "area", sizeref: 2250, color: people, coloraxis: "coloraxis" } },
        { type: "scattergl", mode: "markers", x: [1, 2], y: [1, 2], marker: { size: [4, 40], color: ["red", "grey"] } },
        { type: "bar", x: [1, 2], y: [1, 2], marker: { color: people, coloraxis: "coloraxis" } },
        { type: "scatter", mode: "markers", x: [1], y: [1], marker: { size: 3, color: "pink" } },
      ],
      layout: { coloraxis: { colorscale: [[0, "#000"], [1, "#fff"]] } },
    },
    false,
    PALETTE,
  );
  const [scatter, listed, bar, plain] = bubbles.data;
  assert.deepEqual([scatter.marker.size, scatter.marker.color, scatter.marker.sizeref], [people, people, 2250]);
  assert.deepEqual([listed.marker.size, listed.marker.color], [[4, 40], ["red", "grey"]]);
  assert.deepEqual(bar.marker.color, people);
  assert.deepEqual([plain.marker.size, plain.marker.color], [7, PALETTE.series[3]]); // one look for the whole series is the site's
  assert.deepEqual(bubbles.layout.coloraxis.colorscale, [[0, "#000"], [1, "#fff"]]);
});
