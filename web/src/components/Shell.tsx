import { kindUnderName, paramText, safeDecode } from "../text";
import { sectionOf, writeUps } from "../sections";
import { Link, Outlet, useNavigate, useRouter, useRouterState } from "@tanstack/react-router";
import { ArrowUpRight, BookOpen, Boxes, ChartLine, ClipboardCheck, Cpu, Database, FolderOpen, Layers, Menu, Moon, Network, Quote, Search, Sun, Table2, Workflow, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ago, charts, claims, dataframes, earlierCommit, fileAssets, hasPolicy, notes, tables, models, newestSnapshot, notebooks, pipelineColor, pipelineOf, pipelines, records, site, siteName } from "../data";
import { collectionSearchRecords } from "../noteCollections";
import { advancedSearch, type Found } from "../search";
import { withoutFormulas } from "../text";
import { ColumnFound, SnippetFound, linkOfFound } from "./FoundLine";
import { setTheme, useTheme } from "../theme";
import { navOf, SiteNav } from "./SiteNav";
import { cx } from "./ui";

const KIND_ICON: Record<string, any> = { Chart: ChartLine, Dataframe: Database, Model: Cpu, Notebook: BookOpen, Note: BookOpen, NoteCollection: Layers, Pipeline: Boxes, File: FolderOpen, Claim: Quote, Table: Table2 };

function NavItem({ to, icon: Icon, label, count, exact }: { to: string; icon: any; label: string; count?: number; exact?: boolean }) {
  return (
    <Link
      to={to as any}
      activeOptions={{ exact }}
      className="group flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-[13.5px] font-medium text-ink-2 transition hover:bg-surface-2 hover:text-ink data-[status=active]:bg-surface-2 data-[status=active]:text-ink"
    >
      <Icon className="size-[15px] text-ink-3 group-data-[status=active]:text-ink" strokeWidth={1.8} />
      <span className="flex-1">{label}</span>
      {count != null && <span className="tnum text-[12px] text-ink-3">{count}</span>}
    </Link>
  );
}

function Logo() {
  // The manifest's logo, as a picture: an SVG in <img> runs no script
  if (site.brand?.logo) return <img src={site.brand.logo} alt="" className="size-[22px] shrink-0 object-contain" />;
  return (
    <svg viewBox="0 0 24 24" className="size-[22px] shrink-0" aria-hidden>
      <rect x="1" y="1" width="22" height="22" rx="6" fill="var(--ink)" />
      <path d="M6 15.5 9.5 11l3 2.5L18 7" fill="none" stroke="var(--bg)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

/**
 * The open pipeline's own pages, as its index_toc.md lists them: on a pipeline's site always, in a
 * catalog while one of the pipeline's pages is open. The page list a Sphinx site keeps in its sidebar.
 */
function PagesOfPipeline() {
  const location = useRouterState({ select: (s) => s.location });
  const key = /^\/p\/([^/]+)/.exec(location.pathname)?.[1];
  const p = site.mode === "catalog" ? (key ? pipelines.find((r) => r.key === safeDecode(key)) : undefined) : pipelines[0];
  if (!p || !navOf(p).length) return null;
  const tab = (location.search as { tab?: unknown }).tab;
  const current = typeof tab === "string" && tab.startsWith("page:") ? tab.slice(5) : undefined;
  return (
    <div className="mt-6 border-t border-line px-1 pt-5">
      <div className="mb-2 flex items-baseline justify-between px-2">
        <Link to="/p/$pipe" params={{ pipe: p.key }} search={{ tab: "pages" } as any} className="text-[11.5px] font-semibold uppercase tracking-wide text-ink-3 hover:text-ink">
          Pages
        </Link>
        {site.mode === "catalog" && <span className="min-w-0 truncate pl-2 text-[11.5px] text-ink-3">{p.name}</span>}
      </div>
      <SiteNav p={p} current={current} dense />
    </div>
  );
}

function Sidebar({ onSearch }: { onSearch: () => void }) {
  const theme = useTheme();
  const catalog = site.mode === "catalog";
  const only = pipelines[0];
  const kind = kindUnderName(siteName, catalog ? "Catalog" : "Pipeline");
  return (
    <div className="flex h-full flex-col">
      <Link to="/" className="flex items-center gap-2.5 pl-3 pr-10 pb-5 pt-1 lg:pr-3">
        <Logo />
        <div className="min-w-0">
          <div className="truncate text-[14.5px] font-semibold tracking-tight text-ink">{siteName}</div>
          {kind && <div className="text-[11.5px] text-ink-3">{kind}</div>}
        </div>
      </Link>

      {!catalog && site.catalog_url && /^https?:\/\//i.test(site.catalog_url) && (
        <a
          href={site.catalog_url}
          className="mx-1 mb-3 flex items-center gap-2 rounded-lg px-2.5 py-1.5 text-[12px] font-medium text-ink-3 transition hover:bg-surface-2 hover:text-ink"
        >
          <Boxes className="size-3.5" strokeWidth={1.8} />
          <span className="flex-1 truncate">Back to catalog</span>
          <ArrowUpRight className="size-3 opacity-70" />
        </a>
      )}

      <button
        onClick={onSearch}
        className="mx-1 mb-5 flex items-center gap-2 rounded-lg border border-line bg-surface px-2.5 py-[7px] text-left text-[13px] text-ink-3 shadow-card transition hover:border-line-strong"
      >
        <Search className="size-3.5" />
        <span className="flex-1">Search</span>
        <kbd className="rounded border border-line bg-surface-2 px-1.5 font-sans text-[10.5px] font-medium">⌘K</kbd>
      </button>

      <nav className="flex flex-col gap-0.5 px-1">
        <NavItem to="/" icon={catalog ? Boxes : BookOpen} label={catalog ? "Overview" : only?.name ?? "Overview"} exact />
        {charts.length > 0 && <NavItem to="/charts" icon={ChartLine} label="Charts" count={charts.length} />}
        {dataframes.length > 0 && <NavItem to="/data" icon={Database} label="Data" count={dataframes.length} />}
        {notes.length + notebooks.length > 0 && <NavItem to="/notes" icon={BookOpen} label="Notes" count={notes.length + notebooks.length} />}
        {tables.length > 0 && <NavItem to="/tables" icon={Table2} label="Tables" count={tables.length} />}
        {claims.length > 0 && <NavItem to="/claims" icon={Quote} label="Claims" count={claims.length} />}
        {models.length > 0 && <NavItem to="/models" icon={Cpu} label="Models" count={models.length} />}
        {fileAssets.length > 0 && <NavItem to="/files" icon={FolderOpen} label="Files" count={fileAssets.length} />}
        {catalog && <NavItem to="/pipelines" icon={Workflow} label="Pipelines" count={pipelines.length} />}
        <NavItem to="/lineage" icon={Network} label="Lineage" />
        <NavItem to="/search" icon={Search} label="Advanced search" />
        {site.diagnostics && (
          <NavItem to="/diagnostics" icon={ClipboardCheck} label="Diagnostics" count={(hasPolicy && site.diagnostics.rows.filter((r) => r.missing.length).length) || undefined} />
        )}
      </nav>

      <PagesOfPipeline />

      <div className="mt-auto flex items-center justify-between gap-2 border-t border-line px-3 pt-4 text-[11.5px] text-ink-3">
        <div className="leading-snug">
          <div>
            ChartBook <span className="tnum">{site.generator.version}</span>
          </div>
          {newestSnapshot ? <div title={newestSnapshot}>Snapshot {ago(newestSnapshot)}</div> : <div title={site.generated_at}>Built {ago(site.generated_at)}</div>}
        </div>
        <button
          aria-label="Toggle theme"
          onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          className="rounded-lg border border-line bg-surface p-2 text-ink-2 shadow-card hover:text-ink"
        >
          {theme === "dark" ? <Sun className="size-3.5" /> : <Moon className="size-3.5" />}
        </button>
      </div>
    </div>
  );
}

// ---- search: src/search.ts ----------------------------------------------------

function Palette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState<string | null>(null);
  const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const searchable = useMemo(
    () => [...records.filter((r) => r.kind !== "Catalog"), ...collectionSearchRecords([...notes, ...notebooks])],
    [],
  );
  const kinds = useMemo(() => {
    const order = ["Chart", "Dataframe", "NoteCollection", "Note", "Table", "Claim", "Model", "Notebook", "File", "Pipeline"];
    const present = new Set(searchable.map((r) => r.kind));
    return [...present].sort((a, b) => {
      const ia = order.indexOf(a);
      const ib = order.indexOf(b);
      if (ia !== -1 && ib !== -1) return ia - ib;
      if (ia !== -1) return -1;
      if (ib !== -1) return 1;
      return a.localeCompare(b);
    });
  }, [searchable]);
  const items = useMemo(() => {
    const s = q.trim();
    if (!s && !kind) return searchable.filter((r) => r.kind === "Chart" || r.kind === "Pipeline").slice(0, 9);
    return advancedSearch(searchable, {
      query: s,
      kinds: kind ? new Set([kind]) : undefined,
    }).items.slice(0, 12);
  }, [searchable, q, kind]);

  useEffect(() => {
    if (open) {
      setQ("");
      setKind(null);
      setI(0);
      const before = document.activeElement as HTMLElement | null;
      setTimeout(() => input.current?.focus(), 0);
      return () => {
        if (before?.isConnected) before.focus(); // the button it was opened from, or where the reader was
      };
    }
  }, [open]);
  useEffect(() => setI(0), [q, kind]);

  if (!open) return null;
  const go = (r: Found) => {
    const l = linkOfFound(r);
    navigate({ to: l.to as any, params: l.params as any, search: l.search as any });
    onClose();
  };
  const goAdvanced = () => {
    navigate({
      to: "/search" as any,
      search: { q: q.trim() || undefined, kind: kind || undefined } as any,
    });
    onClose();
  };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/25 px-4 pt-[12vh] backdrop-blur-[2px]" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Search"
        className="animate-in w-full max-w-xl overflow-hidden rounded-2xl border border-line bg-surface shadow-pop"
        onMouseDown={(e) => e.stopPropagation()}
        onKeyDown={(e) => {
          if (e.key === "Escape") onClose();
          if (e.key !== "Tab") return;
          // Tab goes round inside the box, and not to the page behind it
          const stops = [...e.currentTarget.querySelectorAll<HTMLElement>("input, button, a[href]")];
          const [first, last] = [stops[0], stops[stops.length - 1]];
          if (document.activeElement !== (e.shiftKey ? first : last)) return;
          e.preventDefault();
          (e.shiftKey ? last : first)?.focus();
        }}
      >
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search className="size-4 text-ink-3" />
          <input
            ref={input}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") (e.preventDefault(), setI((v) => Math.min(v + 1, items.length - 1)));
              if (e.key === "ArrowUp") (e.preventDefault(), setI((v) => Math.max(v - 1, 0)));
              // not left to the button that has the focus again once this closes: the same key press opened it anew
              if (e.key === "Enter" && items[i]) (e.preventDefault(), go(items[i]));
            }}
            placeholder="Search charts, data, models, pipelines and what they say…"
            className="h-12 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-ink-3"
          />
          <kbd className="rounded border border-line bg-surface-2 px-1.5 text-[10.5px] text-ink-3">esc</kbd>
        </div>
        <div className="flex flex-wrap items-center gap-1 border-b border-line px-3 py-2 text-[11.5px]">
          <button
            type="button"
            onClick={() => setKind(null)}
            className={cx("rounded-full px-2.5 py-0.5 font-medium transition", !kind ? "bg-ink text-bg" : "text-ink-3 hover:bg-surface-2 hover:text-ink")}
          >
            All
          </button>
          {kinds.map((k) => (
            <button
              key={k}
              type="button"
              onClick={() => setKind((prev) => (prev === k ? null : k))}
              className={cx("rounded-full px-2.5 py-0.5 font-medium transition", kind === k ? "bg-ink text-bg" : "text-ink-3 hover:bg-surface-2 hover:text-ink")}
            >
              {k === "Dataframe" ? "Data" : k === "NoteCollection" ? "Note Collection" : k}
            </button>
          ))}
        </div>
        <ul className="max-h-[48vh] overflow-y-auto p-1.5 scrollbar-thin">
          {!items.length && <li className="px-3 py-8 text-center text-[13.5px] text-ink-3">Nothing matches “{q}”.</li>}
          {items.map((r, n) => {
            const Icon = KIND_ICON[r.kind] ?? Boxes;
            const p = pipelineOf(r);
            return (
              <li key={r.id}>
                <button
                  ref={n === i ? (chosen) => chosen?.scrollIntoView({ block: "nearest" }) : undefined}
                  onMouseEnter={() => setI(n)}
                  onClick={() => go(r)}
                  className={cx("flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left", n === i && "bg-surface-2")}
                >
                  <span className="grid size-8 shrink-0 place-items-center rounded-lg border border-line bg-surface">
                    <Icon className="size-4 text-ink-2" strokeWidth={1.8} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-medium text-ink">{r.name}</span>
                    <span className="block truncate text-[12.5px] text-ink-3">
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
                    </span>
                  </span>
                  <span className="hidden shrink-0 items-center gap-1.5 text-[12px] text-ink-3 sm:flex">
                    {p && r.kind !== "Pipeline" && <span className="size-1.5 rounded-full" style={{ background: pipelineColor(p.id) }} />}
                    {r.kind === "Dataframe" ? "Data" : r.kind === "NoteCollection" ? "Note Collection" : r.kind}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
        <div className="flex items-center justify-between border-t border-line bg-surface-2/50 px-3.5 py-2 text-[12px] text-ink-3">
          <span>{items.length ? `${items.length} shown` : "No quick matches"}</span>
          <button
            type="button"
            onClick={goAdvanced}
            className="inline-flex items-center gap-1 font-medium text-ink hover:underline"
          >
            Advanced search <ArrowUpRight className="size-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
}

/** Brings the section that a link to another write-up names (`other.md#costs`, `?at=` here) into view, once it is drawn. */
function useSection() {
  const router = useRouter();
  const href = useRouterState({ select: (s) => s.location.href });
  const at = paramText(useRouterState({ select: (s) => (s.location.search as Record<string, unknown>).at }));
  useEffect(() => {
    if (!at) return;
    let left = 100; // the parser is a file of its own, and a notebook another: 5 seconds
    const look = () => {
      const section = sectionOf(at, writeUps());
      if (section) section.scrollIntoView({ block: "start" });
      return Boolean(section);
    };
    const timer = setInterval(() => (look() || --left <= 0) && clearInterval(timer), 50);
    // the router takes a page it has drawn back to the top, now and then after that
    const off = router.subscribe("onRendered", look);
    return () => {
      clearInterval(timer);
      off();
    };
  }, [router, href, at]);
}

/**
 * On an earlier snapshot's site, the line at the top (chartbook.versions) leads back to the catalog's page of what is
 * open here: a reader who followed a number to where it was read sees the newest of the same thing in one click.
 */
function useWayBack(path: string) {
  useEffect(() => {
    const back = document.querySelector<HTMLAnchorElement>("[data-earlier] a[data-back]");
    const catalog = back?.getAttribute("href")?.split("#")[0];
    if (!back || !catalog) return;
    const asset = /^\/p\/[^/]+\/[^/]+\/./.test(path);
    const pipeline = `/p/${pipelines[0]?.key ?? ""}`;
    back.setAttribute("href", `${catalog}#${asset ? path : pipeline}`);
    back.textContent = asset ? "Back to this page in the catalog" : "Back to this pipeline in the catalog";
  }, [path]);
}

export function Shell({ children }: { children?: ReactNode }) {
  const [search, setSearch] = useState(false);
  const [menu, setMenu] = useState(false);
  const content = useRef<HTMLElement>(null);
  const path = useRouterState({ select: (s) => s.location.pathname });
  // a page of a pipeline is a search of its route (?tab=page:…): opening one from the menu closes it too
  const href = useRouterState({ select: (s) => s.location.href });

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearch((v) => !v);
      }
      if (e.key === "/" && !(e.target as HTMLElement).closest("input,textarea")) {
        e.preventDefault();
        setSearch(true);
      }
      // wherever the focus is (a result Tab reached, the menu's links): Esc closes the search and the menu
      if (e.key === "Escape") {
        setSearch(false);
        setMenu(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => {
    // a link to a part (?part=) is scrolled to by its page, one to a section (?at=) below: not snapped back to the top
    if (/[?&](part|at)=/.test(window.location.hash)) return;
    window.scrollTo({ top: 0 });
  }, [path]);
  useSection();
  useWayBack(path);
  useEffect(() => setMenu(false), [href]);

  return (
    <div className="min-h-screen">
      {/* the first stop of the Tab key, seen only then. The address's own hash is the router's: it stays as it is */}
      <a
        href={`#${href}`}
        onClick={(e) => {
          e.preventDefault();
          content.current?.focus();
        }}
        className="sr-only focus:not-sr-only focus:fixed focus:left-3 focus:top-3 focus:z-50 focus:rounded-lg focus:bg-ink focus:px-4 focus:py-2 focus:text-[13.5px] focus:font-medium focus:text-bg print:hidden"
      >
        Skip to content
      </a>
      <aside data-sidebar="" className="fixed inset-y-0 left-0 hidden w-[260px] overflow-y-auto print:!hidden border-r border-line bg-bg px-3 py-5 scrollbar-thin lg:block">
        <Sidebar onSearch={() => setSearch(true)} />
      </aside>

      <div className="sticky top-0 z-30 flex flex-wrap items-center justify-between gap-x-2 border-b border-line bg-bg/85 px-4 py-2.5 backdrop-blur lg:hidden print:hidden">
        {/* a long name is cut short: it never pushes the search button off a phone's screen */}
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <button aria-label="Menu" onClick={() => setMenu(true)} className="-ml-1.5 shrink-0 rounded-lg p-2 text-ink-2">
            <Menu className="size-4" />
          </button>
          <Link to="/" className="flex min-w-0 items-center gap-2 font-semibold tracking-tight">
            <span className="shrink-0"><Logo /></span> <span className="min-w-0 truncate text-[14px]">{siteName}</span>
          </Link>
        </div>
        <button aria-label="Search" onClick={() => setSearch(true)} className="shrink-0 rounded-lg p-2 text-ink-2">
          <Search className="size-4" />
        </button>
        {/* the line at the page's top scrolls away under this bar, which stays */}
        {earlierCommit && (
          <div data-earlier-bar="" className="basis-full text-[12px] text-warn">
            An earlier snapshot, <span className="font-mono">{earlierCommit}</span>: not the newest
          </div>
        )}
      </div>
      {menu && (
        <div className="fixed inset-0 z-40 bg-black/30 lg:hidden" onClick={() => setMenu(false)}>
          <div data-sidebar="" className="animate-in relative h-full w-[280px] overflow-y-auto bg-bg px-3 py-5 scrollbar-thin" onClick={(e) => e.stopPropagation()}>
            <button aria-label="Close" onClick={() => setMenu(false)} className="absolute right-3 top-3 rounded-lg p-2 text-ink-3">
              <X className="size-4" />
            </button>
            <Sidebar onSearch={() => (setMenu(false), setSearch(true))} />
          </div>
        </div>
      )}

      <main ref={content} tabIndex={-1} className="outline-none lg:pl-[260px] print:!pl-0">
        <div key={path} className="animate-in mx-auto max-w-[1180px] px-4 pb-24 pt-8 sm:px-8 lg:px-12 lg:pt-12 print:max-w-none print:animate-none print:!p-0">
          {children ?? <Outlet />}
        </div>
      </main>
      <Palette open={search} onClose={() => setSearch(false)} />
    </div>
  );
}
