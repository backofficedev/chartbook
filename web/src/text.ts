// Small pure helpers for text and dates the pages show. Tested by Node (test/text.test.ts).

/** A URL part decoded, or as written where it is not a valid escape (`#%E0%A4`): never a thrown URIError. */
export function safeDecode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

/** A search parameter as text. The router reads `?part=2020` and `?q=true` as a number and a boolean. */
export function paramText(v: unknown): string | undefined {
  return typeof v === "string" || typeof v === "number" || typeof v === "boolean" ? String(v) : undefined;
}

// A bare date, or a date-time at exactly midnight (the writer's isoformat of a day, with or without a zone)
const DAY = /^(\d{4})(?:-(\d{2})(?:-(\d{2}))?)?(?:[T ]00:00(?::00(?:\.0+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/;

/**
 * A date or date-time string as a Date. A bare date (`2020-01-01`) is that day where the reader is:
 * `new Date("2020-01-01")` is midnight UTC, which west of UTC is the evening before.
 */
export function localDate(iso: string): Date {
  const day = DAY.exec(iso);
  if (day) return new Date(Number(day[1]), Number(day[2] ?? 1) - 1, Number(day[3] ?? 1));
  return new Date(iso.replace(" ", "T"));
}

/** The year a date string names, read from its text where it starts with one. */
export function yearOf(iso: string): number {
  const y = /^(\d{4})(?!\d)/.exec(iso);
  return y ? Number(y[1]) : localDate(iso).getFullYear();
}

/**
 * Markdown's emphasis and code markers taken out, the words kept: `` `repo_rate` `` is repo_rate,
 * **bold** is bold, and an underscore or asterisk inside a word (fed_funds_rate, 2*3) stays.
 */
export function withoutMarkers(s: string): string {
  // a code span's inside is as written (`__init__`, `**kwargs`); emphasis is taken out of the rest
  return s
    .split(/(`+[^`]*`+)/)
    .map((part, i) => (i % 2 ? part.replace(/^`+|`+$/g, "") : part.replace(/(?<![\p{L}\p{N}])[*_]+|[*_]+(?![\p{L}\p{N}])/gu, "")))
    .join("");
}

/** A number and what it counts: "1 pipeline", "2,310 pipelines". */
export const counted = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;

/** A write-up without its first heading where that only repeats *title*, which the page has already set above it. */
export function withoutTitle(text: string, title: string): string {
  const first = /^\s*#[ \t]+(.+?)[ \t]*#*[ \t]*(?:\r?\n|$)/.exec(text);
  const same = (s: string) => withoutMarkers(s).replace(/\s+/g, " ").trim().toLowerCase();
  return first && same(first[1]) === same(title) ? text.slice(first[0].length) : text;
}

/**
 * Whether what stands between two dollars holds a link, so that they are prices: "$5 [margins](cb:chart/margins) or $6".
 * "$E[r_i](1+g)$" holds none. As chartbook.writers.stored reads it (_LINK_IN_MATH).
 */
export const holdsALink = (body: string) =>
  /(?<!\\)\]\(<?(?:[a-z][a-z0-9+.-]+:|\.{0,2}\/|#|[^()\s]*\.(?:md|html?|ipynb)\b)|(?:^|\s)!?\[[^[\]]+\]\([^()\s]+\)/i.test(body);
