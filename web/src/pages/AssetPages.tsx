import { isGone } from "../gone";
import { counted, paramText, yearOf, withoutTitle } from "../text";
import { Link, useNavigate, useRouter, useSearch } from "@tanstack/react-router";
import { AlertTriangle, ArrowRight, BookOpen, CheckCircle2, Database, Download, ExternalLink, Quote, ShieldCheck } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { ago, assetsOf, byId, earlierCommit, fmtBytes, fmtDate, fmtDateTime, fmtInt, linkOf, notebooks, notes, pipeKey, pipelineColor, pipelineOf, recordAt, rowsRead, shortHash, usedBy, useNativePlot, type Kind, type Rec, type ReviewRecord } from "../data";
import { buildNoteCollections, isNotebookNote } from "../noteCollections";
import { Markdown } from "../components/Myst";
import { ExhibitFile, tableDisplay } from "../components/Embeds";
import { cellText, fmtNum, keyColumns, partHit, rowKey, shownColumns, valueRows } from "../claimValues";
import { reviewStatusLabel } from "../snapshotWords";
import { decodeReferences } from "../search";
import { hasSourceTab, titleOf } from "../exhibit";
import { ChartCard, Coverage, Lineage, Snapshots } from "../components/parts";
import { Plot } from "../components/Plot";
import { Spark } from "../components/Thumb";
import { Badge, Card, CodeBlock, Crumbs, cx, Empty, KV, PageHeader, PipelineChip, RecLink, SectionTitle, Stat, Tabs, Tag } from "../components/ui";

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
      <span className="text-line-strong">/</span>
      <span className="min-w-0 font-mono text-[12px] text-ink-3 [overflow-wrap:anywhere]">{r.id.split(":")[1]}</span>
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

function Fingerprint({ r }: { r: Rec }) {
  return (
    <KV
      rows={[
        ["Kind of location", r.location?.kind],
        ["File", r.location?.path && <span className="font-mono text-[12.5px]">{r.location.path.replace(/^\.\//, "")}</span>],
        // a table's is of its file and definition together, which the file named here is not
        ["Size", r.kind === "Table" ? undefined : fmtBytes(r.size_bytes)],
        ["Spec hash", r.spec_hash && <span className="font-mono text-[12.5px]" title={r.spec_hash}>{shortHash(r.spec_hash)}</span>],
        ["Content hash", r.content_hash && <span className="font-mono text-[12.5px]" title={r.content_hash}>{shortHash(r.content_hash)}</span>],
      ]}
    />
  );
}

function fmtReviewField(v: unknown): string {
  if (v == null) return "";
  if (typeof v === "string") return v;
  if (typeof v === "number" || typeof v === "boolean") return String(v);
  if (Array.isArray(v)) return v.map(fmtReviewField).join(", ");
  try {
    return JSON.stringify(v);
  } catch {
    return String(v);
  }
}

function ReviewTimeline({ reviews }: { reviews?: ReviewRecord[] }) {
  if (!reviews || reviews.length === 0) return null;
  const freshCount = reviews.filter((rv) => rv.current).length;
  return (
    <section>
      <SectionTitle aside={`${freshCount} of ${reviews.length} current`}>Reviews</SectionTitle>
      <Card className="overflow-hidden">
        <div className="overflow-x-auto scrollbar-thin">
          <table className="w-full text-[13.5px]">
            <thead>
              <tr className="border-b border-line text-left text-[12px] text-ink-3">
                <th className="px-5 py-3 font-medium">Reviewer</th>
                <th className="px-3 py-3 font-medium">Review</th>
                <th className="px-3 py-3 font-medium">Status</th>
                <th className="px-5 py-3 text-right font-medium">Reviewed</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {reviews.map((rev) => {
                const f = rev.fields ?? {};
                const reviewer = typeof f.reviewer === "string" ? f.reviewer : f.reviewer != null ? fmtReviewField(f.reviewer) : undefined;
                const role = typeof f.role === "string" ? f.role : f.role != null ? fmtReviewField(f.role) : undefined;
                const verdict = typeof f.verdict === "string" ? f.verdict : f.verdict != null ? fmtReviewField(f.verdict) : undefined;
                const reviewedAt = typeof f.reviewed_at === "string" ? f.reviewed_at : f.reviewed_at != null ? fmtReviewField(f.reviewed_at) : undefined;
                const reviewerType = typeof f.reviewer_type === "string" ? f.reviewer_type : f.reviewer_type != null ? fmtReviewField(f.reviewer_type) : undefined;
                const notes = typeof f.notes === "string" ? f.notes : f.notes != null ? fmtReviewField(f.notes) : undefined;
                const reviewedAtValid = reviewedAt ? !Number.isNaN(Date.parse(reviewedAt)) : false;
                const extraEntries = Object.entries(f).filter(
                  ([k, v]) => !["reviewer", "role", "verdict", "reviewed_at", "reviewer_type", "notes"].includes(k) && v != null,
                );
                const statusTone = rev.current ? "good" : rev.status === "unbuilt" ? "neutral" : "warn";
                const statusLabel = reviewStatusLabel(rev);
                const verdictLabel = verdict ? verdict.charAt(0).toUpperCase() + verdict.slice(1) : "Reviewed";
                const meta = [role, reviewerType].filter(Boolean).join(" · ");
                return (
                  <tr key={rev.id} className="align-top">
                    <td className="px-5 py-3.5">
                      <div className="font-medium text-ink">{reviewer ?? "Reviewer"}</div>
                      {meta && <div className="mt-0.5 text-[12px] text-ink-3">{meta}</div>}
                    </td>
                    <td className="px-3 py-3.5">
                      <div className="text-ink">
                        <span className="font-medium">{verdictLabel}</span>
                        {rev.scope && <span className="text-ink-3"> · {rev.scope}</span>}
                      </div>
                      {notes && <p className="mt-1 text-[12.5px] leading-snug text-ink-2">{notes}</p>}
                      {extraEntries.length > 0 && (
                        <dl className="mt-1.5 space-y-0.5 text-[12px] text-ink-2">
                          {extraEntries.map(([k, v]) => (
                            <div key={k} className="flex gap-1.5">
                              <dt className="font-mono text-ink-3">{k}:</dt>
                              <dd className="min-w-0 [overflow-wrap:anywhere]">{fmtReviewField(v)}</dd>
                            </div>
                          ))}
                        </dl>
                      )}
                    </td>
                    <td className="whitespace-nowrap px-3 py-3.5">
                      <Badge tone={statusTone}>{statusLabel}</Badge>
                    </td>
                    <td className="whitespace-nowrap px-5 py-3.5 text-right">
                      {reviewedAt && (
                        <div className="tnum text-ink-2" title={reviewedAtValid ? fmtDateTime(reviewedAt) : reviewedAt}>
                          {reviewedAtValid ? fmtDate(reviewedAt) : reviewedAt}
                        </div>
                      )}
                      {rev.target_hash && (
                        <div className="mt-0.5 font-mono text-[11.5px] text-ink-3" title={rev.target_hash}>
                          {shortHash(rev.target_hash)}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Card>
    </section>
  );
}

// ---- chart --------------------------------------------------------------------

export function ChartPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Chart");
  if (!r) return <Empty>No chart is called “{name}”.</Empty>;
  const named = (r.inputs ?? []).map((i) => ({ id: i, rec: byId.get(i) }));
  const inputs = named.flatMap((i) => (i.rec ? [i.rec] : []));
  const siblings = assetsOf(pipelineOf(r)!).filter((x) => x.kind === "Chart" && x.id !== r.id).slice(0, 3);
  const sources = [...new Set(inputs.flatMap((d) => d.sources ?? []))];
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
      </PageHeader>

      <Card className="mb-3 p-4 sm:p-6">
        {r.file && (r.file_kind === "image" || r.file_kind === "pdf") ? (
          <ExhibitFile r={r} height={560} />
        ) : r.file && !useNativePlot(r) ? (
          // the chart's own file, as the pipeline made it: its scripts apart from this page
          <iframe src={r.file} title={r.name} sandbox="allow-scripts" className="cb-chart-frame h-[560px] w-full rounded-lg" />
        ) : r.figure ? (
          <Plot chartKey={r.key} height={480} />
        ) : r.preview_file ? (
          <ExhibitFile r={r} height={560} preview />
        ) : (
          <Empty>{isGone(r) ? "The newest snapshot does not have this chart, so there is no picture of it here." : r.too_large ? "This chart is too large to show here." : r.withheld ? "This chart is an SVG file, which can hold a script, so a site made from a store does not show it. A preview_path (a .png) is shown in its place." : r.not_shown ? `This site does not show a chart kept as ${r.not_shown}. It shows .html, .png, .jpg, .gif, .webp, .svg and .pdf: write one of those, or name a picture as its preview_path.` : "This chart's file was not found when the site was built."}</Empty>
        )}
      </Card>
      <p className="mb-12 px-1 text-[12.5px] text-ink-3">
        {sources.length > 0 && <>Source: {sources.join(", ")}. </>}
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

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0">
          {r.docs_text ? (
            <>
              <SectionTitle>About this chart</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </>
          ) : (
            <Empty>No write-up for this chart yet.</Empty>
          )}
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className="space-y-10">
          <PipelineSide r={r} />
          {[r.frequency, r.units, r.observation_period, r.release_lag, r.release_timing, r.traces?.length].some(Boolean) && (
            <div>
              <SectionTitle>Specification</SectionTitle>
              <KV
                rows={[
                  ["Frequency", r.frequency],
                  ["Units", r.units],
                  ["Observation period", r.observation_period],
                  ["Release lag", r.release_lag],
                  ["Release timing", r.release_timing],
                  ["Series", (r.traces ?? []).join(", ")],
                ]}
              />
            </div>
          )}
          {named.length > 0 && (
            <div>
              <SectionTitle>Made from</SectionTitle>
              <div className="space-y-2">
                {named
                  .filter((i) => !i.rec)
                  .map((i) => (
                    // another pipeline's, on a site of this one alone
                    <div key={i.id} className="break-words rounded-xl border border-line bg-surface p-3.5 font-mono text-[12px] text-ink-2 shadow-card">
                      {i.id}
                    </div>
                  ))}
                {inputs.map((d) => (
                  <RecLink key={d.id} r={d} className="group flex items-center gap-3 rounded-xl border border-line bg-surface p-3.5 shadow-card hover:border-line-strong">
                    <span className="grid size-9 place-items-center rounded-lg bg-surface-2">
                      <Database className="size-4 text-ink-2" strokeWidth={1.8} />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13.5px] font-medium text-ink">{d.name}</span>
                      <span className="tnum block truncate text-[12px] text-ink-3">
                        {rowsRead(r, d) ?? d.location?.kind}
                        {d.pipeline !== r.pipeline && pipelineOf(d) && ` · from ${pipelineOf(d)!.name}`}
                      </span>
                    </span>
                    <ArrowRight className="size-4 text-ink-3 transition group-hover:translate-x-0.5" />
                  </RecLink>
                ))}
              </div>
            </div>
          )}
          <div>
            <SectionTitle>File</SectionTitle>
            <Fingerprint r={r} />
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
  if (v == null) return <span className="text-ink-3/60">null</span>;
  if (dtype.startsWith("datetime") || dtype === "date") return String(v).replace("T00:00:00", "").replace("T", " ");
  if (typeof v === "number") {
    if (Number.isInteger(v)) return v.toLocaleString("en-US");
    // a number too small for four decimals is shown by its digits, not as 0
    if (Math.abs(v) < 1e-4) return v.toPrecision(4);
    return v.toLocaleString("en-US", { maximumFractionDigits: 4 });
  }
  // a whole number past what a browser holds exactly comes as text (the writer's _jsonable): grouped as the rest
  if (typeof v === "string" && /^-?\d+$/.test(v) && /^(i|u)\d|^u?int/.test(dtype)) {
    try {
      return BigInt(v).toLocaleString("en-US");
    } catch {
      /* as written */
    }
  }
  return String(v);
}

function DtypeBadge({ t }: { t: string }) {
  const tone = t.startsWith("f") || t.startsWith("i") || t.startsWith("u") ? "text-[var(--s1)]" : t.startsWith("date") ? "text-[var(--s7)]" : "text-ink-2";
  return <span className={cx("rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[11px]", tone)}>{t}</span>;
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
  const docs: Record<string, string> = r.series_docs ?? {};
  const hasShape = cols.some((c) => r.sparks?.[c.name]);
  const loc = r.location ?? { kind: "" };

  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
      </PageHeader>

      <Card className="mb-10 grid grid-cols-2 gap-6 p-6 md:grid-cols-4">
        <Stat label="Rows" value={fmtInt(r.row_count) || "—"} />
        <Stat label="Columns" value={r.column_count ?? cols.length} sub={r.date_col && `indexed by ${r.date_col}`} />
        <Stat label="Size" value={fmtBytes(r.size_bytes) || "—"} sub={loc.kind === "query" ? `${loc.backend} query` : (loc.data_format ?? (loc.path ?? "").match(/\.([a-z0-9]+)(?:\.gz)?$/i)?.[1]?.toLowerCase())} />
        <Stat
          label="Covers"
          value={r.date_range ? [...new Set([yearOf(r.date_range.first), yearOf(r.date_range.last)])].join("–") : "—"}
          sub={r.date_range && `through ${fmtDate(r.date_range.last)}`}
        />
      </Card>

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "overview", label: "Overview" },
          { id: "columns", label: "Columns", count: cols.length },
          { id: "preview", label: "Preview" },
          ...(isGone(r) ? [] : [{ id: "use" as const, label: "Use it" }]),
          { id: "versions", label: "Versions", count: r.snapshots?.length },
        ]}
      />

      {tab === "overview" && (
        <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_320px]">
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
            <ReviewTimeline reviews={r.reviews} />
          </div>
          <aside className="space-y-10">
            <PipelineSide r={r} />
            <div>
              {[r.sources, r.providers, r.provider_links, r.pull_method].some((v) => v?.length) && <SectionTitle>Provenance</SectionTitle>}
              <KV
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
                            {new URL(l).hostname} <ExternalLink className="size-3" />
                          </a>
                        ))}
                      </span>
                    ),
                  ],
                ]}
              />
            </div>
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
              <Fingerprint r={r} />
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
                  <th className="min-w-56 px-5 py-3 font-medium">Description</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {cols.map((c) => {
                  const cv = covBy.get(c.name);
                  return (
                    <tr key={c.name} data-part-hit={c.name === activePart || undefined} className={cx("hover:bg-surface-2/60", c.name === activePart && "bg-accent-soft/40")}>
                      <td className="whitespace-nowrap px-5 py-2.5 font-mono text-[12.5px] text-ink">
                        {c.name}
                        {c.name === r.date_col && <span className="ml-2"><Badge tone="neutral">date index</Badge></span>}
                      </td>
                      <td className="px-3 py-2.5">
                        <DtypeBadge t={c.dtype.replace("datetime[us]", "datetime").replace("float64", "f64")} />
                      </td>
                      <td className="whitespace-nowrap px-3 py-2.5 text-[12px] text-ink-2">
                        {r.series_meta?.[c.name]?.unit ?? r.series_meta?.[c.name]?.units ?? ""}
                        {r.series_meta?.[c.name]?.bounds && (
                          <span className="ml-1.5"><Badge tone="neutral">{r.series_meta[c.name].bounds}</Badge></span>
                        )}
                      </td>
                      {hasShape && <td className="px-3 py-2.5">{r.sparks?.[c.name] && <Spark values={r.sparks[c.name]} />}</td>}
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
                      {covBy.size > 0 && <td className="tnum whitespace-nowrap px-3 py-2.5 text-ink-2">{cv?.last ? fmtDate(cv.last) : ""}</td>}
                      <td className="px-5 py-2.5 text-ink-2">{docs[c.name] ?? r.series_meta?.[c.name]?.description ?? ""}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {tab === "preview" &&
        (r.preview ? (
          <Card className="overflow-hidden">
            <div className="border-b border-line px-5 py-3 text-[12.5px] text-ink-3">
              The {r.date_col ? "newest" : "last"} {r.preview.rows.length} rows{r.preview.truncated && `, first ${r.preview.columns.length} of ${cols.length} columns`}.
            </div>
            <div className="overflow-x-auto scrollbar-thin">
              <table className="tnum w-full text-[12.5px]">
                <thead>
                  <tr className="border-b border-line">
                    {r.preview.columns.map((c: any) => (
                      <th key={c.name} className="whitespace-nowrap px-4 py-2.5 text-right font-mono font-medium text-ink first:text-left">
                        {c.name}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-line">
                  {r.preview.rows.map((row: any[], i: number) => (
                    <tr key={i} className="hover:bg-surface-2/60">
                      {row.map((v, j) => (
                        <td key={j} className="whitespace-nowrap px-4 py-2 text-right text-ink-2 first:text-left">
                          {cell(v, r.preview.columns[j].dtype)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        ) : (
          r.glimpse ? (
            <Card className="overflow-hidden">
              <div className="border-b border-line px-5 py-3 text-[12.5px] text-ink-3">The first rows, as the build read them.</div>
              <pre className="overflow-x-auto px-5 py-4 font-mono text-[12px] leading-relaxed text-ink-2 scrollbar-thin">{r.glimpse}</pre>
            </Card>
          ) : (
            <Empty>No preview of this data.</Empty>
          )
        ))}

      {tab === "use" && !isGone(r) && (
        <div className="max-w-3xl space-y-6">
          <p className="text-[14.5px] leading-relaxed text-ink-2">
            Read it from another pipeline. ChartBook pins the snapshot you read, so your results stay the same until you choose to update.
          </p>
          {earlierCommit && (
            <>
              <p className="text-[14.5px] leading-relaxed text-ink-2">
                This page is of an earlier snapshot, and the code below reads the newest unless your project pins another. To read this one, put its
                commit in your project's chartbook.toml, then run <code>chartbook lock inputs --update</code>.
              </p>
              <CodeBlock title="chartbook.toml" code={`[dependencies]\n"${r.id.split(":")[0]}" = { commit = "${earlierCommit}" }`} />
            </>
          )}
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

export function ModelPage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "Model");
  if (!r) return <Empty>No model is called “{name}”.</Empty>;
  const stale: string[] = r.stale_inputs ?? [];
  const metrics = Object.entries(r.metrics ?? {}) as [string, number][];
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        {stale.length ? (
          <Badge tone="warn" icon={<AlertTriangle className="size-3" />}>
            Out of date: {stale.length} input moved
          </Badge>
        ) : (
          <Badge tone="good" icon={<CheckCircle2 className="size-3" />}>
            Up to date with its data
          </Badge>
        )}
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
      </PageHeader>

      {metrics.length > 0 && (
        <Card className="mb-12 grid grid-cols-2 gap-6 p-6 md:grid-cols-4">
          {metrics.map(([k, v]) => (
            <Stat key={k} label={k.length <= 4 ? k.toUpperCase() : k.replace(/_/g, " ")} value={Number.isInteger(v) ? fmtInt(v) : v.toFixed(4)} />
          ))}
        </Card>
      )}

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-12">
          {r.docs_text && (
            <section>
              <SectionTitle>About this model</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </section>
          )}
          {r.model_file && (
            <section>
              <SectionTitle>The model</SectionTitle>
              <CodeBlock code={r.model_file} lang="python" title={r.location?.path?.replace(/^\.\//, "")} />
            </section>
          )}
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className="space-y-10">
          <PipelineSide r={r} />
          <div>
            <SectionTitle>Trained on</SectionTitle>
            <div className="space-y-2">
              {(r.inputs ?? []).map((i) => {
                const d = byId.get(i);
                const from = r.trained_from?.[i];
                return (
                  <div key={i} className="rounded-xl border border-line bg-surface p-4 shadow-card">
                    {d ? <RecLink r={d} className="text-[14px] font-medium text-ink hover:underline" /> : <span className="font-mono text-[13px]">{i}</span>}
                    {d && <div className="mt-0.5 text-[12px] text-ink-3">{pipelineOf(d)?.name}</div>}
                    <div className="mt-3 space-y-1 font-mono text-[11.5px] text-ink-3">
                      <div>hash {shortHash(r.trained_with?.[i])}</div>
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
          <div>
            <SectionTitle>File</SectionTitle>
            <Fingerprint r={r} />
          </div>
          <CitedBy r={r} />
          <div>
            <SectionTitle>Versions</SectionTitle>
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

export function FilePage({ pipe, name }: { pipe: string; name: string }) {
  const r = useRecord(pipe, name, "File");
  if (!r) return <Empty>No files asset is called “{name}”.</Empty>;
  const files: { path: string; size_bytes?: number; row_count?: number; partitions?: Record<string, string> }[] = r.files ?? [];
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
      </PageHeader>
      <Card className="mb-10 grid grid-cols-2 gap-6 p-6 md:grid-cols-3">
        <Stat label="Files" value={fmtInt(r.file_count ?? files.length)} />
        <Stat label="Size" value={fmtBytes(r.size_bytes) || "—"} />
        <Stat label="Kinds" value={(r.extensions ?? []).join(", ") || "—"} />
      </Card>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_320px]">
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
              <Card className="overflow-hidden">
                <table className="tnum w-full text-[13px]">
                  <tbody className="divide-y divide-line">
                    {files.map((f) => (
                      <tr key={f.path} className="hover:bg-surface-2/60">
                        <td className="px-5 py-2.5 font-mono text-[12px] text-ink">{f.path}</td>
                        <td className="px-3 py-2.5 text-right text-ink-3">{f.row_count != null ? `${fmtInt(f.row_count)} rows` : ""}</td>
                        <td className="px-5 py-2.5 text-right text-ink-3">{fmtBytes(f.size_bytes)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </Card>
            </section>
          )}
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className="space-y-10">
          <PipelineSide r={r} />
          <div>
            {[r.sources, r.providers].some((v) => v?.length) && <SectionTitle>Provenance</SectionTitle>}
            <KV
              rows={[
                ["Sources", (r.sources ?? []).join(", ")],
                ["Providers", (r.providers ?? []).join(", ")],
              ]}
            />
          </div>
          <div>
            <SectionTitle>Where</SectionTitle>
            <Fingerprint r={r} />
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
      <SectionTitle>{isGone(r) ? "Cited by, when it was last here" : "Cited by"}</SectionTitle>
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
            <li key={id} className="font-mono text-[12px] text-ink-2">
              {id}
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
        <RecLink r={prev} className="min-w-0 truncate text-ink-2 hover:text-ink hover:underline">
          ← {prev.name}
        </RecLink>
      ) : (
        <span />
      )}
      {next ? (
        <RecLink r={next} className="min-w-0 truncate text-right font-medium text-ink hover:underline">
          {next.name} →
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

export function NotePage({ pipe, name }: { pipe: string; name: string }) {
  const [tab, setTab] = useState<"note" | "markdown">("note");
  const r = recordAt(pipe, name, "Note");
  if (!r) return <Empty>No note is called “{name}”.</Empty>;
  const rawMd = r.docs_text
    ? r.from_store
      ? decodeReferences(r.docs_text)
          .replace(/<strong>([^<\n]+)<\/strong>/g, "**$1**")
          .replace(/<em>([^<\n]+)<\/em>/g, "*$1*")
          .replace(/<code>([^<\n]+)<\/code>/g, "`$1`")
      : r.docs_text
    : "";
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={r.name} description={r.description} aside={<Freshness r={r} />}>
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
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
      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.docs_text &&
            (tab === "markdown" ? (
              <CodeBlock code={rawMd} lang="markdown" title="Markdown source" wrap />
            ) : (
              <>
                <NoteCollectionToc r={r} />
                <Markdown text={withoutTitle(r.docs_text, r.name)} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
                <NoteCollectionPager r={r} />
              </>
            ))}
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className="space-y-10">
          <PipelineSide r={r} />
          <NoteCollectionSide r={r} />
          <CitedBy r={r} />
          <div>
            <SectionTitle>Where</SectionTitle>
            <Fingerprint r={r} />
          </div>
        </aside>
      </div>
    </>
  );
}

function DerivedFrom({ inputs }: { inputs: { id: string; rec: any }[] }) {
  if (!inputs.length) return null;
  return (
    <section>
      <SectionTitle aside={`${inputs.length}`}>Derived from</SectionTitle>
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
              </span>
              <ArrowRight className="size-4 shrink-0 text-ink-3 transition group-hover:translate-x-0.5" />
            </RecLink>
          ) : (
            <div key={id} className="rounded-xl border border-line bg-surface p-3 font-mono text-[12px] text-ink-2 break-all">
              {id}
            </div>
          ),
        )}
      </div>
    </section>
  );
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
  const units = table.units ?? {};
  const bounds = table.bounds ?? {};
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
        <table className="tnum w-full text-[13px]">
          <thead>
            <tr className="border-b border-line text-left text-[12px] font-medium text-ink-3">
              {cols.map((col) => (
                <th key={col} className={cx("whitespace-nowrap px-4 py-2.5 font-mono font-medium", keyCols.includes(col) ? "text-left text-ink" : "text-right")}>
                  <div>{col}</div>
                  {(units[col] || bounds[col]) && (
                    <div className="mt-0.5 text-[11px] font-normal text-ink-3">
                      {units[col] ?? ""}
                      {units[col] && bounds[col] ? " · " : ""}
                      {bounds[col] ?? ""}
                    </div>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row, idx) => {
              const rkey = keyCols.length ? rowKey(row, keyCols) : String(idx);
              const rowHit = partHit(activePart, rkey, "").row;
              return (
                <tr key={`${idx}:${rkey}`} id={keyCols.length ? `claim-part-${rkey}` : undefined} data-part-hit={rowHit || cols.some((c) => partHit(activePart, rkey, c).cell) || undefined} className={cx("hover:bg-surface-2/60", rowHit && "bg-accent-soft/40")}>
                  {cols.map((col) => {
                    const cellHit = partHit(activePart, rkey, col).cell;
                    return (
                      <td
                        key={col}
                        className={cx(
                          "whitespace-nowrap px-4 py-2 font-mono",
                          keyCols.includes(col) ? "text-left font-medium text-ink" : "text-right text-ink-2",
                          cellHit && "bg-accent-soft font-semibold text-accent-ink",
                        )}
                      >
                        {fmtNum(row?.[col])}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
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
  const formatLabel = fmt === "csv" ? "Keyed CSV table" : fmt === "toml" ? "TOML values" : fmt === "inline" ? "Inline values" : "Prose claim";
  const verifiers = r.verified_by ?? [];
  const hasValues = r.values && typeof r.values === "object" && Object.keys(r.values).length > 0;
  return (
    <>
      <AssetCrumbs r={r} />
      <PageHeader eyebrow={<Eyebrow r={r} />} title={titleOf(r)} description={r.description} aside={<Freshness r={r} />}>
        <Badge tone="accent" icon={<Quote className="size-3" />}>
          {formatLabel}
        </Badge>
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
      </PageHeader>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_320px]">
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

          <DerivedFrom inputs={inputs} />

          <ReviewTimeline reviews={r.reviews} />

          <section>
            <SectionTitle>Use in Python</SectionTitle>
            <CodeBlock
              lang="python"
              code={`from chartbook import claims\n\nc = claims.load("${r.id}")`}
            />
          </section>
        </div>

        <aside className="space-y-10">
          <PipelineSide r={r} />

          {verifiers.length > 0 && (
            <div>
              <SectionTitle>Verifiers</SectionTitle>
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
            <SectionTitle>Fingerprint</SectionTitle>
            <KV
              rows={[
                ["Format", formatLabel],
                ["File", r.location?.path && <span className="font-mono text-[12.5px]">{r.location.path.replace(/^\.\//, "")}</span>],
                ["Body file", r.location?.body_path && <span className="font-mono text-[12.5px]">{r.location.body_path.replace(/^\.\//, "")}</span>],
                ["Spec hash", r.spec_hash && <span className="font-mono text-[12.5px]" title={r.spec_hash}>{shortHash(r.spec_hash)}</span>],
                ["Content hash", r.content_hash && <span className="font-mono text-[12.5px]" title={r.content_hash}>{shortHash(r.content_hash)}</span>],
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

const TIER_LABEL: Record<number, string> = { 1: "Display file", 2: "Data", 3: "Display file and data" };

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
        {typeof r.tier === "number" && TIER_LABEL[r.tier] && <Badge tone="accent">{TIER_LABEL[r.tier]}</Badge>}
        {(r.tags ?? []).map((t) => (
          <Tag key={t}>{t}</Tag>
        ))}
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
                ["Display file", r.location?.path ? <span className="font-mono text-[12.5px]">{r.location.path.replace(/^\.\//, "")}</span> : undefined],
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
            {hasData && <CodeBlock lang="python" code={`from chartbook import tables\n\nt = tables.load("${r.id}")`} />}
          </div>
        )}
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] gap-12 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="min-w-0 space-y-10">
          {r.docs_text ? (
            <section>
              <SectionTitle>About this table</SectionTitle>
              <Markdown text={r.docs_text} links={r.docs_links} cbLinks={r.cb_links} cbEmbeds={r.cb_embeds} pipe={pipelineOf(r)?.key} />
            </section>
          ) : inputs.length === 0 ? (
            <Empty>No write-up for this table yet.</Empty>
          ) : null}
          <DerivedFrom inputs={inputs} />
          <ReviewTimeline reviews={r.reviews} />
        </div>
        <aside className="space-y-10">
          <PipelineSide r={r} />
          <NoteCollectionSide r={r} />
          <div>
            <SectionTitle>File</SectionTitle>
            <Fingerprint r={r} />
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
