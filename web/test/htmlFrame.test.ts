// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { htmlFrame } from "../src/htmlFrame.ts";

const colors = { ink: "#111", ink2: "#222", ink3: "#333", line: "#ddd", lineStrong: "#bbb" };
const frame = (more: object) => htmlFrame({ html: "<table><tr><td>1</td></tr></table>", id: "f1", untrusted: true, scripted: false, dark: false, colors, paper: { ...colors, line: "#eee" }, ...more });

test("a stored output's table has the page's own look, light and dark, and scrolls inside its frame", () => {
  const page = frame({});
  assert.match(page, /table\{border:0;/);
  assert.match(page, /border-bottom:1px solid #ddd/);
  assert.match(page, /overflow:auto/);
  assert.match(page, /color-scheme:light/);
  assert.match(frame({ dark: true }), /color-scheme:dark/);
});

test("on paper a stored output's table has the light theme's colours", () => {
  const page = frame({ dark: true });
  assert.match(page.slice(page.indexOf("@media print")), /color-scheme:light.*border-bottom:1px solid #eee/);
});

test("a frame that has no height yet asks for it again: out of sight a browser tells it of none, and a table was cut to one row", () => {
  assert.match(frame({}), /if\(!h&&n\+\+<50\)setTimeout\(p,50\)/);
});

test("an output with scripts of its own is drawn as it says", () => {
  assert.doesNotMatch(frame({ scripted: true }), /border-bottom:1px solid/);
});

test("a stored output's frame keeps its policy, before anything of the output", () => {
  const page = frame({ scripted: true });
  assert.match(page, /default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:;/);
  assert.ok(page.indexOf("Content-Security-Policy") < page.indexOf("<style>") && page.indexOf("<style>") < page.indexOf("<table>"));
});
