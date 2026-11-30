// Run with `npm test` (Node's own runner; Node 24 reads TypeScript as it is).
import assert from "node:assert/strict";
import { test } from "node:test";
import { closesOnly, opensOnly, parseMyst, type MystNode } from "../src/myst.ts";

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
