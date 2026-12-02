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
  runs scripts (Altair, Bokeh, widgets) is drawn in a sandboxed frame (`allow-scripts`, no same origin),
  and on a site laid out from a store (`untrusted_source()`) every HTML output is.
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
when it is missing. The wheel grows by about 3.5 MB (Plotly's bundle is 4.8 MB of it, uncompressed).

## Not done yet

- **HTML per page**, for a reader without JavaScript or a search engine. A page's HTML is the shell's.
- **ipywidgets** from a notebook's saved widget state (`@jupyter-widgets/html-manager`).

## Added in 0.6.1

- **An incremental build**, the default for `chartbook catalog build` as for Sphinx, and
  `docs build --incremental`; `--watch` with both. The build keeps its tree in `_docs/` and does again
  only what changed. A snapshot's site copied into `versions/` before is left as it is while it is the
  same site led back the same way (`versions/<pipeline>/<version>/.cb-copied`). A chart, a dataframe or
  a notebook whose file has the same size and time of change is not read again: the writer keeps what it
  read in `_docs/react-memory.json`. A file the site holds already is not written again
  (`_put_text`, `_copy`). What the build no longer lays out is removed from the tree (`_sweep`: an
  asset gone, an older shell's scripts, a page Sphinx made there before), and the tree is brought to
  the output by copying what differs and removing what is gone (`_sync_site`, as Sphinx's incremental
  build does). A tree of another ChartBook, another shell or another site tool is emptied first
  (`_docs/react-build.json`); `--clean` empties it too. Measured on a catalog of 7 pipelines and 5,667
  files (575 MB, most of it snapshots' sites) in Google Drive stores: a build with nothing changed
  writes 1 file and takes 11 s, which is mostly reading the stores, against 16 s for a whole build.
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
- **Theming from the manifest.** `[project] logo` and `favicon`, the fields the Sphinx site uses, are
  copied to `_static/brand/logo.<ending>` and `favicon.<ending>` and named in `site.js` (`brand`). The
  sidebar shows the logo with `<img>`, so an SVG runs no script; the shell adds the favicon as
  `<link rel="icon">` when it starts. A new field, `[project] accent_color`, is a CSS hex colour (`#rgb`
  or `#rrggbb`); any other value stops the manifest loading. The shell sets it as `--brand` and mixes
  `--accent`, `--accent-ink` and `--accent-soft` from it (`color-mix`), darker for text in light mode
  and lighter in dark mode. Only the manifest the site is built from sets these (`ReactWriter.manifest`):
  a pipeline's own, or a catalog's own, never a pipeline's inside a catalog and never a record from a
  store. Only pictures (png, jpg, jpeg, gif, svg, webp, ico) are copied. A logo that is not set, or is
  ChartBook's own, leaves the drawn icon. In a site laid out from a store (`untrusted_source()`), no
  file outside the project's folder is read, and no SVG.
