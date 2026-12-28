import { own } from "./own.ts";

/**
 * The widget modules a notebook page draws: ipywidgets 8's own, and nothing
 * else. A widget from any other package (bqplot, ipyleaflet, ...) would need its
 * code fetched from the web, from a CDN, which a page never does; ipywidgets 7's
 * controls are not carried. Such an output shows as its text. The writer applies
 * the same rule (chartbook.writers.react.drawable_widget).
 */
export const BUILTIN_MODULES: Readonly<Record<string, string>> = {
  // the module, and the major version of its models in ipywidgets 8
  "@jupyter-widgets/base": "2",
  "@jupyter-widgets/controls": "2",
  "@jupyter-widgets/output": "1",
};

export function drawable(module: unknown, version: unknown): boolean {
  if (typeof module !== "string") return false;
  const carried = own(BUILTIN_MODULES, module);
  if (carried === undefined) return false;
  const major = typeof version === "string" ? version.replace(/^[\^~=v\s]+/, "").split(".")[0] : "";
  return major === carried;
}
