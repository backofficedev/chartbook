// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { dayOf, localDate, paramText, safeDecode, withoutMarkers, yearOf, counted, withoutTitle, shortDtype, kindsWords, publicationOf, crossHref, dotted, mathParts, upstreamWords, withoutFormulas, headingNamed, headingSlug, claimsAndTablesLead, kindUnderName, openedAtHome, withoutCharts, cutWords } from "../src/text.ts";

test("a bad escape is kept as written", () => {
  assert.equal(safeDecode("%E0%A4"), "%E0%A4");
  assert.equal(safeDecode("a%20b"), "a b");
});

test("a list that is cut says how many there are of how many, and a whole one nothing", () => {
  assert.equal(cutWords(20, 100, "row"), "20 of 100 rows");
  assert.equal(cutWords(20, 1234, "value"), "20 of 1,234 values");
  assert.equal(cutWords(20, 20, "row"), undefined);
});

test("a bare date is that day where the reader is", () => {
  const d = localDate("2020-01-01");
  assert.deepEqual([d.getFullYear(), d.getMonth(), d.getDate()], [2020, 0, 1]);
  assert.equal(yearOf("2020-01-01"), 2020);
  assert.equal(yearOf("2020-01-01 00:00:00"), 2020);
});

test("a time in the data is on the day that the data says, wherever it is read", () => {
  assert.equal(dayOf("2025-01-01T23:30:00-05:00"), "2025-01-01");
  assert.equal(dayOf("2025-01-02 04:30:00+00:00"), "2025-01-02");
  for (const kept of ["2025-01-01", "2025-01", "2025", ""]) assert.equal(dayOf(kept), kept);
});

test("markers go, the words and their inner underscores stay", () => {
  assert.equal(withoutMarkers("Notes on `repo_rate` and fed_funds_rate"), "Notes on repo_rate and fed_funds_rate");
  assert.equal(withoutMarkers("Other *page* and **bold** and _it_"), "Other page and bold and it");
  assert.equal(withoutMarkers("2*3"), "2*3");
  assert.equal(withoutMarkers("2 * 3 and 100 * (a - b) * c"), "2 * 3 and 100 * (a - b) * c");
  assert.equal(withoutMarkers("* * *"), "  ");
  assert.equal(withoutMarkers("* *one* of two"), " one of two");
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

test("a store's write-up loses a repeated title though it is a level lower and its punctuation is written as references", () => {
  assert.equal(withoutTitle("## Rates Outlook&#44; December 2025\n\nWords.", "Rates Outlook, December 2025", true).trim(), "Words.");
  assert.equal(withoutTitle("## Method\n\nWords.", "Rates Outlook", true), "## Method\n\nWords.");
  assert.equal(withoutTitle("## Rates\n\nWords.", "Rates"), "## Rates\n\nWords.");
});

test("a column's type has one naming, whichever library named it", () => {
  assert.deepEqual(["float64", "Float32", "int64", "UInt8", "f64"].map(shortDtype), ["f64", "f32", "i64", "u8", "f64"]);
  assert.deepEqual(["datetime64[ns]", "object", "String", "boolean", "list[f64]"].map(shortDtype), ["datetime", "str", "str", "bool", "list[f64]"]);
});

test("a files asset's kinds are said with how many of each", () => {
  assert.equal(kindsWords({ ".pdf": 1, ".txt": 1200, "": 1 }), ".txt (1,200), no ending (1), .pdf (1)");
  assert.equal(kindsWords(undefined), "");
});

test("a publication is a link only where its address is of the web", () => {
  assert.deepEqual(publicationOf("[Q4 Report, p. 15](https://example.org/q4.pdf)"), { words: "Q4 Report, p. 15", href: "https://example.org/q4.pdf" });
  assert.deepEqual(publicationOf("[bad](javascript:alert)"), { words: "bad" });
  assert.deepEqual(publicationOf("An internal memo"), { words: "An internal memo" });
});

test("a cross-link leads to the web or to an earlier snapshot's site, and nowhere else", () => {
  assert.equal(crossHref("versions/acme--rates/d7addab/index.html#/p/acme--rates"), "versions/acme--rates/d7addab/index.html#/p/acme--rates");
  assert.equal(crossHref("https://example.org"), "https://example.org");
  for (const bad of ["javascript:alert(1)", "/etc", "//example.org", undefined]) assert.equal(crossHref(bad), undefined);
});

test("a line of counts that wraps ends with its dot and never begins with one", () => {
  assert.equal(dotted(["5 charts", "", undefined, "3 tables", false]), "5 charts\u00a0· 3 tables");
});

test("an asset of another pipeline is named by its own name, with its pipeline beside it", () => {
  assert.deepEqual(upstreamWords("macrolab/treasury_curve:yields_wide"), { name: "yields_wide", from: "macrolab/treasury_curve", kind: "Data" });
  assert.deepEqual(upstreamWords("macrolab/treasury_curve:chart/slope"), { name: "slope", from: "macrolab/treasury_curve", kind: "Chart" });
  assert.deepEqual(upstreamWords("macrolab/treasury_curve"), { name: "treasury_curve", from: "macrolab/treasury_curve", kind: "Pipeline" });
  for (const odd of ["", ":", "a:", ":b", "a:odd/b"]) assert.equal(typeof upstreamWords(odd).name, "string", odd);
});

test("a text's formulas are told from its words, and money is no formula", () => {
  assert.deepEqual(mathParts("slope $s_t$, share $$1/T$$."), [{ t: "text", v: "slope " }, { t: "math", v: "s_t" }, { t: "text", v: ", share " }, { t: "math", v: "1/T" }, { t: "text", v: "." }]);
  assert.deepEqual(mathParts("from $5 to $10 a share"), [{ t: "text", v: "from $5 to $10 a share" }]);
  assert.equal(withoutFormulas("so $R^2 = 0.4$ here"), "so [formula] here");
});

test("a heading is found by the anchor GitHub gives it", () => {
  assert.equal(headingSlug("1. Introduction"), "1-introduction");
  assert.equal(headingSlug("Résumé & Co: `a_b`"), "résumé--co-a_b");
  assert.equal(headingSlug("Daten für 2020"), "daten-für-2020");
  assert.equal(headingSlug("データ"), "データ");
  const headings = ["Data", "2020 results", "Data", "constructor"];
  assert.equal(headingNamed("data", headings), 0);
  assert.equal(headingNamed("Data-1", headings), 2);
  assert.equal(headingNamed("2020-results", headings), 1);
  assert.equal(headingNamed("constructor", headings), 3);
  assert.equal(headingNamed("none", headings), -1);
});

test("a pipeline's claims and tables are counted for what they are", () => {
  assert.equal(claimsAndTablesLead(1, 0), "Its 1 claim is");
  assert.equal(claimsAndTablesLead(0, 1), "Its 1 table is");
  assert.equal(claimsAndTablesLead(3, 0), "Of its 3 claims:");
  assert.equal(claimsAndTablesLead(0, 2), "Of its 2 tables:");
  assert.equal(claimsAndTablesLead(1, 1), "Of its 2 claims and tables:");
});

test("the sidebar does not say Catalog under a name that says it", () => {
  assert.equal(kindUnderName("My Catalog", "Catalog"), undefined);
  assert.equal(kindUnderName("the lab's catalog", "Catalog"), undefined);
  assert.equal(kindUnderName("Macro Lab", "Catalog"), "Catalog");
  assert.equal(kindUnderName("Catalogue raisonné", "Catalog"), "Catalog");
});

test("how to add a project is for whoever has the catalog on their own computer", () => {
  assert.ok(openedAtHome({ protocol: "file:", hostname: "" }));
  assert.ok(openedAtHome({ protocol: "http:", hostname: "127.0.0.1" }));
  assert.ok(!openedAtHome({ protocol: "https:", hostname: "research.example.org" }));
});

test("a list and a search have no address of a chart that a claim shows", () => {
  assert.equal(withoutCharts("The curve rose.\n\n![](cb:chart/slope?x_range=2024-01..2024-12)"), "The curve rose.");
  assert.equal(withoutCharts("![A \\[big\\] rise](cb:acme/rates:chart/slope)"), "A [big] rise");
  for (const kept of ["It rose to [4.18%](cb:chart/yields#dgs10/2026-12-31).", "![a photo](photo.png)", ""]) assert.equal(withoutCharts(kept), kept);
});
