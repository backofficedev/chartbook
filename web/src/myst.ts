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
const oneNumberPlugin = () => (tree: MystNode) =>
  visitMath(tree, (m) => {
    if (m.value) for (const [re, to] of ONE_NUMBER) m.value = m.value.replace(re, to);
  });

function transform(text: string, numbered: boolean): MystNode {
  const file = new VFile();
  const tree = mystParse(text, {
    markdownit: { linkify: true, typographer: true },
    extensions: { strikethrough: true },
  } as any) as MystNode;
  // numbering is read from the page's frontmatter, as mystmd reads a page's own
  const state = new ReferenceState("page", { frontmatter: { numbering: { equation: { enabled: numbered } } } as any, vfile: file });
  unified()
    .use(basicTransformationsPlugin as any, { parser: mystParse })
    .use(htmlPlugin as any, {})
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
