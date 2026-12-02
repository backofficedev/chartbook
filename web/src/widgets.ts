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
 */
import * as base from "@jupyter-widgets/base";
import { ManagerBase } from "@jupyter-widgets/base-manager";
import * as controls from "@jupyter-widgets/controls";
import { OutputModel, OutputView } from "@jupyter-widgets/html-manager/lib/output";
import { WIDGET_MIMETYPE, WidgetRenderer } from "@jupyter-widgets/html-manager/lib/output_renderers";
import { RenderMimeRegistry, standardRendererFactories } from "@jupyterlab/rendermime";
import { Widget } from "@lumino/widgets";
import "@jupyter-widgets/controls/css/widgets.css";
import { drawable } from "./widgetModules";

const MODULES: Record<string, any> = {
  "@jupyter-widgets/base": base,
  "@jupyter-widgets/controls": controls,
  "@jupyter-widgets/output": { OutputModel, OutputView },
};

class BuiltinManager extends ManagerBase {
  /** What an Output widget's saved outputs are drawn with (OutputView reads it). */
  renderMime: RenderMimeRegistry;

  constructor() {
    super();
    this.renderMime = new RenderMimeRegistry({ initialFactories: standardRendererFactories });
    this.renderMime.addFactory({ safe: false, mimeTypes: [WIDGET_MIMETYPE], createRenderer: (options) => new WidgetRenderer(options, this as any) }, 0);
  }

  async display_view(view: Promise<base.DOMWidgetView> | base.DOMWidgetView, el: HTMLElement): Promise<void> {
    const v = await view;
    Widget.attach(v.luminoWidget, el);
  }

  protected loadClass(className: string, moduleName: string, moduleVersion: string): Promise<any> {
    const module = drawable(moduleName, moduleVersion) ? MODULES[moduleName] : undefined;
    if (module?.[className]) return Promise.resolve(module[className]);
    return Promise.reject(new Error(`${moduleName}@${moduleVersion} ${className} is not drawn here`));
  }

  protected _create_comm(): Promise<any> {
    return Promise.resolve({ on_close: () => undefined, on_msg: () => undefined, close: () => undefined });
  }

  protected _get_comm_info(): Promise<{}> {
    return Promise.resolve({});
  }
}

async function draw() {
  const holder = document.getElementById("cb-widget-state");
  if (!holder) return;
  const all = JSON.parse(holder.textContent || "{}");
  const models = Object.fromEntries(Object.entries(all).filter(([, m]: [string, any]) => drawable(m?.model_module, m?.model_module_version)));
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
      const view = await manager.create_view(await manager.get_model(id));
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
