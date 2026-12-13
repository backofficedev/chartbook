// Run with `npm test` (Node's own runner; Node 24 reads TypeScript as it is).
import assert from "node:assert/strict";
import { test } from "node:test";
import { closesOnly, opensOnly, parseMyst, renderMath, type MystNode } from "../src/myst.ts";

const strip = (n: MystNode): any => {
  const { position, ...rest } = n;
  if (rest.children) rest.children = rest.children.map(strip);
  return rest;
};
const text = (n: MystNode): string => (n.value ?? "") + (n.children ?? []).map(text).join("");
const blocks = (src: string) => strip(parseMyst(src)).children[0].children as MystNode[];
const find = (n: MystNode, type: string): MystNode | undefined =>
  n.type === type ? n : (n.children ?? []).map((c) => find(c, type)).find(Boolean);

test("inline raw HTML keeps what is between its tags", () => {
  const [p] = blocks("10<sup>th</sup>, H<sub>2</sub>O, <u>under</u>, <kbd>Ctrl</kbd>");
  for (const [type, inside] of [["superscript", "th"], ["subscript", "2"], ["underline", "under"], ["keyboard", "Ctrl"]]) {
    assert.equal(text(find(p, type)!), inside, type);
  }
  assert.equal(text(p), "10th, H2O, under, Ctrl");
});

test("a details block holds its Markdown body", () => {
  const all = blocks("<details><summary>More</summary>\n\n**md**\n\n</details>\n\nafter");
  assert.equal(all[0].type, "details");
  assert.equal(text(find(all[0], "summary")!), "More");
  assert.equal(text(find(all[0], "strong")!), "md");
  assert.equal(all.length, 2, "the body is inside, and what follows is after");
  assert.equal(text(all[1]), "after");
});

test("pairs nest, and an unclosed tag takes nothing", () => {
  const [p] = blocks('<span class="x">a <b>b</b> c</span> d');
  const span = find(p, "span")!;
  assert.equal(text(span), "a b c");
  assert.equal(text(p), "a b c d");
  const [q] = blocks("x <sup>never closed y");
  assert.equal(text(q), "x never closed y");
});

test("a tag that becomes no element moves nothing into what is before it", () => {
  for (const [src, before, inside] of [
    ["**a**<mark>b</mark> c", "strong", "b"],
    ["[l](http://x)<cite>c</cite>", "link", "c"],
    ["**n**<small>tiny</small>", "strong", "tiny"],
  ]) {
    const [p] = blocks(src);
    assert.ok(!text(find(p, before)!).includes(inside), src);
    assert.ok(text(p).includes(inside), src);
  }
  const all = blocks("- item\n\n<center>\n\ntext\n\n</center>");
  assert.equal(all[0].type, "list");
  assert.ok(all[0].children.every((c: MystNode) => c.type === "listItem"), "nothing lands in the list itself");
});

test("a toctree keeps its entries and options on its toc node", () => {
  const [toc] = blocks("```{toctree}\n:caption: Notes\n:maxdepth: 1\n:hidden:\n\ngoals.md\nMy data <data_sources>\n```");
  assert.equal(toc.type, "toc");
  assert.deepEqual(toc.toctree, {
    entries: [{ target: "goals.md" }, { title: "My data", target: "data_sources" }],
    caption: "Notes",
    hidden: true,
    glob: false,
    maxdepth: 1,
  });
  const [plain] = blocks(":::{toctree}\n:glob:\n\nnotes/*\n:::");
  assert.equal(plain.toctree.hidden, false);
  assert.equal(plain.toctree.glob, true);
  assert.deepEqual(plain.toctree.entries, [{ target: "notes/*" }]);
});

test("a bare @word is a citation with no role, drawn as written; a {cite} role's are marked", () => {
  const [p] = blocks("171 BVX/261 recession @3y. and {cite}`smith2020`");
  const cites: MystNode[] = [];
  const all = (n: MystNode) => (n.type === "cite" && cites.push(n), (n.children ?? []).forEach(all));
  all(p);
  assert.equal(cites.length, 2);
  assert.equal(cites[0].label, "3y");
  assert.equal(cites[0].role, undefined);
  assert.equal(cites[1].role, "cite");
});

test("a formula that tags its own rows keeps its align and takes no page number", () => {
  const math = (src: string) => strip(parseMyst(src)).children[0].children.filter((n: MystNode) => n.type === "math");
  const [tagged, plain] = math("\\begin{align}\na &= b \\tag{1}\\\\\nc &= d \\tag{2}\n\\end{align}\n\n$$\n\\begin{align}\nx &= 1\\\\\ny &= 2\n\\end{align}\n$$");
  assert.ok(!tagged.error, tagged.message);
  assert.ok(tagged.value.includes("\\begin{align}"));
  assert.equal(tagged.enumerator, undefined);
  assert.ok(plain.value.includes("\\begin{aligned}"), "one without \\tag is one numbered equation, as before");
  assert.equal(plain.enumerator, "1");
});

test("glue roles and directives reach the page as theirs; an unknown {ref} has no text of its own", () => {
  const [p] = blocks("from {glue:text}`stock_list` to {glue}`x` and {ref}`nowhere`");
  const role = find(p, "mystRole")!;
  assert.equal(role.name, "glue:text");
  assert.equal(role.value, "stock_list");
  const ref = find(p, "crossReference")!;
  assert.equal(ref.label, "nowhere");
  assert.ok(!ref.children?.length, "Myst.tsx draws its label");
  const [fig] = blocks("```{glue:figure} chart\nThe caption\n```");
  assert.equal(fig.type, "mystDirective");
  assert.equal(fig.args, "chart");
});

test("what an html node opens and closes", () => {
  assert.equal(opensOnly("<sup>"), "sup");
  assert.equal(opensOnly("<details><summary>More</summary>"), "details");
  assert.equal(opensOnly("<sup>th</sup>"), "");
  assert.equal(opensOnly("<br>"), "");
  assert.equal(opensOnly("<a><b>"), "");
  assert.equal(opensOnly("<i></i><b>"), "");
  assert.equal(closesOnly("</details>\n"), "details");
  assert.equal(closesOnly("</b></i>"), "");
});

test("a link to a name an object has of its own (constructor, __proto__) is a link, and stops nothing", () => {
  for (const name of ["constructor", "__proto__", "hasOwnProperty", "toString", "valueOf"]) {
    const tree = parseMyst(`see [x](${name}) and <a href="${name}">y</a>`);
    assert.ok(text(tree).includes("see"), name);
  }
});

test("a cb: picture keeps its URL as written, alone in its paragraph or in a sentence", () => {
  // MyST lifts a picture alone in its paragraph out of it: components/Myst.tsx draws one met outside inline content
  const [alone] = blocks("![Yields](cb:chart/yields)");
  assert.equal(alone.type, "image");
  const img = alone;
  assert.ok([img.url, img.urlSource].includes("cb:chart/yields"));
  assert.equal(img.alt, "Yields");
  const [inline] = blocks("See ![the fit](cb:claim/fit#beta) here.");
  const second = find(inline, "image")!;
  assert.ok([second.url, second.urlSource].includes("cb:claim/fit#beta"));
});

test("a table's math is KaTeX with no links and no thrown error", () => {
  assert.match(renderMath("\\beta_1"), /katex/);
  assert.doesNotMatch(renderMath("\\href{javascript:alert(1)}{x}"), /<a\b|href=/);
  assert.doesNotMatch(renderMath("\\url{https://example.com}"), /<a\b/);
  // an error is the formula's own text, in KaTeX's error colour, not an exception
  assert.doesNotThrow(() => renderMath("\\frac{"));
  // its own text is escaped
  assert.doesNotMatch(renderMath("\\text{<img src=x onerror=alert(1)>}"), /<img/);
});
