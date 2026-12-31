# Share With Your Co-authors

> "A co-author shared a folder of snapshots with me. I can read it and cannot write to it."

That is all you need. You read from their folder and write to your own, and ChartBook shows you both as one. It works the same when both folders have the same project in them. This is the usual way to work together.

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

A folder of snapshots is a **store**. It can be in Dropbox, Google Drive or OneDrive, or on a network drive. There is no server, and nothing to keep running.

On this page Ana shares a folder, and Ben joins. Did somebody share one with you? Begin at [step 2](join-a-store).

## 1. Ana shares a folder

Ana has a project in her catalog already ({doc}`convert-a-project`). She makes a folder in her Dropbox and shares it with Ben, as she would share any folder. Then she tells ChartBook about it, once:

```console
$ mkdir ~/Dropbox/lab-store
$ chartbook store add lab "~/Dropbox/lab-store"
Added lab to ~/.chartbook/catalog.toml.
You can write to default and lab. The next snapshot of each project asks which one it goes to.
```

`lab` is her own name for it, and Ben may choose another. At her next snapshot she types `lab`:

```console
$ chartbook snapshot
Write snapshots of ana/oil_prices to which stores? (default, lab; comma-separated) [default]: lab
Snapshot made: ana/oil_prices at a75247d, in store lab
  2 assets; 6 files, 59.3 KB
…
```

It asks once for each project, and remembers the answer. What she shares is up to her, project by project: the others stay in `default`, on her own computer.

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

The last line is the one to remember. Ana's folder is for reading, and what Ben makes goes to a store of his own. If he cannot write to her folder at all, ChartBook sees that by itself, with or without `--read-only`.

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
Ask the owner to keep ana/oil_prices at a75247d.
Added to [dependencies] in chartbook.toml: "ana/oil_prices" = {}
```

His script now reads them by name, and they stay the same until he asks for newer ones ({doc}`depending-on-pipelines`):

```python
from chartbook import data

prices = data.load("ana/oil_prices:prices").collect()
```

The note is about a clean-up. If Ana ever [clears old snapshots](#clean-up-stores), she cannot see that Ben needs this one, so he tells her.

His own snapshot goes to his own store. There is nothing to choose:

```console
$ chartbook snapshot
Snapshot made: fuel_costs at ed367e7, in store default
  1 asset; 5 files, 8.2 KB
…
```

## 4. Both work on the same project

Now Ben wants to change Ana's chart. The code comes from git, as always, and he builds it on his computer:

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

One project is now in two stores: Ana's snapshots in `lab`, and Ben's in `default`. That is fine. Nothing of hers was touched, and he sees them in one list, the newest first:

```console
$ chartbook ls versions
ana/oil_prices   2d57350   2026-12-31 07:29 UTC   default
fuel_costs       ed367e7   2026-12-31 07:29 UTC   default
ana/oil_prices   a75247d   2026-12-31 07:28 UTC   lab
```

His catalog shows the project once. Under it are both snapshots, each with the name of its store and with what changed:

```{image} ../_static/screenshots/shared-snapshots-light.png
:alt: The page of the project Oil Prices in Ben's catalog, with Ana's snapshot and his own newer one in one list
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/shared-snapshots-dark.png
:alt: The page of the project Oil Prices in Ben's catalog, with Ana's snapshot and his own newer one in one list
:class: only-dark cb-screenshot
:align: center
```

Ana does not see Ben's snapshot, since it is on his computer. She gets his work as code: he pushes, she pulls, runs it, and takes a snapshot. So **code travels by git, and results by the store**.

## 5. Get what is new

Ana's new snapshot reaches Ben with the next sync of the folder. `chartbook ls` shows it at once. The site asks to be brought up to date:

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

The first line that `chartbook snapshot` prints says which store it went to, if you have more than one. To know it before, type:

```console
$ chartbook ls stores
default   ~/.chartbook/store    new snapshots go here
lab       ~/Dropbox/lab-store   read-only
```

| Your stores | Your snapshot goes to |
|---|---|
| One store, yours | That one. |
| Yours, and some you only read | Yours, in whatever order they are listed. |
| Two that you can write to | The one you choose. ChartBook asks once for each project, and remembers. |
| Only stores that you read | A new one of your own. ChartBook offers to open it: press **Enter**. |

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

## Send results to somebody without the folder

**A site to look at.** Copy what the project may show into a folder of its own, and build a site there:

```bash
chartbook publish --publish-dir ~/public-site
chartbook docs build --project-dir ~/public-site/ana/oil_prices
```

`publish` copies the declared files, the README and the manifest into `~/public-site/<pipeline ID>`, and leaves out every asset marked `publish = false`. `docs build` then makes the site in the `docs/` folder there: plain HTML that you can host anywhere. Nothing is sent anywhere by either command. The staged folder is a new one to ChartBook, so the first build asks whether you trust it: type `y`.

`publish` stops, and stages nothing, where the site would have a hole in it:

- **A declared file is not there.** Run `chartbook run` first, then publish.
- **A published page links to an asset with `publish = false`.** Take the link out, or publish the asset. `--allow-unpublished-links` stages the page with the link's words and no link. A page that embeds such an asset is refused all the same.

Reviews are staged and shown, with the names in them. To leave them out, see {doc}`audit-a-result`.

**The snapshots themselves.** Write them into a folder that you can send:

```bash
chartbook store export ana/oil_prices --latest --to ~/for-lee
```

It holds everything the snapshot does, assets marked `publish = false` too. It then says which folder to send. Lee takes it into a store of theirs with `chartbook store import FOLDER`. Without `--latest`, every snapshot goes.

## A script that only reads

A script needs the small `chartbook` package and no command. Name the store's folder in `CHARTBOOK_STORE`, and `data.load("ana/oil_prices:prices")` reads the newest snapshot there:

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

It looks at every store in your catalog, and changes only the ones you own. It also keeps every snapshot made in the last 7 days, those that a git branch, a git tag or a model label names, and every version of a `keep = true` output ({doc}`keeping-costly-outputs`). What your own project uses is counted on each branch and tag of your clone; a branch that is only on GitHub is not. To put everything back, run `chartbook store gc --undo` within 30 days. `--dry-run` only shows the screen, and `--verbose` lists each snapshot and who uses it.

- **How it knows what is in use.** When you run a project that reads a snapshot, the store keeps a note: your git email, the project, and the day. A project that has not been run since you moved to 0.8.0 has no such note yet, so run it once before the first gc.
- **Whose store it is.** A store belongs to whoever made it, which for a shared folder is whoever first runs `chartbook snapshot` into it. A store made before 0.8.0 has no owner: `chartbook store own NAME` makes it yours (`chartbook store info` lists the names). That is a label, not a lock, and it does not change who can open the store. `chartbook store move PIPELINE --to NAME` takes snapshots only out of a store that is yours or has no owner; with `--keep` it copies them, whoever owns it. When it takes snapshots out, it names the other people's projects that read them, with `--dry-run` too: they need the new store in their catalog.
- **Someone has moved on.** `chartbook store forget sam@example.edu` takes their notes out of your stores. The next gc can then move what only they used.
- **A store you may only read.** ChartBook cannot leave a note there, so its owner cannot see what you use, and `chartbook store gc` there could clear a snapshot you are pinned to. `chartbook run` says so once for each snapshot, with its name and commit. Ask the owner to keep those.

### When a store is away

A drive that is not mounted, a shared folder that has not synced, or a store's folder that you may not open does not stop your work. Reads, `chartbook ls` and `chartbook catalog build` use the stores that are there, and warn which one is not. What could go wrong without it does stop, and names the store: a snapshot into it, `chartbook restore`, `chartbook store gc`, and a run whose `keep = true` output is missing. Connect it and try again.

An empty folder where a store was counts as a drive that is not mounted. So does a folder that `CHARTBOOK_STORE`, your settings or the first store of your catalog names and that is not there, for `chartbook restore` and for a run whose `keep = true` output is missing: if you mean a new store, make its folder first, with the line the message prints. With `CHARTBOOK_STORE`, a folder that is there and empty counts as a drive that is not mounted for a project whose snapshots went there, and as a new store for any other. Where the first store is read-only, the same goes for the first that is not. To start a store again from nothing at the same place, or to stop using one that is gone:

```bash
chartbook store remove lab
chartbook store add lab "~/Dropbox/lab-store"
```

`store remove` takes the store off your list and deletes nothing in it.

### Tidy what your catalog shows

`chartbook ls versions` lists every snapshot in your stores, and `chartbook ls stores` the stores. To hide a pipeline from your own catalog without deleting anything, type `chartbook catalog disable acme/old_rates`; `chartbook catalog enable acme/old_rates` shows it again.

For `catalog.toml`, for sending a pipeline to several stores, and for a store in a synced folder, see {doc}`../reference/configuration`.

## Next

- {doc}`depending-on-pipelines` — more on reading another project's data, and on moving to newer data
- {doc}`audit-a-result` — review each other's numbers, and see who approved what
- {doc}`agents` — let your coding agent look in the same catalog
