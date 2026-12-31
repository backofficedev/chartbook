// Run with `npm test`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { activityWords, changeWords, changeWordsGrown, grownWords, latestVerdict, pinWords, reviewCoverage, reviewedCommit, reviewStatusLabel, reviewTitle, reviewWords, severalStores, standingCounts, takenBackBy, verdictTone, verdictWords } from "../src/snapshotWords.ts";

test("a snapshot says what changed in it", () => {
  assert.equal(changeWords({ changes: 0 }, false), "Nothing changed.");
  assert.equal(changeWords({ changes: 2 }, false), "2 changed");
  assert.equal(changeWords({ changes: "Rows: 10 → 12\nmore" }, false), "Rows: 10 → 12");
  assert.equal(changeWords({ changes: 2, words: "Its own words" }, false), "Its own words");
});

test("only the oldest snapshot is the first; a later one the build could not compare says so", () => {
  // found on a catalog, 2026-12-05: every snapshot after one with no index, and the snapshot itself, said it was the first
  assert.equal(changeWords({}, true), "First snapshot in this store");
  assert.equal(changeWords({}, false), "Not compared with the snapshot before.");
  assert.equal(changeWords({ no_index: "was not recorded when the snapshot was made" }, false), "Its index was not recorded when the snapshot was made.");
});

test("an asset's line for a snapshot that does not hold it says so", () => {
  // an asset added later was listed as first in every snapshot from before it
  assert.equal(changeWords({ present: false }, true), "Not in this snapshot.");
  assert.equal(changeWords({ present: false }, false), "Not in this snapshot.");
  assert.equal(changeWords({ present: true, words: "added" }, false), "added");
});

test("the catalog's Activity names the assets that changed, and says a later snapshot with none of them changed as its tab does", () => {
  assert.equal(activityWords({ changes: 1 }, ["Rates", "Spreads"], false), "Changed: Rates, Spreads");
  // found on a catalog, 2026-12-05: a snapshot that changed a note, not an asset, was said to be the first
  assert.equal(activityWords({ changes: 1 }, [], false), "1 changed");
  assert.equal(activityWords({ changes: 0 }, [], false), "Nothing changed.");
  assert.equal(activityWords({}, [], true), "First snapshot in this store");
  assert.equal(activityWords({}, [], false), "Not compared with the snapshot before.");
});

test("a review's badge says what `chartbook audit` says: out of date, never historical", () => {
  assert.equal(reviewStatusLabel({ current: true, status: "fresh" }), "current");
  assert.equal(reviewStatusLabel({ current: false, status: "stale" }), "out of date");
  assert.equal(reviewStatusLabel({ current: false, status: "unmatched" }), "not in this pipeline");
  assert.equal(reviewStatusLabel({ current: false, status: "unbuilt" }), "not built");
  assert.equal(reviewStatusLabel({ current: false, status: "unbuilt", why: "it cannot be checked until tables/fit.tex is built" }), "cannot be checked");
  assert.equal(reviewStatusLabel({ current: false }), "out of date");
});

test("a snapshot in which only the pipeline's own record changed says that, and counts no asset", () => {
  assert.equal(changeWords({ changes: 0, details: true }, false), "Only the pipeline's own details changed.");
  assert.equal(changeWords({ changes: 2, details: true }, false), "2 changed");
});

test("a review's verdict is words, and a dependency's review names the commit", () => {
  assert.equal(verdictWords("changes_requested"), "Changes requested");
  assert.equal(verdictWords("approved"), "Approved");
  assert.equal(verdictWords(undefined), "Reviewed");
  assert.equal(reviewedCommit("commit:d7addab0123456789@2026-12-27T14:04:32Z"), "d7addab");
  assert.equal(reviewedCommit("cab3ad9507"), undefined);
});

test("a verdict is coloured by what it says, and only an approval as one", () => {
  for (const [verdict, tone] of [["approved", "good"], ["Verified", "good"], ["rejected", "bad"], ["not_approved", "bad"], ["changes_requested", "warn"], ["changes requested", "warn"], ["needs work", "warn"], ["approved with changes", "warn"], ["accepted with changes", "warn"], ["passed with minor revisions", "warn"], ["ok but fix the unit", "warn"], ["Approved.", "good"], ["approved with no changes", "good"], ["see my note", "neutral"], ["", "neutral"], [undefined, "neutral"]] as const)
    assert.equal(verdictTone(verdict), tone, String(verdict));
});

// verdict_cases.json: one table of which verdicts approve. tests/test_which_verdicts_approve.py asks Python the same.
test("a verdict is read as the table of cases says, which Python is held to as well", () => {
  const table = JSON.parse(readFileSync(new URL("verdict_cases.json", import.meta.url), { encoding: "utf8" }));
  assert.ok(table.cases.length > 100);
  for (const { verdict, approves, tone, taken_back_by } of table.cases) {
    assert.equal(verdictTone(verdict), tone, verdict);
    assert.equal(verdictTone(verdict) === "good", approves, verdict);
    assert.equal(takenBackBy(verdict) ?? null, taken_back_by, verdict);
  }
});

test("the newest review with a verdict is the one a page's top says", () => {
  const review = (verdict: any, reviewed_at?: string, over = {}) => ({ current: true, fields: { verdict, reviewed_at, reviewer: "wei" }, ...over });
  const last = latestVerdict([review(3, "2026-06-01"), review("approved", "2026-05-01", { scope: "pipeline" }), review("rejected"), review("approved", "2026-01-01")]);
  assert.deepEqual([last?.verdict, last?.tone, last?.reviewer], ["rejected", "bad", "wei"]);
  assert.equal(latestVerdict(undefined), undefined);
});

test("a dependency says its commit, and nothing where none is known", () => {
  assert.equal(pinWords({ commit: "18b51f304172d65e721153bf9dbe40b59894fac1" }), "pinned at 18b51f3");
  // found on a snapshot's own site, 2026-12-28: "pinned at", and nothing after it
  assert.equal(pinWords({}), "");
  assert.equal(pinWords(undefined), "");
});

test("a dataframe that grew says by how many rows and through which date", () => {
  // found by a newcomer, 2026-12-28: `chartbook snapshot` said "66 new rows, through 2025-12-31" and the site "data changed; data reaches further"
  const day = (iso: string) => iso.slice(0, 10);
  const before = { row_count: 16775, last: "2025-09-30T00:00:00" };
  const now = { row_count: 16841, last: "2025-12-31T00:00:00" };
  assert.equal(grownWords(now, before, day), "66 more rows, through 2025-12-31");
  assert.equal(grownWords({ row_count: 16776, last: before.last }, before, day), "1 more row");
  assert.equal(grownWords({ row_count: 16776 }, { row_count: 16775 }, day), "1 more row");
  // nothing is said of one that shrank, stayed as it was, is new, or has no count
  for (const [a, b] of [[before, now], [now, now], [now, undefined], [now, { present: false }], [now, {}], [{ last: now.last }, before], [{ ...now, present: false }, before]] as const)
    assert.equal(grownWords(a, b, day), "");
});

test("the count takes the place of the words that say only that the data changed, and of no others", () => {
  const grown = "66 more rows, through 2025-12-31";
  assert.equal(changeWordsGrown({ words: "data changed; data reaches further" }, false, grown), grown);
  assert.equal(changeWordsGrown({ words: "columns changed; data changed" }, false, grown), `${grown}; columns changed`);
  assert.equal(changeWordsGrown({ words: "data changed" }, false, ""), "data changed");
  assert.equal(changeWordsGrown({ changes: "Nothing changed." }, false, ""), "Nothing changed.");
});

test("a review badge says the writer's word, the same beside a title and in a list, and judges nothing", () => {
  assert.deepEqual(reviewWords({ state: "reviewed" }), { state: "reviewed", words: "Reviewed", tone: "good" });
  // a review of the definition alone vouches for how a number is made, and for no number: it was green "Reviewed" after every number had changed
  assert.deepEqual(reviewWords({ state: "method_reviewed" }), { state: "method_reviewed", words: "Method reviewed", tone: "neutral" });
  assert.deepEqual(reviewWords({ state: "out_of_date" }), { state: "out_of_date", words: "Review out of date", tone: "warn" });
  assert.deepEqual(reviewWords({ state: "not_approved" }), { state: "not_approved", words: "Not approved", tone: "warn" });
  // somebody reviewed it, and a file that it was given for is not here: neither "Reviewed" nor "Not reviewed" is so
  assert.deepEqual(reviewWords({ state: "unchecked" }), { state: "unchecked", words: "Review not checked", tone: "neutral" });
  assert.deepEqual(reviewWords({ state: "none" }), { state: "none", words: "Not reviewed", tone: "neutral" });
  // nothing where the writer said nothing (the pipeline records no review, or the site shows none), nor for a word this does not know
  assert.equal(reviewWords(undefined), undefined);
  assert.equal(reviewWords({ state: "constructor" }), undefined);
  // it once judged for itself, by the best of the reviews: one current review of the definition was green "Reviewed · current"
  // beside a review of the numbers that was out of date. Nothing in this file reads a review's `current` to say how an asset stands.
  const source = readFileSync(new URL("../src/snapshotWords.ts", import.meta.url), "utf8");
  assert.ok(!/export function reviewState\b/.test(source));
});

test("a review badge's tooltip says each of the numbers and the definition, and claims no more than the page knows", () => {
  assert.equal(reviewTitle({ state: "none" }, false), "No review of this is recorded");
  assert.equal(reviewTitle({ state: "none" }, true), "The snapshot shown here records no review of this");
  assert.equal(reviewTitle({ state: "out_of_date", value: "out of date", definition: "current" }, false), "The review of its numbers is out of date; its definition was reviewed as it is here");
  assert.equal(reviewTitle({ state: "reviewed", value: "current", definition: "none" }, true), "Its numbers were reviewed as they are here, as of the snapshot shown here");
  // A chart has no numbers of its own: the page says "of its file" of the same review, and so does `chartbook audit`
  assert.equal(reviewTitle({ state: "out_of_date", value: "out of date", definition: "none" }, false, "Chart"), "The review of its file is out of date");
  // Of its definition alone, the first thing said is what nobody reviewed
  assert.equal(reviewTitle({ state: "method_reviewed", value: "none", definition: "current" }, false), "How it is made was reviewed, and nobody has reviewed the numbers shown here");
  assert.equal(reviewTitle({ state: "method_reviewed", value: "none", definition: "current" }, false, "Chart"), "How it is made was reviewed, and nobody has reviewed the file shown here");
  assert.equal(reviewTitle({ state: "unchecked", value: "not checked", definition: "none" }, false), "The review of its numbers cannot be checked");
  assert.equal(reviewTitle({ state: "method_reviewed", value: "not checked", definition: "current" }, false), "How it is made was reviewed; the review of its numbers cannot be checked");
  // a claim that shows no number is its words, and those are its definition
  assert.equal(reviewTitle({ state: "reviewed", value: "none", definition: "current" }, false), "Its definition was reviewed as it is here");
  assert.equal(reviewTitle({ state: "not_approved", value: "current", definition: "none" }, false), "A reviewer's last word on it is no approval; its numbers were reviewed as they are here");
});

test("a review that a later one replaced is earlier, and one of another version is out of date", () => {
  assert.equal(reviewStatusLabel({ current: false, status: "stale", in_force: false }), "earlier");
  assert.equal(reviewStatusLabel({ current: true, status: "fresh", in_force: false }), "earlier");
  assert.equal(reviewStatusLabel({ current: false, status: "stale", in_force: true }), "out of date");
  assert.equal(reviewStatusLabel({ current: true, status: "fresh" }), "current");
});

test("a catalog counts, by kind, what is reviewed, and lists what is not, by the writer's word", () => {
  const recs = [
    { id: "c1", kind: "Claim", review: { state: "reviewed" } },
    { id: "m1", kind: "Model", review: { state: "none" } },
    { id: "c2", kind: "Claim", review: { state: "out_of_date" } },
    { id: "c3", kind: "Claim", review: { state: "not_approved" } },
    { id: "t1", kind: "Table", review: { state: "none" } },
    { id: "t2", kind: "Table" }, // of a pipeline that records no review, or shows none: not counted
    { id: "ch", kind: "Chart", review: { state: "reviewed" } }, // not a kind that is counted
  ];
  const { counts, without } = reviewCoverage(recs, ["Claim", "Table", "Model"]);
  assert.deepEqual(counts, [{ kind: "Claim", total: 3, reviewed: 1 }, { kind: "Table", total: 1, reviewed: 0 }, { kind: "Model", total: 1, reviewed: 0 }]);
  assert.deepEqual(without.map((r) => r.id), ["c2", "c3", "t1", "m1"]);
  assert.deepEqual(reviewCoverage([], ["Claim"]), { counts: [{ kind: "Claim", total: 0, reviewed: 0 }], without: [] });
  // one whose definition alone was reviewed is not counted as reviewed: it is listed with those that are not
  const method = { id: "c4", kind: "Claim", review: { state: "method_reviewed" } };
  assert.deepEqual(reviewCoverage([recs[0], method], ["Claim"]), { counts: [{ kind: "Claim", total: 2, reviewed: 1 }], without: [method] });
  assert.deepEqual(standingCounts(["none", "reviewed", undefined, "reviewed", "method_reviewed", "out_of_date"]), [
    { state: "reviewed", said: "reviewed", count: 2 },
    { state: "method_reviewed", said: "not reviewed, only the method", count: 1 },
    { state: "out_of_date", said: "with a review out of date", count: 1 },
    { state: "none", said: "not reviewed", count: 1 },
  ]);
});

test("a snapshot's store is named only where a project is in more than one", () => {
  assert.equal(severalStores([{ store: "lab" }, { store: "default" }, { store: "lab" }]), true);
  assert.equal(severalStores([{ store: "lab" }, { store: "lab" }]), false);
  assert.equal(severalStores([{ store: "lab" }, {}]), false);
  assert.equal(severalStores(undefined), false);
});
