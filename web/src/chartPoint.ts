// A point of a chart that ChartBook drew (chartbook.textcharts): its address is its line and its date,
// `dgs10/2026-12-31`, which a link gives as `?part=` and a write-up as `cb:chart/yields#dgs10/2026-12-31`.
import type { PlotFigure } from "./plotTheme";

export type ChartPoint = { trace: number; index: number; x: string | number; y: number; name: string; unit?: string };

/** Whether ChartBook drew the figure, so that its points have addresses. */
export const hasPoints = (fig: PlotFigure | null | undefined): boolean => fig?.layout?.meta?.chartbook === "text";

/** A place along the axis as an address has it (`as_address` of chartbook.textcharts): letters, digits, `.`, `_` and `-`. A time has dashes for its colons, a name one for what stands between its words, and a number no plus sign. */
const place = (x: unknown): string => (typeof x === "string" ? x.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") : String(x).replaceAll("+", ""));

/** The address of one point; undefined where the figure gives it none, or there is no value there. */
export function addressOf(fig: PlotFigure, trace: number, index: number): string | undefined {
  const t = hasPoints(fig) ? fig.data[trace] : undefined;
  const series = t?.meta?.series;
  const at = Array.isArray(t?.x) && typeof t.y?.[index] === "number" ? place(t.x[index]) : "";
  return typeof series === "string" && at ? `${series}/${at}` : undefined;
}

/** The point an address names; null where the chart has none there. */
export function findPoint(fig: PlotFigure, address: string): ChartPoint | null {
  if (!hasPoints(fig)) return null;
  const cut = address.indexOf("/");
  const [series, at] = cut < 0 ? [address, ""] : [address.slice(0, cut), address.slice(cut + 1)];
  const trace = fig.data.findIndex((t) => t?.meta?.series === series);
  const t = fig.data[trace];
  if (!t || !Array.isArray(t.x) || !Array.isArray(t.y)) return null;
  const index = t.x.findIndex((x: unknown) => (at !== "" && place(x) === at) || (typeof x === "number" && at !== "" && Number(at) === x));
  const y = t.y[index];
  return typeof y === "number" ? { trace, index, x: t.x[index], y, name: String(t.name ?? series), unit: typeof t.meta.unit === "string" ? t.meta.unit : undefined } : null;
}

/** The figure as it is drawn, with a dot on one of its points; of bars, with the others paler. */
export function withPoint(drawn: PlotFigure, point: ChartPoint, surface: string): PlotFigure {
  const trace = drawn.data.at(point.trace);
  if (trace?.type === "bar") {
    const paler = (t: any, i: number) => (t?.type === "bar" ? { ...t, marker: { ...t.marker, opacity: t.x.map((_: unknown, at: number) => (i === point.trace && at === point.index ? 1 : 0.35)) } } : t);
    return { ...drawn, data: drawn.data.map(paler) };
  }
  const color = trace?.line?.color;
  const dot = { type: "scatter", mode: "markers", x: [point.x], y: [point.y], marker: { size: 12, color, line: { color: surface, width: 2 } }, showlegend: false, hoverinfo: "skip", cliponaxis: false, ...(trace?.yaxis && { yaxis: trace.yaxis }) };
  return { ...drawn, data: [...drawn.data, dot] };
}

/** How many steps of 1, 2 or 5 an axis from *low* to *high* has (`steps_of` in chartbook.textcharts); null where its ends are on no ticks. */
function stepsOf([low, high]: [number, number]): number | null {
  const tens = Math.floor(Math.log10(high - low));
  for (const power of [tens - 1, tens]) {
    for (const unit of [1, 2, 5]) {
      const step = unit * 10 ** power;
      const count = Math.round((high - low) / step);
      if (count >= 1 && count <= 7 && [low, high].every((end) => Math.abs(end / step - Math.round(end / step)) < 1e-6)) return count;
    }
  }
  return null;
}

/** How many ticks Plotly is asked for on such an axis, to have them where a paper has them: one more than its steps. */
export const ticksOf = (ends: [number, number]): number => (stepsOf(ends) ?? 5) + 1;

/** What Plotly is told for a vertical axis to go from *low* to *high*: its ticks, the line at 0, and the grid's line at the top, which is a shape (`line_at_the_top` in chartbook.textcharts). */
export function upright(axis: "yaxis" | "yaxis2", ends: [number, number]): Record<string, unknown> {
  const range = { [`${axis}.range`]: [...ends], [`${axis}.nticks`]: ticksOf(ends) }; // copied: Plotly writes a zoom into the list it is given
  if (axis === "yaxis2") return range;
  return { ...range, "yaxis.zeroline": ends[0] < 0 && ends[1] > 0, "shapes[0].y0": ends[1], "shapes[0].y1": ends[1], "shapes[0].visible": stepsOf(ends) !== null };
}

export type AxisRanges = Partial<Record<"xaxis" | "yaxis" | "yaxis2", [string | number, string | number]>>;

/** The figure with its axes where a claim that shows it has them (chartbook.shown); its points are all in it still. */
export function withAxes(fig: PlotFigure, axes: AxisRanges | undefined): PlotFigure {
  if (!axes) return fig;
  const layout = { ...fig.layout };
  // Where they are in the whole chart, which its "All" goes back to
  layout.meta = { ...layout.meta, whole: { yaxis: layout.yaxis?.range, yaxis2: layout.yaxis2?.range } };
  for (const axis of ["xaxis", "yaxis", "yaxis2"] as const) {
    const ends = axes[axis];
    if (ends) layout[axis] = { ...layout[axis], range: ends, ...(axis !== "xaxis" && { nticks: ticksOf(ends as [number, number]) }), ...(axis === "yaxis" && { zeroline: Number(ends[0]) < 0 && Number(ends[1]) > 0 }) };
  }
  const ends = axes.yaxis as [number, number] | undefined;
  if (ends) layout.shapes = layout.shapes?.map((s: any) => ({ ...s, y0: ends[1], y1: ends[1], visible: stepsOf(ends) !== null })); // the grid's line at the top
  return { ...fig, layout };
}
