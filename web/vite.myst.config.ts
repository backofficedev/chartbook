import { resolve } from "node:path";
import { defineConfig } from "vite";

// MyST (parser, transforms, KaTeX) as a second classic script, loaded the first
// time a page draws a write-up or a notebook: the front page and the lists do
// without its ~280 KB. It exposes window.CBMyst; see src/mystLoader.ts.
export default defineConfig({
  build: {
    outDir: resolve(process.env.CB_SHELL_OUT ? resolve(process.env.CB_SHELL_OUT) : resolve(__dirname, "../src/chartbook/web"), "vendor"),
    emptyOutDir: false,
    copyPublicDir: false,
    lib: { entry: "src/myst.ts", formats: ["iife"], name: "CBMyst", fileName: () => "myst.js" },
  },
  publicDir: false,
});
