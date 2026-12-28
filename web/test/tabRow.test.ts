// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { outOfSight, toShow } from "../src/tabRow.ts";

test("a row of tabs that does not fit says at which end there is more", () => {
  // found by a newcomer on a phone, 2026-12-28: the last tabs were cut off, and nothing said that the row scrolls
  assert.deepEqual(outOfSight({ scrollLeft: 0, clientWidth: 350, scrollWidth: 350 }), { before: false, after: false });
  assert.deepEqual(outOfSight({ scrollLeft: 0, clientWidth: 350, scrollWidth: 520 }), { before: false, after: true });
  assert.deepEqual(outOfSight({ scrollLeft: 90, clientWidth: 350, scrollWidth: 520 }), { before: true, after: true });
  assert.deepEqual(outOfSight({ scrollLeft: 169.6, clientWidth: 350, scrollWidth: 520 }), { before: true, after: false });
});

test("the tab that is open is brought into sight, and one in sight moves nothing", () => {
  const row = { scrollLeft: 0, clientWidth: 350, scrollWidth: 520 };
  assert.equal(toShow(row, { left: 60, width: 90 }), 0);
  assert.equal(toShow(row, { left: 430, width: 90 }), 210); // the browser stops at the row's end
  assert.equal(toShow({ ...row, scrollLeft: 170 }, { left: 0, width: 90 }), 0);
});
