// A pipeline's own site pages (its site_dir): their titles, how a toctree's entry names one, and
// the navigation the writer reads from index_toc.md (chartbook.writers.react.site_navigation).
// Nothing here draws: components/Myst.tsx and pages/PipelinePage.tsx do.

/** A site page's title: its first heading, or its file's name. */
export function pageTitle(path: string, text: string | undefined) {
  const heading = /^#\s+(.+)$/m.exec(text ?? "")?.[1];
  return (heading ?? path.split("/").pop()!.replace(/\.md$/, "").replace(/[-_]/g, " ")).replace(/[*_`]/g, "").trim();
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

/** A value myst-nb glued: its text/plain, and the output it shows as. */
export type Glued = { text?: string; out?: { t: string; [k: string]: unknown } };

/**
 * A number formatted by a Python format spec, the part after ":" in {glue:text}`name:.1f`:
 * fill and alignment, sign, ",", width, precision and the types f, e, g, %, d. undefined when the
 * spec is not one of these.
 */
export function pyFormat(value: number, spec: string, isInt = false): string | undefined {
  try {
    return formatted(value, spec, isInt);
  } catch {
    return undefined; // a precision past what JavaScript formats: the value's own text instead
  }
}

/** The digits of |v| to *digits* significant places, as "d.ddd" and its exponent: toExponential's parts. */
function sci(v: number, digits?: number): [string, number] {
  const [mant, exp] = v.toExponential(digits === undefined ? undefined : digits - 1).split("e");
  return [mant, Number(exp)];
}

function expText(mant: string, exp: number, alt: boolean) {
  const m = alt || !mant.includes(".") ? mant : mant.replace(/\.?0+$/, "");
  return `${m}e${exp < 0 ? "-" : "+"}${String(Math.abs(exp)).padStart(2, "0")}`;
}

/**
 * Python's general format of |v| (types g and none): fixed while the exponent is at least -4 and
 * below *limit*, else with one. *digits* undefined is repr's shortest; *pointZero* keeps a ".0".
 */
function general(v: number, digits: number | undefined, limit: number, alt: boolean, pointZero: boolean) {
  const [mant, exp] = sci(v, digits);
  if (exp < -4 || exp >= limit) return expText(mant, exp, alt);
  const places = digits === undefined ? Math.max(0, mant.replace(/^\d\.?/, "").length - exp) : Math.max(0, digits - 1 - exp);
  let body = v.toFixed(places);
  if (!alt && body.includes(".")) body = body.replace(/\.?0+$/, "");
  if (pointZero && !body.includes(".")) body += ".0";
  return body;
}

function formatted(value: number, spec: string, isInt: boolean): string | undefined {
  const m = /^(?:(.)?([<>^=]))?([+\- ])?(#)?(0)?(\d+)?([,_])?(?:\.(\d+))?([eEfFgGdn%])?$/.exec(spec);
  if (!m || !Number.isFinite(value)) return undefined;
  const [, fill = " ", align, sign = "-", alt, zero, width, group, precision, type] = m;
  const p = precision === undefined ? undefined : Number(precision);
  let v = Math.abs(value);
  let body: string;
  switch (type) {
    case "%":
      v *= 100;
      body = v.toFixed(p ?? 6);
      break;
    case "f":
    case "F":
      body = v.toFixed(p ?? 6);
      break;
    case "e":
    case "E":
      body = v.toExponential(p ?? 6).replace(/e([+-])(\d)$/, "e$10$2");
      if (type === "E") body = body.toUpperCase();
      break;
    case "d":
    case "n":
      if (!Number.isInteger(value)) return undefined;
      body = String(v);
      break;
    case "g":
    case "G":
      body = general(v, Math.max(1, p ?? 6), Math.max(1, p ?? 6), !!alt, false);
      if (type === "G") body = body.toUpperCase();
      break;
    case undefined:
      if (isInt) {
        if (p !== undefined) return undefined; // Python: no precision for an integer
        body = String(v);
      } else if (p === undefined) body = general(v, undefined, 16, false, true);
      else body = general(v, Math.max(1, p), Math.max(1, p), !!alt, true);
      break;
    default:
      return undefined;
  }
  if (group) {
    const [int, frac] = body.split(".");
    body = int.replace(/\B(?=(\d{3})+(?!\d))/g, group) + (frac !== undefined ? "." + frac : "");
  }
  if (type === "%") body += "%";
  const signText = value < 0 || Object.is(value, -0) ? "-" : sign === "+" ? "+" : sign === " " ? " " : "";
  const w = width ? Number(width) : 0;
  if (zero && !align && body.length + signText.length < w) body = body.padStart(w - signText.length, "0");
  let out = signText + body;
  if (out.length < w) {
    const pad = fill.repeat(w - out.length);
    const how = align ?? (type === undefined && Number.isNaN(Number(out)) ? "<" : ">");
    if (how === "<") out += pad;
    else if (how === "^") out = pad.slice(0, Math.floor(pad.length / 2)) + out + pad.slice(Math.floor(pad.length / 2));
    else if (how === "=") out = signText + pad + body;
    else out = pad + out;
  }
  return out;
}

/** The value a glue role or directive names, and the format spec after its ":" (a name may hold ":" itself). */
export function glued(glue: Record<string, Glued> | undefined, written: string): [Glued | undefined, string] {
  const whole = written.trim();
  if (glue?.[whole]) return [glue[whole], ""];
  const at = whole.lastIndexOf(":");
  return at > 0 ? [glue?.[whole.slice(0, at).trim()], whole.slice(at + 1).trim()] : [undefined, ""];
}

/**
 * What {glue:text}`name:spec` shows, as myst-nb shows it: the value's text/plain without its
 * quotes, and a number formatted by the spec. undefined when nothing is glued by that name.
 */
export function glueText(glue: Record<string, Glued> | undefined, written: string): string | undefined {
  const [g, spec] = glued(glue, written);
  if (!g || typeof g.text !== "string") return undefined;
  const text = g.text.replace(/^'+|'+$/g, "");
  if (!spec) return text;
  const n = Number(text);
  return text.trim() !== "" && Number.isFinite(n) ? (pyFormat(n, spec, /^\s*[+-]?\d+\s*$/.test(text)) ?? text) : text;
}
