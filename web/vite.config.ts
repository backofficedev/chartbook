import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { copyFileSync, mkdirSync } from "node:fs";
import { resolve } from "node:path";

/**
 * Where the shell is built: into the package, where the React writer copies it
 * from (git ignores it); or where hatch_build.py says (CB_SHELL_OUT), when a
 * wheel or an sdist is built, which carries it from there.
 */
const OUT = process.env.CB_SHELL_OUT ? resolve(process.env.CB_SHELL_OUT) : resolve(__dirname, "../src/chartbook/web");

// The shell is built once (at release time) and shipped in the wheel. The
// site opens from file:// as well as from a server, so the bundle is one
// classic script (module scripts are refused on file://), and Plotly is a
// classic script loaded when a page first draws a chart.
function classicScript(): Plugin {
  return {
    name: "chartbook-classic-script",
    apply: "build",
    transformIndexHtml(html) {
      return html
        .replace(/<script type="module" crossorigin/g, "<script defer")
        .replace(/<link rel="stylesheet" crossorigin/g, '<link rel="stylesheet"');
    },
    closeBundle() {
      mkdirSync(resolve(OUT, "vendor"), { recursive: true });
      copyFileSync(
        resolve("node_modules/plotly.js-dist-min/plotly.min.js"),
        resolve(OUT, "vendor/plotly.min.js"),
      );
    },
  };
}

export default defineConfig({
  base: "./",
  // in development, a site the React writer built stands in for what it drops beside the shell (see README)
  publicDir: process.env.CB_DATA ?? "_dev_site",
  plugins: [react(), tailwindcss(), classicScript()],
  build: {
    outDir: OUT,
    emptyOutDir: true,
    copyPublicDir: false,
    assetsInlineLimit: 0,
    rollupOptions: { output: { format: "iife", inlineDynamicImports: true } },
  },
});
