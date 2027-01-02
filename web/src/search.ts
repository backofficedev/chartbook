// The site's search: names first, then what a claim says, then tags, descriptions and IDs, then the words of
// write-ups, site pages and notebooks' markdown. Pure functions, tested by Node (test/search.test.ts).
// `chartbook search` finds by the same rule (src/chartbook/search.py): test/search_cases.json asks both for one order.
import type { Rec } from "./data";
import { chartWords } from "./chartLines.ts";
import { keyColumns, rowKey } from "./claimValues.ts";
import { A_FORMULA, decodeReferences, holdsALink, withoutCharts, withoutFormulas, withoutMarkers } from "./text.ts";

export { decodeReferences };

/**
 * Words so common that a search neither asks a record for them nor marks them, unless they are all that was typed.
 * What was typed is still found whole with them in it ("curve at the end"). STOP_WORDS in src/chartbook/search.py is the same list.
 */
export const STOP_WORDS = ["a", "an", "and", "at", "in", "of", "the", "to"];

/**
 * How well a record matches, best first; -1 is no match. A record "says" a search where it has what was typed, as
 * typed; it "has each word" where each word of it starts a word there, in any order. RANKS in src/chartbook/search.py is the same table.
 */
export const RANKS = {
  name_starts: 0, // its name begins with what was typed
  name_says: 1,
  name_words: 1.1, // its name has each word
  claim_says: 1.2, // a claim's body, or the key of one of its values: what a claim says is what it is
  claim_words: 1.3, // a claim's name, body and keys have each word
  column: 1.5, // a dataset or a table has a column of that very name, or a table a row of that very key
  tag: 2,
  description: 3,
  id: 4,
  column_part: 4.5, // a column's name or a row's key says it
  source: 4.6, // its source or provider is called so, or a link to one ends in that code (DGS10)
  maintainer: 4.7, // a pipeline that this person maintains, or contributes to
  maintained: 4.8, // and what that pipeline makes
  text: 5, // its write-up, its pipeline's pages, a notebook's markdown, or a chart's note, lines and bands say it
  words: 6, // each word is somewhere in the record
  letters: 7, // the letters typed, in order and close together, in its name or the last part of its ID
} as const;

// Letters that are not a letter and an accent to Unicode, though a reader types them so
const PLAIN: Record<string, string> = { ł: "l", ø: "o", đ: "d", ß: "ss" };

/**
 * Text as the search compares it: lowercase, Latin accents taken off, so that "zurich" finds "Zürich" and
 * "Zürich" finds "Zurich". Only the accents U+0300 to U+036F: a mark of another script is part of its letter.
 */
export function folded(s: string): string {
  return s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").normalize("NFC").replace(/[łøđß]/g, (c) => PLAIN[c]);
}

/** The texts a record's pages say, in order. Those of a chart (its note, its bands, what it draws) are words as they are; the others are written in markdown. */
function textsOf(r: Rec): { text: string; words?: true }[] {
  const pages = r.pages && typeof r.pages === "object" ? Object.values(r.pages) : [];
  const drawn = r.kind === "Chart" ? chartWords(r).join(" · ") : "";
  const written = [r.docs_text, r.search_text, ...pages].filter((v): v is string => typeof v === "string" && v !== "");
  const body = typeof r.body === "string" ? withoutCharts(r.body) : "";
  return [...(body ? [{ text: body }] : []), ...(drawn ? [{ text: drawn, words: true as const }] : []), ...written.map((text) => ({ text }))];
}

/** Everything a record's pages say in words: its write-up, its pipeline's site pages, a notebook's markdown, a chart's note and the names of what it draws. */
export const textOf = (r: Rec): string => textsOf(r).map((t) => t.text).join("\n\n");

/** What is looked for in a text: where *at* finds it, which is where it starts a word; and for what was typed whole, *anywhere* it is. */
type Sought = { first: string; at: RegExp; anywhere?: string };

/** A search as it is asked of every record: what was typed, folded, and each of its words. */
export type Query = { q: string; whole: Sought; words: Sought[] };

const NOT_IN_A_WORD = "(?<![\\p{L}\\p{N}])";
const asWritten = (s: string) => s.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");

/**
 * The words of a search that a record is asked for, in any order: what spaces part, without the common words
 * (STOP_WORDS) unless there is nothing else. A tag (`#us-rates`) and a word with a hyphen stay one word.
 */
export function queryWords(q: string): string[] {
  const typed = q.split(/\s+/).filter(Boolean);
  const said = typed.filter((w) => !STOP_WORDS.includes(w));
  return said.length ? said : typed;
}

/** A word where it starts a word of a text. One typed with `-` or `_` is found written with either, or a space: "ten-year" finds `ten_year` and "ten year". */
function wordSought(word: string): Sought {
  const parts = word.split(/[_-]+/).filter(Boolean);
  const said = parts.length ? parts : [word];
  return { first: said[0], at: new RegExp(NOT_IN_A_WORD + said.map(asWritten).join("[\\s_-]+"), "u") };
}

/** What *typed* asks for. */
export function queryOf(typed: string): Query {
  const q = folded(typed.trim());
  return { q, whole: { first: q, at: new RegExp(NOT_IN_A_WORD + asWritten(q), "u"), anywhere: q }, words: queryWords(q).map(wordSought) };
}

/** Whether a folded *text* has what is sought. */
const has = (text: string, s: Sought) => text.includes(s.first) && (s.at.test(text) || (s.anywhere !== undefined && text.includes(s.anywhere)));

const lowered = new WeakMap<Rec, string>();
function wordsOf(r: Rec) {
  let w = lowered.get(r);
  if (w === undefined) lowered.set(r, (w = folded(decodeReferences(textOf(r)))));
  return w;
}

const columned = new WeakMap<Rec, string>();
/** A dataset's column names, folded, one per line: a site has them already, so finding one adds nothing to it. */
function columnsOf(r: Rec): string {
  let c = columned.get(r);
  if (c === undefined) {
    const columns = r.kind === "Dataframe" && Array.isArray(r.columns) ? (r.columns as { name?: unknown }[]) : [];
    columned.set(r, (c = `\n${columns.map((x) => folded(String(x?.name ?? "")).replace(/\n/g, " ")).join("\n")}\n`));
  }
  return c;
}

/** The column of a dataset a search says, the one it names whole before one it is a part of; and how many it is in. */
export function columnHit(r: Rec, q: string): { name: string; more: number } | undefined {
  if (!q || !columnsOf(r).includes(q)) return undefined;
  const hits = (r.columns as { name: string }[]).filter((c) => folded(String(c.name)).includes(q));
  const best = hits.find((c) => folded(c.name) === q) ?? hits.find((c) => folded(c.name).startsWith(q)) ?? hits[0];
  return best && { name: best.name, more: hits.length - 1 };
}

/** What a record is found by that its own line does not say: a table's column, row or value, a source, or who maintains it. */
type Part = { what: "Column" | "Row" | "Value" | "Source" | "Maintainer" | "Contributor"; name: string };
/** Of a pipeline's records, by its ID: who maintains it, and who else worked on it. */
export type Keepers = Map<string, Part[]>;

const texts = (v: unknown): string[] => (Array.isArray(v) ? v : [v]).filter((x): x is string => typeof x === "string" && x.trim() !== "");

export function keepersOf(records: Rec[]): Keepers {
  const found: Keepers = new Map();
  for (const r of records)
    if (r.kind === "Pipeline")
      found.set(r.id, [...texts(r.maintainer).map((name) => ({ what: "Maintainer" as const, name })), ...texts(r.contributors).map((name) => ({ what: "Contributor" as const, name }))]);
  return found;
}

/** The series or file a link to a source ends in: `https://fred.stlouisfed.org/series/DGS10` is DGS10. Its site and folders are no name of the data. */
export function codeOf(link: string): string {
  const path = link.replace(/^[a-z][a-z0-9+.-]*:\/\/[^/]*/i, "").replace(/#.*$/, "").replace(/\/+$/, "");
  return decodeURIComponentOr(path.split(/[/=]/).pop() ?? "");
}
const decodeURIComponentOr = (s: string) => {
  try {
    return decodeURIComponent(s);
  } catch {
    return s;
  }
};

type Parts = { table: Part[]; sources: Part[]; tabled: string[]; sourced: string[] };
const parts = new WeakMap<Rec, Parts>();
/** A table's columns, the keys of its rows and of its values; and what the data of a record comes from: its sources, its providers, and the code each link to one ends in. */
function partsOf(r: Rec): Parts {
  let p = parts.get(r);
  if (!p) {
    const table: Part[] = [];
    const t = r.kind === "Table" || r.kind === "Claim" ? (r.table as { columns?: unknown; rows?: unknown; key_col?: unknown; key_cols?: unknown } | undefined) : undefined;
    if (t && typeof t === "object") {
      for (const name of texts(t.columns)) table.push({ what: "Column", name });
      const keys = keyColumns(t);
      if (keys.length && Array.isArray(t.rows)) for (const row of t.rows) if (row && typeof row === "object") table.push({ what: "Row", name: rowKey(row, keys) });
    }
    if (r.kind === "Table" && r.values && typeof r.values === "object") for (const name of Object.keys(r.values)) table.push({ what: "Value", name });
    const sources = [...new Set([...texts(r.sources), ...texts(r.providers), ...texts(r.provider_links).map(codeOf).filter(Boolean)])].map((name) => ({ what: "Source" as const, name }));
    p = { table, sources, tabled: table.map((x) => folded(x.name)), sourced: sources.map((x) => folded(x.name)) };
    parts.set(r, p);
  }
  return p;
}

const keptBy = (r: Rec, keepers?: Keepers): Part[] => keepers?.get(r.kind === "Pipeline" ? r.id : (r.pipeline ?? "")) ?? [];

/** Of *among*, the one a search says where a word starts, the one it names whole first; and how many more of its kind say it. */
function saidBy(among: Part[], s: Sought): (Part & { more: number }) | undefined {
  const hits = among.filter((x) => s.at.test(folded(x.name)));
  const best = hits.find((x) => folded(x.name) === s.anywhere) ?? hits[0];
  return best && { ...best, more: hits.filter((x) => x.what === best.what).length - 1 };
}

/** A link's address, which a page does not show: `[4.26%](#ten_year)` says 4.26%. At most 300 characters, so that a `(` never closed costs little. */
const AN_ADDRESS = /\]\([^)\n]{0,300}\)/g;

/**
 * A record's ID, folded, each way it is written on a line of its own; and its last part (`_ids_of` in src/chartbook/search.py).
 * A dataset's ID is written with its kind, `acme/rates:dataframe/yields` as `chartbook search` prints it, and without,
 * `acme/rates:yields` as its page writes it in `data.load`: a search finds it by either. The last part is what follows
 * the last `/` or `:`, so that letters typed are never found across a pipeline's name and an asset's.
 */
function idsOf(r: Rec): { id: string; local: string } {
  const written = folded(String(r.id ?? ""));
  const colon = written.lastIndexOf(":");
  const owner = written.slice(0, Math.max(colon, 0));
  const local = written.slice(colon + 1);
  const forms = [written];
  if (colon >= 0 && r.kind === "Dataframe") {
    if (local.startsWith("dataframe/")) forms.push(`${owner}:${local.slice("dataframe/".length)}`);
    else if (!local.includes("/")) forms.push(`${owner}:dataframe/${local}`);
  }
  return { id: forms.join("\n"), local: local.split("/").pop() ?? local };
}

type Fields = { name: string; tags: string[]; tagged: string; description: string; id: string; local: string; body: string; keys: string[]; keyed: string };
const fields = new WeakMap<Rec, Fields>();
/** A record's own words, folded once: its name, tags, description and ID; and a claim's body as its page shows it, and the keys of its values. */
function fieldsOf(r: Rec): Fields {
  let f = fields.get(r);
  if (!f) {
    const claim = r.kind === "Claim";
    const tags = (r.tags ?? []).map((t) => folded(String(t)));
    const keys = claim && r.values && typeof r.values === "object" ? Object.keys(r.values).map(folded) : [];
    f = {
      name: folded(String(r.name ?? "")),
      tags,
      tagged: tags.map((t) => `#${t}`).join("\n"),
      description: folded(String(r.description ?? "")),
      ...idsOf(r),
      body: claim && typeof r.body === "string" ? folded(decodeReferences(withoutCharts(r.body).replace(AN_ADDRESS, "]"))) : "",
      keys,
      keyed: keys.join("\n"),
    };
    fields.set(r, f);
  }
  return f;
}

/** Of *names*, the one a search says: the one it names whole before one it is a part of; and how many more say it. */
function named(names: string[], s: Sought): { name: string; more: number } | undefined {
  const hits = names.filter((n) => has(folded(n), s));
  const best = hits.find((n) => folded(n) === s.anywhere) ?? hits.find((n) => s.anywhere !== undefined && folded(n).startsWith(s.anywhere)) ?? hits[0];
  return best === undefined ? undefined : { name: best, more: hits.length - 1 };
}

const columnNames = (r: Rec) => (r.kind === "Dataframe" && Array.isArray(r.columns) ? (r.columns as { name?: unknown }[]).filter((c) => typeof c?.name === "string").map((c) => c.name as string) : []);
const keyNames = (r: Rec) => (r.kind === "Claim" && r.values && typeof r.values === "object" ? Object.keys(r.values) : []);

/**
 * Whether *typed* is *text*, or a piece of it, with letters left out: its letters in order, and close together. That
 * is each of them the start of a word ("cyc", Current Yield Curve), or all within a stretch three times as long as
 * what was typed, twice from five letters on. Anywhere in a long name, nearly every word is to be found: "recession"
 * was, in "Unemployment Rate by Duration of Unemployment, ...". `_abbreviates` in src/chartbook/search.py is the same rule.
 */
function abbreviates(typed: string, text: string): boolean {
  if (!typed) return false;
  if ([...text.matchAll(/(?<![\p{L}\p{N}])[\p{L}\p{N}]/gu)].map((m) => m[0]).join("").includes(typed)) return true;
  const longest = typed.length * (typed.length < 5 ? 3 : 2);
  for (let begin = text.indexOf(typed[0]); begin >= 0; begin = text.indexOf(typed[0], begin + 1)) {
    let j = 0;
    for (let i = begin; i < text.length && i < begin + longest; i++) if (text[i] === typed[j] && ++j === typed.length) return true;
  }
  return false;
}

/** How well a record matches *q* (folded), by RANKS: 0 is best; -1 is no match. */
export function score(r: Rec, q: string, query: Query = queryOf(q), keepers?: Keepers): number {
  const f = fieldsOf(r);
  // a tag as the site writes it, or with hyphens
  if (/^#\S/.test(q) && f.tags.some((t) => `#${t}`.startsWith(q) || `#${t.replace(/\s+/g, "-")}`.startsWith(q))) return RANKS.tag;
  if (f.name.startsWith(q)) return RANKS.name_starts;
  if (f.name.includes(q)) return RANKS.name_says;
  const each = (...texts: string[]) => query.words.length > 0 && query.words.every((w) => texts.some((t) => has(t, w)));
  if (each(f.name)) return RANKS.name_words;
  if (r.kind === "Claim") {
    if (q && (f.body.includes(q) || f.keys.some((k) => k.includes(q)))) return RANKS.claim_says;
    if (each(f.name, f.body, f.keyed)) return RANKS.claim_words;
  }
  const columns = columnsOf(r);
  const { tabled, sourced } = partsOf(r);
  if (q && (columns.includes(`\n${q}\n`) || tabled.includes(q))) return RANKS.column;
  if (f.tags.some((t) => t.includes(q))) return RANKS.tag;
  if (f.description.includes(q)) return RANKS.description;
  if (f.id.includes(q)) return RANKS.id;
  if (q && ((!q.includes("\n") && columns.includes(q)) || tabled.some((t) => query.whole.at.test(t)))) return RANKS.column_part;
  if (q && sourced.some((t) => query.whole.at.test(t))) return RANKS.source;
  const kept = keptBy(r, keepers).map((k) => folded(k.name));
  if (q && kept.some((t) => query.whole.at.test(t))) return r.kind === "Pipeline" ? RANKS.maintainer : RANKS.maintained;
  const words = wordsOf(r);
  if (words.includes(q)) return RANKS.text;
  if (each(f.name, f.tagged, f.description, f.id, columns, f.keyed, words, ...tabled, ...sourced, ...kept)) return RANKS.words;
  const compact = q.replace(/\s+/g, "");
  if (compact.length >= 3 && (abbreviates(compact, f.name) || abbreviates(compact, f.local))) return RANKS.letters;
  return -1;
}

/** `$$...$$` over any lines, an amsmath environment with no dollars, or `$...$` in a line */
const A_WHOLE_FORMULA =
  /(?<!\\)\$\$(?:\\.|[^$\\])+?\$\$|\\begin\{(align|alignat|equation|gather|multline|eqnarray|flalign)(\*?)\}[^$]*?\\end\{\1\2\}|(?<!\\)\$(?!\s)(?:\\.|[^$\n\\])+?(?<!\s)\$(?!\d)/g;

/** A write-up's words as one line, its markup taken out; its formulas stay between their dollars, and its character references as they are. */
export const plain = (s: string) => {
  // A formula is kept as it is written: its braces and underscores are not markup
  const kept: string[] = [];
  return s
    .replace(/[\uE000\uE001]/g, "")
    .replace(A_WHOLE_FORMULA, (m) => (holdsALink(m) ? m : `\uE000${kept.push(m.startsWith("\\begin") ? `$$${m}$$` : m) - 1}\uE001`))
    .replace(/!?\[\]\(<?cb:([^)>]*)>?\)/g, (_, to: string) => to.split("/").pop() ?? "") // a link with no words of its own: what it names
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1") // a link or picture: its words
    .replace(/<[^>]*>|\{[^}]*\}|(?<!&)#|^[ \t]*>/gm, "") // a character reference's # is kept: it is read below
    .split("\n").map(withoutMarkers).join("\n") // emphasis and code markers; an underscore inside a word stays
    .replace(/\uE000(\d+)\uE001/g, (_, n: string) => kept[Number(n)] ?? "")
    .replace(/\s+/g, " ");
};

/** A write-up as words alone: a formula is said to be one */
const asSaid = (s: string) => decodeReferences(withoutFormulas(plain(s)));

/** *text* folded, and where in *text* each unit of that came from, with its length last: nothing where they are unit for unit. */
function foldedOf(text: string): { all: string; from?: number[] } {
  const whole = folded(text);
  if (whole.length === text.length && !/[ßİ\u0300-\u036f]/.test(text)) return { all: whole }; // as nearly always
  let all = "";
  const from: number[] = [];
  for (let i = 0; i < text.length; ) {
    const ch = String.fromCodePoint(text.codePointAt(i)!);
    const low = folded(ch);
    for (let k = 0; k < low.length; k++) from.push(i);
    all += low;
    i += ch.length;
  }
  from.push(text.length);
  return { all, from };
}

/** How many units of *text* from *at* so many folded *units* cover, an accent written after the last letter included. */
function matched(text: string, at: number, units: number): number {
  let seen = 0;
  let i = at;
  while (i < text.length) {
    const ch = String.fromCodePoint(text.codePointAt(i)!);
    const n = folded(ch).length;
    if (seen >= units && n) break;
    seen += n;
    i += ch.length;
  }
  return i - at;
}

/** Where *text* first says what is sought, and how much of *text* that is: where it starts a word before where it is inside one. */
function place(text: string, s: Sought): [number, number] | undefined {
  if (!s.first) return undefined;
  const { all, from } = foldedOf(text);
  if (!all.includes(s.first)) return undefined;
  const started = s.at.exec(all);
  const hit = started ? started.index : s.anywhere !== undefined ? all.indexOf(s.anywhere) : -1;
  if (hit < 0) return undefined;
  const at = from ? from[hit] : hit;
  return [at, matched(text, at, started ? started[0].length : s.anywhere!.length)];
}

/** A piece of a result's line: *marked* where a word of the search starts a word, or where the text says what was typed. */
export type Piece = { text: string; marked: boolean };

/** The words around a match: *match* is the first of them marked, and *pieces* is the whole line with every one. */
export type Snippet = { before: string; match: string; after: string; pieces: Piece[] };

/**
 * *text* from *from* to *to* in pieces: marked where what was typed, or a word of it, starts a word, and at *also*
 * whatever it is. A word is never marked inside another ("at" in "maturities"), nor a common word (STOP_WORDS) alone.
 */
function piecesOf(text: string, from: number, to: number, query: Query, also?: [number, number]): Piece[] {
  const first = Math.max(0, from - 1); // the character before says whether a word starts at *from*
  const last = Math.min(to, text.length);
  const { all, from: origin } = foldedOf(text.slice(first, last));
  const inText = (unit: number) => first + (origin ? origin[unit] : unit); // where in *text* a unit of the folded piece is
  const marks: [number, number][] = also ? [[Math.max(also[0], from), Math.min(also[1], last)]] : [];
  for (const s of [query.whole, ...query.words]) {
    if (!s.first || !all.includes(s.first)) continue;
    for (const m of all.matchAll(new RegExp(s.at.source, "gu"))) {
      if (!m[0]) break;
      const at = inText(m.index);
      if (at >= from) marks.push([at, Math.min(at + matched(text, at, m[0].length), last)]);
    }
  }
  marks.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  const pieces: Piece[] = [];
  let at = from;
  for (const [start, end] of marks) {
    if (end <= at) continue;
    if (start > at) pieces.push({ text: text.slice(at, start), marked: false });
    const begun = Math.max(start, at);
    if (pieces.length && pieces[pieces.length - 1].marked) pieces[pieces.length - 1].text += text.slice(begun, end);
    else pieces.push({ text: text.slice(begun, end), marked: true });
    at = end;
  }
  if (at < last) pieces.push({ text: text.slice(at, last), marked: false });
  return pieces;
}

/** A line of pieces cut as a result shows it: no space at either end, and "…" where the text goes on. */
function lined(pieces: Piece[], more: { before: boolean; after: boolean }): Piece[] {
  const line = pieces.map((p) => ({ ...p }));
  if (!line.length || line[0].marked) line.unshift({ text: "", marked: false });
  if (line[line.length - 1].marked) line.push({ text: "", marked: false });
  line[0].text = (more.before ? "…" : "") + line[0].text.trimStart();
  const end = line[line.length - 1];
  end.text = end.text.trimEnd() + (more.after ? "…" : "");
  return line.filter((p) => p.text);
}

/** The words about a link whose address has what is sought and whose words do not: the link's words are what is marked. */
function aroundLink(text: string, s: Sought, query: Query): Snippet | undefined {
  for (const m of s.first ? text.matchAll(/!?\[[^\]]*\]\(([^)]*)\)/g) : []) {
    const match = asSaid(m[0]).trim();
    if (!match || !has(folded(decodeReferences(m[1])), s)) continue;
    const before = asSaid(text.slice(0, m.index));
    const after = asSaid(text.slice(m.index + m[0].length));
    const pieces = [...piecesOf(before, Math.max(0, before.length - 50), before.length, query), { text: match, marked: true }, ...piecesOf(after, 0, 90, query)];
    return {
      before: (before.length > 50 ? "…" : "") + before.slice(-50).trimStart(),
      match,
      after: after.slice(0, 90).trimEnd() + (after.length > 90 ? "…" : ""),
      pieces: lined(pieces, { before: before.length > 50, after: after.length > 90 }),
    };
  }
  return undefined;
}

/** A record's text as a page says it, each form made once and only when asked for: its markup taken out, and its formulas said to be formulas. */
function shownOf(r: Rec) {
  let whole: string | undefined;
  let said: string | undefined;
  // what a chart draws is no markdown: the `*` of `100 * (dgs10 - dgs2)` is a times
  const each = (shown: (text: string) => string) => textsOf(r).map((t) => (t.words ? t.text : shown(t.text))).join(" ").replace(/\s+/g, " ");
  return {
    whole: () => (whole ??= each(plain)),
    // the markup taken out first, then the references read: a store's "&#60;" is a "<" of the text, not a tag
    // and a formula is said to be one: its TeX is shown only where that is what was searched for
    said: () => (said ??= decodeReferences(each((text) => withoutFormulas(plain(text))))),
  };
}

function snippetOf(r: Rec, s: Sought, query: Query, shown = shownOf(r)): Snippet | undefined {
  let text = shown.said();
  let hit = A_FORMULA.includes(s.first) ? undefined : place(text, s);
  if (!hit) {
    text = decodeReferences(shown.whole());
    hit = place(text, s);
  }
  if (!hit) {
    const linked = aroundLink(textOf(r), s, query);
    if (linked) return linked;
    // what was searched for is markup itself (a `{role}`, a `#`): the words around it as written
    text = decodeReferences(textOf(r)).replace(/\s+/g, " ");
    hit = place(text, s);
  }
  if (!hit) return undefined;
  const [at, length] = hit;
  const start = Math.max(0, at - 50);
  const end = at + length + 90;
  return {
    before: (start > 0 ? "…" : "") + text.slice(start, at).trimStart(),
    match: text.slice(at, at + length),
    after: text.slice(at + length, end).trimEnd() + (end < text.length ? "…" : ""),
    pieces: lined(piecesOf(text, start, end, query, [at, at + length]), { before: start > 0, after: end < text.length }),
  };
}

/**
 * The words around the first place a record's text says *q*, or else has a word of it, for a result found in its text
 * only. What was typed is marked where it is; a word of it only where it starts a word.
 */
export function snippet(r: Rec, q: string, query: Query = queryOf(q)): Snippet | undefined {
  const shown = shownOf(r);
  for (const s of [query.whole, ...query.words]) {
    const found = snippetOf(r, s, query, shown);
    if (found) return found;
  }
  return undefined;
}

/**
 * A record found, with what of it said so where its own line does not: the words around it, the dataset's column, the key
 * of a claim's value, or another part of it (*_by*): a table's column or row, a source, who maintains it.
 */
export type Found = Rec & { _snippet?: Snippet; _column?: ReturnType<typeof columnHit>; _key?: { name: string; more: number }; _by?: Part & { more: number } };

function found(r: Rec, rank: number, query: Query, keepers?: Keepers): Found {
  if (rank === RANKS.column || rank === RANKS.column_part) return r.kind === "Dataframe" ? { ...r, _column: columnHit(r, query.q) } : { ...r, _by: saidBy(partsOf(r).table, query.whole) };
  if (rank === RANKS.source) return { ...r, _by: saidBy(partsOf(r).sources, query.whole) };
  if (rank === RANKS.maintainer || rank === RANKS.maintained) return { ...r, _by: saidBy(keptBy(r, keepers), query.whole) };
  if (rank !== RANKS.claim_says && rank !== RANKS.claim_words && rank !== RANKS.text && rank !== RANKS.words) return r;
  const shown = shownOf(r);
  const whole = snippetOf(r, query.whole, query, shown);
  if (whole) return { ...r, _snippet: whole };
  // else the first word that the result's own line does not say: a dataset's column of that name, the words around it
  // (for a claim's key, the number its body gives for it), or the key of a claim's value
  const f = fieldsOf(r);
  for (const s of [query.whole, ...query.words]) {
    if ([f.name, f.tagged, f.description, f.id].some((line) => has(line, s))) continue;
    const column = named(columnNames(r), s);
    if (column) return { ...r, _column: column };
    const around = s === query.whole ? undefined : snippetOf(r, s, query, shown);
    if (around) return { ...r, _snippet: around };
    const key = named(keyNames(r), s);
    if (key) return { ...r, _key: key };
    const by = saidBy([...partsOf(r).table, ...partsOf(r).sources, ...keptBy(r, keepers)], s);
    if (by) return { ...r, _by: by };
  }
  return r;
}

/** The records that match *query*, best first, at most *limit*; a match in the text, a column or a key only carries what says so. */
export function search(records: Rec[], query: string, limit = 12): Found[] {
  const asked = queryOf(query);
  const keepers = keepersOf(records);
  return records
    .map((r) => [score(r, asked.q, asked, keepers), r] as const)
    .filter(([n]) => n >= 0)
    .sort((a, b) => a[0] - b[0])
    .slice(0, limit)
    .map(([n, r]) => found(r, n, asked, keepers));
}

/** Whether a record's words hold what a list page's filter box says: its title, name, description, tags and ID, as the page shows them. */
export function matchesFilter(r: { id: string; name?: string; description?: string; title?: string; tags?: string[] }, q: string): boolean {
  if (!q) return true;
  return folded(decodeReferences(`${r.title ?? ""} ${r.name ?? ""} ${r.description ?? ""} ${(r.tags ?? []).join(" ")} ${r.id}`)).includes(folded(q));
}

export type AdvancedSearchOpts = {
  query?: string;
  kinds?: Set<string>;
  pipelines?: Set<string>;
  tag?: string | null;
  sort?: "relevance" | "name";
};

export type AdvancedSearchResult = {
  items: Found[];
  kindCounts: Map<string, number>;
  pipelineCounts: Map<string, number>;
  tags: [string, number][];
};

export function advancedSearch(records: Rec[], opts: AdvancedSearchOpts = {}): AdvancedSearchResult {
  const query = queryOf(opts.query ?? "");
  const keepers = keepersOf(records);
  const kinds = opts.kinds;
  const pipeSet = opts.pipelines;
  const tag = opts.tag ?? null;
  const sort = opts.sort ?? "relevance";

  const textMatched: { r: Rec; rank: number }[] = [];
  for (const r of records) {
    if (r.kind === "Catalog") continue;
    const rank = score(r, query.q, query, keepers);
    if (rank >= 0) textMatched.push({ r, rank });
  }

  const kindCounts = new Map<string, number>();
  const pipelineCounts = new Map<string, number>();
  const tagCounts = new Map<string, number>();

  for (const { r } of textMatched) {
    const pid = r.pipeline ?? (r.kind === "Pipeline" ? r.id : undefined);
    const matchKind = !kinds?.size || kinds.has(r.kind);
    const matchPipe = !pipeSet?.size || (pid ? pipeSet.has(pid) : false);
    const matchTag = !tag || (r.tags ?? []).includes(tag);

    if (matchPipe && matchTag) kindCounts.set(r.kind, (kindCounts.get(r.kind) ?? 0) + 1);
    if (matchKind && matchTag && pid) pipelineCounts.set(pid, (pipelineCounts.get(pid) ?? 0) + 1);
    if (matchKind && matchPipe) {
      for (const t of r.tags ?? []) tagCounts.set(t, (tagCounts.get(t) ?? 0) + 1);
    }
  }

  const filtered = textMatched.filter(({ r }) => {
    if (kinds?.size && !kinds.has(r.kind)) return false;
    if (pipeSet?.size) {
      const pid = r.pipeline ?? (r.kind === "Pipeline" ? r.id : undefined);
      if (!pid || !pipeSet.has(pid)) return false;
    }
    if (tag && !(r.tags ?? []).includes(tag)) return false;
    return true;
  });

  // of two that match as well, by name and then by ID, as `chartbook search` lists them
  const inOrder = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);
  filtered.sort((a, b) => {
    if (sort === "relevance" && a.rank !== b.rank) return a.rank - b.rank;
    return inOrder(fieldsOf(a.r).name, fieldsOf(b.r).name) || inOrder(a.r.id, b.r.id);
  });

  const items = filtered.map(({ r, rank }) => found(r, rank, query, keepers));

  const tags = [...tagCounts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  return { items, kindCounts, pipelineCounts, tags };
}

/**
 * The pipelines a search offers to narrow it by, at most *most*: those chosen first, then those with the most of what was
 * found. One with none of it is offered only when all are; the rest are counted in *more*.
 */
export function pipelinesOffered<P extends { id: string; name: string }>(
  pipelines: P[], counts: Map<string, number>, chosen: Set<string>, most: number,
): { offered: P[]; more: number } {
  const count = (p: P) => counts.get(p.id) ?? 0;
  const ordered = [...pipelines].sort((a, b) => Number(chosen.has(b.id)) - Number(chosen.has(a.id)) || count(b) - count(a) || a.name.localeCompare(b.name));
  const all = pipelines.length <= most;
  const offered = all ? ordered : ordered.filter((p, i) => chosen.has(p.id) || (i < most && count(p) > 0));
  return { offered, more: pipelines.length - offered.length };
}
