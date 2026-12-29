// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { shouldReload } from "../src/rebuilt.ts";

test("a page loads again where the site was built since, and only then", () => {
  // found 2026-12-29: after `chartbook catalog build` ran again, a page that was open kept the lists of the build before
  const loaded = "2026-12-29T10:00:00+00:00";
  const later = "2026-12-29T10:05:00+00:00";
  assert.equal(shouldReload(loaded, later, null), true);
  assert.equal(shouldReload(loaded, loaded, null), false);
});

test("a page that already loaded again for a build does not go round", () => {
  // a browser that hands the page its old copy of the data would otherwise load it again on every move
  const loaded = "2026-12-29T10:00:00+00:00";
  const later = "2026-12-29T10:05:00+00:00";
  assert.equal(shouldReload(loaded, later, later), false);
  assert.equal(shouldReload(loaded, "2026-12-29T10:09:00+00:00", later), true);
});

test("a stamp that says nothing, or a page that knows no time, reloads nothing", () => {
  assert.equal(shouldReload("2026-12-29T10:00:00+00:00", undefined, null), false);
  assert.equal(shouldReload("2026-12-29T10:00:00+00:00", "", null), false);
  assert.equal(shouldReload("2026-12-29T10:00:00+00:00", 7, null), false);
  assert.equal(shouldReload(undefined, "2026-12-29T10:05:00+00:00", null), false);
});
