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
