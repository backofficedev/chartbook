import "katex/dist/katex.min.css";
import { AlertTriangle, Info, Lightbulb, OctagonAlert } from "lucide-react";
import { useNavigate } from "@tanstack/react-router";
import { createContext, createElement, useContext, type ReactNode } from "react";
import type { MystNode } from "../myst";
import { useMyst } from "../mystLoader";
import { safeUrl, sanitizeHtml } from "../safe";
import { CodeBlock, cx } from "./ui";

/** Scroll to an anchor on this page. The URL's hash is the router's, so anchors cannot use it. */
function Anchor({ id, className, children, title }: { id?: string; className?: string; children: ReactNode; title?: string }) {
  return (
    <a
      href={id ? `#${id}` : undefined}
      title={title}
      className={className}
      onClick={(e) => {
        e.preventDefault();
        if (id) document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "center" });
      }}
    >
      {children}
    </a>
  );
}

/**
 * What a write-up's relative links become in this site, by the link as written (the writer's
 * _linked_files): a copied file's path in the site, or "page:<path>" for one of the pipeline's
 * own site pages, opened as its tab on the pipeline's page.
 */
export interface WriteUpLinks {
  links?: Record<string, string>;
  /** The pipeline's key in a route, for a link to one of its site pages */
  pipe?: string;
}
export const LinksContext = createContext<WriteUpLinks>({});

function linked(url: string | undefined, n: MystNode, links?: Record<string, string>) {
  if (!links) return undefined;
  for (const u of [n.urlSource, url]) {
    if (typeof u !== "string") continue;
    if (links[u] !== undefined) return links[u];
    try {
      const plain = decodeURI(u);
      if (links[plain] !== undefined) return links[plain];
    } catch {
      /* not a URI: as written only */
    }
  }
  return undefined;
}

/** A link to one of the pipeline's own site pages: its tab on the pipeline's page. */
function PageLink({ page, pipe, title, children }: { page: string; pipe?: string; title?: string; children: ReactNode }) {
  const navigate = useNavigate();
  return (
    <a
      href={pipe ? `#/p/${encodeURIComponent(pipe)}` : undefined}
      title={title}
      onClick={(e) => {
        e.preventDefault();
        if (pipe) navigate({ to: "/p/$pipe", params: { pipe }, search: { tab: `page:${page}` } as any });
      }}
    >
      {children}
    </a>
  );
}

/** Raw HTML of a write-up, made safe, with each src and href it names that the writer copied pointed at the copy. */
function htmlWithLinks(raw: string, links?: Record<string, string>) {
  const clean = sanitizeHtml(raw);
  if (!links || !/\b(src|href)=/i.test(clean)) return clean;
  const doc = new DOMParser().parseFromString(`<body>${clean}</body>`, "text/html");
  for (const el of Array.from(doc.body.querySelectorAll("[src],[href]"))) {
    for (const attr of ["src", "href"]) {
      const v = el.getAttribute(attr);
      const to = v != null ? links[v] : undefined;
      if (to !== undefined && !to.startsWith("page:")) el.setAttribute(attr, to);
    }
  }
  return doc.body.innerHTML;
}

const ADMONITION: Record<string, { tone: string; icon: any; title: string }> = {
  note: { tone: "accent", icon: Info, title: "Note" },
  seealso: { tone: "accent", icon: Info, title: "See also" },
  hint: { tone: "good", icon: Lightbulb, title: "Hint" },
  tip: { tone: "good", icon: Lightbulb, title: "Tip" },
  important: { tone: "accent", icon: Info, title: "Important" },
  warning: { tone: "warn", icon: AlertTriangle, title: "Warning" },
  caution: { tone: "warn", icon: AlertTriangle, title: "Caution" },
  attention: { tone: "warn", icon: AlertTriangle, title: "Attention" },
  danger: { tone: "bad", icon: OctagonAlert, title: "Danger" },
  error: { tone: "bad", icon: OctagonAlert, title: "Error" },
};
const TONE: Record<string, string> = {
  accent: "border-[var(--accent)] bg-accent-soft/50 [&_.adm-title]:text-accent-ink",
  good: "border-good bg-good-soft/60 [&_.adm-title]:text-good",
  warn: "border-warn bg-warn-soft/60 [&_.adm-title]:text-warn",
  bad: "border-[var(--s8)] bg-[color-mix(in_oklab,var(--s8)_10%,transparent)] [&_.adm-title]:text-[var(--s8)]",
};

function admonitionKind(n: MystNode) {
  const classes = String(n.class ?? "").split(/\s+/);
  return [n.kind, ...classes].find((k) => k && ADMONITION[k]) ?? "note";
}

const BLOCKISH = new Set(["div", "section", "figure", "p", "center", "details", "ul", "ol", "table"]);

function Kids({ n }: { n: MystNode }) {
  return <>{(n.children ?? []).map((c, i) => <Node key={i} n={c} />)}</>;
}

function Node({ n }: { n: MystNode }): ReactNode {
  const { links, pipe } = useContext(LinksContext);
  switch (n.type) {
    case "root":
    case "block":
      return <Kids n={n} />;
    case "text":
      return n.value;
    case "paragraph":
      return <p>{<Kids n={n} />}</p>;
    case "heading": {
      const id = n.html_id ?? n.identifier;
      return createElement(`h${Math.min(6, n.depth ?? 2)}`, { id }, <Kids n={n} />);
    }
    case "emphasis":
      return <em><Kids n={n} /></em>;
    case "strong":
      return <strong><Kids n={n} /></strong>;
    case "underline":
      return <u><Kids n={n} /></u>;
    case "delete":
      return <del><Kids n={n} /></del>;
    case "subscript":
      return <sub><Kids n={n} /></sub>;
    case "superscript":
      return <sup><Kids n={n} /></sup>;
    case "smallcaps":
      return <span className="[font-variant:small-caps]"><Kids n={n} /></span>;
    case "keyboard":
      return <kbd className="rounded border border-line bg-surface-2 px-1 font-mono text-[0.85em]"><Kids n={n} /></kbd>;
    case "abbreviation":
      return <abbr title={n.title}><Kids n={n} /></abbr>;
    case "break":
      return <br />;
    case "thematicBreak":
      return <hr />;
    case "inlineCode":
      return <code>{n.value}</code>;
    case "code":
      return <CodeBlock code={n.value ?? ""} lang={n.lang ?? "text"} className="my-4" />;
    case "blockquote":
      return <blockquote><Kids n={n} /></blockquote>;
    case "link":
      // an anchor on this page: the URL's hash is the router's, so it is scrolled to, not followed
      if (typeof n.url === "string" && n.url.startsWith("#"))
        return (
          <Anchor id={decodeURIComponent(n.url.slice(1))}>
            <Kids n={n} />
          </Anchor>
        );
      {
        const to = linked(n.url, n, links);
        if (to?.startsWith("page:"))
          return (
            <PageLink page={to.slice(5)} pipe={pipe} title={n.title}>
              <Kids n={n} />
            </PageLink>
          );
        if (to !== undefined)
          return (
            <a href={to} title={n.title} target="_blank" rel="noreferrer">
              <Kids n={n} />
            </a>
          );
      }
      return (
        <a href={safeUrl(n.url)} title={n.title} target={/^https?:/.test(n.url ?? "") ? "_blank" : undefined} rel="noreferrer">
          <Kids n={n} />
        </a>
      );
    case "list":
      return createElement(n.ordered ? "ol" : "ul", { start: n.start, className: n.children?.some((c) => typeof c.checked === "boolean") ? "!list-none !pl-1" : undefined }, <Kids n={n} />);
    case "listItem":
      if (typeof n.checked === "boolean")
        return (
          <li className="flex items-baseline gap-2 [&>p]:m-0">
            <input type="checkbox" checked={n.checked} readOnly className="translate-y-[1px] accent-[var(--accent)]" />
            <span>
              {(n.children ?? []).map((c, i) => (c.type === "paragraph" ? <Kids key={i} n={c} /> : <Node key={i} n={c} />))}
            </span>
          </li>
        );
      return (
        <li>
          <Kids n={n} />
        </li>
      );
    case "table":
      return <table><tbody><Kids n={n} /></tbody></table>;
    case "tableRow":
      return <tr><Kids n={n} /></tr>;
    case "tableCell":
      return createElement(n.header ? "th" : "td", { style: n.align ? { textAlign: n.align } : undefined }, <Kids n={n} />);
    case "image":
      {
        const to = linked(n.url, n, links);
        const src = to !== undefined && !to.startsWith("page:") ? to : safeUrl(n.url);
        return <img src={src} alt={n.alt ?? ""} title={n.title} style={{ width: n.width }} className="my-4 max-w-full rounded-lg" />;
      }
    case "inlineMath":
      return n.html ? <span dangerouslySetInnerHTML={{ __html: n.html }} /> : <code className="text-warn">{n.value}</code>;
    case "math": {
      const id = n.html_id ?? n.identifier;
      return (
        <div id={id} className="my-5 flex items-center gap-3">
          <div className="min-w-0 flex-1 overflow-x-auto overflow-y-hidden scrollbar-thin" dangerouslySetInnerHTML={n.html ? { __html: n.html } : undefined}>
            {n.html ? undefined : <pre className="text-warn">{n.value}</pre>}
          </div>
          {n.enumerator && <span className="tnum shrink-0 text-[13px] text-ink-3">({n.enumerator})</span>}
        </div>
      );
    }
    case "crossReference":
      return (
        <Anchor id={n.html_id ?? n.identifier} className="!no-underline font-medium text-accent-ink">
          <Kids n={n} />
        </Anchor>
      );
    case "footnoteReference":
      return (
        <sup id={`fnref-${n.identifier}`}>
          <Anchor id={`fn-${n.identifier}`} className="!no-underline font-medium">
            [{n.enumerator ?? n.label}]
          </Anchor>
        </sup>
      );
    case "footnoteDefinition":
      return (
        <div id={`fn-${n.identifier}`} className="flex gap-2 border-t border-line pt-3 text-[13px]">
          <Anchor id={`fnref-${n.identifier}`} className="!no-underline tnum text-ink-3">
            {n.enumerator ?? n.label}.
          </Anchor>
          <div className="min-w-0 [&>p]:m-0">
            <Kids n={n} />
          </div>
        </div>
      );
    case "admonition": {
      const k = admonitionKind(n);
      const a = ADMONITION[k];
      const Icon = a.icon;
      const hasTitle = n.children?.[0]?.type === "admonitionTitle";
      return (
        <aside className={cx("my-5 rounded-r-lg border-l-[3px] px-4 py-3 text-[14.5px] [&>p]:my-1.5", TONE[a.tone])}>
          <div className="adm-title mb-1 flex items-center gap-1.5 text-[13px] font-semibold">
            <Icon className="size-3.5" />
            {hasTitle ? <Kids n={n.children![0]} /> : a.title}
          </div>
          <Kids n={{ ...n, children: hasTitle ? n.children!.slice(1) : n.children }} />
        </aside>
      );
    }
    case "admonitionTitle":
      return <Kids n={n} />;
    case "definitionList":
      return <dl className="my-4 space-y-3"><Kids n={n} /></dl>;
    case "definitionTerm":
      return <dt className="font-semibold text-ink"><Kids n={n} /></dt>;
    case "definitionDescription":
      return <dd className="ml-5 [&>p]:my-1"><Kids n={n} /></dd>;
    case "container":
      return (
        <figure id={n.html_id ?? n.identifier} className="my-6">
          <Kids n={n} />
        </figure>
      );
    case "caption":
      return <figcaption className="mt-2 text-center text-[13px] text-ink-3"><Kids n={n} /></figcaption>;
    case "legend":
      return <div className="text-[13px] text-ink-3"><Kids n={n} /></div>;
    case "details":
      return <details className="my-4 rounded-lg border border-line bg-surface px-4 py-2 [&>summary]:cursor-pointer [&>summary]:font-medium [&>summary]:text-ink"><Kids n={n} /></details>;
    case "summary":
      return <summary><Kids n={n} /></summary>;
    case "card":
    case "aside":
      return <div className="my-4 rounded-xl border border-line bg-surface p-4"><Kids n={n} /></div>;
    case "grid":
      return <div className="my-4 grid gap-4 sm:grid-cols-2"><Kids n={n} /></div>;
    case "tabSet":
      return <div className="my-4 space-y-3 rounded-xl border border-line p-4"><Kids n={n} /></div>;
    case "tabItem":
      return (
        <div>
          <div className="mb-1 text-[12.5px] font-semibold text-ink-3">{n.title}</div>
          <Kids n={n} />
        </div>
      );
    case "html":
      return <span dangerouslySetInnerHTML={{ __html: htmlWithLinks(n.value ?? "", links) }} />;
    case "comment":
    case "mystTarget":
    case "mystComment":
      return null;
    case "mystDirective":
    case "mystRole":
      // a directive or role nothing here knows: shown, plainly, rather than dropped
      return <code className="text-ink-3">{n.type === "mystRole" ? `{${n.name}}\`${n.value}\`` : `{${n.name}} ${n.args ?? ""}`}</code>;
    default:
      if (n.children) {
        const tag = typeof n.type === "string" && /^[a-z][a-z0-9]*$/.test(n.type) ? n.type : BLOCKISH.has(n.type) ? "div" : "span";
        // HTML elements the html plugin lifted into the tree (div, span, b, …)
        const safe = ["div", "span", "b", "i", "em", "strong", "p", "center", "small", "mark", "u", "s", "sub", "sup", "section", "figure", "figcaption", "ul", "ol", "li"].includes(tag) ? tag : "div";
        return createElement(safe, { className: n.class }, <Kids n={n} />);
      }
      return n.value ?? null;
  }
}

export function MystTree({ node, className = "" }: { node: MystNode; className?: string }) {
  return (
    <div className={`prose-cb ${className}`}>
      <Node n={node} />
    </div>
  );
}

/**
 * A write-up, README or notebook cell, in MyST, as the Sphinx sites read it. A write-up's
 * relative links and pictures are given as *links* (the writer's docs_links or page_links).
 */
export function Markdown({
  text,
  className = "",
  numbered = true,
  links,
  pipe,
}: { text: string; className?: string; numbered?: boolean } & WriteUpLinks) {
  const myst = useMyst();
  if (!myst) return <div className="h-24 animate-pulse rounded-lg bg-surface-2" />;
  const tree = <MystTree node={myst.parseMyst(text, numbered)} className={className} />;
  return links ? <LinksContext.Provider value={{ links, pipe }}>{tree}</LinksContext.Provider> : tree;
}

