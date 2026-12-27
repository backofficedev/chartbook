/** The lines of a lineage drawing, where only some records have a box. */

/**
 * Each edge whose end has a box, with an input that has none (a table or a claim a chart is made from)
 * followed up to the nearest inputs that have one: a chart made from a table made from a dataframe is
 * drawn from the dataframe, not as an island. Followed as far as it goes, each record once, so a cycle
 * ends; an input with no box above it draws nothing. Each line once, in the order first found.
 */
export function drawnEdges(
  edges: readonly (readonly [string, string])[],
  drawn: (id: string) => boolean,
  inputsOf: (id: string) => readonly string[],
): [string, string][] {
  const out: [string, string][] = [];
  const seen = new Set<string>();
  const add = (a: string, b: string) => {
    const key = `${a}\u0000${b}`;
    if (a !== b && !seen.has(key)) (seen.add(key), out.push([a, b]));
  };
  for (const [a, b] of edges) {
    if (!drawn(b)) continue;
    if (drawn(a)) {
      add(a, b);
      continue;
    }
    const visited = new Set<string>([a]);
    const queue = [a];
    while (queue.length) {
      for (const i of inputsOf(queue.shift()!)) {
        if (visited.has(i)) continue;
        visited.add(i);
        if (drawn(i)) add(i, b);
        else queue.push(i);
      }
    }
  }
  return out;
}

export type Point = { x: number; y: number };

/**
 * The line from a box's right side to another's left side, as an SVG path. In a column it only passes, it
 * goes through the gap between two boxes nearest its way: drawn straight, it ran behind a box and
 * looked like that box's own line. *columns* are each column's left edge and its boxes' tops.
 */
export function edgePath(from: Point, to: Point, columns: { x: number; tops: number[] }[], boxW: number, boxH: number): string {
  const GAP = 7; // half the space between two boxes of a column
  let at = from;
  let d = `M${from.x},${from.y}`;
  const curve = (p: Point) => {
    const mx = (at.x + p.x) / 2;
    d += ` C${mx},${at.y} ${mx},${p.y} ${p.x},${p.y}`;
    at = p;
  };
  for (const { x, tops } of columns) {
    if (x < from.x || x + boxW > to.x) continue;
    const straight = from.y + ((to.y - from.y) * (x + boxW / 2 - from.x)) / (to.x - from.x);
    const inBox = (y: number) => tops.some((t) => y > t - GAP && y < t + boxH + GAP);
    if (!inBox(straight)) continue;
    const ways = tops.flatMap((t) => [Math.max(2, t - GAP), t + boxH + GAP]).filter((y) => !tops.some((t) => y > t - 2 && y < t + boxH + 2));
    if (!ways.length) continue;
    const y = ways.reduce((a, b) => (Math.abs(b - straight) < Math.abs(a - straight) ? b : a));
    curve({ x, y });
    d += ` L${x + boxW},${y}`;
    at = { x: x + boxW, y };
  }
  curve(to);
  return d;
}
