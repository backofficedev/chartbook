// What a chart's 1Y, 5Y and 10Y show: the newest observations, whole. Pure, tested by Node (test/chartSpan.test.ts).
import { formatMs, hasClockTime, isoMs } from "./chartPoint.ts";
import type { PlotFigure } from "./plotTheme";

/** What is drawn with a width, half of it on each side of its date. */
const WIDE = ["bar", "candlestick", "ohlc"];

/** A date of a trace as a number: a day, a month (`2026-10`) or a year as text, or the milliseconds that Plotly takes too. */
const msOf = (x: unknown): number => (typeof x === "number" ? x : typeof x !== "string" ? Number.NaN : /^\d{4}(-\d{2})?$/.test(x) ? Date.parse(x) : isoMs(x));

/** So many years earlier; of 29 February the 28th, and not 1 March, or the last day of that February would be left out. */
function yearsBefore(ms: number, years: number): number {
  const at = new Date(ms);
  const day = at.getUTCDate();
  at.setUTCFullYear(at.getUTCFullYear() - years);
  if (at.getUTCDate() !== day) at.setUTCDate(0);
  return at.getTime();
}

/** Where an observation is drawn, from its left edge to its right, and its middle. */
type Mark = { from: number; to: number; middle: number };

/** The marks of one trace. A bar of a month, a quarter or a year (`xperiod`) stands over all of it; any other is as wide as its nearest neighbour is far. */
function marksOf(t: any, gap: number): Mark[] {
  const months = /^M(\d+)$/.exec(String(t.xperiod ?? ""))?.[1];
  const wide = WIDE.includes(t.type);
  return (t.x as unknown[]).map(msOf).filter(Number.isFinite).map((ms) => {
    if (!months) return { from: ms - (wide ? gap / 2 : 0), to: ms + (wide ? gap / 2 : 0), middle: ms };
    const at = new Date(ms);
    const first = Math.floor((at.getUTCFullYear() * 12 + at.getUTCMonth()) / Number(months)) * Number(months);
    const [begins, ends] = [first, first + Number(months)].map((month) => Date.UTC(Math.floor(month / 12), month % 12));
    const middle = t.xperiodalignment === "start" ? begins : t.xperiodalignment === "end" ? ends : (begins + ends) / 2;
    const half = wide ? (ends - begins) / 2 : 0;
    return { from: middle - half, to: middle + half, middle };
  });
}

/** Where along the axis a place of a trace stands: a point of a line beside bars of months in the middle of its month, as they do (`xperiod`), and any other where it says. */
export function standsAt(t: any, x: any): any {
  if (!t?.xperiod) return x;
  const [at] = marksOf({ ...t, x: [x] }, 0);
  return at ? formatMs(at.middle, hasClockTime(at.middle)) : x;
}

/**
 * Where the axis begins and ends for the last so many years of a chart: it ends after its newest observation, a bar
 * whole, and it begins no earlier than its data do, before the first bar whose middle is in those years. Undefined
 * where that is no span: one date alone, or none that is read.
 */
export function lastYears(fig: PlotFigure, years: number): [string, string] | undefined {
  const traces = fig.data.filter((t) => Array.isArray(t?.x));
  const dates = [...new Set(traces.filter((t) => WIDE.includes(t.type)).flatMap((t) => (t.x as unknown[]).map(msOf).filter(Number.isFinite)))].sort((a, b) => a - b);
  const day = 86_400_000;
  const gap = dates.length > 1 ? dates.slice(1).reduce((least, at, i) => Math.min(least, at - dates.at(i)!), Infinity) : day;
  const [bars, points] = [true, false].map((wide) => traces.filter((t) => WIDE.includes(t.type) === wide).flatMap((t) => marksOf(t, gap)));
  const all = [...bars, ...points];
  if (!all.length) return undefined;
  const end = all.reduce((last, m) => Math.max(last, m.to), -Infinity);
  const cut = yearsBefore(end, years);
  const first = (marks: Mark[]) => marks.reduce((least, m) => Math.min(least, m.from), Infinity);
  // A line alone is cut at that very day; beside bars it begins where they do, or one of them would be cut in two
  const start = bars.length ? first(all.filter((m) => m.middle >= cut)) : Math.max(cut, first(points));
  if (!(start < end)) return undefined;
  const timed = hasClockTime(start) || hasClockTime(end);
  return [formatMs(start, timed), formatMs(end, timed)];
}

/** Of some numbers of years, those that show less than all of a chart: a button for five years over two years of data would change nothing. */
export function spansOf<T extends { years: number }>(fig: PlotFigure, spans: T[]): T[] {
  const whole = lastYears(fig, 9999)?.[0];
  return spans.filter(({ years }) => whole !== undefined && lastYears(fig, years)?.[0] !== whole);
}
