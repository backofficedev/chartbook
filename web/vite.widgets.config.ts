import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig, type Plugin } from "vite";

const OUT = resolve(process.env.CB_SHELL_OUT ? resolve(process.env.CB_SHELL_OUT) : resolve(import.meta.dirname, "../src/chartbook/web"), "vendor");

/**
 * ipywidgets (@jupyter-widgets/html-manager with ipywidgets' own controls) are
 * drawn only inside a widget output's sandboxed frame, never in the site's page
 * (see src/widgetFrame.ts). A sandboxed frame has no origin, and a frame with
 * no origin may not load a file from disk: a site opened from file:// could not
 * give it the script by its address. So the script and its styles are written
 * as two strings, `window.CBWidgets = {code, css}`, in vendor/widgets.js. The
 * page loads that file (which runs nothing of the widgets) on a notebook page
 * that has a widget, and hands the strings to each widget's frame.
 */
function asStrings(): Plugin {
  return {
    name: "chartbook-widgets-as-strings",
    apply: "build",
    closeBundle() {
      const code = readFileSync(resolve(OUT, "widgets.js"), "utf-8");
      const css = readFileSync(resolve(OUT, "widgets.css"), "utf-8");
      writeFileSync(resolve(OUT, "widgets.js"), `window.CBWidgets=${JSON.stringify({ code, css })};\n`, "utf-8");
      rmSync(resolve(OUT, "widgets.css"));
    },
  };
}

export default defineConfig({
  plugins: [asStrings()],
  build: {
    outDir: OUT,
    emptyOutDir: false,
    copyPublicDir: false,
    lib: { entry: "src/widgets.ts", formats: ["iife"], name: "CBWidgetsCode", fileName: () => "widgets.js", cssFileName: "widgets" },
  },
  publicDir: false,
});
