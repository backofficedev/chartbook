// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { search, snippet } from "../src/search.ts";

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
