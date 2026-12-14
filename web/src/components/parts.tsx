import { yearOf } from "../text";
import { useNavigate } from "@tanstack/react-router";
import { ArrowUpRight, GitCommitHorizontal } from "lucide-react";
import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ago, assetsOf, byId, fmtDate, fmtDateTime, fmtInt, linkOf, pipelineColor, pipelineOf, pipelines, records, site, type Rec, type Snapshot } from "../data";
import { drawnEdges } from "../lineageEdges";
import { changeWords } from "../snapshotWords";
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
          <span className="tnum shrink-0">{fmtDate(r.location?.modified_at, { month: "short", year: "numeric" })}</span>
        </div>
      </div>
    </RecLink>
  );
}

// ---- snapshots ------------------------------------------------------------------

export function Snapshots({ snaps }: { snaps?: Snapshot[] }) {
  if (!snaps?.length) return <p className="text-[13.5px] text-ink-3">No snapshot of this yet.</p>;
  return (
    <ol className="relative">
      {snaps.map((s, i) => (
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
              {i === 0 && <Badge tone="accent">Newest</Badge>}
              {s.changed && <Badge tone="warn">Changed</Badge>}
              {s.href && (
                <a href={s.href} className="text-[12.5px] font-medium text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
                  Full site
                </a>
              )}
            </div>
            <div className="mt-0.5 text-[13px] text-ink-2">{changeWords(s, i === snaps.length - 1)}</div>
            {(s.row_count != null || s.last) && (
              <div className="tnum mt-0.5 text-[12px] text-ink-3">
                {s.row_count != null && <>{fmtInt(s.row_count)} rows</>}
                {s.last && <> · through {fmtDate(s.last)}</>}
              </div>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

// ---- coverage: where each column has values, in time ---------------------------

export function Coverage({ cov }: { cov: { from: string; to: string; columns: { name: string; start: number | null; end: number | null; fill: number; last?: string }[] } }) {
  const [hover, setHover] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const LIMIT = 14;
  const shown = all ? cov.columns : cov.columns.slice(0, LIMIT);
  const y0 = yearOf(cov.from);
  const y1 = yearOf(cov.to);
  const ticks = useMemo(() => {
    const span = y1 - y0;
    const step = span > 40 ? 10 : span > 15 ? 5 : span > 6 ? 2 : 1;
    const out: number[] = [];
    for (let y = Math.ceil(y0 / step) * step; y <= y1; y += step) out.push(y);
    return out;
  }, [y0, y1]);
  const pos = (y: number) => ((y - y0) / (y1 - y0 || 1)) * 100;
  return (
    <div>
      <div className="space-y-[3px]">
        {shown.map((c) => (
          <div key={c.name} className="group grid grid-cols-[minmax(90px,200px)_1fr] items-center gap-3" onMouseEnter={() => setHover(c.name)} onMouseLeave={() => setHover(null)}>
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
                  {c.start == null ? "No values" : <>{Math.round(c.fill * 100)}% filled · last value {fmtDate(c.last)}</>}
                </div>
              )}
            </div>
          </div>
        ))}
      </div>
      <div className="mt-2 grid grid-cols-[minmax(90px,200px)_1fr] gap-3">
        <div>
          {cov.columns.length > LIMIT && (
            <button onClick={() => setAll(!all)} className="text-[12px] font-medium text-accent-ink hover:underline">
              {all ? "Show fewer" : `Show all ${cov.columns.length}`}
            </button>
          )}
        </div>
        <div className="tnum relative h-4 text-[11px] text-ink-3">
          {ticks.map((t) => (
            <span key={t} className="absolute -translate-x-1/2" style={{ left: `${pos(t)}%` }}>
              {t}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}

// ---- lineage --------------------------------------------------------------------

type Node = { id: string; label: string; sub: string; col: number; rec?: Rec; color: string };

/** A catalog's lineage starts at its pipelines; a pipeline's own site, at the sources its data name. */
const BY_PIPELINE = site.mode === "catalog";

function parseExternalRef(id: string): { label: string; sub: string } {
  const colon = id.indexOf(":");
  if (colon < 0) return { label: id, sub: "Upstream" };
  const pipe = id.slice(0, colon);
  const rest = id.slice(colon + 1);
  const slash = rest.indexOf("/");
  const kind = slash >= 0 ? rest.slice(0, slash) : "asset";
  const name = slash >= 0 ? rest.slice(slash + 1) : rest;
  return { label: name, sub: `${kind} · ${pipe}` };
}

type LineageOpts = { showClaims: boolean; showTables: boolean; showOutputs: boolean };

function graph(focus: Rec | undefined, only: string | undefined, opts: LineageOpts) {
  const hasDataframes = records.some((r) => r.kind === "Dataframe");
  const show = (r: Rec) => {
    if (r.kind === "Dataframe") return true;
    if (r.kind === "Table") return Boolean(focus) || opts.showTables;
    if (r.kind === "Claim") return Boolean(focus) || opts.showClaims;
    if (r.kind === "Chart" || r.kind === "Model") return Boolean(focus) || opts.showOutputs;
    return false;
  };
  const assets = records.filter(show);
  const shownIds = new Set(assets.map((r) => r.id));
  const feedsOther = new Set<string>();
  for (const r of assets) {
    for (const i of r.inputs ?? []) {
      if (shownIds.has(i)) feedsOther.add(i);
    }
  }
  const edges: [string, string][] = [];
  const nodes = new Map<string, Node>();
  for (const r of assets) {
    const isMiddle =
      (hasDataframes && r.kind === "Dataframe") ||
      (!hasDataframes && r.kind === "Table") ||
      (r.kind === "Claim" && feedsOther.has(r.id));
    const col = isMiddle ? 1 : 2;
    const sub = r.kind === "Dataframe" ? "Data" : r.kind;
    nodes.set(r.id, { id: r.id, label: r.name, sub, col, rec: r, color: pipelineColor(r.pipeline) });
    for (const i of r.inputs ?? []) {
      if (byId.has(i)) {
        edges.push([i, r.id]);
      } else if (!BY_PIPELINE) {
        if (!nodes.has(i)) {
          const ext = parseExternalRef(i);
          nodes.set(i, { id: i, label: ext.label, sub: ext.sub, col: 0, color: "var(--ink-3)" });
        }
        edges.push([i, r.id]);
      }
    }
    if (r.kind === "Dataframe" && BY_PIPELINE) {
      // in a catalog the first column is the pipelines: each one a box that opens its page
      const p = pipelineOf(r);
      if (p) {
        if (!nodes.has(p.id)) {
          const count = assetsOf(p).filter((a) => a.kind === "Dataframe").length;
          nodes.set(p.id, { id: p.id, label: p.name, sub: `Pipeline · ${count} dataset${count === 1 ? "" : "s"}`, col: 0, rec: p, color: pipelineColor(p.id) });
        }
        edges.push([p.id, r.id]);
      }
    } else if (r.kind === "Dataframe") {
      for (const s of r.providers ?? r.sources ?? []) {
        const sid = `source:${s}`;
        if (!nodes.has(sid)) nodes.set(sid, { id: sid, label: s, sub: "Source", col: 0, color: "var(--ink-3)" });
        edges.push([sid, r.id]);
      }
    }
  }
  if (!hasDataframes && ![...nodes.values()].some((n) => n.col === 0)) {
    for (const d of pipelines[0]?.dependencies ?? []) {
      const did = typeof d === "string" ? d : d?.id;
      if (did && !nodes.has(did)) {
        nodes.set(did, { id: did, label: did.split("/").pop() ?? did, sub: "Upstream", col: 0, color: "var(--ink-3)" });
      }
    }
  }
  // An input that has no box here (a hidden claim or a table a chart is made from) is followed up to the nearest
  // inputs that have one, so a chart made from a table is drawn from the data the table is made from
  const drawn = drawnEdges(edges, (id) => nodes.has(id), (id) => byId.get(id)?.inputs ?? []);
  edges.splice(0, edges.length, ...drawn);
  // Drop col-0 nodes that no longer connect to any shown node (e.g. when Claims are toggled off)
  const touched = new Set(edges.flatMap(([a, b]) => [a, b]));
  for (const [id, n] of [...nodes.entries()]) {
    if (n.col === 0 && !touched.has(id) && edges.length > 0) nodes.delete(id);
  }
  let keep = new Set(nodes.keys());
  if (focus) {
    keep = new Set([focus.id]);
    const walk = (id: string, dir: 0 | 1) => {
      for (const e of edges)
        if (e[dir] === id && !keep.has(e[1 - dir])) {
          keep.add(e[1 - dir]);
          walk(e[1 - dir], dir);
        }
    };
    walk(focus.id, 0);
    walk(focus.id, 1);
  }
  if (only) {
    keep = new Set([...nodes.values()].filter((n) => n.rec?.pipeline === only).map((n) => n.id));
    // one step out from the pipeline's own boxes, not on from what that step added (record order must not matter)
    const own = new Set(keep);
    for (const [a, b] of edges) if (own.has(a) || own.has(b)) (keep.add(a), keep.add(b));
  }
  const cols: Node[][] = [[], [], []];
  for (const n of nodes.values()) if (keep.has(n.id)) cols[n.col].push(n);
  // data in pipeline order; outputs and sources beside what they touch (fewer crossings)
  const idx = new Map<string, number>();
  cols[1].forEach((n, i) => idx.set(n.id, i));
  const bary = (n: Node, side: 0 | 1) => {
    const ns = edges.filter((e) => e[side] === n.id).map((e) => idx.get(e[1 - side]) ?? 0);
    return ns.length ? ns.reduce((a, b) => a + b, 0) / ns.length : 0;
  };
  cols[2].sort((a, b) => bary(a, 1) - bary(b, 1));
  cols[0].sort((a, b) => bary(a, 0) - bary(b, 0));
  return { cols, edges: edges.filter(([a, b]) => keep.has(a) && keep.has(b)), hasDataframes };
}

export function Lineage({ focus, only }: { focus?: Rec; only?: string }) {
  const scoped = useMemo(() => (only ? records.filter((r) => r.pipeline === only) : records), [only]);
  const claimCount = useMemo(() => scoped.filter((r) => r.kind === "Claim").length, [scoped]);
  const tableCount = useMemo(() => scoped.filter((r) => r.kind === "Table").length, [scoped]);
  const outputCount = useMemo(() => scoped.filter((r) => r.kind === "Chart" || r.kind === "Model").length, [scoped]);
  const [showClaims, setShowClaims] = useState(() => claimCount > 0 && claimCount <= 6);
  const [showTables, setShowTables] = useState(true);
  const [showOutputs, setShowOutputs] = useState(true);

  const { cols, edges, hasDataframes } = useMemo(
    () => graph(focus, only, { showClaims, showTables, showOutputs }),
    [focus, only, showClaims, showTables, showOutputs],
  );
  const wrap = useRef<HTMLDivElement>(null);
  const [w, setW] = useState(900);
  const [hover, setHover] = useState<string | null>(null);
  const navigate = useNavigate();
  useLayoutEffect(() => {
    if (!wrap.current) return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(760, e.contentRect.width)));
    ro.observe(wrap.current);
    return () => ro.disconnect();
  }, []);

  const NODE_H = 46;
  const GAP = 12;
  const NODE_W = Math.min(250, (w - 160) / 3);
  const STEP = NODE_H + GAP;
  const colX = [0, (w - NODE_W) / 2, w - NODE_W];
  const at = new Map<string, { x: number; y: number }>();
  // the data in a column from the top; each box beside it level with the data it touches, never overlapping
  cols[1].forEach((n, i) => at.set(n.id, { x: colX[1], y: i * STEP + 4 }));
  const data = new Set(cols[1].map((n) => n.id));
  for (const ci of [0, 2]) {
    const ideal = (n: Node) => {
      const neighbors = edges
        .filter((e) => e[0] === n.id || e[1] === n.id)
        .map((e) => (e[0] === n.id ? e[1] : e[0]));
      const midYs = neighbors.filter((id) => data.has(id)).map((id) => at.get(id)!.y);
      const ys = midYs.length ? midYs : neighbors.filter((id) => at.has(id)).map((id) => at.get(id)!.y);
      return ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 0;
    };
    let next = 4;
    for (const [n, y] of cols[ci].map((n) => [n, ideal(n)] as const).sort((a, b) => a[1] - b[1])) {
      const top = Math.max(y, next);
      at.set(n.id, { x: colX[ci], y: top });
      next = top + STEP;
    }
  }
  const H = Math.max(8, ...[...at.values()].map((p) => p.y + NODE_H + 4));

  const lit = useMemo(() => {
    if (!hover) return null;
    const s = new Set([hover]);
    const walk = (id: string, dir: 0 | 1) => {
      for (const e of edges)
        if (e[dir] === id && !s.has(e[1 - dir])) {
          s.add(e[1 - dir]);
          walk(e[1 - dir], dir);
        }
    };
    walk(hover, 0);
    walk(hover, 1);
    return s;
  }, [hover, edges]);

  const headers = hasDataframes
    ? [BY_PIPELINE ? "Pipelines" : "Sources", showClaims && claimCount > 0 ? "Data & base claims" : "Data", showClaims && claimCount > 0 ? "Charts, models & claims" : "Charts & models"]
    : ["Upstream", showClaims && claimCount > 0 ? "Tables & base claims" : "Tables", showClaims && claimCount > 0 ? "Charts & derived claims" : "Charts"];
  const showFilters = !focus && (claimCount > 0 || tableCount > 0);
  return (
    <div>
      {showFilters && (
        <div className="mb-4 flex flex-wrap items-center gap-4 border-b border-line pb-3 text-[12.5px] text-ink-2">
          <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-3">Show</span>
          {claimCount > 0 && (
            <label className="inline-flex cursor-pointer select-none items-center gap-1.5 hover:text-ink">
              <input type="checkbox" checked={showClaims} onChange={(e) => setShowClaims(e.target.checked)} className="size-3.5 accent-accent" />
              <span>Claims ({claimCount})</span>
            </label>
          )}
          {tableCount > 0 && (
            <label className="inline-flex cursor-pointer select-none items-center gap-1.5 hover:text-ink">
              <input type="checkbox" checked={showTables} onChange={(e) => setShowTables(e.target.checked)} className="size-3.5 accent-accent" />
              <span>Tables ({tableCount})</span>
            </label>
          )}
          {outputCount > 0 && (
            <label className="inline-flex cursor-pointer select-none items-center gap-1.5 hover:text-ink">
              <input type="checkbox" checked={showOutputs} onChange={(e) => setShowOutputs(e.target.checked)} className="size-3.5 accent-accent" />
              <span>Charts &amp; models ({outputCount})</span>
            </label>
          )}
        </div>
      )}
      <div className="overflow-x-auto scrollbar-thin">
        <div ref={wrap} className="min-w-[760px]">
          <div className="relative mb-3 h-4 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-3">
            {headers.map((h, i) => (
              <span key={h} className="absolute" style={{ left: colX[i], width: NODE_W }}>
                {h}
              </span>
            ))}
          </div>
          <div className="relative" style={{ height: H }}>
            <svg className="absolute inset-0" width={w} height={H} aria-hidden>
              {edges.map(([a, b]) => {
                const p = at.get(a)!;
                const q = at.get(b)!;
                const sameCol = p.x === q.x;
                const x1 = p.x + NODE_W;
                const y1 = p.y + NODE_H / 2;
                const x2 = sameCol ? q.x + NODE_W : q.x;
                const y2 = q.y + NODE_H / 2;
                const mx = (x1 + x2) / 2;
                const d = sameCol ? `M${x1},${y1} C${x1 + 36},${y1} ${x1 + 36},${y2} ${x2},${y2}` : `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
                const on = lit ? lit.has(a) && lit.has(b) : true;
                const cross =
                  (byId.get(a)?.pipeline && byId.get(b)?.pipeline && byId.get(a)!.pipeline !== byId.get(b)!.pipeline) ||
                  (!byId.has(a) && !a.startsWith("source:"));
                return (
                  <path
                    key={a + b}
                    d={d}
                    fill="none"
                    stroke={on && lit ? "var(--ink-2)" : "var(--line-strong)"}
                    strokeWidth={on && lit ? 1.6 : 1.2}
                    strokeDasharray={cross ? "4 3" : undefined}
                    opacity={on ? 1 : 0.25}
                    style={{ transition: "opacity .15s, stroke .15s" }}
                  />
                );
              })}
            </svg>
          {cols.flat().map((n) => {
            const p = at.get(n.id)!;
            const dim = lit && !lit.has(n.id);
            const isFocus = focus?.id === n.id;
            return (
              <button
                key={n.id}
                onMouseEnter={() => setHover(n.id)}
                onMouseLeave={() => setHover(null)}
                onClick={() => {
                  if (!n.rec) return;
                  const l = linkOf(n.rec);
                  navigate({ to: l.to as any, params: l.params as any });
                }}
                className={cx(
                  "absolute flex items-center gap-2.5 rounded-lg border bg-surface px-3 text-left shadow-card transition",
                  isFocus ? "border-ink ring-1 ring-ink" : "border-line",
                  n.rec ? "cursor-pointer hover:border-line-strong" : "cursor-default",
                )}
                style={{ left: p.x, top: p.y, width: NODE_W, height: NODE_H, opacity: dim ? 0.35 : 1 }}
              >
                <span className="h-6 w-[3px] shrink-0 rounded-full" style={{ background: n.color }} />
                <span className="min-w-0">
                  <span className="block truncate text-[13px] font-medium text-ink">{n.label}</span>
                  <span className="block truncate text-[11.5px] text-ink-3">{n.rec && n.rec.kind !== "Pipeline" ? `${n.sub} · ${pipelineOf(n.rec)?.name ?? ""}` : n.sub}</span>
                </span>
              </button>
            );
          })}
          </div>
        </div>
      </div>
    </div>
  );
}
