// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { drawnEdges } from "../src/lineageEdges.ts";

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
