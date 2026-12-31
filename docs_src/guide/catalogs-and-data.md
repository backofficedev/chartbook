# Share With Your Team

> "Three of us use the same cleaned data. I want them to see what exists and read the same version, without running a server."

A ChartBook **store** is just a folder. Put it in Google Drive, Dropbox, OneDrive, or a network share, and everyone's `chartbook catalog open`, `chartbook add`, and `chartbook lock inputs --update` read the same snapshots—with no database or server to maintain.

## 1. Point everyone at a shared store

Create the shared folder first, then register it once on each machine:

```bash
chartbook store add team "~/Google Drive/chartbook-store-team"
```

You now have two stores: your own, named `default`, and `team`. Reading looks in both. Writing goes to one, and the first time you snapshot a pipeline ChartBook asks which:

```console
$ chartbook snapshot
Write snapshots of acme/rates to which stores? (default, team; comma-separated) [default]: team
```

It remembers the answer in your catalog. To choose without the question, name the store: `chartbook snapshot --store team`. That is for the one snapshot, and is not remembered.

Once the shared folder has synced, your teammates see the snapshot in `chartbook catalog open`, and `chartbook lock inputs --update` moves their projects to it.

A script that only reads needs the `chartbook` package and no command. Name the store's folder in `CHARTBOOK_STORE`, and `data.load("acme/rates:yields")` reads the newest snapshot there:

```bash
export CHARTBOOK_STORE="$HOME/Google Drive/chartbook-store-team"
```

In PowerShell that is `$env:CHARTBOOK_STORE = "..."`.

While it is set, that store takes the place of every store in your catalog.

### Work on a project that somebody shared with you

Your class, or a co-author, shares a store with a project in it, and you work on your own clone of that project. Add their store as one you only read:

```console
$ chartbook store add class "~/Google Drive/class-store" --read-only
Added class, read-only. It has 1 pipeline:
  class/rates
Your snapshots go to default, at ~/.chartbook/store.
```

The project is now in two stores, which is quite ordinary: their snapshots are in theirs, and the ones you make are in yours. Reading looks in both and takes the newest. `chartbook snapshot` writes to yours, and never to theirs.

`chartbook ls stores` shows where new snapshots go.

Your catalog may list only stores that you read, as when somebody gave you their catalog, or you took your own store out. Then there is nowhere to write, and `chartbook snapshot` offers to open a store:

```console
$ chartbook snapshot
class is read-only, so your snapshots need a store of your own.
Open one at ~/.chartbook/store? [Y/n, or another folder]:
```

Press Enter, or type another folder. You are asked once.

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

Click **Snapshots** on any pipeline page to see every snapshot in the store by commit and timestamp, or open any dataframe to inspect its schema, data dictionary, and copy-paste `data.load()` snippet:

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
:alt: Snapshots tab listing every snapshot of a pipeline in the store by commit and timestamp
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-dark.png
:alt: Snapshots tab listing every snapshot of a pipeline in the store by commit and timestamp
:class: only-dark cb-screenshot
:align: center
```

## 3. Share one pipeline outside the team

For people who cannot open your store, copy what the pipeline may show into a folder of its own, and build a site there:

```bash
chartbook publish --publish-dir ~/public-site
chartbook docs build --project-dir ~/public-site/acme/rates
```

`publish` copies the declared files, the README and the manifest into `~/public-site/<pipeline ID>`, and leaves out every asset marked `publish = false`. `docs build` then makes the site in the `docs/` folder there: plain HTML that you can host anywhere. Nothing is sent anywhere by either command. The staged folder is a new one to ChartBook, so the first build asks whether you trust it: type `y`.

`publish` stops, and stages nothing, where the site would have a hole in it:

- **A declared file is not there.** Run `chartbook run` first, then publish.
- **A published page links to an asset with `publish = false`.** Take the link out, or publish the asset. `--allow-unpublished-links` stages the page with the link's words and no link. A page that embeds such an asset is refused all the same.

Reviews are staged and shown, with the names in them. To leave them out, see {doc}`audit-a-result`.

To send someone the snapshots themselves, write them into a folder:

```bash
chartbook store export acme/rates --latest --to ~/for-lee
```

It holds everything the snapshot does, assets marked `publish = false` too. It then says which folder to send. Lee takes it into a store of theirs with `chartbook store import FOLDER`. Without `--latest`, every snapshot goes.

:::{admonition} Never delete snapshot folders by hand
:class: warning

Another project may still use an old snapshot. `chartbook store gc` knows which ones are in use, and it can be undone.
:::

(clean-up-stores)=
## 4. Clean up old snapshots

```console
$ chartbook store gc
Stores
  default   yours
  team      yours
  lab       sam@example.edu's: skipped

Kept: 35 snapshots, 20.1 GB
  14  used by a project
  21  the newest of their pipeline

Can go: 9 snapshots, 6.3 GB
  default   acme/rates       7 snapshots   5.9 GB
  team      course/hw_data   2 snapshots   405.2 MB
No project uses these, and each pipeline keeps a newer one.

Move these 9 snapshots to the trash for 30 days? [y/N]:
```

It looks at every store in your catalog, and changes only the ones you own. It also keeps every snapshot made in the last 7 days, those that a git branch, a git tag or a model label names, and every version of a `keep = true` output ({doc}`keeping-costly-outputs`). What your own project uses is counted on each branch and tag of your clone; a branch that is only on GitHub is not. To put everything back, run `chartbook store gc --undo` within 30 days. `--dry-run` only shows the screen, and `--verbose` lists each snapshot and who uses it.

- **How it knows what is in use.** When you run a project that reads a snapshot, the store keeps a note: your git email, the project, and the day. A project that has not been run since you moved to 0.8.0 has no such note yet, so run it once before the first gc.
- **Whose store it is.** A store belongs to whoever made it, which for a shared folder is whoever first runs `chartbook snapshot` into it. A store made before 0.8.0 has no owner: `chartbook store own NAME` makes it yours (`chartbook store info` lists the names). That is a label, not a lock, and it does not change who can open the store. `chartbook store move PIPELINE --to NAME` takes snapshots only out of a store that is yours or has no owner; with `--keep` it copies them, whoever owns it. When it takes snapshots out, it names the other people's projects that read them, with `--dry-run` too: they need the new store in their catalog.
- **Someone has moved on.** `chartbook store forget sam@example.edu` takes their notes out of your stores. The next gc can then move what only they used.
- **A store you may only read.** ChartBook cannot leave a note there, so its owner cannot see what you use, and `chartbook store gc` there could clear a snapshot you are pinned to. `chartbook run` says so once for each snapshot, with its name and commit. Ask the owner to keep those.

## 5. When a store is away

A drive that is not mounted, a shared folder that has not synced, or a store's folder that you may not open does not stop your work. Reads, `chartbook ls` and `chartbook catalog build` use the stores that are there, and warn which one is not. What could go wrong without it does stop, and names the store: a snapshot into it, `chartbook restore`, `chartbook store gc`, and a run whose `keep = true` output is missing. Connect it and try again.

An empty folder where a store was counts as a drive that is not mounted. So does a folder that `CHARTBOOK_STORE`, your settings or the first store of your catalog names and that is not there, for `chartbook restore` and for a run whose `keep = true` output is missing: if you mean a new store, make its folder first, with the line the message prints. With `CHARTBOOK_STORE`, a folder that is there and empty counts as a drive that is not mounted for a project whose snapshots went there, and as a new store for any other. Where the first store is read-only, the same goes for the first that is not. To start a store again from nothing at the same place, or to stop using one that is gone:

```bash
chartbook store remove team
chartbook store add team "~/Google Drive/chartbook-store-team"
```

`store remove` takes the store off your list and deletes nothing in it.

## 6. Tidy what your catalog shows

`chartbook ls versions` lists every snapshot in your stores, and `chartbook ls stores` the stores. To hide a pipeline from your own catalog without deleting anything, type `chartbook catalog disable acme/old_rates`; `chartbook catalog enable acme/old_rates` shows it again.

For `catalog.toml`, for sending a pipeline to several stores, and for a store in a synced folder, see {doc}`../reference/configuration`.

## Next

- {doc}`depending-on-pipelines` — pin and load another pipeline's data in Python
- {doc}`agents` — let your coding agent query the same catalog from the terminal
