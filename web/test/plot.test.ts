// Run with `npm test`.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { apart, figureHeight, pictureOf, plainTitle, themeFigure } from "../src/plotTheme.ts";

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
  assert.deepEqual([plain.marker.size, plain.marker.color], [3, "pink"]); // its author chose them
  assert.deepEqual(bubbles.layout.coloraxis.colorscale, [[0, "#000"], [1, "#fff"]]);
});

const line = (color?: string, more = {}) => ({ type: "scatter", mode: "lines", x: [1, 2], y: [1, 2], ...(color && { line: { color } }), ...more });
const DARK = { ...PALETTE, surface: "#111111", ink: "#fafafa", ink2: "#a3a3a3" };
const colors = (fig: any) => fig.data.map((t: any) => t.line?.color ?? t.marker?.color);

test("a group has one colour in every panel, the legend's, and two groups never share one", () => {
  const facets = themeFigure({ data: [line("#636EFA"), line("#636efa"), line("#EF553B"), line("#EF553B")], layout: {} }, false, PALETTE);
  assert.deepEqual(colors(facets), [PALETTE.series[0], PALETTE.series[0], PALETTE.series[1], PALETTE.series[1]]);
  const plotly = ["#636efa", "#EF553B", "#00cc96", "#ab63fa", "#FFA15A", "#19d3f3", "#FF6692", "#B6E880", "#FF97FF", "#FECB52"];
  assert.deepEqual(colors(themeFigure({ data: plotly.map((c) => line(c)), layout: {} }, false, PALETTE)), plotly); // more than the site has
  assert.equal(new Set(colors(themeFigure({ data: plotly.map(() => line()), layout: {} }, false, PALETTE))).size, 10);
  assert.deepEqual(colors(themeFigure({ data: [line(), line()], layout: {} }, false, PALETTE)), PALETTE.series.slice(0, 2));
});

test("what the author chose stays: a colour, a width of 0, a fill, a shape's; black can be read in the dark", () => {
  const figure = {
    data: [line(undefined, { line: { width: 0 } }), line(undefined, { line: { width: 0 }, fill: "tonexty", fillcolor: "rgba(255,0,0,0.2)" }), line("black")],
    layout: { shapes: [{ type: "line", line: { color: "red", dash: "dash", width: 2 } }, { type: "rect", fillcolor: "orange", opacity: 0.3 }, { type: "rect" }] },
  };
  const light = themeFigure(figure, false, PALETTE);
  assert.deepEqual(light.data.map((t: any) => t.line.width), [0, 0, 2]);
  assert.equal(light.data[1].fillcolor, "rgba(255,0,0,0.2)");
  assert.equal(light.data[2].line.color, "black");
  assert.deepEqual(light.layout.shapes[0].line, { color: "red", dash: "dash", width: 2 });
  assert.deepEqual([light.layout.shapes[1].fillcolor, light.layout.shapes[1].opacity, light.layout.shapes[2].fillcolor], ["orange", 0.3, PALETTE.ink3]);
  const dark = themeFigure(figure, false, DARK);
  assert.equal(dark.data[2].line.color, DARK.ink);
  const own = themeFigure({ data: [line(), line()], layout: { colorway: ["#112233", "#445566"] } }, false, PALETTE);
  assert.deepEqual(colors(own), ["#112233", "#445566"]);
});

test("the legend is shown where Plotly shows it", () => {
  const shown = (data: any[], layout = {}) => themeFigure({ data, layout }, false, PALETTE).layout.showlegend;
  assert.equal(shown([{ type: "pie", labels: ["a", "b"], values: [1, 2] }]), true);
  assert.equal(shown([line()]), false);
  assert.equal(shown([line(undefined, { showlegend: true })]), true);
  assert.equal(shown([line(), line()], { showlegend: false }), false);
  assert.equal(shown([line(), line(undefined, { showlegend: false })]), false);
});

test("an animation keeps its frames, in the colours of its groups, and a slider starts where the chart does", () => {
  const layout = { sliders: [{ active: 0, steps: [{ label: "2019" }, { label: "2020" }] }] };
  const themed = themeFigure({ data: [line("#EF553B")], layout, frames: [{ name: "2020", data: [line("#EF553B", { y: [3, 4] })], layout: { title: { text: "2020" } } }] }, false, PALETTE);
  assert.equal(themed.frames?.[0].name, "2020");
  assert.deepEqual([themed.frames?.[0].data[0].line.color, themed.frames?.[0].data[0].y], [themed.data[0].line.color, [3, 4]]);
  themed.layout.sliders[0].active = 1; // as Plotly does when it is moved
  assert.equal(layout.sliders[0].active, 0);
});

test("a heatmap keeps the colours of the template that goes", () => {
  const scale = [[0, "#0d0887"], [1, "#f0f921"]];
  const template = { data: { heatmap: [{ colorscale: scale }] }, layout: { colorscale: { sequential: scale } } };
  const themed = themeFigure({ data: [{ type: "heatmap", z: [[1]] }], layout: { template } }, false, PALETTE);
  assert.deepEqual([themed.data[0].colorscale, themed.layout.colorscale.sequential], [scale, scale]);
});

test("only a black, white or grey that the page hides is replaced, never two groups by one colour, nor what is see-through", () => {
  const drawn = (list: string[], palette = PALETTE) => colors(themeFigure({ data: list.map((c) => line(c)), layout: {} }, false, palette));
  const kept = ["rgb(247,251,255)", "rgb(222,235,247)", "#ffff00", "rgba(255,255,255,0)", "rgba(255, 255, 255, 0.3)", "#112233"];
  assert.deepEqual(drawn(kept), kept);
  assert.deepEqual(drawn(["rgba(0,0,0,0)", "#001a66"], DARK), ["rgba(0,0,0,0)", "#001a66"]);
  assert.deepEqual(drawn(["white", "#000", "rgba(0,0,0,1)"], DARK), ["white", DARK.ink3, DARK.ink3]); // the ink is as white
  assert.deepEqual(drawn(["#fff", "black"]), [PALETTE.ink3, "black"]);
  assert.deepEqual(drawn(["black", "#bbbbbb"], DARK), [DARK.ink, "#bbbbbb"]);
  const greys = ["rgb(255,255,255)", "rgb(240,240,240)", "rgb(217,217,217)", "rgb(189,189,189)", "rgb(150,150,150)", "rgb(115,115,115)", "rgb(82,82,82)"];
  for (const palette of [PALETTE, DARK]) assert.equal(new Set(drawn(greys, palette)).size, 7);
});

test("a small dot is not covered by its edge, and an outline the author drew stays", () => {
  const dot = (marker: any) => themeFigure({ data: [{ type: "scatter", mode: "markers", x: [1], y: [1], marker }], layout: {} }, false, PALETTE).data[0].marker;
  assert.deepEqual([dot({ size: 1 }).line.width, dot({ size: 12 }).line.width, dot({}).line.width], [0, 1, 1]);
  const ringed = { color: "white", line: { color: "red", width: 2 } };
  assert.deepEqual([dot(ringed).color, dot(ringed).line], ["white", ringed.line]);
  const bar = themeFigure({ data: [{ type: "bar", x: [1], y: [1], marker: ringed }], layout: {} }, false, PALETTE).data[0].marker;
  assert.deepEqual([bar.color, bar.line], ["white", ringed.line]);
  const black = { type: "bar", x: [1], y: [1], marker: { color: "black", line: { color: "black", width: 1 } } };
  const dark = themeFigure({ data: [black], layout: {}, frames: [{ name: "1", data: [black] }] }, false, DARK);
  for (const t of [dark.data[0], dark.frames?.[0].data[0]]) assert.deepEqual(t.marker, { color: "black", line: { color: DARK.ink, width: 1 } }); // seen by its outline
});

test("a line over a histogram or a box has a colour of its own", () => {
  const of = (type: string, marker?: any) => colors(themeFigure({ data: [{ type, x: [1, 2], ...(marker && { marker }) }, line()], layout: {} }, false, PALETTE));
  for (const type of ["histogram", "box", "violin", "bar"]) {
    assert.deepEqual(of(type), PALETTE.series.slice(0, 2));
    assert.deepEqual(of(type, { color: "#636efa" }), PALETTE.series.slice(0, 2));
  }
});

test("a stacked animation of plotly.py 5 stays stacked, and a broken value in a file is not read as one", () => {
  const bar = { type: "bar", x: [1], y: [2], alignmentgroup: "True", offsetgroup: "A" };
  const themed = themeFigure({ data: [bar], layout: { barmode: "relative" }, frames: [{ name: "1", data: [bar, null, 5] }] }, false, PALETTE);
  assert.ok(!("offsetgroup" in themed.frames?.[0].data[0]));
  const odd = { data: [line(undefined, { mode: 5 })], layout: { shapes: [{ type: "line", line: { color: 5 } }] }, frames: [{ data: [{ mode: 5 }] }, null] };
  assert.doesNotThrow(() => themeFigure(odd as any, false, PALETTE));
});

test("a notebook's figure is as tall as its author made it, within reason", () => {
  assert.equal(figureHeight({ layout: { height: 1000 } }), 1000);
  assert.equal(figureHeight({ layout: { height: 20 } }), 100);
  assert.equal(figureHeight({ layout: { height: 1e9 } }), 4000);
  for (const odd of [undefined, null, {}, { layout: null }, { layout: { height: "500" } }, { layout: { height: NaN } }]) assert.equal(figureHeight(odd), 380);
});

/** A chart as ChartBook draws it, with two shaded bands (chartbook.textcharts). */
const banded = () => ({
  data: [
    { type: "scatter", name: "10-year", x: ["2026-12-30", "2026-12-31"], y: [4.1, 4.18], line: { color: "#2a78d6", width: 2 }, marker: { size: [0, 6] }, meta: { series: "dgs10", unit: "pct" } },
    { type: "bar", name: "2-year", x: ["2026-12-30"], y: [1], marker: { color: "#000" }, meta: { series: "dgs2" } },
  ],
  layout: {
    xaxis: { type: "date", tickformatstops: [{ dtickrange: [null, "M11"], value: "%Y" }] },
    yaxis: { range: [0, 5], title: { text: "a", font: { size: 1 } } },
    shapes: [
      { type: "line", y0: 5, y1: 5, line: { color: "#ccc" } },
      { type: "rect", name: "A", legendgroup: "shade-0", x0: "2026-12-30", x1: "2026-12-31", showlegend: true, meta: { shade: 0, source: "inline" } },
      { type: "rect", name: "B", legendgroup: "shade-1", y0: 1, y1: 2, yref: "y", showlegend: true, meta: { shade: 1, source: "inline", raw_y: [1, 2] } },
    ],
    annotations: [{ name: "unit of yaxis", text: "Percent", font: { size: 12 } }],
    meta: { chartbook: "text", trace_legend: true },
  },
  frames: [{ name: "f", data: [{ type: "heatmap", z: [[1, 2], [3, 4]] }], layout: { xaxis: { range: [1, 2] } } }],
});

/** Every list and table in a value, itself too. */
const held = (v: any): any[] => (typeof v === "object" && v !== null ? [v, ...Object.values(v).flatMap(held)] : []);

test("a themed figure shares no list and no table with the page's: what Plotly writes into the one is not in the other", () => {
  const author = { data: [{ type: "heatmap", z: [[1, 2]], colorbar: { title: { text: "a" } } }, { type: "scatter", x: [1], y: [1], marker: { size: [3], line: { color: "red", width: 1 } }, error_y: { array: [1] } }], layout: { sliders: [{ active: 0, steps: [{ label: "a" }] }], scene: { camera: { eye: { x: 1 } } }, meta: { a: [1] } } };
  for (const figure of [banded(), author] as any[]) {
    const kept = new Set(held(figure));
    const before = JSON.stringify(figure);
    const themed = themeFigure(figure, false, PALETTE);
    assert.deepEqual(held(themed).filter((one) => kept.has(one)), []);
    for (const one of held(themed)) Array.isArray(one) ? (one.length = 0) : Object.keys(one).forEach((k) => delete one[k]); // as Plotly does to a shape's meta
    assert.equal(JSON.stringify(figure), before);
  }
});

test("a figure's copy is the figure", () => {
  assert.deepEqual(apart(banded()), banded());
  const day = new Date(0);
  assert.deepEqual(apart({ a: [1, null, undefined, [day]], b: null }), { a: [1, null, undefined, [day]], b: null });
});

test("a picture is the light drawing on white, of what is seen on the page", () => {
  const light = themeFigure(banded(), false, PALETTE);
  const dark = themeFigure(banded(), false, { ...DARK, ink3: "#777777", line: "#222222", series: PALETTE.series.map((c) => c.replace("#", "#9").slice(0, 7)) });
  const now: any = apart(dark);
  // as a reader left it: zoomed, a line and a band hidden, and the other band out of view
  now.layout.xaxis.range = ["2026-12-30", "2026-12-31"];
  now.data[0].visible = "legendonly";
  now.layout.shapes = [now.layout.shapes[0], { ...now.layout.shapes[2], visible: "legendonly" }];
  const picture = pictureOf(now, dark, light);
  assert.deepEqual([picture.layout.paper_bgcolor, picture.layout.font.color, picture.layout.yaxis.gridcolor], ["#ffffff", PALETTE.ink2, PALETTE.line]);
  assert.deepEqual([picture.data[0].line.color, picture.data[1].marker.color, picture.data[0].visible], [light.data[0].line.color, light.data[1].marker.color, "legendonly"]);
  assert.deepEqual(picture.layout.xaxis.range, ["2026-12-30", "2026-12-31"]);
  assert.deepEqual(picture.layout.shapes, [light.layout.shapes[0], { ...light.layout.shapes[2], visible: "legendonly" }]);
  const greys = JSON.stringify(picture);
  for (const color of [DARK.ink, DARK.ink2, "#777777", "#222222", DARK.surface]) assert.ok(!greys.includes(color), color);
  assert.deepEqual(pictureOf(light, light, light).layout.shapes, light.layout.shapes);
});
