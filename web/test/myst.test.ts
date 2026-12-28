// Run with `npm test` (Node's own runner; Node 24 reads TypeScript as it is).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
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

const collect = (n: MystNode, type: string, acc: MystNode[] = []): MystNode[] => {
  if (n.type === type) acc.push(n);
  for (const c of n.children ?? []) collect(c, type, acc);
  return acc;
};

test("currency dollars in prose and cb: links do not trigger inline math", () => {
  const [p1] = blocks("Value-weighted $1 grew to [$1.84](cb:dep/equities_and_vol/claim/sp500_vw_ew#vw_cum).");
  assert.equal(collect(p1, "inlineMath").length, 0);
  const links1 = collect(p1, "link");
  assert.equal(links1.length, 1);
  assert.equal(links1[0].url, "cb:dep/equities_and_vol/claim/sp500_vw_ew#vw_cum");
  assert.equal(text(links1[0]), "$1.84");

  const [p2] = blocks(
    "Fed balance sheet at [$3.0T](cb:dep/financial_system/claim/fed_balance_sheet#assets) and deposits healed to [$17.2T](cb:dep/financial_system/claim/bank_deposits#latest).",
  );
  assert.equal(collect(p2, "inlineMath").length, 0);
  const links2 = collect(p2, "link");
  assert.equal(links2.length, 2);
  assert.equal(text(links2[0]), "$3.0T");
  assert.equal(text(links2[1]), "$17.2T");

  const [p3] = blocks("T-bills ([$1.19](#bills_dollar)) beat long bonds ([$1.04](#long_dollar)).");
  assert.equal(collect(p3, "inlineMath").length, 0);
  const links3 = collect(p3, "link");
  assert.equal(links3.length, 2);
  assert.equal(links3[0].url, "#bills_dollar");
  assert.equal(links3[1].url, "#long_dollar");

  const [p4] = blocks("Price is $100, then $200, then $300.");
  assert.equal(collect(p4, "inlineMath").length, 0);
  assert.equal(text(p4), "Price is $100, then $200, then $300.");
});

test("mixed currency and genuine inline math, display math, and code spans", () => {
  const [mixed1] = blocks("Cost is $100 and profit is $x + y$.");
  assert.equal(collect(mixed1, "inlineMath").map((m) => m.value).join("|"), "x + y");
  assert.ok(text(mixed1).includes("Cost is $100"));

  const [mixed2] = blocks("[$100](cb:claim/a) vs ($x$)");
  assert.equal(collect(mixed2, "link").length, 1);
  assert.equal(text(collect(mixed2, "link")[0]), "$100");
  assert.deepEqual(collect(mixed2, "inlineMath").map((m) => m.value), ["x"]);

  const [mathLine] = blocks("Inline math $x + y = 2$, $\\alpha_1$, $2*3=6$, and $1 / x$.");
  assert.deepEqual(
    collect(mathLine, "inlineMath").map((m) => m.value),
    ["x + y = 2", "\\alpha_1", "2*3=6", "1 / x"],
  );

  const disp = blocks("$$\n\\sum_{i=1}^n x_i\n$$");
  assert.equal(collect({ type: "root", children: disp }, "math").length, 1);

  const code = blocks("Code `$100 and $200` and\n\n```\n$100 and $200\n```");
  assert.equal(collect({ type: "root", children: code }, "inlineMath").length, 0);
  assert.equal(collect({ type: "root", children: code }, "inlineCode")[0].value, "$100 and $200");
  assert.equal(collect({ type: "root", children: code }, "code")[0].value, "$100 and $200");
});

test("bold, italics and code between raw tags stay so, as a stored write-up writes them", () => {
  const [p] = blocks("<em><strong>b</strong> i</em>, <b>c</b>, <i>d</i> and <code>e_f</code>");
  assert.equal(text(find(find(p, "emphasis")!, "strong")!), "b");
  assert.deepEqual(p.children!.map((c) => [c.type, text(c)]), [["emphasis", "b i"], ["text", ", "], ["strong", "c"], ["text", ", "], ["emphasis", "d"], ["text", " and "], ["htmlCode", "e_f"]]);
});

test("a stored write-up's formulas are drawn, and its money is money", () => {
  // as chartbook.writers.stored writes them (tests/test_stored_math.py)
  const tree = parseMyst("costs &#36;5&#44; or $x_t \\lt  3$ and\n\n$$\n\\sum_i x_i\n$$\n\n- $$y$$\n");
  const maths: MystNode[] = [];
  const walk = (n: MystNode) => (n.type === "math" || n.type === "inlineMath" ? void maths.push(n) : n.children?.forEach(walk));
  walk(tree);
  assert.deepEqual(maths.map((n) => n.value!.trim()), ["x_t \\lt  3", "\\sum_i x_i", "y"]);
  assert.ok(maths.every((n) => (n as any).html?.includes("katex")));
});

test("a formula is drawn by the KaTeX whose styles the site has", () => {
  // myst-transforms brought an older one, whose class names the newer styles do not know: a subscript fell to the next line
  const css = readFileSync(new URL("../node_modules/katex/dist/katex.min.css", import.meta.url), "utf-8");
  const base = /\.katex \.([\w-]*base)\{/.exec(css)![1];
  const [p] = blocks("$w_t$");
  assert.match(find(p, "inlineMath")!.html as string, new RegExp(`class="${base}"`));
});

test("a bracket and a parenthesis in a formula are no link, and a link between two prices is one", () => {
  const [p] = blocks("worth $E[r_i](1+g)$ and $5 [margins](cb:chart/margins) or $6");
  assert.equal(find(p, "inlineMath")!.value, "E[r_i](1+g)");
  assert.equal(text(find(p, "link")!), "margins");
  const [q] = blocks("$p = \\$2.50$ now");
  assert.equal(find(q, "inlineMath")!.value, "p = \\$2.50");
});

test("no formula is taller than a page", () => {
  for (const tex of ["a \\above 9999em b", "\\begin{matrix}a\\\\[+9999em]b\\end{matrix}", "\\rule{1em}{9999em}"]) {
    const html = String(find(blocks(`$${tex}$`)[0], "inlineMath")!.html);
    const sizes = [...html.matchAll(/:(-?[\d.]+)em/g)].map((m) => Math.abs(Number(m[1])));
    assert.ok(html.includes("katex") && Math.max(...sizes) < 200, `${tex}: ${Math.max(...sizes)}em`);
  }
});

test("a price, a relative link and a later dollar are no formula", () => {
  const [p] = blocks("It is $5 [margins](margins) in US$, or more.");
  assert.equal(find(p, "inlineMath"), undefined);
  assert.equal(text(find(p, "link")!), "margins");
  assert.equal(find(blocks("$E[x](s:t)$")[0], "inlineMath")!.value, "E[x](s:t)");
});

test("a task keeps its box in a loose list too, and struck words are struck", () => {
  const [list] = blocks("- [x] done\n\n- [ ] to do\n\n- plain");
  assert.deepEqual(list.children!.map((item) => (item as any).checked), [true, false, undefined]);
  assert.deepEqual(list.children!.map((item) => text(item)), ["done", "to do", "plain"]);
  assert.equal(text(find(blocks("a <del>struck</del> word")[0], "delete")!), "struck");
});

test("a dollar in code or in HTML is as it was written, however deep the code is", () => {
  const all = (n: MystNode): string => (n.type === "html" || n.type === "code" || n.type === "inlineCode" || n.type === "text" ? (n.value ?? "") + "\n" : (n.children ?? []).map(all).join(""));
  const said = (text: string) => all(parseMyst(text));
  const code = [
    "    export A=$HOME",
    "- one\n\n  ```sh\n  export A=$HOME\n\n  echo $5\n  ```",
    "1. a\n\n   - b\n\n     ~~~sh\n     export A=$HOME\n     ~~~",
    "> ```sh\n> export A=$HOME\n> ```",
    "```{code-block} sh\nexport A=$HOME\n```",
    "<table><tr><td>$5</td><td>$HOME</td></tr></table>",
    "<b>$8</b> and `$HOME` and $5",
  ];
  for (const text of code) {
    const shown = said(text);
    assert.ok(!shown.includes("\\"), `${text} has a backslash: ${shown}`);
    assert.match(shown, /\$/, text);
    assert.doesNotMatch(shown, /[\ue000-\uf8ff]/, text);
  }
  // one that the author wrote stays: in code it is the code's
  assert.match(said("    echo \\$5"), /echo \\\$5/);
  // an address keeps its dollar, and a text that has the parser's own character keeps that
  const link = (n: MystNode): MystNode | undefined => (n.type === "link" ? n : (n.children ?? []).map(link).find(Boolean));
  assert.equal(link(parseMyst("[a](https://example.com/$5) for $6"))?.url, "https://example.com/$5");
  assert.match(said("\ue000 costs $5"), /\ue000 costs \$5/);
});
