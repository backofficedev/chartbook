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
 * The line from a box's right side to another's left side, as an SVG path. One that would run behind a box of
 * a column it only passes goes through the gap nearest its way there: drawn straight, it looked like that
 * box's own line. *columns* are each column's left edge and its boxes' tops.
 */
export function edgePath(from: Point, to: Point, columns: { x: number; tops: number[] }[], boxW: number, boxH: number): string {
  const GAP = 7; // half the space between two boxes of a column
  const curve = (a: Point, b: Point) => ` C${(a.x + b.x) / 2},${a.y} ${(a.x + b.x) / 2},${b.y} ${b.x},${b.y}`;
  const start = `M${from.x},${from.y}`;
  const passed = columns.filter(({ x }) => x >= from.x && x + boxW <= to.x);
  const behind = (x: number, y: number) =>
    passed.some((c) => x >= c.x && x <= c.x + boxW && c.tops.some((t) => y > t - 2 && y < t + boxH + 2));
  let clear = true;
  for (let i = 1; i < 60 && clear; i++) {
    const t = i / 60;
    const u = 1 - t;
    // the curve's own points: its two middle ones are half way across, level with either end
    const x = u ** 3 * from.x + 3 * u * t * ((from.x + to.x) / 2) + t ** 3 * to.x;
    const y = (u ** 3 + 3 * u * u * t) * from.y + (3 * u * t * t + t ** 3) * to.y;
    clear = !behind(x, y);
  }
  if (clear) return start + curve(from, to);
  // Level through every column on the way, so that it rises and falls only between two of them
  let at = from;
  let d = start;
  for (const { x, tops } of passed) {
    const way = from.y + ((to.y - from.y) * (x + boxW / 2 - from.x)) / (to.x - from.x);
    const open = (y: number) => y >= 2 && !tops.some((t) => y > t - 2 && y < t + boxH + 2);
    const ways = [way, ...tops.flatMap((t) => [Math.max(2, t - GAP), t + boxH + GAP])].filter(open);
    const y = ways.length ? ways.reduce((a, b) => (Math.abs(b - way) < Math.abs(a - way) ? b : a)) : way;
    d += `${curve(at, { x, y })} L${x + boxW},${y}`;
    at = { x: x + boxW, y };
  }
  return d + curve(at, to);
}
