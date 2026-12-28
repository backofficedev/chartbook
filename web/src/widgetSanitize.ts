/**
 * What a widget's frame may hold of the HTML in a notebook's saved widget
 * state. ipywidgets inserts that HTML as it is: an HTML or HTMLMath widget's
 * value, a description where `description_allow_html` is set, and an Output
 * widget's saved HTML, SVG and Markdown outputs. A frame's own policy stops
 * scripts and fetches, but not where the frame goes: a `<meta http-equiv=
 * "refresh">` or a link could send it to any page. So the HTML is cleaned
 * (DOMPurify, with PURIFY) before ipywidgets sees it: no element that navigates
 * or loads a document (meta, base, link, form, frames, objects), no link (an
 * `<a>` becomes its text), and no attribute that names a place to go.
 *
 * Pure: the sanitizer is passed in, so that this file is tested without a DOM
 * (test/widgets.test.ts); src/widgets.ts passes DOMPurify.
 */
import { own } from "./own.ts";

export const PURIFY = {
  USE_PROFILES: { html: true, svg: true, mathMl: true },
  FORBID_TAGS: [
    "a", "area", "base", "meta", "link", "form", "iframe", "frame", "frameset", "object", "embed", "portal",
    "script", "noscript", "use", "animate", "animateMotion", "animateTransform", "set",
  ],
  FORBID_ATTR: ["href", "xlink:href", "action", "formaction", "ping", "target", "srcdoc", "http-equiv"],
};

/** The elements and attributes the frame takes out of anything put in it later, whatever put it there. */
export const NAVIGATING_ELEMENTS = "a[href],area[href],base,meta,link,form,iframe,frame,object,embed,portal";
export const NAVIGATING_ATTRIBUTES = ["href", "xlink:href", "action", "formaction", "srcdoc"];

/**
 * The models, and the views, that insert `value` as HTML. (A Label's value is text in ipywidgets 8.)
 * The view is what draws: a TextModel saved with `_view_name: "HTMLView"` is drawn as HTML too.
 * Such a pairing is refused (`pairedView`), and the value is cleaned anyway.
 */
export const HTML_VALUE_MODELS: readonly string[] = ["HTMLModel", "HTMLMathModel"];
export const HTML_VALUE_VIEWS: readonly string[] = ["HTMLView", "HTMLMathView"];

/** The views ipywidgets 8 pairs with a model whose view is not its own name with "View" for "Model". */
export const OTHER_VIEWS: Readonly<Record<string, string>> = {
  BoundedFloatTextModel: "FloatTextView",
  BoundedIntTextModel: "IntTextView",
  FloatProgressModel: "ProgressView",
  IntProgressModel: "ProgressView",
  NaiveDatetimeModel: "DatetimeView",
};

/**
 * Whether a model is saved with the view ipywidgets pairs it with: its own name
 * (IntSliderModel, IntSliderView), StyleView for a style, the few in
 * OTHER_VIEWS, or none (a jslink has no view). The writer holds the same rule
 * (chartbook.writers.react.paired_view).
 */
export function pairedView(modelName: unknown, viewName: unknown): boolean {
  if (viewName === undefined || viewName === null || viewName === "") return true;
  if (typeof modelName !== "string" || typeof viewName !== "string" || !modelName.endsWith("Model")) return false;
  if (viewName === `${modelName.slice(0, -5)}View`) return true;
  if (modelName.endsWith("StyleModel") && viewName === "StyleView") return true;
  return own(OTHER_VIEWS, modelName) === viewName;
}
/** The outputs an Output widget draws as HTML (Markdown too: without a parser it is put in a <pre> as it is). */
export const HTML_OUTPUT_MIMES: readonly string[] = ["text/html", "image/svg+xml", "text/markdown"];
/** A model's or view's class name, as ipywidgets names them (ipywidgets also writes them into an error's HTML). */
const MODEL_NAME = /^[A-Za-z][A-Za-z0-9_]*Model$/;
const VIEW_NAME = /^[A-Za-z][A-Za-z0-9_]*View$/;
const named = (name: unknown, pattern: RegExp) => name === undefined || name === null || name === "" || (typeof name === "string" && pattern.test(name));

type Clean = (html: string) => string;
type Model = { model_name?: unknown; state?: Record<string, unknown> };

const text = (v: unknown) => (Array.isArray(v) ? v.join("") : v);

/** An Output widget's saved outputs, with what is drawn as HTML cleaned. */
export function cleanOutputs(outputs: unknown, clean: Clean): unknown {
  if (!Array.isArray(outputs)) return outputs;
  return outputs.map((o) => {
    if (!o || typeof o !== "object" || !(o as any).data || typeof (o as any).data !== "object") return o;
    const data = { ...(o as any).data };
    for (const mime of HTML_OUTPUT_MIMES) {
      const v = text(data[mime]);
      if (mime in data) data[mime] = typeof v === "string" ? clean(v) : "";
    }
    return { ...(o as any), data };
  });
}

/**
 * The fields of one model's state that ipywidgets inserts as HTML, cleaned: by
 * its model's name and by the view the state names (`_view_name`), whichever
 * says HTML.
 */
export function cleanFields(modelName: unknown, state: Record<string, unknown>, clean: Clean): Record<string, unknown> {
  const out = { ...state };
  const html = HTML_VALUE_MODELS.includes(String(modelName)) || HTML_VALUE_VIEWS.includes(String(out._view_name));
  if (html && "value" in out) out.value = typeof out.value === "string" ? clean(out.value) : "";
  if (out.description_allow_html && "description" in out) out.description = typeof out.description === "string" ? clean(out.description) : "";
  if ("outputs" in out) out.outputs = cleanOutputs(out.outputs, clean);
  return out;
}

/** A saved state as a frame may draw it: every HTML field cleaned, and a model whose class names are not ipywidgets' kind left out. */
export function cleanModels(models: Record<string, unknown>, clean: Clean): Record<string, unknown> {
  const out: [string, unknown][] = [];
  for (const [id, m] of Object.entries(models ?? {})) {
    if (!m || typeof m !== "object") continue;
    const model = m as Model;
    const state = model.state && typeof model.state === "object" ? model.state : {};
    if (!named(model.model_name, MODEL_NAME) || !named(state._model_name, MODEL_NAME) || !named(state._view_name, VIEW_NAME)) continue;
    const modelName = state._model_name || model.model_name;
    if (!(model.model_name === undefined || model.model_name === null || model.model_name === "" || model.model_name === modelName)) continue;
    if (!pairedView(modelName, state._view_name)) continue;
    out.push([id, { ...model, state: cleanFields(model.model_name, state, clean) }]);
  }
  return Object.fromEntries(out);
}

/** The fields a model's later change must be cleaned in (a jslink can copy a Text widget's value into an HTML widget). */
export const WATCHED_FIELDS = ["value", "description", "description_allow_html", "outputs", "_view_name"];
