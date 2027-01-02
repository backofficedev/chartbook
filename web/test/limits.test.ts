// What a claim's limits make of a chart, here and in Python: `limits_cases.json` has a chart of each kind, some fifty limits, and
// what chartbook.shown makes of them, which a paper prints and a Sphinx page shows (tests/drawn_charts.py writes it).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { addressOf, findPoint, isoMs, shadeRelayout, upright, withAxes } from "../src/chartPoint.ts";
import { themeFigure } from "../src/plotTheme.ts";

type Limited = { limits: Record<string, string>; axes: any; makes: any };
const CASES: { chart: string; figure: any; addresses: Record<string, string[]>; limits: Limited[] }[] = JSON.parse(readFileSync(new URL("limits_cases.json", import.meta.url), { encoding: "utf8" }));

/** Whether two values are the same: of times to the millisecond, which is all that a browser has, and of numbers but for their last digits. */
function alike(a: any, b: any): boolean {
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((one, i) => alike(one, b[i]));
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) <= 1e-9 * Math.max(1, Math.abs(a), Math.abs(b));
  return a === b || (/^\d{4}-/.test(a) && /^\d{4}-/.test(b) && Math.abs(isoMs(a) - isoMs(b)) <= 1);
}
const same = (a: any, b: any, what: string) => assert.ok(alike(a, b), `${what}: ${JSON.stringify(a)} here, and in Python ${JSON.stringify(b)}`);

const seen = (shapes: any[]) => shapes.filter((s) => s.visible !== false).map((s) => [s.name, s.x0, s.x1, s.y0, s.y1, Boolean(s.showlegend)]);
const acrossTheWidth = (shapes: any[]) => seen(shapes.filter((s) => s.type === "rect" && s.yref === "y"));

for (const { chart, figure, addresses, limits } of CASES) {
  test(`${chart}: the limits of a claim make here what they make in a paper`, () => {
    for (const { limits: said, axes, makes } of limits) {
      const { layout } = withAxes(figure, axes);
      const at = (what: string) => `${JSON.stringify(said)}, ${what}`;
      for (const axis of ["xaxis", "yaxis", "yaxis2"]) {
        if (!makes[axis]) continue;
        for (const key of ["range", "nticks", "tickvals"]) same(layout[axis][key], makes[axis][key], at(`${axis}.${key}`));
        assert.equal(Boolean(layout[axis].zeroline), Boolean(makes[axis].zeroline), at(`${axis}.zeroline`));
      }
      same(seen(layout.shapes), makes.shapes, at("bands"));
      assert.equal(layout.showlegend, makes.showlegend, at("legend"));
    }
  });

  test(`${chart}: what its buttons tell Plotly of an axis is what its limits say of it`, () => {
    for (const { axes, makes } of limits) {
      for (const axis of ["yaxis", "yaxis2"] as const) {
        if (!makes[axis]) continue;
        const told = upright(axis, makes[axis].range, makes[axis].tickvals);
        for (const key of ["range", "nticks", "tickvals"]) same(told[`${axis}.${key}`], makes[axis][key], `${axis}.${key}`);
        if (axis === "yaxis" && makes.shapes[0]?.[0] === "top") same([told["shapes[0].y0"], told["shapes[0].visible"]], [axes.yaxis[1], true], "the line at the top");
      }
    }
  });

  test(`${chart}: its bands are whole again after the limits, and those across its width stay where only dates are chosen`, () => {
    for (const { axes } of limits) {
      const back = shadeRelayout(withAxes(figure, axes));
      if (back) assert.deepEqual([back.shapes, back.showlegend], [figure.layout.shapes, figure.layout.showlegend]);
      if (!axes.xaxis) continue;
      const whole = acrossTheWidth(figure.layout.shapes);
      same(acrossTheWidth(withAxes(figure, { xaxis: axes.xaxis }).layout.shapes), whole, "by a claim");
      same(acrossTheWidth(shadeRelayout(figure, axes.xaxis)?.shapes ?? []), whole, "by a button");
    }
  });

  test(`${chart}: each of its lines has a colour of its own, and a lone point that of its line`, () => {
    const palette = { ink: "#000000", ink2: "#333333", ink3: "#666666", line: "#dddddd", lineStrong: "#aaaaaa", surface: "#ffffff", series: [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `#${n}00000`) };
    const drawn = themeFigure(figure, false, palette).data;
    const colors = Object.fromEntries(drawn.filter((t) => t.meta.series).map((t) => [t.meta.series, t.line?.color ?? t.marker.color]));
    assert.deepEqual(Object.values(colors), palette.series.slice(0, Object.keys(colors).length));
    for (const t of drawn.filter((t) => t.meta.dots_of)) assert.equal(t.marker.color, colors[t.meta.dots_of]);
  });

  test(`${chart}: its points have the addresses that Python reads`, () => {
    const found: Record<string, string[]> = Object.fromEntries(Object.keys(addresses).map((key) => [key, []]));
    figure.data.forEach((trace: any, number: number) =>
      trace.x.forEach((_: unknown, index: number) => {
        const address = addressOf(figure, number, index);
        if (address === undefined) return;
        found[trace.meta.series].push(address.slice(address.indexOf("/") + 1));
        assert.deepEqual([findPoint(figure, address)?.trace, findPoint(figure, address)?.index], [number, index]);
      }),
    );
    assert.deepEqual(found, addresses);
  });
}
