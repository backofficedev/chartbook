import assert from "node:assert/strict";
import { test } from "node:test";
import { Addresses, askedBy, viewOf } from "../src/searchView.ts";

test("a search is the same after its address", () => {
  const asked = { q: "rates", kind: "Chart,Table", pipeline: "a/b", tag: "Rates", sort: "name" };
  assert.deepEqual(askedBy(viewOf(asked)), asked);
  assert.deepEqual(askedBy(viewOf({})), { q: undefined, kind: undefined, pipeline: undefined, tag: undefined, sort: undefined });
});

test("what the page wrote itself is not read back over what was typed since", () => {
  const a = new Addresses({});
  a.wrote({ q: "r" });
  a.wrote({ q: "ra" });
  assert.equal(a.came({ q: "r" }), false);
  assert.equal(a.came({ q: "ra" }), false);
  assert.equal(a.came({}), true, "somebody went back to the empty search");
});

test("a click that changes nothing does not hide the address somebody goes to next", () => {
  const a = new Addresses({});
  a.wrote({}); // Type: All, which was on
  a.wrote({ q: "evil" });
  assert.equal(a.came({ q: "evil" }), false);
  assert.equal(a.came({}), true);
  const b = new Addresses({ q: "plain" });
  b.wrote({ q: "plain" });
  b.wrote({ q: "plainer" });
  assert.equal(b.came({ q: "plainer" }), false);
  assert.equal(b.came({ q: "plain" }), true);
});

test("a list keeps any filter of its own in the address by the same rules", () => {
  const a = new Addresses({ q: "yield", sort: undefined });
  a.wrote({ sort: "-rows", q: "yield" });
  assert.equal(a.came({ q: "yield", sort: "-rows", pipeline: undefined }), false, "the order of the names and an empty one say nothing");
  assert.equal(a.came({ q: "yield" }), true, "Back");
});
