// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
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
