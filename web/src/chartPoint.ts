// A point of a chart that ChartBook drew (chartbook.textcharts): its address is its line and its date,
// `dgs10/2026-12-31`, which a link gives as `?part=` and a write-up as `cb:chart/yields#dgs10/2026-12-31`.
import type { PlotFigure } from "./plotTheme";

export type ChartPoint = { trace: number; index: number; x: string | number; y: number; name: string; unit?: string };

/** Whether ChartBook drew the figure, so that its points have addresses. */
export const hasPoints = (fig: PlotFigure | null | undefined): boolean => fig?.layout?.meta?.chartbook === "text";

/** A place along the axis as an address has it: a time without its colons and a number without its plus sign, which an address does not take (`as_address` of chartbook.textcharts). */
const place = (x: unknown): string => String(x).replaceAll(":", "-").replaceAll("+", "");

/** The address of one point; undefined where the figure gives it none, or there is no value there. */
export function addressOf(fig: PlotFigure, trace: number, index: number): string | undefined {
  const t = hasPoints(fig) ? fig.data[trace] : undefined;
  const series = t?.meta?.series;
  return typeof series === "string" && Array.isArray(t.x) && typeof t.y?.[index] === "number" ? `${series}/${place(t.x[index])}` : undefined;
}

/** The point an address names; null where the chart has none there. */
export function findPoint(fig: PlotFigure, address: string): ChartPoint | null {
  if (!hasPoints(fig)) return null;
  const cut = address.indexOf("/");
  const [series, at] = cut < 0 ? [address, ""] : [address.slice(0, cut), address.slice(cut + 1)];
  const trace = fig.data.findIndex((t) => t?.meta?.series === series);
  const t = fig.data[trace];
  if (!t || !Array.isArray(t.x) || !Array.isArray(t.y)) return null;
  const index = t.x.findIndex((x: unknown) => place(x) === at || (typeof x === "number" && at !== "" && Number(at) === x));
  const y = t.y[index];
  return typeof y === "number" ? { trace, index, x: t.x[index], y, name: String(t.name ?? series), unit: typeof t.meta.unit === "string" ? t.meta.unit : undefined } : null;
}

/** The figure as it is drawn, with a dot on one of its points. */
export function withPoint(drawn: PlotFigure, point: ChartPoint, surface: string): PlotFigure {
  const color = drawn.data.at(point.trace)?.line?.color;
  const dot = { type: "scatter", mode: "markers", x: [point.x], y: [point.y], marker: { size: 12, color, line: { color: surface, width: 2 } }, showlegend: false, hoverinfo: "skip", cliponaxis: false };
  return { ...drawn, data: [...drawn.data, dot] };
}
