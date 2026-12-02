/**
 * ipywidgets, drawn from a notebook's saved widget state: the code a widget
 * output's sandboxed frame runs (vendor/widgets.js, as text the page hands the
 * frame; see widgetFrame.ts). It never runs in the site's own page.
 *
 * The manager is @jupyter-widgets/html-manager's HTMLManager, cut down: it knows
 * ipywidgets 8's own modules and nothing else. HTMLManager also carries
 * ipywidgets 7's controls (with their own styles, which clash with 8's) and can
 * be given a loader that fetches any other module from a CDN; this one has
 * neither. A model of any other module, or of ipywidgets 7, is refused, and the
 * output keeps its text.
 *
 * The HTML in the state is cleaned before ipywidgets inserts it, and again on
 * every later change (widgetSanitize.ts); and the frame takes out anything that
 * could still send it elsewhere, and stops every click on a link.
 */
import * as base from "@jupyter-widgets/base";
import { ManagerBase } from "@jupyter-widgets/base-manager";
import * as controls from "@jupyter-widgets/controls";
import { OutputModel, OutputView } from "@jupyter-widgets/html-manager/lib/output";
import { WIDGET_MIMETYPE, WidgetRenderer } from "@jupyter-widgets/html-manager/lib/output_renderers";
import { RenderMimeRegistry, standardRendererFactories } from "@jupyterlab/rendermime";
import { Widget } from "@lumino/widgets";
import DOMPurify from "dompurify";
import "@jupyter-widgets/controls/css/widgets.css";
import { drawable } from "./widgetModules";
import { cleanFields, cleanModels, NAVIGATING_ATTRIBUTES, NAVIGATING_ELEMENTS, PURIFY, WATCHED_FIELDS } from "./widgetSanitize";

const clean = (html: string): string => DOMPurify.sanitize(html, PURIFY) as unknown as string;

const MODULES: Record<string, any> = {
  "@jupyter-widgets/base": base,
  "@jupyter-widgets/controls": controls,
  "@jupyter-widgets/output": { OutputModel, OutputView },
};

/** What a widget that cannot be drawn says: nothing from the state, which ipywidgets would write as HTML. */
const NOT_DRAWN = "This widget is not drawn here.";

class BuiltinManager extends ManagerBase {
  /** What an Output widget's saved outputs are drawn with (OutputView reads it). */
  renderMime: RenderMimeRegistry;

  constructor() {
    super();
    this.renderMime = new RenderMimeRegistry({ initialFactories: standardRendererFactories, sanitizer: { sanitize: clean } as any });
    this.renderMime.addFactory({ safe: false, mimeTypes: [WIDGET_MIMETYPE], createRenderer: (options) => new WidgetRenderer(options, this as any) }, 0);
  }

  async display_view(view: Promise<base.DOMWidgetView> | base.DOMWidgetView, el: HTMLElement): Promise<void> {
    const v = await view;
    Widget.attach(v.luminoWidget, el);
  }

  /** A description with `description_allow_html`, as ipywidgets inserts it. */
  inline_sanitize(source: string): string {
    return clean(source);
  }

  protected loadClass(className: string, moduleName: string, moduleVersion: string): Promise<any> {
    const module = drawable(moduleName, moduleVersion) ? MODULES[moduleName] : undefined;
    // own properties only: a class named "constructor" is not Object
    if (module && Object.hasOwn(module, className)) return Promise.resolve(module[className]);
    return Promise.reject(new Error(NOT_DRAWN));
  }

  async loadModelClass(className: string, moduleName: string, moduleVersion: string): Promise<any> {
    try {
      return await this.loadClass(className, moduleName, moduleVersion);
    } catch {
      return base.createErrorWidgetModel(new Error(NOT_DRAWN), NOT_DRAWN);
    }
  }

  async loadViewClass(className: string, moduleName: string, moduleVersion: string): Promise<any> {
    try {
      return await this.loadClass(className, moduleName, moduleVersion);
    } catch {
      return base.createErrorWidgetView(new Error(NOT_DRAWN), NOT_DRAWN);
    }
  }

  protected _create_comm(): Promise<any> {
    return Promise.resolve({ on_close: () => undefined, on_msg: () => undefined, close: () => undefined });
  }

  protected _get_comm_info(): Promise<{}> {
    return Promise.resolve({});
  }
}

/**
 * Every value a model takes is cleaned on its way in, before any view sees it:
 * the saved state, and every later change (a jslink can copy a Text widget's
 * value into an HTML widget's).
 */
function cleanEverySet() {
  const proto = base.WidgetModel.prototype as any;
  const set = proto.set;
  proto.set = function (key: any, val?: any, options?: any) {
    const many = key !== null && typeof key === "object";
    const attrs: Record<string, unknown> = many ? { ...key } : { [key]: val };
    if (WATCHED_FIELDS.some((f) => f in attrs)) {
      const name = attrs._model_name ?? this.get?.("_model_name");
      const allow = attrs.description_allow_html ?? this.get?.("description_allow_html");
      const view = attrs._view_name ?? this.get?.("_view_name");
      const cleaned = cleanFields(name, { ...attrs, description_allow_html: allow, _view_name: view }, clean);
      // (a description is drawn as HTML through inline_sanitize, which cleans it too)
      for (const f of WATCHED_FIELDS) if (f in attrs && f !== "description_allow_html" && f !== "_view_name") attrs[f] = cleaned[f];
    }
    return many ? set.call(this, attrs, val) : set.call(this, attrs, options);
  };
}

/**
 * The two views that insert a model's value as HTML clean it where they insert
 * it, whatever model they draw and however the value got there.
 */
function cleanHtmlViews() {
  for (const View of [controls.HTMLView, controls.HTMLMathView] as any[]) {
    const parent = Object.getPrototypeOf(View.prototype);
    const math = View === controls.HTMLMathView;
    View.prototype.update = function (...args: unknown[]) {
      const value = this.model.get("value");
      this.content.innerHTML = clean(typeof value === "string" ? value : "");
      if (math) this.typeset(this.content);
      return parent.update.apply(this, args);
    };
  }
}

/** Last guard: whatever is put in the frame, nothing in it can send the frame elsewhere. */
function guardFrame() {
  const strip = (root: ParentNode) => {
    root.querySelectorAll(NAVIGATING_ELEMENTS).forEach((el) => (el.matches("a,area") ? NAVIGATING_ATTRIBUTES.forEach((a) => el.removeAttribute(a)) : el.remove()));
    root.querySelectorAll("[href],[action],[formaction],[srcdoc]").forEach((el) => NAVIGATING_ATTRIBUTES.forEach((a) => el.removeAttribute(a)));
  };
  new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === "attributes" && r.target instanceof Element && NAVIGATING_ATTRIBUTES.includes(r.attributeName!)) r.target.removeAttribute(r.attributeName!);
      r.addedNodes.forEach((n) => {
        if (!(n instanceof Element)) return;
        if (n.matches(NAVIGATING_ELEMENTS) && !n.matches("a,area")) n.remove();
        else strip(n);
        NAVIGATING_ATTRIBUTES.forEach((a) => n.removeAttribute(a));
      });
    }
  }).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: NAVIGATING_ATTRIBUTES });
  const stop = (e: Event) => {
    if ((e.target as Element | null)?.closest?.("a,area,form")) e.preventDefault();
  };
  document.addEventListener("click", stop, true);
  document.addEventListener("auxclick", stop, true);
  document.addEventListener("submit", (e) => e.preventDefault(), true);
}

async function draw() {
  guardFrame();
  cleanEverySet();
  cleanHtmlViews();
  const holder = document.getElementById("cb-widget-state");
  if (!holder) return;
  const all = JSON.parse(holder.textContent || "{}");
  const usable = Object.fromEntries(Object.entries(all).filter(([, m]: [string, any]) => drawable(m?.model_module, m?.model_module_version)));
  const models = cleanModels(usable, clean);
  const manager = new BuiltinManager();
  try {
    await manager.set_state({ version_major: 2, version_minor: 0, state: models } as any);
  } catch (e) {
    console.warn("ChartBook: the saved widget state could not be read", e);
    return;
  }
  for (const el of Array.from(document.querySelectorAll<HTMLElement>("[data-cb-view]"))) {
    const id = el.dataset.cbView!;
    if (!manager.has_model(id)) continue; // its text stays
    try {
      const model = await manager.get_model(id);
      if (model.get("_view_name") === "ErrorWidgetView") continue; // a model not drawn here: its text stays
      const view = await manager.create_view(model);
      if (view instanceof base.ErrorWidgetView) continue;
      const into = document.createElement("div");
      into.className = "cb-widget";
      el.replaceChildren(into);
      await manager.display_view(view as base.DOMWidgetView, into);
    } catch (e) {
      console.warn("ChartBook: a widget could not be drawn", e);
    }
  }
}

draw();
