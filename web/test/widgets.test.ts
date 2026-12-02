// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { drawable } from "../src/widgetModules.ts";
import { framePolicy, safeColor, scriptJson, widgetFrameDoc } from "../src/widgetFrame.ts";

test("only ipywidgets 8's own modules are drawn", () => {
  assert.equal(drawable("@jupyter-widgets/controls", "2.0.0"), true);
  assert.equal(drawable("@jupyter-widgets/base", "^2.0.0"), true);
  assert.equal(drawable("@jupyter-widgets/output", "1.0.0"), true);
  assert.equal(drawable("@jupyter-widgets/controls", "1.5.0"), false); // ipywidgets 7
  assert.equal(drawable("bqplot", "^0.6.0"), false); // would be fetched from a CDN
  assert.equal(drawable("constructor", "2.0.0"), false);
  assert.equal(drawable(undefined, "2.0.0"), false);
  assert.equal(drawable("@jupyter-widgets/controls", 2), false);
});

const frame = (over: Record<string, unknown> = {}) =>
  widgetFrameDoc({ id: "cb-frame-1", model: "m1", state: { m1: { state: { value: "</script><script>alert(1)</script>" } } }, text: "IntSlider(<b>)", nonce: "abc123", ...over } as any);

test("a widget's frame fetches nothing and runs only scripts with its nonce", () => {
  const doc = frame();
  const policy = framePolicy("abc123");
  assert.match(policy, /default-src 'none'/);
  assert.match(policy, /script-src 'nonce-abc123'(;|$)/);
  assert.doesNotMatch(policy, /unsafe-inline'[^;]*script|https?:|file:/);
  assert.ok(doc.includes(`content="${policy.replace(/'/g, "&#39;")}"`));
  const scripts = doc.match(/<script[^>]*>/g)!;
  assert.deepEqual(scripts, ['<script type="application/json" id="cb-widget-state">', '<script nonce="abc123">']);
});

test("the saved state cannot end its script element, and the text is text", () => {
  const doc = frame();
  assert.equal((doc.match(/<\/script>/g) || []).length, 2); // the state's, and the frame's own
  assert.ok(doc.includes("\\u003c/script>\\u003cscript>alert(1)\\u003c/script>"));
  assert.equal(JSON.parse(scriptJson({ a: "</script>" }).replace(/\\u003c/g, "<")).a, "</script>");
  assert.ok(doc.includes("<pre>IntSlider(&lt;b&gt;)</pre>"));
  assert.ok(doc.includes('data-cb-view="m1"'));
});

test("the frame takes the widget code only from its page, once", () => {
  const doc = frame();
  assert.match(doc, /e\.source!==parent\|\|done/);
  assert.match(doc, /s\.nonce=n;s\.textContent=w\.code/);
});

test("a nonce or a colour cannot write into the frame's page", () => {
  const doc = frame({ nonce: 'x" onload="alert(1)', colors: { ink: "red;}</style><script>alert(1)</script>", accent: "#2a78d6" } });
  assert.ok(doc.includes('nonce="xonloadalert1"'));
  assert.ok(!doc.includes("alert(1)</script>"));
  assert.equal(safeColor("rgb(20 20 19 / 0.5)", "x"), "rgb(20 20 19 / 0.5)");
  assert.equal(safeColor("#f0efec", "x"), "#f0efec");
  assert.equal(safeColor("url(https://example.com)", "x"), "x");
});

test("the frame takes the site's colour scheme", () => {
  assert.match(frame({ scheme: "dark" }), /color-scheme:dark/);
  assert.match(frame(), /color-scheme:light/);
});
