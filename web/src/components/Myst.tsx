import { own } from "../own";
import { crossHref, safeDecode } from "../text";
import "katex/dist/katex.min.css";
import { AlertTriangle, Info, Lightbulb, OctagonAlert } from "lucide-react";
import { Link, useNavigate } from "@tanstack/react-router";
import { createContext, createElement, useContext, useMemo, type ReactNode } from "react";
import type { MystNode } from "../myst";
import { useMyst } from "../mystLoader";
import { isRemote, safeUrl, sanitizeHtml } from "../safe";
import { glued, glueMarkdown, glueText, isWebEntry, notebookRoute, pageTitle, plainText, resolveEntry, toctreeEntries, type Glued, type SiteNotebook } from "../sitePages";
import { CodeBlock, cx } from "./ui";
import { ScriptedHtml } from "./Frame";
import { MathBox } from "./MathBox";
import { sectionOf, writeUps } from "../sections";
import { boxedMath, site, type CbEmbed, type CbLink } from "../data";
import { CbEmbedView } from "./Embeds";
import { drawnEmbeds, embedKey } from "../embedBudget";

/** Scroll to an anchor on this page. The URL's hash is the router's, so anchors cannot use it. */
function Anchor({ id, className, children, title }: { id?: string; className?: string; children: ReactNode; title?: string }) {
  return (
    <a
      href={id ? `#${id}` : undefined}
      title={title}
      className={className}
      onClick={(e) => {
        e.preventDefault();
        if (id) (document.getElementById(id) ?? sectionOf(id, writeUps()))?.scrollIntoView({ behavior: "smooth", block: "center" });
      }}
    >
      {children}
    </a>
  );
}

/**
 * What a write-up's relative links become in this site, by the link as written (the writer's
 * _linked_files): a copied file's path in the site, or "page:<path>" for one of the pipeline's
 * own site pages, opened as its tab on the pipeline's page, or "asset:<kind>/<name>" for a note's or notebook's own
 * page; either with the "#section" to open it at. A bare "asset:" is a link that the site has nothing for.
 */
export interface WriteUpLinks {
  links?: Record<string, string>;
  /** The pipeline's key in a route, for a link to one of its site pages */
  pipe?: string;
  /** On a site page: its path in the site folder, which a toctree's entries and a {doc} link are read from */
  page?: string;
  /** The pipeline's site pages, by path, as text: what a toctree's entries name, and their titles */
  pages?: Record<string, string>;
  /** The pages each page's own toctrees list (the writer's toc_children): a toctree's second level */
  tocChildren?: Record<string, string[]>;
  /** The pipeline's notebooks, by each name a toctree may give one (the writer's site_notebooks) */
  notebooks?: Record<string, SiteNotebook>;
  /** In a notebook: the values its cells glued, by name (myst-nb's glue) */
  glue?: Record<string, Glued>;
  /** Resolved internal cb: cross-links emitted by ReactWriter into site.js */
  cbLinks?: Record<string, CbLink>;
  /** Each `![caption](cb:...)` the writer resolved: drawn in place when it stands alone in its paragraph */
  cbEmbeds?: Record<string, CbEmbed>;
  /** True when the record comes from a store, even inside a trusted catalog. */
  untrusted?: boolean;
}
export const LinksContext = createContext<WriteUpLinks>({});

/** Whether the writer made a link one to a page of this site, and not to a file of it. */
const isPage = (to: string) => to.startsWith("page:") || to.startsWith("asset:");

function linked(url: string | undefined, n: MystNode, links?: Record<string, string>) {
  if (!links) return undefined;
  for (const u of [n.urlSource, url]) {
    if (typeof u !== "string") continue;
    if (own(links, u) !== undefined) return own(links, u);
    try {
      const plain = decodeURI(u);
      if (own(links, plain) !== undefined) return own(links, plain);
    } catch {
      /* not a URI: as written only */
    }
  }
  return undefined;
}

/** What a link into this site goes to and the section to open it at: "page:a.md#costs" is "a.md", "costs". */
function inSite(to: string): [string, string | undefined] {
  const [what, at] = to.slice(to.indexOf(":") + 1).split("#");
  return [what.replaceAll("%23", "#"), at ? safeDecode(at) : undefined];
}

/** A link to one of the pipeline's own site pages: its tab on the pipeline's page. */
function PageLink({ page, at, pipe, title, children }: { page: string; at?: string; pipe?: string; title?: string; children: ReactNode }) {
  const navigate = useNavigate();
  return (
    <a
      href={pipe ? `#/p/${encodeURIComponent(pipe)}` : undefined}
      title={title}
      onClick={(e) => {
        e.preventDefault();
        if (pipe) navigate({ to: "/p/$pipe", params: { pipe }, search: { tab: `page:${page}`, at } as any });
      }}
    >
      {children}
    </a>
  );
}

/** Raw HTML of a write-up, made safe, with each src and href it names that the writer copied pointed at the copy. */
function htmlWithLinks(raw: string, links?: Record<string, string>, untrusted?: boolean, pipe?: string) {
  const clean = sanitizeHtml(raw, Boolean(site.untrusted || untrusted));
  if (!links || !/\b(src|href)=/i.test(clean)) return clean;
  const doc = new DOMParser().parseFromString(`<body>${clean}</body>`, "text/html");
  for (const el of Array.from(doc.body.querySelectorAll("[src],[href]"))) {
    for (const attr of ["src", "href"]) {
      const v = el.getAttribute(attr);
      const to = v != null ? own(links, v) : undefined;
      if (to === undefined) continue;
      const [what, at] = inSite(to);
      if (!isPage(to)) el.setAttribute(attr, to);
      else if (attr === "src") continue;
      else if (!what || !pipe) el.removeAttribute(attr);
      else {
        const query = new URLSearchParams({ ...(to.startsWith("page:") && { tab: `page:${what}` }), ...(at && { at }) });
        el.setAttribute(attr, `#/p/${encodeURIComponent(pipe)}${to.startsWith("page:") ? "" : `/${what}`}${query.size ? `?${query}` : ""}`);
      }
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
  bad: "border-[var(--bad)] bg-[color-mix(in_oklab,var(--bad)_10%,transparent)] [&_.adm-title]:text-[var(--bad)]",
};

function admonitionKind(n: MystNode) {
  const classes = String(n.class ?? "").split(/\s+/);
  return [n.kind, ...classes].find((k) => k && ADMONITION[k]) ?? "note";
}

const BLOCKISH = new Set(["div", "section", "figure", "p", "center", "details", "ul", "ol", "table"]);

/** A link's text; a link written with none (a {doc} role's) shows where it goes. */
function LinkText({ n }: { n: MystNode }) {
  return n.children?.length ? <InlineKids n={n} /> : <>{n.url}</>;
}

type TocItem = { page?: string; notebook?: string; url?: string; missing?: string; title: string };

/** A link to a notebook record's page. */
function NotebookLink({ id, children }: { id: string; children: ReactNode }) {
  return <Link {...(notebookRoute(id) as any)}>{children}</Link>;
}

/** A toctree: its caption, and a link to each page it names; a page's own toctrees' pages under it unless :maxdepth: is 1. */
function Toctree({ t }: { t: { entries: { title?: string; target: string }[]; caption?: string; glob?: boolean; maxdepth?: number } }) {
  const { pipe, page, pages, tocChildren, notebooks } = useContext(LinksContext);
  const keys = [...Object.keys(pages ?? {}), ...Object.keys(notebooks ?? {}).filter((n) => !own(pages, n))];
  // a page's name first; a notebook's where no page has it
  const notebook = (n: string) => (own(pages, n) === undefined ? own(notebooks, n) : undefined);
  const title = (p: string) => notebook(p)?.title ?? pageTitle(p, own(pages, p));
  const child = (c: string, label: ReactNode) => {
    const to = notebook(c);
    return to ? <NotebookLink id={to.id}>{label}</NotebookLink> : <PageLink page={c} pipe={pipe}>{label}</PageLink>;
  };
  const items: TocItem[] = (page !== undefined ? toctreeEntries(t.entries, page, keys, t.glob) : t.entries.map((e) => ({ ...e, found: [] as string[], pattern: !!t.glob && !e.title && /[*?[]/.test(e.target) }))).flatMap((e): TocItem[] => {
    if (isWebEntry(e.target)) return [{ url: e.target, title: e.title ?? e.target }];
    const found = e.found;
    if (found.length) return found.map((p) => ({ page: p, title: (found.length === 1 && e.title) || title(p) }));
    return e.target === "self" || e.pattern ? [] : [{ missing: e.target, title: e.title ?? e.target }];
  });
  if (!items.length && !t.caption) return null;
  const deep = t.maxdepth !== 1;
  return (
    <nav data-toctree="" className="my-5 rounded-xl border border-line bg-surface px-4 py-3" aria-label={t.caption ?? "Pages"}>
      {t.caption && <div className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-ink-3">{t.caption}</div>}
      <ul className="!my-0 !pl-4">
        {items.map((it, i) => (
          <li key={i} className="!my-1">
            {it.page ? (
              child(it.page, it.title)
            ) : it.url ? (
              <a href={safeUrl(it.url)} target="_blank" rel="noreferrer">{it.title}</a>
            ) : (
              <span className="text-ink-3" title="No site page of this pipeline has this name">{it.title}</span>
            )}
            {deep && it.page && (own(tocChildren, it.page)?.length ?? 0) > 0 && (
              <ul className="!my-0.5 !pl-4 text-[0.95em]">
                {own(tocChildren, it.page)!.map((c) => (
                  <li key={c} className="!my-0.5">
                    {child(c, title(c))}
                  </li>
                ))}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </nav>
  );
}

/** A glue name the notebook saved no value for: the name, muted. */
function Unglued({ name }: { name: string }) {
  return (
    <span data-unglued="" className="rounded bg-surface-2 px-1 text-[0.9em] text-ink-3" title="This notebook glued no value by this name">
      {name}
    </span>
  );
}

/** A glued output as it shows: a picture, HTML made safe, or its text. */
function GluedOutput({ g, block }: { g: Glued; block?: boolean }) {
  const { untrusted: ctxUntrusted } = useContext(LinksContext);
  const isUntrusted = Boolean(site.untrusted || ctxUntrusted);
  const o = g.out;
  if (o?.t === "image" && typeof o.v === "string" && typeof o.mime === "string")
    return <img src={`data:${o.mime};base64,${o.v}`} alt="" className={block ? "my-2 max-w-full" : "inline max-h-[1.4em] align-middle"} />;
  // a site laid out from a store draws a glued block of HTML in a sandbox, as it does a cell's output
  if (o?.t === "html" && typeof o.v === "string" && block && isUntrusted) return <ScriptedHtml html={o.v} untrusted={isUntrusted} scripted={Boolean(o.script)} />;
  if (o?.t === "html" && typeof o.v === "string" && !o.script)
    return createElement(block ? "div" : "span", { dangerouslySetInnerHTML: { __html: sanitizeHtml(o.v, isUntrusted) } });
  if (o?.t === "md" && typeof o.v === "string") return <Markdown text={o.v} numbered={false} className={block ? "" : "inline [&>*]:inline"} />;
  const text = plainText(g) ?? (typeof o?.v === "string" ? o.v : "");
  return block ? <pre className="my-2 whitespace-pre-wrap text-[13px]">{text}</pre> : <>{text}</>;
}

/** {glue:text}`name:spec`, {glue}`name`, {glue:any}, {glue:md}: a value the notebook saved, where the text names it. */
function GlueRole({ name, value, glue }: { name: string; value: string; glue?: Record<string, Glued> }) {
  const [g] = glued(glue, value);
  if (name === "glue:md") {
    // its text/markdown, as myst-nb pastes it (the spec after ":" names a Markdown flavour, not a format)
    const [md] = glued(glue, value);
    const v = md ? glueMarkdown(md) : undefined;
    return v === undefined ? <Unglued name={value} /> : <Markdown text={v} numbered={false} className="inline [&>*]:inline" />;
  }
  if (name === "glue:text") {
    const text = glueText(glue, value);
    return text === undefined ? <Unglued name={value} /> : <>{text}</>;
  }
  return g ? <GluedOutput g={g} /> : <Unglued name={value} />;
}

/** ```{glue} name```, {glue:figure} (with its caption), {glue:any}, {glue:md}, {glue:math}: a value the notebook saved, as a block. */
function GlueBlock({ n, glue }: { n: MystNode; glue?: Record<string, Glued> }) {
  const key = String(n.args ?? "").trim();
  const [g] = glued(glue, key);
  if (!g) return <div className="my-4"><Unglued name={key} /></div>;
  if (n.name === "glue:md") return <Markdown text={glueMarkdown(g) ?? ""} numbered={false} />;
  if (n.name === "glue:math") {
    // its text/latex (sympy, IPython's Math), without the dollars around it; else its text
    const tex = g.out?.t === "latex" && typeof g.out.v === "string" ? g.out.v.trim().replace(/^\$\$?|\$\$?$/g, "") : (glueText(glue, key) ?? "");
    return <Markdown text={`$$\n${tex}\n$$`} numbered={false} />;
  }
  return (
    <figure className="my-6">
      <GluedOutput g={g} block />
      {n.name === "glue:figure" && n.value && (
        <figcaption className="mt-2 text-center text-[13px] text-ink-3">
          <Markdown text={String(n.value)} numbered={false} />
        </figcaption>
      )}
    </figure>
  );
}

/**
 * The cb: pictures of the page drawn in place (embedBudget.drawnEmbeds, a pass over the trees before
 * any is drawn): a page of several trees (a notebook's cells) gives one for them all; a MystTree given
 * none reads its own.
 */
export const EmbedsDrawnContext = createContext<WeakSet<MystNode> | undefined>(undefined);
/** How many embeds the texts above this one on its page drew (a claim's body, above its write-up): they share the cap. */
const EmbedsBeforeContext = createContext(0);

/** The embed a picture names, by its URL as written (only the map's own keys), drawn when the page's pass drew it. */
function embedOf(n: MystNode, embeds: Record<string, CbEmbed> | undefined, drawn: WeakSet<MystNode> | undefined): CbEmbed | undefined {
  const embed = own(embeds, embedKey(n, embeds));
  return embed && { ...embed, block: drawn?.has(n) === true };
}

/** Whether a node is inside a paragraph, heading, table cell or link: a cb: picture there is a link, never drawn. */
const InlineContext = createContext(false);

function InlineKids({ n }: { n: MystNode }) {
  return (
    <InlineContext.Provider value={true}>
      <Kids n={n} />
    </InlineContext.Provider>
  );
}

function Kids({ n }: { n: MystNode }) {
  return <>{(n.children ?? []).map((c, i) => <Node key={i} n={c} />)}</>;
}

function Node({ n }: { n: MystNode }): ReactNode {
  const { links, pipe, page, pages, glue, notebooks, cbLinks, cbEmbeds, untrusted: ctxUntrusted } = useContext(LinksContext);
  const isUntrusted = Boolean(site.untrusted || ctxUntrusted);
  const inline = useContext(InlineContext);
  const drawn = useContext(EmbedsDrawnContext);
  switch (n.type) {
    case "root":
    case "block":
      return <Kids n={n} />;
    case "text":
      return n.value;
    case "paragraph": {
      // a cb: picture alone in its paragraph: the asset, drawn in place (not inside a <p>)
      const only = n.children?.length === 1 && n.children[0].type === "image" ? n.children[0] : undefined;
      const embed = only ? embedOf(only, cbEmbeds, drawn) : undefined;
      if (only && embed?.block) return <CbEmbedView embed={embed} alt={only.alt ?? ""} />;
      return <p>{<InlineKids n={n} />}</p>;
    }
    case "heading": {
      const id = n.html_id ?? n.identifier;
      return createElement(`h${Math.min(6, n.depth ?? 2)}`, { id }, <InlineKids n={n} />);
    }
    case "emphasis":
      return <em><InlineKids n={n} /></em>;
    case "strong":
      return <strong><InlineKids n={n} /></strong>;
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
    case "htmlCode": // <code> in a write-up, whose words are its children (myst.ts, MADE_HERE)
      return <code><InlineKids n={n} /></code>;
    case "inlineCode":
      return <code>{n.value}</code>;
    case "mermaid": // a drawing in a language that nothing here draws: its text, as written
      return <CodeBlock code={n.value ?? ""} lang="mermaid" className="my-4" />;
    case "code":
      return <CodeBlock code={n.value ?? ""} lang={n.lang ?? "text"} className="my-4" />;
    case "blockquote":
      return <blockquote><Kids n={n} /></blockquote>;
    case "link":
      // Resolved cb: (or claim-local #key) cross-link via site.js lookup table: never intercepted by Anchor scroll
      if (cbLinks && typeof n.url === "string") {
        const cbTarget = own(cbLinks, n.url) ?? own(cbLinks, n.urlSource);
        if (cbTarget) {
          if (crossHref(cbTarget.href))
            return (
              <a href={crossHref(cbTarget.href)} title={cbTarget.tooltip ?? n.title}>
                <LinkText n={n} />
              </a>
            );
          return (
            <Link
              to={cbTarget.to as any}
              params={cbTarget.params as any}
              search={cbTarget.search as any}
              title={cbTarget.tooltip ?? n.title}
            >
              <LinkText n={n} />
            </Link>
          );
        }
      }
      // an anchor on this page: the URL's hash is the router's, so it is scrolled to, not followed
      if (typeof n.url === "string" && n.url.startsWith("#"))
        return (
          <Anchor id={safeDecode(n.url.slice(1))}>
            <Kids n={n} />
          </Anchor>
        );
      {
        const to = linked(n.url, n, links);
        if (to?.startsWith("page:")) {
          const [page, at] = inSite(to);
          return (
            <PageLink page={page} at={at} pipe={pipe} title={n.title}>
              {n.children?.length ? <Kids n={n} /> : own(pages, page) !== undefined ? pageTitle(page, own(pages, page)) : n.url}
            </PageLink>
          );
        }
        if (to?.startsWith("asset:") && to !== "asset:") {
          const [what, at] = inSite(to);
          const [kind, name] = what.split("/");
          return kind && name && pipe ? (
            <Link to={`/p/$pipe/${kind}/$name` as any} params={{ pipe, name } as any} search={{ at } as any} title={n.title}>
              <LinkText n={n} />
            </Link>
          ) : (
            <LinkText n={n} />
          );
        }
        if (to !== undefined && to !== "asset:")
          return (
            <a href={to} title={n.title} target="_blank" rel="noreferrer">
              <LinkText n={n} />
            </a>
          );
        // a {doc} role, or a link to a page by its name without ".md": one of the pipeline's site pages
        const named =
          page !== undefined && pages && typeof n.url === "string" && !/^[a-z][a-z0-9+.-]*:/i.test(n.url)
            ? resolveEntry(n.url.split("#")[0], page, [...Object.keys(pages), ...Object.keys(notebooks ?? {}).filter((k) => own(pages, k) === undefined)])[0]
            : undefined;
        const notebook = named && own(pages, named) === undefined ? own(notebooks, named) : undefined;
        if (notebook) return <NotebookLink id={notebook.id}>{n.children?.length ? <Kids n={n} /> : notebook.title}</NotebookLink>;
        if (named)
          return (
            <PageLink page={named} at={n.url.split("#")[1]} pipe={pipe} title={n.title}>
              {n.children?.length ? <Kids n={n} /> : pageTitle(named, own(pages, named))}
            </PageLink>
          );
        // a folder, or a file that is not there or not copied: this site has nothing to open, so its words alone
        if (to === "asset:") return <LinkText n={n} />;
      }
      return (
        <a href={safeUrl(n.url)} title={n.title} target={/^https?:/.test(n.url ?? "") ? "_blank" : undefined} rel="noreferrer">
          <LinkText n={n} />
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
      return createElement(n.header ? "th" : "td", { style: n.align ? { textAlign: n.align } : undefined, colSpan: n.colspan, rowSpan: n.rowspan }, <InlineKids n={n} />);
    case "image":
      {
        // a cb: picture anywhere else (in a sentence, a table, past the page's limit): a link to the asset, its alt the words
        // (MyST lifts a picture alone in its paragraph out of it: one met outside inline content stands alone)
        const embed = embedOf(n, cbEmbeds, drawn);
        if (embed) return <CbEmbedView embed={embed} alt={n.alt ?? ""} inline={inline} />;
        if (typeof n.url === "string" && /^cb:/i.test(n.url)) {
          // one the writer has no record to draw of: a link to it when the site has it, else its words
          const to = own(cbLinks, embedKey(n, cbLinks));
          if (to) {
            if (crossHref(to.href))
              return (
                <a href={crossHref(to.href)} title={to.tooltip ?? n.title}>
                  {n.alt || n.url}
                </a>
              );
            return (
              <Link to={to.to as any} params={to.params as any} search={to.search as any} title={to.tooltip ?? n.title}>
                {n.alt || n.url}
              </Link>
            );
          }
          return <em>{n.alt || n.url}</em>;
        }
        const to = linked(n.url, n, links);
        const src = to !== undefined && !isPage(to) ? to : safeUrl(n.url);
        // a site laid out from a store fetches nothing from elsewhere: a picture at a web address is said by its words
        if (isUntrusted && isRemote(src)) return <em>(picture: {n.alt || n.title || "not shown"})</em>;
        return <img src={src} alt={n.alt ?? ""} title={n.title} style={{ width: n.width }} className="my-4 max-w-full rounded-lg" />;
      }
    case "inlineMath":
      // a stranger's formula stays in a box of its own: \smash and \mathrlap would draw it over the rest of the page
      if (!n.html) return <code className="text-warn">{n.value}</code>;
      return boxedMath || isUntrusted ? <MathBox html={n.html} /> : <span dangerouslySetInnerHTML={{ __html: n.html }} />;
    case "math": {
      const id = n.html_id ?? n.identifier;
      return (
        <div id={id} className="my-5 flex items-center gap-3">
          <div className={cx("min-w-0 flex-1 overflow-x-auto overflow-y-hidden scrollbar-thin", (boxedMath || isUntrusted) && "[contain:paint]")} dangerouslySetInnerHTML={n.html ? { __html: n.html } : undefined}>
            {n.html ? undefined : <pre className="text-warn">{n.value}</pre>}
          </div>
          {n.enumerator && <span className="tnum shrink-0 text-[13px] text-ink-3">({n.enumerator})</span>}
        </div>
      );
    }
    case "crossReference":
      // a label this page does not have ({ref} to another document's): its text, as written
      if (!n.children?.length) return <span className="text-ink-2">{n.label ?? n.identifier}</span>;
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
    case "toc":
      // a toctree: the pages it names, as links. Sphinx's {contents} (a toc with no entries) draws nothing here
      return n.toctree && !n.toctree.hidden ? <Toctree t={n.toctree} /> : null;
    case "cite":
      // no bibliography: the citation as written (a bare @word in the text, or the key of a {cite} role)
      return n.role ? <span className="text-ink-2">[{n.label ?? n.identifier}]</span> : <>@{n.label ?? n.identifier}</>;
    case "citeGroup":
      return (
        <span className="text-ink-2">
          [{(n.children ?? []).map((c, i) => <span key={i}>{i > 0 && "; "}{c.label ?? c.identifier}</span>)}]
        </span>
      );
    case "html":
      return <span dangerouslySetInnerHTML={{ __html: htmlWithLinks(n.value ?? "", links, isUntrusted, pipe) }} />;
    case "comment":
    case "mystTarget":
    case "mystComment":
      return null;
    case "mystRole":
      if (typeof n.name === "string" && /^glue(:|$)/.test(n.name)) return <GlueRole name={n.name} value={n.value ?? ""} glue={glue} />;
    // falls through
    case "mystDirective":
      if (n.type === "mystDirective" && typeof n.name === "string" && /^glue(:|$)/.test(n.name)) return <GlueBlock n={n} glue={glue} />;
      // a directive or role nothing here knows: shown, plainly, rather than dropped
      return <code className="text-ink-3">{n.type === "mystRole" ? `{${n.name}}\`${n.value}\`` : `{${n.name}} ${n.args ?? ""}`}</code>;
    default:
      if (n.children) {
        const tag = typeof n.type === "string" && /^[a-z][a-z0-9]*$/.test(n.type) ? n.type : BLOCKISH.has(n.type) ? "div" : "span";
        // HTML elements the html plugin lifted into the tree (div, span, b, …)
        const safe = ["div", "span", "b", "i", "em", "strong", "p", "center", "small", "mark", "u", "s", "sub", "sup", "section", "figure", "figcaption", "ul", "ol", "li"].includes(tag) ? tag : "div";
        // a site laid out from a store takes no class from its HTML: this page's own classes could place it over the page
        return createElement(safe, { className: isUntrusted ? undefined : n.class }, <Kids n={n} />);
      }
      return n.value ?? null;
  }
}

export function MystTree({ node, className = "" }: { node: MystNode; className?: string }) {
  const given = useContext(EmbedsDrawnContext);
  const before = useContext(EmbedsBeforeContext);
  const { cbEmbeds } = useContext(LinksContext);
  const drawn = useMemo(() => given ?? drawnEmbeds([{ tree: node, embeds: cbEmbeds }], before).drawn, [given, node, cbEmbeds, before]);
  return (
    <EmbedsDrawnContext.Provider value={drawn}>
      <div className={`prose-cb ${className}`}>
        <Node n={node} />
      </div>
    </EmbedsDrawnContext.Provider>
  );
}

/** A text above another on the same page (a claim's body, above its write-up): what it draws counts toward the page's cap. */
export type EarlierText = { text?: string; cbEmbeds?: Record<string, CbEmbed> };

/**
 * A write-up, README or notebook cell, in MyST, as the Sphinx sites read it. A write-up's
 * relative links and pictures are given as *links* (the writer's docs_links or page_links).
 */
export function Markdown({
  text,
  className = "",
  numbered = true,
  earlier,
  ...given
}: { text: string; className?: string; numbered?: boolean; earlier?: EarlierText[] } & WriteUpLinks) {
  const myst = useMyst();
  if (!myst) return <div className="h-24 animate-pulse rounded-lg bg-surface-2" />;
  // the texts above it on its page drew so many: the page draws MAX_EMBEDS_PER_PAGE in all
  const before = earlier?.length
    ? drawnEmbeds(earlier.map((e) => ({ tree: e.text ? myst.parseMyst(e.text, numbered) : null, embeds: e.cbEmbeds }))).count
    : 0;
  const parsed = <MystTree node={myst.parseMyst(text, numbered)} className={className} />;
  const tree = before ? <EmbedsBeforeContext.Provider value={before}>{parsed}</EmbedsBeforeContext.Provider> : parsed;
  // what the caller gives is this write-up's; one given nothing (a glued figure's caption) reads its page's
  return Object.values(given).some((v) => v !== undefined) ? <LinksContext.Provider value={given}>{tree}</LinksContext.Provider> : tree;
}

