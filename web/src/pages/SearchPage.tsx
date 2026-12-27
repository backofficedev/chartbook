import { useNavigate, useRouterState } from "@tanstack/react-router";
import { BookOpen, Boxes, ChartLine, Cpu, Database, FolderOpen, Layers, Quote, Search, Table2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card, cx, Empty, PageHeader, RecLink, usePaged } from "../components/ui";
import { notebooks, notes, pipelineColor, pipelineOf, pipelines, records, site } from "../data";
import { collectionSearchRecords } from "../noteCollections";
import { advancedSearch } from "../search";
import { paramText } from "../text";

const KIND_ICON: Record<string, any> = {
  Chart: ChartLine,
  Dataframe: Database,
  Model: Cpu,
  Notebook: BookOpen,
  Note: BookOpen,
  NoteCollection: Layers,
  Pipeline: Boxes,
  File: FolderOpen,
  Claim: Quote,
  Table: Table2,
};

const KIND_ORDER = ["Chart", "Dataframe", "NoteCollection", "Note", "Table", "Claim", "Model", "Notebook", "File", "Pipeline"];

function kindLabel(k: string) {
  if (k === "Dataframe") return "Data";
  if (k === "NoteCollection") return "Note Collection";
  return k;
}

function toggleSet(prev: Set<string>, val: string): Set<string> {
  const next = new Set(prev);
  if (next.has(val)) next.delete(val);
  else next.add(val);
  return next;
}

/** What is searched for: kept in the address, so that Back from a result, or a copied link, brings it back. */
type View = { query: string; kinds: Set<string>; pipeSet: Set<string>; tag: string | null; sort: "relevance" | "name" };
type Asked = { q?: string; kind?: string; pipeline?: string; tag?: string; sort?: string };

const listed = (v?: string) => new Set((v ?? "").split(",").filter(Boolean));
const viewOf = (a: Asked): View => ({
  query: a.q ?? "",
  kinds: listed(a.kind),
  pipeSet: listed(a.pipeline),
  tag: a.tag || null,
  sort: a.sort === "name" ? "name" : "relevance",
});
const askedBy = (v: View): Asked => ({
  q: v.query || undefined,
  kind: [...v.kinds].join(",") || undefined,
  pipeline: [...v.pipeSet].join(",") || undefined,
  tag: v.tag ?? undefined,
  sort: v.sort === "name" ? "name" : undefined,
});
const textOfAsked = (a: Asked) => JSON.stringify([a.q ?? "", a.kind ?? "", a.pipeline ?? "", a.tag ?? "", a.sort ?? ""]);

export function SearchPage() {
  const navigate = useNavigate();
  const inAddress = useRouterState({ select: (s) => (s.location.search ?? {}) as Record<string, unknown> });
  const asked: Asked = Object.fromEntries(["q", "kind", "pipeline", "tag", "sort"].map((k) => [k, paramText(inAddress[k])]));
  const address = textOfAsked(asked);
  const [view, setView] = useState<View>(() => viewOf(asked));
  const { query, kinds, pipeSet, tag, sort } = view;
  // the addresses this page wrote itself: one that comes back is not a new question, and must not undo what was typed since
  const written = useRef(new Set<string>());
  const change = (patch: Partial<View>) => {
    const next = { ...view, ...patch };
    setView(next);
    written.current.add(textOfAsked(askedBy(next)));
    navigate({ to: "/search" as any, search: askedBy(next) as any, replace: true, resetScroll: false });
  };
  useEffect(() => {
    if (written.current.delete(address)) return;
    setView((now) => (textOfAsked(askedBy(now)) === address ? now : viewOf(asked)));
  }, [address]);

  const searchable = useMemo(
    () => [...records.filter((r) => r.kind !== "Catalog"), ...collectionSearchRecords([...notes, ...notebooks])],
    [],
  );

  const availableKinds = useMemo(() => {
    const present = new Set(searchable.map((r) => r.kind));
    return [...present].sort((a, b) => {
      const ia = KIND_ORDER.indexOf(a);
      const ib = KIND_ORDER.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b);
    });
  }, [searchable]);

  const { items, kindCounts, pipelineCounts, tags } = useMemo(
    () => advancedSearch(searchable, { query, kinds, pipelines: pipeSet, tag, sort }),
    [searchable, query, kinds, pipeSet, tag, sort],
  );

  const filterKey = `${query}\0${[...kinds].join(",")}\0${[...pipeSet].join(",")}\0${tag ?? ""}\0${sort}`;
  const paged = usePaged(items, 25, filterKey);
  const hasFilters = Boolean(query.trim() || kinds.size || pipeSet.size || tag);

  const clearAll = () => change({ query: "", kinds: new Set(), pipeSet: new Set(), tag: null });

  return (
    <>
      <PageHeader
        title="Search"
        description="Every asset and pipeline, by name, description, tag, ID, or the words of its write-up."
      />

      <div className="mb-6 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex min-w-[240px] flex-1 items-center gap-2.5 rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[14px] shadow-card focus-within:border-line-strong">
            <Search className="size-4 shrink-0 text-ink-3" />
            <input
              value={query}
              onChange={(e) => change({ query: e.target.value })}
              placeholder="Search names, descriptions, tags, IDs, or full text…"
              className="flex-1 bg-transparent text-ink outline-none placeholder:text-ink-3"
            />
            {query && (
              <button
                type="button"
                aria-label="Clear search query"
                onClick={() => change({ query: "" })}
                className="rounded p-0.5 text-ink-3 hover:bg-surface-2 hover:text-ink"
              >
                <X className="size-3.5" />
              </button>
            )}
          </label>

          <div role="group" aria-label="Sort order" className="inline-flex rounded-lg border border-line bg-surface p-0.5 shadow-card">
            {(["relevance", "name"] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => change({ sort: mode })}
                aria-pressed={sort === mode}
                className={cx(
                  "rounded-md px-2.5 py-1.5 text-[12.5px] font-medium transition",
                  sort === mode ? "bg-surface-2 text-ink" : "text-ink-3 hover:text-ink",
                )}
              >
                {mode === "relevance" ? "Relevance" : "A–Z"}
              </button>
            ))}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-[11.5px] font-medium uppercase tracking-wider text-ink-3">Type</span>
          <button
            type="button"
            onClick={() => change({ kinds: new Set() })}
            className={cx(
              "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px] font-medium transition",
              kinds.size === 0 ? "border-ink bg-ink text-bg" : "border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink",
            )}
          >
            All
          </button>
          {availableKinds.map((k) => {
            const on = kinds.has(k);
            const count = kindCounts.get(k) ?? 0;
            return (
              <button
                key={k}
                type="button"
                onClick={() => change({ kinds: toggleSet(kinds, k) })}
                className={cx(
                  "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px] font-medium transition",
                  on ? "border-ink bg-ink text-bg" : "border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink",
                  !on && count === 0 && "opacity-45",
                )}
              >
                <span>{kindLabel(k)}</span>
                <span className={cx("tnum text-[11px]", on ? "text-bg/80" : "text-ink-3")}>{count}</span>
              </button>
            );
          })}
        </div>

        {site.mode === "catalog" && pipelines.length > 1 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11.5px] font-medium uppercase tracking-wider text-ink-3">Pipeline</span>
            <button
              type="button"
              onClick={() => change({ pipeSet: new Set() })}
              className={cx(
                "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px] font-medium transition",
                pipeSet.size === 0 ? "border-ink bg-ink text-bg" : "border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink",
              )}
            >
              All
            </button>
            {pipelines.map((p) => {
              const on = pipeSet.has(p.id);
              const count = pipelineCounts.get(p.id) ?? 0;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => change({ pipeSet: toggleSet(pipeSet, p.id) })}
                  className={cx(
                    "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px] font-medium transition",
                    on ? "border-ink bg-ink text-bg" : "border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink",
                    !on && count === 0 && "opacity-45",
                  )}
                >
                  <span className="size-1.5 rounded-full" style={{ background: pipelineColor(p.id) }} />
                  <span>{p.name}</span>
                  <span className={cx("tnum text-[11px]", on ? "text-bg/80" : "text-ink-3")}>{count}</span>
                </button>
              );
            })}
          </div>
        )}

        {tags.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="mr-1 text-[11.5px] font-medium uppercase tracking-wider text-ink-3">Tags</span>
            {tags.slice(0, 15).map(([t, count]) => (
              <button
                key={t}
                type="button"
                onClick={() => change({ tag: tag === t ? null : t })}
                className={cx(
                  "rounded-md px-2 py-0.5 text-[12px] transition",
                  tag === t ? "bg-accent-soft font-medium text-accent-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink-2",
                )}
              >
                #{t.toLowerCase().replace(/\s+/g, "-")} <span className="tnum opacity-70">{count}</span>
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="mb-3 flex items-center justify-between text-[12.5px] text-ink-3">
        <span>
          <span className="tnum font-medium text-ink">{items.length}</span> {items.length === 1 ? "result" : "results"}
        </span>
        {hasFilters && (
          <button type="button" onClick={clearAll} className="font-medium text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
            Clear search and filters
          </button>
        )}
      </div>

      {items.length ? (
        <>
          <Card className="divide-y divide-line overflow-hidden">
            {paged.shown.map((r) => {
              const Icon = KIND_ICON[r.kind] ?? Boxes;
              const p = pipelineOf(r);
              return (
                <div key={r.id} className="flex items-start gap-3.5 px-4 py-3.5 hover:bg-surface-2/60">
                  <span className="mt-0.5 grid size-8 shrink-0 place-items-center rounded-lg border border-line bg-surface">
                    <Icon className="size-4 text-ink-2" strokeWidth={1.8} />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <RecLink r={r} className="text-[14px] font-medium text-ink hover:underline" />
                      <span className="inline-flex shrink-0 items-center gap-1.5 text-[12px] text-ink-3">
                        {p && r.kind !== "Pipeline" && (
                          <>
                            <span className="size-1.5 rounded-full" style={{ background: pipelineColor(p.id) }} />
                            <span>{p.name}</span>
                            <span>·</span>
                          </>
                        )}
                        <span>{kindLabel(r.kind)}</span>
                      </span>
                    </div>
                    {(r._snippet || r.description) && (
                      <p className="mt-0.5 line-clamp-2 text-[12.5px] text-ink-3">
                        {r._snippet ? (
                          <>
                            {r._snippet.before}
                            <mark className="rounded-sm bg-accent-soft px-0.5 text-ink">{r._snippet.match}</mark>
                            {r._snippet.after}
                          </>
                        ) : (
                          r.description
                        )}
                      </p>
                    )}
                    {(r.tags ?? []).length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {(r.tags ?? []).slice(0, 4).map((t) => (
                          <span key={t} className="rounded bg-surface-2 px-1.5 py-0.5 text-[11px] text-ink-3">
                            #{t.toLowerCase().replace(/\s+/g, "-")}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </Card>
          {paged.pager}
        </>
      ) : (
        <Empty>No asset matches these filters.</Empty>
      )}
    </>
  );
}
