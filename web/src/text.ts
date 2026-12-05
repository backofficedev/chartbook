// Small pure helpers for text and dates the pages show. Tested by Node (test/text.test.ts).

/** A URL part decoded, or as written where it is not a valid escape (`#%E0%A4`): never a thrown URIError. */
export function safeDecode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

const DAY = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * A date or date-time string as a Date. A bare date (`2020-01-01`) is that day where the reader is:
 * `new Date("2020-01-01")` is midnight UTC, which west of UTC is the evening before.
 */
export function localDate(iso: string): Date {
  const day = DAY.exec(iso);
  if (day) return new Date(Number(day[1]), Number(day[2]) - 1, Number(day[3]));
  return new Date(iso.replace(" ", "T"));
}

/** The year a date string names, read from its text where it starts with one. */
export function yearOf(iso: string): number {
  const y = /^(\d{4})-/.exec(iso);
  return y ? Number(y[1]) : localDate(iso).getFullYear();
}

/**
 * Markdown's emphasis and code markers taken out, the words kept: `` `repo_rate` `` is repo_rate,
 * **bold** is bold, and an underscore or asterisk inside a word (fed_funds_rate, 2*3) stays.
 */
export function withoutMarkers(s: string): string {
  return s.replace(/`/g, "").replace(/(?<![\p{L}\p{N}])[*_]+|[*_]+(?![\p{L}\p{N}])/gu, "");
}
