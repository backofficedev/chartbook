import { Link, useNavigate, useRouterState } from "@tanstack/react-router";
import { BookOpen, Boxes, ChartLine, Cpu, Database, FolderOpen, Layers, Quote, Search, Table2, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Card, cx, Empty, PageHeader, usePaged } from "../components/ui";
import { notebooks, notes, pipelineColor, pipelineOf, pipelines, records, site } from "../data";
import { collectionSearchRecords } from "../noteCollections";
import { ColumnFound, SnippetFound, linkOfFound } from "../components/FoundLine";
import { advancedSearch, pipelinesOffered } from "../search";
import { Addresses, askedBy, viewOf, type Asked, type View } from "../searchView";
import { paramText, withoutFormulas } from "../text";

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

/** How many pipelines are offered before "Show all": a catalog of forty filled the page, and what was found was below it. */
const PIPELINES_SHOWN = 8;

export function SearchPage() {
  const navigate = useNavigate();
  const inAddress = useRouterState({ select: (s) => (s.location.search ?? {}) as Record<string, unknown> });
  const asked: Asked = Object.fromEntries(["q", "kind", "pipeline", "tag", "sort"].map((k) => [k, paramText(inAddress[k])]));
  const [view, setView] = useState<View>(() => viewOf(asked));
  const { query, kinds, pipeSet, tag, sort } = view;
  const addresses = useRef<Addresses | null>(null);
  addresses.current ??= new Addresses(asked);
  const change = (patch: Partial<View>) => {
    const next = { ...view, ...patch };
    setView(next);
    addresses.current!.wrote(askedBy(next));
    navigate({ to: "/search" as any, search: askedBy(next) as any, replace: true, resetScroll: false });
  };
  useEffect(() => {
    if (addresses.current!.came(asked)) setView(viewOf(asked));
  }, [asked.q, asked.kind, asked.pipeline, asked.tag, asked.sort]);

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
  const [allPipelines, setAllPipelines] = useState(false);
  const { offered, more } = pipelinesOffered(pipelines, pipelineCounts, pipeSet, allPipelines ? Infinity : PIPELINES_SHOWN);
  const hasFilters = Boolean(query.trim() || kinds.size || pipeSet.size || tag);

  const clearAll = () => change({ query: "", kinds: new Set(), pipeSet: new Set(), tag: null });

  return (
    <>
      <PageHeader
        title="Search"
        description="Every asset and pipeline, by name, description, tag, ID, source, maintainer, a dataset's columns, or the words of its write-up."
      />

      <div className="mb-6 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex min-w-[240px] flex-1 items-center gap-2.5 rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[14px] shadow-card focus-within:border-line-strong">
            <Search className="size-4 shrink-0 text-ink-3" />
            <input
              value={query}
              onChange={(e) => change({ query: e.target.value })}
              placeholder="Search names, descriptions, tags, IDs, columns, or full text…"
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
          <div className="flex flex-wrap items-center gap-1.5 [overflow-wrap:anywhere]">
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
            {offered.map((p) => {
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
            {(more > 0 || allPipelines) && (
              <button
                type="button"
                aria-expanded={allPipelines}
                onClick={() => setAllPipelines(!allPipelines)}
                className="px-1.5 py-1 text-[12.5px] font-medium text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink"
              >
                {allPipelines ? "Show fewer" : `Show ${more} more`}
              </button>
            )}
          </div>
        )}

        {tags.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 [overflow-wrap:anywhere]">
            <span className="mr-1 text-[11.5px] font-medium uppercase tracking-wider text-ink-3">Tags</span>
            {[...tags.filter(([t]) => t === tag), ...tags.filter(([t]) => t !== tag).slice(0, 15)].map(([t, count]) => (
              <button
                key={t}
                type="button"
                aria-pressed={tag === t}
                title={tag === t ? "Take this tag off" : undefined}
                onClick={() => change({ tag: tag === t ? null : t })}
                className={cx(
                  "rounded-md px-2 py-0.5 text-[12px] transition",
                  tag === t ? "border border-ink bg-ink font-medium text-bg" : "text-ink-3 hover:bg-surface-2 hover:text-ink-2",
                )}
              >
                #{t} <span className="tnum opacity-70">{count}</span>
                {tag === t && <X className="ml-1 inline size-3 align-[-2px]" />}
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
                  <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                    <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                      <Link {...(linkOfFound(r) as any)} className="text-[14px] font-medium text-ink hover:underline">
                        {r.name}
                      </Link>
                      <span className="inline-flex min-w-0 max-w-full items-center gap-1.5 text-[12px] text-ink-3">
                        {p && r.kind !== "Pipeline" && (
                          <>
                            <span className="size-1.5 shrink-0 rounded-full" style={{ background: pipelineColor(p.id) }} />
                            <span className="truncate" title={p.name}>{p.name}</span>
                            <span>·</span>
                          </>
                        )}
                        <span className="shrink-0">{kindLabel(r.kind)}</span>
                      </span>
                    </div>
                    {(r._snippet || r._column || r._key || r._by || r.description) && (
                      <p className="mt-0.5 line-clamp-2 text-[12.5px] text-ink-3">
                        {r._snippet ? (
                          <SnippetFound snippet={r._snippet} />
                        ) : r._column ? (
                          <ColumnFound column={r._column} />
                        ) : r._key ? (
                          <ColumnFound column={r._key} what="Value" />
                        ) : r._by ? (
                          <ColumnFound column={r._by} what={r._by.what} />
                        ) : (
                          withoutFormulas(r.description ?? "")
                        )}
                      </p>
                    )}
                    {(r.tags ?? []).length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {(r.tags ?? []).slice(0, 4).map((t) => (
                          <span key={t} className="rounded bg-surface-2 px-1.5 py-0.5 text-[11px] text-ink-3">
                            #{t}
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
