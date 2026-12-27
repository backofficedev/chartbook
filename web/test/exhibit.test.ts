// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import * as exhibit from "../src/exhibit.ts";
import { pdfShown, titleOf } from "../src/exhibit.ts";

test("a PDF is framed only in the user's own site; from a store it is a link", () => {
  // found in review, 2026-12-12: a sandbox="" frame showed a blank PDF in Chrome
  assert.equal(pdfShown(false, false), "frame");
  assert.equal(pdfShown(undefined, undefined), "frame");
  assert.equal(pdfShown(true, false), "link");
  assert.equal(pdfShown(false, true), "link");
});

test("a table or claim with no name is titled by its key", () => {
  assert.equal(titleOf({ id: "acme/paper:table/t2" }), "t2");
  assert.equal(titleOf({ id: "acme/paper:claim/fit", name: "  " }), "fit");
  assert.equal(titleOf({ id: "acme/paper:table/t2", name: "Table 2" }), "Table 2");
});

test("a .md table is drawn from its text; a preview only when nothing else draws the table", () => {
  // found in review round 4, 2026-12-12: a .md table showed "Nothing of this table was recorded to show"
  const { tableDisplayKind } = exhibit;
  assert.equal(tableDisplayKind({ file_kind: "md", md_text: "| a |\n|---|\n| 1 |\n" }), "md");
  assert.equal(tableDisplayKind({ file_kind: "md", md_text: "  " }), null);
  assert.equal(tableDisplayKind({ file_kind: "tex", tex: { rows: [] }, preview_file: "p.png", preview_kind: "image" }), "tex");
  assert.equal(tableDisplayKind({ file_kind: "tex", preview_file: "p.png", preview_kind: "image" }), "preview");
  assert.equal(tableDisplayKind({ file_kind: "csv", preview_file: "p.png", preview_kind: "image" }), "preview");
  assert.equal(tableDisplayKind({ file_kind: "html", file: "t.html" }), "file");
  assert.equal(tableDisplayKind({ file_kind: "tex" }), null);
});

test("a .tex table with a picture preview keeps its Source tab", () => {
  const { hasSourceTab } = exhibit;
  assert.equal(hasSourceTab({ file_kind: "tex", preview_file: "p.png", preview_kind: "image" }), true);
  assert.equal(hasSourceTab({ file_kind: "csv", preview_kind: "image" }), true);
  assert.equal(hasSourceTab({ file_kind: "md" }), true);
  assert.equal(hasSourceTab({ file_kind: "image", file: "t.png" }), false);
  assert.equal(hasSourceTab({ file_kind: "pdf", file: "t.pdf" }), false);
});

test("a chart that is withheld says why, and what is in its place", () => {
  assert.equal(exhibit.withheldWords({}), undefined);
  assert.match(exhibit.withheldWords({ withheld: "svg" })!, /SVG file.*preview_path \(a \.png\), that picture is shown/);
  assert.match(exhibit.withheldWords({ withheld: "scripts" })!, /scripts.*does not run/);
  assert.match(exhibit.withheldWords({ withheld: "scripts", preview_file: "assets/a.png" })!, /Its preview_path is shown in its place\.$/);
});
