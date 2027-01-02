# Share With Your Co-authors

> "A co-author shared a folder of snapshots with me. I can read it and cannot write to it."

That is all you need. You read from their folder, and what you make goes to a folder of your own. The same project can be in both: their results in theirs, yours in yours. Your catalog shows the two together.

:::{div} cb-diagram
```{image} ../_static/diagrams/sharing-light.svg
:alt: Snapshots of your project go to your store and never to Ana's, which you may only read. Your catalog reads both stores.
:class: only-light cb-wide
```

```{image} ../_static/diagrams/sharing-tall-light.svg
:alt: Snapshots of your project go to your store and never to Ana's, which you may only read. Your catalog reads both stores.
:class: only-light cb-tall
```

```{image} ../_static/diagrams/sharing-dark.svg
:alt: Snapshots of your project go to your store and never to Ana's, which you may only read. Your catalog reads both stores.
:class: only-dark cb-wide
```

```{image} ../_static/diagrams/sharing-tall-dark.svg
:alt: Snapshots of your project go to your store and never to Ana's, which you may only read. Your catalog reads both stores.
:class: only-dark cb-tall
```
:::

A **snapshot** is a copy of what one build of a project made, named by its git commit. A folder of snapshots is a **store**. It can be in Dropbox, Google Drive or OneDrive, or on a network drive. There is no server, and nothing to keep running.

On this page Ana shares a folder, and Ben joins. Did somebody share one with you? Begin at [step 2](join-a-store).

## 1. Ana shares a folder

Ana has a project in her catalog already ({doc}`convert-a-project`). She makes a folder in her Dropbox and shares it with Ben, as she would share any folder. Then she tells ChartBook about it, once:

```console
$ mkdir ~/Dropbox/lab-store
$ chartbook store add lab "~/Dropbox/lab-store"
Added lab to ~/.chartbook/catalog.toml.
lab has no snapshots yet. If it is shared, its sync may not be done.
You can write to default and lab.
`chartbook snapshot` asks where each project goes; `chartbook run --snapshot` uses default.
```

`lab` is her own name for it, and Ben may choose another. `default` is the store that ChartBook made on her own computer. At her next snapshot she types `lab`:

```console
$ chartbook snapshot
Write snapshots of ana/oil_prices to which stores? (default, lab; comma-separated) [default]: lab
Snapshot made: ana/oil_prices at a75247d, in store lab
  2 assets; 6 files, 59.3 KB
…
```

`chartbook snapshot` asks once for each project, and remembers the answer. So she shares what she wants to, project by project, and the others stay in `default`.

(join-a-store)=
## 2. Ben joins

Ben installs ChartBook ({doc}`../getting-started`), and waits until Dropbox has brought the folder. Then he adds it, as one that he only reads:

```console
$ chartbook store add lab "~/Dropbox/lab-store" --read-only
Made a catalog, ~/.chartbook/catalog.toml, of your store at ~/.chartbook/store.
Added lab, read-only. It has 1 pipeline:
  ana/oil_prices
Your snapshots go to default, at ~/.chartbook/store.
```

If it says `lab has no snapshots yet`, Dropbox is not done: `chartbook ls` shows them once it is.

The last line is the one to remember. Ana's folder is for reading, and what Ben makes goes to a store of his own. If he cannot write to her folder at all, ChartBook sees that by itself as he adds it, with or without `--read-only`. (A *pipeline* is ChartBook's word for a project.)

He sees what she has made right away, with `chartbook ls` or in the browser:

```console
$ chartbook ls
ana/oil_prices   Oil Prices
  dataframe/prices   Daily Oil Prices
  chart/oil          The Price of Oil
$ chartbook catalog open
The catalog's site has not been built yet. Build it before opening? [Y/n]:
…
```

:::{admonition} May Ben write to the folder too?
:class: note

Then he leaves out `--read-only`, and answers `lab` at his first snapshot, as Ana did. Both put their work in the one folder.
:::

## 3. Ben reads Ana's data in a project of his own

Ben is writing a project on fuel costs, and needs her prices. In its folder he types:

```console
$ chartbook add ana/oil_prices
ana/oil_prices: 1 pinned
  From its snapshot at a75247d, made 2026-12-31 07:28 UTC, …, in store lab.
Note: lab is read-only for you, so its owner cannot see that fuel_costs uses it, and `chartbook store gc` there could clear what you are pinned to.
Ask the owner to keep ana/oil_prices at a75247d. In a clone of it:
  git tag fuel_costs-a75247d a75247d
Added to [dependencies] in chartbook.toml: "ana/oil_prices" = {}
```

There is nothing to do today. The note is for the day when Ana [clears old snapshots](#clean-up-stores), since her computer cannot see what Ben reads. He sends her the last line, and she types it in her clone. A clean-up leaves what a tag names.

His script reads the prices by name. They are *pinned*: they stay the same until he asks for newer ones ({doc}`depending-on-pipelines`):

```python
from chartbook import data

prices = data.load("ana/oil_prices:prices").collect()
```

His own snapshot goes to his own store. There is nothing to choose:

```console
$ chartbook snapshot
Snapshot made: fuel_costs at ed367e7, in store default
  1 asset; 5 files, 8.2 KB
…
```

## 4. Ben changes Ana's project, and his snapshots stay his

Now Ben wants to change Ana's chart. The code comes from git, as always, and he builds it on his computer. `chartbook trust` says that this code may run there, once for each clone:

```console
$ git clone https://github.com/ana/oil-prices.git
$ cd oil-prices
$ chartbook trust .
Trusted to run: ~/oil-prices (ana/oil_prices)
$ chartbook run
ana/oil_prices: build
1 output matches chartbook.lock.
…
```

*Matches* means that his computer made the same data as hers. He changes the chart, runs again, commits, and takes a snapshot:

```console
$ chartbook snapshot
Snapshot made: ana/oil_prices at 2d57350, in store default
  2 assets; 6 files, 63.6 KB
…
```

One project is now in two stores: Ana's snapshots in `lab`, and Ben's in `default`. Nothing of hers was touched, and he sees them in one list, the newest first:

```console
$ chartbook ls versions
ana/oil_prices   2d57350   2026-12-31 07:29 UTC   default
fuel_costs       ed367e7   2026-12-31 07:29 UTC   default
ana/oil_prices   a75247d   2026-12-31 07:28 UTC   lab
```

His catalog shows the project once. Under it are both snapshots, each with the name of its store and with what changed:

```{image} ../_static/screenshots/shared-snapshots-light.png
:alt: The snapshots of the project Oil Prices in Ben's catalog: his own, 2d57350, in default and the newest, and under it Ana's, a75247d, in lab
:class: only-light cb-screenshot
:width: 500px
:align: center
```

```{image} ../_static/screenshots/shared-snapshots-dark.png
:alt: The snapshots of the project Oil Prices in Ben's catalog: his own, 2d57350, in default and the newest, and under it Ana's, a75247d, in lab
:class: only-dark cb-screenshot
:width: 500px
:align: center
```

Ana does not see Ben's snapshot, since it is on his computer. She gets his work as code: he pushes, she pulls, runs it, and takes a snapshot. So **code travels by git, and results by the store**.

## 5. Get what is new

Ana has pulled Ben's commit, run it, and taken her own snapshot of it. So `2d57350` is now in `lab` too, and reaches Ben with the next sync of the folder. `chartbook ls versions` shows it at once. The site asks to be brought up to date:

```console
$ chartbook catalog open
The catalog's site is behind your stores: 1 snapshot is not in it yet. Build it before opening? [Y/n]:
…
```

His fuel project goes on reading the snapshot it has pinned. To move it to the newest, in either store:

```console
$ chartbook lock inputs --update
ana/oil_prices: moved to its snapshot at 2d57350; the 1 thing you read is the same
  It was made 2026-12-31 07:30 UTC, …, in store lab.
Wrote chartbook.lock.
```

Here only the chart had changed, and the prices he reads are the same.

## Where does my snapshot go?

The first line that `chartbook snapshot` prints says which store it went to, if you have more than one. To know it beforehand, type:

```console
$ chartbook ls stores
default   ~/.chartbook/store    new snapshots go here
lab       ~/Dropbox/lab-store   read-only
```

| Your stores | Your snapshot goes to |
|---|---|
| One store, yours | That one. |
| Yours, and some you only read | Yours. The order of the list does not matter. |
| Two that you can write to | The one you choose. `chartbook snapshot` asks once for each project, and remembers. |
| Only stores that you read | A new one of your own. ChartBook offers to make it: press **Enter**. |

With two that you can write to, `chartbook ls stores` shows which projects go to each.

To send one snapshot somewhere else, name the store: `chartbook snapshot --store lab`. That is for this one time. A store you only read is refused:

```console
$ chartbook snapshot --store lab
Error: lab is read-only, so no snapshot goes into it.
Without --store, yours go to default:
  chartbook snapshot
```

The last row of the table is rare. It happens when somebody gave you their catalog, or you took your own store out:

```console
$ chartbook snapshot
lab is read-only, so your snapshots need a store of your own.
Open one at ~/.chartbook/store? [Y/n, or another folder]:
Opened your store, default, at ~/.chartbook/store.
…
```

(site-to-look-at)=
## Send results to somebody without the folder

**A site to look at.** Copy what the project may show into a folder of its own, and build a site there:

```bash
chartbook publish --publish-dir ~/public-site
chartbook docs build --project-dir ~/public-site/ana/oil_prices
```

`publish` copies the declared files, the README and the manifest into `~/public-site/<pipeline ID>`, and leaves out every asset marked `publish = false`. `docs build` then makes the site in the `docs/` folder there: plain HTML that you can host anywhere. Nothing is sent anywhere by either command. The staged folder is a new one to ChartBook, so the first build asks whether you trust it: type `y`.

Where a declared file is missing, or a page links to something left out, `publish` stops and says what to do ({ref}`the rules <publish-stops>`). Reviews are in it, with the names; to leave them out, see {doc}`audit-a-result`.

**The snapshots themselves.** Write them into a folder that you can send:

```bash
chartbook store export ana/oil_prices --latest --store lab --to ~/for-lee
```

It holds everything the snapshot does, assets marked `publish = false` too. It then says which folder to send. Lee takes it into a store of theirs with `chartbook store import FOLDER`. Without `--latest`, every snapshot goes. `--store` is for a project that is in two of your stores, as this one is by now.

(catalog-on-the-web)=
## Put the catalog on the web

Your catalog's site is one folder of plain HTML, `~/.chartbook/docs`. Bring it up to date:

```console
$ chartbook catalog build
…
Built the catalog's site: ~/.chartbook/docs/index.html
…
```

Then copy the whole folder to any place that shows web pages, such as GitHub Pages or your university's server. After new snapshots, build and copy again.

:::{admonition} Whoever has the address sees everything in it
:class: warning

That is every project in your catalog, your co-authors' too, with the charts and their numbers, the notes, the first values of each dataset, and the reviews with their names. The data files are not in it. The site asks for no password: if it is not for everybody, put it where the host asks for one.
:::

To leave something out, do it before you build:

- **A whole project:** `chartbook catalog disable ana/oil_prices`. You do not see it in your catalog then either, until `chartbook catalog enable ana/oil_prices`.
- **One chart, table or dataset:** write `publish = false` under it in `chartbook.toml`, and take a new snapshot. An older snapshot that a project still uses goes on showing it, on that snapshot's own pages.

With the site on the web, {ref}`each number in a PDF can open its page there <links-in-the-pdf>`.

## A script that only reads

It needs `pip install chartbook` and nothing else: no `chartbook` command, and no catalog. Name the store's folder in `CHARTBOOK_STORE`, and `data.load("ana/oil_prices:prices")` reads the newest snapshot there:

```bash
export CHARTBOOK_STORE="$HOME/Dropbox/lab-store"
```

In PowerShell that is `$env:CHARTBOOK_STORE = "..."`. While it is set, that store takes the place of every store in your catalog.

## Upkeep

You need none of this to begin.

:::{admonition} Never delete snapshot folders by hand
:class: warning

Another project may still use an old snapshot. `chartbook store gc` knows which ones are in use, and it can be undone.
:::

(clean-up-stores)=
### Clean up old snapshots

```console
$ chartbook store gc
Stores
  default   yours
  team      yours
  lab       ana@example.edu's: skipped

Kept: 35 snapshots, 20.1 GB
  14  used by a project
  21  the newest of their pipeline

Can go: 9 snapshots, 6.3 GB
  default   acme/rates       7 snapshots   5.9 GB
  team      course/hw_data   2 snapshots   405.2 MB
No project uses these, and each pipeline keeps a newer one.

Move these 9 snapshots to the trash for 30 days? [y/N]:
```

It changes only the stores you own, and keeps everything that a project uses, as far as it can see. To put it all back, type `chartbook store gc --undo` within 30 days. The reference has {ref}`how it knows, whose a store is, and what else it keeps <store-owners>`.

### When a store is away

A drive that is not connected, or a folder that has not synced, does not stop your work. Reads and the catalog use the stores that are there, and say which one is not. A snapshot into the missing store stops and names it. {ref}`What else stops, and what to do <store-away>` is in the reference.

## Next

- {doc}`depending-on-pipelines` — more on reading another project's data, and on moving to newer data
- {doc}`audit-a-result` — review each other's numbers, and see who approved what
- {doc}`agents` — let your coding agent look in the same catalog
