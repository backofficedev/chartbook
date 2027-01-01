import assert from "node:assert/strict";
import { globSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { parseSync } from "vite";
import { own } from "../src/own.ts";

test("a name every object has is none of the data's", () => {
  const units: Record<string, string> = { rate: "pct", valueOf: "usd" };
  assert.equal(own(units, "rate"), "pct");
  assert.equal(own(units, "valueOf"), "usd");
  for (const name of ["constructor", "toString", "hasOwnProperty", "__proto__"]) assert.equal(own(units, name), undefined);
  assert.equal(own(undefined, "rate"), undefined);
  assert.equal(own(units, undefined), undefined);
});

const SRC = join(import.meta.dirname, "../src");

/**
 * Where an object is read by a name that is no data's: a table this shell has itself, read by a word it gave (a record's
 * kind, a tone), or an object with no name of the data in it. What is read at a place of a list is told by its index.
 */
const NOT_THE_DATAS = new Set([
  "chartPoint.ts: axes[axis]",
  "chartPoint.ts: layout[axis]",
  "data.ts: SEGMENT[r.kind]",
  "glimpse.ts: ESCAPES[next]",
  "myst.ts: MADE_HERE[opens]",
  "myst.ts: lines[idx]",
  "myst.ts: eols[idx]",
  "own.ts: map[name]",
  "plotTheme.ts: series[slot]",
  "plotTheme.ts: layout[k]",
  "search.ts: PLAIN[c]",
  "search.ts: from[hit]",
  "sorting.ts: columns[column]",
  "widgetSanitize.ts: data[mime]",
  "widgets.ts: attrs[f]",
  "widgets.ts: cleaned[f]",
  "pages/AssetPages.tsx: KIND_LIST[r.kind]",
  "pages/AssetPages.tsx: TIER_LABEL[r.tier]",
  "pages/Lists.tsx: POLICY_KIND[kind]",
  "pages/NotebookPage.tsx: ANSI_FG[c]",
  "pages/NotebookPage.tsx: useContext(Widgets)[o.g]",
  "pages/PipelinePage.tsx: KIND_LABEL[k]",
  "pages/SearchPage.tsx: inAddress[k]",
  "pages/SearchPage.tsx: KIND_ICON[r.kind]",
  "components/Embeds.tsx: out[camel(prop)]",
  "components/Embeds.tsx: props[own(REACT_NAME, name) ?? name]",
  "components/Embeds.tsx: ALIGN[align]",
  "components/Embeds.tsx: ir.columns[col]",
  "components/Myst.tsx: ADMONITION[k]",
  "components/Myst.tsx: TONE[a.tone]",
  "components/Reviews.tsx: VERDICT_ICON[tone]",
  "components/Shell.tsx: items[i]",
  "components/Shell.tsx: KIND_ICON[r.kind]",
  "components/listing.tsx: inAddress[k]",
  "components/listing.tsx: asked[k]",
  "components/parts.tsx: layers[l]",
  "components/parts.tsx: layers[layer]",
  "components/parts.tsx: e[dir]",
  "components/ui.tsx: tones[tone]",
]);

/** Every `object[name]` of a file whose name is no number: not one written out, a sum, or a variable that counts. */
function readByName(file: string): string[] {
  const text = readFileSync(file, "utf8");
  const { program, errors } = parseSync(file, text);
  assert.deepEqual(errors, [], file);
  const counts = new Set<string>();
  const found: { read: string; by: any; line: number }[] = [];
  const visit = (n: any) => {
    if (!n || typeof n !== "object") return;
    if (Array.isArray(n)) return n.forEach(visit);
    // for (let i = 0; …), let i = 0, and the second name of (cell, i) => … (the place in the list)
    if (n.type === "VariableDeclarator" && n.id?.type === "Identifier" && isNumber(n.init)) counts.add(n.id.name);
    if (n.type === "ArrowFunctionExpression" && n.params[1]?.type === "Identifier") counts.add(n.params[1].name);
    if (n.type === "Identifier" && n.typeAnnotation?.typeAnnotation?.type === "TSNumberKeyword") counts.add(n.name);
    if (n.type === "UpdateExpression" && n.argument.type === "Identifier") counts.add(n.argument.name);
    if (n.type === "MemberExpression" && n.computed)
      found.push({ read: text.slice(n.start, n.end).replace(/\s+/g, " "), by: n.property, line: text.slice(0, n.start).split("\n").length });
    for (const [key, value] of Object.entries(n)) if (key !== "parent") visit(value);
  };
  const isNumber = (n: any): boolean =>
    (n?.type === "Literal" && typeof n.value === "number") ||
    (n?.type === "UnaryExpression" && n.operator === "-") ||
    n?.type === "UpdateExpression" ||
    (n?.type === "Identifier" && counts.has(n.name)) ||
    (n?.type === "MemberExpression" && !n.computed && n.property.name === "length") ||
    (n?.type === "BinaryExpression" && ["-", "*", "/", "%"].includes(n.operator)) ||
    (n?.type === "BinaryExpression" && n.operator === "+" && (isNumber(n.left) || isNumber(n.right))) ||
    (n?.type === "CallExpression" && /^(Number|Math\.\w+|\w+(\.\w+)*\.(lastI|i)ndexOf)$/.test(text.slice(n.callee.start, n.callee.end)));
  visit(program);
  const isCounted = (by: any) => by.type === "Literal" || isNumber(by);
  const name = relative(SRC, file).replaceAll("\\", "/");
  return found.filter((f) => !isCounted(f.by) && !NOT_THE_DATAS.has(`${name}: ${f.read.replace("?.[", "[")}`)).map((f) => `${name}: ${f.read} (line ${f.line})`);
}

test("an object of the data is read by its own keys: own(map, name), never map[name]", () => {
  const files = globSync("**/*.{ts,tsx}", { cwd: SRC }).map((file) => join(SRC, file));
  assert.ok(files.length > 40);
  const found = files.flatMap(readByName);
  assert.deepEqual(found, [], "A column may be called `constructor`: read it with own() (src/own.ts), or list the read in NOT_THE_DATAS where no name of the data can be in it");
});
