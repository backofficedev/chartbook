// MyST, parsed and transformed in the browser: the same syntax the Sphinx
// sites read (ChartBook's conf.py turns on amsmath, colon_fence, deflist,
// dollarmath, linkify, tasklist, …). The packages are the ones mystmd (Jupyter
// Book 2) is built from; the tree they make is drawn by components/Myst.tsx.

import { mystParse } from "myst-parser";
import {
  basicTransformationsPlugin,
  enumerateTargetsPlugin,
  footnotesPlugin,
  htmlPlugin,
  mathPlugin,
  ReferenceState,
  resolveReferencesPlugin,
} from "myst-transforms";
import katex from "katex";
import { unified } from "unified";
import { VFile } from "vfile";

export type MystNode = { type: string; children?: MystNode[]; value?: string; [k: string]: any };

const BREAK = "\n\n+++\n\n";

function visitMath(n: MystNode, f: (m: MystNode) => void) {
  if (n.type === "math") f(n);
  for (const c of n.children ?? []) visitMath(c, f);
}

/**
 * An amsmath environment is one numbered equation, as MathJax under Sphinx
 * shows it; KaTeX would number each row of `align`. Its row-numbering forms are
 * written as their unnumbered twins, so the page's (n) is the only number.
 */
const ONE_NUMBER: [RegExp, string][] = [
  [/\\(begin|end)\{align\*?\}/g, "\\$1{aligned}"],
  [/\\(begin|end)\{gather\*?\}/g, "\\$1{gathered}"],
  [/\\(begin|end)\{equation\*?\}/g, ""],
  [/\\(begin|end)\{multline\*?\}/g, "\\$1{gathered}"],
];
/** A formula that numbers its own rows with \tag: KaTeX allows one \tag in an `aligned`, so it keeps its environment and takes no page number. */
const OWN_TAGS = /\\tag\*?\s*\{/;
export const oneNumberPlugin = () => (tree: MystNode) =>
  visitMath(tree, (m) => {
    if (!m.value) return;
    if (OWN_TAGS.test(m.value)) {
      m.enumerated = false;
      return;
    }
    for (const [re, to] of ONE_NUMBER) m.value = m.value.replace(re, to);
  });

/**
 * A toctree, as the parser reads it, keeps its entries and options only on the directive, which
 * basicTransformationsPlugin lifts away: they are put on its `toc` node first, which
 * components/Myst.tsx draws as a list of links to the pages it names.
 */
export function tocEntries(body: string): { title?: string; target: string }[] {
  const entries: { title?: string; target: string }[] = [];
  for (const line of (body ?? "").split(/\r?\n/)) {
    const entry = line.trim();
    if (!entry || entry.startsWith(":")) continue;
    const titled = /^(.*\S)\s*<([^<>]+)>$/.exec(entry);
    entries.push(titled ? { title: titled[1], target: titled[2].trim() } : { target: entry });
  }
  return entries;
}

export const keepTocEntriesPlugin = () => (tree: MystNode) =>
  visitParents(tree, (parent) => {
    // a {cite} role's citations are marked as the role's: a bare @word is a cite node too, and is drawn as written
    if (parent.type === "mystRole" && /^cite(:|$)/.test(String(parent.name))) {
      const mark = (n: MystNode) => {
        if (n.type === "cite") n.role = parent.name;
        for (const c of n.children ?? []) mark(c);
      };
      for (const c of parent.children!) mark(c);
      return;
    }
    if (parent.type !== "mystDirective" || parent.name !== "toctree") return;
    const options = parent.options ?? {};
    for (const toc of parent.children!) {
      if (toc.type !== "toc") continue;
      toc.toctree = {
        entries: tocEntries(parent.value ?? ""),
        caption: typeof options.caption === "string" ? options.caption : undefined,
        hidden: options.hidden != null && options.hidden !== false,
        glob: options.glob != null && options.glob !== false,
        maxdepth: Number.parseInt(String(options.maxdepth ?? ""), 10) || undefined,
      };
    }
  });

/*
 * Raw HTML split across nodes: "10<sup>th</sup>" is parsed as three, the
 * opening tag, the text and the closing tag, and htmlPlugin turns each html
 * node into elements on its own: the <sup> comes out empty, the </sup> is
 * dropped, and "th" is left outside. Same for a <details> whose body is
 * Markdown, between blank lines. So before htmlPlugin, a lone opening tag is
 * marked and a lone closing tag becomes a marker; after it, what lies between
 * a pair of markers is moved into the element the opening tag became.
 */
const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"]);
const TAG = /<(\/?)([a-zA-Z][\w-]*)\b[^>]*?(\/?)>/g;

/** The element an html node opens and leaves open, as its one outermost element; "" when it opens none or more than one. */
export function opensOnly(html: string): string {
  if (/<!--|<!\[CDATA\[/.test(html)) return "";
  const stack: string[] = [];
  let outer = 0; // how many elements are opened at the top
  for (const m of html.matchAll(TAG)) {
    const [, close, raw, self] = m;
    const name = raw.toLowerCase();
    if (VOID.has(name) || self) {
      if (!stack.length) outer++;
      continue;
    }
    if (close) {
      if (stack[stack.length - 1] !== name) return "";
      stack.pop();
    } else {
      if (!stack.length) outer++;
      stack.push(name);
    }
  }
  return stack.length === 1 && outer === 1 && /^\s*</.test(html) ? stack[0] : "";
}

/** The element an html node only closes; "" when it is anything else. */
export function closesOnly(html: string): string {
  const m = /^\s*<\/([a-zA-Z][\w-]*)\s*>\s*$/.exec(html);
  return m ? m[1].toLowerCase() : "";
}

function visitParents(n: MystNode, f: (parent: MystNode) => void) {
  if (!n.children) return;
  f(n);
  for (const c of n.children) visitParents(c, f);
}

const START = "chartbookHtmlStart";
const OPEN = "chartbookHtmlOpen";
const CLOSE = "chartbookHtmlClose";

/**
 * Before htmlPlugin: markers on either side of each html node that only opens
 * an element, and one in place of each that only closes one. Both sides, as
 * htmlPlugin makes no element of some tags (mark, small, cite, …): what is
 * between the markers then is not one element, and nothing is moved.
 */
export const markHtmlPairsPlugin = () => (tree: MystNode) =>
  visitParents(tree, (parent) => {
    const out: MystNode[] = [];
    for (const c of parent.children!) {
      const opens = c.type === "html" ? opensOnly(c.value ?? "") : "";
      const closes = c.type === "html" ? closesOnly(c.value ?? "") : "";
      if (closes) out.push({ type: CLOSE, tag: closes });
      else if (opens) out.push({ type: START }, c, { type: OPEN, tag: opens });
      else out.push(c);
    }
    parent.children = out;
  });

/** After htmlPlugin: what is between an opening marker and its closing one goes into the one element the opening tag became; markers left unpaired are dropped. */
export const joinHtmlPairsPlugin = () => (tree: MystNode) => {
  const join = (parent: MystNode) => {
    const kids = parent.children!;
    const out: MystNode[] = [];
    for (let i = 0; i < kids.length; i++) {
      const c = kids[i];
      if (c.type === CLOSE || c.type === START) continue;
      if (c.type !== OPEN) {
        out.push(c);
        continue;
      }
      let depth = 0;
      let end = -1;
      for (let j = i + 1; j < kids.length; j++) {
        if (kids[j].type === OPEN && kids[j].tag === c.tag) depth++;
        else if (kids[j].type === CLOSE && kids[j].tag === c.tag && depth-- === 0) {
          end = j;
          break;
        }
      }
      // the opening tag's element: the one node between its two markers
      const start = kids.slice(0, i).map((k) => k.type).lastIndexOf(START);
      const made = start < 0 ? [] : kids.slice(start + 1, i);
      const element = made.length === 1 ? made[0] : undefined;
      if (end < 0 || !element || !Array.isArray(element.children) || out[out.length - 1] !== element) continue;
      element.children.push(...kids.slice(i + 1, end));
      i = end;
    }
    parent.children = out;
  };
  // the innermost first would join a pair inside one not joined yet: so from the top, again into what was joined
  const walk = (n: MystNode) => {
    if (!n.children) return;
    join(n);
    for (const c of n.children) walk(c);
  };
  walk(tree);
};

function transform(text: string, numbered: boolean): MystNode {
  const file = new VFile();
  const tree = mystParse(text, {
    markdownit: { linkify: true, typographer: true },
    extensions: { strikethrough: true },
  } as any) as MystNode;
  // numbering is read from the page's frontmatter, as mystmd reads a page's own
  const state = new ReferenceState("page", { frontmatter: { numbering: { equation: { enabled: numbered } } } as any, vfile: file });
  // Its targets by name in a table with no prototype: a link to `constructor` or `__proto__` found
  // Object.prototype's, and the whole page stopped on it
  (state as any).targets = Object.create(null);
  unified()
    .use(keepTocEntriesPlugin as any)
    .use(basicTransformationsPlugin as any, { parser: mystParse })
    .use(markHtmlPairsPlugin as any)
    .use(htmlPlugin as any, {})
    .use(joinHtmlPairsPlugin as any)
    .use(oneNumberPlugin as any)
    .use(mathPlugin as any, { macros: {} })
    .use(footnotesPlugin as any)
    .use(enumerateTargetsPlugin as any, { state })
    .use(resolveReferencesPlugin as any, { state })
    .runSync(tree as any, file);
  if (!numbered) visitMath(tree, (m) => delete m.enumerator);
  return tree;
}

const cache = new Map<string, MystNode>();

/**
 * One write-up: a tree whose children are the document's blocks. A code
 * cell's output passes numbered=false: its formulas take no equation numbers
 * (they would restart at 1, beside the notebook's own).
 */
export function parseMyst(text: string, numbered = true): MystNode {
  const k = (numbered ? "n:" : "u:") + text;
  let t = cache.get(k);
  if (!t) {
    t = transform(text, numbered);
    cache.set(k, t);
  }
  return t;
}

/**
 * A notebook's markdown cells, parsed as ONE document, so equation numbers run
 * on and a reference in one cell finds a label in another (as in myst-nb). The
 * result has one entry per given text, in order; code cells pass "".
 */
export function parseCells(texts: string[]): MystNode[] {
  const tree = transform(texts.map((t) => t || "<!-- cell -->").join(BREAK), true);
  const blocks = (tree.children ?? []).filter((n) => n.type === "block");
  if (blocks.length === texts.length) return blocks;
  // a cell that itself held +++ would shift the blocks: parse one by one instead
  return texts.map((t) => ({ type: "block", children: t ? parseMyst(t).children : [] }));
}

/** Text from a LaTeX output (IPython's Math and Latex, sympy): one whole formula is set as display math; \( \) and \[ \] become MyST dollars. */
export function latexOutputAsMyst(src: string) {
  const s = src.trim();
  const whole = /^\$\$?([^$]+)\$\$?$/.exec(s);
  if (whole) return `$$\n${whole[1].trim()}\n$$`;
  return s
    .replace(/\\\[([\s\S]*?)\\\]/g, (_, m) => `\n$$\n${m}\n$$\n`)
    .replace(/\\\(([\s\S]*?)\\\)/g, (_, m) => `$${m}$`);
}

/**
 * One formula of a table's cell (chartbook.texir's math run), as KaTeX's HTML. KaTeX is held to
 * what a table needs: no \\href or \\url (trust), a bounded expansion and size, and an error
 * shown as the formula's own text rather than thrown.
 */
export function renderMath(tex: string, displayMode = false): string {
  return katex.renderToString(String(tex).slice(0, 2000), { displayMode, trust: false, maxExpand: 100, maxSize: 10, throwOnError: false, strict: "ignore" });
}
