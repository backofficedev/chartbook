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
