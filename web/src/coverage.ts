// The years written under a dataset's coverage bars. Pure, tested by Node (test/coverage.test.ts).
import { localDate } from "./text.ts";

/**
 * Each year whose 1 January is within *from* and *to*, and where that day is between them, from 0 to 1: the bars above
 * are drawn by date, so a label placed by its number was up to a year off. Every one, or every 2nd, 5th, 10th or 20th
 * year where they are many. A span with no 1 January in it has the year it begins in, at its start.
 */
export function yearTicks(from: string, to: string): { year: number; at: number }[] {
  const [first, last] = [localDate(from), localDate(to)];
  const [start, end] = [first.getTime(), last.getTime()];
  if (!Number.isFinite(start) || !Number.isFinite(end)) return [];
  const [y0, y1] = [first.getFullYear(), last.getFullYear()];
  const span = y1 - y0;
  const step = span > 80 ? 20 : span > 40 ? 10 : span > 15 ? 5 : span > 6 ? 2 : 1;
  const out: { year: number; at: number }[] = [];
  for (let year = Math.ceil(y0 / step) * step; year <= y1; year += step) {
    const day = new Date(year, 0, 1);
    day.setFullYear(year); // years 0 to 99 are the 1900s to Date
    const at = (day.getTime() - start) / (end - start || 1);
    if (at >= 0 && at <= 1) out.push({ year, at });
  }
  return out.length ? out : [{ year: y0, at: 0 }];
}
