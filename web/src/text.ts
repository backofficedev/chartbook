// Small pure helpers for text and dates the pages show. Tested by Node (test/text.test.ts).
import { own } from "./own.ts";

/** A URL part decoded, or as written where it is not a valid escape (`#%E0%A4`): never a thrown URIError. */
export function safeDecode(s: string): string {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
}

/** A heading's words as GitHub makes its anchor of them: lower case, a hyphen for a space, no punctuation, and any letter kept. */
export function headingSlug(words: string): string {
  return words.trim().toLowerCase().replace(/[^\p{L}\p{M}\p{N}\p{Pc}\- ]/gu, "").replace(/ /g, "-");
}

/** Where a link's `#name` goes among a text's headings, by their words in order: GitHub calls the second of one name `name-1`. -1 for none. */
export function headingNamed(name: string, headings: string[]): number {
  const wanted = name.toLowerCase();
  const met = new Map<string, number>();
  return headings.findIndex((words) => {
    const slug = headingSlug(words);
    const before = met.get(slug) ?? 0;
    met.set(slug, before + 1);
    return (before ? `${slug}-${before}` : slug) === wanted;
  });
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

/**
 * The day a value of the data is on, as the data has it: `2025-01-01T23:30:00-05:00` is 1 January for a reader in any
 * place. As a moment it was the 2nd east of New York, beside a preview that said the 1st.
 */
export const dayOf = (iso: string): string => /^\d{4}-\d{2}-\d{2}(?=[T ])/.exec(iso)?.[0] ?? iso;

/** The year a date string names, read from its text where it starts with one. */
export function yearOf(iso: string): number {
  const y = /^(\d{4})(?!\d)/.exec(iso);
  return y ? Number(y[1]) : localDate(iso).getFullYear();
}

/** A run of `*` or `_` at an end of a word */
const A_MARKER = /(?<![\p{L}\p{N}])[*_]+|[*_]+(?![\p{L}\p{N}])/gu;
/** One alone between two words of a line marks nothing: 2 * 3 */
const aloneIn = (s: string, at: number, run: string) => /[^\s*_][ \t]+$/.test(s.slice(Math.max(0, at - 20), at)) && /^[ \t]+[^\s*_]/.test(s.slice(at + run.length, at + run.length + 20));

/**
 * Markdown's emphasis and code markers taken out, the words kept: `` `repo_rate` `` is repo_rate,
 * **bold** is bold, and an underscore or asterisk inside a word (fed_funds_rate, 2*3) stays.
 */
export function withoutMarkers(s: string): string {
  // a code span's inside is as written (`__init__`, `**kwargs`); emphasis is taken out of the rest
  return s
    .split(/(`+[^`]*`+)/)
    .map((part, i) => (i % 2 ? part.replace(/^`+|`+$/g, "") : part.replace(A_MARKER, (run, at: number) => (aloneIn(part, at, run) ? run : ""))))
    .join("");
}

/** A number and what it counts: "1 pipeline", "2,310 pipelines". */
export const counted = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString("en-US")} ${n === 1 ? one : many}`;

/** What is said under a list cut to its first *shown* of *all*: "20 of 100 rows"; nothing where all of it is there. */
export const cutWords = (shown: number, all: number, one: string): string | undefined => (all > shown ? `${shown} of ${counted(all, one)}` : undefined);

/** Several facts on one line, "5 charts · 3 tables": where it wraps, the dot ends a line and never begins one. */
export const dotted = (parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join("\u00a0· ");

const KIND_WORDS: Record<string, string> = { chart: "Chart", claim: "Claim", file: "Files", model: "Model", note: "Note", notebook: "Notebook", table: "Table" };

/**
 * An asset of another pipeline by its ID alone, on a site that has no page of it: "macrolab/treasury_curve:yields_wide"
 * is yields_wide, data from macrolab/treasury_curve; an ID with no colon is a pipeline's.
 */
export function upstreamWords(id: string): { name: string; from: string; kind: string } {
  const colon = id.indexOf(":");
  if (colon < 0) return { name: id.split("/").pop() || id, from: id.includes("/") ? id : "", kind: "Pipeline" };
  const rest = id.slice(colon + 1);
  const slash = rest.indexOf("/");
  const kind = slash < 0 ? "Data" : own(KIND_WORDS, rest.slice(0, slash));
  return { name: (kind && slash >= 0 ? rest.slice(slash + 1) : rest) || id, from: id.slice(0, colon), kind: kind ?? "Asset" };
}

/** A formula between dollars, `$x$` or `$$x$$`, by the site's rules for a dollar that is money. */
const FORMULA = /(?<!\\)\$\$(?:\\.|[^$\\])+?\$\$|(?<!\\)\$(?!\s)(?:\\.|[^$\n\\])+?(?<!\s)\$(?!\d)/g;

/** Text as pieces: its words, and the TeX of each formula in it. */
export function mathParts(text: string): { t: "text" | "math"; v: string }[] {
  const out: { t: "text" | "math"; v: string }[] = [];
  let at = 0;
  for (const m of text.matchAll(FORMULA)) {
    if (holdsALink(m[0])) continue;
    if (m.index > at) out.push({ t: "text", v: text.slice(at, m.index) });
    out.push({ t: "math", v: m[0].replace(/^\$+|\$+$/g, "") });
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push({ t: "text", v: text.slice(at) });
  return out;
}

/** What stands for a formula where it is not drawn: in a search result, which is words */
export const A_FORMULA = "[formula]";
/** Text with each formula said to be one: TeX is no words. */
export const withoutFormulas = (text: string) => (text.includes("$") ? mathParts(text).map((p) => (p.t === "math" ? A_FORMULA : p.v)).join("") : text);

const NAMED: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

/**
 * Text with HTML's character references read as the characters they stand for. A write-up from a
 * store comes with its punctuation written so (stored.inert_markdown: "150&#44;000"), which the page
 * draws as "150,000": the search reads it as the page shows it.
 */
export function decodeReferences(text: string): string {
  return text.replace(/&(#\d{1,7}|#x[0-9a-f]{1,6}|[a-z]{2,6});/gi, (whole, ref: string) => {
    if (ref[0] !== "#") return own(NAMED, ref.toLowerCase()) ?? whole;
    const code = ref[1] === "x" || ref[1] === "X" ? parseInt(ref.slice(2), 16) : parseInt(ref.slice(1), 10);
    return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : whole;
  });
}

/**
 * A write-up without its first heading where that only repeats *title*, which the page has already set above it.
 *
 * @param stored Whether the text is from a store: its headings are a level lower there, and its punctuation is written
 * as character references.
 */
export function withoutTitle(text: string, title: string, stored = false): string {
  const first = (stored ? /^\s*##?[ \t]+(.+?)[ \t]*#*[ \t]*(?:\r?\n|$)/ : /^\s*#[ \t]+(.+?)[ \t]*#*[ \t]*(?:\r?\n|$)/).exec(text);
  const same = (s: string) => withoutMarkers(decodeReferences(s)).replace(/\s+/g, " ").trim().toLowerCase();
  return first && same(first[1]) === same(title) ? text.slice(first[0].length) : text;
}

/**
 * Whether what stands between two dollars holds a link, so that they are prices: "$5 [margins](cb:chart/margins) or $6".
 * "$E[r_i](1+g)$" holds none. As chartbook.writers.stored reads it (_LINK_IN_MATH).
 */
export const holdsALink = (body: string) =>
  /(?<!\\)\]\(<?(?:[a-z][a-z0-9+.-]+:|\.{0,2}\/|#|[^()\s]*\.(?:md|html?|ipynb)\b)|(?:^|\s)!?\[[^[\]]+\]\([^()\s]+\)/i.test(body);

/** A column's type in one short naming, the preview's: "float64" is f64, "datetime64[ns]" datetime, "object" str. */
export function shortDtype(t: string): string {
  const number = /^(float|int|uint)(\d+)$/i.exec(t);
  if (number) return number[1][0].toLowerCase() + number[2];
  if (/^datetime/i.test(t)) return "datetime";
  if (/^(object|string|str|large_string|utf8)$/i.test(t)) return "str";
  return /^bool(ean)?$/i.test(t) ? "bool" : t;
}

/** A file set's types with how many of each, the most first: ".txt (3), .pdf (1)". */
export function kindsWords(extensions: Record<string, number> | undefined): string {
  return Object.entries(extensions ?? {})
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([ext, n]) => `${ext || "no ending"} (${n.toLocaleString("en-US")})`)
    .join(", ");
}

/** A chart's publication as its entry writes it, `[words](https://…)` or words alone: a link only to a web address. */
export function publicationOf(written: string): { words: string; href?: string } {
  const m = /^\s*\[([^\]]+)\]\((\S+)\)\s*$/.exec(written);
  if (!m) return { words: written };
  return /^https?:\/\//i.test(m[2]) ? { words: m[1], href: m[2] } : { words: m[1] };
}

/**
 * Where a cross-link the writer resolved goes when it is no route of this site: a catalog on the web, or the site
 * of an earlier snapshot, which a catalog keeps under versions/. Any other address is none.
 */
export function crossHref(href: string | undefined): string | undefined {
  return href && /^(https?:\/\/|versions\/)/i.test(href) ? href : undefined;
}

/** What a page gathers of claims and tables, before how their reviews stand: "Its 1 claim is", "Of its 5 claims and tables:". */
export function claimsAndTablesLead(claims: number, tables: number): string {
  if (claims + tables === 1) return `Its ${claims ? "1 claim" : "1 table"} is`;
  if (!tables) return `Of its ${claims.toLocaleString("en-US")} claims:`;
  if (!claims) return `Of its ${tables.toLocaleString("en-US")} tables:`;
  return `Of its ${(claims + tables).toLocaleString("en-US")} claims and tables:`;
}

/** What a site is, for the line under its name: nothing where the name says it, as "My Catalog" does of a catalog. */
export function kindUnderName(name: string, kind: string): string | undefined {
  return new RegExp(`\\b${kind}\\b`, "i").test(name) ? undefined : kind;
}

/** Whether a site is open on the computer that built it, from its files or its own server: whoever reads it there can add to it. */
export const openedAtHome = (at: { protocol: string; hostname: string }) =>
  at.protocol === "file:" || ["localhost", "127.0.0.1", "[::1]"].includes(at.hostname);

/** A claim's text without the charts it shows, for a list, a search or a place that draws none: `![](cb:chart/yields?x_range=2024..)` is not words. The caption typed for one stays. */
export const withoutCharts = (text: string): string =>
  text.replace(/!\[((?:\\.|[^\]\\\n]){0,2000})\]\(cb:[^)\s]{1,2000}\)/g, (_, caption: string) => caption.replace(/\\(.)/g, "$1")).trim();
