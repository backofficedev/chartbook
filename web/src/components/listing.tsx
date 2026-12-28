// What the list pages share: the filters above a list, kept in the page's address so that Back from an asset, a
// reload or a copied link brings them back, and a table's heads that sort it.
import { useNavigate, useRouterState } from "@tanstack/react-router";
import { ArrowDown, ArrowUp, ChevronsUpDown, Search } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { pipelineColor, pipelineOf, pipelines, site, type Rec } from "../data";
import { matchesFilter } from "../search";
import { Addresses } from "../searchView";
import { nextSort, orderOf } from "../sorting";
import { paramText } from "../text";
import { cx } from "./ui";

const KEYS = ["q", "pipeline", "tag", "format", "sort", "show"] as const;
export type ListView = Partial<Record<(typeof KEYS)[number], string>>;

/** What a list is filtered and sorted by: as the address has it, and written to it at each change. */
export function useListView(): [ListView, (patch: ListView) => void] {
  const navigate = useNavigate();
  const inAddress = useRouterState({ select: (s) => (s.location.search ?? {}) as Record<string, unknown> });
  const asked: ListView = Object.fromEntries(KEYS.map((k) => [k, paramText(inAddress[k])]));
  // what is typed is shown at once: the router brings the address back a moment later
  const [view, setView] = useState<ListView>(asked);
  const addresses = useRef<Addresses | null>(null);
  addresses.current ??= new Addresses(asked);
  const change = (patch: ListView) => {
    const next = Object.fromEntries(Object.entries({ ...view, ...patch }).map(([k, v]) => [k, v || undefined])) as ListView;
    setView(next);
    addresses.current!.wrote(next);
    navigate({ to: ".", search: next as any, replace: true, resetScroll: false } as any);
  };
  useEffect(() => {
    if (addresses.current!.came(asked)) setView(asked);
  }, KEYS.map((k) => asked[k]));
  return [view, change];
}

export function Chip({ on, onClick, children, dot }: { on: boolean; onClick: () => void; children: ReactNode; dot?: string }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      title={typeof children === "string" && children.length > 48 ? children : undefined}
      className={cx(
        "inline-flex max-w-full items-center gap-1.5 sm:max-w-sm rounded-full border px-3 py-1 text-[12.5px] font-medium transition",
        on ? "border-ink bg-ink text-bg" : "border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink",
      )}
    >
      {dot && <span className="size-1.5 shrink-0 rounded-full" style={{ background: dot }} />}
      <span className="truncate">{children}</span>
    </button>
  );
}

/** Whether *r* is of the pipeline and the tag the filters say, and its words hold what the box says. */
export const inView = (r: Rec, view: ListView, words: Parameters<typeof matchesFilter>[0] = r) =>
  (!view.pipeline || r.pipeline === view.pipeline) && (!view.tag || (r.tags ?? []).includes(view.tag)) && matchesFilter(words, view.q ?? "");

/** The filters of a list of *of*: a box, in a catalog a chip for each pipeline that has one, and with *tags* a line of theirs. */
export function Filters({ of, view, change, tags = false, children }: { of: Rec[]; view: ListView; change: (patch: ListView) => void; tags?: boolean; children?: ReactNode }) {
  const from = useMemo(() => pipelines.filter((p) => of.some((r) => r.pipeline === p.id)), [of]);
  const tagged = useMemo(() => {
    const n = new Map<string, number>();
    if (tags) for (const r of of) for (const t of r.tags ?? []) n.set(t, (n.get(t) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1]).map(([t]) => t);
  }, [of, tags]);
  if (!of.length) return null;
  return (
    <div className="mb-8 flex flex-col gap-4 print:hidden">
      <div className="flex flex-wrap items-center gap-2">
        <label className="mr-2 flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-[13px] text-ink-3 focus-within:border-line-strong">
          <Search className="size-3.5" />
          <input value={view.q ?? ""} onChange={(e) => change({ q: e.target.value })} placeholder="Filter" aria-label="Filter" className="w-36 bg-transparent text-ink outline-none placeholder:text-ink-3" />
        </label>
        {children}
        {site.mode === "catalog" && (
          <>
            <Chip on={!view.pipeline} onClick={() => change({ pipeline: undefined })}>
              All pipelines
            </Chip>
            {from.map((p) => (
              <Chip key={p.id} on={view.pipeline === p.id} onClick={() => change({ pipeline: view.pipeline === p.id ? undefined : p.id })} dot={pipelineColor(p.id)}>
                {p.name}
              </Chip>
            ))}
          </>
        )}
      </div>
      {tagged.length > 0 && (
        <div className="flex flex-wrap gap-1.5 [overflow-wrap:anywhere]">
          {tagged.map((t) => (
            <button
              key={t}
              type="button"
              aria-pressed={view.tag === t}
              onClick={() => change({ tag: view.tag === t ? undefined : t })}
              className={cx("rounded-md px-2 py-0.5 text-[12px] transition", view.tag === t ? "bg-accent-soft font-medium text-accent-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink-2")}
            >
              #{t}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** The pipeline a row or a card of a list is of, by its dot and name: in a catalog, where they are of several. */
export function FromPipeline({ r, className }: { r: Rec; className?: string }) {
  const p = pipelineOf(r);
  if (site.mode !== "catalog" || !p) return null;
  return (
    <span className={cx("inline-flex min-w-0 items-center gap-1.5 text-[12.5px] text-ink-3", className)}>
      <span className="size-1.5 shrink-0 rounded-full" style={{ background: pipelineColor(p.id) }} />
      <span className="min-w-0 truncate">{p.name}</span>
    </span>
  );
}

/** A head of a table that sorts it: a button, so that the keyboard reaches it, whose column says how it is sorted. */
export function SortHead({ column, sort, onSort, mostFirst, right, className, children }: { column: string; sort?: string; onSort: (sort?: string) => void; mostFirst?: boolean; right?: boolean; className?: string; children: ReactNode }) {
  const order = orderOf(sort, column);
  const Icon = order === "ascending" ? ArrowUp : order === "descending" ? ArrowDown : ChevronsUpDown;
  return (
    <th scope="col" aria-sort={order} className={cx("font-medium", right && "text-right", className)}>
      <button type="button" data-print="" onClick={() => onSort(nextSort(sort, column, mostFirst))} className={cx("group/sort inline-flex items-center gap-1 rounded hover:text-ink", right && "flex-row-reverse", order !== "none" && "text-ink")}>
        {children}
        <Icon aria-hidden className={cx("size-3 shrink-0", order === "none" && "opacity-40 group-hover/sort:opacity-100")} />
      </button>
    </th>
  );
}
