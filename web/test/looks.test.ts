// Run with `npm test`. Rules of the pages' look that no pure function holds: read from the source.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = (name: string) => readFileSync(new URL(`../src/${name}`, import.meta.url), { encoding: "utf8" });

test("prose's table rules never reach a table that an embed draws", () => {
  const css = source("index.css");
  for (const cell of ["", " th", " td"]) assert.ok(css.includes(`.prose-cb table:not(.cb-tex-table, .cb-embed-table)${cell} {`), cell);
  assert.doesNotMatch(css, /^\.prose-cb t[hd] \{/m);
});

test("a review is a stack on a phone and a table's row from there up", () => {
  const reviews = source("components/Reviews.tsx");
  assert.match(reviews, /<tr data-review-row=\{[^}]*\} className="grid [^"]*sm:table-row/);
  assert.match(reviews, /<thead className=\{head \? "hidden sm:table-header-group" : "sr-only"\}>/);
});

test("the data list keeps a size on one line and a name wide enough to read", () => {
  const lists = source("pages/Lists.tsx");
  assert.match(lists, /whitespace-nowrap[^"]*">\{fmtBytes\(d\.size_bytes\)\}/);
  assert.match(lists, /<td className="min-w-60 /);
});

test("a pipeline's card counts its notes and files too", () => {
  const home = source("pages/Home.tsx");
  assert.ok(home.includes('[count("Note"), '));
  // a folder of twelve is "12 files", and one PDF "1 file": it said "1 file set" of both
  assert.match(home, /r\.kind === "File" \? \(r\.file_count \?\? 1\)/);
  for (const page of ["pages/Home.tsx", "pages/Lists.tsx", "pages/AssetPages.tsx"]) assert.doesNotMatch(source(page), /file set["”“.]|Spec hash|Content hash|Fingerprint|"Mnemonic"/, page);
});

test("the small grey text is at least 4.5:1 on the page and on each grey, in every look, light and dark", () => {
  const light = (hex: string) => {
    const [r, g, b] = [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a: string, b: string) => {
    const [low, high] = [light(a), light(b)].sort((x, y) => x - y);
    return (high + 0.05) / (low + 0.05);
  };
  const css = source("index.css");
  const seen: string[] = [];
  for (const [, selector, colours] of css.matchAll(/(:root[^{}]*)\{([^{}]*--ink-3: [^{}]*)\}/g)) {
    const of = Object.fromEntries([...colours.matchAll(/--([\w-]+): (#[0-9a-f]{6})/g)].map(([, name, value]) => [name, value]));
    const dark = light(of.bg) < 0.5;
    seen.push(`${/data-look="(\w+)"/.exec(selector)?.[1] ?? "warm"} ${dark ? "dark" : "light"}`);
    // surface-3 is under no small text in dark mode
    for (const ground of dark ? ["bg", "surface", "surface-2"] : ["bg", "surface", "surface-2", "surface-3"]) {
      assert.ok(contrast(of["ink-3"], of[ground]) >= 4.5, `${selector.trim()}: ${of["ink-3"]} on ${ground} is ${contrast(of["ink-3"], of[ground]).toFixed(2)}:1`);
    }
    // a neutral or a cool grey: never tan
    if (!dark) assert.ok(parseInt(of["ink-3"].slice(1, 3), 16) <= parseInt(of["ink-3"].slice(5), 16), `${selector.trim()}: ${of["ink-3"]} is warm`);
  }
  for (const look of ["warm", "mono", "navy", "slate"]) for (const mode of ["light", "dark"]) assert.ok(seen.includes(`${look} ${mode}`), `${look} ${mode}`);
  // and nothing makes that grey paler where it is used
  for (const page of ["components/parts.tsx", "components/Reviews.tsx", "pages/AssetPages.tsx", "pages/SearchPage.tsx"]) assert.doesNotMatch(source(page), /text-ink-3\/|"border-t border-line opacity|tnum opacity/, page);
});

test("the first stop of the Tab key goes to the content, and is seen only then", () => {
  const shell = source("components/Shell.tsx");
  const drawn = shell.slice(shell.indexOf('<div className="min-h-screen">'));
  const skip = drawn.indexOf("Skip to content");
  assert.ok(skip > 0 && skip < drawn.indexOf("<Sidebar") && skip < drawn.indexOf("<button"), "it is before the menu");
  assert.match(drawn.slice(0, skip), /content\.current\?\.focus\(\)/);
  assert.match(drawn.slice(0, skip), /className="sr-only focus:not-sr-only /);
  assert.match(drawn, /<main ref=\{content\} tabIndex=\{-1\}/);
});

test("a table or a claim that a note shows cut says so, with a link to the rest", () => {
  const embeds = source("components/Embeds.tsx");
  assert.match(embeds, /cutWords\(EMBED_ROWS, r\.table!\.row_count \?\? r\.table!\.rows\.length, "row"\)/);
  assert.match(embeds, /<ToPage embed=\{embed\}>See all<\/ToPage>/);
});

test("a count under a pipeline's title shows what it counts, on whichever page of the list that is", () => {
  const page = source("pages/PipelinePage.tsx");
  assert.match(page, /usePaged\(p \? assetsOf\(p\)\.filter\(\(r\) => r\.kind === "Claim" && inList\(r\)\)/);
  assert.match(page, /const inList = \(r: Rec\) => !only \|\| standingSaid\(r\.review\) === only;/);
  assert.match(page, /Show all/);
});
