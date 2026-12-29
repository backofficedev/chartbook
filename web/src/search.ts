// The site's search: names first, then tags, descriptions and IDs, then the words of
// write-ups, site pages and notebooks' markdown. Pure functions, tested by Node (test/search.test.ts).
import type { Rec } from "./data";
import { A_FORMULA, decodeReferences, holdsALink, withoutFormulas, withoutMarkers } from "./text.ts";

export { decodeReferences };

// Letters that are not a letter and an accent to Unicode, though a reader types them so
const PLAIN: Record<string, string> = { ł: "l", ø: "o", đ: "d", ß: "ss" };

/**
 * Text as the search compares it: lowercase, Latin accents taken off, so that "zurich" finds "Zürich" and
 * "Zürich" finds "Zurich". Only the accents U+0300 to U+036F: a mark of another script is part of its letter.
 */
export function folded(s: string): string {
  return s.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").normalize("NFC").replace(/[łøđß]/g, (c) => PLAIN[c]);
}

/** Everything a record's pages say in words: its write-up, its pipeline's site pages, a notebook's markdown. */
export function textOf(r: Rec): string {
  const pages = r.pages && typeof r.pages === "object" ? Object.values(r.pages) : [];
  return [r.body, r.docs_text, r.search_text, ...pages].filter((v): v is string => typeof v === "string").join("\n\n");
}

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

/** How well a record matches *q* (folded): 0 is best; -1 is no match. 1.5 is a dataset with a column of that very name, 4.5 with a column that has it in its name; 5 is a match in its text only. */
export function score(r: Rec, q: string) {
  if (/^#\S/.test(q)) return (r.tags ?? []).some((t) => `#${folded(t)}`.startsWith(q) || `#${folded(t).replace(/\s+/g, "-")}`.startsWith(q)) ? 2 : -1; // as the site writes a tag, or with hyphens
  const name = folded(r.name);
  if (name.startsWith(q)) return 0;
  if (name.includes(q)) return 1;
  if (q && columnsOf(r).includes(`\n${q}\n`)) return 1.5;
  if ((r.tags ?? []).some((t) => folded(t).includes(q))) return 2;
  if (folded(r.description ?? "").includes(q)) return 3;
  if (folded(r.id).includes(q)) return 4;
  if (q && !q.includes("\n") && columnsOf(r).includes(q)) return 4.5;
  if (wordsOf(r).includes(q)) return 5;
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

/** Where *text* first says the folded *q*, as an index of *text* itself (folding can change a string's length: İ, ß). */
function find(text: string, q: string): number {
  if (!q) return -1;
  const whole = folded(text);
  if (whole.length === text.length && !/[ßİ\u0300-\u036f]/.test(text)) return whole.indexOf(q); // as nearly always: unit for unit
  let all = "";
  const from: number[] = []; // where in the text each folded unit came from
  for (let i = 0; i < text.length; ) {
    const ch = String.fromCodePoint(text.codePointAt(i)!);
    const low = folded(ch);
    for (let k = 0; k < low.length; k++) from.push(i);
    all += low;
    i += ch.length;
  }
  const hit = all.indexOf(q);
  return hit < 0 ? -1 : from[hit];
}

/** How many units of *text* from *at* the folded *q* covers, an accent written after its last letter included. */
function matched(text: string, at: number, q: string): number {
  let units = 0;
  let i = at;
  while (i < text.length) {
    const ch = String.fromCodePoint(text.codePointAt(i)!);
    const n = folded(ch).length;
    if (units >= q.length && n) break;
    units += n;
    i += ch.length;
  }
  return i - at;
}

/** The words about a link whose address says *q* and whose words do not: the link's words are what is marked. */
function aroundLink(text: string, q: string) {
  for (const m of q ? text.matchAll(/!?\[[^\]]*\]\(([^)]*)\)/g) : []) {
    const match = asSaid(m[0]).trim();
    if (!match || !folded(decodeReferences(m[1])).includes(q)) continue;
    const before = asSaid(text.slice(0, m.index));
    const after = asSaid(text.slice(m.index + m[0].length));
    return { before: (before.length > 50 ? "…" : "") + before.slice(-50).trimStart(), match, after: after.slice(0, 90).trimEnd() + (after.length > 90 ? "…" : "") };
  }
  return undefined;
}

/** The words around the first place a record's text says *q*, for a result found in its text only. */
export function snippet(r: Rec, q: string): { before: string; match: string; after: string } | undefined {
  // the markup taken out first, then the references read: a store's "&#60;" is a "<" of the text, not a tag
  // and a formula is said to be one: its TeX is shown only where that is what was searched for
  const whole = plain(textOf(r));
  let text = decodeReferences(withoutFormulas(whole));
  let at = q && A_FORMULA.includes(q) ? -1 : find(text, q);
  if (at < 0) {
    text = decodeReferences(whole);
    at = find(text, q);
  }
  if (at < 0) {
    const linked = aroundLink(textOf(r), q);
    if (linked) return linked;
    // what was searched for is markup itself (a `{role}`, a `#`): the words around it as written
    text = decodeReferences(textOf(r)).replace(/\s+/g, " ");
    at = find(text, q);
  }
  if (at < 0 || !q) return undefined;
  const start = Math.max(0, at - 50);
  const end = at + q.length + 90;
  return {
    before: (start > 0 ? "…" : "") + text.slice(start, at).trimStart(),
    match: text.slice(at, at + matched(text, at, q)),
    after: text.slice(at + matched(text, at, q), end).trimEnd() + (end < text.length ? "…" : ""),
  };
}

/** A record found, with what of it said so where its own line does not: the words around it, or the dataset's column. */
export type Found = Rec & { _snippet?: ReturnType<typeof snippet>; _column?: ReturnType<typeof columnHit> };

const found = (r: Rec, rank: number, q: string): Found =>
  rank === 5 ? { ...r, _snippet: snippet(r, q) } : rank === 1.5 || rank === 4.5 ? { ...r, _column: columnHit(r, q) } : r;

/** The records that match *query*, best first, at most *limit*; a match in the text or a column only carries what says so. */
export function search(records: Rec[], query: string, limit = 12): Found[] {
  const q = folded(query.trim());
  return records
    .map((r) => [score(r, q), r] as const)
    .filter(([n]) => n >= 0)
    .sort((a, b) => a[0] - b[0])
    .slice(0, limit)
    .map(([n, r]) => found(r, n, q));
}

/** Whether a record's words hold what a list page's filter box says: its title, name, description, tags and ID, as the page shows them. */
export function matchesFilter(r: { id: string; name?: string; description?: string; title?: string; tags?: string[] }, q: string): boolean {
  if (!q) return true;
  return folded(decodeReferences(`${r.title ?? ""} ${r.name ?? ""} ${r.description ?? ""} ${(r.tags ?? []).join(" ")} ${r.id}`)).includes(folded(q));
}

function isSubsequence(needle: string, haystack: string): boolean {
  if (!needle) return false;
  let j = 0;
  for (let i = 0; i < haystack.length && j < needle.length; i++) {
    if (haystack[i] === needle[j]) j++;
  }
  return j === needle.length;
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

/**
 * The words of a search, each of which a record has to say, in any order: what spaces part, and the `_` and `-` of an
 * ID typed with either ("forecast-band" finds `forecast_band`). A tag (`#us-rates`) keeps its hyphens.
 */
export function queryWords(q: string): string[] {
  return q.split(q.startsWith("#") ? /\s+/ : /[\s_-]+/).filter(Boolean);
}

function fuzzyOrTokenScore(r: Rec, q: string, tokens: string[]): { rank: number; snippetToken?: string } {
  if (!q) return { rank: 0 };
  const exact = score(r, q);
  if (exact >= 0) return { rank: exact };
  if (tokens.length > 1) {
    const name = folded(r.name);
    const tags = folded((r.tags ?? []).join(" "));
    const desc = folded(r.description ?? "");
    const id = folded(r.id);
    const words = wordsOf(r);
    const meta = `${name} ${tags} ${desc} ${id}`;
    const columns = columnsOf(r);
    if (tokens.every((t) => meta.includes(t) || columns.includes(t) || words.includes(t))) {
      const textTok = tokens.find((t) => !meta.includes(t));
      return { rank: 6, snippetToken: textTok };
    }
  }
  const compact = q.replace(/\s+/g, "");
  const localId = folded(r.id.split("/").pop() ?? r.id);
  if (compact.length >= 3 && (isSubsequence(compact, folded(r.name)) || isSubsequence(compact, localId))) {
    return { rank: 7 };
  }
  return { rank: -1 };
}

export function advancedSearch(records: Rec[], opts: AdvancedSearchOpts = {}): AdvancedSearchResult {
  const q = folded((opts.query ?? "").trim());
  const tokens = queryWords(q);
  const kinds = opts.kinds;
  const pipeSet = opts.pipelines;
  const tag = opts.tag ?? null;
  const sort = opts.sort ?? "relevance";

  const textMatched: { r: Rec; rank: number; snippetToken?: string }[] = [];
  for (const r of records) {
    if (r.kind === "Catalog") continue;
    const hit = fuzzyOrTokenScore(r, q, tokens);
    if (hit.rank >= 0) textMatched.push({ r, rank: hit.rank, snippetToken: hit.snippetToken });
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

  filtered.sort((a, b) => {
    if (sort === "relevance" && a.rank !== b.rank) return a.rank - b.rank;
    return a.r.name.localeCompare(b.r.name);
  });

  const items = filtered.map(({ r, rank, snippetToken }) => {
    if (rank === 6 && snippetToken) return found(r, columnHit(r, snippetToken) ? 4.5 : 5, snippetToken);
    return found(r, rank, q);
  });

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
