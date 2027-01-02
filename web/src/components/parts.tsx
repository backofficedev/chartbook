import { isGone } from "../gone";
import { counted, dotted, upstreamWords } from "../text";
import { labelShift, yearsWithRoom, yearTicks } from "../coverage";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { ArrowUpRight, GitCommitHorizontal, Search, X } from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { ago, byId, changedIn, fmtDataDate, fmtDate, fmtDateTime, fmtInt, linkOf, pipelineColor, pipelineOf, pipelines, records, site, usedBy, type Rec, type Snapshot } from "../data";
import { boundedTraceCone, buildPipelineGraph, computeInitialLineageState, lineageColumns } from "../lineageScale";
import { drawnEdges, edgePath } from "../lineageEdges";
import { fit } from "../paper";
import { advancedSearch } from "../search";
import { assetChangeWords, changeWordsGrown, grownWords, notNamed, severalStores } from "../snapshotWords";
import { ChartPreview } from "./Thumb";
import { Badge, cx, RecLink } from "./ui";

export function ChartCard({ r, showPipeline = true }: { r: Rec; showPipeline?: boolean }) {
  const p = pipelineOf(r);
  return (
    <RecLink
      r={r}
      className="group flex flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-card transition duration-200 hover:-translate-y-0.5 hover:border-line-strong hover:shadow-pop"
    >
      <div className="border-b border-line bg-gradient-to-b from-surface to-surface-2/60 px-2 pt-2">
        <ChartPreview r={r} height={136} />
      </div>
      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-[15px] font-semibold leading-snug tracking-tight text-ink">{r.name}</h3>
          <ArrowUpRight className="mt-0.5 size-4 shrink-0 text-ink-3 opacity-0 transition group-hover:opacity-100" />
        </div>
        <p className="mt-1.5 line-clamp-2 text-[13px] leading-relaxed text-ink-3">{r.description}</p>
        <div className="mt-auto flex items-center justify-between gap-2 pt-4 text-[12px] text-ink-3">
          {showPipeline && p ? (
            <span className="flex min-w-0 items-center gap-1.5">
              <span className="size-1.5 shrink-0 rounded-full" style={{ background: pipelineColor(p.id) }} />
              <span className="truncate">{p.name}</span>
            </span>
          ) : (
            <span>{r.frequency}</span>
          )}
          {/* when the chart's file was last written, and said to be that: alone, a month read as where the data ends */}
          {r.location?.modified_at && (
            <span className="tnum shrink-0" title={`The chart was last made ${fmtDateTime(r.location.modified_at)}`}>
              Updated {fmtDate(r.location.modified_at, { month: "short", year: "numeric" })}
            </span>
          )}
        </div>
      </div>
    </RecLink>
  );
}

// ---- snapshots ------------------------------------------------------------------

/** How many of what a pipeline's snapshot changed are named under it, before the rest are folded; one alone is not folded */
const NAMED = 4;

/** One asset that a pipeline's snapshot changed, to its page, and what of it changed. */
function ChangedAsset({ x }: { x: { r: Rec; now: Snapshot; before?: Snapshot } }) {
  return (
    <li>
      <RecLink r={x.r} className="text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink" />
      <span className="tnum">: {assetChangeWords(x.now, x.before, fmtDataDate)}</span>
    </li>
  );
}

/** A pipeline's or an asset's snapshots, newest first. Under each of a pipeline's (*of*), what it changed is named. */
export function Snapshots({ snaps, of }: { snaps?: Snapshot[]; of?: Rec }) {
  const changed = useMemo(() => (of ? changedIn(of) : undefined), [of]);
  const stores = severalStores(snaps);
  if (!snaps?.length)
    return (
      <p className="text-[13.5px] text-ink-3">
        {site.mode === "catalog" ? "No snapshot of this yet." : "This site shows one version of the pipeline. The catalog lists its snapshots."}
      </p>
    );
  return (
    <ol className="relative">
      {snaps.map((s, i) => {
        const grown = grownWords(s, snaps[i + 1], fmtDataDate);
        const inIt = changed?.get(s.name) ?? [];
        const more = notNamed(s, inIt.length);
        const open = inIt.length > NAMED + 1 ? NAMED : inIt.length;
        return (
        <li key={s.name} className="relative flex gap-4 pb-5 last:pb-0">
          {i < snaps.length - 1 && <span className="absolute bottom-0 left-[9px] top-6 w-px bg-line" />}
          <span className={cx("relative mt-1 grid size-[19px] shrink-0 place-items-center rounded-full border bg-surface", i === 0 ? "border-accent" : "border-line-strong")}>
            <GitCommitHorizontal className={cx("size-3", i === 0 ? "text-accent" : "text-ink-3")} />
          </span>
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className="font-mono text-[12.5px] text-ink">{s.commit.slice(0, 7)}</span>
              <span className="text-[13px] text-ink-3" title={fmtDateTime(s.made_at)}>
                {ago(s.made_at)}
              </span>
              {stores && s.store && <span className="text-[13px] text-ink-3">in {s.store}</span>}
              {i === 0 && <Badge tone="accent">Newest</Badge>}
              {s.changed && <Badge tone="warn">Changed</Badge>}
              {s.href && (
                <a href={s.href} className="text-[12.5px] font-medium text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
                  Full site
                </a>
              )}
            </div>
            <div className="mt-0.5 text-[13px] text-ink-2">{changeWordsGrown(s, i === snaps.length - 1, grown)}</div>
            {s.let_through && <div className="mt-0.5 text-[13px] text-ink-2">{s.let_through}</div>}
            {inIt.length > 0 && (
              <ul className="mt-1 space-y-0.5 text-[13px] text-ink-3">
                {inIt.slice(0, open).map((x) => (
                  <ChangedAsset key={x.r.id} x={x} />
                ))}
                {inIt.length > open && (
                  <li>
                    <details>
                      <summary className="cursor-pointer hover:text-ink">and {inIt.length - open} more</summary>
                      <ul className="mt-0.5 space-y-0.5">
                        {inIt.slice(open).map((x) => (
                          <ChangedAsset key={x.r.id} x={x} />
                        ))}
                      </ul>
                    </details>
                  </li>
                )}
                {more && <li>{more}</li>}
              </ul>
            )}
            {(s.row_count != null || s.last) && (
              <div className="tnum mt-0.5 text-[12px] text-ink-3">
                {dotted([s.row_count != null && counted(s.row_count, "row"), s.last && `through ${fmtDataDate(s.last)}`])}
              </div>
            )}
          </div>
        </li>
        );
      })}
    </ol>
  );
}

// ---- coverage: where each column has values, in time ---------------------------

export function Coverage({ cov }: { cov: { from: string; to: string; columns: { name: string; start: number | null; end: number | null; fill: number; last?: string }[] } }) {
  const [hover, setHover] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const LIMIT = 14;
  const shown = all ? cov.columns : cov.columns.slice(0, LIMIT);
  const axis = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  useLayoutEffect(() => {
    const node = axis.current;
    if (!node) return;
    const measure = () => node.clientWidth && setWidth(node.clientWidth);
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(node);
    return () => watch.disconnect();
  }, []);
  const ticks = useMemo(() => yearsWithRoom(yearTicks(cov.from, cov.to), width), [cov.from, cov.to, width]);
  return (
    <div>
      <div className="space-y-[3px]">
        {shown.map((c) => (
          <div key={c.name} className="group grid grid-cols-[minmax(90px,120px)_1fr] items-center gap-3 sm:grid-cols-[minmax(90px,200px)_1fr]" onMouseEnter={() => setHover(c.name)} onMouseLeave={() => setHover(null)}>
            <div className={cx("truncate font-mono text-[11.5px]", hover === c.name ? "text-ink" : "text-ink-3")}>{c.name}</div>
            <div className="relative h-[14px] rounded-[3px] bg-surface-2">
              {c.start != null && (
                <div
                  className="absolute inset-y-0 rounded-[3px] transition-colors"
                  style={{
                    left: `${c.start * 100}%`,
                    width: `${Math.max(0.6, (c.end! - c.start) * 100)}%`,
                    background: hover === c.name ? "var(--s1)" : "color-mix(in oklab, var(--s1) 70%, var(--surface))",
                  }}
                />
              )}
              {hover === c.name && (
                <div className="tnum pointer-events-none absolute -top-8 right-0 z-10 whitespace-nowrap rounded-md border border-line bg-surface px-2 py-1 text-[11.5px] text-ink shadow-pop">
                  {c.start == null ? (c.fill > 0 ? `${Math.round(c.fill * 100)}% filled · only in rows with no date` : "No values") : <>{Math.round(c.fill * 100)}% filled · last value {fmtDataDate(c.last)}</>}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-2 grid grid-cols-[minmax(90px,120px)_1fr] gap-3 sm:grid-cols-[minmax(90px,200px)_1fr]">
        <div>
          {cov.columns.length > LIMIT && (
            <button onClick={() => setAll(!all)} className="text-[12px] font-medium text-accent-ink hover:underline">
              {all ? "Show fewer" : `Show all ${cov.columns.length}`}
            </button>
          )}
        </div>
        {/* each year under its 1 January; one at either end of the bars is written inside them, never past the card's edge */}
        <div ref={axis} data-years className="tnum relative h-6 text-[11px] text-ink-3">
          {ticks.map((t) => (
            <span key={t.year} className="absolute top-0" style={{ left: `${t.at * 100}%` }}>
              <span aria-hidden className="absolute left-0 top-0 h-1.5 w-px bg-line-strong" />
              <span className="absolute top-2" style={{ left: 0, transform: `translateX(${-100 * labelShift(t.at)}%)` }}>
                {t.year}
              </span>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

// ---- lineage --------------------------------------------------------------------

type Node = {
  id: string;
  label: string;
  sub: string;
  layer: number;
  rec?: Rec;
  color: string;
  hiddenUpIds: string[];
  hiddenDownIds: string[];
};

/** A catalog's lineage shows assets by dependency depth; a pipeline's own site starts at its declared sources. */
const BY_PIPELINE = site.mode === "catalog";
const ASSET_KINDS = new Set(["Dataframe", "Table", "Claim", "Chart", "Model"]);

function parseExternalRef(id: string): { label: string; sub: string } {
  const { name, from, kind } = upstreamWords(id);
  return { label: name, sub: dotted([kind, from]) };
}

function assignLayers(nodeIds: Iterable<string>, edges: [string, string][]): Map<string, number> {
  const ids = new Set(nodeIds);
  const incoming = new Map<string, string[]>();
  for (const id of ids) incoming.set(id, []);
  for (const [a, b] of edges) {
    if (ids.has(a) && ids.has(b) && a !== b) incoming.get(b)!.push(a);
  }
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    if (memo.has(id)) return memo.get(id)!;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    let best = 0;
    for (const prev of incoming.get(id) ?? []) {
      best = Math.max(best, depth(prev) + 1);
    }
    visiting.delete(id);
    memo.set(id, best);
    return best;
  };
  for (const id of ids) depth(id);
  if (memo.size > 0) {
    const minL = Math.min(...memo.values());
    if (minL > 0) for (const [k, v] of memo) memo.set(k, v - minL);
  }
  return memo;
}

type LineageOpts = { showClaims: boolean; showTables: boolean; showOutputs: boolean };

function sortLayersBarycenter(layers: Node[][], visibleEdges: [string, string][]) {
  const posInPrev = new Map<string, number>();
  layers[0]?.sort((a, b) => (a.rec?.pipeline ?? "").localeCompare(b.rec?.pipeline ?? "") || a.label.localeCompare(b.label));
  layers[0]?.forEach((n, i) => posInPrev.set(n.id, i));
  for (let l = 1; l < layers.length; l++) {
    const bary = (n: Node) => {
      const ups = visibleEdges.filter(([, b]) => b === n.id).map(([a]) => posInPrev.get(a)).filter((v): v is number => v != null);
      return ups.length ? ups.reduce((x, y) => x + y, 0) / ups.length : 0;
    };
    layers[l].sort((a, b) => bary(a) - bary(b) || a.label.localeCompare(b.label));
    layers[l].forEach((n, i) => posInPrev.set(n.id, i));
  }
}

function buildPipelineLineageGraph(): { layers: Node[][]; edges: [string, string][] } {
  const { nodes, edges } = buildPipelineGraph(pipelines, records);
  const layerMap = assignLayers(nodes.map((n) => n.id), edges);
  const maxLayer = Math.max(0, ...layerMap.values());
  const layers: Node[][] = Array.from({ length: maxLayer + 1 }, () => []);
  for (const n of nodes) {
    const layer = layerMap.get(n.id) ?? 0;
    layers[layer].push({
      id: n.id,
      label: n.label,
      sub: n.sub,
      layer,
      rec: byId.get(n.id),
      color: pipelineColor(n.id),
      hiddenUpIds: [],
      hiddenDownIds: [],
    });
  }
  sortLayersBarycenter(layers, edges);
  return { layers, edges };
}

function buildLineageGraph(
  activeFocusId: string | null,
  only: string | undefined,
  opts: LineageOpts,
  expandedIds: Set<string>,
  expandAllTrace: boolean,
) {
  // 1. Build the complete asset graph across all pipelines (for cone tracing & boundary +N counts)
  const allNodes = new Map<string, Omit<Node, "layer" | "hiddenUpIds" | "hiddenDownIds">>();
  const rawEdges: [string, string][] = [];
  const edgeSet = new Set<string>();
  const pushEdge = (a: string, b: string) => {
    if (a === b) return;
    const k = `${a}\0${b}`;
    if (!edgeSet.has(k)) {
      edgeSet.add(k);
      rawEdges.push([a, b]);
    }
  };

  const focused = activeFocusId ? byId.get(activeFocusId) : undefined;
  for (const r of focused && isGone(focused) ? [...records, focused] : records) {
    if (!ASSET_KINDS.has(r.kind)) continue;
    const sub = isGone(r) ? "No longer made" : r.kind === "Dataframe" ? "Data" : r.kind;
    allNodes.set(r.id, { id: r.id, label: r.name, sub, rec: r, color: pipelineColor(r.pipeline) });
    for (const i of r.inputs ?? []) {
      const input = byId.get(i);
      if (input) {
        // read still, and no longer made: in no list, and drawn for what reads it
        if (isGone(input) && !allNodes.has(i)) allNodes.set(i, { id: i, label: input.name, sub: "No longer made", rec: input, color: pipelineColor(input.pipeline) });
        pushEdge(i, r.id);
      } else if (!BY_PIPELINE) {
        if (!allNodes.has(i)) {
          const ext = parseExternalRef(i);
          allNodes.set(i, { id: i, label: ext.label, sub: ext.sub, color: "var(--ink-3)" });
        }
        pushEdge(i, r.id);
      }
    }
    if (r.kind === "Dataframe" && !BY_PIPELINE) {
      for (const s of r.providers ?? r.sources ?? []) {
        const sid = `source:${s}`;
        if (!allNodes.has(sid)) allNodes.set(sid, { id: sid, label: s, sub: "Source", color: "var(--ink-3)" });
        pushEdge(sid, r.id);
      }
    }
  }

  // Full adjacency for +N hidden neighbor indicators & cone tracing
  const fullUp = new Map<string, string[]>();
  const fullDown = new Map<string, string[]>();
  for (const [a, b] of rawEdges) {
    if (!allNodes.has(a) || !allNodes.has(b)) continue;
    (fullUp.get(b) ?? (fullUp.set(b, []), fullUp.get(b)!)).push(a);
    (fullDown.get(a) ?? (fullDown.set(a, []), fullDown.get(a)!)).push(b);
  }

  let keep: Set<string>;
  let visibleEdges: [string, string][];
  let traceTruncated = false;

  if (activeFocusId && allNodes.has(activeFocusId)) {
    if (expandAllTrace) {
      keep = new Set([activeFocusId]);
      const walk = (id: string, dir: "up" | "down") => {
        for (const nxt of (dir === "up" ? fullUp.get(id) : fullDown.get(id)) ?? []) {
          if (!keep.has(nxt)) {
            keep.add(nxt);
            walk(nxt, dir);
          }
        }
      };
      walk(activeFocusId, "up");
      walk(activeFocusId, "down");
      for (const eid of expandedIds) if (allNodes.has(eid)) keep.add(eid);
    } else {
      const cone = boundedTraceCone(activeFocusId, fullUp, fullDown, expandedIds);
      keep = cone.keep;
      traceTruncated = cone.truncated;
    }
    visibleEdges = rawEdges.filter(([a, b]) => keep.has(a) && keep.has(b));
  } else {
    const show = (id: string) => {
      if (expandedIds.has(id)) return true;
      const r = allNodes.get(id)?.rec;
      if (!r) return true;
      if (r.kind === "Dataframe") return true;
      if (r.kind === "Table") return opts.showTables;
      if (r.kind === "Claim") return opts.showClaims;
      if (r.kind === "Chart" || r.kind === "Model") return opts.showOutputs;
      return false;
    };
    const filteredIds = new Set([...allNodes.keys()].filter(show));
    const bridged = drawnEdges(rawEdges, (id) => filteredIds.has(id), (id) => byId.get(id)?.inputs ?? []);
    if (only) {
      keep = new Set([...filteredIds].filter((id) => allNodes.get(id)?.rec?.pipeline === only || expandedIds.has(id)));
      const seed = new Set(keep);
      for (const [a, b] of bridged) {
        if (seed.has(a) || seed.has(b)) (keep.add(a), keep.add(b));
      }
      // Also include 1-hop raw neighbors of expandedIds if they are visible
      for (const eid of expandedIds) {
        if (filteredIds.has(eid)) keep.add(eid);
      }
    } else {
      keep = filteredIds;
    }
    visibleEdges = bridged.filter(([a, b]) => keep.has(a) && keep.has(b));
    // Drop orphan source nodes that no longer connect to any shown node
    const touched = new Set(visibleEdges.flatMap(([a, b]) => [a, b]));
    for (const id of [...keep]) {
      if (!allNodes.get(id)?.rec && !touched.has(id) && visibleEdges.length > 0) keep.delete(id);
    }
    visibleEdges = visibleEdges.filter(([a, b]) => keep.has(a) && keep.has(b));
  }

  const layerMap = assignLayers(keep, visibleEdges);
  const maxLayer = Math.max(0, ...layerMap.values());
  const layers: Node[][] = Array.from({ length: maxLayer + 1 }, () => []);
  for (const id of keep) {
    const base = allNodes.get(id);
    if (!base) continue;
    const layer = layerMap.get(id) ?? 0;
    const hiddenUpIds = (fullUp.get(id) ?? []).filter((u) => !keep.has(u));
    const hiddenDownIds = (fullDown.get(id) ?? []).filter((d) => !keep.has(d));
    layers[layer].push({ ...base, layer, hiddenUpIds, hiddenDownIds });
  }

  sortLayersBarycenter(layers, visibleEdges);

  return { layers, edges: visibleEdges, allNodes, traceTruncated };
}

export function Lineage({ focus, only }: { focus?: Rec; only?: string }) {
  const [pipelineFilter, setPipelineFilter] = useState<string | null>(null);
  const effectiveOnly = only ?? pipelineFilter ?? undefined;
  const scoped = useMemo(() => (effectiveOnly ? records.filter((r) => r.pipeline === effectiveOnly) : records), [effectiveOnly]);
  const claimCount = useMemo(() => scoped.filter((r) => r.kind === "Claim").length, [scoped]);
  const tableCount = useMemo(() => scoped.filter((r) => r.kind === "Table").length, [scoped]);
  const outputCount = useMemo(() => scoped.filter((r) => r.kind === "Chart" || r.kind === "Model").length, [scoped]);

  const initial = useMemo(
    () =>
      computeInitialLineageState({
        dataCount: records.filter((r) => (!only || r.pipeline === only) && r.kind === "Dataframe").length,
        tableCount: records.filter((r) => (!only || r.pipeline === only) && r.kind === "Table").length,
        outputCount: records.filter((r) => (!only || r.pipeline === only) && (r.kind === "Chart" || r.kind === "Model")).length,
        claimCount: records.filter((r) => (!only || r.pipeline === only) && r.kind === "Claim").length,
        pipelineCount: pipelines.length,
        isCatalog: BY_PIPELINE,
        scopedToPipeline: Boolean(only),
      }),
    [only],
  );

  const [viewMode, setViewMode] = useState<"pipelines" | "assets">(() => initial.viewMode);
  const [showClaims, setShowClaims] = useState(() => initial.showClaims);
  const [showTables, setShowTables] = useState(() => initial.showTables);
  const [showOutputs, setShowOutputs] = useState(() => initial.showOutputs);
  const [userAdjustedFilters, setUserAdjustedFilters] = useState(false);
  // What is traced on the Lineage page is in its address: Back from a page opened there comes to it again
  const navigate = useNavigate();
  const inAddress = (useSearch({ strict: false }) as { trace?: unknown }).trace;
  const own = !focus && !only;
  const traced = own && typeof inAddress === "string" && (byId.has(inAddress) || usedBy.has(inAddress)) ? inAddress : null;
  const [selectedId, select] = useState<string | null>(traced);
  useEffect(() => select(traced), [traced]);
  const setSelectedId = (id: string | null) => {
    select(id);
    if (own) navigate({ to: ".", search: (s: any) => ({ ...s, trace: id ?? undefined }), replace: true, resetScroll: false } as any);
  };
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set());
  const [expandAllTrace, setExpandAllTrace] = useState(false);
  const [query, setQuery] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);

  const activeFocusId = focus?.id ?? selectedId;
  const canTogglePipelineView = BY_PIPELINE && !focus && !only && pipelines.length > 1;
  const inPipelineView = canTogglePipelineView && viewMode === "pipelines" && !selectedId;

  const assetGraph = useMemo(
    () => buildLineageGraph(activeFocusId, effectiveOnly, { showClaims, showTables, showOutputs }, expandedIds, expandAllTrace),
    [activeFocusId, effectiveOnly, showClaims, showTables, showOutputs, expandedIds, expandAllTrace],
  );
  const pipelineGraph = useMemo(() => (inPipelineView ? buildPipelineLineageGraph() : null), [inPipelineView]);
  const layers = pipelineGraph ? pipelineGraph.layers : assetGraph.layers;
  const edges = pipelineGraph ? pipelineGraph.edges : assetGraph.edges;
  const allNodes = assetGraph.allNodes;
  const traceTruncated = assetGraph.traceTruncated;

  // What the box offers to trace: found as the site's search finds it (search.ts), among what the drawing has a box for
  const searchResults = useMemo(() => {
    if (!query.trim()) return [];
    const drawn = [...allNodes.values()].flatMap((n) => (n.rec ? [n.rec] : []));
    return advancedSearch(drawn, { query }).items.slice(0, 8).flatMap((r) => allNodes.get(r.id) ?? []);
  }, [query, allNodes]);

  const wrap = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(900);
  const [hover, setHover] = useState<string | null>(null);
  useLayoutEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(760, e.contentRect.width)));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  // a box has room for a name of two lines: cut after one, two boxes read "End-of-sample c…" alike
  const NODE_H = 62;
  const ROW_GAP = 14;
  // room for the "+12→" button at an outer box's side, which stands half outside it: it was cut in two
  const PAD_X = 36;
  const numLayers = Math.max(1, layers.length);
  const { box: NODE_W, gap: COL_GAP } = lineageColumns(w, numLayers, PAD_X);
  const STEP = NODE_H + ROW_GAP;
  const canvasW = Math.max(w, PAD_X * 2 + numLayers * NODE_W + Math.max(0, numLayers - 1) * COL_GAP);
  const colX = (l: number) =>
    numLayers === 1
      ? PAD_X
      : PAD_X + l * ((canvasW - PAD_X * 2 - NODE_W) / (numLayers - 1));

  const at = new Map<string, { x: number; y: number }>();
  if (layers[0]) {
    layers[0].forEach((n, i) => at.set(n.id, { x: colX(0), y: i * STEP + 6 }));
  }
  for (let l = 1; l < layers.length; l++) {
    const ideal = (n: Node) => {
      const ys = edges
        .filter(([, b]) => b === n.id)
        .map(([a]) => at.get(a)?.y)
        .filter((y): y is number => y != null);
      return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 6;
    };
    let next = 6;
    for (const [n, y] of layers[l].map((n) => [n, ideal(n)] as const).sort((a, b) => a[1] - b[1])) {
      const top = Math.max(y, next);
      at.set(n.id, { x: colX(l), y: top });
      next = top + STEP;
    }
  }
  const columns = layers.map((layer, l) => ({ x: colX(l), tops: layer.map((n) => at.get(n.id)!.y) }));
  const H = Math.max(64, ...[...at.values()].map((p) => p.y + NODE_H + 8));

  const lit = useMemo(() => {
    const seed = hover ?? selectedId;
    if (!seed) return null;
    const s = new Set([seed]);
    const walk = (id: string, dir: 0 | 1) => {
      for (const e of edges)
        if (e[dir] === id && !s.has(e[1 - dir])) {
          s.add(e[1 - dir]);
          walk(e[1 - dir], dir);
        }
    };
    walk(seed, 0);
    walk(seed, 1);
    return s;
  }, [hover, selectedId, edges]);

  const trace = (id: string) => {
    setSelectedId(id);
    setExpandedIds(new Set());
    setExpandAllTrace(false);
    setHover(null);
    setQuery("");
    setSearchOpen(false);
  };

  const expand = (ids: string[]) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      for (const id of ids) next.add(id);
      return next;
    });
  };

  const applyPipelineScope = (pid: string | null) => {
    setPipelineFilter(pid);
    setExpandedIds(new Set());
    setHover(null);
    if (!userAdjustedFilters) {
      const scopeId = only ?? pid ?? undefined;
      const nextInit = computeInitialLineageState({
        dataCount: records.filter((r) => (!scopeId || r.pipeline === scopeId) && r.kind === "Dataframe").length,
        tableCount: records.filter((r) => (!scopeId || r.pipeline === scopeId) && r.kind === "Table").length,
        outputCount: records.filter((r) => (!scopeId || r.pipeline === scopeId) && (r.kind === "Chart" || r.kind === "Model")).length,
        claimCount: records.filter((r) => (!scopeId || r.pipeline === scopeId) && r.kind === "Claim").length,
        pipelineCount: pipelines.length,
        isCatalog: BY_PIPELINE,
        scopedToPipeline: Boolean(scopeId),
      });
      setShowClaims(nextInit.showClaims);
      setShowTables(nextInit.showTables);
      setShowOutputs(nextInit.showOutputs);
    }
  };

  const focusedNode = activeFocusId ? allNodes.get(activeFocusId) : undefined;
  const showFilters = !inPipelineView && !focus && !selectedId && (claimCount > 0 || tableCount > 0 || outputCount > 0);
  const legendPipelines = useMemo(() => {
    if (inPipelineView) return [];
    const seen = new Map<string, { id: string; name: string; color: string }>();
    for (const layer of layers) {
      for (const n of layer) {
        const pid = n.rec?.pipeline;
        if (n.rec && pid && !seen.has(pid)) {
          seen.set(pid, { id: pid, name: pipelineOf(n.rec)?.name ?? pid, color: n.color });
        }
      }
    }
    return [...seen.values()];
  }, [layers, inPipelineView]);

  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center gap-3 border-b border-line pb-3 text-[12.5px] text-ink-2 empty:hidden">
        {!focus && (
          <div className="relative min-w-[220px] flex-1 sm:max-w-xs">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-ink-3" />
            <input
              type="text"
              value={query}
              onFocus={() => setSearchOpen(true)}
              onBlur={() => setTimeout(() => setSearchOpen(false), 150)}
              onChange={(e) => {
                setQuery(e.target.value);
                setSearchOpen(true);
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && searchResults.length) (e.preventDefault(), trace(searchResults[0].id));
                if (e.key === "Escape") setSearchOpen(false);
              }}
              placeholder="Trace claim, chart, or dataset…"
              className="w-full rounded-lg border border-line bg-surface-2 py-1.5 pl-8 pr-7 text-[12.5px] text-ink placeholder:text-ink-3 focus:border-line-strong focus:outline-none"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear search"
                onClick={() => setQuery("")}
                className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-3 hover:text-ink"
              >
                <X className="size-3.5" />
              </button>
            )}
            {searchOpen && searchResults.length > 0 && (
              <div className="absolute left-0 right-0 top-full z-20 mt-1 max-h-64 overflow-y-auto rounded-lg border border-line bg-surface py-1 shadow-pop">
                {searchResults.map((n) => (
                  <button
                    key={n.id}
                    type="button"
                    onMouseDown={(e) => {
                      e.preventDefault();
                      trace(n.id);
                    }}
                    className="flex w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-surface-2"
                  >
                    <span className="size-2 shrink-0 rounded-full" style={{ background: n.color }} />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[12.5px] font-medium text-ink">{n.label}</span>
                      <span className="block truncate text-[11px] text-ink-3">
                        {n.sub} · {n.rec ? pipelineOf(n.rec)?.name ?? n.rec.pipeline : ""}
                      </span>
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}

        {canTogglePipelineView && !selectedId && (
          <div className="inline-flex items-center rounded-lg border border-line bg-surface-2 p-0.5 text-[12px]" role="group" aria-label="Lineage view mode">
            {(["pipelines", "assets"] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => {
                  setViewMode(m);
                  setHover(null);
                }}
                className={cx(
                  "rounded-md px-2.5 py-0.5 font-medium capitalize transition",
                  viewMode === m ? "bg-surface text-ink shadow-card" : "text-ink-3 hover:text-ink",
                )}
              >
                {m}
              </button>
            ))}
          </div>
        )}

        {!inPipelineView && !focus && !selectedId && !only && BY_PIPELINE && pipelines.length > 1 && (
          <select
            aria-label="Filter by pipeline"
            value={pipelineFilter ?? ""}
            onChange={(e) => applyPipelineScope(e.target.value || null)}
            className="min-w-0 max-w-full truncate rounded-lg border border-line bg-surface-2 px-2.5 py-1 text-[12px] text-ink sm:max-w-sm focus:border-line-strong focus:outline-none"
          >
            <option value="">All pipelines</option>
            {pipelines.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        )}

        {showFilters && (
          <div className="flex flex-wrap items-center gap-3">
            {claimCount > 0 && (
              <label className="inline-flex cursor-pointer select-none items-center gap-1.5 hover:text-ink">
                <input
                  type="checkbox"
                  checked={showClaims}
                  onChange={(e) => {
                    setShowClaims(e.target.checked);
                    setUserAdjustedFilters(true);
                  }}
                  className="size-3.5 accent-accent"
                />
                <span>Claims ({claimCount})</span>
              </label>
            )}
            {tableCount > 0 && (
              <label className="inline-flex cursor-pointer select-none items-center gap-1.5 hover:text-ink">
                <input
                  type="checkbox"
                  checked={showTables}
                  onChange={(e) => {
                    setShowTables(e.target.checked);
                    setUserAdjustedFilters(true);
                  }}
                  className="size-3.5 accent-accent"
                />
                <span>Tables ({tableCount})</span>
              </label>
            )}
            {outputCount > 0 && (
              <label className="inline-flex cursor-pointer select-none items-center gap-1.5 hover:text-ink">
                <input
                  type="checkbox"
                  checked={showOutputs}
                  onChange={(e) => {
                    setShowOutputs(e.target.checked);
                    setUserAdjustedFilters(true);
                  }}
                  className="size-3.5 accent-accent"
                />
                <span>Charts &amp; models ({outputCount})</span>
              </label>
            )}
            {!userAdjustedFilters && initial.autoHidden.length > 0 && !pipelineFilter && (
              <span className="text-[11.5px] text-ink-3">Auto-hidden: {initial.autoHidden.join(", ")}</span>
            )}
          </div>
        )}

        {selectedId && focusedNode && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-line bg-surface-2 px-2.5 py-0.5 text-[12px] text-ink">
              <span className="size-2 rounded-full" style={{ background: focusedNode.color }} />
              <span className="max-w-[240px] truncate font-medium">Tracing: {focusedNode.label}</span>
            </span>
            {focusedNode.rec && (
              <button
                type="button"
                onClick={() => {
                  const l = linkOf(focusedNode.rec!);
                  navigate({ to: l.to as any, params: l.params as any });
                }}
                className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-[12px] text-ink-2 hover:border-line-strong hover:text-ink"
              >
                Open <ArrowUpRight className="size-3" />
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setSelectedId(null);
                setExpandedIds(new Set());
                setExpandAllTrace(false);
              }}
              className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-[12px] text-ink-2 hover:border-line-strong hover:text-ink"
            >
              <X className="size-3" /> Clear
            </button>
          </div>
        )}

        {activeFocusId && traceTruncated && !expandAllTrace && (
          <button
            type="button"
            onClick={() => setExpandAllTrace(true)}
            className="inline-flex items-center gap-1 rounded-md border border-line px-2 py-0.5 text-[12px] text-ink-2 hover:border-line-strong hover:text-ink"
          >
            Expand all
          </button>
        )}

        {expandedIds.size > 0 && (
          <button
            type="button"
            onClick={() => setExpandedIds(new Set())}
            className="ml-auto rounded-md border border-line px-2 py-0.5 text-[12px] text-ink-2 hover:border-line-strong hover:text-ink"
          >
            Reset view
          </button>
        )}
      </div>

      <div ref={wrap} className="cb-lineage overflow-x-auto scrollbar-thin">
        <div className="relative" style={{ width: canvasW, height: H + 72, "--fit": fit(canvasW) } as CSSProperties}>
          <svg className="absolute inset-0" width={canvasW} height={H} aria-hidden>
            {edges.map(([a, b]) => {
              const p = at.get(a);
              const q = at.get(b);
              if (!p || !q) return null;
              const d = edgePath({ x: p.x + NODE_W, y: p.y + NODE_H / 2 }, { x: q.x, y: q.y + NODE_H / 2 }, columns, NODE_W, NODE_H);
              const on = lit ? lit.has(a) && lit.has(b) : true;
              const cross =
                inPipelineView ||
                (byId.get(a)?.pipeline && byId.get(b)?.pipeline && byId.get(a)!.pipeline !== byId.get(b)!.pipeline) ||
                (!byId.has(a) && !a.startsWith("source:"));
              return (
                <path
                  key={`${a}->${b}`}
                  d={d}
                  fill="none"
                  stroke={on && lit ? "var(--ink-2)" : "var(--line-strong)"}
                  strokeWidth={on && lit ? 1.7 : 1.2}
                  strokeDasharray={cross ? "4 3" : undefined}
                  opacity={on ? 1 : 0.22}
                  style={{ transition: "opacity .15s, stroke .15s" }}
                />
              );
            })}
          </svg>
          {layers.flat().map((n) => {
            const p = at.get(n.id);
            if (!p) return null;
            const dim = lit && !lit.has(n.id);
            const isFocus = activeFocusId === n.id;
            const isHovered = hover === n.id;
            const hoveredW = Math.max(NODE_W, 310);
            const desc = n.rec?.description;
            // The card opens to the left where there is no room at its right. The two buttons at its sides stay at its sides
            const shift = isHovered && p.x + hoveredW > canvasW - PAD_X ? NODE_W - hoveredW : 0;
            return (
              <div
                key={n.id}
                onMouseLeave={() => setHover(null)}
                className={cx("absolute", isHovered ? "z-30" : "z-0")}
                style={{ left: p.x, top: p.y, width: NODE_W, height: NODE_H, opacity: dim ? 0.32 : 1, transition: "opacity .15s" }}
              >
                {n.hiddenUpIds.length > 0 && (
                  <button
                    type="button"
                    title={`Show ${counted(n.hiddenUpIds.length, "more asset")} that ${n.label} is made from`}
                    onClick={(e) => {
                      e.stopPropagation();
                      expand(n.hiddenUpIds);
                    }}
                    style={{ left: shift - 12 }}
                    className="absolute top-1/2 z-10 -translate-x-1/2 -translate-y-1/2 rounded-full border border-line bg-surface px-1.5 py-0.5 font-mono text-[10px] font-medium text-ink-2 shadow-card hover:border-line-strong hover:text-ink"
                  >
                    ←+{n.hiddenUpIds.length}
                  </button>
                )}
                <div
                  role="button"
                  tabIndex={0}
                  // the whole name and the ID, which the box may cut: for a pointer that rests, and for a reader of the page's text
                  title={n.rec ? `${n.label}\n${n.rec.id}` : n.label}
                  // not of the whole: a pointer on its way to a button opened the card, which took the button from under it
                  onMouseEnter={() => setHover(n.id)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") {
                      e.preventDefault();
                      if (n.rec) {
                        const l = linkOf(n.rec);
                        navigate({ to: l.to as any, params: l.params as any });
                      } else if (!focus) {
                        setSelectedId(n.id);
                      }
                    }
                  }}
                  onClick={() => {
                    if (n.rec) {
                      const l = linkOf(n.rec);
                      navigate({ to: l.to as any, params: l.params as any });
                    } else if (!focus) {
                      setSelectedId(n.id);
                    }
                  }}
                  style={{
                    width: isHovered ? hoveredW : NODE_W,
                    minHeight: NODE_H,
                    height: isHovered ? "auto" : NODE_H,
                    marginLeft: shift,
                  }}
                  className={cx(
                    "group flex cursor-pointer gap-2.5 rounded-lg border bg-surface px-3 text-left transition-all",
                    isHovered ? "items-start border-line-strong py-2.5 shadow-pop" : "items-center shadow-card",
                    isFocus ? "border-ink ring-1 ring-ink" : "border-line hover:border-line-strong",
                  )}
                >
                  <span className={cx("w-[3px] shrink-0 rounded-full", isHovered ? "mt-0.5 h-8" : "h-6")} style={{ background: n.color }} />
                  <span className="min-w-0 flex-1">
                    <span className={cx("text-[13px] font-medium leading-[1.25] text-ink [overflow-wrap:anywhere]", isHovered ? "block" : "line-clamp-2")}>
                      {n.label}
                    </span>
                    <span className={cx("block text-[11.5px] text-ink-3", isHovered ? "whitespace-normal mt-0.5" : "truncate")}>
                      {n.rec && n.rec.kind !== "Pipeline" ? `${n.sub} · ${pipelineOf(n.rec)?.name ?? ""}` : n.sub}
                    </span>
                    {isHovered && desc && desc !== n.label && (
                      <span className="mt-1 line-clamp-3 block text-[11.5px] leading-snug text-ink-2">
                        {desc}
                      </span>
                    )}
                  </span>
                  {/* only under the pointer: an arrow that is not seen took a fifth of a narrow box from its name */}
                  {isHovered && (n.rec || (!focus && !isFocus)) && (
                    <span className="flex shrink-0 items-center gap-1">
                      {isHovered && inPipelineView && (
                        <button
                          type="button"
                          title={`Inspect assets in ${n.label}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            applyPipelineScope(n.id);
                            setViewMode("assets");
                          }}
                          className="rounded border border-line bg-surface-2 px-1.5 py-0.5 text-[11px] font-medium text-ink-2 transition hover:border-line-strong hover:text-ink"
                        >
                          Inspect assets
                        </button>
                      )}
                      {isHovered && !inPipelineView && !focus && !isFocus && (
                        <button
                          type="button"
                          title={`Trace ${n.label}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedId(n.id);
                            setExpandedIds(new Set());
                            setExpandAllTrace(false);
                            setHover(null);
                          }}
                          className="rounded border border-line bg-surface-2 px-1.5 py-0.5 text-[11px] font-medium text-ink-2 transition hover:border-line-strong hover:text-ink"
                        >
                          Trace
                        </button>
                      )}
                      {n.rec && <ArrowUpRight className="size-3.5 text-ink-3" />}
                    </span>
                  )}
                </div>
                {n.hiddenDownIds.length > 0 && (
                  <button
                    type="button"
                    title={`Show ${counted(n.hiddenDownIds.length, "more asset")} made from ${n.label}`}
                    onClick={(e) => {
                      e.stopPropagation();
                      expand(n.hiddenDownIds);
                    }}
                    style={{ left: shift + (isHovered ? hoveredW : NODE_W) + 12 }}
                    className="absolute top-1/2 z-10 -translate-x-1/2 -translate-y-1/2 rounded-full border border-line bg-surface px-1.5 py-0.5 font-mono text-[10px] font-medium text-ink-2 shadow-card hover:border-line-strong hover:text-ink"
                  >
                    +{n.hiddenDownIds.length}→
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line pt-2.5 text-[11px] text-ink-3">
        {legendPipelines.length > 0 && (
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {legendPipelines.map((p) => (
              <span key={p.id} className="inline-flex items-center gap-1.5">
                <span className="inline-block h-2.5 w-[3px] rounded-full" style={{ background: p.color }} />
                <span>{p.name}</span>
              </span>
            ))}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {!inPipelineView && (
            <span className="inline-flex items-center gap-1.5">
              <svg width="16" height="6" aria-hidden>
                <line x1="0" y1="3" x2="16" y2="3" stroke="currentColor" strokeWidth="1.4" />
              </svg>
              Same pipeline
            </span>
          )}
          <span className="inline-flex items-center gap-1.5">
            <svg width="16" height="6" aria-hidden>
              <line x1="0" y1="3" x2="16" y2="3" stroke="currentColor" strokeWidth="1.4" strokeDasharray="3 2" />
            </svg>
            Cross-pipeline
          </span>
          {!inPipelineView && (
            <span className="inline-flex items-center gap-1.5">
              <span className="rounded-full border border-line bg-surface px-1 py-px font-mono text-[9.5px] text-ink-2">
                +N→
              </span>
              Hidden links (click to expand)
            </span>
          )}
        </div>
        <span className="ml-auto text-[10.5px] text-ink-3 print:hidden">
          {inPipelineView
            ? "Hover to preview · Click to open · Inspect assets to drill down"
            : focus
              ? "Hover to preview · Click to open"
              : "Hover to preview · Click to open · Trace to isolate"}
        </span>
      </div>
    </div>
  );
}
