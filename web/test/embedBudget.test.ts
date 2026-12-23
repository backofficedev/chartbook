// Run with `npm test` (Node's own runner; Node 24 reads TypeScript as it is).
import assert from "node:assert/strict";
import { test } from "node:test";
import { drawnEmbeds, embedKey, MAX_EMBEDS_PER_PAGE } from "../src/embedBudget.ts";
import { parseCells, parseMyst, type MystNode } from "../src/myst.ts";

const images = (n: MystNode, out: MystNode[] = []): MystNode[] => {
  if (n.type === "image") out.push(n);
  for (const c of n.children ?? []) images(c, out);
  return out;
};
const drawnOf = (src: string, embeds: Record<string, { drawable?: boolean }>) => {
  const tree = parseMyst(src);
  const { drawn } = drawnEmbeds([{ tree, embeds }]);
  return images(tree).map((n) => drawn.has(n));
};
const A = { "cb:chart/a": {} };

test("alone in its paragraph it is drawn; in a sentence, a heading or a table it is a link", () => {
  assert.deepEqual(drawnOf("See ![c](cb:chart/a) here.\n\n![c](cb:chart/a)\n", A), [false, true]);
  assert.deepEqual(drawnOf("# A ![c](cb:chart/a)\n\n| x |\n|---|\n| ![c](cb:chart/a) |\n\n[![c](cb:chart/a)](https://x)\n", A), [false, false, false]);
  assert.deepEqual(drawnOf("- ![c](cb:chart/a)\n- b\n\n> ![c](cb:chart/a)\n\n:::{note}\n![c](cb:chart/a)\n:::\n", A), [true, true, true]);
  assert.deepEqual(drawnOf("- [ ] ![c](cb:chart/a) and words\n", A), [false], "a task item's words keep it in a line");
});

test("what CommonMark and MyST read differently decides nothing: a later picture alone is still drawn", () => {
  // a comment line, front matter, a footnote, a {figure}: the writer's reading of these once moved the count
  for (const src of [
    "% ![c](cb:chart/a)\n\n![c](cb:chart/a)\n",
    "---\ntitle: x\n---\n\n![c](cb:chart/a)\n",
  ]) {
    const got = drawnOf(src, A);
    assert.equal(got.at(-1), true, src);
  }
  // a footnote's definition goes to the end of the tree: the picture in its sentence is a link, the one alone is drawn
  const tree = parseMyst("Text[^1].\n\n[^1]: See ![c](cb:chart/a) there.\n\n![c](cb:chart/a)\n");
  const { drawn, count } = drawnEmbeds([{ tree, embeds: A }]);
  assert.equal(count, 1);
  const inNote = images(tree).find((n) => !drawn.has(n));
  assert.ok(inNote && JSON.stringify(tree.children?.[0]?.children?.at(-1)).includes("cb:chart/a"));
});

test("sixty copies draw the first fifty, in the order of the page", () => {
  const got = drawnOf(Array(60).fill("![c](cb:chart/a)").join("\n\n"), A);
  assert.equal(got.filter(Boolean).length, MAX_EMBEDS_PER_PAGE);
  assert.deepEqual(got.slice(0, 50), Array(50).fill(true));
});

test("a picture in a sentence, or of a record with nothing to draw, uses none of the cap", () => {
  const src = [...Array(50).fill("See ![c](cb:chart/a) here."), "![n](cb:note/n)", "![c](cb:chart/a)"].join("\n\n");
  const got = drawnOf(src, { ...A, "cb:note/n": { drawable: false } });
  assert.deepEqual(got.slice(-2), [false, true]);
});

test("a picture whose href the map has not (one written reference-style, which the writer leaves out) is never drawn", () => {
  assert.deepEqual(drawnOf("![Y][r]\n\n[r]: cb:chart/yields\n", {}), [false]);
});

test("a notebook's cells are one page, and so are a claim's body and its write-up", () => {
  const cells = parseCells(Array(2).fill(Array(30).fill("![c](cb:chart/a)").join("\n\n")));
  const { drawn, count } = drawnEmbeds(cells.map((tree) => ({ tree, embeds: A })));
  assert.equal(count, MAX_EMBEDS_PER_PAGE);
  assert.equal(images(cells[1]).filter((n) => drawn.has(n)).length, 20);
  // the write-up, rendered on its own, starts where the body ended
  const body = drawnEmbeds([{ tree: cells[0], embeds: A }]).count;
  const writeUp = drawnEmbeds([{ tree: parseMyst(Array(30).fill("![c](cb:chart/a)").join("\n\n")), embeds: A }], body);
  assert.equal(body + writeUp.count, MAX_EMBEDS_PER_PAGE);
});

test("only the map's own keys; a page with no map draws nothing", () => {
  const tree = parseMyst("![x](cb:constructor)\n");
  assert.equal(embedKey(images(tree)[0], {}), undefined);
  assert.equal(drawnEmbeds([{ tree, embeds: {} }]).count, 0);
  assert.equal(drawnEmbeds([{ tree }]).count, 0);
});

test("two embeds of a pinned dependency's asset and fifty of this pipeline's draw fifty, as the Sphinx site does", () => {
  // the reviewer's case: a dependency's asset is a link (drawable: false), so it uses none of the cap
  const src = ["![d](cb:acme/up:chart/x)", "![d](cb:acme/up:chart/x)", ...Array(50).fill("![c](cb:chart/a)")].join("\n\n");
  const got = drawnOf(src, { ...A, "cb:acme/up:chart/x": { drawable: false } });
  assert.equal(got.filter(Boolean).length, 50);
  assert.deepEqual(got.slice(0, 2), [false, false]);
  assert.equal(got.at(-1), true);
});
