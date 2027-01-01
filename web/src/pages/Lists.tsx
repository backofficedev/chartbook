import { fmtScore } from "../claimValues";
import { counted, dotted, withoutCharts } from "../text";
import { ArrowRight, BookOpen, CheckCircle2, Cpu, FolderOpen, Layers, Quote, Table2 } from "lucide-react";
import { useMemo } from "react";
import { movedInputs } from "../training";
import { byId, byKey, charts, claims, dataframes, fileAssets, fmtBytes, fmtDataDate, fmtInt, models, notebooks, notes, pipelineColor, hasPolicy, mustHave, pipelineOf, pipelines, records, site, tableMeta, tables, titleCase, type DiagnosticRow, type Rec } from "../data";
import { Chip, Filters, FromPipeline, inView, SortHead, useListView } from "../components/listing";
import { ChartCard, Lineage } from "../components/parts";
import { Badge, Card, cx, Empty, PageHeader, RecLink, SectionTitle, Stat, usePaged } from "../components/ui";
import { LatestVerdict, ReviewBadge } from "../components/Reviews";
import { Words } from "../components/Words";
import { PipelineGrid } from "./Home";
import { decodeReferences, folded } from "../search";
import { reviewCoverage } from "../snapshotWords";
import { sorted } from "../sorting";
import { titleOf } from "../exhibit";
import { own } from "../own";
import { buildNoteCollections, isNotebookNote } from "../noteCollections";

const inCatalog = site.mode === "catalog";

/** A list with nothing in it: that there is none, or that the filters leave none. */
const Nothing = ({ of, one }: { of: Rec[]; one: string }) => <Empty>{of.length ? `No ${one} matches these filters.` : `No ${one}s yet.`}</Empty>;

export function ChartsPage() {
  const [view, change] = useListView();
  const shown = charts.filter((c) => inView(c, view));
  return (
    <>
      <PageHeader title="Charts" description={charts.length ? `${counted(charts.length, "chart")}${inCatalog ? ` from ${counted(new Set(charts.map((c) => c.pipeline)).size, "pipeline")}` : ""}, each with the data it was drawn from.` : undefined} />
      <Filters of={charts} view={view} change={change} tags />
      {shown.length ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {shown.map((c) => (
            <ChartCard key={c.id} r={c} />
          ))}
        </div>
      ) : (
        <Nothing of={charts} one="chart" />
      )}
    </>
  );
}

/** What the Data list sorts by, under the names the address has them. */
const DATA_COLUMNS: Record<string, (d: Rec) => string | number | undefined> = {
  name: (d) => d.name,
  pipeline: (d) => pipelineOf(d)?.name,
  rows: (d) => d.row_count,
  columns: (d) => d.column_count ?? d.columns?.length,
  covers: (d) => d.date_range?.last,
  size: (d) => d.size_bytes,
};

export function DataListPage() {
  const [view, change] = useListView();
  const shown = sorted(dataframes.filter((d) => inView(d, view)), view.sort, DATA_COLUMNS);
  const head = { sort: view.sort, onSort: (sort?: string) => change({ sort }) };
  const month = (iso: string) => fmtDataDate(iso, { year: "numeric", month: "short" });
  return (
    <>
      <PageHeader title="Data" description={dataframes.length ? (inCatalog ? "Every dataset the pipelines publish: what it is, how far it reaches, and who uses it." : "Every dataset this pipeline makes: what it is and how far it reaches.") : undefined} />
      <Filters of={dataframes} view={view} change={change} />
      {shown.length ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto scrollbar-thin">
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className="border-b border-line text-left text-[12px] text-ink-3">
                  <SortHead column="name" {...head} className="px-5 py-3">Dataset</SortHead>
                  {inCatalog && <SortHead column="pipeline" {...head} className="px-3 py-3 max-xl:hidden">Pipeline</SortHead>}
                  <SortHead column="rows" {...head} mostFirst right className="px-3 py-3">Rows</SortHead>
                  <SortHead column="columns" {...head} mostFirst right className="px-3 py-3">Columns</SortHead>
                  <SortHead column="covers" {...head} mostFirst className="px-3 py-3">Covers</SortHead>
                  <SortHead column="size" {...head} mostFirst right className="px-5 py-3">Size</SortHead>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {shown.map((d) => (
                  <tr key={d.id} className="group hover:bg-surface-2/60">
                    {/* a name of any length keeps room to be read; the table scrolls past it on a phone, and
                        between a phone and a wide screen the name has what the numbers leave */}
                    <td className="min-w-60 px-5 py-3.5 md:max-xl:w-full md:max-xl:min-w-52 md:max-xl:max-w-0">
                      <RecLink r={d} className="line-clamp-3 max-w-md font-medium text-ink [overflow-wrap:anywhere] group-hover:underline" />
                      <div className="mt-0.5 line-clamp-1 max-w-md text-[12.5px] text-ink-3">{d.description}</div>
                      {/* where the table is narrow, its pipeline is here and not in a column of its own */}
                      <FromPipeline r={d} className="mt-1 max-w-60 md:max-w-full xl:hidden" />
                    </td>
                    {inCatalog && (
                      <td className="px-3 py-3.5 text-ink-2 max-xl:hidden">
                        <FromPipeline r={d} className="max-w-56 !text-[13.5px] !text-ink-2" />
                      </td>
                    )}
                    <td className="tnum px-3 py-3.5 text-right text-ink-2">{fmtInt(d.row_count)}</td>
                    <td className="tnum px-3 py-3.5 text-right text-ink-2">{d.column_count ?? d.columns?.length}</td>
                    <td className="tnum px-3 py-3.5 text-ink-2">
                      <span className="mr-2 whitespace-nowrap">{d.date_range ? `${month(d.date_range.first)} – ${month(d.date_range.last)}` : ""}</span>
                      {d.location?.kind === "query" && <Badge>query</Badge>}
                    </td>
                    <td className="tnum whitespace-nowrap px-5 py-3.5 text-right text-ink-3">{fmtBytes(d.size_bytes)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      ) : (
        <Nothing of={dataframes} one="dataset" />
      )}
    </>
  );
}

/** Whether a model's data moved since; nothing where that is not known. */
function ModelBadge({ m }: { m: Rec }) {
  const moved = movedInputs(m, (id) => byId.get(id));
  return moved ? <Badge tone={moved.length ? "warn" : "good"}>{moved.length ? "Out of date" : "Up to date"}</Badge> : null;
}

export function ModelsPage() {
  const [view, change] = useListView();
  const shown = models.filter((m) => inView(m, view));
  return (
    <>
      <PageHeader title="Models" description={models.length ? "Trained models, the data each was trained on, and whether that data has moved since." : undefined} />
      <Filters of={models} view={view} change={change} />
      {!shown.length && <Nothing of={models} one="model" />}
      <div className="grid gap-4 md:grid-cols-2">
        {shown.map((m) => (
          <RecLink key={m.id} r={m} className="group rounded-xl border border-line bg-surface p-5 shadow-card transition hover:border-line-strong">
            <div className="flex items-center justify-between">
              <span className="grid size-9 place-items-center rounded-lg bg-surface-2">
                <Cpu className="size-4 text-ink-2" />
              </span>
              <span className="flex flex-wrap justify-end gap-1.5">
                <ReviewBadge r={m} row />
                <ModelBadge m={m} />
              </span>
            </div>
            <h3 className="mt-4 text-[16px] font-semibold tracking-tight text-ink">{m.name}</h3>
            <p className="mt-1 text-[13.5px] text-ink-3">{m.description}</p>
            <FromPipeline r={m} className="mt-2 max-w-full" />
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
  if (!notebooks.length)
    return (
      <>
        <PageHeader title="Notebooks" />
        <Nothing of={notebooks} one="notebook" />
      </>
    );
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
              <FromPipeline r={n} className="mt-0.5 max-w-full sm:hidden" />
            </span>
            <span className="hidden min-w-0 max-w-[40%] items-center gap-1.5 text-[12.5px] text-ink-3 sm:flex">
              <span className="size-1.5 shrink-0 rounded-full" style={{ background: pipelineColor(n.pipeline) }} />
              <span className="truncate" title={pipelineOf(n)?.name}>{pipelineOf(n)?.name}</span>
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
      <PageHeader title="Lineage" description={inCatalog ? "From each pipeline to the data it makes and every chart and model drawn from it. Click a box to open it; hover to follow its path; a dashed line crosses from one pipeline to another." : "From each source to every chart and model it feeds. Hover a box to follow its path; a dashed line crosses from one pipeline to another."} />
      <Card className="p-6">
        <Lineage />
      </Card>
    </>
  );
}

export function FilesPage() {
  const [view, change] = useListView();
  const shown = fileAssets.filter((f) => inView(f, view));
  return (
    <>
      <PageHeader title="Files" description={fileAssets.length ? "Folders and files the pipelines publish as they are: documents, archives, partitioned data." : undefined} />
      <Filters of={fileAssets} view={view} change={change} />
      {shown.length ? (
        <Card className="divide-y divide-line overflow-hidden">
          {shown.map((f) => (
            <RecLink key={f.id} r={f} className="group flex items-center gap-4 px-5 py-4 hover:bg-surface-2">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                <FolderOpen className="size-4 text-ink-2" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[14px] font-medium text-ink group-hover:underline">{f.name}</span>
                <span className="block truncate text-[12.5px] text-ink-3">{f.description}</span>
                <FromPipeline r={f} className="mt-1 max-w-full md:hidden" />
              </span>
              <FromPipeline r={f} className="shrink-0 max-md:hidden" />
              <span className="tnum hidden shrink-0 text-[12.5px] text-ink-3 sm:block">{f.file_count != null ? counted(f.file_count, "file") : ""}</span>
            </RecLink>
          ))}
        </Card>
      ) : (
        <Nothing of={fileAssets} one="published file" />
      )}
    </>
  );
}

export function NotesPage() {
  const [view, change] = useListView();
  const fmt = view.format === "markdown" || view.format === "notebook" ? view.format : "all";
  const allNotes = useMemo(() => [...notes, ...notebooks], []);
  const collections = useMemo(() => buildNoteCollections(allNotes), [allNotes]);
  const hasMd = allNotes.some((n) => !isNotebookNote(n));
  const hasNb = allNotes.some(isNotebookNote);
  const matching = allNotes.filter(
    (n) => (fmt === "all" || (fmt === "notebook" ? isNotebookNote(n) : !isNotebookNote(n))) && inView(n, view),
  );
  const { shown, pager } = usePaged(matching, 25, JSON.stringify([view.q, fmt, view.pipeline]));
  const showCollections = collections.length > 0 && !view.q?.trim() && fmt === "all" && !view.pipeline;
  return (
    <>
      <PageHeader title="Notes" description={allNotes.length ? `${counted(allNotes.length, "note")}: markdown write-ups and notebooks that cite and embed the charts, tables and claims they discuss.` : undefined} />
      {allNotes.length > 0 && (
        <Filters of={allNotes} view={view} change={change}>
          {hasMd && hasNb && (
            <div role="group" aria-label="Format" className="inline-flex rounded-lg border border-line bg-surface p-0.5 shadow-card">
              {(["all", "markdown", "notebook"] as const).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => change({ format: mode === "all" ? undefined : mode })}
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
        </Filters>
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
                      {inCatalog && pipeRec ? (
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
                <FromPipeline r={n} className="mt-1 max-w-full md:hidden" />
              </span>
              <FromPipeline r={n} className="shrink-0 max-md:hidden" />
            </RecLink>
          ))}
        </Card>
      ) : (
        <Nothing of={allNotes} one="note" />
      )}
      {pager}
    </>
  );
}

export function TablesPage() {
  const [view, change] = useListView();
  const matching = tables.filter((t) => inView(t, view, { ...t, title: titleOf(t) }));
  const { shown, pager } = usePaged(matching, 25, JSON.stringify([view.q, view.pipeline]));
  return (
    <>
      <PageHeader
        title="Tables"
        description={tables.length ? `${counted(tables.length, "table")}${inCatalog ? ` across ${counted(new Set(tables.map((t) => t.pipeline)).size, "pipeline")}` : ""}: results as the paper shows them, each value checked where it is cited.` : undefined}
      />
      <Filters of={tables} view={view} change={change} />
      {shown.length ? (
        <Card className="divide-y divide-line overflow-hidden">
          {shown.map((t) => (
            <RecLink key={t.id} r={t} className="group flex items-center gap-4 px-5 py-4 hover:bg-surface-2">
              <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                <Table2 className="size-4 text-ink-2" />
              </span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="truncate text-[14px] font-medium text-ink group-hover:underline">{titleOf(t)}</span>
                  <ReviewBadge r={t} row />
                  <LatestVerdict r={t} brief />
                </span>
                <span className="block truncate text-[12.5px] text-ink-3">{t.description}</span>
                <FromPipeline r={t} className="mt-1 max-w-full md:hidden" />
              </span>
              <FromPipeline r={t} className="shrink-0 max-md:hidden" />
              <span className="tnum hidden shrink-0 text-[12.5px] text-ink-3 sm:block">{tableMeta(t)}</span>
            </RecLink>
          ))}
        </Card>
      ) : (
        <Nothing of={tables} one="table" />
      )}
      {pager}
    </>
  );
}

export function ClaimsPage() {
  const [view, change] = useListView();
  // every claim is filtered first, then paged; a store's body is read as the page shows it ("150&#44;000" is "150,000")
  const matching = claims.filter(
    (c) => inView(c, { ...view, q: undefined }) && (!view.q || folded(decodeReferences(`${titleOf(c)} ${c.name} ${c.description ?? ""} ${withoutCharts(c.body ?? "")} ${c.id}`)).includes(folded(view.q))),
  );
  const { shown, pager } = usePaged(matching, 25, JSON.stringify([view.pipeline, view.tag, view.q]));
  return (
    <>
      <PageHeader
        title="Claims"
        description={claims.length ? `${counted(claims.length, "claim")}${inCatalog ? ` across ${counted(new Set(claims.map((c) => c.pipeline)).size, "pipeline")}` : ""}, each with its numbers, what they were made from and who reviewed them.` : undefined}
      />
      <Filters of={claims} view={view} change={change} tags />
      {shown.length ? (
        <Card className="divide-y divide-line overflow-hidden">
          {shown.map((c) => {
            const fmt = c.location?.data_format ?? (c.table ? "csv" : c.values ? "toml" : "prose");
            const meta =
              fmt === "csv" && c.table
                ? `${fmtInt(c.table.row_count ?? c.table.rows.length)} rows`
                : c.values && Object.keys(c.values).length
                  ? counted(Object.keys(c.values).length, "value")
                  : "words only";
            const preview = c.description || withoutCharts(c.body ?? "");
            return (
              <RecLink key={c.id} r={c} className="group flex items-start gap-4 px-5 py-4 hover:bg-surface-2">
                <span className="mt-0.5 grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
                  <Quote className="size-4 text-ink-2" />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="truncate text-[14.5px] font-medium text-ink group-hover:underline">{titleOf(c)}</span>
                    <Badge tone="neutral">{meta}</Badge>
                    <ReviewBadge r={c} row />
                    <LatestVerdict r={c} brief />
                  </span>
                  {preview && (
                    <span className="mt-1 line-clamp-2 block text-[13px] text-ink-3">
                      <Words text={preview} />
                    </span>
                  )}
                  <FromPipeline r={c} className="mt-1 max-w-full sm:hidden" />
                </span>
                <FromPipeline r={c} className="shrink-0 pt-1 max-sm:hidden" />
              </RecLink>
            );
          })}
        </Card>
      ) : (
        <Nothing of={claims} one="claim" />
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
            <span key={m} className={cx("rounded-md px-1.5 py-0.5 font-mono text-[11.5px] [overflow-wrap:anywhere]", mustHave(row).includes(m) ? "bg-warn-soft text-warn" : "bg-surface-2 text-ink-2")}>
              {m}
            </span>
          ))}
        </span>
      ) : (
        <span className="inline-flex items-center gap-1.5 text-[12.5px] text-good">
          <CheckCircle2 className="size-3.5" /> {hasPolicy ? "Meets the policy" : "Nothing to add"}
        </span>
      )}
    </li>
  );
}

const REVIEWED: Record<string, string> = { Claim: "Claims", Table: "Tables", Model: "Models" };

/**
 * Which claims, tables and models are reviewed as the catalog shows them: a count of each kind, by its method and by
 * its text, and those that lack either, each with how its reviews stand, in the writer's word (a record's `review`, the rule `chartbook audit` marks
 * by). Nothing where the catalog shows no reviews. A pipeline that shows none, or that records no review of
 * anything, is not counted and is said under the list: the catalog does not know of the first's reviews, and the
 * second never set out to be reviewed.
 */
function ReviewsOfTheCatalog() {
  const { counts, without } = reviewCoverage(records, Object.keys(REVIEWED));
  const { shown, pager } = usePaged(without, 25);
  if (site.reviews_shown === false || !counts.some((c) => c.total)) return null;
  const leftOut = pipelines.filter((p) => p.show_reviews === false).length;
  const recordNone = pipelines.filter((p) => p.show_reviews !== false && p.records_reviews === false);
  return (
    <section className="mt-12" data-reviews-of-the-catalog="">
      <SectionTitle>Reviews</SectionTitle>
      <p className="mb-4 max-w-3xl text-[13.5px] text-ink-2">
        For how many claims, tables and models someone approved the method, how it is made, and for how many claims the text, what is written: by reviews that are of the version shown here. Listed are the others, each with how its reviews stand.
      </p>
      <Card className="mb-4 grid grid-cols-2 gap-6 p-6 md:grid-cols-3">
        {counts
          .filter((c) => c.total)
          .map((c) => (
            <Stat key={`${c.kind} ${c.scope}`} label={`${own(REVIEWED, c.kind)}: ${c.scope} reviewed`} value={`${c.reviewed} of ${c.total}`} />
          ))}
      </Card>
      {without.length ? (
        <>
          <Card className="overflow-hidden">
            <ul className="divide-y divide-line">
              {shown.map((r) => (
                <li key={r.id} className="flex flex-col gap-2 px-4 py-3 md:flex-row md:items-center md:gap-4">
                  <div className="flex min-w-0 flex-1 items-center gap-3">
                    <span className="w-[86px] shrink-0">
                      <Badge>{r.kind}</Badge>
                    </span>
                    <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">
                      <RecLink r={r} className="hover:underline">
                        {titleOf(r)}
                      </RecLink>
                    </span>
                  </div>
                  <FromPipeline r={r} className="shrink-0" />
                  <ReviewBadge r={r} row />
                </li>
              ))}
            </ul>
          </Card>
          {pager}
        </>
      ) : (
        <Empty>Every method and every text counted here is reviewed.</Empty>
      )}
      {(leftOut > 0 || recordNone.length > 0) && (
        <p className="mt-3 text-[12.5px] text-ink-3" data-reviews-not-counted="">
          Not counted:{" "}
          {dotted([
            recordNone.length > 0 && `${recordNone.map((p) => p.name).join(", ")}, which ${recordNone.length === 1 ? "records" : "record"} no review of anything`,
            leftOut > 0 && `${counted(leftOut, "pipeline")} whose reviews this catalog does not show`,
          ])}
          .
        </p>
      )}
    </section>
  );
}

/** The catalog's diagnostics: each pipeline's and asset's fields the catalog's policy requires and it does not declare. */
export function DiagnosticsPage() {
  const d = site.diagnostics;
  const [view, change] = useListView();
  const all = view.show === "all";
  if (!d) return <Empty>Diagnostics are made for a catalog: this site is a pipeline's.</Empty>;
  const rows = d.rows;
  const complete = rows.filter((r) => !r.missing.length).length;
  // With no policy in catalog.toml nothing is required but the data a chart is drawn from, and these are the fields ChartBook suggests: a pipeline
  // that leaves one out fails nothing, and no word or colour here says that it does
  const policy = hasPolicy;
  const noData = policy ? 0 : rows.filter((r) => mustHave(r).length).length;
  const lacking = policy ? "Missing a required field" : "Could say more";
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
            : `What each pipeline and asset could still say of itself in its chartbook.toml. This catalog has no policy, so ${noData ? "one of these fields alone is required: the depends_on of a chart, which names the data it is drawn from (an empty list says that there is none)" : "none of these fields is required"}.`
        }
      />
      <Card className="mb-10 grid grid-cols-2 gap-6 p-6 md:grid-cols-3">
        {policy ? (
          <Stat label="Meet the policy" value={`${complete} of ${rows.length}`} sub={rows.length ? `${Math.round((100 * complete) / rows.length)}%` : undefined} />
        ) : (
          <Stat label="Pipelines and assets" value={rows.length} sub={noData ? `${counted(noData, "chart")} ${noData === 1 ? "does" : "do"} not name the data` : "nothing is required of them"} subWraps />
        )}
        <Stat label={lacking} value={rows.length - complete} sub={policy ? undefined : "optional fields they leave out"} subWraps />
        <Stat label="Pipelines" value={new Set(rows.map((r) => r.pipeline)).size} />
      </Card>
      <div className="mb-5 flex flex-wrap gap-2">
        <Chip on={!all} onClick={() => change({ show: undefined })}>
          {lacking}
        </Chip>
        <Chip on={all} onClick={() => change({ show: "all" })}>
          Everything
        </Chip>
      </div>
      {!shown.length && <Empty>Every pipeline and asset declares every {policy ? "field the policy requires" : "suggested field"}.</Empty>}
      <div className="space-y-8">
        {[...byPipeline].map(([id, list]) => (
          <section key={id}>
            <div className="mb-2 flex items-baseline gap-2 text-[13.5px] font-semibold text-ink">
              <span className="size-2.5 shrink-0 rounded-full" style={{ background: pipelineColor(id) }} />
              {/* a long ID goes under the name on a phone, and breaks there rather than widening the page */}
              <span className="flex min-w-0 flex-wrap items-baseline gap-x-2 [overflow-wrap:anywhere]">
                <span className="min-w-0">{byId.get(id)?.name ?? id}</span>
                <span className="min-w-0 font-mono text-[12px] font-normal text-ink-3">{id}</span>
              </span>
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
      <ReviewsOfTheCatalog />
    </>
  );
}
