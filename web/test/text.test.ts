// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { localDate, paramText, safeDecode, withoutMarkers, yearOf, counted, withoutTitle } from "../src/text.ts";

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

test("a code span is kept as written; a heading of markers only is no title", () => {
  assert.equal(withoutMarkers("The `__init__` file and `**kwargs`"), "The __init__ file and **kwargs");
});

test("a midnight with a zone, a bare year and a year-month are that day", () => {
  const d = localDate("2024-01-01T00:00:00+00:00");
  assert.deepEqual([d.getFullYear(), d.getMonth(), d.getDate()], [2024, 0, 1]);
  assert.equal(yearOf("2020"), 2020);
  assert.equal(localDate("2020-03").getMonth(), 2);
});

test("a search parameter the router read as a number or a boolean is text again", () => {
  assert.equal(paramText(2020), "2020");
  assert.equal(paramText(true), "true");
  assert.equal(paramText("trend"), "trend");
  assert.equal(paramText(undefined), undefined);
  assert.equal(paramText({ a: 1 }), undefined);
});

test("a count agrees with its number", () => {
  assert.deepEqual([counted(1, "pipeline"), counted(0, "pipeline"), counted(2310, "row")], ["1 pipeline", "0 pipelines", "2,310 rows"]);
});

test("a write-up's first heading is left out where it is the page's title again", () => {
  assert.equal(withoutTitle("# My *note*\n\nText\n", "My note"), "\nText\n");
  assert.equal(withoutTitle("# Another\n\nText", "My note"), "# Another\n\nText");
  assert.equal(withoutTitle("## My note\n\nText", "My note"), "## My note\n\nText");
  assert.equal(withoutTitle("Text\n\n# My note", "My note"), "Text\n\n# My note");
});
