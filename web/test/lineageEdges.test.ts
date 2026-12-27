// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { drawnEdges, edgePath } from "../src/lineageEdges.ts";

const inputs: Record<string, string[]> = {
  "p:chart/rmse": ["p:table/rmse"],
  "p:table/rmse": ["f:table/eval"],
  "f:table/eval": ["y:dataframe/curve", "f:claim/a"],
  "f:claim/a": ["f:table/eval"], // a cycle through boxes no one draws
  "y:dataframe/curve": [],
  "p:chart/alone": ["p:claim/none"],
  "p:claim/none": [],
};
const of = (id: string) => inputs[id] ?? [];
const boxes = new Set(["y:dataframe/curve", "p:chart/rmse", "p:chart/alone"]);

test("a chart made from a table made from another pipeline's data is drawn from that data, not as an island", () => {
  const edges: [string, string][] = [
    ["p:table/rmse", "p:chart/rmse"],
    ["p:claim/none", "p:chart/alone"],
  ];
  assert.deepEqual(drawnEdges(edges, (id) => boxes.has(id), of), [["y:dataframe/curve", "p:chart/rmse"]]);
});

test("an edge between two boxes stays, once; an edge into no box goes", () => {
  const edges: [string, string][] = [
    ["y:dataframe/curve", "p:chart/rmse"],
    ["y:dataframe/curve", "p:chart/rmse"],
    ["p:table/rmse", "p:chart/rmse"],
    ["y:dataframe/curve", "p:table/rmse"],
  ];
  assert.deepEqual(drawnEdges(edges, (id) => boxes.has(id), of), [["y:dataframe/curve", "p:chart/rmse"]]);
});

test("following stops at the nearest box: what is above it is that box's own line", () => {
  const more = { ...inputs, "y:dataframe/curve": ["y:dataframe/raw"] };
  const drawn = new Set([...boxes, "y:dataframe/raw"]);
  const edges: [string, string][] = [["p:table/rmse", "p:chart/rmse"]];
  assert.deepEqual(drawnEdges(edges, (id) => drawn.has(id), (id) => more[id] ?? []), [["y:dataframe/curve", "p:chart/rmse"]]);
});

test("a line past a column goes through a gap between its boxes, never behind one", () => {
  const columns = [{ x: 0, tops: [6] }, { x: 300, tops: [6, 70] }, { x: 600, tops: [6] }];
  const d = edgePath({ x: 230, y: 31 }, { x: 600, y: 31 }, columns, 230, 50);
  const across = /([\d.]+),([\d.]+) L([\d.]+),([\d.]+)/.exec(d)!.slice(1).map(Number);
  assert.deepEqual([across[0], across[2]], [300, 530]);
  assert.equal(across[1], across[3]);
  for (const top of columns[1].tops) assert.ok(across[1] < top || across[1] > top + 50, `${across[1]} is behind the box at ${top}`);
  // nothing in the way, or no column between: one plain curve
  assert.equal(edgePath({ x: 230, y: 31 }, { x: 300, y: 95 }, columns, 230, 50).includes("L"), false);
  assert.equal(edgePath({ x: 230, y: 31 }, { x: 600, y: 31 }, [columns[0], { x: 300, tops: [200] }, columns[2]], 230, 50).includes("L"), false);
});
