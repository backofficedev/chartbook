# Share With Your Team

> "Three of us use the same cleaned data. I want them to see what exists and read the same version, without running a server."

A ChartBook **store** is just a folder. Put it in Google Drive, Dropbox, OneDrive, or a network share, and everyone's `chartbook catalog open`, `chartbook add`, and `chartbook lock inputs --update` read the same snapshots—with no database or server to maintain.

## 1. Point everyone at a shared store

Create the shared folder first, then register it once on each machine:

```bash
chartbook store add team "~/Google Drive/chartbook-store-team"
```

When a teammate runs `chartbook snapshot` in an upstream pipeline, the snapshot lands in that shared folder. When you run `chartbook lock inputs --update` or `chartbook catalog open`, you see it immediately.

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

Click **Versions** on any pipeline page to see every snapshot in the store by commit and timestamp, or open any dataframe to inspect its schema, data dictionary, and copy-paste `data.load()` snippet:

```{image} ../_static/screenshots/guide-dataframe-light.png
:alt: Dataframe page showing row count, date coverage, data dictionary, provenance, and Use it / Versions tabs
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-dataframe-dark.png
:alt: Dataframe page showing row count, date coverage, data dictionary, provenance, and Use it / Versions tabs
:class: only-dark cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-light.png
:alt: Versions tab listing every snapshot of a pipeline in the store by commit and timestamp
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-dark.png
:alt: Versions tab listing every snapshot of a pipeline in the store by commit and timestamp
:class: only-dark cb-screenshot
:align: center
```

## 3. Publish a site outside the team

To share a pipeline's site with people who do not have access to your store, export its publishable files into a folder you can host anywhere:

```bash
chartbook publish ./public-site
```

Any asset marked `publish = false` in `chartbook.toml` is left out of the published site.

:::{warning} Never delete snapshot folders by hand
Another project may still use an old snapshot. `chartbook store gc` knows which ones are in use, and it can be undone.
:::

(clean-up-stores)=
## 4. Clean up old snapshots

```console
$ chartbook store gc
Stores
  personal   yours
  course     yours
  lab        sam@example.edu's: skipped

Kept: 35 snapshots, 20.1 GB
  14  used by a project
  21  the newest of their pipeline

Can go: 9 snapshots, 6.3 GB
  personal   acme/rates       7 snapshots   5.9 GB
  course     course/hw-data   2 snapshots   405.2 MB
No project uses these, and each pipeline keeps a newer one.

Move these 9 snapshots to the trash for 30 days? [y/N]
```

It looks at every store in your catalog, and changes only the ones you own. To put everything back, run `chartbook store gc --undo` within 30 days.

- **How it knows what is in use.** When you run a project that reads a snapshot, the store keeps a note: your git email, the project, and the day. A project that has not been run since you moved to 0.8.0 has no such note yet, so run it once before the first gc.
- **Whose store it is.** A store belongs to whoever made it. A store made before 0.8.0 has no owner: `chartbook store own NAME` makes it yours. That is a label, not a lock, and it does not change who can open the store.
- **Someone has moved on.** `chartbook store forget sam@example.edu` takes their notes out of your stores. The next gc can then move what only they used.

For routing multiple stores, `catalog.toml`, and S3 stores, see {doc}`../reference/configuration` and {doc}`../reference/cli`.

## Next

- {doc}`depending-on-pipelines` — pin and load another pipeline's data in Python
- {doc}`agents` — let your coding agent query the same catalog from the terminal
