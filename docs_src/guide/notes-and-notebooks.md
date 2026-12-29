# Turn Notes and Notebooks Into One Site

> "I have a folder of Jupyter notebooks and Markdown notes for a class or project, and I just want to turn them into one clean HTML site I can share or host."

You do not need a multi-pipeline catalog, snapshots, or a server to use ChartBook. A single `chartbook.toml` file turns a folder of `.ipynb` notebooks and `.md` notes into one searchable static HTML site—with rendered code and outputs, LaTeX math, interactive charts, and light/dark mode.

## Point `chartbook.toml` at your files

Add a `[project]` header and list each notebook or note in `chartbook.toml`. Here, for a folder with one note in `notes/` and two notebooks in `notebooks/`:

```toml
[project]
name = "US Treasury Yield Curve"
description = "Analyze yield curve, term premiums, and repo rates."

[notes.yield_outlook]
path = "./notes/yield_outlook.md"

[notebooks.02_term_premium_analysis]
description = "Analysis of term premium measures from the US Treasury yield curve."
path = "./notebooks/02_term_premium_analysis.ipynb"

[notebooks.scratch]
path = "./notebooks/scratch.ipynb"
publish = false
```

- **Notebooks (`[notebooks.<id>]`):** The file is shown as you saved it, with the outputs in it: nothing runs it. Up to 40 MB is shown; clear a large output, or save a picture smaller, in one that is over. `name` is inferred from the notebook's first `# Heading` (set `name = "..."` to override). Set `publish = false` on scratch notebooks you want to keep local when publishing.

```{image} ../_static/screenshots/guide-notebook-light.png
:alt: Rendered Jupyter notebook page in a ChartBook site showing Markdown prose, syntax-highlighted code cells, and outputs
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-notebook-dark.png
:alt: Rendered Jupyter notebook page in a ChartBook site showing Markdown prose, syntax-highlighted code cells, and outputs
:class: only-dark cb-screenshot
:align: center
```

- **Notes (`[notes.<id>]`):** Markdown files support LaTeX math (`$...$` and `$$...$$`) as well as `cb:` links and embeds (`![caption](cb:chart/...)`) if you later add charts or datasets. A picture written as a file, `![caption](../_output/plot.png)`, is on this project's own site only where git ignores the file: a catalog shows its caption. Declare it as a chart and embed that to have it in both, or commit the picture. A copy that a build makes of a committed picture, such as `_output/assets/logo.png` from `assets/logo.png`, is in both.

```{image} ../_static/screenshots/guide-note-light.png
:alt: Rendered Markdown note page with verified inline numbers and a live embedded table via cb:
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-note-dark.png
:alt: Rendered Markdown note page with verified inline numbers and a live embedded table via cb:
:class: only-dark cb-screenshot
:align: center
```
- For all manifest options, see {doc}`../reference/configuration`.

## Build and open the site

The folder needs a `README.md` beside `chartbook.toml`. The site opens on a list of your notes and notebooks, with the README in a tab next to it. Then:

```console
$ chartbook docs build
$ chartbook docs open
```

The first builds the site into `docs/`, and the second opens it in your browser. The first time, ChartBook asks whether you trust the folder (type `y`).

Every build writes `docs/` anew. Unless you host the site from the repository, add `docs/` to `.gitignore`, so that the site does not show up as a change to commit.

`docs/` is plain HTML that you can zip, send to a classmate or advisor, or host on GitHub Pages. It has every page, your `publish = false` drafts too. To share a site without the drafts, copy the rest out first and build there, as in {doc}`catalogs-and-data`, "Share one pipeline outside the team".

## Next

- {doc}`find-your-work` — declare charts, tables, and datasets alongside your notebooks (the next step in the demo)
- {doc}`../reference/sites` — how a site is built, and what to look at when a page is wrong
- {doc}`../reference/configuration` — full `[notebooks]` and `[notes]` reference
