import { own } from "../own";
import { fmtScore } from "../claimValues";
import { hasLineage } from "../lineageScale";
import { claimsAndTablesLead, counted } from "../text";
import { ArrowLeft, ArrowRight, BookOpen, Cpu, Database, ExternalLink, FileText, FolderOpen, GitBranch, Layers, Quote, Table2, Terminal } from "lucide-react";
import { Link, useNavigate, useSearch } from "@tanstack/react-router";
import { useEffect, useRef, useState } from "react";
import { ago, assetsOf, byId, byKey, fmtBytes, fmtDate, fmtDateTime, fmtInt, goneOf, linkOf, pipelineColor, records, site, tableMeta, type Rec } from "../data";
import { Markdown } from "../components/Myst";
import { ChartCard, Lineage, Snapshots } from "../components/parts";
import { ReviewBadge, ReviewTimeline, StandingLine } from "../components/Reviews";
import { Upstream } from "../components/Upstream";
import { Words } from "../components/Words";
import { navOf, SiteNav } from "../components/SiteNav";
import { groupOf, navOrder, pageTitle } from "../sitePages";
import { pinWords, standingSaid } from "../snapshotWords";
import { Card, CodeBlock, Crumbs, cx, Empty, KV, PageHeader, RecLink, SectionTitle, Tabs, Tag, usePaged } from "../components/ui";

function AssetRow({ r, icon: Icon, meta }: { r: Rec; icon: any; meta?: string }) {
  return (
    <RecLink r={r} className="group flex items-center gap-4 px-4 py-3.5 transition hover:bg-surface-2">
      <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-line bg-surface-2">
        <Icon className="size-4 text-ink-2" strokeWidth={1.8} />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="truncate text-[14px] font-medium text-ink">{r.name}</span>
          {/* as the lists of claims and of tables say it */}
          {(r.kind === "Claim" || r.kind === "Table") && <ReviewBadge r={r} row />}
        </span>
        <span className="block truncate text-[12.5px] text-ink-3">{r.description && <Words text={r.description} />}</span>
      </span>
      {meta && <span className="tnum hidden shrink-0 text-[12.5px] text-ink-3 sm:block">{meta}</span>}
    </RecLink>
  );
}

const KIND_LABEL: Record<string, string> = { Note: "Notes", Dataframe: "Data", Chart: "Charts", Claim: "Claims", File: "Files", Model: "Models", Notebook: "Notebooks", Table: "Tables" };

export { pageTitle };

/** One of the pipeline's site pages: where it is in the page list, its text, and the pages before and after it there. */
function SitePage({ p, page }: { p: Rec; page: string }) {
  const groups = navOf(p);
  const order = navOrder(groups);
  const at = order.indexOf(page);
  const before = at > 0 ? order[at - 1] : undefined;
  const after = at >= 0 && at < order.length - 1 ? order[at + 1] : undefined;
  const caption = groupOf(groups, page)?.caption;
  const step = (to: string, dir: "prev" | "next") => (
    <Link
      to="/p/$pipe"
      params={{ pipe: p.key }}
      search={{ tab: `page:${to}` } as any}
      className={cx(
        "group flex min-w-0 flex-1 flex-col gap-0.5 rounded-xl border border-line bg-surface px-4 py-3 shadow-card transition hover:border-line-strong",
        dir === "next" && "items-end text-right",
      )}
    >
      <span className="inline-flex items-center gap-1 text-[12px] text-ink-3">
        {dir === "prev" ? <><ArrowLeft className="size-3" /> Previous</> : <>Next <ArrowRight className="size-3" /></>}
      </span>
      <span className="max-w-full truncate text-[14px] font-medium text-ink">{pageTitle(to, own(p.pages, to))}</span>
    </Link>
  );
  return (
    <>
      <div className="mb-5 flex flex-wrap items-center gap-1.5 text-[12.5px] text-ink-3">
        <Link to="/p/$pipe" params={{ pipe: p.key }} search={{ tab: "pages" } as any} className="hover:text-ink">
          Pages
        </Link>
        {caption && (
          <>
            <span aria-hidden>/</span>
            <span>{caption}</span>
          </>
        )}
        {at < 0 && <span className="ml-1 rounded bg-surface-2 px-1.5 py-0.5 text-[11.5px]" title="index_toc.md does not list this page: it is reached by a link">not in the page list</span>}
      </div>
      <Markdown key={page} text={own<string>(p.pages, page) ?? ""} links={own<Record<string, string>>(p.page_links, page)} cbLinks={own(p.page_cb_links, page)} cbEmbeds={own(p.page_cb_embeds, page)} pipe={p.key} page={page} pages={p.pages} tocChildren={p.toc_children} notebooks={p.site_notebooks} />
      {(before || after) && (
        <nav className="mt-12 flex gap-3 border-t border-line pt-6" aria-label="Pages">
          {before ? step(before, "prev") : <span className="flex-1" />}
          {after ? step(after, "next") : <span className="flex-1" />}
        </nav>
      )}
    </>
  );
}

export function PipelinePage({ pipe, home = false }: { pipe: string; home?: boolean }) {
  const p = byKey.get(pipe);
  // The tab is the URL's (?tab=…): a write-up's link to one of the pipeline's site pages opens it, and Back returns
  const asked = (useSearch({ strict: false }) as { tab?: unknown }).tab;
  const navigate = useNavigate();
  // a list of only notebooks (index_toc.md naming no page) still has its Pages tab
  const hasPages = Object.keys(p?.pages ?? {}).length > 0 || (p ? navOf(p).some((g) => g.items.length > 0) : false);
  const known = (t: unknown): t is string =>
    typeof t === "string" &&
    (["overview", "readme", "snapshots"].includes(t) || (t === "pages" && hasPages) || (t.startsWith("page:") && typeof own(p?.pages, t.slice(5)) === "string"));
  const tab = known(asked) ? asked : "overview";
  const setTab = (t: string, resetScroll = true) => navigate({ to: ".", search: (s: any) => ({ ...s, at: undefined, tab: t === "overview" ? undefined : t }), resetScroll } as any);
  // the shell scrolls to the top on a new route; a page opened from another is a new tab of this one
  useEffect(() => {
    if (tab.startsWith("page:") && !/[?&]at=/.test(window.location.hash)) window.scrollTo({ top: 0 });
  }, [tab]);
  // A count under the title that was clicked, of this pipeline: the lists of claims and of tables then have those it counts
  const [picked, setPicked] = useState<{ pipe: string; said: string }>();
  const only = picked?.pipe === pipe ? picked.said : undefined;
  const inList = (r: Rec) => !only || standingSaid(r.review) === only;
  const toList = useRef(false);
  useEffect(() => {
    const list = toList.current && document.querySelector("[data-only]");
    if (!list) return; // once the overview is drawn, with that list
    toList.current = false;
    list.scrollIntoView({ block: "start" });
  });
  const claimPages = usePaged(p ? assetsOf(p).filter((r) => r.kind === "Claim" && inList(r)) : [], 10, `${pipe} ${only ?? ""}`);
  if (!p) return <Empty>No pipeline is called “{pipe}”.</Empty>;
  const a = assetsOf(p);
  const gone = goneOf(p);
  const byKind = new Map<string, Rec[]>();
  for (const r of a) {
    const k: string = r.kind === "Notebook" ? "Note" : r.kind;
    if (k === "Series" || k === "Review") continue;
    const list = byKind.get(k) ?? [];
    list.push(r);
    byKind.set(k, list);
  }
  const kindLabel = (k: string) => KIND_LABEL[k] ?? k;
  const pinnedOrder = new Map<string, number>([["Note", 0], ["Dataframe", 1]]);
  const orderedKinds = [...byKind.keys()].sort((ka, kb) => {
    const pa = pinnedOrder.get(ka);
    const pb = pinnedOrder.get(kb);
    if (pa != null || pb != null) return (pa ?? 999) - (pb ?? 999);
    return kindLabel(ka).localeCompare(kindLabel(kb));
  });
  // the newest snapshot whose own site the catalog built: its notebooks, write-ups and the pipeline's pages
  const fullSite = p.snapshots?.[0]?.href as string | undefined; // only the newest: an older one would be a different version
  const readers = site.records.filter((r) => r.kind === "Pipeline" && (r.dependencies ?? []).some((d: any) => d.id === p.id));
  // What a reader of its numbers asks first: how the reviews of its claims and tables stand
  const checked = a.filter((r) => r.kind === "Claim" || r.kind === "Table");
  const claimsAndTables: [number, number] = [checked.filter((r) => r.kind === "Claim").length, checked.filter((r) => r.kind === "Table").length];
  const toStanding = (_state: string, said: string) => {
    toList.current = true;
    setPicked({ pipe, said });
    if (tab !== "overview") setTab("overview", false); // the router would go back to the top after the list is in view
  };
  /** Beside a list's title: how many it has, and where a count was clicked, of how many, with the way back to all. */
  const howMany = (shown: number, all: number) =>
    only ? (
      <span data-only="" className="scroll-mt-20">
        {shown} of {all} {only}{" "}
        <button type="button" onClick={() => setPicked(undefined)} className="ml-1 rounded-sm text-ink-2 underline decoration-line-strong underline-offset-2 hover:text-ink">
          Show all
        </button>
      </span>
    ) : (
      `${all}`
    );

  return (
    <>
      {!home && <Crumbs items={[{ label: "Overview", to: "/" }, { label: "Pipelines" }, { label: p.name }]} />}
      <PageHeader
        eyebrow={
          <span className="inline-flex min-w-0 items-center gap-2 text-[13px] font-medium text-ink-2">
            <span className="size-2.5 shrink-0 rounded-full" style={{ background: pipelineColor(p.id) }} />
            Pipeline <span className="min-w-0 font-mono text-[12px] text-ink-3 [overflow-wrap:anywhere]">{p.id}</span>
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
        <StandingLine standings={checked.map((r) => r.review)} lead={() => claimsAndTablesLead(...claimsAndTables)} to={toStanding} />
      </PageHeader>

      <Tabs
        value={tab.startsWith("page:") ? "pages" : tab}
        onChange={(t) => setTab(t)}
        tabs={[
          { id: "overview", label: "Overview" },
          { id: "readme", label: "README" },
          ...(hasPages ? [{ id: "pages", label: "Pages", count: navOrder(navOf(p)).length || undefined }] : []),
          { id: "snapshots", label: "Snapshots", count: p.snapshots?.length },
        ]}
      />

      <div className="grid grid-cols-[minmax(0,1fr)] gap-10 xl:grid-cols-[minmax(0,1fr)_300px]">
        <div className="min-w-0">
          {tab === "overview" && (
            <div className="space-y-12">
              {/* what index_toc.md says beside its toctrees: the front page's text, as on the Sphinx site */}
              {p.front_text && <Markdown text={p.front_text} links={p.front_links} cbLinks={p.front_cb_links} cbEmbeds={p.front_cb_embeds} pipe={p.key} page="index_toc.md" pages={p.pages} tocChildren={p.toc_children} notebooks={p.site_notebooks} />}
              {!orderedKinds.length && !p.front_text && <Empty>This pipeline declares no data, charts or other assets yet.</Empty>}
              {orderedKinds.map((kind) => {
                const all = byKind.get(kind) ?? [];
                const list = kind === "Claim" || kind === "Table" ? all.filter(inList) : all;
                if (!list.length) return null;
                if (kind === "Chart") {
                  return (
                    <section key={kind}>
                      <SectionTitle aside={`${list.length}`}>{kindLabel(kind)}</SectionTitle>
                      <div className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-3">
                        {list.map((c) => (
                          <ChartCard key={c.id} r={c} showPipeline={false} />
                        ))}
                      </div>
                    </section>
                  );
                }
                if (kind === "Claim") {
                  return (
                    <section key={kind} data-kind-list={kind}>
                      <SectionTitle aside={howMany(list.length, all.length)}>{kindLabel(kind)}</SectionTitle>
                      <Card className="divide-y divide-line overflow-hidden">
                        {claimPages.shown.map((c) => {
                          const meta = c.table
                            ? `${fmtInt(c.table.row_count ?? c.table.rows.length)} rows`
                            : c.values && Object.keys(c.values).length
                              ? counted(Object.keys(c.values).length, "value")
                              : "words only";
                          return <AssetRow key={c.id} r={c} icon={Quote} meta={meta} />;
                        })}
                      </Card>
                      {claimPages.pager}
                    </section>
                  );
                }
                const rowSpec = (r: Rec): [any, string | undefined] => {
                  if (kind === "Note") {
                    if (r.kind === "Notebook" || r.format === "notebook") {
                      return [BookOpen, "Notebook"];
                    }
                    return [FileText, r.links_out?.length ? counted(r.links_out.length, "link") : undefined];
                  }
                  if (kind === "Dataframe") return [Database, r.row_count != null ? `${fmtInt(r.row_count)} rows × ${r.column_count ?? r.columns?.length}` : r.location?.kind];
                  if (kind === "Table") return [Table2, tableMeta(r)];
                  if (kind === "File") return [FolderOpen, r.file_count != null ? counted(r.file_count, "file") : r.size_bytes != null ? fmtBytes(r.size_bytes) : undefined];
                  if (kind === "Model") return [Cpu, r.metrics?.rmse != null ? `RMSE ${fmtScore(r.metrics.rmse)}` : undefined];
                  if (kind === "Notebook") return [BookOpen, r.cell_count ? `${r.cell_count} cells` : undefined];
                  return [Layers, r.location?.kind];
                };
                return (
                  <section key={kind} data-kind-list={kind}>
                    <SectionTitle aside={kind === "Table" ? howMany(list.length, all.length) : `${list.length}`}>{kindLabel(kind)}</SectionTitle>
                    <Card className="divide-y divide-line overflow-hidden">
                      {list.map((r) => {
                        const [icon, meta] = rowSpec(r);
                        return <AssetRow key={r.id} r={r} icon={icon} meta={meta} />;
                      })}
                    </Card>
                  </section>
                );
              })}
              <ReviewTimeline reviews={p.reviews} />
            </div>
          )}
          {tab === "readme" && (p.docs_text ? <Markdown text={p.docs_text} links={p.docs_links} cbLinks={p.cb_links} cbEmbeds={p.cb_embeds} pipe={p.key} /> : <Empty>This pipeline has no README.</Empty>)}
          {tab === "pages" && (
            <Card className="p-5">
              <SiteNav p={p} />
              {!navOf(p).some((g) => g.items.length > 0) && <p className="text-[14px] text-ink-3">index_toc.md lists none of this pipeline's pages; each is reached by a link.</p>}
            </Card>
          )}
          {tab.startsWith("page:") && <SitePage key={tab} p={p} page={tab.slice(5)} />}
          {tab === "snapshots" && (
            <>
              <Snapshots snaps={p.snapshots} of={p} />
              {gone.length > 0 && (
                <section className="mt-10">
                  <SectionTitle>No longer made</SectionTitle>
                  <ul className="space-y-1.5 text-[13.5px]">
                    {gone.map((r) => {
                      const loc = linkOf(r);
                      return (
                        <li key={r.id}>
                          <Link to={loc.to as any} params={loc.params as any} className="text-accent hover:underline">
                            {r.name}
                          </Link>{" "}
                          <span className="text-ink-3">{r.kind.toLowerCase()}</span>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              )}
            </>
          )}
        </div>

        <aside className="space-y-8">
          {p.scripts?.build && (
            <Card className="p-4">
              <div className="mb-2 flex items-center gap-2 text-[12.5px] font-medium text-ink-3">
                <Terminal className="size-3.5" /> Build it
              </div>
              <CodeBlock code={`chartbook run`} lang="bash" />
              <p className="mt-2 text-[12px] leading-relaxed text-ink-3">
                Runs <code className="break-all font-mono text-ink-2">{p.scripts.build}</code>, after pinning what this pipeline reads.
              </p>
            </Card>
          )}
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
                      {up ? <RecLink r={up} className="font-medium text-ink hover:underline" /> : <Upstream id={d.id} />}
                      {pinWords(d.location) && <div className="mt-1 font-mono text-[11.5px] text-ink-3">{pinWords(d.location)}</div>}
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

      {/* below both columns: a drawing of several steps needs the page's whole width */}
      {tab === "overview" && hasLineage(records, p.id, site.mode === "catalog") && (
        <section className="mt-12">
          <SectionTitle>Lineage</SectionTitle>
          <Card className="p-5">
            <Lineage only={p.id} key={p.id} />
          </Card>
        </section>
      )}
    </>
  );
}
