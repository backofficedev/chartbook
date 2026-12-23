# The React shell

The site a pipeline or catalog gets with `[site] writer = "react"` in the settings: a React app, compiled here once and
shipped in the wheel as `chartbook/web/`. The Python writer (`src/chartbook/writers/react.py`) copies it
and writes the data its pages read. Why it is built this way, and what it does not do yet:
`docs_src/design/react-writer.md`.

Nobody who installs ChartBook needs anything here. You need Node 24 or later (npm 11, which wrote package-lock.json) to change the shell, and
the release needs it to build ChartBook (`hatch_build.py` runs `npm ci` and `npm run build`).

## Build it

```sh
cd web
npm ci
npm run build      # a type check, then the app and the MyST script, into ../src/chartbook/web (git ignores it)
npm test           # test/*.test.ts, with Node's own runner
```

A development checkout needs this once before `chartbook docs build` can lay out a React site; the build
says so when the shell is missing.

## Work on it

Lay out a site with the writer, then serve the shell over that site's data with live reloading:

```sh
cd examples/yield_curve                       # any pipeline or catalog; with CHARTBOOK_SITE_WRITER=react
chartbook docs build -f
cd ../../web
CB_DATA=../examples/yield_curve/docs npm run dev
```

`fixtures/kitchen_sink.ipynb` uses every feature a notebook page must show (math, MyST directives, cell
tags, each kind of output). `python fixtures/make_kitchen_sink.py` writes and executes it again. Put it in
a pipeline's `[notebooks]` to compare its page with the Sphinx one. `fixtures/widgets.ipynb` holds saved
ipywidgets state, written by hand by `python fixtures/make_widgets.py` (no kernel needed): linked sliders,
HTML that tries to run a script, a widget of another package, and one whose state was not saved.

## Layout

| | |
|---|---|
| `src/main.tsx` | The routes (TanStack Router, hash history: a site opens from `file://`) |
| `src/data.ts` | `site.js`'s records, the link scheme, the files loaded when a page opens |
| `src/myst.ts` | MyST: parsed and transformed in the browser with mystmd's packages; built as `vendor/myst.js` |
| `src/components/Myst.tsx` | The MyST tree, drawn |
| `src/components/Plot.tsx` | A pipeline's Plotly figure in the site's type and hues |
| `src/safe.ts` | What raw HTML and links may be (DOMPurify) |
| `src/widgets.ts`, `src/widgetFrame.ts`, `src/widgetSanitize.ts` | ipywidgets from a notebook's saved state, built as `vendor/widgets.js`, run only in a widget output's sandboxed frame, its HTML cleaned of anything that navigates |
| `src/pages/` | One file per kind of page |
| `vite.config.ts`, `vite.myst.config.ts`, `vite.widgets.config.ts` | Three classic scripts, not modules: a browser refuses a module from `file://` |
