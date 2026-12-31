// The hue a pipeline has everywhere it appears. No page here: tested on its own.

/** How many categorical hues the palette has (--s1 to --s8 in index.css). */
export const HUES = 8;

/** What this reads of a pipeline's record (data.Rec). */
interface Pipeline {
  id: string;
  snapshots?: { made_at?: string }[];
}

/** The hue an ID asks for, 0 to 7, by the ID alone (FNV-1a, its halves folded together). */
export function hueOf(id: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 0x01000193) >>> 0;
  return ((h >>> 16) ^ (h & 0xffff)) % HUES;
}

/** When a pipeline came: its oldest snapshot. One with none comes last. */
const since = (p: Pipeline) => (p.snapshots ?? []).reduce((first, s) => (s.made_at && (!first || s.made_at < first) ? s.made_at : first), "") || "~";

/**
 * The hue of each pipeline of a site, by its ID.
 *
 * Each has the hue its ID asks for. With a few pipelines, two often ask for the same one: the pipeline that came
 * first has it, and the later one takes the next that is free. Past eight, where none is, the hues that the fewest
 * have are the free ones, so eighteen pipelines are two or three to a hue. They are given in the order the pipelines
 * came: a project added to a catalog changes the hue of none that was there.
 */
export function huesOf(pipelines: Pipeline[]): Map<string, number> {
  const found = new Map<string, number>();
  const having = new Map(Array.from({ length: HUES }, (_, hue) => [hue, 0]));
  const when = new Map(pipelines.map((p) => [p.id, since(p)]));
  const order = [...pipelines].sort((a, b) => {
    const [x, y] = [when.get(a.id)!, when.get(b.id)!];
    return x !== y ? (x < y ? -1 : 1) : a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  });
  for (const { id } of order) {
    let hue = hueOf(id);
    const fewest = Math.min(...having.values());
    while (having.get(hue)! > fewest) hue = (hue + 1) % HUES;
    having.set(hue, fewest + 1);
    found.set(id, hue);
  }
  return found;
}
