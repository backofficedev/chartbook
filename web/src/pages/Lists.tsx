import { fmtScore } from "../claimValues";
import { counted } from "../text";
import { ArrowRight, BookOpen, CheckCircle2, Cpu, FolderOpen, Layers, Quote, Search, Table2 } from "lucide-react";
import { useMemo, useState } from "react";
import { byId, byKey, charts, claims, dataframes, fileAssets, fmtBytes, fmtDate, fmtInt, models, notebooks, notes, pipelineColor, pipelineOf, pipelines, site, tableMeta, tables, titleCase, type DiagnosticRow, type Rec } from "../data";
import { ChartCard, Lineage } from "../components/parts";
import { Badge, Card, cx, Empty, PageHeader, RecLink, SectionTitle, Stat, usePaged } from "../components/ui";
import { PipelineGrid } from "./Home";
import { decodeReferences, matchesFilter } from "../search";
import { titleOf } from "../exhibit";
import { buildNoteCollections, isNotebookNote } from "../noteCollections";

function Chip({ on, onClick, children, dot }: { on: boolean; onClick: () => void; children: React.ReactNode; dot?: string }) {
  return (
    <button
      onClick={onClick}
      className={cx(
        "inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px] font-medium transition",
        on ? "border-ink bg-ink text-bg" : "border-line bg-surface text-ink-2 hover:border-line-strong hover:text-ink",
      )}
    >
      {dot && <span className="size-1.5 rounded-full" style={{ background: dot }} />}
      {children}
    </button>
  );
}

export function ChartsPage() {
  const [pipe, setPipe] = useState<string | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const tags = useMemo(() => {
    const n = new Map<string, number>();
    for (const c of charts) for (const t of c.tags ?? []) n.set(t, (n.get(t) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1]).map(([t]) => t);
  }, []);
  const shown = charts.filter(
    (c) =>
      (!pipe || c.pipeline === pipe) &&
      (!tag || (c.tags ?? []).includes(tag)) &&
      matchesFilter(c, q),
  );
  return (
    <>
      <PageHeader title="Charts" description={`${counted(charts.length, "chart")}${site.mode === "catalog" ? ` from ${counted(new Set(charts.map((c) => c.pipeline)).size, "pipeline")}` : ""}, each with the data it was drawn from.`} />
      <div className="mb-8 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="mr-2 flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-[13px] text-ink-3 focus-within:border-line-strong">
            <Search className="size-3.5" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" className="w-36 bg-transparent text-ink outline-none placeholder:text-ink-3" />
          </label>
          {site.mode === "catalog" && (
            <>
              <Chip on={!pipe} onClick={() => setPipe(null)}>
                All pipelines
              </Chip>
              {pipelines.filter((p) => charts.some((r) => r.pipeline === p.id)).map((p) => (
                <Chip key={p.id} on={pipe === p.id} onClick={() => setPipe(pipe === p.id ? null : p.id)} dot={pipelineColor(p.id)}>
                  {p.name}
                </Chip>
              ))}
            </>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {tags.map((t) => (
            <button
              key={t}
              onClick={() => setTag(tag === t ? null : t)}
              className={cx("rounded-md px-2 py-0.5 text-[12px] transition", tag === t ? "bg-accent-soft font-medium text-accent-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink-2")}
            >
              #{t}
            </button>
          ))}
        </div>
      </div>
      {shown.length ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((c) => (
            <ChartCard key={c.id} r={c} />
          ))}
        </div>
      ) : (
        <Empty>No chart matches these filters.</Empty>
      )}
    </>
  );
}

export function DataListPage() {
  const [pipe, setPipe] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const shown = dataframes.filter((d) => (!pipe || d.pipeline === pipe) && matchesFilter(d, q));
  return (
    <>
      <PageHeader title="Data" description="Every dataset the pipelines publish: what it is, how far it reaches, and who uses it." />
      <div className="mb-6 flex flex-wrap items-center gap-2">
        <label className="mr-2 flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-[13px] text-ink-3 focus-within:border-line-strong">
          <Search className="size-3.5" />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" className="w-36 bg-transparent text-ink outline-none placeholder:text-ink-3" />
        </label>
        {site.mode === "catalog" && (
          <>
            <Chip on={!pipe} onClick={() => setPipe(null)}>
              All pipelines
            </Chip>
            {pipelines.filter((p) => dataframes.some((r) => r.pipeline === p.id)).map((p) => (
              <Chip key={p.id} on={pipe === p.id} onClick={() => setPipe(pipe === p.id ? null : p.id)} dot={pipelineColor(p.id)}>
                {p.name}
              </Chip>
            ))}
          </>
        )}
      </div>
      {shown.length ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto scrollbar-thin">
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className="border-b border-line text-left text-[12px] text-ink-3">
                  <th className="px-5 py-3 font-medium">Dataset</th>
                  <th className="px-3 py-3 font-medium">Pipeline</th>
                  <th className="px-3 py-3 text-right font-medium">Rows</th>
                  <th className="px-3 py-3 text-right font-medium">Columns</th>
                  <th className="px-3 py-3 font-medium">Covers</th>
                  <th className="px-5 py-3 text-right font-medium">Size</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {shown.map((d) => (
                  <tr key={d.id} className="group hover:bg-surface-2/60">
                    {/* a name of any length keeps room to be read; the table scrolls past it */}
                    <td className="min-w-60 px-5 py-3.5">
                      <RecLink r={d} className="line-clamp-3 max-w-md font-medium text-ink group-hover:underline" />
                      <div className="mt-0.5 line-clamp-1 max-w-md text-[12.5px] text-ink-3">{d.description}</div>
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5 text-ink-2">
                      <span className="inline-flex items-center gap-1.5">
                        <span className="size-1.5 rounded-full" style={{ background: pipelineColor(d.pipeline) }} />
                        {pipelineOf(d)?.name}
                      </span>
                    </td>
                    <td className="tnum px-3 py-3.5 text-right text-ink-2">{fmtInt(d.row_count)}</td>
                    <td className="tnum px-3 py-3.5 text-right text-ink-2">{d.column_count ?? d.columns?.length}</td>
                    <td className="tnum whitespace-nowrap px-3 py-3.5 text-ink-2">
                      {d.date_range ? `${fmtDate(d.date_range.first, { year: "numeric", month: "short" })} – ${fmtDate(d.date_range.last, { year: "numeric", month: "short" })}` : ""}
                      {d.location?.kind === "query" && (
                        <span className="ml-2">
                          <Badge>query</Badge>
                        </span>
                      )}
                    </td>
                    <td className="tnum whitespace-nowrap px-5 py-3.5 text-right text-ink-3">{fmtBytes(d.size_bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : (
        <Empty>No dataset matches these filters.</Empty>
      )}
    </>
  );
}

export function ModelsPage() {
  return (
    <>
      <PageHeader title="Models" description="Trained models, the data each was trained on, and whether that data has moved since." />
      <div className="grid gap-4 md:grid-cols-2">
        {models.map((m) => (
          <RecLink key={m.id} r={m} className="group rounded-xl border border-line bg-surface p-5 shadow-card transition hover:border-line-strong">
            <div className="flex items-center justify-between">
              <span className="grid size-9 place-items-center rounded-lg bg-surface-2">
                <Cpu className="size-4 text-ink-2" />
              </span>
              {(m.stale_inputs ?? []).length ? <Badge tone="warn">Out of date</Badge> : <Badge tone="good">Up to date</Badge>}
            </div>
            <h3 className="mt-4 text-[16px] font-semibold tracking-tight text-ink">{m.name}</h3>
            <p className="mt-1 text-[13.5px] text-ink-3">{m.description}</p>
            <div className="tnum mt-5 flex flex-wrap gap-x-6 gap-y-2 border-t border-line pt-4 text-[12.5px]">
              {Object.entries(m.metrics ?? {})
                .slice(0, 3)
                .map(([k, v]) => (
                  <div key={k}>
                    <div className="text-ink-3">{k.replace(/_/g, " ")}</div>
                    <div className="mt-0.5 font-medium text-ink">{fmtScore(v)}</div>
                  </div>
                ))}
            </div>
          </RecLink>
        ))}
      </div>
    </>
  );
}

export function NotebooksPage() {
  return (
    <>
      <PageHeader title="Notebooks" description="Executed notebooks, as they ran in the last build." />
      <Card className="divide-y divide-line overflow-hidden">
        {notebooks.map((n) => (
          <RecLink key={n.id} r={n} className="group flex items-center gap-4 px-5 py-4 hover:bg-surface-2">
            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
              <BookOpen className="size-4 text-ink-2" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[14px] font-medium text-ink group-hover:underline">{n.name}</span>
              <span className="block truncate text-[12.5px] text-ink-3">{n.description}</span>
            </span>
            <span className="hidden items-center gap-1.5 text-[12.5px] text-ink-3 sm:flex">
              <span className="size-1.5 rounded-full" style={{ background: pipelineColor(n.pipeline) }} />
              {pipelineOf(n)?.name}
            </span>
            <span className="tnum hidden w-20 text-right text-[12.5px] text-ink-3 md:block">{n.cell_count} cells</span>
          </RecLink>
        ))}
      </Card>
    </>
  );
}

export function LineagePage() {
  return (
    <>
      <PageHeader title="Lineage" description={site.mode === "catalog" ? "From each pipeline to the data it makes and every chart and model drawn from it. Click a box to open it; hover to follow its path; a dashed line crosses from one pipeline to another." : "From each source to every chart and model it feeds. Hover a box to follow its path; a dashed line crosses from one pipeline to another."} />
      <Card className="p-6">
        <Lineage />
      </Card>
    </>
  );
}

export function FilesPage() {
  return (
    <>
      <PageHeader title="Files" description="Folders and files the pipelines publish as they are: documents, archives, partitioned data." />
      <Card className="divide-y divide-line overflow-hidden">
        {fileAssets.map((f) => (
          <RecLink key={f.id} r={f} className="group flex items-center gap-4 px-5 py-4 hover:bg-surface-2">
            <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
              <FolderOpen className="size-4 text-ink-2" />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[14px] font-medium text-ink group-hover:underline">{f.name}</span>
              <span className="block truncate text-[12.5px] text-ink-3">{f.description}</span>
            </span>
            <span className="tnum hidden text-[12.5px] text-ink-3 sm:block">{f.file_count != null ? counted(f.file_count, "file") : ""}</span>
          </RecLink>
        ))}
      </Card>
    </>
  );
}

/** A list page's filter box: what Claims, Charts, Tables and Notes filter by. */
function FilterBox({ q, setQ, children }: { q: string; setQ: (q: string) => void; children?: React.ReactNode }) {
  return (
    <div className="mb-8 flex flex-wrap items-center gap-3">
      <label className="flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-[13px] text-ink-3 focus-within:border-line-strong">
        <Search className="size-3.5" />
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" className="w-36 bg-transparent text-ink outline-none placeholder:text-ink-3" />
      </label>
      {children}
    </div>
  );
}

export function NotesPage() {
  const [q, setQ] = useState("");
  const [fmt, setFmt] = useState<"all" | "markdown" | "notebook">("all");
  const allNotes = useMemo(() => [...notes, ...notebooks], []);
  const collections = useMemo(() => buildNoteCollections(allNotes), [allNotes]);
  const hasMd = allNotes.some((n) => !isNotebookNote(n));
  const hasNb = allNotes.some(isNotebookNote);
  const matching = allNotes.filter(
    (n) => (fmt === "all" || (fmt === "notebook" ? isNotebookNote(n) : !isNotebookNote(n))) && matchesFilter(n, q),
  );
  const { shown, pager } = usePaged(matching, 25, `${q}\0${fmt}`);
  const showCollections = collections.length > 0 && !q.trim() && fmt === "all";
  return (
    <>
      <PageHeader title="Notes" description={`${allNotes.length} note${allNotes.length === 1 ? "" : "s"}: markdown write-ups and notebooks that cite and embed the charts, tables and claims they discuss.`} />
      {allNotes.length > 0 && (
        <FilterBox q={q} setQ={setQ}>
          {hasMd && hasNb && (
            <div role="group" aria-label="Format" className="inline-flex rounded-lg border border-line bg-surface p-0.5 shadow-card">
              {(["all", "markdown", "notebook"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setFmt(mode)}
                  aria-pressed={fmt === mode}
                  className={cx(
                    "rounded-md px-2.5 py-1 text-[12.5px] font-medium transition",
                    fmt === mode ? "bg-surface-2 text-ink" : "text-ink-3 hover:text-ink",
                  )}
                >
                  {mode === "all" ? "All" : mode === "markdown" ? "Markdown" : "Notebooks"}
                </button>
              ))}
            </div>
          )}
        </FilterBox>
      )}
      {showCollections && (
        <section className="mb-10">
          <SectionTitle aside={`${collections.length}`}>Note Collections</SectionTitle>
          <div className="grid gap-4 md:grid-cols-2">
            {collections.map((c) => {
              const pipeRec = pipelineOf(c.lead);
              return (
                <RecLink key={c.id} r={c.lead} className="group block h-full min-w-0">
                  <Card className="flex h-full flex-col p-5 transition group-hover:border-line-strong">
                    <div className="flex items-start justify-between gap-3">
                      <div className="flex min-w-0 items-start gap-3">
                        <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                          <Layers className="size-4 text-ink-2" />
                        </span>
                        <div className="min-w-0">
                          <span className="block text-[15px] font-semibold tracking-tight text-ink group-hover:underline">
                            {c.name}
                          </span>
                          {c.description && <p className="mt-1 line-clamp-2 text-[13px] text-ink-3">{c.description}</p>}
                        </div>
                      </div>
                      <span className="shrink-0 whitespace-nowrap">
                        <Badge>{counted(c.items.length, "note")}</Badge>
                      </span>
                    </div>
                    <div className="mt-auto flex items-center justify-between pt-4 text-[12px] text-ink-3">
                      {site.mode === "catalog" && pipeRec ? (
                        <span className="inline-flex items-center gap-1.5">
                          <span className="size-1.5 rounded-full" style={{ background: pipelineColor(pipeRec.id) }} />
                          <span>{pipeRec.name}</span>
                        </span>
                      ) : (
                        <span />
                      )}
                      <ArrowRight className="size-4 text-ink-3 transition group-hover:translate-x-0.5 group-hover:text-ink" />
                    </div>
                  </Card>
                </RecLink>
              );
            })}
          </div>
        </section>
      )}
      {showCollections && <SectionTitle aside={`${allNotes.length}`}>All Notes</SectionTitle>}
      {shown.length ? (
        <Card className="divide-y divide-line overflow-hidden">
          {shown.map((n) => (
            <RecLink key={n.id} r={n} className="group flex items-center gap-4 px-5 py-4 hover:bg-surface-2">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                <BookOpen className="size-4 text-ink-2" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex items-center gap-2">
                  <span className="truncate text-[14px] font-medium text-ink group-hover:underline">{n.name}</span>
                  {isNotebookNote(n) && <Badge>Notebook</Badge>}
                </span>
                <span className="block truncate text-[12.5px] text-ink-3">{n.description}</span>
              </span>
              {site.mode === "catalog" && pipelineOf(n) && <span className="hidden truncate text-[12.5px] text-ink-3 md:block">{pipelineOf(n)!.name}</span>}
            </RecLink>
          ))}
        </Card>
      ) : (
        <Empty>{allNotes.length ? "No note matches this filter." : "No notes yet."}</Empty>
      )}
      {pager}
    </>
  );
}

export function TablesPage() {
  const [q, setQ] = useState("");
  const matching = tables.filter((t) => matchesFilter({ ...t, title: titleOf(t) }, q));
  const { shown, pager } = usePaged(matching, 25, q);
  return (
    <>
      <PageHeader
        title="Tables"
        description={`${counted(tables.length, "table")}${site.mode === "catalog" ? ` across ${counted(new Set(tables.map((t) => t.pipeline)).size, "pipeline")}` : ""}: results as the paper shows them, each value checked where it is cited.`}
      />
      {tables.length > 0 && <FilterBox q={q} setQ={setQ} />}
      {shown.length ? (
        <Card className="divide-y divide-line overflow-hidden">
          {shown.map((t) => (
            <RecLink key={t.id} r={t} className="group flex items-center gap-4 px-5 py-4 hover:bg-surface-2">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                <Table2 className="size-4 text-ink-2" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[14px] font-medium text-ink group-hover:underline">{titleOf(t)}</span>
                <span className="block truncate text-[12.5px] text-ink-3">{t.description}</span>
              </span>
              {site.mode === "catalog" && pipelineOf(t) && <span className="hidden truncate text-[12.5px] text-ink-3 md:block">{pipelineOf(t)!.name}</span>}
              <span className="tnum hidden text-[12.5px] text-ink-3 sm:block">{tableMeta(t)}</span>
            </RecLink>
          ))}
        </Card>
      ) : (
        <Empty>{tables.length ? "No table matches this filter." : "No tables yet."}</Empty>
      )}
      {pager}
    </>
  );
}

export function ClaimsPage() {
  const [pipe, setPipe] = useState<string | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const tags = useMemo(() => {
    const n = new Map<string, number>();
    for (const c of claims) for (const t of c.tags ?? []) n.set(t, (n.get(t) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1]).map(([t]) => t);
  }, []);
  // every claim is filtered first, then paged; a store's body is read as the page shows it ("150&#44;000" is "150,000")
  const matching = claims.filter(
    (c) =>
      (!pipe || c.pipeline === pipe) &&
      (!tag || (c.tags ?? []).includes(tag)) &&
      (!q || decodeReferences(`${c.name} ${c.description ?? ""} ${c.body ?? ""} ${c.id}`).toLowerCase().includes(q.toLowerCase())),
  );
  const { shown, pager } = usePaged(matching, 25, JSON.stringify([pipe, tag, q]));
  return (
    <>
      <PageHeader
        title="Claims"
        description={`${counted(claims.length, "claim")}${site.mode === "catalog" ? ` across ${counted(new Set(claims.map((c) => c.pipeline)).size, "pipeline")}` : ""}, with typed values, provenance, and cross-links.`}
      />
      <div className="mb-8 flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <label className="mr-2 flex items-center gap-2 rounded-full border border-line bg-surface px-3 py-1 text-[13px] text-ink-3 focus-within:border-line-strong">
            <Search className="size-3.5" />
            <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Filter" className="w-36 bg-transparent text-ink outline-none placeholder:text-ink-3" />
          </label>
          {site.mode === "catalog" && (
            <>
              <Chip on={!pipe} onClick={() => setPipe(null)}>
                All pipelines
              </Chip>
              {pipelines.filter((p) => claims.some((r) => r.pipeline === p.id)).map((p) => (
                <Chip key={p.id} on={pipe === p.id} onClick={() => setPipe(pipe === p.id ? null : p.id)} dot={pipelineColor(p.id)}>
                  {p.name}
                </Chip>
              ))}
            </>
          )}
        </div>
        {tags.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {tags.map((t) => (
              <button
                key={t}
                onClick={() => setTag(tag === t ? null : t)}
                className={cx("rounded-md px-2 py-0.5 text-[12px] transition", tag === t ? "bg-accent-soft font-medium text-accent-ink" : "text-ink-3 hover:bg-surface-2 hover:text-ink-2")}
              >
                #{t}
              </button>
            ))}
          </div>
        )}
      </div>
      {shown.length ? (
        <Card className="divide-y divide-line overflow-hidden">
          {shown.map((c) => {
            const fmt = c.location?.data_format ?? (c.table ? "csv" : c.values ? "toml" : "prose");
            const meta =
              fmt === "csv" && c.table
                ? `${fmtInt(c.table.row_count ?? c.table.rows.length)} rows`
                : c.values && Object.keys(c.values).length
                  ? counted(Object.keys(c.values).length, "value")
                  : "prose";
            const preview = decodeReferences((c.description || c.body || "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1"));
            return (
              <RecLink key={c.id} r={c} className="group flex items-start gap-4 px-5 py-4 hover:bg-surface-2">
                <span className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                  <Quote className="size-4 text-ink-2" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-[14.5px] font-medium text-ink group-hover:underline">{titleOf(c)}</span>
                    <Badge tone="neutral">{meta}</Badge>
                  </span>
                  {preview && <span className="mt-1 line-clamp-2 block text-[13px] text-ink-3">{preview}</span>}
                </span>
                {site.mode === "catalog" && (
                  <span className="hidden shrink-0 items-center gap-1.5 pt-1 text-[12.5px] text-ink-3 sm:flex">
                    <span className="size-1.5 rounded-full" style={{ background: pipelineColor(c.pipeline) }} />
                    {pipelineOf(c)?.name}
                  </span>
                )}
              </RecLink>
            );
          })}
        </Card>
      ) : (
        <Empty>No claim matches these filters.</Empty>
      )}
      {pager}
    </>
  );
}

export function PipelinesPage() {
  return (
    <>
      <PageHeader title="Pipelines" description={`${counted(pipelines.length, "pipeline")}, each with the charts, data and models it makes.`} />
      <PipelineGrid />
    </>
  );
}

const POLICY_KIND: Record<string, string> = { project: "Pipelines", dataframes: "Dataframes", charts: "Charts", claims: "Claims", models: "Models", files: "Files", notebooks: "Notebooks" };

function DiagnosticLine({ row }: { row: DiagnosticRow }) {
  const r = row.key ? byKey.get(row.key) : undefined;
  return (
    <li className="flex flex-col gap-2 px-4 py-3 md:flex-row md:items-center md:gap-4">
      <div className="flex min-w-0 flex-1 items-center gap-3">
        <span className="w-[86px] shrink-0">
          <Badge>{titleCase(row.type === "dataframe" ? "data" : row.type)}</Badge>
        </span>
        <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">
          {r ? <RecLink r={r} className="hover:underline" /> : <span className="font-mono text-[13px]">{row.identifier}</span>}
        </span>
      </div>
      {row.missing.length ? (
        <span className="flex flex-wrap gap-1.5 md:max-w-[55%] md:justify-end">
          {row.missing.map((m) => (
            <span key={m} className="rounded-md bg-warn-soft px-1.5 py-0.5 font-mono text-[11.5px] text-warn">
              {m}
            </span>
          ))}
        </span>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-[12.5px] text-good">
          <CheckCircle2 className="size-3.5" /> Complete
        </span>
      )}
    </li>
  );
}

/** The catalog's diagnostics: each pipeline's and asset's fields the catalog's policy requires and it does not declare. */
export function DiagnosticsPage() {
  const d = site.diagnostics;
  const [all, setAll] = useState(false);
  if (!d) return <Empty>Diagnostics are made for a catalog: this site is a pipeline's.</Empty>;
  const rows = d.rows;
  const complete = rows.filter((r) => !r.missing.length).length;
  // With no policy in catalog.toml nothing is required, and these are the fields ChartBook suggests
  const policy = Object.values(site.catalog?.policy?.required ?? {}).some((fields) => Array.isArray(fields) && fields.length > 0);
  const shown = all ? rows : rows.filter((r) => r.missing.length);
  const byPipeline = new Map<string, DiagnosticRow[]>();
  for (const row of shown) byPipeline.set(row.pipeline, [...(byPipeline.get(row.pipeline) ?? []), row]);
  return (
    <>
      <PageHeader
        title="Diagnostics"
        description={
          policy
            ? "What each pipeline and asset declares in its chartbook.toml, against the fields this catalog's policy requires."
            : "What each pipeline and asset could still say of itself in its chartbook.toml. This catalog has no policy, so none of these fields is required."
        }
      />
      <Card className="mb-10 grid grid-cols-2 gap-6 p-6 md:grid-cols-3">
        <Stat label="Complete" value={`${complete} of ${rows.length}`} sub={rows.length ? `${Math.round((100 * complete) / rows.length)}%` : undefined} />
        <Stat label="Missing a field" value={rows.length - complete} />
        <Stat label="Pipelines" value={new Set(rows.map((r) => r.pipeline)).size} />
      </Card>
      <div className="mb-5 flex flex-wrap gap-2">
        <Chip on={!all} onClick={() => setAll(false)}>
          Missing a field
        </Chip>
        <Chip on={all} onClick={() => setAll(true)}>
          Everything
        </Chip>
      </div>
      {!shown.length && <Empty>Every pipeline and asset declares every {policy ? "field the policy requires" : "suggested field"}.</Empty>}
      <div className="space-y-8">
        {[...byPipeline].map(([id, list]) => (
          <section key={id}>
            <div className="mb-2 flex items-center gap-2 text-[13.5px] font-semibold text-ink">
              <span className="size-2.5 rounded-full" style={{ background: pipelineColor(id) }} />
              {byId.get(id)?.name ?? id}
              <span className="font-mono text-[12px] font-normal text-ink-3">{id}</span>
            </div>
            <Card className="overflow-hidden">
              <ul className="divide-y divide-line">
                {list.map((row) => (
                  <DiagnosticLine key={`${row.type}:${row.identifier}`} row={row} />
                ))}
              </ul>
            </Card>
          </section>
        ))}
      </div>
      <section className="mt-12">
        <SectionTitle>{policy ? "What the policy requires" : "The suggested fields"}</SectionTitle>
        <Card className="divide-y divide-line">
          {Object.entries(d.required)
            .filter(([, fields]) => fields.length)
            .map(([kind, fields]) => (
              <div key={kind} className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:gap-4">
                <span className="w-[110px] shrink-0 text-[13px] font-medium text-ink-2">{POLICY_KIND[kind] ?? titleCase(kind)}</span>
                <span className="flex flex-wrap gap-1.5">
                  {fields.map((f) => (
                    <code key={f} className="rounded-md bg-surface-2 px-1.5 py-0.5 font-mono text-[11.5px] text-ink-2">
                      {f}
                    </code>
                  ))}
                </span>
              </div>
            ))}
        </Card>
        <p className="mt-3 text-[12.5px] text-ink-3">
          A catalog's <code className="font-mono">catalog.toml</code> can require fields of its own choice, under <code className="font-mono">[policy.required]</code>.
        </p>
      </section>
    </>
  );
}
