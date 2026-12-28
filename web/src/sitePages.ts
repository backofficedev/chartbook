// A pipeline's own site pages (its site_dir): their titles, how a toctree's entry names one, and
// the navigation the writer reads from index_toc.md (chartbook.writers.react.site_navigation).
// Nothing here draws: components/Myst.tsx and pages/PipelinePage.tsx do.
import { own } from "./own.ts";
import { withoutMarkers } from "./text.ts";

/** A site page's title: its first heading, or its file's name. */
export function pageTitle(path: string, text: string | undefined) {
  const heading = /^#\s+(.+)$/m.exec(text ?? "")?.[1];
  const titled = heading !== undefined ? withoutMarkers(heading).trim() : "";
  return titled || path.split("/").pop()!.replace(/\.md$/, "").replace(/[-_]/g, " ").trim();
}

/** A path with its `.` and `..` parts resolved; null when it climbs out of the site folder. */
function normalized(path: string): string | null {
  const out: string[] = [];
  for (const part of path.split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") {
      if (!out.length) return null;
      out.pop();
    } else out.push(part);
  }
  return out.join("/");
}

const DOC_SUFFIX = /\.(md|ipynb|rst|txt)$/i;

/** Whether a toctree entry is a web address rather than a page: Sphinx's own test. */
export function isWebEntry(target: string) {
  return /^[a-zA-Z][a-zA-Z0-9+.-]*:\/\//.test(target) || target.startsWith("mailto:");
}

/**
 * A toctree glob as Sphinx reads it: "*" and "?" within one folder, "**" across folders, "[...]" a
 * class of characters but "/", and a "[" with no "]" the character itself.
 */
export function globPattern(pattern: string): RegExp {
  let out = "";
  let i = 0;
  const n = pattern.length;
  while (i < n) {
    const c = pattern[i++];
    if (c === "*") {
      if (pattern[i] === "*") {
        i++;
        out += ".*";
      } else out += "[^/]*";
    } else if (c === "?") out += "[^/]";
    else if (c === "[") {
      let j = i;
      if (pattern[j] === "!") j++;
      if (pattern[j] === "]") j++;
      while (j < n && pattern[j] !== "]") j++;
      if (j >= n) out += "\\[";
      else {
        let stuff = pattern.slice(i, j).replace(/[\\\]]/g, "\\$&");
        i = j + 1;
        if (stuff.startsWith("!")) stuff = "^/" + stuff.slice(1);
        else if (stuff.startsWith("^")) stuff = "\\" + stuff;
        out += `[${stuff}]`;
      }
    } else out += c.replace(/[.*+?^${}()|[\]\\/-]/g, "\\$&");
  }
  try {
    return new RegExp(`^${out}$`);
  } catch {
    return /(?!)/; // matches nothing
  }
}

/**
 * The site pages a toctree entry names, written on page *from* (a path in the site folder): as
 * Sphinx reads a document's name, relative to that page's folder, or to the site folder with a
 * leading "/", with or without its ".md". A *glob* entry names every page it matches, sorted, but
 * the page it is written on. None for "self", a web address, or a page the site does not have.
 */
export function resolveEntry(target: string, from: string, pages: string[], glob = false): string[] {
  const t = target.trim();
  if (!t || t === "self" || isWebEntry(t)) return [];
  const folder = from.includes("/") ? from.slice(0, from.lastIndexOf("/") + 1) : "";
  const name = normalized(t.startsWith("/") ? t.slice(1) : folder + t);
  if (name === null) return [];
  const bare = name.replace(DOC_SUFFIX, "");
  if (glob && /[*?[]/.test(bare)) {
    const pattern = globPattern(bare);
    return pages.filter((p) => p !== from && pattern.test(p.replace(DOC_SUFFIX, ""))).sort();
  }
  const page = pages.find((p) => p === name) ?? pages.find((p) => p.replace(DOC_SUFFIX, "") === bare);
  return page ? [page] : [];
}

/**
 * Each entry of a toctree written on page *from* with the pages it names, as Sphinx lists them: an
 * untitled entry with "*", "?" or "[" in a :glob: toctree names every page it matches that no entry
 * before it named; a titled one is never a pattern. (The writer's react_nav.toctree_entries.)
 */
export function toctreeEntries(entries: { title?: string; target: string }[], from: string, pages: string[], glob = false) {
  const pool = new Set(pages.filter((p) => p !== from));
  return entries.map((e) => {
    const pattern = glob && !e.title && !isWebEntry(e.target.trim()) && /[*?[]/.test(e.target);
    const found = pattern ? resolveEntry(e.target, from, [...pool], true) : resolveEntry(e.target, from, pages);
    for (const p of found) pool.delete(p);
    return { ...e, found, pattern };
  });
}

/** One entry of the pipeline's navigation: a page, with the pages its own toctrees list under it. */
export type NavItem = { page?: string; notebook?: string; url?: string; title?: string; children?: NavItem[] };

/** One of the pipeline's notebooks, as a toctree names it (the writer's site_notebooks): its record's ID and name. */
export type SiteNotebook = { id: string; title: string };

/** The route of a notebook record's page, by its ID: as data.ts's linkOf gives it, without the site's records. */
export function notebookRoute(id: string) {
  return {
    to: "/p/$pipe/notebook/$name",
    params: { pipe: id.split(":")[0].split("/").join("--"), name: id.split(":").pop()!.split("/").pop()! },
  };
}
/** A group of the navigation: one toctree of index_toc.md, under its caption, or a folder's pages. */
export type NavGroup = { caption?: string; items: NavItem[] };

/** Every page of the navigation, in its order: for the previous and next page. */
export function navOrder(groups: NavGroup[] | undefined): string[] {
  const out: string[] = [];
  const walk = (items: NavItem[]) => {
    for (const it of items) {
      if (it.page && !out.includes(it.page)) out.push(it.page);
      if (it.children) walk(it.children);
    }
  };
  for (const g of groups ?? []) walk(g.items);
  return out;
}

/** The caption of the group a page is listed in; undefined when it is in none or in one without a caption. */
export function groupOf(groups: NavGroup[] | undefined, page: string): NavGroup | undefined {
  return (groups ?? []).find((g) => navOrder([g]).includes(page));
}

// --- glue: a notebook's saved values, pasted where its markdown names them (myst-nb's glue) ---

/**
 * A value myst-nb glued: its text/plain, the output it shows as, and its text as myst-nb pastes it by
 * each format spec the notebook's markdown asks for ("" for none): formatted by the writer, in Python
 * (glue_plain_text), so a number reads as it does on the Sphinx site.
 */
export type Glued = { text?: string; out?: { t: string; [k: string]: unknown }; formats?: Record<string, string>; md?: string };

/** What {glue:md} pastes: the value's text/markdown, else its text. */
export function glueMarkdown(g: Glued): string | undefined {
  if (typeof g.md === "string") return g.md;
  return g.out?.t === "md" && typeof g.out.v === "string" ? g.out.v : plainText(g);
}

/** The value a glue role or directive names, and the format spec after its ":" (a name may hold ":" itself). */
export function glued(glue: Record<string, Glued> | undefined, written: string): [Glued | undefined, string] {
  const whole = written.trim();
  const value = own(glue, whole);
  if (value) return [value, ""];
  const at = whole.lastIndexOf(":");
  return at > 0 ? [own(glue, whole.slice(0, at).trim()), whole.slice(at + 1)] : [undefined, ""];
}

/** A glued value's text as myst-nb pastes it with no spec: a string without its quotes. */
export function plainText(g: Glued): string | undefined {
  return g.formats?.[""] ?? g.text;
}

/**
 * What {glue:text}`name:spec` shows, as myst-nb shows it: the writer's text for that spec, else the
 * value's text as written (myst-nb pastes nothing for a spec it cannot apply). undefined when nothing
 * is glued by that name.
 */
export function glueText(glue: Record<string, Glued> | undefined, written: string): string | undefined {
  const [g, spec] = glued(glue, written);
  if (!g || typeof g.text !== "string") return undefined;
  return own(g.formats, spec) ?? plainText(g);
}
