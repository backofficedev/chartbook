import { describe, it, test } from "node:test";
import assert from "node:assert/strict";
import { BOX_LEAST, boundedTraceCone, buildPipelineGraph, computeInitialLineageState, GAP_LEAST, hasLineage, lineageColumns } from "../src/lineageScale.ts";

describe("computeInitialLineageState", () => {
  it("shows everything in assets view for a small catalog", () => {
    const s = computeInitialLineageState({
      dataCount: 4,
      tableCount: 3,
      outputCount: 10,
      claimCount: 4,
      pipelineCount: 2,
      isCatalog: true,
      scopedToPipeline: false,
    });
    assert.equal(s.viewMode, "assets");
    assert.equal(s.showClaims, true);
    assert.equal(s.showTables, true);
    assert.equal(s.showOutputs, true);
    assert.deepEqual(s.autoHidden, []);
  });

  it("hides claims when > 6 while keeping assets view within budget", () => {
    const s = computeInitialLineageState({
      dataCount: 4,
      tableCount: 5,
      outputCount: 20,
      claimCount: 66,
      pipelineCount: 6,
      isCatalog: true,
      scopedToPipeline: false,
    });
    assert.equal(s.viewMode, "assets");
    assert.equal(s.showClaims, false);
    assert.equal(s.showTables, true);
    assert.equal(s.showOutputs, true);
    assert.deepEqual(s.autoHidden, ["claims"]);
  });

  it("sheds charts & models when outputs push visible nodes over budget", () => {
    const s = computeInitialLineageState({
      dataCount: 12,
      tableCount: 10,
      outputCount: 40,
      claimCount: 50,
      pipelineCount: 8,
      isCatalog: true,
      scopedToPipeline: false,
    });
    assert.equal(s.viewMode, "assets");
    assert.equal(s.showClaims, false);
    assert.equal(s.showOutputs, false);
    assert.equal(s.showTables, true);
    assert.deepEqual(s.autoHidden, ["claims", "charts & models"]);
  });

  it("defaults to pipelines view in a very large multi-pipeline catalog", () => {
    const s = computeInitialLineageState({
      dataCount: 45,
      tableCount: 20,
      outputCount: 80,
      claimCount: 120,
      pipelineCount: 15,
      isCatalog: true,
      scopedToPipeline: false,
    });
    assert.equal(s.viewMode, "pipelines");
    assert.equal(s.showClaims, false);
    assert.equal(s.showOutputs, false);
    assert.equal(s.showTables, false);
    assert.deepEqual(s.autoHidden, ["claims", "charts & models", "tables"]);
  });

  it("stays in assets view when scoped to a single pipeline even if huge", () => {
    const s = computeInitialLineageState({
      dataCount: 50,
      tableCount: 10,
      outputCount: 20,
      claimCount: 30,
      pipelineCount: 15,
      isCatalog: true,
      scopedToPipeline: true,
    });
    assert.equal(s.viewMode, "assets");
  });
});

describe("buildPipelineGraph", () => {
  it("counts a model as a model, not as a chart", () => {
    const all = [
      { id: "org/a", kind: "Pipeline", name: "A" },
      { id: "org/a:model/m", kind: "Model", name: "M", pipeline: "org/a" },
    ];
    const { nodes } = buildPipelineGraph([all[0]], all);
    assert.match(JSON.stringify(nodes[0]), /1 model/);
    assert.doesNotMatch(JSON.stringify(nodes[0]), /chart/);
  });

  it("builds pipeline nodes with asset counts and deduplicated cross-pipeline edges", () => {
    const pipes = [
      { id: "org/a", kind: "Pipeline", name: "Upstream A", description: "Source A" },
      { id: "org/b", kind: "Pipeline", name: "Downstream B" },
    ];
    const all = [
      ...pipes,
      { id: "org/a:data/d1", kind: "Dataframe", name: "D1", pipeline: "org/a" },
      { id: "org/a:chart/c1", kind: "Chart", name: "C1", pipeline: "org/a", inputs: ["org/a:data/d1"] },
      {
        id: "org/b:table/t1",
        kind: "Table",
        name: "T1",
        pipeline: "org/b",
        inputs: ["org/a:data/d1", "org/a:chart/c1"],
      },
      {
        id: "org/b:claim/k1",
        kind: "Claim",
        name: "K1",
        pipeline: "org/b",
        inputs: ["org/a:data/d1", "org/b:table/t1"],
      },
    ];
    const g = buildPipelineGraph(pipes, all);
    assert.equal(g.nodes.length, 2);
    assert.equal(g.nodes[0].sub, "1 data · 1 chart");
    assert.equal(g.nodes[1].sub, "1 table · 1 claim");
    assert.deepEqual(g.edges, [["org/a", "org/b"]]);
  });

  it("adds edges from pipeline-level dependencies even without asset inputs", () => {
    const pipes = [
      { id: "org/a", kind: "Pipeline", name: "Upstream A" },
      { id: "org/b", kind: "Pipeline", name: "Downstream B", dependencies: [{ id: "org/a" }] },
    ];
    const g = buildPipelineGraph(pipes, pipes);
    assert.deepEqual(g.edges, [["org/a", "org/b"]]);
  });
});

describe("boundedTraceCone", () => {
  it("enforces maxHops and maxNodes and reports truncated", () => {
    const up = new Map<string, string[]>([
      ["n1", ["u1"]],
      ["u1", ["u2"]],
      ["u2", ["u3"]],
    ]);
    const down = new Map<string, string[]>([
      ["n1", ["d1", "d2"]],
      ["d1", ["d3"]],
      ["d3", ["d4"]],
    ]);

    const hopLimited = boundedTraceCone("n1", up, down, new Set(), 1, 20);
    assert.deepEqual([...hopLimited.keep].sort(), ["d1", "d2", "n1", "u1"].sort());
    assert.equal(hopLimited.truncated, true);

    const nodeLimited = boundedTraceCone("n1", up, down, new Set(), 5, 3);
    assert.equal(nodeLimited.keep.size, 3);
    assert.equal(nodeLimited.truncated, true);

    const expanded = boundedTraceCone("n1", up, down, new Set(["d2", "u2", "d3", "u3", "d4"]), 1, 3);
    assert.equal(expanded.keep.has("u3"), true);
    assert.equal(expanded.keep.has("d4"), true);
    assert.equal(expanded.truncated, false);
  });

  it("walks directionally so tracing a chart does not pull in unrelated siblings on a shared dataframe", () => {
    const up = new Map<string, string[]>([
      ["chart_a", ["df_shared"]],
      ["chart_b", ["df_shared"]],
      ["df_shared", ["src"]],
    ]);
    const down = new Map<string, string[]>([
      ["src", ["df_shared"]],
      ["df_shared", ["chart_a", "chart_b"]],
      ["chart_a", ["claim_a"]],
    ]);
    const cone = boundedTraceCone("chart_a", up, down, new Set(), 2, 32);
    assert.deepEqual([...cone.keep].sort(), ["chart_a", "claim_a", "df_shared", "src"].sort());
    assert.equal(cone.keep.has("chart_b"), false);
    assert.equal(cone.truncated, false);
  });
});

test("the boxes of a lineage are as wide as fits, and scroll before their names are lost", () => {
  const needs = (width: number, layers: number) => {
    const { box, gap } = lineageColumns(width, layers, 24);
    return 48 + layers * box + (layers - 1) * gap;
  };
  assert.deepEqual(lineageColumns(1040, 3, 24), { box: 250, gap: 68 });
  assert.deepEqual(lineageColumns(1200, 4, 24), { box: 237, gap: 68 });
  // four columns in the 874 px a 1280 px window leaves, and in the 804 px of a 1210 px one: they needed 972, and scrolled
  assert.ok(needs(874, 4) <= 874, String(needs(874, 4)));
  assert.ok(needs(804, 4) <= 804, String(needs(804, 4)));
  assert.deepEqual(lineageColumns(874, 4, 24), { box: 164.5, gap: 56 });
  // the columns close up first, the boxes narrow next, and neither past its least: then it scrolls
  assert.deepEqual(lineageColumns(760, 5, 24), { box: BOX_LEAST, gap: GAP_LEAST });
  assert.ok(needs(760, 5) > 760);
  for (const width of [760, 800, 874, 1000, 1400]) for (const layers of [1, 2, 3, 4, 5, 8]) {
    const { box, gap } = lineageColumns(width, layers, 24);
    assert.ok(box > 0 && box <= 250 && gap >= GAP_LEAST && gap <= 68, `${width} ${layers}: ${box} ${gap}`);
    if (layers > 3) assert.ok(box >= BOX_LEAST, `${width} ${layers}: ${box}`);
  }
});

test("a pipeline that reads nothing and is read by nothing has no lineage to draw", () => {
  const alone = [{ id: "a:x", kind: "Dataframe", pipeline: "a", inputs: [] }, { id: "a:chart/c", kind: "Chart", pipeline: "a" }];
  assert.equal(hasLineage(alone as any, "a", true), false);
  assert.equal(hasLineage([...alone, { id: "b:chart/d", kind: "Chart", pipeline: "b", inputs: ["a:x"] }] as any, "a", true), true);
  // a source is drawn on the pipeline's own site alone, and an input a catalog has no record of is not drawn there
  const sourced = [{ ...alone[0], providers: ["FRED"] }, { ...alone[1], inputs: ["z:gone"] }];
  assert.equal(hasLineage(sourced as any, "a", true), false);
  assert.equal(hasLineage(sourced as any, "a", false), true);
});
