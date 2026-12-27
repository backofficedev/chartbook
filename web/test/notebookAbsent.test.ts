// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { notebookAbsent } from "../src/notebookAbsent.ts";

test("a notebook the site has cells of draws them", () => {
  assert.equal(notebookAbsent({ cells: true }), null);
});

test("a notebook with no cells says why, rather than waiting on a file the site never had", () => {
  assert.match(notebookAbsent({})!, /not found when the site was built/);
  assert.match(notebookAbsent({ too_large: 9e7 })!, /too large/);
  assert.match(notebookAbsent({ unreadable: true })!, /could not be read/);
  assert.match(notebookAbsent({ cells: true, cell_count: 0 })!, /has no cells/);
  // a data file that should be there and failed to load
  assert.match(notebookAbsent({ cells: true }, "Error: Could not load ./data/notebooks/x.js")!, /could not be loaded/);
});
