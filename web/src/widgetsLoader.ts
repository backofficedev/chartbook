import { loadScript } from "./data";

/** The widget script and its styles, as text for a widget's frame (built by vite.widgets.config.ts). */
export type WidgetCode = { code: string; css: string };
declare global {
  interface Window {
    CBWidgets?: WidgetCode;
  }
}

let pending: Promise<WidgetCode> | null = null;

/**
 * vendor/widgets.js, loaded the first time a page draws a widget: a notebook
 * page without one never loads it. Loading it runs none of the widget code
 * here; it only holds it, as text, for the frames.
 */
export function loadWidgets(): Promise<WidgetCode> {
  if (window.CBWidgets) return Promise.resolve(window.CBWidgets);
  pending ??= loadScript("./vendor/widgets.js").then(() => {
    if (!window.CBWidgets) throw new Error("vendor/widgets.js holds no widgets");
    return window.CBWidgets;
  });
  pending.catch(() => (pending = null));
  return pending;
}
