# Turn Notes and Notebooks Into One Site

> "I have a folder of Jupyter notebooks and Markdown notes for a class or project, and I just want to turn them into one clean HTML site I can share or host."

You do not need a multi-pipeline catalog, snapshots, or a server to use ChartBook. A single `chartbook.toml` file turns a folder of `.ipynb` notebooks and `.md` notes into one searchable static HTML site—with rendered code and outputs, LaTeX math, interactive charts, and light/dark mode.

## Point `chartbook.toml` at your files

Add a `[project]` header and list each notebook or note in `chartbook.toml`—here, starting from the `us-treasury-curve` repository:

```toml
[project]
name = "US Treasury Yield Curve"
description = "Analyze yield curve, term premiums, and repo rates."

[notes.yield_outlook]
path = "./notes/yield_outlook.md"

[notebooks.02_term_premium_analysis]
description = "Analysis of term premium measures from the US Treasury yield curve."
path = "./_output/02_term_premium_analysis.ipynb"

[notebooks.scratch]
path = "./_output/scratch.ipynb"
publish = false
```

- **Notebooks (`[notebooks.<id>]`):** `name` is inferred from the notebook's first `# Heading` (set `name = "..."` to override). Set `publish = false` on scratch notebooks you want to keep local when publishing.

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

- **Notes (`[notes.<id>]`):** Markdown files support LaTeX math (`$...$` and `$$...$$`) as well as `cb:` links and embeds (`![caption](cb:chart/...)`) if you later add charts or datasets.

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

```console
$ chartbook docs build      # builds static HTML into _docs/
$ chartbook docs open       # builds and opens the site in your browser
```

When you are ready to share, `_docs/` is plain static HTML that you can zip, send to a classmate or advisor, or host on GitHub Pages. To build a shareable version that excludes any `publish = false` drafts, run `chartbook publish` (see {doc}`../reference/sites`).

## Next

- {doc}`find-your-work` — declare charts, tables, and datasets alongside your notebooks (the next step in the demo)
- {doc}`../reference/sites` — how pipeline sites, `publish = false`, and static hosting work
- {doc}`../reference/configuration` — full `[notebooks]` and `[notes]` reference
