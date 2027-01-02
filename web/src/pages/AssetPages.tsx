import { own } from "../own";
import { linesDrawn } from "../chartLines";
import { isGone } from "../gone";
import { firstRows } from "../glimpse";
import { heldToPins, movedInputs, trainedWith, trainingWords } from "../training";
import { counted, dotted, kindsWords, paramText, publicationOf, shortDtype, yearOf, withoutTitle } from "../text";
import { Link, useNavigate, useRouter, useSearch } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, BookOpen, CheckCircle2, Database, Download, ExternalLink, FileText, Quote, ShieldCheck } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ago, assetsOf, byId, earlierCommit, earlierRemade, fmtBytes, fmtDataDate, fmtDate, fmtDateTime, fmtInt, linkOf, notebooks, notes, pipeKey, pipelineColor, pipelineOf, readEarlier, recordAt, rowsRead, shortHash, site, usedBy, useNativePlot, type Kind, type ModelVersion, type Rec } from "../data";
import { buildNoteCollections, isNotebookNote } from "../noteCollections";
import { ChartFrame } from "../components/ChartFrame";
import { Markdown } from "../components/Myst";
import { ExhibitFile, tableDisplay } from "../components/Embeds";
import { RowsTable } from "../components/RowsTable";
import { Upstream } from "../components/Upstream";
import { Words } from "../components/Words";
import { fmtScore, keyColumns, shortNumber, shownColumns, valueRows } from "../claimValues";
import { codeOf, decodeReferences } from "../search";
import { hasSourceTab, titleOf, withheldWords } from "../exhibit";
import { ChartCard, Coverage, Lineage, Snapshots } from "../components/parts";
import { Plot } from "../components/Plot";
import { LatestVerdict, ReviewBadge, ReviewTimeline, StandingLine } from "../components/Reviews";
import { Spark } from "../components/Thumb";
import { Badge, Card, CodeBlock, Crumbs, cx, Empty, KV, PageHeader, PipelineChip, RecLink, SectionTitle, Stat, Tabs, TagLink } from "../components/ui";

const KIND_LIST: Record<string, [string, string]> = {
  Chart: ["Charts", "/charts"],
  Dataframe: ["Data", "/data"],
  Model: ["Models", "/models"],
  Notebook: ["Notebooks", "/notebooks"],
  Note: ["Notes", "/notes"],
  File: ["Files", "/files"],
  Claim: ["Claims", "/claims"],
  Table: ["Tables", "/tables"],
};

/**
 * A page's side column. Beside the text only where both have room (xl): the menu takes 260 px of a window
 * 1024 px wide, and the column was wider than what it stood beside. Under the text it is two columns of cards, and on
 * paper one: two that go on over a page take a third beside them, and the browser prints everything smaller for it.
 */
const SIDE = "space-y-10 md:max-xl:columns-2 md:max-xl:gap-10 print:!columns-auto [&>*]:break-inside-avoid";

/** What the line under a page's title says of the record: whether it was reviewed, a latest review that is no approval, and its tags. */
export function HeadTags({ r, toReviews }: { r: Rec; toReviews?: () => void }) {
  return (
    <>
      <ReviewBadge r={r} toReviews={toReviews} />
      <LatestVerdict r={r} />
      {(r.tags ?? []).map((t) => (
        <TagLink key={t} tag={t} />
      ))}
    </>
  );
}

export function useRecord(pipe: string, name: string, kind: Kind) {
  return recordAt(pipe, name, kind);
}

export function AssetCrumbs({ r }: { r: Rec }) {
  const p = pipelineOf(r);
  const [label, to] = KIND_LIST[r.kind];
  return (
    <Crumbs
      items={[
        { label, to },
        ...(p ? [{ label: p.name, to: "/p/$pipe", params: { pipe: p.key } }] : []),
        { label: r.name },
      ]}
    />
  );
}

/** The side column's first section: the pipeline that made this, as a card to its page, and its newest snapshot's own site. */
function PipelineSide({ r }: { r: Rec }) {
  const p = pipelineOf(r);
  if (!p) return null;
  const fullSite = p.snapshots?.[0]?.href as string | undefined;
  return (
    <div>
      <SectionTitle>Pipeline</SectionTitle>
      <RecLink r={p} className="group flex items-center gap-3 rounded-xl border border-line bg-surface p-3.5 shadow-card hover:border-line-strong">
        <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
          <span className="size-2.5 rounded-full" style={{ background: pipelineColor(p.id) }} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13.5px] font-medium text-ink">{p.name}</span>
          <span className="block truncate font-mono text-[11.5px] text-ink-3">{p.id}</span>
        </span>
        <ArrowRight className="size-4 shrink-0 text-ink-3 transition group-hover:translate-x-0.5" />
      </RecLink>
      {fullSite && (
        <a
          href={fullSite}
          title="The newest snapshot's own site: its notebooks, write-ups and pages"
          className="mt-2 inline-flex items-center gap-1.5 px-1 text-[12.5px] text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink"
        >
          <BookOpen className="size-3.5" /> The pipeline's full site
        </a>
      )}
    </div>
  );
}

export function Eyebrow({ r }: { r: Rec }) {
  return (
    <>
      <PipelineChip r={r} />
      {/* the stroke stays with what follows it: on a phone, where the two are two lines, there is none */}
      <span className="inline-flex min-w-0 items-center gap-3">
        <span aria-hidden className="text-line-strong max-sm:hidden">/</span>
        <span className="min-w-0 font-mono text-[12px] text-ink-3 [overflow-wrap:anywhere]">{r.id.split(":")[1]}</span>
      </span>
      {isGone(r) && <LastIn r={r} />}
    </>
  );
}

/** Of what a pipeline made once and its newest snapshot does not have: which snapshot had it last. */
function LastIn({ r }: { r: Rec }) {
  const last = r.snapshots?.find((s) => s.present !== false);
  return (
    <span className="basis-full text-[13px] text-warn">
      No longer in this pipeline{last ? `: last in the snapshot of ${fmtDate(last.made_at)} (${last.commit.slice(0, 7)})` : ""}.
    </span>
  );
}

export function Freshness({ r }: { r: Rec }) {
  const t = r.location?.modified_at;
  if (!t) return null;
  return (
    <div className="text-[12.5px] text-ink-3 md:text-right">
      <div>Updated</div>
      <div className="mt-0.5 text-[15px] font-medium text-ink" title={fmtDateTime(t)}>
        {ago(t)}
      </div>
    </div>
  );
}

const CodePaths = ({ r }: { r: Rec }) => (
  <>
    {r.code?.map(({ path, href }) => (
      <span key={path} className="block font-mono text-[12.5px] [overflow-wrap:anywhere]">
        {href ? (
          <a href={href} target="_blank" rel="noreferrer" title="At the commit of this snapshot, on GitHub" className="text-accent-ink hover:underline">
            {path} <ExternalLink className="inline size-3 align-baseline" />
          </a>
        ) : (
          path
        )}
      </span>
    ))}
  </>
);

/** What an asset's `code` names: the files that make it. */
export const MadeBy = ({ r }: { r: Rec }) =>
  r.code?.length ? (
    <div data-code>
      <SectionTitle title="The files that make this, as its pipeline names them">Code</SectionTitle>
      <CodePaths r={r} />
    </div>
  ) : null;

/** Where an asset is kept: its file, its size and its checksum. */
function KeptAs({ r }: { r: Rec }) {
  return (
    <KV
      rows={[
        // a file in a folder or in the store has its path under it: only a query or a warehouse table is another kind of thing
        ["Kept as", ["query", "table"].includes(r.location?.kind ?? "") ? r.location?.kind : undefined],
        ["File", r.location?.path && <span className="font-mono text-[12.5px]">{r.location.path.replace(/^\.\//, "")}</span>],
        // a table's is of its file and definition together, which the file named here is not
        ["Size", r.kind === "Table" ? undefined : fmtBytes(r.size_bytes)],
        ["Checksum", r.content_hash && <Checksum of={r.content_hash} />],
      ]}
    />
  );
}

/** The first letters of an asset's content hash: two copies with the same ones are the same. Its whole is the title. */
const Checksum = ({ of }: { of: string }) => <span className="font-mono text-[12.5px]" title={`Changes whenever the content does: ${of}`}>{shortHash(of)}</span>;

/** A side column's section of facts, with its heading only where it has any. */
function Details({ title, rows = [], children }: { title: string; rows?: [string, ReactNode][]; children?: ReactNode }) {
  if (!children && !rows.some(([, v]) => v)) return null;
  return (
    <div>
      <SectionTitle>{title}</SectionTitle>
      {children || <KV rows={rows} />}
    </div>
  );
}

const FilePath = ({ path }: { path: string }) => <span className="font-mono text-[12.5px]">{path.replace(/^\.\//, "")}</span>;

/** What a dataset or file set may be used for, and who gives it: as its entry in chartbook.toml says. */
function Terms({ r }: { r: Rec }) {
  const list = (v: unknown) => (Array.isArray(v) ? [...new Set(v)].join(", ") : undefined);
  return (
    <Details
      title="Terms of use"
      rows={[
        ["License", r.license],
        ["Expires", r.license_expiration],
        ["Restrictions", r.restrictions],
        ["Access", list(r.access_types)],
        ["Contact needed", list(r.contact_required)],
        ["Pre-approved", list(r.pre_approved)],
        ["Contact", r.provider_contact],
      ]}
    />
  );
}

/** Whether a catalog has no site of the newest snapshot a chart is in: the file is in the store, and was laid out nowhere. */
function siteNotBuilt(r: Rec): boolean {
  if (site.mode !== "catalog") return false;
  const newest = pipelineOf(r)?.snapshots?.[0];
  return newest != null && newest.rendered !== true;
}

// ---- chart --------------------------------------------------------------------

const Code = ({ children }: { children: ReactNode }) => <code className="font-mono text-[12px] text-ink-2">{children}</code>;

/** The lines of a chart, and under each the column or the formula it is drawn from. */
const LinesDrawn = ({ r }: { r: Rec }) => (
  <ul className="space-y-1.5" data-lines>
    {linesDrawn(r).map((line, i) => (
      <li key={i}>
        {line.name}
        {line.of && (
          <span className="block text-[12px] text-ink-3">
            <Code>{line.of}</Code>
            {line.unit && `, in ${line.unit}`}
          </span>
        )}
      </li>
    ))}
  </ul>
);

export function ChartPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Chart");
  if (!r) return <Empty>No chart is called “{name}”.</Empty>;
  const named = (r.inputs ?? []).map((i) => ({ id: i, rec: byId.get(i) }));
  const inputs = named.flatMap((i) => (i.rec ? [i.rec] : []));
  const siblings = assetsOf(pipelineOf(r)!).filter((x) => x.kind === "Chart" && x.id !== r.id).slice(0, 3);
  // a link to a point (cb:chart/yields#dgs10/2026-12-31) opens the chart with the point marked
  const part = paramText((useSearch({ strict: false }) as { part?: unknown })?.part);
  const navigate = useNavigate();
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        <HeadTags r={r} />
      </PageHeader>

      <Card className="mb-3 p-4 sm:p-6">
        {r.file && (r.file_kind === "image" || r.file_kind === "pdf") ? (
          <ExhibitFile r={r} height={560} />
        ) : r.file && !useNativePlot(r) ? (
          // the chart's own file, as the pipeline made it: its scripts apart from this page
          <ChartFrame src={r.file} title={r.name} height={560} />
        ) : r.figure ? (
          <Plot
            chartKey={r.key}
            height={480}
            words={{ title: r.name, note: r.caption, sources: r.sources_line }}
            point={part}
            onPoint={(to) => navigate({ to: ".", search: ((was: Record<string, unknown>) => ({ ...was, part: to })) as never, replace: true, resetScroll: false })}
            address={site.mode === "catalog" ? `cb:${r.id}` : `cb:chart/${name}`}
          />
        ) : r.preview_file ? (
          <ExhibitFile r={r} height={560} preview />
        ) : (
          <Empty>{isGone(r) ? "The newest snapshot does not have this chart, so there is no picture of it here." : r.too_large ? "This chart is too large to show here." : r.withheld ? withheldWords(r) : r.not_shown ? `This site does not show a chart kept as ${r.not_shown}. It shows .html, .png, .jpg, .gif, .webp, .svg and .pdf: write one of those, or name a picture as its preview_path.` : siteNotBuilt(r) ? "The site of this pipeline's newest snapshot could not be built, and its charts are shown from there. The catalog's build says why." : "This chart's file was not found when the site was built."}</Empty>
        )}
      </Card>
      <p className="mb-12 px-1 text-[12.5px] text-ink-3">
        {r.withheld && r.preview_file && <>{withheldWords(r)} </>}
        {r.caption && <>Note: {r.caption} </>}
        {r.caption && r.sources_line && <br />}
        {r.sources_line && <>{r.sources_line} </>}
        {(r.caption || r.sources_line) && <br />}
        {r.units && <>Units: {r.units}. </>}
        {(!r.file || useNativePlot(r)) && r.figure ? "Drawn from the figure the pipeline made, in this site's type and colours." : ""}
        {r.file && !r.from_store && (
          // a chart from the store is never opened as a page of this site: it is shown only in the sandboxed frame
          <>
            {" "}
            <a href={r.file} target="_blank" rel="noreferrer" className="underline decoration-line-strong underline-offset-2 hover:text-ink">
              The chart as made
            </a>
            .
          </>
        )}
      </p>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.docs_text ? (
            <section>
              <SectionTitle>About this chart</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </section>
          ) : (
            <Empty>No write-up for this chart yet.</Empty>
          )}
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className={SIDE}>
          <PipelineSide r={r} />
          <Details
            title="Specification"
            rows={[
              ["Frequency", r.frequency],
              ["Units", r.units],
              ["Seasonal adjustment", r.seasonal_adjustment],
              ["Starts", r.start_date],
              ["Observation period", r.observation_period],
              ["Release lag", r.release_lag],
              ["Release timing", r.release_timing],
              // as its entry names them, else as the figure does; of a chart written as text, each with what it is drawn from
              ["Series", r.lines?.length ? <LinesDrawn r={r} /> : (Array.isArray(r.series) && r.series.length ? r.series : (r.traces ?? [])).join(", ")],
              ["Values", r.pivot && <><Code>{r.pivot.values}</Code>, one series for each <Code>{r.pivot.on}</Code></>],
              ["Vertical scale", r.y_scale === "log" && "Log"],
              ["Series code", r.mnemonic],
              ["Excel file", r.excel_path && <FilePath path={r.excel_path} />],
            ]}
          />
          <Details title="Published in">
            {(r.publications ?? []).length > 0 && (
              <ul className="space-y-1.5 text-[13.5px] text-ink [overflow-wrap:anywhere]">
                {(r.publications as string[]).map((written, i) => {
                  const { words, href } = publicationOf(written);
                  return (
                    <li key={i}>
                      {href ? (
                        <a href={href} target="_blank" rel="noreferrer" className="text-accent-ink hover:underline">
                          {words} <ExternalLink className="inline size-3 align-baseline" />
                        </a>
                      ) : (
                        words
                      )}
                    </li>
                  );
                })}
              </ul>
            )}
          </Details>
          <Details
            title="Clearance"
            rows={[
              ["Independent check (IV&V)", r.date_cleared_by_iv_and_v],
              ["Cleared by legal", r.last_legal_clearance_date],
              ["Last cleared by", r.last_cleared_by],
            ]}
          />
          {named.length > 0 && (
            <div>
              <SectionTitle>Made from</SectionTitle>
              <div className="space-y-2">
                {named
                  .filter((i) => !i.rec)
                  .map((i) => (
                    // another pipeline's, on a site of this one alone
                    <div key={i.id} className="rounded-xl border border-line bg-surface p-3.5 shadow-card">
                      <Upstream id={i.id} />
                    </div>
                  ))}
                {inputs.map((d) => (
                  <div key={d.id}>
                    <RecLink r={d} className="group flex items-center gap-3 rounded-xl border border-line bg-surface p-3.5 shadow-card hover:border-line-strong">
                      <span className="grid size-9 place-items-center rounded-lg bg-surface-2">
                        <Database className="size-4 text-ink-2" strokeWidth={1.8} />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[13.5px] font-medium text-ink">{d.name}</span>
                        <span className="tnum block text-[12px] text-ink-3">
                          {rowsRead(r, d) ?? (d.location?.kind === "query" ? "query" : d.kind === "Dataframe" ? "Data" : d.kind)}
                          {d.pipeline !== r.pipeline && pipelineOf(d) && ` · from ${pipelineOf(d)!.name}`}
                        </span>
                        {!readEarlier(r, d) && <DoubtOf r={d} />}
                      </span>
                      <ArrowRight className="size-4 text-ink-3 transition group-hover:translate-x-0.5" />
                    </RecLink>
                    {d.code?.length && !readEarlier(r, d) ? (
                      <div className="mt-1.5 flex gap-2 px-3.5 text-[12px] text-ink-3">
                        Code <div className="min-w-0"><CodePaths r={d} /></div>
                      </div>
                    ) : null}
                  </div>
                ))}
              </div>
            </div>
          )}
          <MadeBy r={r} />
          <UsedBy r={r} />
          <div>
            <SectionTitle>File</SectionTitle>
            <KeptAs r={r} />
          </div>
          <CitedBy r={r} />
          <div>
            <SectionTitle>Snapshots</SectionTitle>
            <Snapshots snaps={r.snapshots} />
          </div>
        </aside>
      </div>

      {siblings.length > 0 && (
        <section className="mt-16">
          <SectionTitle>More from {pipelineOf(r)?.name}</SectionTitle>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {siblings.map((c) => (
              <ChartCard key={c.id} r={c} showPipeline={false} />
            ))}
          </div>
        </section>
      )}
    </>
  );
}

// ---- dataframe ------------------------------------------------------------------

function cell(v: unknown, dtype: string) {
  if (v == null) return <span className="text-ink-3">null</span>;
  if (dtype.startsWith("datetime") || dtype === "date") return String(v).replace(/[T ]00:00:00(?:\.0+)?(?=$|[+-])/, "").replace("T", " ");
  if (typeof v === "number") {
    if (Number.isInteger(v)) return String(v); // as it is: a year, a date as 20240131 or a firm's number is no amount
    // a number too small for four decimals is shown by its digits, not as 0
    if (Math.abs(v) < 1e-4) return v.toPrecision(4);
    return shortNumber(v, false);
  }
  return String(v);
}

function DtypeBadge({ t }: { t: string }) {
  const tone = t.startsWith("f") || t.startsWith("i") || t.startsWith("u") ? "text-[var(--s1)]" : t.startsWith("date") ? "text-[var(--s5)]" : "text-ink-2";
  return <span className={cx("rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[11px]", tone)}>{t}</span>;
}

/** On a page of an earlier snapshot: what to write in a project so that the code below reads this one, and not the newest. */
function ReadEarlier({ r }: { r: Rec }) {
  if (!earlierCommit) return null;
  if (earlierRemade)
    return (
      <p data-read-earlier="remade" className="text-[14.5px] leading-relaxed text-ink-2">
        This page is of an earlier snapshot, and the code below reads a later one. A later snapshot was made at the same commit, {earlierCommit}, so only
        a project whose chartbook.lock already pins this one reads it.
      </p>
    );
  return (
    <div data-read-earlier="" className="space-y-3">
      <p className="text-[14.5px] leading-relaxed text-ink-2">
        This page is of an earlier snapshot, and the code below reads the newest unless your project pins another. To read this one, put its commit in
        your project's chartbook.toml, then run <code>chartbook lock inputs --update</code>.
      </p>
      <CodeBlock title="chartbook.toml" code={`[dependencies]\n"${r.id.split(":")[0]}" = { commit = "${earlierCommit}" }`} />
    </div>
  );
}

/** What is typed once in the project that is to read this: without it, the Python below stops. An earlier snapshot's page has its own way (ReadEarlier). */
function AddFirst({ r }: { r: Rec }) {
  if (earlierCommit && !earlierRemade) return null;
  return <CodeBlock title="First, once, in your project's folder" lang="sh" code={`chartbook add ${r.id.split(":")[0]}`} />;
}

/** How a script in another pipeline reads this: one line, and on an earlier snapshot's page what makes it read that one. */
function UseInPython({ r, code }: { r: Rec; code: string }) {
  if (isGone(r)) return null; // the newest snapshot does not have it, so the line would fail
  return (
    <section data-use-in-python="">
      <SectionTitle>Use in Python</SectionTitle>
      <div className="space-y-3">
        <AddFirst r={r} />
        <ReadEarlier r={r} />
        <CodeBlock title="Python" lang="python" code={code} />
      </div>
    </section>
  );
}

/** Rows of a dataset as a table: each column's name and type, and its values. */
function RowsOf({ columns, rows }: { columns: { name: string; dtype: string }[]; rows: unknown[][] }) {
  return (
    <div className="overflow-x-auto scrollbar-thin">
      <table className="tnum w-full text-[12.5px]">
        <thead>
          <tr className="border-b border-line">
            {columns.map((c) => (
              <th key={c.name} scope="col" className="whitespace-nowrap px-4 py-2.5 text-right align-bottom font-medium first:text-left">
                <div className="font-mono text-ink">{c.name}</div>
                <div className="mt-1 text-[11px] font-normal">
                  <DtypeBadge t={shortDtype(c.dtype)} />
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {rows.map((row, i) => (
            <tr key={i} className="hover:bg-surface-2/60">
              {row.map((v, j) => (
                <td key={j} className="max-w-96 truncate whitespace-nowrap px-4 py-2 text-right text-ink-2 first:text-left" title={typeof v === "string" && v.length > 40 ? v : undefined}>
                  {cell(v, columns[j].dtype)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Where the newest rows are, on a page made from a snapshot, which has only the first ones. */
function NewestRows({ r }: { r: Rec }) {
  const own = pipelineOf(r)?.site_url as string | undefined;
  if (site.mode !== "catalog") return null;
  return (
    <p className="mt-3 px-1 text-[12.5px] leading-relaxed text-ink-3">
      A catalog reads no data file. The newest rows, and where each column has values, are on{" "}
      {own && /^https?:\/\//i.test(own) ? (
        <a href={own} target="_blank" rel="noreferrer" className="text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
          the pipeline's own site
        </a>
      ) : (
        <>
          the pipeline's own site, which <code className="font-mono text-ink-2">chartbook docs build</code> makes in its folder
        </>
      )}
      .
    </p>
  );
}

/** The Preview tab: the newest rows, which a pipeline's own site reads, else the first ones as the snapshot recorded them. */
function Preview({ r, columns }: { r: Rec; columns: { name: string }[] }) {
  const first = useMemo(() => (r.preview ? undefined : firstRows(r.glimpse, r.columns ?? [], r.row_count)), [r]);
  if (r.preview)
    return (
      <Card className="overflow-hidden">
        <div className="border-b border-line px-5 py-3 text-[12.5px] text-ink-3">
          The {r.date_col ? "newest" : "last"} {r.preview.rows.length} rows{r.preview.truncated && `, first ${r.preview.columns.length} of ${columns.length} columns`}.
        </div>
        <RowsOf columns={r.preview.columns} rows={r.preview.rows} />
      </Card>
    );
  if (!r.glimpse) return <Empty>No preview of this data.</Empty>;
  const all = first && first.rows.length >= first.rowCount;
  return (
    <>
      <Card className="overflow-hidden">
        <div className="border-b border-line px-5 py-3 text-[12.5px] text-ink-3">
          {!first
            ? "The first rows, as the build read them."
            : `${all ? `All ${counted(first.rowCount, "row")}` : `The first ${first.rows.length} of ${counted(first.rowCount, "row")}`}${first.columns.length < first.columnCount ? `, first ${first.columns.length} of ${first.columnCount} columns` : ""}, as the build read them.`}
        </div>
        {first ? (
          <RowsOf columns={first.columns} rows={first.rows} />
        ) : (
          <pre className="overflow-x-auto px-5 py-4 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">{r.glimpse}</pre>
        )}
      </Card>
      {!all && <NewestRows r={r} />}
    </>
  );
}

/** How often a link to the very address the page has already was followed: nothing else of the page changes then. */
function useFollowedAgain(): number {
  const router = useRouter();
  const [times, setTimes] = useState(0);
  useEffect(() => router.subscribe("onBeforeNavigate", (to) => void (to.hrefChanged || setTimes((n) => n + 1))), [router]);
  return times;
}

/**
 * Brings the row a `?part=` link names into view, once for each time the link is followed (the shell leaves such a
 * page's scroll alone). `drawn` is false while the row is on a tab that is not open.
 */
function useScrollToPart(part: string | undefined, id: string | undefined, drawn = true) {
  const router = useRouter();
  const visit = `${id}#${part}, ${useFollowedAgain()}`;
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (!part || !drawn || shown.current === visit) return;
    const show = () => {
      const row = document.querySelector("[data-part-hit]");
      if (!row) return;
      shown.current = visit;
      row.scrollIntoView({ block: "center" });
    };
    const frame = requestAnimationFrame(show);
    // the router takes a page it has drawn back to the top, now and then after the frame above: shown again after it
    const off = router.subscribe("onRendered", show);
    return () => {
      cancelAnimationFrame(frame);
      off();
    };
  }, [router, visit, part, drawn]);
}

const DATA_TABS = ["overview", "columns", "preview", "use", "versions"] as const;
type DataTab = (typeof DATA_TABS)[number];

export function DataPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Dataframe");
  // a link to a column (cb:df#rate) opens the columns, with its row marked
  const search = useSearch({ strict: false }) as { part?: unknown; tab?: unknown };
  const asked = DATA_TABS.find((t) => t === search?.tab && !(t === "use" && r && isGone(r)));
  const activePart = paramText(search?.part);
  const again = useFollowedAgain();
  const [tab, show] = useState<DataTab>(asked ?? "overview");
  useEffect(() => {
    show(asked ?? "overview");
  }, [asked, activePart, r?.id, again]);
  // The tab is kept in the address, so that Back, a reload or a copied link opens it
  const navigate = useNavigate();
  const setTab = (t: DataTab) => {
    show(t);
    navigate({ to: ".", search: (s: any) => ({ ...s, part: undefined, tab: t }), replace: true, resetScroll: false } as any);
  };
  useScrollToPart(activePart, r?.id, tab === "columns");
  if (!r) return <Empty>No dataset is called “{name}”.</Empty>;
  const feeds = usedBy.get(r.id) ?? [];
  const cols: { name: string; dtype: string }[] = r.columns ?? r.preview?.columns ?? [];
  const covBy = new Map<string, any>((r.coverage?.columns ?? []).map((c: any) => [c.name, c]));
  const docs: Record<string, string> | undefined = r.series_docs;
  const hasShape = cols.some((c) => own(r.sparks, c.name));
  // With a column's shape and how far it is filled, its description has no room at the right: it was pushed out of
  // sight, six words to a line. It is under the column's name then, as wide as the name's cell
  const statsShown = hasShape || covBy.size > 0;
  const loc = r.location ?? { kind: "" };

  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        <HeadTags r={r} toReviews={() => tab !== "overview" && setTab("overview")} />
      </PageHeader>

      <Card className="mb-10 grid grid-cols-2 gap-6 p-6 md:grid-cols-4">
        <Stat label="Rows" value={fmtInt(r.row_count) || "—"} />
        <Stat label="Columns" value={r.column_count ?? (cols.length || "—")} sub={r.date_col && `indexed by ${r.date_col}`} />
        <Stat label="Size" value={fmtBytes(r.size_bytes) || "—"} sub={loc.kind === "query" ? `${loc.backend} query` : (loc.data_format ?? (loc.path ?? "").match(/\.([a-z0-9]+)(?:\.gz)?$/i)?.[1]?.toLowerCase())} />
        <Stat
          label="Covers"
          value={r.date_range ? [...new Set([yearOf(r.date_range.first), yearOf(r.date_range.last)])].join("–") : "—"}
          sub={r.date_range && `through ${fmtDataDate(r.date_range.last)}`}
        />
      </Card>

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "overview", label: "Overview" },
          { id: "columns", label: "Columns", count: cols.length || undefined },
          { id: "preview", label: "Preview" },
          ...(isGone(r) ? [] : [{ id: "use" as const, label: "Use it" }]),
          { id: "versions", label: "Versions", count: r.snapshots?.length },
        ]}
      />

      {tab === "overview" && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_320px]">
          <div className="min-w-0 space-y-12">
            {r.coverage && (
              <section>
                <SectionTitle aside="hover a row">Where each column has values</SectionTitle>
                <Card className="p-5">
                  <Coverage cov={r.coverage} />
                </Card>
              </section>
            )}
            {r.docs_text && (
              <section>
                <SectionTitle>About this data</SectionTitle>
                <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
              </section>
            )}
            {feeds.length > 0 && (
              <section>
                <SectionTitle aside={`${feeds.length}`}>Used by</SectionTitle>
                <div className="grid gap-4 sm:grid-cols-2">
                  {feeds.filter((f) => f.kind === "Chart").map((c) => (
                    <ChartCard key={c.id} r={c} />
                  ))}
                  {feeds.filter((f) => f.kind !== "Chart").map((m) => (
                    <RecLink key={m.id} r={m} className="flex flex-col justify-between rounded-xl border border-line bg-surface p-4 shadow-card hover:border-line-strong">
                      <div>
                        <Badge tone="accent">{m.kind}</Badge>
                        <div className="mt-3 text-[15px] font-semibold text-ink">{m.name}</div>
                        <div className="mt-1 text-[13px] text-ink-3">{m.description}</div>
                      </div>
                      <div className="mt-4 text-[12px] text-ink-3">{pipelineOf(m)?.name}</div>
                    </RecLink>
                  ))}
                </div>
              </section>
            )}
            {!r.docs_text && (
              <Empty>
                No write-up for this data yet. The{" "}
                <button type="button" onClick={() => setTab("columns")} className="font-medium text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
                  Columns
                </button>{" "}
                and{" "}
                <button type="button" onClick={() => setTab("preview")} className="font-medium text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
                  Preview
                </button>{" "}
                tabs show what it holds.
              </Empty>
            )}
            <ReviewTimeline reviews={r.reviews} />
          </div>
          <aside className={SIDE}>
            <PipelineSide r={r} />
            <Details
              title="Provenance"
              rows={[
                ["Sources", (r.sources ?? []).join(", ")],
                ["Providers", (r.providers ?? []).join(", ")],
                ["Pulled by", r.pull_method],
                [
                  "Links",
                  (r.provider_links ?? []).length > 0 && (
                    <span className="flex flex-col gap-1">
                      {r.provider_links.map((l: string) => (
                        <a key={l} href={l} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 truncate text-accent-ink hover:underline">
                          {new URL(l).hostname}{codeOf(l) && codeOf(l).length < 30 && <span className="truncate text-ink-3"> {codeOf(l)}</span>} <ExternalLink className="size-3" />
                        </a>
                      ))}
                    </span>
                  ),
                ],
                ["Excel file", r.excel_path && <FilePath path={r.excel_path} />],
              ]}
            />
            <MadeBy r={r} />
            <Terms r={r} />
            <div>
              <SectionTitle>{loc.kind === "query" ? "Query" : "File"}</SectionTitle>
              {r.download?.href && (
                <a
                  href={r.download.href}
                  download
                  className="mb-3 flex items-center gap-2.5 rounded-lg border border-line bg-surface px-3.5 py-2.5 text-[13.5px] font-medium text-ink shadow-card transition hover:border-line-strong"
                >
                  <Download className="size-4 text-ink-2" />
                  <span className="flex-1">Download {r.download.format}</span>
                  <span className="tnum text-[12px] font-normal text-ink-3">{fmtBytes(r.download.size_bytes)}</span>
                </a>
              )}
              {loc.kind === "query" && loc.sql && <CodeBlock code={loc.sql.replace(/ (from|order by|where|group by) /gi, "\n$1 ").replace(/, /g, ",\n       ")} lang="sql" className="mb-3" />}
              <KeptAs r={r} />
            </div>
            <CitedBy r={r} />
          </aside>
        </div>
      )}

      {tab === "columns" && (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto scrollbar-thin">
            <table className="w-full text-[13.5px]">
              <thead>
                <tr className="border-b border-line text-left text-[12px] font-medium text-ink-3">
                  <th className="px-5 py-3 font-medium">Column</th>
                  <th className="px-3 py-3 font-medium">Type</th>
                  <th className="px-3 py-3 font-medium">Unit</th>
                  {hasShape && <th className="px-3 py-3 font-medium">Shape</th>}
                  {covBy.size > 0 && <th className="px-3 py-3 font-medium">Filled</th>}
                  {covBy.size > 0 && <th className="px-3 py-3 font-medium">Last date with a value</th>}
                  {!statsShown && <th className="min-w-56 px-5 py-3 font-medium">Description</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {cols.map((c) => {
                  const cv = covBy.get(c.name);
                  const meta = own(r.series_meta, c.name);
                  const spark = own(r.sparks, c.name);
                  const described = own(docs, c.name) ?? meta?.description ?? "";
                  return (
                    <tr key={c.name} data-part-hit={c.name === activePart || undefined} className={cx("hover:bg-surface-2/60", c.name === activePart && "bg-accent-soft/40")}>
                      <td className={cx("px-5 py-2.5 text-ink", statsShown ? "w-full min-w-64" : "whitespace-nowrap font-mono text-[12.5px]")}>
                        <span className={cx(statsShown && "whitespace-nowrap font-mono text-[12.5px]")}>
                          {c.name}
                          {c.name === r.date_col && <span className="ml-2"><Badge tone="neutral">date index</Badge></span>}
                        </span>
                        {statsShown && described && <span data-column-description="" className="mt-0.5 block max-w-2xl text-[12.5px] leading-snug text-ink-2">{described}</span>}
                      </td>
                      <td className="px-3 py-2.5">
                        <DtypeBadge t={shortDtype(c.dtype)} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-[12px] text-ink-2">
                        {meta?.unit ?? meta?.units ?? ""}
                        {meta?.bounds && (
                          <span className="ml-1.5"><Badge tone="neutral">{meta.bounds}</Badge></span>
                        )}
                      </td>
                      {hasShape && <td className="px-3 py-2.5">{spark && <Spark values={spark} />}</td>}
                      {covBy.size > 0 && <td className="tnum px-3 py-2.5 text-ink-2">
                        {cv && (
                          <span className="flex items-center gap-2">
                            <span className="h-1.5 w-12 overflow-hidden rounded-full bg-surface-3">
                              <span className="block h-full rounded-full bg-[var(--s1)]" style={{ width: `${cv.fill * 100}%` }} />
                            </span>
                            {Math.round(cv.fill * 100)}%
                          </span>
                        )}
                      </td>}
                      {covBy.size > 0 && <td className="tnum whitespace-nowrap px-3 py-2.5 text-ink-2">{cv?.last ? fmtDataDate(cv.last) : ""}</td>}
                      {!statsShown && <td className="px-5 py-2.5 text-ink-2">{described}</td>}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {tab === "preview" && <Preview r={r} columns={cols} />}

      {tab === "use" && !isGone(r) && (
        <div className="max-w-3xl space-y-6">
          <p className="text-[14.5px] leading-relaxed text-ink-2">
            Read it from another pipeline. ChartBook pins the snapshot you read, so your results stay the same until you choose to update.
          </p>
          <AddFirst r={r} />
          <ReadEarlier r={r} />
          <CodeBlock
            title="Python"
            code={`from chartbook import data\n\n# a polars LazyFrame, as pinned in your chartbook.lock\nframe = data.load("${r.id}")\n\n# or as pandas\ndf = data.load("${r.id}", format="pandas")`}
          />
          <CodeBlock title="Its file, for any tool" code={`from chartbook import data\n\npath = data.path("${r.id}")`} />
        </div>
      )}

      {tab === "versions" && <Snapshots snaps={r.snapshots} />}

      <section className="mt-16">
        <SectionTitle>Lineage</SectionTitle>
        <Card className="p-5">
          <Lineage focus={r} />
        </Card>
      </section>
    </>
  );
}

// ---- model ----------------------------------------------------------------------

/** How many of a model's scores its table of versions has a column for; the page has all of the newest version's */
const SCORES_SHOWN = 8;

/** A model's versions, newest first: what each is called, when and by which commit it was trained, and its scores side by side. */
function ModelVersions({ versions = [] }: { versions?: ModelVersion[] }) {
  if (!versions.length) return null;
  const scores = [...new Set(versions.flatMap((v) => Object.keys(v.metrics ?? {})))];
  const shown = scores.slice(0, SCORES_SHOWN);
  return (
    <section className="mb-12">
      <SectionTitle aside={scores.length > shown.length ? `${shown.length} of ${scores.length} scores` : undefined}>Versions</SectionTitle>
      <Card className="overflow-hidden">
        <div className="overflow-x-auto scrollbar-thin">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className="border-b border-line text-left text-[12px] text-ink-3">
                <th scope="col" className="px-5 py-3 font-medium">Version</th>
                <th scope="col" className="px-3 py-3 font-medium">Labels</th>
                <th scope="col" className="px-3 py-3 font-medium">Made</th>
                <th scope="col" className="px-3 py-3 font-medium">Commit</th>
                {shown.map((k) => (
                  <th key={k} scope="col" className="whitespace-nowrap px-3 py-3 text-right font-medium last:pr-5">{k.replace(/_/g, " ")}</th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {versions.map((v) => (
                <tr key={v.version} className="hover:bg-surface-2/60">
                  <td className="whitespace-nowrap px-5 py-3 font-mono text-[12.5px] text-ink">
                    {v.version}
                    {v.current && versions.length > 1 && <span className="ml-2 font-sans"><Badge>this page</Badge></span>}
                  </td>
                  <td className="px-3 py-3">
                    <span className="flex flex-wrap gap-1.5">
                      {v.labels.map((label) => (
                        <Badge key={label} tone="accent">{label}</Badge>
                      ))}
                    </span>
                  </td>
                  <td className="tnum whitespace-nowrap px-3 py-3 text-ink-2" title={fmtDateTime(v.made_at)}>{fmtDate(v.made_at)}</td>
                  <td className="whitespace-nowrap px-3 py-3 font-mono text-[12.5px] text-ink-2" title={v.commit}>{v.commit.slice(0, 7)}</td>
                  {shown.map((k) => (
                    <td key={k} className="tnum whitespace-nowrap px-3 py-3 text-right text-ink-2 last:pr-5">{own(v.metrics, k) === undefined ? "" : fmtScore(own(v.metrics, k))}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </section>
  );
}

export function ModelPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Model");
  if (!r) return <Empty>No model is called “{name}”.</Empty>;
  const get = (id: string) => byId.get(id);
  const moved = movedInputs(r, get);
  const trained = trainedWith(r, get);
  const metrics = Object.entries(r.metrics ?? {}) as [string, unknown][];
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        {moved && (
          <Badge tone={moved.length ? "warn" : "good"} icon={moved.length ? <AlertTriangle className="size-3" /> : <CheckCircle2 className="size-3" />}>
            {trainingWords(moved, heldToPins(r, get))}
          </Badge>
        )}
        <HeadTags r={r} />
      </PageHeader>

      {metrics.length > 0 && (
        <Card className="mb-12 grid grid-cols-2 gap-6 p-6 md:grid-cols-4">
          {metrics.map(([k, v]) => (
            <Stat key={k} label={k.replace(/_/g, " ")} value={fmtScore(v)} />
          ))}
        </Card>
      )}

      <ModelVersions versions={r.versions} />

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-12">
          {r.docs_text ? (
            <section>
              <SectionTitle>About this model</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </section>
          ) : (
            !r.model_file && <Empty>No write-up for this model yet.</Empty>
          )}
          {r.model_file && (
            <section>
              <SectionTitle>The model</SectionTitle>
              <CodeBlock code={r.model_file} lang="python" title={r.location?.path?.replace(/^\.\//, "")} />
            </section>
          )}
          <ReviewTimeline reviews={r.reviews} />
          <UseInPython r={r} code={`from chartbook import models\n\npath = models.path("${r.id}")`} />
        </div>
        <aside className={SIDE}>
          <PipelineSide r={r} />
          <MadeBy r={r} />
          <div>
            <SectionTitle>Trained on</SectionTitle>
            <div className="space-y-2">
              {(r.inputs ?? []).map((i) => {
                const d = byId.get(i);
                const from = r.trained_from?.[i];
                const then = trained.get(i)?.[1];
                return (
                  <div key={i} className="rounded-xl border border-line bg-surface p-4 shadow-card">
                    {d ? <RecLink r={d} className="text-[14px] font-medium text-ink hover:underline" /> : <Upstream id={i} />}
                    {d && <div className="mt-0.5 text-[12px] text-ink-3">{pipelineOf(d)?.name}</div>}
                    {moved?.includes(i) && <div className="mt-1.5 text-[12px] text-warn">Changed since the model was trained</div>}
                    {d && !moved?.includes(i) && <DoubtOf r={d} />}
                    <div className="mt-3 space-y-1 font-mono text-[11.5px] text-ink-3 empty:hidden">
                      {from && (
                        <div>
                          snapshot {from.commit.slice(0, 7)} · {fmtDate(from.made_at)}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
          <UsedBy r={r} />
          <div>
            <SectionTitle>File</SectionTitle>
            <KeptAs r={r} />
          </div>
          <CitedBy r={r} />
          <div>
            <SectionTitle>Snapshots</SectionTitle>
            <Snapshots snaps={r.snapshots} />
          </div>
        </aside>
      </div>

      <section className="mt-16">
        <SectionTitle>Lineage</SectionTitle>
        <Card className="p-5">
          <Lineage focus={r} />
        </Card>
      </section>
    </>
  );
}


// ---- files ------------------------------------------------------------------------

/**
 * The document itself, where a files asset is one (the paper as a PDF, a Word or PowerPoint file): a PDF opens in a new
 * tab, any other is downloaded under its own name. The link is to the site's copy, beside the page, so it works where
 * the site is read from a disk as where it is served. A catalog's copy is the newest snapshot's, and says so.
 */
function DocumentOffer({ r }: { r: Rec }) {
  const d = r.document;
  if (!d?.href) return null;
  const opens = /\.pdf$/i.test(d.name);
  const newest = r.snapshots?.find((s) => s.present !== false);
  return (
    <a
      href={d.href}
      data-document={opens ? "open" : "download"}
      {...(opens ? { target: "_blank", rel: "noopener" } : { download: d.name })}
      className="group mb-6 flex items-center gap-3.5 rounded-xl border border-line bg-surface px-4 py-3.5 shadow-card transition hover:border-line-strong"
    >
      <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-surface-2">
        <FileText className="size-4 text-ink-2" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate font-mono text-[13px] text-ink">{d.name}</span>
        <span className="block text-[12px] text-ink-3">
          {dotted([fmtBytes(d.size_bytes), r.from_store && newest ? `as in the snapshot of ${fmtDate(newest.made_at)} (${newest.commit.slice(0, 7)})` : undefined])}
        </span>
      </span>
      <span className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-[13px] font-medium text-bg">
        {opens ? <ExternalLink aria-hidden className="size-3.5" /> : <Download aria-hidden className="size-3.5" />}
        {opens ? "Open" : "Download"}
      </span>
    </a>
  );
}

export function FilePage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "File");
  if (!r) return <Empty>No files are called “{name}”.</Empty>;
  const files: { path: string; size_bytes?: number; row_count?: number; partitions?: Record<string, string> }[] = r.files ?? [];
  // the keys of its key=value folders
  const keys = [...new Set(files.flatMap((f) => Object.keys(f.partitions ?? {})))];
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        <HeadTags r={r} />
      </PageHeader>
      <DocumentOffer r={r} />
      <Card className="mb-10 grid grid-cols-2 gap-6 p-6 md:grid-cols-3">
        <Stat label="Files" value={fmtInt(r.file_count ?? files.length)} />
        <Stat label="Size" value={fmtBytes(r.size_bytes) || "—"} />
        <Stat label="Kinds" value={<span title={kindsWords(r.extensions)}>{kindsWords(r.extensions) || "—"}</span>} />
      </Card>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.docs_text && (
            <section>
              <SectionTitle>About these files</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </section>
          )}
          {files.length > 0 && (
            <section>
              <SectionTitle aside={r.file_count > files.length ? `first ${files.length} of ${fmtInt(r.file_count)}` : undefined}>Files</SectionTitle>
              <Card className="overflow-x-auto scrollbar-thin">
                <table className="tnum w-full text-[13px]">
                  {keys.length > 0 && (
                    <thead>
                      <tr className="border-b border-line text-left text-[12px] text-ink-3">
                        <th className="px-5 py-2.5 font-medium">File</th>
                        {keys.map((k) => (
                          <th key={k} className="px-3 py-2.5 font-mono font-medium">{k}</th>
                        ))}
                        <th />
                        <th className="px-5 py-2.5 text-right font-medium">Size</th>
                      </tr>
                    </thead>
                  )}
                  <tbody className="divide-y divide-line">
                    {files.map((f) => (
                      <tr key={f.path} className="hover:bg-surface-2/60">
                        <td className="px-5 py-2.5 font-mono text-[12px] text-ink [overflow-wrap:anywhere]">{f.path}</td>
                        {keys.map((k) => (
                          <td key={k} className="whitespace-nowrap px-3 py-2.5 text-ink-2">{own<string>(f.partitions, k)}</td>
                        ))}
                        <td className="whitespace-nowrap px-3 py-2.5 text-right text-ink-3">{f.row_count != null ? `${fmtInt(f.row_count)} rows` : ""}</td>
                        <td className="whitespace-nowrap px-5 py-2.5 text-right text-ink-3">{fmtBytes(f.size_bytes)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            </section>
          )}
          {r.preview?.text && (
            <section>
              <SectionTitle>Preview</SectionTitle>
              <Card className="overflow-hidden">
                <div className="border-b border-line px-5 py-3 text-[12.5px] text-ink-3">The first lines of <span className="font-mono text-[12px]">{r.preview.path}</span>, as the build read them.</div>
                <pre className="max-h-[28rem] overflow-auto px-5 py-4 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">{r.preview.text}</pre>
              </Card>
            </section>
          )}
          <ReviewTimeline reviews={r.reviews} />
          <UseInPython r={r} code={`from chartbook import assets\n\npaths = assets.files("${r.id}")`} />
        </div>
        <aside className={SIDE}>
          <PipelineSide r={r} />
          <Details
            title="Provenance"
            rows={[
              ["Sources", (r.sources ?? []).join(", ")],
              ["Providers", (r.providers ?? []).join(", ")],
              ["Pulled by", r.pull_method],
            ]}
          />
          <Terms r={r} />
          <div>
            <SectionTitle>Where</SectionTitle>
            <KeptAs r={r} />
          </div>
          <CitedBy r={r} />
          <div>
            <SectionTitle>Snapshots</SectionTitle>
            <Snapshots snaps={r.snapshots} />
          </div>
        </aside>
      </div>
    </>
  );
}

function CitedBy({ r }: { r: Rec }) {
  // a note that is no longer there cites nothing that is
  const cites = (r.cited_by ?? []).filter((id) => {
    const by = byId.get(id);
    return isGone(r) || !by || !isGone(by);
  });
  if (!cites.length) return null;
  return (
    <div>
      <SectionTitle title="The notes, write-ups and tables whose text links to this or checks a number against it">{isGone(r) ? "Cited by, when it was last here" : "Cited by"}</SectionTitle>
      <ul className="space-y-1.5 text-[13px]">
        {cites.map((id) => {
          const target = byId.get(id);
          if (target) {
            const loc = linkOf(target);
            return (
              <li key={id}>
                <Link to={loc.to as any} params={loc.params as any} className="text-accent hover:underline">
                  {target.name || id}
                </Link>
                {/* a chart and a table of one name are told apart */}
                <span className="text-ink-3"> · {target.kind === "Dataframe" ? "Data" : target.kind}</span>
              </li>
            );
          }
          if (id.includes(":site/")) {
            const [pipeId, page] = id.split(":site/");
            return (
              <li key={id}>
                <Link
                  to="/p/$pipe"
                  params={{ pipe: pipeKey(pipeId) }}
                  search={{ tab: `page:${page}` } as any}
                  className="text-accent hover:underline"
                >
                  {page}
                </Link>
              </li>
            );
          }
          return (
            <li key={id}>
              <Upstream id={id} />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function collectionOf(r: Rec) {
  if (!r.collection) return undefined;
  return buildNoteCollections([...notes, ...notebooks]).find(
    (c) => c.collection === r.collection && c.pipeline === (r.pipeline ?? ""),
  );
}

export function NoteCollectionToc({ r }: { r: Rec }) {
  const col = collectionOf(r);
  if (!col || col.items.length <= 1 || col.lead.id !== r.id) return null;
  return (
    <Card className="p-5">
      <div className="text-[11.5px] font-semibold uppercase tracking-wider text-ink-3">Table of Contents</div>
      <ol className="mt-3 space-y-1.5">
        {col.items.map((item, idx) => {
          const active = item.id === r.id;
          return (
            <li key={item.id} className="flex items-baseline justify-between gap-3 text-[13.5px]">
              <RecLink
                r={item}
                className={cx(
                  "flex min-w-0 items-baseline gap-2.5 hover:underline",
                  active ? "font-semibold text-ink" : "text-ink-2 hover:text-ink",
                )}
              >
                <span className="tnum w-4 shrink-0 text-[12px] text-ink-3">{idx + 1}.</span>
                <span className="truncate">{item.name}</span>
              </RecLink>
              {isNotebookNote(item) && <span className="shrink-0 font-mono text-[11px] text-ink-3">.ipynb</span>}
            </li>
          );
        })}
      </ol>
    </Card>
  );
}

export function NoteCollectionPager({ r }: { r: Rec }) {
  const col = collectionOf(r);
  if (!col || col.items.length <= 1) return null;
  const idx = col.items.findIndex((item) => item.id === r.id);
  if (idx < 0) return null;
  const prev = idx > 0 ? col.items[idx - 1] : undefined;
  const next = idx < col.items.length - 1 ? col.items[idx + 1] : undefined;
  if (!prev && !next) return null;
  return (
    <nav aria-label="Collection pagination" className="flex items-center justify-between gap-4 border-t border-line pt-6 text-[13.5px]">
      {prev ? (
        <RecLink r={prev} className="flex min-w-0 max-w-[48%] gap-1 text-ink-2 hover:text-ink hover:underline">
          <span aria-hidden>←</span> <span className="truncate" title={prev.name}>{prev.name}</span>
        </RecLink>
      ) : (
        <span />
      )}
      {next ? (
        <RecLink r={next} className="flex min-w-0 max-w-[48%] gap-1 font-medium text-ink hover:underline">
          <span className="truncate" title={next.name}>{next.name}</span> <span aria-hidden>→</span>
        </RecLink>
      ) : (
        <span />
      )}
    </nav>
  );
}

export function NoteCollectionSide({ r }: { r: Rec }) {
  const col = collectionOf(r);
  if (!col || col.items.length <= 1) return null;
  return (
    <section>
      <SectionTitle aside={`${col.items.length}`}>Note Collection</SectionTitle>
      <div className="space-y-1">
        {col.items.map((item) => {
          const active = item.id === r.id;
          return (
            <RecLink
              key={item.id}
              r={item}
              className={cx(
                "flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-[13px] transition",
                active ? "bg-surface-2 font-medium text-ink" : "text-ink-2 hover:bg-surface-2/60 hover:text-ink",
              )}
            >
              <span className="min-w-0 truncate">{item.name}</span>
              {isNotebookNote(item) && <span className="shrink-0 font-mono text-[10.5px] text-ink-3">.ipynb</span>}
            </RecLink>
          );
        })}
      </div>
    </section>
  );
}

/**
 * The claims and tables a text cites a number of, with how many numbers of each: its links with a part
 * (`claim/band#low`, `table/errors#12/rmse`), as the writer lists them in `links_out`, each number once.
 * One of a dependency's has no page on a pipeline's own site: it is there with how the reviews recorded here stand,
 * and `elsewhere` counts the numbers of those that nobody reviewed here.
 */
type Cited = { id: string; rec?: Rec; review?: Rec["review"]; numbers: number };
function numbersCited(r: Rec): { cited: Cited[]; elsewhere: number } {
  const of = new Map<string, number>();
  for (const link of r.links_out ?? []) {
    const at = link.indexOf("#");
    if (at > 0 && at < link.length - 1) of.set(link.slice(0, at), (of.get(link.slice(0, at)) ?? 0) + 1);
  }
  let elsewhere = 0;
  const cited = [...of].flatMap(([id, numbers]): Cited[] => {
    const rec = byId.get(id);
    if (rec) return rec.kind === "Claim" || rec.kind === "Table" ? [{ id, rec, review: rec.review, numbers }] : [];
    const review = own(r.cited_reviews ?? {}, id);
    if (review) return [{ id, review, numbers }];
    if (/:(claim|table)\//.test(id)) elsewhere += numbers;
    return [];
  });
  return { cited, elsewhere };
}

/** Under a note's text: each claim and table it cites a number of, with how its reviews stand. Where the line under the title leads. */
function NumbersCited({ cited }: { cited: Cited[] }) {
  if (!cited.some((c) => c.review)) return null;
  return (
    <section id="numbers-cited" className="scroll-mt-20">
      <SectionTitle aside={`${cited.length}`} title="The claims and tables whose numbers this text cites, each with how its reviews stand">
        Where its numbers come from
      </SectionTitle>
      <Card className="divide-y divide-line overflow-hidden">
        {cited.map(({ id, rec, review, numbers }) => {
          const kind = rec?.kind ?? (/:table\//.test(id) ? "Table" : "Claim");
          const row = (
            <>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="truncate text-[14px] font-medium text-ink group-hover:underline">{rec ? titleOf(rec) : id.slice(id.lastIndexOf("/") + 1)}</span>
                  <ReviewBadge r={rec ?? ({ kind, review } as Rec)} row />
                </span>
                <span className="block truncate font-mono text-[11.5px] text-ink-3">
                  {kind} · {id}
                </span>
              </span>
              <span className="tnum shrink-0 text-[12.5px] text-ink-3">{counted(numbers, "number")}</span>
            </>
          );
          return rec ? (
            <RecLink key={id} r={rec} className="group flex items-center gap-3 px-4 py-3 hover:bg-surface-2">
              {row}
            </RecLink>
          ) : (
            <div key={id} data-cited-elsewhere={id} className="flex items-center gap-3 px-4 py-3">
              {row}
            </div>
          );
        })}
      </Card>
    </section>
  );
}

export function NotePage({ pipe, name }: { pipe: string; name: string }) {
  const [tab, setTab] = useState<"note" | "markdown">("note");
  const r = recordAt(pipe, name, "Note");
  if (!r) return <Empty>No note is called “{name}”.</Empty>;
  const rawMd = r.docs_text
    ? r.from_store
      ? decodeReferences(r.docs_text)
          .replace(/<strong>([^<\n]+)<\/strong>/g, "**$1**")
          .replace(/<em>([^<\n]+)<\/em>/g, "*$1*")
          .replace(/<del>([^<\n]+)<\/del>/g, "~~$1~~")
          .replace(/<code>([^<\n]+)<\/code>/g, "`$1`")
      : r.docs_text
    : "";
  const { cited, elsewhere } = numbersCited(r);
  const toCited = (state: string) =>
    (document.querySelector(`#numbers-cited [data-review="${state}"]`) ?? document.getElementById("numbers-cited"))?.scrollIntoView({ block: "center" });
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        <HeadTags r={r} />
        <StandingLine
          standings={[...cited.flatMap((c) => Array<Rec["review"]>(c.numbers).fill(c.review)), ...Array<undefined>(elsewhere).fill(undefined)]}
          lead={(n) => (n === 1 ? "The one number it cites from a claim or table is" : `Of the ${n} numbers it cites from claims and tables:`)}
          unsaid={site.mode === "catalog" ? undefined : "of another pipeline, with no review here"}
          to={toCited}
        />
      </PageHeader>
      {r.docs_text && (
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { id: "note", label: "Note" },
            { id: "markdown", label: "Markdown" },
          ]}
        />
      )}
      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.docs_text &&
            (tab === "markdown" ? (
              <CodeBlock code={rawMd} lang="markdown" title="Markdown source" wrap />
            ) : (
              <>
                <NoteCollectionToc r={r} />
                <Markdown text={withoutTitle(r.docs_text, r.name, Boolean(r.from_store))} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
                <NoteCollectionPager r={r} />
              </>
            ))}
          <NumbersCited cited={cited} />
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className={SIDE}>
          <PipelineSide r={r} />
          <NoteCollectionSide r={r} />
          <CitedBy r={r} />
          <div>
            <SectionTitle>Where</SectionTitle>
            <KeptAs r={r} />
          </div>
        </aside>
      </div>
    </>
  );
}

/**
 * On a row of what a page's asset is made from: that a reviewer did not approve it, or that its review is out of date.
 * The page's own badge says how the page's asset was reviewed, and `chartbook audit` lists these below it. Not said of
 * an input read from an earlier snapshot: its record here is of the newest.
 */
function DoubtOf({ r }: { r: Rec }) {
  const words = r.review?.state === "out_of_date" ? "Its review is out of date" : r.review?.state === "not_approved" ? "A reviewer did not approve it" : undefined;
  return words ? <span data-doubt="" className="block text-[12px] text-warn">{words}</span> : null;
}

/** A list of assets as cards, under a heading that counts them: what a record is derived from, or what is derived from it. */
function Related({ title, hint, inputs, of }: { title: string; hint: string; inputs: { id: string; rec?: Rec }[]; of?: Rec }) {
  if (!inputs.length) return null;
  return (
    <section data-related={title}>
      <SectionTitle aside={`${inputs.length}`} title={hint}>{title}</SectionTitle>
      <div className="space-y-2">
        {inputs.map(({ id, rec }) =>
          rec ? (
            <RecLink
              key={id}
              r={rec}
              className="group flex items-center gap-3 rounded-xl border border-line bg-surface p-3.5 shadow-card hover:border-line-strong"
            >
              <span className="min-w-0 flex-1">
                <span className="block truncate text-[13.5px] font-medium text-ink">{rec.name}</span>
                <span className="block truncate font-mono text-[11.5px] text-ink-3">{rec.kind} · {id}</span>
                {of && readEarlier(of, rec) && <span className="block text-[12px] text-ink-3">Read from an earlier snapshot: it has changed since</span>}
                {of && !readEarlier(of, rec) && <DoubtOf r={rec} />}
              </span>
              <ArrowRight className="size-4 shrink-0 text-ink-3 transition group-hover:translate-x-0.5" />
            </RecLink>
          ) : (
            <div key={id} className="rounded-xl border border-line bg-surface p-3.5 shadow-card">
              <Upstream id={id} />
            </div>
          ),
        )}
      </div>
    </section>
  );
}

/** What a record names in `depends_on`: the edges that lead to it in the lineage. */
const DerivedFrom = ({ of, inputs }: { of: Rec; inputs: { id: string; rec?: Rec }[] }) => <Related of={of} title="Derived from" hint={of.kind === "Claim" ? "What this claim rests on: what it shows, what it cites a number of, and what it names in depends_on" : "What this is made from: the assets it names in depends_on"} inputs={inputs} />;

/**
 * What rests on a record: the claims, tables, charts and models, of this pipeline or another, that name it in
 * `depends_on`. The same edges the lineage draws from it, and a dataframe's "Used by". What only links to it in its
 * text is under "Cited by".
 */
function UsedBy({ r }: { r: Rec }) {
  return <Related title="Used by" hint="What is made from this: the assets that name it in depends_on" inputs={(usedBy.get(r.id) ?? []).map((rec) => ({ id: rec.id, rec }))} />;
}

// ---- claim -----------------------------------------------------------------------

function ClaimValuesTable({ values, activePart }: { values: Record<string, any>; activePart?: string }) {
  // a group ([ols] beta = {value, se, p_value}) is flattened by "/", as an embed shows it: each estimate one row
  const rows = valueRows(values);
  if (!rows.length) return null;
  return (
    <Card className="overflow-hidden">
      <div className="overflow-x-auto scrollbar-thin">
        <table className="w-full text-[13.5px]">
          <thead>
            <tr className="border-b border-line text-left text-[12px] font-medium text-ink-3">
              <th className="px-5 py-3 font-medium">Key</th>
              <th className="px-3 py-3 font-medium">Value</th>
              <th className="px-3 py-3 font-medium">Unit</th>
              <th className="px-5 py-3 font-medium">Details</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row) => {
              const isHighlighted = !!activePart && (activePart === row.part || activePart.startsWith(`${row.part}/`) || row.part.startsWith(`${activePart}/`));
              const valueNode = row.labelled ? (
                <div className="flex flex-wrap gap-1.5">
                  {row.labelled.map(([label, val]) => (
                    <span
                      key={label}
                      className={cx(
                        "tnum inline-flex items-center gap-1 rounded-md border px-2 py-0.5 font-mono text-[12px]",
                        activePart === `${row.part}/${label}` ? "border-accent bg-accent-soft text-accent-ink" : "border-line bg-surface-2 text-ink",
                      )}
                    >
                      <span className="text-ink-3">{label}:</span> {val}
                    </span>
                  ))}
                </div>
              ) : (
                <span className="tnum font-mono font-medium text-ink">{row.value}</span>
              );
              return (
                <tr key={row.part} id={`claim-part-${row.part}`} data-part-hit={isHighlighted || undefined} className={cx("hover:bg-surface-2/60", isHighlighted && "bg-accent-soft/40")}>
                  <td className="whitespace-nowrap px-5 py-2.5 font-mono text-[12.5px] text-ink">#{row.part}</td>
                  <td className="px-3 py-2.5">{valueNode}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12px] text-ink-2">{row.unit}</td>
                  <td className="px-5 py-2.5 text-[12.5px] text-ink-3">{row.details.join(" · ")}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Card>
  );
}

function ClaimCsvTable({ table, activePart }: { table: NonNullable<Rec["table"]>; activePart?: string }) {
  const rows = table.rows ?? [];
  // the columns the rows hold: the index may keep fewer than the table has (columns_truncated)
  const cols = shownColumns(table.columns, rows);
  const allCols = typeof table.column_count === "number" && table.column_count > cols.length ? table.column_count : undefined;
  const keyCols = keyColumns(table);
  if (!cols.length) return null;
  return (
    <Card className="overflow-hidden">
      {((table.row_count != null && table.row_count > rows.length) || table.columns_truncated || allCols) && (
        <div className="border-b border-line px-5 py-2.5 text-[12.5px] text-ink-3">
          {table.row_count != null && table.row_count > rows.length ? `Showing ${rows.length} of ${fmtInt(table.row_count)} rows` : `${fmtInt(rows.length)} rows`}
          {(table.columns_truncated || allCols) && ` · the first ${cols.length}${allCols ? ` of ${fmtInt(allCols)}` : ""} columns`}
          {keyCols.length > 0 && (
            <>
              {" "}· keyed by <code className="font-mono">{keyCols.join(", ")}</code>
            </>
          )}
        </div>
      )}
      <div className="overflow-x-auto scrollbar-thin">
        <RowsTable table={table} activePart={activePart} anchors />
      </div>
    </Card>
  );
}

export function ClaimPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Claim");
  const search = useSearch({ strict: false }) as { part?: unknown };
  const activePart = paramText(search?.part);
  useScrollToPart(activePart, r?.id);
  if (!r) return <Empty>No claim is called “{name}”.</Empty>;
  const inputs = (r.inputs ?? []).map((i) => ({ id: i, rec: byId.get(i) }));
  const fmt = r.location?.data_format ?? (r.table ? "csv" : r.values ? "toml" : "prose");
  const cites = r.numbers_cited ?? 0;
  const verifiers = r.verified_by ?? [];
  const hasValues = r.values && typeof r.values === "object" && Object.keys(r.values).length > 0;
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={titleOf(r)} description={r.description && <Words text={r.description} />} aside={<Freshness r={r} />}>
        {fmt === "prose" && !hasValues && (
          <Badge
            tone={cites ? "neutral" : "accent"}
            icon={<Quote className="size-3" />}
            title={cites ? "It stores no values of its own: each of these links to the value it is, and the check compares the two" : "This claim stores no values, so nothing checks a number written in it"}
          >
            {cites ? `Cites ${counted(cites, "number")}` : "Words only"}
          </Badge>
        )}
        <HeadTags r={r} />
      </PageHeader>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.body && (
            <section>
              <SectionTitle>Claim</SectionTitle>
              <Card className="p-6">
                <Markdown text={r.body} cbLinks={r.body_cb_links} cbEmbeds={r.body_cb_embeds} pipe={pipelineOf(r)?.key} />
              </Card>
            </section>
          )}

          {hasValues && (
            <section>
              <SectionTitle aside={counted(Object.keys(r.values!).length, "key")}>Values</SectionTitle>
              <ClaimValuesTable values={r.values!} activePart={activePart} />
            </section>
          )}

          {r.table && (
            <section>
              <SectionTitle aside={`${fmtInt(r.table.row_count ?? r.table.rows.length)} rows`}>Table</SectionTitle>
              <ClaimCsvTable table={r.table} activePart={activePart} />
            </section>
          )}

          {r.docs_text && (
            <section>
              <SectionTitle>Notes</SectionTitle>
              {/* the claim above it is on the same page: the two draw so many embeds in all */}
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} earlier={r.body ? [{ text: r.body, cbEmbeds: r.body_cb_embeds }] : undefined} />
            </section>
          )}

          <DerivedFrom of={r} inputs={inputs} />
          <UsedBy r={r} />

          <ReviewTimeline reviews={r.reviews} />

          <UseInPython r={r} code={`from chartbook import claims\n\nc = claims.load("${r.id}")`} />
        </div>

        <aside className={SIDE}>
          <PipelineSide r={r} />
          <MadeBy r={r} />

          {verifiers.length > 0 && (
            <div>
              <SectionTitle title="What checks this claim besides its reviewers: a test, a proof or a command">Tested by</SectionTitle>
              <div className="space-y-2">
                {verifiers.map((v, i) => {
                  const targetLabel =
                    v.tool === "lean"
                      ? `${v.file ?? ""}::${v.theorem ?? ""}`
                      : v.tool === "command"
                        ? (v.run ?? "")
                        : (v.target ?? "");
                  return (
                    <div key={i} className="rounded-xl border border-line bg-surface p-3.5 shadow-card">
                      <div className="flex items-center gap-2">
                        <ShieldCheck className="size-4 shrink-0 text-ink-2" />
                        <Badge tone="neutral">{v.tool}</Badge>
                      </div>
                      {targetLabel && <div className="mt-1.5 truncate font-mono text-[11.5px] text-ink" title={targetLabel}>{targetLabel}</div>}
                      {v.note && <div className="mt-1 text-[12.5px] text-ink-2">{v.note}</div>}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          <div>
            <SectionTitle>File</SectionTitle>
            <KV
              rows={[
                ["File", r.location?.path && <span className="font-mono text-[12.5px]">{r.location.path.replace(/^\.\//, "")}</span>],
                ["Body file", r.location?.body_path && <span className="font-mono text-[12.5px]">{r.location.body_path.replace(/^\.\//, "")}</span>],
                ["Checksum", r.content_hash && <Checksum of={r.content_hash} />],
              ]}
            />
          </div>

          <CitedBy r={r} />

          <div>
            <SectionTitle>Snapshots</SectionTitle>
            <Snapshots snaps={r.snapshots} />
          </div>
        </aside>
      </div>
    </>
  );
}

// ---- table -----------------------------------------------------------------------

type TableTab = "table" | "data" | "source";

export function TablePage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Table");
  const search = useSearch({ strict: false }) as { part?: unknown; tab?: unknown };
  const activePart = paramText(search?.part);
  const asked = typeof search?.tab === "string" ? (search.tab as TableTab) : undefined;
  const [chosen, setTab] = useState<TableTab | undefined>(undefined);
  // a link to a part, followed again after another tab was opened by hand, opens the part's tab again
  const again = useFollowedAgain();
  useEffect(() => setTab(undefined), [again, activePart]);
  useScrollToPart(activePart, r?.id, chosen === undefined);
  if (!r) return <Empty>No table is called “{name}”.</Empty>;
  const inputs = (r.inputs ?? []).map((i) => ({ id: i, rec: byId.get(i) }));
  const hasValues = !!r.values && typeof r.values === "object" && Object.keys(r.values).length > 0;
  const hasData = hasValues || !!r.table;
  // drawn from its IR, its own file, its Markdown, or its preview (tableDisplay); the Source tab is the display file's
  const display = tableDisplay(r, 520);
  const data = (
    <div className="space-y-8">
      {hasValues && <ClaimValuesTable values={r.values!} activePart={activePart} />}
      {r.table && <ClaimCsvTable table={r.table} activePart={activePart} />}
    </div>
  );
  // Tier 1 shows its file; tier 2 its data as the table; tier 3 both, its data a tab of its own
  const tabs: { id: TableTab; label: string }[] = [
    { id: "table", label: "Table" },
    ...(display && hasData ? [{ id: "data" as TableTab, label: "Data" }] : []),
    // the display file's kind, never its preview's: a .tex table with a picture preview keeps its Source
    ...(hasSourceTab(r) ? [{ id: "source" as TableTab, label: "Source" }] : []),
  ];
  // an explicit ?tab= wins; a ?part= opens the tab that has the part
  const fallback: TableTab = activePart && display && hasData ? "data" : "table";
  const tab = [chosen, asked, fallback].find((x): x is TableTab => !!x && tabs.some((tt) => tt.id === x))!;
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={titleOf(r)} description={r.description} aside={<Freshness r={r} />}>
        <HeadTags r={r} />
      </PageHeader>

      {tabs.length > 1 && <Tabs value={tab} onChange={setTab} tabs={tabs} />}
      <div className="mb-12">
        {tab === "table" &&
          (display ? (
            <Card className="p-4 sm:p-6">{display}</Card>
          ) : hasData ? (
            data
          ) : (
            <Empty>{r.too_large ? "This table's file is too large to show here." : "Nothing of this table was recorded to show."}</Empty>
          ))}
        {tab === "data" && data}
        {tab === "source" && (
          <div className="space-y-6">
            <KV
              rows={[
                ["File", r.location?.path ? <span className="font-mono text-[12.5px]">{r.location.path.replace(/^\.\//, "")}</span> : undefined],
                ["Data file", typeof r.data_path === "string" ? <span className="font-mono text-[12.5px]">{r.data_path.replace(/^\.\//, "")}</span> : undefined],
                ["Preview", typeof r.preview_path === "string" ? <span className="font-mono text-[12.5px]">{r.preview_path.replace(/^\.\//, "")}</span> : undefined],
                ["Format", r.location?.data_format],
              ]}
            />
            {r.file && !r.from_store && (
              // a file from the store (HTML, SVG) is never opened as a page of this site: only in the sandboxed frame
              <a href={r.file} target="_blank" rel="noreferrer" className="text-[13px] underline decoration-line-strong underline-offset-2 hover:text-ink">
                The table as made
              </a>
            )}
          </div>
        )}
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.docs_text ? (
            <section>
              <SectionTitle>About this table</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </section>
          ) : inputs.length === 0 && !usedBy.has(r.id) ? (
            <Empty>No write-up for this table yet.</Empty>
          ) : null}
          <DerivedFrom of={r} inputs={inputs} />
          <UsedBy r={r} />
          <ReviewTimeline reviews={r.reviews} />
          {hasData && <UseInPython r={r} code={`from chartbook import tables\n\nt = tables.load("${r.id}")`} />}
        </div>
        <aside className={SIDE}>
          <PipelineSide r={r} />
          <MadeBy r={r} />
          <NoteCollectionSide r={r} />
          <div>
            <SectionTitle>File</SectionTitle>
            <KeptAs r={r} />
          </div>
          <CitedBy r={r} />
          <div>
            <SectionTitle>Snapshots</SectionTitle>
            <Snapshots snaps={r.snapshots} />
          </div>
        </aside>
      </div>
    </>
  );
}
