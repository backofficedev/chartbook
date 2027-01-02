// A point of a chart that ChartBook drew (chartbook.textcharts): its address is its line and its date,
// `dgs10/2026-12-31`, which a link gives as `?part=` and a write-up as `cb:chart/yields#dgs10/2026-12-31`.
import type { PlotFigure } from "./plotTheme";

export type ChartPoint = { trace: number; index: number; x: string | number; y: number; name: string; unit?: string };

/** Whether ChartBook drew the figure, so that its points have addresses. */
export const hasPoints = (fig: PlotFigure | null | undefined): boolean => fig?.layout?.meta?.chartbook === "text";

/** Whether a trace is the lone points of a line once more, as dots that nothing else knows of (`_dots` of chartbook.textcharts). */
export const areDots = (trace: any): boolean => trace?.meta?.dots_of !== undefined;

/** A place along the axis as an address has it (`as_address` of chartbook.textcharts): letters, digits, `.`, `_` and `-`. A time has dashes for its colons, a name one for what stands between its words, and a number no plus sign. */
const place = (x: unknown): string => (typeof x === "string" ? x.replace(/[^A-Za-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "") : String(x).replaceAll("+", ""));

/** A name in rows of at most so many letters, broken between its words. */
export function inRows(name: string, letters: number): string[] {
  const rows: string[] = [];
  for (const word of name.split(" ")) {
    const last = rows.at(-1);
    if (last !== undefined && last.length + 1 + word.length <= letters) rows[rows.length - 1] = `${last} ${word}`;
    else rows.push(word);
  }
  return rows;
}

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
  return typeof y === "number" ? { trace, index, x: t.x[index], y, name: String(t.name ?? series), unit: unitWords(fig, trace) || undefined } : null;
}

/** The figure as it is drawn, with a dot on one of its points; of bars, with the others paler. */
export function withPoint(drawn: PlotFigure, point: ChartPoint, surface: string): PlotFigure {
  const trace = drawn.data.at(point.trace);
  if (trace?.type === "bar") {
    const paler = (t: any, i: number) => (t?.type === "bar" ? { ...t, marker: { ...t.marker, opacity: t.x.map((_: unknown, at: number) => (i === point.trace && at === point.index ? 1 : 0.35)) } } : t);
    return { ...drawn, data: drawn.data.map(paler) };
  }
  const color = trace?.line?.color;
  // In one group of the legend with its line: a click there hides both, and a dot of no line says nothing
  const legendgroup = trace?.legendgroup ?? trace?.meta?.series;
  const over = trace?.xperiod ? { xperiod: trace.xperiod, xperiodalignment: trace.xperiodalignment } : {};
  const dot = { type: "scatter", mode: "markers", legendgroup, ...over, meta: { mark: true }, x: [point.x], y: [point.y], marker: { size: 12, color, line: { color: surface, width: 2 } }, showlegend: false, hoverinfo: "skip", cliponaxis: false, ...(trace?.yaxis && { yaxis: trace.yaxis }) };
  return { ...drawn, data: [...drawn.data.map((t, i) => (i === point.trace ? { ...t, legendgroup } : t)), dot] };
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

/** Whether the top of a log axis is at its last tick, where the grid has a line. */
const endsOnATick = (ends: [number, number], ticks: number[]): boolean => ticks.length > 0 && Math.abs(Math.log10(ticks.at(-1)!) - ends[1]) < 1e-9;

/** The bands that a click on the legend has hidden: of the shapes that Plotly has now, and of *before* those that are not drawn now, as where a range leaves them out. */
export function hiddenBands(shapes: unknown, before: ReadonlySet<string> = new Set()): Set<string> {
  const hidden = new Set(before);
  for (const s of Array.isArray(shapes) ? shapes : []) {
    if (typeof s?.legendgroup !== "string") continue;
    if (s.visible === "legendonly") hidden.add(s.legendgroup);
    else hidden.delete(s.legendgroup);
  }
  return hidden;
}

/** The shapes with those bands hidden, as the legend has them: its entry is there, and paler. */
export const withHidden = (shapes: any[], hidden: ReadonlySet<string>): any[] =>
  shapes.map((s) => (hidden.has(s?.legendgroup) && s.visible !== false ? { ...s, visible: "legendonly" } : s));

/** What the value of a point is in, in the words that stand over its axis; as its series declares it where that axis has two units of one kind. */
export function unitWords(fig: PlotFigure, trace: number): string {
  const unit = fig.data[trace]?.meta?.unit;
  if (typeof unit !== "string") return "";
  const axisOf = (t: any) => (t?.yaxis === "y2" ? "yaxis2" : "yaxis");
  const axis = axisOf(fig.data[trace]);
  const words = (fig.layout?.annotations ?? []).find((a: any) => a?.name === `unit of ${axis}`)?.text;
  const alone = fig.data.every((t) => axisOf(t) !== axis || areDots(t) || t.meta?.unit === unit);
  if (typeof words !== "string" || !words || !alone || words === unit) return unit;
  return /^[A-Z][a-z]/.test(words) ? words[0].toLowerCase() + words.slice(1) : words;
}

/** How many digits a value has that say something: 4.18 has three, and a mean of three rates that is 4.17333333333 twelve. */
const digitsIn = (v: number): number => Number(v.toPrecision(12)).toExponential().replace(/e.*$/, "").replace(/\D/g, "").length;

/**
 * With how many digits the values of a trace are said; undefined where each is said whole. Data that were worked out
 * have ten digits and more, of which a reader has use for five, or for as many as stand before the point.
 */
export function digitsSaid(trace: any): number | undefined {
  const asked = /\.(\d+)~r$/.exec(trace?.yhoverformat ?? "");
  if (asked) return Number(asked[1]);
  const values = (Array.isArray(trace?.y) ? trace.y : []).filter((v: unknown): v is number => typeof v === "number" && Number.isFinite(v));
  if (!values.some((v: number) => digitsIn(v) > 8)) return undefined;
  return values.reduce((most: number, v: number) => Math.max(most, String(Math.trunc(Math.abs(v))).length), 5);
}

/** The figure with each value under the pointer said in its unit, and with no more digits than {@link digitsSaid}. */
export function withWordsUnderThePointer(fig: PlotFigure): PlotFigure {
  if (!hasPoints(fig)) return fig;
  const data = fig.data.map((t, i) => {
    if (areDots(t)) return t;
    const [digits, unit] = [digitsSaid(t), unitWords(fig, i).replaceAll("%{", "% {")];
    return { ...t, ...(digits && { yhoverformat: `,.${digits}~r` }), ...(unit && { hovertemplate: `${t.hovertemplate ?? "%{y}"} ${unit}` }) };
  });
  return { ...fig, data };
}

/** What Plotly is told for a vertical axis to go from *low* to *high*: its ticks, the line at 0, and the grid's line at the top, which is a shape (`line_at_the_top` in chartbook.textcharts). */
export function upright(axis: "yaxis" | "yaxis2", ends: [number, number], ticks?: number[]): Record<string, unknown> {
  // Of a log axis the ends are powers of ten, and its ticks are said
  if (ticks) return { [`${axis}.range`]: [...ends], [`${axis}.tickvals`]: [...ticks], "shapes[0].y0": 10 ** ends[1], "shapes[0].y1": 10 ** ends[1], "shapes[0].visible": endsOnATick(ends, ticks) };
  const range = { [`${axis}.range`]: [...ends], [`${axis}.nticks`]: ticksOf(ends) }; // copied: Plotly writes a zoom into the list it is given
  if (axis === "yaxis2") return range;
  return { ...range, "yaxis.zeroline": ends[0] < 0 && ends[1] > 0, "shapes[0].y0": ends[1], "shapes[0].y1": ends[1], "shapes[0].visible": stepsOf(ends) !== null };
}

export type AxisRanges = Partial<Record<"xaxis" | "yaxis" | "yaxis2", [string | number, string | number]>> & { yticks?: number[] };

/** Parse an ISO date/datetime string (with T or space separator) as a UTC timestamp in ms for interval clipping. */
export function isoMs(value: string): number {
  const clean = value.trim().replace(" ", "T");
  if (!clean) return Number.NaN;
  const withTime = clean.includes("T") ? clean : `${clean}T00:00:00`;
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(withTime);
  return Date.parse(hasZone ? withTime : `${withTime}Z`);
}

export function hasClockTime(ms: number): boolean {
  const d = new Date(ms);
  return Boolean(d.getUTCHours() || d.getUTCMinutes() || d.getUTCSeconds() || d.getUTCMilliseconds());
}

export function formatMs(ms: number, timed: boolean): string {
  const iso = new Date(ms).toISOString().replace(/Z$/, "");
  return timed ? iso.replace(/\.000$/, "") : iso.slice(0, 10);
}

/** Clip shaded rect shapes to zoomed x/y bounds (linear y on log axes) and place `showlegend` on the first surviving rect per group. */
export function clipRects(
  shapes: any[],
  xEnds: [string | number, string | number] | undefined,
  yEnds: [number, number] | undefined,
  xType: string | undefined,
): any[] {
  const rects = shapes.filter((s) => s?.type === "rect");
  if (!rects.length) return [];
  const hadLegend = new Set<string>(rects.filter((s) => s.showlegend || s.meta?.labeled).map((s) => String(s.legendgroup ?? s.name ?? "")));
  const seen = new Set<string>();
  const kept: any[] = [];
  for (const raw of rects) {
    const rawX = xEnds && Array.isArray(raw.meta?.raw_x) && raw.meta.raw_x.length === 2 ? raw.meta.raw_x : undefined;
    if (raw.visible === false && !rawX && !(raw.yref === "y" && yEnds)) continue;
    const s = { ...raw };
    if (s.xref === "x" && xEnds) {
      // Its own ends, where the data cut it off; null for one that is open
      if (rawX) [s.x0, s.x1] = [rawX[0] ?? xEnds[0], rawX[1] ?? xEnds[1]];
      if (xType === "date") {
        const x0 = isoMs(String(s.x0));
        const x1 = isoMs(String(s.x1));
        const lo = isoMs(String(xEnds[0]));
        const hi = isoMs(String(xEnds[1]));
        if (![x0, x1, lo, hi].every(Number.isFinite)) continue;
        if (x0 >= hi || x1 <= lo) continue;
        const c0 = Math.max(x0, lo);
        const c1 = Math.min(x1, hi);
        if (c0 >= c1) continue;
        const timed = hasClockTime(c0) || hasClockTime(c1);
        s.x0 = formatMs(c0, timed);
        s.x1 = formatMs(c1, timed);
      } else {
        const x0 = Number(s.x0);
        const x1 = Number(s.x1);
        const lo = Number(xEnds[0]);
        const hi = Number(xEnds[1]);
        if (![x0, x1, lo, hi].every(Number.isFinite)) continue;
        if (x0 >= hi || x1 <= lo) continue;
        const c0 = Math.max(x0, lo);
        const c1 = Math.min(x1, hi);
        if (c0 >= c1) continue;
        s.x0 = c0;
        s.x1 = c1;
      }
    }
    if (s.yref === "y" && yEnds) {
      const rawY = Array.isArray(s.meta?.raw_y) && s.meta.raw_y.length === 2 ? s.meta.raw_y : [s.y0, s.y1];
      const y0 = Number(rawY[0]);
      const y1 = Number(rawY[1]);
      const ylo = Number(yEnds[0]);
      const yhi = Number(yEnds[1]);
      if (![y0, y1, ylo, yhi].every(Number.isFinite)) continue;
      if (y0 >= yhi || y1 <= ylo) continue;
      const cy0 = Math.max(y0, ylo);
      const cy1 = Math.min(y1, yhi);
      if (cy0 >= cy1) continue;
      s.y0 = cy0;
      s.y1 = cy1;
    }
    const group = String(s.legendgroup ?? s.name ?? "");
    const show = Boolean(s.name) && hadLegend.has(group) && !seen.has(group);
    s.visible = true;
    s.showlegend = show;
    if (show) seen.add(group);
    kept.push(s);
  }
  return kept;
}

/** Re-clipped or restored shaded shapes + showlegend for range buttons, "All", and theme/point replays (with or without `meta.whole`). */
export function shadeRelayout(
  fig: PlotFigure,
  xEnds?: [string | number, string | number],
  yEnds?: [number, number],
  useWholeTop = true,
): { shapes: any[]; showlegend?: boolean } | null {
  if (!hasPoints(fig)) return null;
  const saved = fig.layout?.meta?.whole;
  const wholeShapes = Array.isArray(saved?.shapes) ? saved.shapes : fig.layout?.shapes;
  if (!Array.isArray(wholeShapes) || !wholeShapes.some((s: any) => s?.type === "rect")) return null;
  const isLog = fig.layout?.yaxis?.type === "log";
  const yRaw = yEnds ? undefined : (useWholeTop && Array.isArray(saved?.yaxis) ? saved.yaxis : fig.layout?.yaxis?.range);
  const yLinear: [number, number] | undefined = yEnds
    ? yEnds
    : Array.isArray(yRaw)
      ? (isLog ? [10 ** Number(yRaw[0]), 10 ** Number(yRaw[1])] : [Number(yRaw[0]), Number(yRaw[1])])
      : undefined;
  const activeShapes = Array.isArray(fig.layout?.shapes) ? fig.layout.shapes : wholeShapes;
  const topShapes = (useWholeTop ? wholeShapes : activeShapes).filter((s: any) => s?.type !== "rect");
  const clipNow = Boolean(xEnds || yEnds || !useWholeTop);
  const rects = clipNow ? clipRects(wholeShapes, xEnds, yLinear, fig.layout?.xaxis?.type) : wholeShapes.filter((s: any) => s?.type === "rect");
  const traceLegend = Boolean(fig.layout?.meta?.trace_legend ?? fig.data.length > 1);
  const wholeShowLegend = typeof saved?.showlegend === "boolean" ? saved.showlegend : fig.layout?.showlegend;
  // A chart that opened with a legend keeps it where no band is in sight: it names the line, and the drawing would move without it
  const opened = useWholeTop ? wholeShowLegend : fig.layout?.showlegend;
  const showlegend = clipNow ? traceLegend || opened === true || rects.some((s: any) => s.showlegend) : wholeShowLegend;
  return { shapes: [...topShapes, ...rects], ...(typeof showlegend === "boolean" ? { showlegend } : {}) };
}

/** The figure with its axes where a claim that shows it has them (chartbook.shown); its points are all in it still. */
export function withAxes(fig: PlotFigure, axes: AxisRanges | undefined): PlotFigure {
  if (!axes) return fig;
  const layout = { ...fig.layout };
  const origShapes = Array.isArray(fig.layout?.shapes) ? fig.layout.shapes : [];
  // Where they are in the whole chart, which its "All" goes back to
  layout.meta = {
    ...layout.meta,
    whole: {
      yaxis: layout.yaxis?.range,
      yaxis2: layout.yaxis2?.range,
      yticks: layout.yaxis?.tickvals,
      shapes: origShapes,
      showlegend: layout.showlegend,
    },
  };
  const isLog = layout.yaxis?.type === "log";
  const ticks = axes.yticks;
  for (const axis of ["xaxis", "yaxis", "yaxis2"] as const) {
    const ends = axes[axis];
    if (ends && (ticks || isLog) && axis === "yaxis") {
      layout[axis] = { ...layout[axis], range: ends.map((one) => Math.log10(Number(one))), ...(ticks ? { tickvals: ticks } : {}) };
    } else if (ends) {
      layout[axis] = {
        ...layout[axis],
        range: ends,
        ...(axis !== "xaxis" && { nticks: ticksOf(ends as [number, number]) }),
        ...(axis === "yaxis" && { zeroline: Number(ends[0]) < 0 && Number(ends[1]) > 0 }),
      };
    }
  }
  const ends = axes.yaxis as [number, number] | undefined;
  const yLinear: [number, number] | undefined =
    ends ?? (Array.isArray(layout.yaxis?.range)
      ? (isLog ? [10 ** Number(layout.yaxis.range[0]), 10 ** Number(layout.yaxis.range[1])] : [Number(layout.yaxis.range[0]), Number(layout.yaxis.range[1])])
      : undefined);
  const onATick = ends && (ticks ? endsOnATick([0, Math.log10(ends[1])], ticks) : stepsOf(ends) !== null);
  const topShapes = origShapes
    .filter((s: any) => s?.type !== "rect")
    .map((s: any) => (ends ? { ...s, y0: ends[1], y1: ends[1], visible: onATick } : s));
  const clippedRects = clipRects(origShapes, axes.xaxis, yLinear, layout.xaxis?.type);
  if (origShapes.length) layout.shapes = [...topShapes, ...clippedRects];
  if (origShapes.some((s: any) => s?.type === "rect")) {
    const traceLegend = Boolean(fig.layout?.meta?.trace_legend ?? fig.data.length > 1);
    layout.showlegend = traceLegend || clippedRects.some((s: any) => s.showlegend);
  }
  return { ...fig, layout };
}
