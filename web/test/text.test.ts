// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { localDate, safeDecode, withoutMarkers, yearOf } from "../src/text.ts";

test("a bad escape is kept as written", () => {
  assert.equal(safeDecode("%E0%A4"), "%E0%A4");
  assert.equal(safeDecode("a%20b"), "a b");
});

test("a bare date is that day where the reader is", () => {
  const d = localDate("2020-01-01");
  assert.deepEqual([d.getFullYear(), d.getMonth(), d.getDate()], [2020, 0, 1]);
  assert.equal(yearOf("2020-01-01"), 2020);
  assert.equal(yearOf("2020-01-01 00:00:00"), 2020);
});

test("markers go, the words and their inner underscores stay", () => {
  assert.equal(withoutMarkers("Notes on `repo_rate` and fed_funds_rate"), "Notes on repo_rate and fed_funds_rate");
  assert.equal(withoutMarkers("Other *page* and **bold** and _it_"), "Other page and bold and it");
  assert.equal(withoutMarkers("2*3"), "2*3");
});
