// Run with `npm test`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { matchesFilter } from "../src/search.ts";

const lists = readFileSync(new URL("../src/pages/Lists.tsx", import.meta.url), { encoding: "utf8" });

/** The body of one exported page function in Lists.tsx, up to the next export. */
function body(name: string): string {
  const at = lists.indexOf(`export function ${name}(`);
  assert.ok(at >= 0, name);
  const next = lists.indexOf("\nexport ", at + 1);
  return lists.slice(at, next < 0 ? undefined : next);
}

for (const page of ["TablesPage", "NotesPage", "ClaimsPage"]) {
  test(`${page} is paged and filtered, its hooks before any return`, () => {
    const text = body(page);
    const paged = text.indexOf("usePaged(");
    const filter = text.indexOf("useListView(");
    assert.ok(paged > 0 && filter > 0, page);
    // the first return of the function itself (two spaces in), not one inside a useMemo
    const firstReturn = text.indexOf("\n  return ");
    assert.ok(firstReturn > 0, page);
    assert.ok(paged < firstReturn && filter < firstReturn, `${page}: hooks come before the first return`);
    assert.ok(text.includes("{pager}"), page);
  });
}

test("the filter reads a record's title, name, description and ID", () => {
  const r = { id: "acme/p:table/ols", name: "OLS", description: "Baseline &#44; regression" };
  assert.ok(matchesFilter(r, ""));
  assert.ok(matchesFilter(r, "ols"));
  assert.ok(matchesFilter(r, "baseline , regr"));
  assert.ok(matchesFilter({ ...r, title: "Table One" }, "table one"));
  assert.ok(!matchesFilter(r, "nothing"));
  assert.ok(matchesFilter({ ...r, tags: ["Rates"] }, "rates"));
});
