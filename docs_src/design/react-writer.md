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
  stamp.js                          when the site was made: an open page reads it to see a new build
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
  and on a site laid out from a store (`untrusted_source()`) every HTML output is, and so is a
  glued block of HTML; HTML such a site inserts in a write-up (raw HTML, a glued value in a line) keeps
  no `style`, `class` or `id`, so it cannot be placed over the page. An ipywidget is
  always drawn in a sandboxed frame of its own, which fetches nothing, holds HTML cleaned of anything
  that could send it elsewhere, and is removed if it loads a second document (see "ipywidgets" below).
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

- **HTML per page**, for a reader without JavaScript or a search engine. A page's HTML is the shell's.
- **Widgets of other packages** (bqplot, ipyleaflet) and of ipywidgets 7: shown as their text (see
  "ipywidgets" below for why).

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
- **A pipeline's own pages, as Sphinx lists them** (`chartbook.writers.react_nav`). `index_toc.md`, at
  the root of the site folder, is read as the Sphinx site reads it: its toctrees decide which pages are
  in the pipeline's page list, in the author's order, each under its `:caption:`, and anything else in
  it is text on the pipeline's front page (the Overview tab). A listed page's own toctrees nest their
  pages under it. A page it does not list is still built and opens from a link, but is not in the list.
  Without `index_toc.md`, every page is listed, the site folder's own first, then each folder's (its
  `index.md` first), but another record's write-up (a `site_dir` of `docs_src` holds them), which shows
  on its record's page. The list is in the sidebar, under the site's own links, and on the pipeline's
  Pages tab; a page shows where it is in the list and the pages before and after it. The writer gives
  it as `nav` (groups of `{caption, items}`, each item a `page` with its `children`), `toc_children`
  (the pages each page's toctrees name) and `front_text` in `site.js`. A `{toctree}` inside a page is
  drawn as a list of links to the pages it names, its entries read as Sphinx reads a document's name
  (relative to the page, or to the site folder with a leading `/`, with or without `.md`; `:glob:`,
  `:caption:`, `:hidden:`, and `:maxdepth: 1` to leave out the second level).
- **What the shell draws of Sphinx's MyST.** Besides the toctree: a bare `@word`, which the parser
  takes for a citation, and a `{cite}` role (no bibliography) are drawn as written; a `{ref}` to a
  label the page does not have shows the label, and a `{doc}` link with no text the page's title; a
  notebook's `{glue:text}`, `{glue}`, `{glue:md}` and the glue directives are filled from the values
  its cells glued (myst-nb's `application/papermill.record/*` outputs, the writer's `glue`); the
  writer formats each value by each spec the notebook's markdown gives, such as ``{glue:text}`name:.1%` ``,
  in Python as myst-nb does (`glue_plain_text`), so a number reads exactly as on the Sphinx site, and a name the notebook glued nothing for shows the
  name, muted; an `align` whose rows carry `\tag` keeps its environment (KaTeX allows one `\tag` in an
  `aligned`) and takes no page number. What it still does not draw (`eval-rst`, `include`, `raw`,
  sphinx-design's `grid`, `card` and `tab-set`, `{cite}` with a bibliography, glue on a site page, a
  role it does not know) is said by the build, once per page, with each line:
  `Warning: docs_src/site/notes/a.md uses Sphinx syntax the React site does not draw: the {eval-rst} directive (not drawn) on line 3.`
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
- **ipywidgets**, from a notebook's saved widget state, as nbconvert's HTML export and Jupyter Book draw
  them. See the next section.

## ipywidgets

A notebook saved with its widget state ("Save Widget State" in Jupyter writes it into the notebook's
metadata, under `widgets` / `application/vnd.jupyter.widget-state+json`) shows its widgets. No kernel
runs, so a widget does what the browser alone can do: a slider moves, a `jslink` moves the widget it
links, a dropdown opens, an Output widget shows the outputs it saved. A plot drawn by a Python
callback (`interact`, an `observe` handler) does not change when a slider moves.

**What the writer passes on** (`notebook_page`). A notebook's data is `{"cells", "widgets"}`. An
output whose data holds a widget view (`application/vnd.jupyter.widget-view+json`) becomes
`{"t": "widget", "id", "g", "v"}`: the model it shows, its *group*, and its `text/plain`. A group is
the models linked to it either way (`widget_groups`): its layout and style, the children of a box, a
`jslink` that names it and the widget at the link's other end, the widgets an Output widget's saved
outputs show. `widgets` holds each group's saved state once, and `g` is its place there. So the data
grows with the notebook, however many outputs show one group. (A first version gave each output a
copy of its group, and a review built a notebook of 1 MB that made 1.4 GB of page data that way.)
Models no output shows are left out.

An output keeps its text, as before, when its model was not saved, or when a model of its group:

- is not of a module the page draws (below), by its model's module or its view's;
- has a class name that is not ipywidgets' kind (`IntSliderModel`, `IntSliderView`; ipywidgets
  writes a class name into an error's HTML, and `constructor` is no class);
- is saved with a view ipywidgets does not pair with its model (`paired_view`): the view is what
  draws, and a `TextModel` saved with `_view_name: "HTMLView"` would have its value inserted as HTML.
  The pair is the model's own name (`IntSliderModel`, `IntSliderView`), `StyleView` for a style, a
  few others (`OTHER_WIDGET_VIEWS`: `BoundedIntTextModel` is drawn by `IntTextView`), or no view;
- names a model that was not saved.

Every widget on the page shows its text when the page would draw more than `MAX_WIDGET_OUTPUTS`
(100) of them, or hand their frames more than `MAX_WIDGET_BYTES` (8 MB) of state in all: each frame
holds its own group's state, so a group shown by many outputs counts once for each.

**What the page draws.** ipywidgets 8's own modules: `@jupyter-widgets/base` and `controls` (models of
version 2) and `output` (version 1), with `@jupyter-widgets/base-manager` and the Output widget of
`@jupyter-widgets/html-manager` (`web/src/widgets.ts`). Not `HTMLManager` itself: it carries
ipywidgets 7's controls too, whose styles clash with 8's, and it can be given a loader that fetches
any other module from a CDN (unpkg, jsdelivr). The page's manager has no loader at all. It refuses a
model of any other module, and the writer, the shell (`web/src/widgetModules.ts`) and a test hold the
same list. So a widget of another package (bqplot, ipyleaflet) or from ipywidgets 7 shows as its text.

**Where it is drawn: always in a sandboxed frame, one per widget output.** A widget's state is the
notebook author's, and in a catalog the notebook is someone else's. It can hold HTML (an `HTML` or
`HTMLMath` widget's value, a description with `description_allow_html`, an Output widget's saved
HTML, SVG and Markdown), and ipywidgets inserts that HTML as it is. The other choice was to draw
widgets in the site's page when the site is trusted, as `site.untrusted` decides for HTML outputs.
That would put the widget code (1.2 MB, written by others) and the author's HTML in the site's page on
most sites. A frame is the same on every site, and it is the rule this page already keeps: an
output that runs scripts is drawn in a sandboxed frame. The frame (`web/src/widgetFrame.ts`):

- is sandboxed with `allow-scripts` only. Without `allow-same-origin`, its code cannot reach the
  site's page, its data or the viewer's storage, and without `allow-popups` it opens no window;
- has a content security policy of its own: `default-src 'none'`, scripts only with the frame's nonce
  (a new random one per frame), styles inline, pictures and fonts only as `data:`. Nothing is fetched,
  and a `<script>` or an `onerror=` in a widget's HTML does not run (seen in Chrome: the policy blocks
  both);
- holds the group's state as a JSON data block whose `<` are escaped, and the output's text, which it
  shows until the widget is drawn, or when it cannot be.

**Where the frame may go.** No policy says where a frame may navigate, and a sandboxed frame may
navigate itself. A review found that a `<meta http-equiv="refresh">` in an HTML widget's value (or
an HTMLMath value, an Output widget's saved HTML or Markdown, or a plain link, clicked) sent the frame
to any page, with no click needed for the first. That page then told the site to make the frame 4000
pixels high. So there are these guards:

1. **The HTML is cleaned where ipywidgets inserts it** (`web/src/widgetSanitize.ts`, with DOMPurify):
   no `meta`, `base`, `link`, `form`, frame, `object` or `embed`; no link (an `<a>` shows as its text);
   no `href`, `action`, `formaction`, `srcdoc`, `target` or `http-equiv`. The two views that insert a
   model's value as HTML, `HTMLView` and `HTMLMathView`, clean it themselves, whatever model they
   draw. A second review found why that matters: cleaning by the model's name missed a `TextModel`
   saved with `_view_name: "HTMLView"`. Besides, the value of every model whose model or view is an
   HTML one is cleaned in the saved state and on every later change (`WidgetModel.set`; a `jslink`
   can copy a Text widget's value into an HTML widget's); a model saved with a view ipywidgets does
   not pair it with is left out, by the writer and by the frame. Descriptions shown as HTML go
   through the same cleaner (the manager's `inline_sanitize`). A Label's value is text in
   ipywidgets 8. The frame also takes out anything of that kind that gets into its page some other
   way, and stops every click on a link and every form.
2. **A frame that leaves its document is removed.** The frame's own script, first of all, tells the
   page when the frame is about to leave its document (`beforeunload`, `pagehide`). The page then
   removes the frame and shows the output's text, with a note. It does not wait for the next page's
   `load`: in the second review the page the frame went to never finished loading, so `load` never
   came. A frame that loads a second document is removed too, and the widget code is posted only on
   the first load.
3. **Its height is taken only from that document.** A frame's name in its messages is random, and
   the page stops listening to a frame once it says it is leaving or loads a second document.

Tested in Chrome against the reviews' notebooks and a server that logs every request. Built by the
writer, the widgets showed as text or cleaned, and the server got no request. With the writer's
checks skipped (the widget written into the site's data by hand), the frame's pairing check left it
as text; with that check also off, `HTMLView` cleaned the value and nothing was requested; with all
of the frame's cleaning off as well, the frame started to go (one request) and was removed before
the page it went to drew anything.

A frame without an origin may not load a script from disk (`file://`, where a site opens), so the
widget code cannot be named by its address. `vendor/widgets.js` holds the code and its styles as two
strings (`window.CBWidgets = {code, css}`, written by `vite.widgets.config.ts`). The page loads it the
first time it draws a widget, so a page without one never loads it; loading it runs none of the
widget code in the page. When a frame has loaded, the page posts it the two strings, and the frame
runs the code once, only if it came from its parent, as a script with its nonce.

What this costs: each widget output is its own frame with its own copy of the manager, so a `jslink`
between widgets shown by two different outputs does not carry across them (within one output, as in
`widgets.VBox([a, b])`, it does). The frame takes the site's colours and light or dark scheme. When
the theme changes, the page sends the frame its new colours, and the widgets keep their state. The
test notebook is `web/fixtures/widgets.ipynb` (written by `make_widgets.py`, no kernel needed).
