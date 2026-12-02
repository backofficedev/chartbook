# Design: a third writer, the React shell

```{note}
Written 2026-11-29, at the maintainer's request to explore a renderer other than Sphinx: pages that
look clean and modern, still entirely static, with room to grow into a served (dynamic) site later.
Status: **built, behind `[project] writer = "react"`; Sphinx stays the default.** What is not done yet
is listed at the end.
```

## What it is

A **writer** turns the index into a site ({design}`writer`). The Sphinx and MkDocs writers write
Markdown pages and run a site tool over them. The React writer runs no site tool. Its pages are drawn
in the reader's browser by a **shell**: a React app, compiled once when ChartBook is released, that
ships in the wheel as plain files (`chartbook/web/`: `index.html`, a script that also puts in the styles, fonts). The
writer copies the shell and writes, beside it, the **data** its pages read:

```
docs/
  index.html  assets/  vendor/      the shell, as the wheel has it
  site.js                           window.__CHARTBOOK__ = {...}: every record the pages show
  data/charts/<key>.js              one chart's Plotly figure, loaded when its page opens
  data/notebooks/<key>.js           one notebook's cells, loaded when its page opens
  _static/<pipeline>/<chart>.html   each chart as made (a download, and what a catalog reads)
  index.json  llms.txt              as every writer writes them
```

**Nothing on the user's machine needs Node.** `pip install chartbook` brings the shell; `chartbook
docs build` runs Python only. Node is needed where the shell is built: by the release, and by a
developer who changes it (`web/`, `npm run build`).

## Why a prebuilt shell

Three ways to make the pages with a JavaScript framework were weighed:

1. **Generate HTML per page at build time** (Next.js export, Astro, TanStack Start's prerender). Every
   `chartbook docs build` would run Node: everyone who builds a site needs Node and the
   framework's packages. That breaks `pip install chartbook` as the only install.
2. **Ship a server** (Next.js, TanStack Start). Static sites are a requirement.
3. **Ship a compiled app, and write data for it.** The same files for every site; the site differs only
   in its data. This is how JupyterLab, Plotly and the PyData Sphinx theme ship their JavaScript in a
   wheel.

(3) is taken. The routes are TanStack Router's, in code (`web/src/main.tsx`), with hash history so that a
site opens from `file://` like a Sphinx site: a browser loads a script beside a page from `file://`, but
not a JSON file, which is why every data file is a script. A served version later (a team's catalog,
live) is TanStack Start over the same routes and components, with the records read from an API in
place of `site.js`; nothing in this design blocks it.

## What the writer reads

The input rule is the other writers' ({design}`writer`): the index and the files it names, read at the
paths the index gives. `ReactWriter` is a `SphinxWriter`, for the records as shown (a store's pipeline
records made plain by `_from_the_store`) and the assistant file, whose links become the shell's routes
(`index.html#/p/<pipeline>/<kind>/<name>`, the pipeline's ID with `/` as `--`).

| Page shows | Read from |
|---|---|
| Write-ups, a README, the pipeline's own site pages | the files the records name (`docs.path`, `site_pages`) |
| A dataframe's newest rows, where each column has values, a trend per column | its parquet file, under `size_threshold` |
| A chart | its file as made, in a sandboxed frame, on its page and shrunk on its card; the figure in its Plotly HTML (`Plotly.newPlot`) is read only for a chart whose file is missing |
| A notebook | its `.ipynb`: MyST in markdown cells, every output by its best representation, myst-nb's cell tags |
| A catalog's record from the store | its `stored` record and `write_up`; a chart from its version's site under `versions/`, which the build copies in first |

## Markdown: MyST, in the browser

Write-ups and notebook cells are MyST, as on the Sphinx sites, parsed and transformed in the browser with
mystmd's own packages (`myst-parser`, `myst-transforms`, the packages Jupyter Book 2 is built from) and
drawn by the shell's own components. Math is KaTeX; equations are numbered across a notebook's cells and
`{eq}` references resolve; admonitions, definition lists, task lists, footnotes and tables are drawn.
The MyST script (about 1 MB) is loaded the first time a page needs it.

Measured on a test notebook that uses each feature (`web/fixtures/kitchen_sink.ipynb`), against myst-nb
under Sphinx with ChartBook's own MyST settings, the React page also shows four things the Sphinx page
loses: a Plotly figure in a notebook's output (myst-nb skips its MIME type; found here, the Sphinx and
MkDocs builds now give such an output an HTML form, `sitefiles.draw_plotly_outputs`), a picture pasted into a markdown cell, the
LaTeX of an IPython `Latex` output, and math in a `Markdown` output.

## Someone else's text

A catalog shows what anyone who can write to a store wrote. The rules the Sphinx writer keeps hold here:

- A write-up from the store passes through `stored.inert_markdown`, so it shows as text and is never read
  as a directive.
- A link is kept only when it is a plain web link (`identity.web_link`).
- In the browser, raw HTML in MyST and a notebook's HTML output pass through DOMPurify; an output that
  runs scripts (Altair, Bokeh) is drawn in a sandboxed frame (`allow-scripts`, no same origin),
  and on a site laid out from a store (`untrusted_source()`) every HTML output is. An ipywidget is
  always drawn in a sandboxed frame of its own, which fetches nothing (see "ipywidgets" below).
- A chart's page shows the chart's own file, as the pipeline made it, in a sandboxed frame
  (`allow-scripts`, no same origin), as the Sphinx catalog shows it; a chart from the store is never
  opened as a page of the site. A chart's card shows the same file, shrunk, in the same frame (loaded
  as it nears the screen). Its figure's data, read by this site's Plotly, draws only a chart whose
  file is missing.
- Every field of a record is held to the type its page reads (`_typed`): a number where a page reads
  text, or a map where it reads a list, is left out rather than stopping the page or the site's search.
- A chart or a notebook that cannot be read is shown without its figure or cells; it never stops the build.

## Packaging

`hatch_build.py` builds the shell from `web/` (`npm ci`, then `npm run build`: a type check, then Vite)
into a temporary folder for every wheel or sdist built from a checkout, never from what is in the tree,
and force-includes it: at `chartbook/web` in a wheel, at `shell/` in an sdist (beside the package, so the
package's own files never hold a second copy). A wheel built from the sdist takes the sdist's shell and
needs no Node. Where npm is not installed (`pip install git+https://…` on a machine without Node),
the package is built without the shell, with a warning: ChartBook works, and a site with
`writer = "react"` says the shell is missing; a step of npm that fails stops the build. An editable install skips the hook, as it skips the template: a development checkout
builds the shell once with `cd web && npm ci && npm run build`, and `chartbook docs build` says so
when it is missing. The wheel grows by about 3.6 MB (Plotly's bundle is 4.8 MB of it, uncompressed;
the widget code, `vendor/widgets.js`, 1.2 MB uncompressed and 0.33 MB in the wheel).

## Not done yet

- **An incremental build**, and `catalog build --watch`: refused, as for MkDocs; a site is built whole.
  It is fast (under a second for the example pipeline).
- **HTML per page**, for a reader without JavaScript or a search engine. A page's HTML is the shell's.
- **Theming**: the logo, favicon and an accent colour from the manifest.
- **Widgets of other packages** (bqplot, ipyleaflet) and of ipywidgets 7: shown as their text (see
  "ipywidgets" below for why).

## Added in 0.6.1

- **Search of the text.** The search (`web/src/search.ts`) reads, after names, tags, descriptions and
  IDs, the words of every write-up and README, of a pipeline's own site pages, and of a notebook's
  markdown cells (the writer's `search_text`, its first 20,000 characters, without pasted pictures). A
  result found in the text only shows the words around the match.
- **Downloads** of a dataframe's file, where the pipeline sets `enable_data_download = true`, as the Sphinx
  site offers them: a dataframe that is one built file is copied to
  `_static/<pipeline>/data/<name>.<ending>` and its page has a download button. A table, a query, a
  folder of parts or a glob has no one file to offer.
- **The diagnostics page** of a catalog (`#/diagnostics`): the Sphinx catalog's rows
  (`SphinxWriter._diagnostics`), each with the fields the catalog's policy requires that the pipeline
  or asset does not declare, and the policy itself.
- **A write-up's relative links and pictures.** The writer reads the links a write-up, a README or a
  site page names (`![](figures/a.png)`, `[guide](site/method.md)`, `<img src="...">`, a MyST
  `{figure}` or `{image}`) and copies each file it finds inside the pipeline's folder to
  `_files/<pipeline>/<its path in the folder>`; the shell draws the link to the copy (`docs_links`,
  `page_links`). A link to one of the pipeline's site pages opens that page's tab
  (`#/p/<pipeline>?tab=page:<path>`). Never copied, and left as written: a file outside the pipeline's
  folder, a hidden one (`.env`), a Markdown file that is no site page, one over `size_threshold`, and,
  in a site laid out from a store or from a pipeline not trusted, anything but a picture. A link to an
  anchor on the page (`#method`) is scrolled to.
- **ipywidgets**, from a notebook's saved widget state, as nbconvert's HTML export and Jupyter Book draw
  them. See the next section.

## ipywidgets

A notebook saved with its widget state ("Save Widget State" in Jupyter writes it into the notebook's
metadata, under `widgets` / `application/vnd.jupyter.widget-state+json`) shows its widgets. No kernel
runs, so a widget does what the browser alone can do: a slider moves, a `jslink` moves the widget it
links, a dropdown opens, an Output widget shows the outputs it saved. A plot drawn by a Python
callback (`interact`, an `observe` handler) does not change when a slider moves.

**What the writer passes on** (`notebook_cells`). An output whose data holds a widget view
(`application/vnd.jupyter.widget-view+json`) becomes `{"t": "widget", "id", "state", "v"}`: the
model it shows, the saved state of its *group*, and its `text/plain`. A group is the models linked to
it either way (`widget_groups`): its layout and style, the children of a box, a `jslink` that names
it and the widget at the link's other end, the widgets an Output widget's saved outputs show. Models
the output has no link to are left out. The output keeps its text, as before, when its model was not
saved, or when a model of its group is not of a module the page draws (below), or names a model
that was not saved.

**What the page draws.** ipywidgets 8's own modules: `@jupyter-widgets/base` and `controls` (models of
version 2) and `output` (version 1), with `@jupyter-widgets/base-manager` and the Output widget of
`@jupyter-widgets/html-manager` (`web/src/widgets.ts`). Not `HTMLManager` itself: it carries
ipywidgets 7's controls too, whose styles clash with 8's, and it can be given a loader that fetches
any other module from a CDN (unpkg, jsdelivr). The page's manager has no loader at all. It refuses a
model of any other module, and the writer, the shell (`web/src/widgetModules.ts`) and a test hold the
same list. So a widget of another package (bqplot, ipyleaflet) or from ipywidgets 7 shows as its text.

**Where it is drawn: always in a sandboxed frame, one per widget output.** A widget's state is the
notebook author's, and in a catalog the notebook is someone else's. It can hold HTML (an `HTML`,
`HTMLMath` or `Label` widget, an Output widget's saved HTML), and ipywidgets inserts that HTML as it
is, without DOMPurify. The other choices were to draw widgets in the site's page when the site is
trusted, as `site.untrusted` decides for HTML outputs, or to sanitize every HTML value first. The
first would put the widget code (1.2 MB, written by others) and the author's HTML in the site's page
on most sites; the second means reaching into each widget's rendering. A frame is simpler, the same
on every site, and the rule this page already keeps: an output that runs scripts is drawn in a
sandboxed frame. The frame (`web/src/widgetFrame.ts`):

- is sandboxed with `allow-scripts` (and `allow-popups`, as for HTML outputs), without
  `allow-same-origin`: its code cannot reach the site's page, its data or the viewer's storage;
- has a content security policy of its own: `default-src 'none'`, scripts only with the frame's nonce
  (a new random one per frame), styles inline, pictures and fonts only as `data:`. Nothing is fetched
  from the web or from disk, and a `<script>` or an `onerror=` in a widget's HTML does not run (seen in
  Chrome: the policy blocks both);
- holds the group's state as a JSON data block whose `<` are escaped, and the output's text, which it
  shows until the widget is drawn, or when it cannot be.

A frame without an origin may not load a script from disk (`file://`, where a site opens), so the
widget code cannot be named by its address. `vendor/widgets.js` holds the code and its styles as two
strings (`window.CBWidgets = {code, css}`, written by `vite.widgets.config.ts`). The page loads it the
first time it draws a widget, so a page without one never loads it; loading it runs none of the
widget code in the page. When a frame has loaded, the page posts it the two strings, and the frame
runs the code once, only if it came from its parent, as a script with its nonce.

What this costs: each widget output is its own frame with its own copy of the manager, so a `jslink`
between widgets shown by two different outputs does not carry across them (within one output, as in
`widgets.VBox([a, b])`, it does). The frame takes the site's colours and light or dark scheme when it is
drawn. The test notebook is `web/fixtures/widgets.ipynb` (written by `make_widgets.py`, no kernel
needed).
