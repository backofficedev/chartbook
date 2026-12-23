// Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { drawable } from "../src/widgetModules.ts";
import { framePolicy, safeColor, scriptJson, themeCss, widgetFrameDoc } from "../src/widgetFrame.ts";
import { cleanFields, cleanModels, pairedView, PURIFY, WATCHED_FIELDS } from "../src/widgetSanitize.ts";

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

test("the frame takes the widget code and the theme only from its page, the code once", () => {
  const doc = frame();
  assert.match(doc, /if\(e\.source!==parent\|\|!e\.data\)return/);
  assert.match(doc, /if\(done\|\|!w/);
  assert.match(doc, /s\.nonce=n;s\.textContent=w\.code/);
  assert.match(doc, /<style id="cb-theme">:root:root\{color-scheme:light;/);
  assert.equal(themeCss({ ink: "</style><script>" }, "dark").includes("<"), false);
});

// the cleaner stands in for DOMPurify (which needs a DOM): what matters here is which fields go through it
const marked = (html: string) => `CLEAN(${html})`;

test("every field ipywidgets inserts as HTML is cleaned, and nothing else", () => {
  const models = cleanModels(
    {
      h: { model_name: "HTMLModel", state: { value: "<meta>", description: "<i>d</i>", placeholder: "<p>" } },
      m: { model_name: "HTMLMathModel", state: { value: "<a href=x>y</a>" } },
      d: { model_name: "IntSliderModel", state: { description: "<b>s</b>", description_allow_html: true, value: 3 } },
      t: { model_name: "TextModel", state: { value: "<meta>" } }, // text: drawn as text; cleaned when it is copied into an HTML widget
      l: { model_name: "LabelModel", state: { value: "a < b" } }, // a Label's value is text in ipywidgets 8
      o: {
        model_name: "OutputModel",
        state: {
          outputs: [
            { output_type: "display_data", data: { "text/html": "<meta>", "image/svg+xml": ["<svg>", "</svg>"], "text/markdown": "<meta>", "text/plain": "<meta>" } },
            { output_type: "stream", name: "stdout", text: "<meta>" },
          ],
        },
      },
    },
    marked,
  ) as any;
  assert.equal(models.h.state.value, "CLEAN(<meta>)");
  assert.equal(models.h.state.description, "<i>d</i>"); // drawn as text, without description_allow_html
  assert.equal(models.h.state.placeholder, "<p>");
  assert.equal(models.m.state.value, "CLEAN(<a href=x>y</a>)");
  assert.equal(models.d.state.description, "CLEAN(<b>s</b>)");
  assert.equal(models.d.state.value, 3);
  assert.equal(models.t.state.value, "<meta>");
  assert.equal(models.l.state.value, "a < b");
  const [shown, stream] = models.o.state.outputs;
  assert.deepEqual(shown.data, { "text/html": "CLEAN(<meta>)", "image/svg+xml": "CLEAN(<svg></svg>)", "text/markdown": "CLEAN(<meta>)", "text/plain": "<meta>" });
  assert.equal(stream.text, "<meta>");
  assert.equal(cleanFields("HTMLModel", { value: 5 }, marked).value, ""); // not text: nothing
});

test("a model whose class names are not ipywidgets' kind is left out", () => {
  const models = cleanModels(
    {
      ok: { model_name: "IntSliderModel", state: { _model_name: "IntSliderModel", _view_name: "IntSliderView" } },
      link: { model_name: "LinkModel", state: { _view_name: null } },
      ctor: { model_name: "constructor", state: {} },
      proto: { model_name: "IntSliderModel", state: { _view_name: "__proto__" } },
      html: { model_name: "IntSliderModel", state: { _view_name: "<img src=x onerror=alert(1)>View" } },
    },
    marked,
  );
  assert.deepEqual(Object.keys(models), ["ok", "link"]);
});

test("the cleaner leaves nothing that could send the frame elsewhere", () => {
  for (const tag of ["a", "area", "base", "meta", "link", "form", "iframe", "frame", "object", "embed", "script", "animate", "set"])
    assert.ok(PURIFY.FORBID_TAGS.includes(tag), tag);
  for (const attr of ["href", "xlink:href", "action", "formaction", "srcdoc", "http-equiv", "target"]) assert.ok(PURIFY.FORBID_ATTR.includes(attr), attr);
  for (const field of ["value", "description", "outputs"]) assert.ok(WATCHED_FIELDS.includes(field), field);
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

test("a value is cleaned by the view that draws it, not only by its model's name", () => {
  // found by a review: a TextModel saved with _view_name "HTMLView" had its value inserted as HTML, uncleaned
  assert.equal(cleanFields("TextModel", { _view_name: "HTMLView", value: "<meta>" }, marked).value, "CLEAN(<meta>)");
  assert.equal(cleanFields("LabelModel", { _view_name: "HTMLMathView", value: "<meta>" }, marked).value, "CLEAN(<meta>)");
  assert.equal(cleanFields("TextModel", { _view_name: "TextView", value: "<meta>" }, marked).value, "<meta>");
});

test("a model saved with a view ipywidgets does not pair it with is left out", () => {
  const good: [string, string | null][] = [["IntSliderModel", "IntSliderView"], ["HTMLModel", "HTMLView"], ["SliderStyleModel", "StyleView"],
    ["BoundedIntTextModel", "IntTextView"], ["IntProgressModel", "ProgressView"], ["LinkModel", null]];
  for (const [model, view] of good) assert.ok(pairedView(model, view), `${model} ${view}`);
  const bad: [string | undefined, string][] = [["TextModel", "HTMLView"], ["LabelModel", "HTMLMathView"], ["TextareaModel", "HTMLView"],
    ["IntSliderModel", "StyleView"], ["constructor", "HTMLView"], [undefined, "HTMLView"]];
  for (const [model, view] of bad) assert.ok(!pairedView(model, view), `${model} ${view}`);
  const models = cleanModels(
    {
      text: { model_name: "TextModel", state: { _model_name: "TextModel", _view_name: "HTMLView", value: "<meta>" } },
      renamed: { model_name: "TextModel", state: { _model_name: "HTMLModel", _view_name: "HTMLView", value: "<meta>" } },
      html: { model_name: "HTMLModel", state: { _model_name: "HTMLModel", _view_name: "HTMLView", value: "<meta>" } },
    },
    marked,
  );
  assert.deepEqual(Object.keys(models), ["html"]);
});

test("the frame says it is leaving before it goes, so the page can drop it", () => {
  const doc = frame();
  const boot = doc.slice(doc.indexOf('<script nonce="abc123">'));
  assert.ok(boot.startsWith('<script nonce="abc123">(function(){var l=function(){parent.postMessage({cbFrame:"cb-frame-1",leaving:true},"*")};addEventListener("beforeunload",l);addEventListener("pagehide",l);'));
});
