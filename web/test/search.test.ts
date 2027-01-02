// Run with `npm test`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { advancedSearch, decodeReferences, folded, matchesFilter, pipelinesOffered, queryWords, RANKS, score, search, snippet, STOP_WORDS } from "../src/search.ts";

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

test("what a chart draws is shown as it is written, whatever in it looks like markup", () => {
  for (const said of ["100 * (dgs10 - dgs2)", "dgs10 * dgs2 * dgs5", "a*(b - c)*d", "`net worth` / `gdp`", "GDP [real] (2017 dollars)", "maturity < 5 and > 2", "{net} of #fees", "_low_ to __high__", "from $5 to $6"]) {
    const r = { kind: "Chart", id: "a:chart/c", name: "c", body: "Its **write-up**.", lines: [{ label: "Slope", formula: said }, { label: said, column: "gdp" }], traces: [said] } as any;
    for (const typed of ["slope", "gdp"]) {
      const s = snippet(r, folded(typed))!;
      assert.ok((s.before + s.match + s.after).includes(said), `${typed}: ${s.before}${s.match}${s.after}`);
    }
    assert.ok((({ before, match, after }) => before + match + after)(snippet(r, "slope")!).startsWith("Its write-up."), "its write-up is markdown still");
  }
});

test("words found only in a link's address show the link's words, never its Markdown", () => {
  const r = { kind: "Note", id: "a:note/n", name: "n", docs_text: "Across [80,227](cb:acme/rates:claim/migration#n) county-years it holds." } as any;
  const { pieces, ...said } = snippet(r, "migration")!;
  assert.deepEqual(said, { before: "Across ", match: "80,227", after: " county-years it holds." });
  assert.deepEqual(pieces, [{ text: "Across ", marked: false }, { text: "80,227", marked: true }, { text: " county-years it holds.", marked: false }]);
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
  assert.deepEqual(queryWords("forecast-band twenty_day"), ["forecast-band", "twenty_day"]);
  assert.deepEqual(queryWords("#us-rates outlook"), ["#us-rates", "outlook"]);
  assert.deepEqual(queryWords("yield curve at the end"), ["yield", "curve", "end"]);
  assert.deepEqual(queryWords("at the"), ["at", "the"]); // all that was typed
  assert.deepEqual(advancedSearch([band], { query: "forecast bond" }).items, []);
});

test("the trace box of the lineage has no matcher of its own", () => {
  const parts = readFileSync(new URL("../src/components/parts.tsx", import.meta.url), { encoding: "utf8" });
  assert.match(parts, /advancedSearch\(drawn, \{ query \}\)/);
  assert.doesNotMatch(parts, /fuzzyScore|indexOf\(q\)/);
});

// --- what a reader who typed the words of a number found, 2026-12-29 ---------------------------------

const marked = (r: any, typed: string) => snippet(r, folded(typed))!.pieces.filter((p) => p.marked).map((p) => p.text);

// search_cases.json: one small index and what a search of it finds, in order. tests/test_both_searches_find_alike.py asks `chartbook search` the same.
test("the site's search and `chartbook search` find the same, in one order, by one table", () => {
  const table = JSON.parse(readFileSync(new URL("search_cases.json", import.meta.url), { encoding: "utf8" }));
  assert.deepEqual(STOP_WORDS, table.stop_words);
  assert.deepEqual(RANKS, table.ranks);
  const kinds: Record<string, string> = { dataframe: "Dataframe", chart: "Chart", claim: "Claim", table: "Table", note: "Note", model: "Model", pipeline: "Pipeline" };
  const records = table.records.map((r: any) => ({ ...r, kind: kinds[r.kind], key: r.id }));
  assert.ok(table.cases.length > 15);
  for (const asked of table.cases) {
    const found = advancedSearch(records, { query: asked.typed }).items;
    assert.deepEqual(found.map((r) => r.id), asked.found, `${asked.typed}: ${asked.why ?? ""}`);
    for (const [id, says] of Object.entries(asked.says ?? {})) {
      const r = found.find((one) => one.id === id)!;
      const said = r._snippet ? { line: r._snippet.pieces.map((p) => p.text).join("") } : r._column ? { column: r._column.name } : r._key ? { value: r._key.name } : r._by ? { [r._by.what.toLowerCase()]: r._by.name } : {};
      assert.deepEqual(said, says, `${asked.typed}: ${id}`);
    }
    for (const [id, words] of Object.entries(asked.marked ?? {}))
      assert.deepEqual(found.find((one) => one.id === id)!._snippet?.pieces.filter((p) => p.marked).map((p) => p.text), words, `${asked.typed}: ${id}`);
  }
});

test("a claim is found by the words of its body and by the keys of its values, close to a name", () => {
  // "10-year yield" did not bring this claim up among the twelve the dialog shows, and "ten-year yield" found it nowhere
  const claim = rec({ kind: "Claim", id: "p:claim/curve_at_end", name: "The yield curve at the end of the sample", body: "The 10-year zero-coupon yield was above the 2-year.", values: { ten_year: { value: 4.26, unit: "pct" }, two_year: 3.47 } });
  const described = rec({ kind: "Chart", id: "p:chart/slopes", name: "A chart", description: "The 10-year yield less the 2-year yield." });
  const written = rec({ id: "p:data/premium", name: "A dataset", docs_text: "The spread between the 10-year yield and shorter ones." });
  assert.equal(score(claim, "10-year zero-coupon yield"), RANKS.claim_says);
  assert.equal(score(claim, "10-year yield"), RANKS.claim_words);
  for (const typed of ["ten year", "ten-year", "Ten_Year", "ten-year yield", "two year curve"]) assert.equal(score(claim, folded(typed)), typed === "Ten_Year" ? RANKS.claim_says : RANKS.claim_words, typed);
  assert.deepEqual(advancedSearch([written, described, claim], { query: "10-year yield" }).items.map((r) => r.id), [claim.id, described.id, written.id]);
  assert.deepEqual(advancedSearch([claim], { query: "ten-year" }).items[0]._key, { name: "ten_year", more: 0 });
  // no word stands for a digit, and a word is not found inside another: "ten" is not in "often"
  assert.equal(score(rec({ kind: "Claim", name: "Rents", body: "Rents often rise within a year." }), "ten year"), -1);
  assert.equal(score(rec({ kind: "Claim", name: "Rents", body: "The 10-year lease." }), "ten year"), -1);
  // the keys are a claim's: a dataset's `values` is nothing a page shows
  assert.equal(score(rec({ name: "Rents", values: { ten_year: 1 } }), "ten year"), -1);
});

test("a claim's body is searched as its page shows it: a link's address is not what it says", () => {
  const citing = rec({ kind: "Claim", id: "p:claim/band", name: "A band", body: "From [4.26%](cb:acme/curve:claim/curve_at_end#ten_year) it widens." });
  assert.equal(score(citing, "ten_year"), RANKS.text); // found, as any text that cites the key is, but not as a claim that says it
  assert.deepEqual(marked(citing, "ten_year"), ["4.26%"]);
  assert.ok(score(rec({ kind: "Claim", name: "A band", body: `it widens ${"](".repeat(50_000)}` }), "nothing") < 0);
});

test("a word of a search is marked where it starts a word, and a common word nowhere", () => {
  // for "yield curve at the end", "m[at]urities" and "calcul[at]ed" were marked
  const r = rec({ docs_text: "Yields of all maturities, calculated at the end. The yield curve of that day." });
  assert.deepEqual(marked(r, "yield curve at the end"), ["Yield", "end", "yield", "curve"]);
  assert.deepEqual(marked(r, "yield"), ["Yield", "yield"]);
  assert.deepEqual(marked(r, "the yield curve of"), ["Yield", "The yield curve of"]); // what was typed whole is marked whole, its common words with it
  assert.deepEqual(marked(r, "of"), ["of", "of"]); // all that was typed
  assert.deepEqual(marked(rec({ docs_text: "Über Zürich: zurich rents." }), "zurich"), ["Zürich", "zurich"]);
  // and where the words shown begin inside a word, that is no word's start
  const cut = rec({ docs_text: `zz inform ${"y".repeat(44)} end here` });
  const shown = snippet(cut, "end form")!;
  assert.ok(shown.before.startsWith("…form "), shown.before);
  assert.deepEqual(shown.pieces.filter((p) => p.marked).map((p) => p.text), ["end"]);
  // what was typed whole and is only inside a word is still shown where it is
  assert.deepEqual(marked(rec({ docs_text: "The inflation rate." }), "flation"), ["flation"]);
});

test("each word of a search has to start a word of the record", () => {
  const corporate = rec({ id: "c", name: "Corporate bonds", docs_text: "Spreads at the end of 2010." });
  assert.equal(score(corporate, "rate end"), -1); // "rate" is in "Corporate", and is not a word of it
  assert.equal(score(corporate, "10 end"), -1);
  assert.equal(score(corporate, "bonds end"), RANKS.words);
  assert.equal(score(corporate, "bonds at the end"), RANKS.words); // "at" and "the" are not asked for
  assert.equal(score(rec({ name: "Bonds", docs_text: "No such words." }), "bonds at the end"), -1);
  assert.equal(score(corporate, "rate"), RANKS.name_says); // what was typed whole is found wherever it is, as before
});

test("the lines of the dialog and of the search page are drawn from the same pieces", () => {
  for (const file of ["components/Shell.tsx", "pages/SearchPage.tsx"]) {
    const source = readFileSync(new URL(`../src/${file}`, import.meta.url), { encoding: "utf8" });
    assert.match(source, /<SnippetFound snippet=\{r\._snippet\} \/>/, file);
    assert.doesNotMatch(source, /_snippet\.(before|match|after)/, file);
  }
});

test("a dataset is found by its ID written with its kind or without, and letters are never found across a pipeline's name", () => {
  // A site's page writes `data.load("acme/rates:yields")`, and `chartbook search` prints acme/rates:dataframe/yields: each found nothing in the other
  const yields = rec({ id: "acme/rates:yields", name: "Treasury yields" });
  const chart = rec({ kind: "Chart", id: "acme/rates:chart/curve", name: "Curve" });
  for (const typed of ["acme/rates:yields", "acme/rates:dataframe/yields", "ACME/Rates:Dataframe/Yields", "dataframe/yields"])
    assert.deepEqual(advancedSearch([chart, yields], { query: typed }).items.map((r) => r.id), [yields.id], typed);
  const asPrinted = rec({ id: "acme/rates:dataframe/yields", name: "Treasury yields" });
  for (const typed of ["acme/rates:yields", "acme/rates:dataframe/yields"]) assert.equal(score(asPrinted, typed), RANKS.id, typed);
  assert.equal(score(chart, "acme/rates:curve"), -1, "only a dataset's kind may be left out");
  // "unit" found the dataset `other` of the pipeline `funding`: f-U-N-d-I-ng:o-T-her
  assert.equal(score(rec({ id: "acme/funding:other", name: "Other series" }), "unit"), -1);
  assert.equal(score(rec({ id: "acme/funding:other", name: "Other series" }), "oth"), RANKS.name_starts);
  assert.equal(score(rec({ id: "acme/funding:monthly_other", name: "Series" }), "mto"), RANKS.letters);
});
