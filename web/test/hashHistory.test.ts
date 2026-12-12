// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { hashRoutePath, relativeHashHistory, relativeHashHref } from "../src/hashHistory.ts";

function fakeWindow(pathname: string, hash: string): any {
  const listeners: Record<string, unknown[]> = {};
  return {
    location: { pathname, search: "", hash, href: `http://x${pathname}${hash}` },
    history: { state: undefined, length: 1, pushState() {}, replaceState() {}, back() {}, forward() {}, go() {} },
    document: { baseURI: `http://x${pathname}` },
    addEventListener(name: string, fn: unknown) { (listeners[name] ??= []).push(fn); },
    removeEventListener() {},
  };
}

test("a rendered link is relative to its page: never '/#/…', never the page's folder", () => {
  for (const pathname of ["/", "/sub/site/", "/Users/me/site/index.html"]) {
    const history = relativeHashHistory(fakeWindow(pathname, "#/tables"));
    for (const to of ["/", "/p/acme--demo/table/t1", "/tables?q=x"]) {
      const href = history.createHref(to);
      assert.ok(!href.startsWith("/#"), href);
      assert.ok(href.startsWith("#/"), href);
      assert.equal(href, `#${to}`);
    }
    assert.equal(history.location.pathname, "/tables");
  }
  assert.equal(relativeHashHref("/p/a"), "#/p/a");
});

test("the route is read from the hash as createHashHistory reads it", () => {
  assert.equal(hashRoutePath("", ""), "/");
  assert.equal(hashRoutePath("#/p/a", ""), "/p/a");
  assert.equal(hashRoutePath("#/p/a?tab=source", ""), "/p/a?tab=source");
  assert.equal(hashRoutePath("#/p/a#here", "?x=1"), "/p/a?x=1#here");
});
