// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { activityWords, changeWords, changeWordsGrown, grownWords, latestVerdict, pinWords, reviewCoverage, reviewedCommit, reviewState, reviewStateTitle, reviewStatusLabel, verdictTone, verdictWords } from "../src/snapshotWords.ts";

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

test("a review's badge says what `chartbook audit` says: stale, never historical", () => {
  assert.equal(reviewStatusLabel({ current: true, status: "fresh" }), "current");
  assert.equal(reviewStatusLabel({ current: false, status: "stale" }), "stale");
  assert.equal(reviewStatusLabel({ current: false, status: "unmatched" }), "unmatched");
  assert.equal(reviewStatusLabel({ current: false, status: "unbuilt" }), "unbuilt");
  assert.equal(reviewStatusLabel({ current: false }), "stale");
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
  for (const [verdict, tone] of [["approved", "good"], ["Verified", "good"], ["rejected", "bad"], ["not_approved", "bad"], ["changes_requested", "warn"], ["changes requested", "warn"], ["needs work", "warn"], ["approved with changes", "warn"], ["see my note", "neutral"], ["", "neutral"], [undefined, "neutral"]] as const)
    assert.equal(verdictTone(verdict), tone, String(verdict));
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

test("the state of a record's reviews is the best of them, in the words a review has", () => {
  const rev = (status: string, verdict = "approved", over: Record<string, unknown> = {}) => ({ scope: "value", current: status === "fresh", status, fields: { verdict }, ...over });
  assert.deepEqual(reviewState(undefined), { state: "none", words: "Not reviewed", tone: "neutral", current: 0, total: 0 });
  // a review of a whole other pipeline is on the pipeline's page, and is not of this record
  assert.equal(reviewState([rev("fresh", "approved", { scope: "pipeline" })]).state, "none");
  assert.deepEqual(reviewState([rev("fresh"), rev("stale")]), { state: "current", words: "Reviewed · current", tone: "good", current: 1, total: 2 });
  assert.deepEqual(reviewState([rev("stale"), rev("stale")]), { state: "stale", words: "Review out of date", tone: "warn", current: 0, total: 2 });
  assert.equal(reviewState([rev("unbuilt"), rev("stale")]).state, "stale");
  assert.equal(reviewState([rev("unbuilt")]).words, "Review · unbuilt");
  assert.equal(reviewState([rev("unmatched")]).words, "Review · unmatched");
  // green is an approval's alone: "Rejected" once had a green "current" beside it
  assert.equal(reviewState([rev("fresh", "rejected")]).tone, "neutral");
  assert.equal(reviewState([rev("fresh", "rejected"), rev("fresh", "approved")]).tone, "neutral");
  assert.equal(reviewState([{ scope: "value", current: true, status: "fresh", fields: { reviewer: "ann" } }]).tone, "neutral");
});

test("a review badge's tooltip claims no more than the page knows", () => {
  assert.equal(reviewStateTitle(reviewState(undefined), false), "No review of this is recorded");
  assert.equal(reviewStateTitle(reviewState(undefined), true), "The snapshot shown here records no review of this");
  const two = reviewState([{ current: true, status: "fresh", fields: {} }, { current: false, status: "stale", fields: {} }]);
  assert.equal(reviewStateTitle(two, false), "1 of 2 reviews is of this version");
  assert.equal(reviewStateTitle(two, true), "1 of 2 reviews is of this version, as of the snapshot shown here");
  assert.equal(reviewStateTitle(reviewState([{ current: false, status: "stale", fields: {} }]), true), "Its review is of an earlier version, as of the snapshot shown here");
});

test("a catalog counts, by kind, what has a current review, and lists what has none", () => {
  const rev = (status: string) => ({ scope: "value", current: status === "fresh", status, fields: { verdict: "approved" } });
  const recs = [
    { id: "c1", kind: "Claim", reviews: [rev("fresh"), rev("stale")] },
    { id: "m1", kind: "Model" },
    { id: "c2", kind: "Claim", reviews: [rev("stale")] },
    { id: "t1", kind: "Table", reviews: [] },
    { id: "ch", kind: "Chart" }, // not a kind that is counted
  ];
  const { counts, without } = reviewCoverage(recs, ["Claim", "Table", "Model"]);
  assert.deepEqual(counts, [{ kind: "Claim", total: 2, current: 1 }, { kind: "Table", total: 1, current: 0 }, { kind: "Model", total: 1, current: 0 }]);
  assert.deepEqual(without.map((r) => r.id), ["c2", "t1", "m1"]);
  assert.deepEqual(reviewCoverage([], ["Claim"]), { counts: [{ kind: "Claim", total: 0, current: 0 }], without: [] });
});
