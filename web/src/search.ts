// The site's search: names first, then tags, descriptions and IDs, then the words of
// write-ups, site pages and notebooks' markdown. Pure functions, tested by Node (test/search.test.ts).
import type { Rec } from "./data";

/** Everything a record's pages say in words: its write-up, its pipeline's site pages, a notebook's markdown. */
export function textOf(r: Rec): string {
  const pages = r.pages && typeof r.pages === "object" ? Object.values(r.pages) : [];
  return [r.docs_text, r.search_text, ...pages].filter((v): v is string => typeof v === "string").join("\n\n");
}

const lowered = new WeakMap<Rec, string>();
function wordsOf(r: Rec) {
  let w = lowered.get(r);
  if (w === undefined) lowered.set(r, (w = textOf(r).toLowerCase()));
  return w;
}

/** How well a record matches *q* (lowercased): 0 is best; -1 is no match. 5 is a match in its text only. */
export function score(r: Rec, q: string) {
  const name = r.name.toLowerCase();
  if (name.startsWith(q)) return 0;
  if (name.includes(q)) return 1;
  if ((r.tags ?? []).some((t) => t.toLowerCase().includes(q))) return 2;
  if ((r.description ?? "").toLowerCase().includes(q)) return 3;
  if (r.id.toLowerCase().includes(q)) return 4;
  if (wordsOf(r).includes(q)) return 5;
  return -1;
}

const plain = (s: string) =>
  s
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1") // a link or picture: its words
    .replace(/<[^>]*>|\{[^}]*\}|[#*_`>]/g, "")
    .replace(/\s+/g, " ");

/** The words around the first place a record's text says *q*, for a result found in its text only. */
export function snippet(r: Rec, q: string): { before: string; match: string; after: string } | undefined {
  const text = plain(textOf(r));
  const at = text.toLowerCase().indexOf(q);
  if (at < 0 || !q) return undefined;
  const start = Math.max(0, at - 50);
  const end = at + q.length + 90;
  return {
    before: (start > 0 ? "…" : "") + text.slice(start, at).trimStart(),
    match: text.slice(at, at + q.length),
    after: text.slice(at + q.length, end).trimEnd() + (end < text.length ? "…" : ""),
  };
}

/** The records that match *query*, best first, at most *limit*; a match in the text only carries its snippet. */
export function search(records: Rec[], query: string, limit = 12): (Rec & { _snippet?: ReturnType<typeof snippet> })[] {
  const q = query.trim().toLowerCase();
  return records
    .map((r) => [score(r, q), r] as const)
    .filter(([n]) => n >= 0)
    .sort((a, b) => a[0] - b[0])
    .slice(0, limit)
    .map(([n, r]) => (n === 5 ? { ...r, _snippet: snippet(r, q) } : r));
}
