import { Link } from "@tanstack/react-router";
import { Check, ChevronLeft, ChevronRight, Copy } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { linkOf, pipelineColor, pipelineOf, siteName, type Rec } from "../data";
import { outOfSight, toShow } from "../tabRow";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function RecLink({ r, className, children }: { r: Rec; className?: string; children?: ReactNode }) {
  const l = linkOf(r);
  return (
    <Link to={l.to as any} params={l.params as any} className={className}>
      {children ?? r.name}
    </Link>
  );
}

export function Tag({ children }: { children: ReactNode }) {
  return (
    <span className="inline-flex items-center rounded-full border border-line bg-surface px-2.5 py-0.5 text-[12px] font-medium text-ink-2 [overflow-wrap:anywhere]">
      {children}
    </span>
  );
}

/** A tag of an asset, to everything that has the very same one: a tag's capitals count, "GDP" is not "gdp". */
export function TagLink({ tag }: { tag: string }) {
  return (
    <Link to={"/search" as any} search={{ tag } as any} title={`Everything tagged ${tag}`} className="rounded-full transition hover:[&>span]:border-line-strong hover:[&>span]:text-ink">
      <Tag>{tag}</Tag>
    </Link>
  );
}

export type Tone = "neutral" | "good" | "warn" | "bad" | "accent";

export function Badge({ tone = "neutral", icon, title, children }: { tone?: Tone; icon?: ReactNode; title?: string; children: ReactNode }) {
  const tones = {
    neutral: "bg-surface-2 text-ink-2 border-line",
    good: "bg-good-soft text-good border-transparent",
    warn: "bg-warn-soft text-warn border-transparent",
    bad: "bg-bad-soft text-bad border-transparent",
    accent: "bg-accent-soft text-accent-ink border-transparent",
  };
  return (
    <span title={title} className={cx("inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-left text-[11.5px] font-medium [&>svg]:shrink-0", tones[tone])}>
      {icon}
      {children}
    </span>
  );
}

export function PipelineChip({ r }: { r: Rec }) {
  const p = pipelineOf(r);
  if (!p) return null;
  return (
    <RecLink r={p} className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-ink-2 hover:text-ink">
      <span className="size-2 rounded-full" style={{ background: pipelineColor(p.id) }} />
      {p.name}
    </RecLink>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cx("rounded-xl border border-line bg-surface shadow-card", className)}>{children}</div>;
}

export function SectionTitle({ children, aside, id, title }: { children: ReactNode; aside?: ReactNode; id?: string; title?: string }) {
  return (
    <div id={id} className="mb-3 flex items-baseline justify-between gap-4 scroll-mt-20">
      <h2 title={title} className="text-[13px] font-semibold uppercase tracking-[0.08em] text-ink-3">{children}</h2>
      {aside && <div className="text-[13px] text-ink-3">{aside}</div>}
    </div>
  );
}

/** A figure with its label. *subWraps*: the words under it are a sentence to read whole, and wrap on a phone where they would be cut. */
export function Stat({ label, value, sub, subTitle, subWraps }: { label: string; value: ReactNode; sub?: ReactNode; subTitle?: string; subWraps?: boolean }) {
  return (
    <div className="min-w-0">
      <div className="text-[12px] font-medium text-ink-3">{label}</div>
      <div className="tnum mt-1 truncate text-[22px] font-semibold tracking-tight text-ink" title={typeof value === "string" ? value : undefined}>{value}</div>
      {sub && (
        <div className={`tnum mt-0.5 text-[12px] text-ink-3 ${subWraps ? "" : "truncate"}`} title={subTitle ?? (typeof sub === "string" ? sub : undefined)}>
          {sub}
        </div>
      )}
    </div>
  );
}

export function KV({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-line text-[13.5px]">
      {rows
        .filter(([, v]) => v != null && v !== false && v !== "" && !(Array.isArray(v) && !v.length))
        .map(([k, v]) => (
          <div key={k} className="grid grid-cols-[minmax(110px,38%)_1fr] gap-3 py-2.5">
            <dt className="text-ink-3">{k}</dt>
            <dd className="min-w-0 break-words text-ink">{v}</dd>
          </div>
        ))}
    </dl>
  );
}

export function Crumbs({ items }: { items: { label: string; to?: string; params?: any }[] }) {
  return (
    <nav className="mb-5 flex flex-wrap items-center gap-1 text-[13px] text-ink-3">
      {items.map((it, i) => (
        <span key={i} className="flex items-center gap-1">
          {i > 0 && <ChevronRight className="size-3.5 opacity-60" />}
          {it.to ? (
            <Link to={it.to as any} params={it.params} className="hover:text-ink">
              {it.label}
            </Link>
          ) : (
            <span className="text-ink-2">{it.label}</span>
          )}
        </span>
      ))}
    </nav>
  );
}

export function PageHeader({ eyebrow, title, description, children, aside }: { eyebrow?: ReactNode; title: ReactNode; description?: ReactNode; children?: ReactNode; aside?: ReactNode }) {
  // The browser's tab names the page, so that several open ones, and the history, can be told apart
  const named = typeof title === "string" ? title : "";
  useEffect(() => {
    document.title = named && named !== siteName ? `${named} · ${siteName}` : siteName;
    return () => {
      document.title = siteName;
    };
  }, [named]);
  return (
    <header className="mb-10 flex flex-col gap-6 md:flex-row md:items-end md:justify-between">
      <div className="min-w-0 max-w-3xl">
        {eyebrow && <div className="mb-3 flex flex-wrap items-center gap-3">{eyebrow}</div>}
        <h1 className="title-serif text-[34px] leading-[1.1] text-ink [overflow-wrap:anywhere] md:text-[42px]">{title}</h1>
        {description && <p className="mt-3 text-[16.5px] leading-relaxed text-ink-2 [overflow-wrap:anywhere]">{description}</p>}
        {children && <div className="mt-4 flex flex-wrap items-center gap-2 empty:hidden">{children}</div>}
      </div>
      {aside && <div className="shrink-0">{aside}</div>}
    </header>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: { tabs: { id: T; label: string; count?: number }[]; value: T; onChange: (t: T) => void }) {
  const row = useRef<HTMLDivElement>(null);
  // On a phone the row is wider than the page: it scrolls, and each end that has more says so
  const [more, setMore] = useState({ before: false, after: false });
  const look = () => {
    if (!row.current) return;
    const now = outOfSight(row.current);
    setMore((was) => (was.before === now.before && was.after === now.after ? was : now));
  };
  useEffect(() => {
    const own = row.current;
    // The open tab is brought into sight, and again when a tab's width changes, as when the page's font has loaded
    const show = () => {
      const open = own?.querySelector<HTMLElement>('[aria-selected="true"]');
      if (own && open) own.scrollLeft = toShow(own, { left: open.offsetLeft, width: open.offsetWidth });
      look();
    };
    show();
    if (!own || typeof ResizeObserver === "undefined") return;
    const sized = new ResizeObserver(show);
    [own, ...own.children].forEach((one) => sized.observe(one));
    return () => sized.disconnect();
  }, [tabs.length, value]);
  const sign = (side: "before" | "after") => (
    <button
      aria-hidden
      tabIndex={-1}
      onClick={() => row.current?.scrollBy({ left: (side === "after" ? 0.7 : -0.7) * row.current.clientWidth, behavior: "smooth" })}
      className={cx(
        "absolute inset-y-0 flex w-10 items-center pb-1 text-ink-2",
        side === "after" ? "right-0 justify-end bg-gradient-to-l from-bg from-50% to-transparent" : "left-0 justify-start bg-gradient-to-r from-bg from-50% to-transparent",
      )}
    >
      {side === "after" ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />}
    </button>
  );
  return (
    <div className="relative mb-6">
      <div ref={row} onScroll={look} className="relative flex gap-1 overflow-x-auto overflow-y-hidden border-b border-line scrollbar-thin" role="tablist">
        {tabs.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={value === t.id}
            onClick={() => onChange(t.id)}
            className={cx(
              "relative -mb-px whitespace-nowrap px-3 pb-2.5 pt-1 text-[14px] font-medium transition-colors",
              value === t.id ? "text-ink" : "text-ink-3 hover:text-ink-2",
            )}
          >
            {t.label}
            {t.count != null && <span className="tnum ml-1.5 text-[12px] text-ink-3">{t.count}</span>}
            {value === t.id && <span className="absolute inset-x-2 bottom-0 h-[2px] rounded-full bg-ink" />}
          </button>
        ))}
      </div>
      {more.before && sign("before")}
      {more.after && sign("after")}
    </div>
  );
}

export function CopyButton({ text, className }: { text: string; className?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      aria-label="Copy"
      onClick={() => {
        navigator.clipboard?.writeText(text);
        setDone(true);
        setTimeout(() => setDone(false), 1400);
      }}
      className={cx("rounded-md p-1.5 text-ink-3 transition hover:bg-surface-3 hover:text-ink", className)}
    >
      {done ? <Check className="size-3.5 text-good" /> : <Copy className="size-3.5" />}
    </button>
  );
}

// ---- code -----------------------------------------------------------------

const PY_KW = /\b(import|from|as|def|return|if|else|elif|for|in|while|with|class|try|except|finally|lambda|and|or|not|is|None|True|False|pass|yield|raise|global|assert)\b/;

/** A small highlighter for Python, shell and TOML: enough to read, nothing to load. */
export function highlight(code: string, lang = "python"): ReactNode[] {
  const rules: [RegExp, string][] =
    lang === "toml"
      ? [
          [/#[^\n]*/, "c"],
          [/"(?:[^"\\\n]|\\.)*"|'[^'\n]*'/, "s"],
          [/^\s*\[[^\]\n]+\]/m, "k"],
          [/\b\d+(?:\.\d+)?\b|\btrue\b|\bfalse\b/, "n"],
          [/^[\w."-]+(?=\s*=)/m, "f"],
        ]
      : lang === "markdown" || lang === "md"
        ? [
            [/```[\s\S]*?```/, "c"],
            [/^#{1,6}[ \t]+[^\n]*/m, "k"],
            [/^(?:---|\*\*\*|___)[ \t]*$/m, "c"],
            [/^>[ \t]?[^\n]*/m, "c"],
            [/`[^`\n]+`/, "f"],
            [/!?\[[^\]\n]*\](?=\()/, "f"],
            [/(?<=\])\(cb:[^)\n]+\)/, "s"],
            [/(?<=\])\([^)\n]+\)/, "n"],
            [/\*\*[^*\n]+\*\*/, "k"],
            [/(?<!\*)\*[^*\n]+\*(?!\*)/, "s"],
            [/^[ \t]*(?:[-*+]|\d+\.)[ \t]+/m, "n"],
          ]
      : lang === "bash" || lang === "shell" || lang === "sh"
        ? [
            [/#[^\n]*/, "c"],
            [/"(?:[^"\\\n]|\\.)*"|'[^'\n]*'/, "s"],
            [/(?<=^|\n|\$ )[\w.-]+/, "f"],
            [/\s--?[\w-]+/, "k"],
          ]
        : [
            [/#[^\n]*/, "c"],
            [/"""[\s\S]*?"""|'''[\s\S]*?'''|[rfb]?"(?:[^"\\\n]|\\.)*"|[rfb]?'(?:[^'\\\n]|\\.)*'/, "s"],
            [PY_KW, "k"],
            [/\b\d+(?:\.\d+)?(?:e-?\d+)?\b/, "n"],
            [/\b[A-Za-z_]\w*(?=\()/, "f"],
          ];
  const compiled = rules.map(
    ([re, cls]) => [new RegExp(re.source, re.flags.includes("g") ? re.flags : `${re.flags}g`), cls] as const,
  );
  const out: ReactNode[] = [];
  let pos = 0;
  let n = 0;
  while (pos < code.length) {
    let best: { i: number; len: number; cls: string } | null = null;
    for (const [re, cls] of compiled) {
      re.lastIndex = pos;
      const m = re.exec(code);
      if (m && m[0].length && (!best || m.index < best.i)) best = { i: m.index, len: m[0].length, cls };
    }
    if (!best) {
      out.push(code.slice(pos));
      break;
    }
    if (best.i > pos) out.push(code.slice(pos, best.i));
    out.push(
      <span key={n++} className={`tok-${best.cls}`}>
        {code.slice(best.i, best.i + best.len)}
      </span>,
    );
    pos = best.i + best.len;
  }
  return out;
}

export function CodeBlock({ code, lang = "python", title, wrap = false, className }: { code: string; lang?: string; title?: string; wrap?: boolean; className?: string }) {
  return (
    <div className={cx("group relative overflow-hidden rounded-lg border border-line bg-surface-2", className)}>
      {title && (
        <div className="flex items-center justify-between border-b border-line px-3.5 py-1.5 text-[12px] font-medium text-ink-3">
          <span>{title}</span>
          <CopyButton text={code} />
        </div>
      )}
      {!title && <CopyButton text={code} className="absolute right-1.5 top-1.5 opacity-0 group-hover:opacity-100 focus:opacity-100" />}
      <pre className={cx("overflow-x-auto px-4 py-3 font-mono text-[12.5px] leading-[1.65] text-ink scrollbar-thin", wrap && "whitespace-pre-wrap break-words")}>
        <code>{highlight(code.replace(/\n$/, ""), lang)}</code>
      </pre>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-xl border border-dashed border-line-strong px-6 py-10 text-center text-[14px] text-ink-3">{children}</div>;
}

/**
 * A long list a page at a time: the page's items, and the pager under them (10 / 25 / 50 / All, Prev and Next).
 * A new *resetKey* (what the list is of: its filter, search, or the pipeline it belongs to) goes back to the first page.
 */
export function usePaged<T>(items: T[], first: number, resetKey?: string) {
  const [size, setSize] = useState(first);
  const [page, setPage] = useState(0);
  const [key, setKey] = useState(resetKey);
  if (key !== resetKey) {
    // React's way of resetting state when a prop changes: during render, before anything is drawn from it
    setKey(resetKey);
    setPage(0);
  }
  const per = size > 0 ? size : items.length || 1;
  const pages = Math.max(1, Math.ceil(items.length / per));
  const at = Math.min(page, pages - 1);
  const shown = items.slice(at * per, at * per + per);
  const pager =
    items.length > Math.min(first, 10) ? (
      <div className="mt-3 flex flex-wrap items-center gap-3 px-1 text-[12.5px] text-ink-3">
        <span className="tnum">
          {at * per + 1}–{Math.min(items.length, at * per + per)} of {items.length}
        </span>
        <span className="flex gap-1">
          {[10, 25, 50, 0].map((n) => (
            <button
              key={n}
              onClick={() => {
                setSize(n);
                setPage(0);
              }}
              className={cx("rounded-md px-2 py-0.5", size === n ? "bg-surface-2 font-medium text-ink" : "hover:bg-surface-2")}
            >
              {n || "All"}
            </button>
          ))}
        </span>
        {pages > 1 && (
          <span className="ml-auto flex gap-1">
            <button disabled={at === 0} onClick={() => setPage(at - 1)} className="rounded-md px-2 py-0.5 hover:bg-surface-2 disabled:opacity-40">
              Prev
            </button>
            <button disabled={at >= pages - 1} onClick={() => setPage(at + 1)} className="rounded-md px-2 py-0.5 hover:bg-surface-2 disabled:opacity-40">
              Next
            </button>
          </span>
        )}
      </div>
    ) : null;
  return { shown, pager, reset: () => setPage(0) };
}
