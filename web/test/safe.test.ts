// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { alignOnly } from "../src/safe.ts";

test("of a stored table's style its text-align alone is kept", () => {
  assert.equal(alignOnly("text-align:right"), "text-align: right");
  assert.equal(alignOnly("position:fixed; TEXT-ALIGN: Center; inset:0"), "text-align: center");
  for (const none of ["position:fixed;inset:0", "text-align:url(x)", "x-text-align:right", ""]) assert.equal(alignOnly(none), "");
});
