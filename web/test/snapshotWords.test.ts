// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { activityWords, changeWords, latestVerdict, pinWords, reviewedCommit, reviewStatusLabel, verdictTone, verdictWords } from "../src/snapshotWords.ts";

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
  const review = (verdict: any, reviewed_at: string, over = {}) => ({ current: true, fields: { verdict, reviewed_at, reviewer: "wei" }, ...over });
  const last = latestVerdict([review("approved", "2026-01-01"), review("rejected", "2026-03-01"), review("approved", "2026-05-01", { scope: "pipeline" }), review(3, "2026-06-01")]);
  assert.deepEqual([last?.verdict, last?.tone, last?.reviewer], ["rejected", "bad", "wei"]);
  assert.equal(latestVerdict(undefined), undefined);
});

test("a dependency says its commit, and nothing where none is known", () => {
  assert.equal(pinWords({ commit: "18b51f304172d65e721153bf9dbe40b59894fac1" }), "pinned at 18b51f3");
  // found on a snapshot's own site, 2026-12-28: "pinned at", and nothing after it
  assert.equal(pinWords({}), "");
  assert.equal(pinWords(undefined), "");
});
