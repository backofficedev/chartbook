import { Link, Outlet, useNavigate, useRouterState } from "@tanstack/react-router";
import { BookOpen, Boxes, ChartLine, Cpu, Database, FolderOpen, Menu, Moon, Network, Search, Sun, X } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ago, charts, dataframes, fileAssets, linkOf, models, newestSnapshot, notebooks, pipelineColor, pipelineOf, pipelines, records, site, siteName, type Rec } from "../data";
import { setTheme, useTheme } from "../theme";
import { cx } from "./ui";

const KIND_ICON: Record<string, any> = { Chart: ChartLine, Dataframe: Database, Model: Cpu, Notebook: BookOpen, Pipeline: Boxes, File: FolderOpen };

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
  return (
    <svg viewBox="0 0 24 24" className="size-[22px]" aria-hidden>
      <rect x="1" y="1" width="22" height="22" rx="6" fill="var(--ink)" />
      <path d="M6 15.5 9.5 11l3 2.5L18 7" fill="none" stroke="var(--bg)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function Sidebar({ onSearch }: { onSearch: () => void }) {
  const theme = useTheme();
  const catalog = site.mode === "catalog";
  const only = pipelines[0];
  return (
    <div className="flex h-full flex-col">
      <Link to="/" className="flex items-center gap-2.5 px-3 pb-5 pt-1">
        <Logo />
        <div className="min-w-0">
          <div className="truncate text-[14.5px] font-semibold tracking-tight text-ink">{siteName}</div>
          <div className="text-[11.5px] text-ink-3">{catalog ? "Catalog" : "Pipeline"}</div>
        </div>
      </Link>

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
        <NavItem to="/charts" icon={ChartLine} label="Charts" count={charts.length} />
        <NavItem to="/data" icon={Database} label="Data" count={dataframes.length} />
        {models.length > 0 && <NavItem to="/models" icon={Cpu} label="Models" count={models.length} />}
        {notebooks.length > 0 && <NavItem to="/notebooks" icon={BookOpen} label="Notebooks" count={notebooks.length} />}
        {fileAssets.length > 0 && <NavItem to="/files" icon={FolderOpen} label="Files" count={fileAssets.length} />}
        <NavItem to="/lineage" icon={Network} label="Lineage" />
      </nav>

      {catalog && (
        <>
          <div className="mb-1.5 mt-7 px-3.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-3">Pipelines</div>
          <nav className="flex flex-col gap-0.5 px-1">
            {pipelines.map((p) => (
              <Link
                key={p.id}
                to="/p/$pipe"
                params={{ pipe: p.key }}
                className="flex items-center gap-2.5 rounded-lg px-2.5 py-[6px] text-[13.5px] text-ink-2 transition hover:bg-surface-2 hover:text-ink data-[status=active]:bg-surface-2 data-[status=active]:text-ink"
              >
                <span className="size-2 rounded-full" style={{ background: pipelineColor(p.id) }} />
                <span className="truncate">{p.name}</span>
              </Link>
            ))}
          </nav>
        </>
      )}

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

// ---- search -----------------------------------------------------------------

function score(r: Rec, q: string) {
  const name = r.name.toLowerCase();
  if (name.startsWith(q)) return 0;
  if (name.includes(q)) return 1;
  if ((r.tags ?? []).some((t) => t.toLowerCase().includes(q))) return 2;
  if ((r.description ?? "").toLowerCase().includes(q)) return 3;
  if (r.id.toLowerCase().includes(q)) return 4;
  return -1;
}

function Palette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const navigate = useNavigate();
  const items = useMemo(() => {
    const searchable = records.filter((r) => r.kind !== "Catalog");
    const s = q.trim().toLowerCase();
    if (!s) return searchable.filter((r) => r.kind === "Chart" || r.kind === "Pipeline").slice(0, 9);
    return searchable
      .map((r) => [score(r, s), r] as const)
      .filter(([n]) => n >= 0)
      .sort((a, b) => a[0] - b[0])
      .slice(0, 12)
      .map(([, r]) => r);
  }, [q]);

  useEffect(() => {
    if (open) {
      setQ("");
      setI(0);
      setTimeout(() => input.current?.focus(), 0);
    }
  }, [open]);
  useEffect(() => setI(0), [q]);

  if (!open) return null;
  const go = (r: Rec) => {
    const l = linkOf(r);
    navigate({ to: l.to as any, params: l.params as any });
    onClose();
  };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-black/25 px-4 pt-[12vh] backdrop-blur-[2px]" onMouseDown={onClose}>
      <div className="animate-in w-full max-w-xl overflow-hidden rounded-2xl border border-line bg-surface shadow-pop" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search className="size-4 text-ink-3" />
          <input
            ref={input}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") (e.preventDefault(), setI((v) => Math.min(v + 1, items.length - 1)));
              if (e.key === "ArrowUp") (e.preventDefault(), setI((v) => Math.max(v - 1, 0)));
              if (e.key === "Enter" && items[i]) go(items[i]);
              if (e.key === "Escape") onClose();
            }}
            placeholder="Search charts, data, models, pipelines…"
            className="h-12 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-ink-3"
          />
          <kbd className="rounded border border-line bg-surface-2 px-1.5 text-[10.5px] text-ink-3">esc</kbd>
        </div>
        <ul className="max-h-[52vh] overflow-y-auto p-1.5 scrollbar-thin">
          {!items.length && <li className="px-3 py-8 text-center text-[13.5px] text-ink-3">Nothing matches “{q}”.</li>}
          {items.map((r, n) => {
            const Icon = KIND_ICON[r.kind] ?? Boxes;
            const p = pipelineOf(r);
            return (
              <li key={r.id}>
                <button
                  onMouseEnter={() => setI(n)}
                  onClick={() => go(r)}
                  className={cx("flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left", n === i && "bg-surface-2")}
                >
                  <span className="grid size-8 shrink-0 place-items-center rounded-lg border border-line bg-surface">
                    <Icon className="size-4 text-ink-2" strokeWidth={1.8} />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[14px] font-medium text-ink">{r.name}</span>
                    <span className="block truncate text-[12.5px] text-ink-3">{r.description}</span>
                  </span>
                  <span className="hidden shrink-0 items-center gap-1.5 text-[12px] text-ink-3 sm:flex">
                    {p && r.kind !== "Pipeline" && <span className="size-1.5 rounded-full" style={{ background: pipelineColor(p.id) }} />}
                    {r.kind === "Dataframe" ? "Data" : r.kind}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

export function Shell({ children }: { children?: ReactNode }) {
  const [search, setSearch] = useState(false);
  const [menu, setMenu] = useState(false);
  const path = useRouterState({ select: (s) => s.location.pathname });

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
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => {
    setMenu(false);
    window.scrollTo({ top: 0 });
  }, [path]);

  return (
    <div className="min-h-screen">
      <aside className="fixed inset-y-0 left-0 hidden w-[260px] border-r border-line bg-bg px-3 py-5 lg:block">
        <Sidebar onSearch={() => setSearch(true)} />
      </aside>

      <div className="sticky top-0 z-30 flex items-center justify-between border-b border-line bg-bg/85 px-4 py-2.5 backdrop-blur lg:hidden">
        <Link to="/" className="flex items-center gap-2 font-semibold tracking-tight">
          <Logo /> <span className="truncate text-[14px]">{siteName}</span>
        </Link>
        <div className="flex items-center gap-1">
          <button aria-label="Search" onClick={() => setSearch(true)} className="rounded-lg p-2 text-ink-2">
            <Search className="size-4" />
          </button>
          <button aria-label="Menu" onClick={() => setMenu(true)} className="rounded-lg p-2 text-ink-2">
            <Menu className="size-4" />
          </button>
        </div>
      </div>
      {menu && (
        <div className="fixed inset-0 z-40 bg-black/30 lg:hidden" onClick={() => setMenu(false)}>
          <div className="animate-in h-full w-[280px] bg-bg px-3 py-5" onClick={(e) => e.stopPropagation()}>
            <button aria-label="Close" onClick={() => setMenu(false)} className="absolute right-3 top-3 rounded-lg p-2 text-ink-3">
              <X className="size-4" />
            </button>
            <Sidebar onSearch={() => (setMenu(false), setSearch(true))} />
          </div>
        </div>
      )}

      <main className="lg:pl-[260px]">
        <div key={path} className="animate-in mx-auto max-w-[1180px] px-4 pb-24 pt-8 sm:px-8 lg:px-12 lg:pt-12">
          {children ?? <Outlet />}
        </div>
      </main>
      <Palette open={search} onClose={() => setSearch(false)} />
    </div>
  );
}
