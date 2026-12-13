# Share With Your Team

> "Three of us use the same cleaned data. I want them to see what exists and read the same version, without running a server."

A ChartBook **store** is just a folder. Put it in Google Drive, Dropbox, OneDrive, or a network share, and everyone's `chartbook catalog open`, `chartbook add`, and `chartbook pin --update` read the same snapshots—with no database or server to maintain.

## 1. Point everyone at a shared store

Create the shared folder first, then register it once on each machine:

```bash
chartbook store add team "~/Google Drive/chartbook-store-team"
```

When a teammate runs `chartbook snapshot` in an upstream pipeline, the snapshot lands in that shared folder. When you run `chartbook pin --update` or `chartbook catalog open`, you see it immediately.

## 2. Open the team catalog

```bash
chartbook catalog open
```

ChartBook builds a static, searchable website over every pipeline, dataframe, chart, table, claim, and version in your stores, and opens it in your browser.

```{image} ../_static/screenshots/tutorial-catalog-home-light.png
:alt: ChartBook catalog home page showing cards for charts, dataframes, models, pipelines, and versions
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-catalog-home-dark.png
:alt: ChartBook catalog home page showing cards for charts, dataframes, models, pipelines, and versions
:class: only-dark cb-screenshot
:align: center
```

Click **Versions** on any pipeline page to see every snapshot in the store by commit and timestamp.

## 3. Publish a site outside the team

To share a pipeline's site with people who do not have access to your store, export its publishable files into a folder you can host anywhere:

```bash
chartbook publish ./public-site
```

Any asset marked `publish = false` in `chartbook.toml` is left out of the published site.

:::{warning} Never delete snapshot folders by hand
Old snapshots may still be pinned by another pipeline's `chartbook.lock`. Use `chartbook store gc` to preview what is unreferenced and clean up safely (with undo support).
:::

For routing multiple stores, `catalog.toml`, and S3 stores, see {doc}`../reference/configuration` and {doc}`../reference/cli`.
