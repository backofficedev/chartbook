// Run with `npm test`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { advancedSearch, decodeReferences, folded, matchesFilter, pipelinesOffered, queryWords, score, search, snippet } from "../src/search.ts";

const rec = (over: Record<string, any>) => ({ kind: "Dataframe", id: "p:data/x", key: "k", name: "X", ...over }) as any;

test("a name is found before a word of a write-up", () => {
  const named = rec({ id: "p:data/premium", name: "Term premium" });
  const written = rec({ id: "p:data/rates", name: "Rates", docs_text: "Used to estimate the term premium." });
  assert.deepEqual(search([written, named], "premium").map((r) => r.id), ["p:data/premium", "p:data/rates"]);
});

test("a write-up, a site page and a notebook's markdown are searched", () => {
  const records = [
    rec({ id: "a", docs_text: "The ACM model." }),
    rec({ id: "b", kind: "Pipeline", pages: { "method.md": "# Method\n\nKalman filter" } }),
    rec({ id: "c", kind: "Notebook", search_text: "We fit a kalman smoother" }),
    rec({ id: "d", pages: 3, docs_text: 7 }),
  ];
  assert.deepEqual(search(records, "kalman").map((r) => r.id), ["b", "c"]);
  assert.deepEqual(search(records, "acm").map((r) => r.id), ["a"]);
});

test("a match in the text only shows the words around it, without Markdown", () => {
  const r = rec({ docs_text: `${"word ".repeat(30)}See **the** [term premium](method.md) estimated by ACM. ${"more ".repeat(40)}` });
  const s = snippet(r, "term premium")!;
  assert.equal(s.match, "term premium");
  assert.ok(s.before.startsWith("…") && s.before.endsWith("See the "), s.before);
  assert.ok(s.after.startsWith(" estimated by ACM.") && s.after.endsWith("…"), s.after);
  assert.equal(search([r], "TERM PREMIUM")[0]._snippet?.match, "term premium");
  assert.equal(search([rec({ name: "Term premium" })], "term")[0]._snippet, undefined);
});

test("a write-up from a store, its punctuation written as character references, is searched as the page shows it", () => {
  const r = rec({ id: "s", docs_text: "about 150&#44;000 events&#46; Clone it &amp; go &#x2014; now" });
  assert.deepEqual(search([r], "150,000").map((x) => x.id), ["s"]);
  assert.equal(search([r], "150,000")[0]._snippet?.match, "150,000");
  assert.deepEqual(search([r], "it & go").map((x) => x.id), ["s"]);
  assert.equal(decodeReferences("&#0; &bogus; &#xFFFFFFF;"), "&#0; &bogus; &#xFFFFFFF;");
});

test("a store's write-up keeps its snippet when its text holds < > { } or _", () => {
  const enc = (t: string) => t.replace(/[^A-Za-z0-9 ]/g, (c) => `&#${c.charCodeAt(0)};`);
  const r = rec({ docs_text: enc("Returns below 5 < 10 when the spread widens > 3 points, say {raw values} in item_name.") });
  const s = search([r], "spread")[0]._snippet!;
  assert.ok(s && s.before.includes("5 < 10") && s.after.includes("> 3 points"), JSON.stringify(s));
  assert.equal(search([r], "raw values")[0]._snippet?.match, "raw values");
  assert.equal(search([r], "item_name")[0]._snippet?.match, "item_name");
});

test("a snake_case or 2*3 match has a snippet that reads as written", () => {
  const r = rec({ docs_text: "We use `repo_rate` here, and 2*3 there, with **bold** words." });
  assert.equal(snippet(r, "repo_rate")?.match, "repo_rate");
  assert.equal(snippet(r, "2*3")?.match, "2*3");
  assert.ok(!snippet(r, "bold")?.after.includes("*"));
});

test("the highlight is on the match after a letter whose lowercase is longer", () => {
  const r = rec({ docs_text: "İİİ the target here." });
  assert.equal(snippet(r, "target")?.match, "target");
});

test("a query with İ has its snippet", () => {
  const r = rec({ docs_text: "Trips to İstanbul city." });
  const s = search([r], "İstanbul")[0]._snippet;
  assert.equal(s?.match, "İstanbul");
});

test("advancedSearch handles multi-word, fuzzy subsequence, type/pipeline/tag filters, and facet counts", () => {
  const dataset = [
    rec({ kind: "Catalog", id: "cat:root", name: "My Catalog" }),
    rec({ kind: "Pipeline", id: "pipeA", name: "Real Economy", description: "GDP and CPI", tags: ["macro"] }),
    rec({ kind: "Chart", id: "pipeA:chart/cpi", pipeline: "pipeA", name: "Headline CPI Trend", description: "Monthly inflation", tags: ["macro", "inflation"] }),
    rec({ kind: "Claim", id: "pipeB:claim/capex", pipeline: "pipeB", name: "Hyperscaler CapEx Surge", description: "AI spending", docs_text: "SEC filings show strong growth.", tags: ["tech"] }),
    rec({ kind: "Dataframe", id: "pipeB:data/edgar", pipeline: "pipeB", name: "SEC EDGAR 10-K Fundamentals", description: "Annual 10-K data", tags: ["tech"] }),
  ];

  // Multi-word query across name + description/tags
  const multi = advancedSearch(dataset, { query: "cpi inflation" });
  assert.deepEqual(multi.items.map((r) => r.id), ["pipeA:chart/cpi"]);

  // Fuzzy subsequence query on name
  const fuzzy = advancedSearch(dataset, { query: "hcs" });
  assert.ok(fuzzy.items.some((r) => r.id === "pipeB:claim/capex"));

  // Kind + pipeline + tag filtering and facet counts
  const filtered = advancedSearch(dataset, {
    kinds: new Set(["Chart", "Claim"]),
    pipelines: new Set(["pipeA"]),
    tag: "macro",
  });
  assert.deepEqual(filtered.items.map((r) => r.id), ["pipeA:chart/cpi"]);
  assert.equal(filtered.kindCounts.get("Chart"), 1);
  assert.equal(filtered.kindCounts.get("Pipeline"), 1);
  assert.equal(filtered.pipelineCounts.get("pipeA"), 1);
});

test("an accent is not needed, and one typed is not in the way", () => {
  const zurich = rec({ name: "Zürich rents", docs_text: "Łódź, São Paulo and Straße 9, S\u00e3o again" });
  assert.equal(score(zurich, folded("zurich")), 0);
  assert.equal(search([zurich], "Zurich").length, 1);
  assert.equal(search([rec({ name: "Zurich rents" })], "Zürich").length, 1);
  assert.equal(search([zurich], "lodz")[0]._snippet?.match, "Łódź");
  assert.equal(search([zurich], "strasse")[0]._snippet?.match, "Straße");
  assert.equal(search([zurich], "sao paulo")[0]._snippet?.match, "São Paulo");
  assert.equal(search([rec({ docs_text: "Zu\u0308rich, written as two" })], "zu")[0]._snippet?.match, "Zu\u0308");
  assert.equal(matchesFilter(zurich, "ZURICH"), true);
  assert.equal(folded("हिन्दी が"), "हिन्दी が"); // a vowel sign is not an accent
});

test("the words around a match say where a formula is, and a link with no words says what it names", () => {
  const r = { type: "chart", id: "p/a", name: "a", body: "The **margin** is $x_{i}^{*} = a_b$ in [](cb:chart/margins), from $5 to $6." } as never;
  const s = snippet(r, folded("margin is"))!;
  assert.equal(s.before + s.match + s.after, "The margin is [formula] in margins, from $5 to $6.");
});

test("words found only in a link's address show the link's words, never its Markdown", () => {
  const r = { kind: "Note", id: "a:note/n", name: "n", docs_text: "Across [80,227](cb:acme/rates:claim/migration#n) county-years it holds." } as any;
  assert.deepEqual(snippet(r, "migration"), { before: "Across ", match: "80,227", after: " county-years it holds." });
});

test("a dataset is found by a column's name, and the column is said", () => {
  const panel = rec({ id: "p:data/characteristics", name: "Characteristics", columns: [{ name: "permno" }, { name: "mom_12_2" }, { name: "mom_12_2_adjusted" }, { dtype: "f64" }] });
  const other = rec({ id: "p:data/other", name: "Other", columns: "none", docs_text: "" });
  const [found, ...rest] = search([other, panel], "mom_12_2");
  assert.equal(rest.length, 0);
  assert.equal(found.id, "p:data/characteristics");
  assert.equal(found._column?.name, "mom_12_2");
  assert.equal(advancedSearch([other, panel], { query: "MOM_12_2" }).items[0]?.id, "p:data/characteristics");
});

test("a name comes before a column of the same word", () => {
  const named = rec({ id: "named", name: "Permno" });
  const column = rec({ id: "column", name: "Panel", columns: [{ name: "permno" }] });
  assert.deepEqual(search([column, named], "permno").map((r) => r.id), ["named", "column"]);
});

test("a hundred datasets of five hundred columns are searched at once", () => {
  const many = Array.from({ length: 130 }, (_, i) => rec({ id: `d${i}`, name: `Set ${i}`, columns: Array.from({ length: 500 }, (_, j) => ({ name: `c_${i}_${j}` })) }));
  const start = performance.now();
  assert.equal(search(many, "c_77_499")[0].id, "d77");
  assert.ok(performance.now() - start < 1000);
});

test("of forty pipelines, those with the most of what was found are offered, and one that is chosen always", () => {
  const forty = Array.from({ length: 40 }, (_, i) => ({ id: `p${i}`, name: `Pipeline ${i}` }));
  const counts = new Map([["p7", 3], ["p30", 9], ["p2", 1]]);
  const few = pipelinesOffered(forty, counts, new Set(["p39"]), 8);
  assert.deepEqual(few.offered.map((p) => p.id), ["p39", "p30", "p7", "p2"]);
  assert.equal(few.more, 36);
  const many = pipelinesOffered(forty, new Map(forty.map((p) => [p.id, 1])), new Set(), 8);
  assert.equal(many.offered.length, 8);
  const all = pipelinesOffered(forty, counts, new Set(), Infinity);
  assert.deepEqual([all.offered.length, all.more], [40, 0]);
  assert.deepEqual(pipelinesOffered(forty.slice(0, 3), new Map(), new Set(), 8).offered.length, 3);
});

test("an asset is found by the words of its name and ID in any order, with _ or - between them or a space", () => {
  // the Lineage page's trace box asks the same search (parts.tsx): it had a matcher of its own, which found none of these but the last
  const band = rec({ kind: "Claim", id: "acme/outlook:claim/forecast_band", name: "A band around the twenty-day forecast" });
  const other = rec({ kind: "Claim", id: "acme/outlook:claim/curve_slope", name: "Yield curve level and slope" });
  for (const typed of ["forecast band", "band forecast", "forecast-band", "Forecast_Band", "band around", "twenty day", "claim forecast"])
    assert.deepEqual(advancedSearch([other, band], { query: typed }).items.map((r) => r.id), [band.id], typed);
  assert.deepEqual(queryWords("forecast-band twenty_day"), ["forecast", "band", "twenty", "day"]);
  assert.deepEqual(queryWords("#us-rates outlook"), ["#us-rates", "outlook"]);
  assert.deepEqual(advancedSearch([band], { query: "forecast bond" }).items, []);
});

test("the trace box of the lineage has no matcher of its own", () => {
  const parts = readFileSync(new URL("../src/components/parts.tsx", import.meta.url), { encoding: "utf8" });
  assert.match(parts, /advancedSearch\(drawn, \{ query \}\)/);
  assert.doesNotMatch(parts, /fuzzyScore|indexOf\(q\)/);
});
