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
import { holdsALink } from "./text.ts";
import { unified } from "unified";
import { VFile } from "vfile";

// myst-transforms draws each formula with this same KaTeX and gives it no bound: "\rule{1em}{9999em}" made a page
// hundreds of thousands of pixels tall. A bound for every formula, which one that names its own keeps
const draw = katex.renderToString;
katex.renderToString = (tex, options) => draw(tex, { maxSize: 50, ...options });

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

/**
 * The parser takes a task's box off its text only in a tight list; in a loose
 * one (a blank line between items, or an item of two paragraphs) the box stays
 * in the paragraph as an <input>, which no page draws. It is the item's here.
 */
export const looseTasksPlugin = () => (tree: MystNode) =>
  visitParents(tree, (parent) => {
    if (parent.type !== "listItem" || typeof parent.checked === "boolean") return;
    const first = parent.children![0];
    const box = first?.type === "paragraph" ? first.children?.[0] : undefined;
    if (box?.type !== "html" || !/^<input class="task-list-item-checkbox"/.test(box.value ?? "")) return;
    parent.checked = / checked=/.test(box.value!);
    first.children = first.children!.slice(1);
    const next = first.children[0];
    if (next?.type === "text") next.value = (next.value ?? "").replace(/^\s+/, "");
  });

const START = "chartbookHtmlStart";
const OPEN = "chartbookHtmlOpen";
/** The elements htmlPlugin makes nothing of while they are empty, and what each is */
const MADE_HERE: Record<string, string> = { strong: "strong", b: "strong", em: "emphasis", i: "emphasis", code: "htmlCode", del: "delete", s: "delete" };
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
      // htmlPlugin drops an empty one of these, and with it what makes its words bold: it is made here
      else if (MADE_HERE[opens]) out.push({ type: START }, { type: MADE_HERE[opens], children: [] }, { type: OPEN, tag: opens });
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

const AMS_ENV = "(?:equation|align|gather|multline|flalign|alignat)\\*?";
const AMS_BEGIN = new RegExp(`^\\s*\\\\begin\\{(${AMS_ENV})\\}`);

function findCodeSpanEnd(s: string, start: number): number {
  let ticks = 0;
  while (start + ticks < s.length && s[start + ticks] === "`") ticks++;
  let i = start + ticks;
  while (i < s.length) {
    if (s[i] === "`") {
      let run = 0;
      while (i + run < s.length && s[i + run] === "`") run++;
      if (run === ticks) return i + run;
      i += run;
    } else {
      i++;
    }
  }
  return -1;
}

function findInlineDoubleDollarEnd(s: string, start: number): number {
  let i = start;
  while (i < s.length) {
    if (s[i] === "\\") {
      i += 2;
      continue;
    }
    if (s[i] === "`") {
      const end = findCodeSpanEnd(s, i);
      i = end >= 0 ? end : i + 1;
      continue;
    }
    if (s[i] === "$" && s[i + 1] === "$") return i + 2;
    i++;
  }
  return -1;
}

function findClosingSingleDollar(s: string, start: number): number {
  let i = start;
  while (i < s.length) {
    if (s[i] === "\\") {
      i += 2;
      continue;
    }
    if (s[i] === "`") {
      const end = findCodeSpanEnd(s, i);
      i = end >= 0 ? end : i + 1;
      continue;
    }
    if (s[i] === "$") {
      if (s[i + 1] === "$") {
        i += 2;
        continue;
      }
      return i;
    }
    i++;
  }
  return -1;
}

function escapeParagraphDollars(para: string, literal: string): string {
  let out = "";
  let i = 0;
  while (i < para.length) {
    const ch = para[i];
    if (ch === "\\") {
      out += para.slice(i, i + 2);
      i += 2;
      continue;
    }
    if (ch === "`") {
      const end = findCodeSpanEnd(para, i);
      if (end >= 0) {
        out += para.slice(i, end);
        i = end;
      } else {
        let run = 0;
        while (i + run < para.length && para[i + run] === "`") run++;
        out += para.slice(i, i + run);
        i += run;
      }
      continue;
    }
    if (ch === "$") {
      if (para[i + 1] === "$") {
        const end = findInlineDoubleDollarEnd(para, i + 2);
        if (end >= 0) {
          out += para.slice(i, end);
          i = end;
          continue;
        }
      }
      const prev = i > 0 ? para[i - 1] : "";
      const next = i + 1 < para.length ? para[i + 1] : "";
      if (/[0-9]/.test(prev) || !next || /\s/.test(next)) {
        out += literal;
        i++;
        continue;
      }
      const end = findClosingSingleDollar(para, i + 1);
      if (end < 0) {
        out += literal;
        i++;
        continue;
      }
      const beforeEnd = para[end - 1];
      const afterEnd = end + 1 < para.length ? para[end + 1] : "";
      const body = para.slice(i + 1, end);
      const validMath =
        body.length > 0 &&
        !/\s/.test(beforeEnd) &&
        !/[0-9]/.test(afterEnd) &&
        // "[r_i](1+g)" is part of a formula; "[margins](cb:chart/margins)" between two prices is a link
        !holdsALink(body);
      if (validMath) {
        out += para.slice(i, end + 1);
        i = end + 1;
      } else {
        out += literal;
        i++;
      }
      continue;
    }
    out += ch;
    i++;
  }
  return out;
}

/**
 * Escapes currency/literal `$` signs outside code fences, display math, inline
 * code, and genuine `$...$` inline math so `markdown-it-dollarmath` does not
 * swallow financial prose or `cb:` links between two dollar amounts.
 *
 * @param literal What each is written as. Code in a deep fence or by its indent, and a block of HTML, are not told from
 * prose here, and there a backslash is shown: `parsed` writes a character of its own, and puts the dollars back.
 */
export function escapeCurrencyDollars(text: string, literal = "\\$"): string {
  const parts = text.split(/(\r?\n)/);
  const lines: string[] = [];
  const eols: string[] = [];
  for (let i = 0; i < parts.length; i += 2) {
    lines.push(parts[i]);
    eols.push(parts[i + 1] ?? "");
  }

  let out = "";
  let fenceChar = "";
  let fenceLen = 0;
  let inDisplayMath = false;
  const amsStack: string[] = [];
  let paraIndices: number[] = [];

  const flushParagraph = () => {
    if (!paraIndices.length) return;
    let para = "";
    for (const idx of paraIndices) para += lines[idx] + eols[idx];
    out += escapeParagraphDollars(para, literal);
    paraIndices = [];
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const eol = eols[i];

    if (fenceChar) {
      out += line + eol;
      const closeMatch = /^\s{0,3}(`{3,}|~{3,})\s*$/.exec(line);
      if (closeMatch && closeMatch[1][0] === fenceChar && closeMatch[1].length >= fenceLen) {
        fenceChar = "";
        fenceLen = 0;
      }
      continue;
    }

    if (inDisplayMath) {
      out += line + eol;
      if (/^\s*\$\$\s*$/.test(line)) inDisplayMath = false;
      continue;
    }

    if (amsStack.length) {
      out += line + eol;
      const beginMatch = AMS_BEGIN.exec(line);
      if (beginMatch) amsStack.push(beginMatch[1]);
      const expected = amsStack[amsStack.length - 1];
      const escapedEnv = expected.replace("*", "\\*");
      if (new RegExp(`\\\\end\\{${escapedEnv}\\}`).test(line)) amsStack.pop();
      continue;
    }

    const fenceMatch = /^\s{0,3}(`{3,}|~{3,})/.exec(line);
    if (fenceMatch && (fenceMatch[1][0] === "~" || !line.slice(fenceMatch[0].length).includes("`"))) {
      flushParagraph();
      fenceChar = fenceMatch[1][0];
      fenceLen = fenceMatch[1].length;
      out += line + eol;
      continue;
    }

    if (/^\s*\$\$\s*$/.test(line)) {
      flushParagraph();
      inDisplayMath = true;
      out += line + eol;
      continue;
    }

    const beginMatch = AMS_BEGIN.exec(line);
    if (beginMatch) {
      flushParagraph();
      const env = beginMatch[1];
      const escapedEnv = env.replace("*", "\\*");
      if (!new RegExp(`\\\\end\\{${escapedEnv}\\}`).test(line)) amsStack.push(env);
      out += line + eol;
      continue;
    }

    if (/^\s*$/.test(line)) {
      flushParagraph();
      out += line + eol;
      continue;
    }

    paraIndices.push(i);
  }
  flushParagraph();
  return out;
}

/** The text as the parser reads it, with each dollar that is money a dollar again wherever it stands: in code and in HTML too. */
function parsed(text: string): MystNode {
  // a character of the private range that the text does not have: to the parser it is a letter like any other
  let mark = 0xe000;
  while (text.includes(String.fromCharCode(mark))) mark++;
  const literal = String.fromCharCode(mark);
  const written = escapeCurrencyDollars(text, literal);
  const tree = mystParse(written, {
    markdownit: { linkify: true, typographer: true },
    extensions: { strikethrough: true },
  } as any) as MystNode;
  if (written === text) return tree;
  const inAddress = encodeURIComponent(literal);
  const back = (value: unknown): unknown => {
    if (typeof value === "string") return value.replaceAll(literal, "$").replaceAll(inAddress, "$");
    if (Array.isArray(value)) return value.map(back);
    if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, back(v)]));
    return value;
  };
  return back(tree) as MystNode;
}

function transform(text: string, numbered: boolean): MystNode {
  const file = new VFile();
  const tree = parsed(text);
  // numbering is read from the page's frontmatter, as mystmd reads a page's own
  const state = new ReferenceState("page", { frontmatter: { numbering: { equation: { enabled: numbered } } } as any, vfile: file });
  // Its targets by name in a table with no prototype: a link to `constructor` or `__proto__` found
  // Object.prototype's, and the whole page stopped on it
  (state as any).targets = Object.create(null);
  unified()
    .use(keepTocEntriesPlugin as any)
    .use(basicTransformationsPlugin as any, { parser: mystParse })
    .use(looseTasksPlugin as any)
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
