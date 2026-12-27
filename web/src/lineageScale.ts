export const DEFAULT_NODE_BUDGET = 36;
export const TRACE_DEFAULT_HOPS = 2;
export const TRACE_NODE_CAP = 32;

export type MinimalRec = {
  id: string;
  kind: string;
  name: string;
  description?: string;
  pipeline?: string;
  inputs?: string[];
  dependencies?: { id: string }[];
};

export type InitialLineageCounts = {
  dataCount: number;
  tableCount: number;
  outputCount: number;
  claimCount: number;
  pipelineCount: number;
  isCatalog: boolean;
  scopedToPipeline: boolean;
  budget?: number;
};

export type InitialLineageState = {
  viewMode: "pipelines" | "assets";
  showClaims: boolean;
  showTables: boolean;
  showOutputs: boolean;
  autoHidden: string[];
};

/**
 * Progressive shedding for large Lineage graphs:
 * 1. Hide claims when > 6
 * 2. Hide charts & models when still above budget
 * 3. Hide tables when still above budget
 * 4. Default to Pipelines view in multi-pipeline catalogs if still above budget
 */
export function computeInitialLineageState(counts: InitialLineageCounts): InitialLineageState {
  const budget = counts.budget ?? DEFAULT_NODE_BUDGET;
  const showClaims = counts.claimCount > 0 && counts.claimCount <= 6;
  let showTables = true;
  let showOutputs = true;
  const autoHidden: string[] = [];

  if (counts.claimCount > 6) autoHidden.push("claims");

  const visible = () =>
    counts.dataCount +
    (showTables ? counts.tableCount : 0) +
    (showOutputs ? counts.outputCount : 0) +
    (showClaims ? counts.claimCount : 0);

  if (visible() > budget && showOutputs && counts.outputCount > 0) {
    showOutputs = false;
    autoHidden.push("charts & models");
  }
  if (visible() > budget && showTables && counts.tableCount > 0) {
    showTables = false;
    autoHidden.push("tables");
  }

  const viewMode =
    counts.isCatalog && !counts.scopedToPipeline && counts.pipelineCount > 1 && visible() > budget
      ? "pipelines"
      : "assets";

  return { viewMode, showClaims, showTables, showOutputs, autoHidden };
}

export type PipelineGraphNode = {
  id: string;
  label: string;
  sub: string;
  description?: string;
};

export function buildPipelineGraph(
  pipelineRecs: readonly MinimalRec[],
  allRecs: readonly MinimalRec[],
): { nodes: PipelineGraphNode[]; edges: [string, string][] } {
  const byId = new Map(allRecs.map((r) => [r.id, r]));
  const pipeIds = new Set(pipelineRecs.map((p) => p.id));

  const counts = new Map<string, { data: number; tables: number; charts: number; models: number; claims: number }>();
  for (const p of pipelineRecs) {
    counts.set(p.id, { data: 0, tables: 0, charts: 0, models: 0, claims: 0 });
  }

  const edgeSet = new Set<string>();
  const edges: [string, string][] = [];
  const pushEdge = (src: string, dst: string) => {
    if (src === dst || !pipeIds.has(src) || !pipeIds.has(dst)) return;
    const k = `${src}\u0000${dst}`;
    if (!edgeSet.has(k)) {
      edgeSet.add(k);
      edges.push([src, dst]);
    }
  };

  for (const r of allRecs) {
    const dstPipe = r.pipeline;
    if (!dstPipe || !pipeIds.has(dstPipe)) continue;
    const c = counts.get(dstPipe)!;
    if (r.kind === "Dataframe") c.data++;
    else if (r.kind === "Table") c.tables++;
    else if (r.kind === "Chart") c.charts++;
    else if (r.kind === "Model") c.models++;
    else if (r.kind === "Claim") c.claims++;

    for (const inp of r.inputs ?? []) {
      const target = byId.get(inp);
      let srcPipe = target?.pipeline;
      if (!srcPipe && inp.includes(":")) {
        const prefix = inp.slice(0, inp.indexOf(":"));
        if (pipeIds.has(prefix)) srcPipe = prefix;
      }
      if (srcPipe) pushEdge(srcPipe, dstPipe);
    }
  }

  for (const p of pipelineRecs) {
    for (const dep of p.dependencies ?? []) {
      pushEdge(dep.id, p.id);
    }
  }

  const nodes: PipelineGraphNode[] = pipelineRecs.map((p) => {
    const c = counts.get(p.id)!;
    const parts: string[] = [];
    if (c.data) parts.push(`${c.data} data`);
    if (c.tables) parts.push(`${c.tables} ${c.tables === 1 ? "table" : "tables"}`);
    if (c.charts) parts.push(`${c.charts} ${c.charts === 1 ? "chart" : "charts"}`);
    if (c.models) parts.push(`${c.models} ${c.models === 1 ? "model" : "models"}`);
    if (c.claims) parts.push(`${c.claims} ${c.claims === 1 ? "claim" : "claims"}`);
    return {
      id: p.id,
      label: p.name,
      sub: parts.length ? parts.join(" · ") : "Pipeline",
      description: p.description,
    };
  });

  return { nodes, edges };
}

/**
 * Bounded directional BFS cone around focusId (upstream via fullUp, downstream via fullDown)
 * up to maxHops and maxNodes. Explicitly expandedIds are always included even past maxNodes.
 */
export function boundedTraceCone(
  focusId: string,
  fullUp: Map<string, string[]>,
  fullDown: Map<string, string[]>,
  expandedIds: ReadonlySet<string>,
  maxHops = TRACE_DEFAULT_HOPS,
  maxNodes = TRACE_NODE_CAP,
): { keep: Set<string>; truncated: boolean } {
  const keep = new Set<string>([focusId]);
  const upSet = new Set<string>([focusId]);
  const downSet = new Set<string>([focusId]);
  let upFrontier: string[] = [focusId];
  let downFrontier: string[] = [focusId];

  for (let hop = 0; hop < maxHops && (upFrontier.length > 0 || downFrontier.length > 0) && keep.size < maxNodes; hop++) {
    const nextUp: string[] = [];
    for (const id of upFrontier) {
      for (const nxt of fullUp.get(id) ?? []) {
        if (!upSet.has(nxt) && (keep.has(nxt) || keep.size < maxNodes)) {
          keep.add(nxt);
          upSet.add(nxt);
          nextUp.push(nxt);
        }
      }
    }
    const nextDown: string[] = [];
    for (const id of downFrontier) {
      for (const nxt of fullDown.get(id) ?? []) {
        if (!downSet.has(nxt) && (keep.has(nxt) || keep.size < maxNodes)) {
          keep.add(nxt);
          downSet.add(nxt);
          nextDown.push(nxt);
        }
      }
    }
    upFrontier = nextUp;
    downFrontier = nextDown;
  }

  for (const eid of expandedIds) {
    keep.add(eid);
  }

  let truncated = false;
  for (const id of upSet) {
    for (const u of fullUp.get(id) ?? []) {
      if (!keep.has(u)) {
        truncated = true;
        break;
      }
    }
    if (truncated) break;
  }
  if (!truncated) {
    for (const id of downSet) {
      for (const d of fullDown.get(id) ?? []) {
        if (!keep.has(d)) {
          truncated = true;
          break;
        }
      }
      if (truncated) break;
    }
  }

  return { keep, truncated };
}

/** How wide a box of the lineage is: what fits the drawing's width, and never so narrow that its name is lost (it scrolls then). */
export function nodeWidth(width: number, layers: number, gap: number, pad: number): number {
  const fits = (width - pad * 2 - gap * (layers - 1)) / layers;
  return layers <= 3 ? Math.min(250, fits) : Math.max(180, Math.min(250, fits));
}

const DRAWN = new Set(["Dataframe", "Table", "Claim", "Chart", "Model"]);

/**
 * Whether a pipeline's lineage has a line to draw: something of it made from something, or read by another's. A
 * catalog draws what it has a record of; a pipeline's own site draws its sources and what it reads elsewhere too.
 */
export function hasLineage(records: (MinimalRec & { providers?: string[]; sources?: string[] })[], pipeline: string, isCatalog: boolean): boolean {
  const owner = new Map(records.map((r) => [r.id, r.pipeline]));
  return records.some((r) => {
    if (!DRAWN.has(r.kind)) return false;
    const inputs = (r.inputs ?? []).filter((i) => !isCatalog || owner.has(i));
    if (r.pipeline !== pipeline) return inputs.some((i) => owner.get(i) === pipeline);
    return inputs.length > 0 || (!isCatalog && r.kind === "Dataframe" && (r.providers ?? r.sources ?? []).length > 0);
  });
}
