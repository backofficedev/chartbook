// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { isGone } from "../src/gone.ts";

test("what the newest snapshot does not have is gone, and a review of an older version is not", () => {
  assert.equal(isGone({ kind: "Chart", current: false }), true);
  assert.equal(isGone({ kind: "Chart", current: true }), false);
  assert.equal(isGone({ kind: "Chart" }), false);
  assert.equal(isGone({ kind: "Review", current: false }), false);
});
