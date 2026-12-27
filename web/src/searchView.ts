// What the search page is asked for, in its address: Back from a result, a reload or a copied link brings it
// back. Pure, tested by Node (test/searchView.test.ts).

export type View = { query: string; kinds: Set<string>; pipeSet: Set<string>; tag: string | null; sort: "relevance" | "name" };
export type Asked = { q?: string; kind?: string; pipeline?: string; tag?: string; sort?: string };

const listed = (v?: string) => new Set((v ?? "").split(",").filter(Boolean));

export const viewOf = (a: Asked): View => ({
  query: a.q ?? "",
  kinds: listed(a.kind),
  pipeSet: listed(a.pipeline),
  tag: a.tag || null,
  sort: a.sort === "name" ? "name" : "relevance",
});

export const askedBy = (v: View): Asked => ({
  q: v.query || undefined,
  kind: [...v.kinds].join(",") || undefined,
  pipeline: [...v.pipeSet].join(",") || undefined,
  tag: v.tag ?? undefined,
  sort: v.sort === "name" ? "name" : undefined,
});

/** What a list page is asked for in its address, by the same names: `q`, `pipeline`, `tag`, `format`, `sort`. */
export type Listed = Record<string, string | undefined>;

const textOf = (a: Listed) =>
  JSON.stringify(
    Object.entries(a)
      .filter(([, v]) => v)
      .sort(([x], [y]) => (x < y ? -1 : 1)),
  );

/**
 * Tells an address the page wrote itself from one somebody went to. The router brings each back a moment
 * later, some of them never: one that comes back late must not undo what was typed since, and one that
 * was somebody's must be shown.
 */
export class Addresses {
  private last: string;
  private written = new Set<string>();

  constructor(first: Listed) {
    this.last = textOf(first);
  }

  /** The page writes *asked* to the address. */
  wrote(asked: Listed) {
    const text = textOf(asked);
    if (text === this.last) return; // nothing changes, and nothing comes back
    this.last = text;
    this.written.add(text);
  }

  /** The address is now *asked*: whether the page is to show it. */
  came(asked: Listed): boolean {
    const text = textOf(asked);
    if (text === this.last) {
      this.written.clear(); // all that was written before it has been, or never comes
      return false;
    }
    if (this.written.delete(text)) return false;
    this.written.clear();
    this.last = text;
    return true;
  }
}
