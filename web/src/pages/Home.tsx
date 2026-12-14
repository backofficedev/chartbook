import { Link } from "@tanstack/react-router";
import { ArrowRight } from "lucide-react";
import { activity, ago, allSnapshots, assetsOf, byId, charts, claims, dataframes, fmtDateTime, models, newestSnapshot, pipelineColor, pipelines, site, siteName } from "../data";
import { ChartCard } from "../components/parts";
import { activityWords } from "../snapshotWords";
import { RecentWork } from "../components/Recent";
import { Card, RecLink, SectionTitle, Stat } from "../components/ui";
import { PipelinePage } from "./PipelinePage";

export function Home() {
  if (site.mode === "pipeline") return <PipelinePage pipe={pipelines[0].key} home />;
  // newest first, taking turns across pipelines, so the front page shows the catalog's range
  const newest = [...charts].sort((a, b) => (b.location?.modified_at ?? "").localeCompare(a.location?.modified_at ?? ""));
  const queues = pipelines.map((p) => newest.filter((c) => c.pipeline === p.id));
  const recent: typeof charts = [];
  for (let i = 0; recent.length < 6 && queues.some((q) => q.length > i); i++) for (const q of queues) if (q[i] && recent.length < 6) recent.push(q[i]);
  const feed = activity().slice(0, 8);
  const maintainer = pipelines.map((p) => p.maintainer).find(Boolean);

  return (
    <>
      <section className="mb-12">
        <div className="mb-4 flex items-center gap-2 text-[13px] text-ink-3">
          <span className="relative flex size-2">
            <span className="absolute inline-flex size-full animate-ping rounded-full bg-good opacity-40" />
            <span className="relative inline-flex size-2 rounded-full bg-good" />
          </span>
          {newestSnapshot ? <>Newest snapshot {ago(newestSnapshot)}</> : <>Built {ago(site.generated_at)}</>}
        </div>
        <h1 className="title-serif max-w-3xl text-[44px] leading-[1.05] text-ink md:text-[58px]">{siteName}</h1>
        <p className="mt-4 max-w-2xl text-[17px] leading-relaxed text-ink-2">
          Every chart, dataset and model from {pipelines.length} pipelines, documented where it was made and kept as of each snapshot.
          {maintainer && <> Maintained by {maintainer}.</>}
        </p>
      </section>

      <Card className={`mb-14 grid grid-cols-2 gap-6 p-6 sm:grid-cols-3 ${claims.length > 0 ? "lg:grid-cols-6" : "lg:grid-cols-5"}`}>
        <Stat label="Pipelines" value={pipelines.length} />
        <Stat label="Charts" value={charts.length} />
        <Stat label="Datasets" value={dataframes.length} sub={`${dataframes.reduce((n, d) => n + (d.row_count ?? 0), 0).toLocaleString()} rows`} />
        {claims.length > 0 && <Stat label="Claims" value={claims.length} />}
        <Stat label="Models" value={models.length} />
        <Stat
          label="Snapshots"
          value={allSnapshots.length}
          sub={
            site.stores.length === 0
              ? undefined
              : site.stores.length === 1
                ? `store “${site.stores[0].name}”`
                : `${site.stores.length} stores`
          }
          subTitle={site.stores.length > 1 ? site.stores.map((s) => s.name).join(", ") : undefined}
        />
      </Card>

      <RecentWork />

      <section className="mb-14">
        <SectionTitle
          aside={
            <Link to="/charts" className="inline-flex items-center gap-1 font-medium text-ink-2 hover:text-ink">
              All {charts.length} charts <ArrowRight className="size-3.5" />
            </Link>
          }
        >
          Recently updated, across pipelines
        </SectionTitle>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {recent.map((c) => (
            <ChartCard key={c.id} r={c} />
          ))}
        </div>
      </section>

      <section className="mb-14">
        <SectionTitle>Activity</SectionTitle>
        <Card className="p-2">
          <ul>
            {feed.map(({ pipeline, snap, changed }) => (
              <li key={pipeline.id + snap.name} className="flex gap-3 rounded-lg px-3 py-3 hover:bg-surface-2">
                <span className="mt-1.5 size-2 shrink-0 rounded-full" style={{ background: pipelineColor(pipeline.id) }} />
                <div className="min-w-0 flex-1 text-[13.5px]">
                  <div className="text-ink">
                    <RecLink r={pipeline} className="font-medium hover:underline" /> <span className="text-ink-3">snapshot</span>{" "}
                    <span className="font-mono text-[12px] text-ink-2">{snap.commit.slice(0, 7)}</span>
                  </div>
                  <div className="mt-0.5 truncate text-[12.5px] text-ink-3">
                    {activityWords(snap, changed.map((c) => c.name), snap === pipeline.snapshots?.[pipeline.snapshots.length - 1])}
                  </div>
                </div>
                <span className="tnum shrink-0 text-[12px] text-ink-3" title={fmtDateTime(snap.made_at)}>
                  {ago(snap.made_at)}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      </section>

      <section>
        <SectionTitle>Pipelines</SectionTitle>
        <PipelineGrid />
      </section>
    </>
  );
}

/** Every pipeline as a card: what it is, what it holds, what it reads, and its newest snapshot. */
export function PipelineGrid() {
  return (
    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
      {pipelines.map((p) => {
        const a = assetsOf(p);
        const count = (k: string) => a.filter((r) => r.kind === k).length;
        const parts = [
          [count("Chart"), "chart"],
          [count("Dataframe"), "dataset"],
          [count("Table"), "table"],
          [count("Claim"), "claim"],
          [count("Model"), "model"],
          [count("Notebook"), "notebook"],
        ].filter(([n]) => n) as [number, string][];
        return (
          <RecLink key={p.id} r={p} className="group block h-full min-w-0">
            <Card className="relative flex h-full flex-col overflow-hidden p-5 transition group-hover:border-line-strong">
              <span className="absolute inset-y-0 left-0 w-[3px]" style={{ background: pipelineColor(p.id) }} />
              <div className="flex items-start justify-between gap-4">
                <div className="min-w-0">
                  <h3 className="text-[16px] font-semibold tracking-tight text-ink [overflow-wrap:anywhere]">{p.name}</h3>
                  <p className="mt-1 line-clamp-3 text-[13.5px] text-ink-3 [overflow-wrap:anywhere]" title={p.description}>{p.description}</p>
                </div>
                <ArrowRight className="mt-1 size-4 shrink-0 text-ink-3 transition group-hover:translate-x-0.5 group-hover:text-ink" />
              </div>
              <div className="tnum mt-auto flex pt-4 flex-wrap gap-x-4 gap-y-1 text-[12.5px] text-ink-3">
                <span className="text-ink-2">{parts.map(([n, w]) => `${n} ${w}${n > 1 ? "s" : ""}`).join(" · ")}</span>
                {(p.dependencies ?? []).map((d: any) => (
                  <span key={d.id}>reads {byId.get(d.id)?.name ?? d.id}</span>
                ))}
                <span>snapshot {ago(p.snapshots?.[0]?.made_at)}</span>
              </div>
            </Card>
          </RecLink>
        );
      })}
    </div>
  );
}
