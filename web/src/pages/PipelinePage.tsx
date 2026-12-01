import { BookOpen, Cpu, Database, ExternalLink, GitBranch, Terminal } from "lucide-react";
import { useNavigate, useSearch } from "@tanstack/react-router";
import { ago, assetsOf, byId, byKey, fmtDate, fmtDateTime, fmtInt, pipelineColor, site, type Rec } from "../data";
import { Markdown } from "../components/Myst";
import { ChartCard, Lineage, Snapshots } from "../components/parts";
import { Card, CodeBlock, Crumbs, Empty, KV, PageHeader, RecLink, SectionTitle, Tabs, Tag } from "../components/ui";

function AssetRow({ r, icon: Icon, meta }: { r: Rec; icon: any; meta?: string }) {
  return (
    <RecLink r={r} className="group flex items-center gap-4 px-4 py-3.5 transition hover:bg-surface-2">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-line bg-surface-2">
        <Icon className="size-4 text-ink-2" strokeWidth={1.8} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-[14px] font-medium text-ink">{r.name}</span>
        <span className="block truncate text-[12.5px] text-ink-3">{r.description}</span>
      </span>
      {meta && <span className="tnum hidden shrink-0 text-[12.5px] text-ink-3 sm:block">{meta}</span>}
    </RecLink>
  );
}

/** A site page's tab: its first heading, or its file's name. */
export function pageTitle(path: string, text: string) {
  const heading = /^#\s+(.+)$/m.exec(text ?? "")?.[1];
  return (heading ?? path.split("/").pop()!.replace(/\.md$/, "").replace(/[-_]/g, " ")).replace(/[*_`]/g, "").slice(0, 40);
}

export function PipelinePage({ pipe, home = false }: { pipe: string; home?: boolean }) {
  const p = byKey.get(pipe);
  // The tab is the URL's (?tab=…): a write-up's link to one of the pipeline's site pages opens it, and Back returns
  const asked = (useSearch({ strict: false }) as { tab?: unknown }).tab;
  const navigate = useNavigate();
  const known = (t: unknown): t is string =>
    typeof t === "string" && (["overview", "readme", "snapshots"].includes(t) || (t.startsWith("page:") && typeof p?.pages?.[t.slice(5)] === "string"));
  const tab = known(asked) ? asked : "overview";
  const setTab = (t: string) => navigate({ to: ".", search: (s: any) => ({ ...s, tab: t === "overview" ? undefined : t }) } as any);
  if (!p) return <Empty>No pipeline is called “{pipe}”.</Empty>;
  const a = assetsOf(p);
  const of = (k: string) => a.filter((r) => r.kind === k);
  // the newest snapshot whose own site the catalog built: its notebooks, write-ups and the pipeline's pages
  const fullSite = p.snapshots?.[0]?.href as string | undefined; // only the newest: an older one would be a different version
  const charts = of("Chart");
  const data = of("Dataframe");
  const models = of("Model");
  const nbs = of("Notebook");
  const readers = site.records.filter((r) => r.kind === "Pipeline" && (r.dependencies ?? []).some((d: any) => d.id === p.id));

  return (
    <>
      {!home && <Crumbs items={[{ label: "Overview", to: "/" }, { label: "Pipelines" }, { label: p.name }]} />}
      <PageHeader
        eyebrow={
          <span className="inline-flex items-center gap-2 text-[13px] font-medium text-ink-2">
            <span className="size-2.5 rounded-full" style={{ background: pipelineColor(p.id) }} />
            Pipeline <span className="font-mono text-[12px] text-ink-3">{p.id}</span>
          </span>
        }
        title={p.name}
        description={p.description !== p.name ? p.description : undefined}
        aside={
          (p.repo_url || fullSite) && (
            <div className="flex flex-wrap gap-2">
              {fullSite && (
                <a href={fullSite} title="The newest snapshot's own site: its notebooks, write-ups and pages" className="inline-flex items-center gap-2 rounded-lg border border-line bg-surface px-3.5 py-2 text-[13.5px] font-medium text-ink shadow-card hover:border-line-strong">
                  <BookOpen className="size-4" /> Full site
                </a>
              )}
              {p.repo_url && (
                <a href={p.repo_url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-2 rounded-lg border border-line bg-surface px-3.5 py-2 text-[13.5px] font-medium text-ink shadow-card hover:border-line-strong">
                  <GitBranch className="size-4" /> Repository <ExternalLink className="size-3.5 text-ink-3" />
                </a>
              )}
            </div>
          )
        }
      >
        {(p.os_compatibility ?? []).map((o: string) => (
          <Tag key={o}>{o}</Tag>
        ))}
      </PageHeader>

      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { id: "overview", label: "Overview" },
          { id: "readme", label: "README" },
          ...Object.keys(p.pages ?? {}).map((path) => ({ id: `page:${path}`, label: pageTitle(path, p.pages[path]) })),
          { id: "snapshots", label: "Snapshots", count: p.snapshots?.length },
        ]}
      />

      <div className="grid gap-10 xl:grid-cols-[minmax(0,1fr)_300px]">
        <div className="min-w-0">
          {tab === "overview" && (
            <div className="space-y-12">
              {charts.length > 0 && (
                <section>
                  <SectionTitle aside={`${charts.length}`}>Charts</SectionTitle>
                  <div className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-3">
                    {charts.map((c) => (
                      <ChartCard key={c.id} r={c} showPipeline={false} />
                    ))}
                  </div>
                </section>
              )}
              {data.length > 0 && (
                <section>
                  <SectionTitle aside={`${data.length}`}>Data</SectionTitle>
                  <Card className="divide-y divide-line overflow-hidden">
                    {data.map((d) => (
                      <AssetRow key={d.id} r={d} icon={Database} meta={d.row_count != null ? `${fmtInt(d.row_count)} rows × ${d.column_count ?? d.columns?.length}` : d.location?.kind} />
                    ))}
                  </Card>
                </section>
              )}
              {models.length > 0 && (
                <section>
                  <SectionTitle aside={`${models.length}`}>Models</SectionTitle>
                  <Card className="divide-y divide-line overflow-hidden">
                    {models.map((m) => (
                      <AssetRow key={m.id} r={m} icon={Cpu} meta={m.metrics?.rmse != null ? `RMSE ${m.metrics.rmse.toFixed(3)}` : undefined} />
                    ))}
                  </Card>
                </section>
              )}
              {nbs.length > 0 && (
                <section>
                  <SectionTitle aside={`${nbs.length}`}>Notebooks</SectionTitle>
                  <Card className="divide-y divide-line overflow-hidden">
                    {nbs.map((n) => (
                      <AssetRow key={n.id} r={n} icon={BookOpen} meta={n.cell_count ? `${n.cell_count} cells` : undefined} />
                    ))}
                  </Card>
                </section>
              )}
              <section>
                <SectionTitle>Lineage</SectionTitle>
                <Card className="p-5">
                  <Lineage only={p.id} key={p.id} />
                </Card>
              </section>
            </div>
          )}
          {tab === "readme" && (p.docs_text ? <Markdown text={p.docs_text} links={p.docs_links} pipe={p.key} /> : <Empty>This pipeline has no README.</Empty>)}
          {tab.startsWith("page:") && <Markdown key={tab} text={p.pages[tab.slice(5)]} links={p.page_links?.[tab.slice(5)]} pipe={p.key} />}
          {tab === "snapshots" && <Snapshots snaps={p.snapshots} />}
        </div>

        <aside className="space-y-8">
          <Card className="p-4">
            <div className="mb-2 flex items-center gap-2 text-[12.5px] font-medium text-ink-3">
              <Terminal className="size-3.5" /> Build it
            </div>
            <CodeBlock code={`chartbook run`} lang="bash" />
            <p className="mt-2 text-[12px] leading-relaxed text-ink-3">
              Runs <code className="font-mono text-ink-2">{p.scripts?.build ?? "the build"}</code>, after pinning what this pipeline reads.
            </p>
          </Card>
          <div>
            <SectionTitle>Details</SectionTitle>
            <KV
              rows={[
                ["Maintainer", p.maintainer],
                ["Contributors", (p.contributors ?? []).join(", ")],
                ["Code changed", p.code_changed_at && <span title={fmtDateTime(p.code_changed_at)}>{fmtDate(p.code_changed_at)}</span>],
                ["Newest snapshot", p.snapshots?.[0] && <span title={fmtDateTime(p.snapshots[0].made_at)}>{ago(p.snapshots[0].made_at)}</span>],
              ]}
            />
          </div>
          {(p.dependencies?.length > 0 || readers.length > 0) && (
            <div>
              <SectionTitle>Connections</SectionTitle>
              <ul className="space-y-2 text-[13.5px]">
                {(p.dependencies ?? []).map((d: any) => {
                  const up = byId.get(d.id);
                  return (
                    <li key={d.id} className="rounded-lg border border-line bg-surface p-3">
                      <div className="text-[12px] text-ink-3">Reads from</div>
                      {up ? <RecLink r={up} className="font-medium text-ink hover:underline" /> : <span className="font-mono">{d.id}</span>}
                      <div className="mt-1 font-mono text-[11.5px] text-ink-3">pinned at {d.location?.commit?.slice(0, 7)}</div>
                    </li>
                  );
                })}
                {readers.map((r) => (
                  <li key={r.id} className="rounded-lg border border-line bg-surface p-3">
                    <div className="text-[12px] text-ink-3">Read by</div>
                    <RecLink r={r} className="font-medium text-ink hover:underline" />
                  </li>
                ))}
              </ul>
            </div>
          )}
        </aside>
      </div>
    </>
  );
}
