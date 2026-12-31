# Use Another Project's Data

> "My forecast reads the yield curve another project cleaned. When that project changes, my numbers move and I don't know why."

Reading files directly from another project's folder (`../us-treasury-curve/_data/...`) breaks whenever that project is mid-edit or refreshed. With ChartBook, you read a **frozen snapshot** from your store, never the other folder's working tree. `chartbook.lock` records the exact content hash and commit in git, so nothing moves until you run `chartbook lock inputs --update`, which shows you what changed.

:::{div} cb-diagram
```{image} ../_static/diagrams/depending-light.svg
:alt: The other project makes a snapshot, chartbook.lock pins it, and your project reads that copy and not the folder
:class: only-light cb-wide
```

```{image} ../_static/diagrams/depending-tall-light.svg
:alt: The other project makes a snapshot, chartbook.lock pins it, and your project reads that copy and not the folder
:class: only-light cb-tall
```

```{image} ../_static/diagrams/depending-dark.svg
:alt: The other project makes a snapshot, chartbook.lock pins it, and your project reads that copy and not the folder
:class: only-dark cb-wide
```

```{image} ../_static/diagrams/depending-tall-dark.svg
:alt: The other project makes a snapshot, chartbook.lock pins it, and your project reads that copy and not the folder
:class: only-dark cb-tall
```
:::

## 1. Snapshot the upstream pipeline (`us_treasury_curve`)

In `us-treasury-curve`, build the data, commit your code, and freeze a snapshot into your store:

```bash
cd us-treasury-curve
chartbook run
git add -A
git commit -m "Build yield curve"
chartbook snapshot
```

`chartbook snapshot` copies the committed build's declared outputs into your store (`~/.chartbook/store` by default) and labels it with the git commit.

## 2. Add the dependency in the downstream pipeline (`treasury_rate_forecasts`)

In `treasury-rate-forecasts`, declare the dependency with `chartbook add`:

```console
$ chartbook add backofficedev/us_treasury_curve
backofficedev/us_treasury_curve: 6 pinned
  From its snapshot at 18b51f3, made 2026-12-28 10:50 UTC, which says it was made in https://github.com/backofficedev/us-treasury-curve, in store default.
Added to [dependencies] in chartbook.toml: "backofficedev/us_treasury_curve" = {}
```

`chartbook add` adds `"backofficedev/us_treasury_curve" = {}` to `[dependencies]` in `chartbook.toml` and writes the commit of its snapshot, and the hash of each thing in it, to `chartbook.lock` (commit both files in git). Six are pinned here: four dataframes, a model and a claim. Where `.gitignore` leaves `chartbook.lock` out, the pins hold on that computer only, and no message asks you to commit it.

The tutorial's own repositories declare this already, and keep `chartbook.lock` out of git. To follow along there, first take the entry out of `[dependencies]` in `chartbook.toml` and the line `chartbook.lock` out of `.gitignore`.

If the snapshot is in someone else's store (a shared folder, say), name that store once on your machine, and `chartbook add` finds it there:

```bash
chartbook store add team "/Volumes/Shared/chartbook-store"
```

An asset that is made from the data says so in `chartbook.toml` by kind and name, as in `depends_on = ["us_treasury_curve:dataframe/fed_yield_curve"]`.

(where-to-keep-repositories)=
### Where to keep the repositories

Keep each project in a git repository of its own, side by side, and not one inside another:

```text
projects/
  us-treasury-curve/          # its own repository
  treasury-rate-forecasts/    # yours, which reads the other's snapshot
```

Your project reads the snapshot in your store, and never the other folder. You need a clone only to build the other project yourself, and one that sits beside yours is found: when a snapshot is missing, ChartBook names that folder in the commands it prints. Where a colleague's store has the snapshot already, name the store and clone nothing. A repository inside another is easy to commit by mistake, and git then records a link to it in place of its files.

## 3. Load the pinned data in Python

```python
from chartbook import data

yields = data.load("us_treasury_curve:fed_yield_curve")
```

`data.load()` returns a Polars `LazyFrame` pointing to the exact snapshot pinned in `chartbook.lock`. When `chartbook run` executes `treasury_rate_forecasts`, it reads that frozen snapshot—even if `us_treasury_curve` is later edited or rebuilt on disk.

| Context | How `data.load()` resolves |
|---|---|
| Inside a pipeline with `chartbook.lock` | Reads the exact snapshot pinned in `chartbook.lock` |
| In an ad-hoc notebook or REPL (no `chartbook.toml`) | Reads the newest snapshot in your configured stores |

In CI, `chartbook run --frozen` builds from the lockfile as it is, and fails where something is not locked. `chartbook lock --check` checks the locks without building, and names an output that is not locked yet.

## 4. Update on your schedule

When `us_treasury_curve` has a new snapshot, `treasury_rate_forecasts` stays on its old pin, and `chartbook run` says that there is a newer one, until you ask for the update:

```console
$ chartbook lock inputs --update
backofficedev/us_treasury_curve: 6 moved
  claim/curve_at_end: c20debe -> 6f747dd
  fed_yield_curve: 129 new rows, through 2026-06-30; earlier rows unchanged
  model/term_premium_ar1: c6a2200 -> d2c9108
  repo_public: 181 new rows, through 2026-06-30; earlier rows unchanged
  term_premium: 129 new rows, through 2026-06-30; earlier rows unchanged
  yield_slopes: 129 new rows, through 2026-06-30; earlier rows unchanged
  From its snapshot at b5dd3e8, made 2026-12-28 10:58 UTC, which says it was made in https://github.com/backofficedev/us-treasury-curve, in store default.
Wrote chartbook.lock.
```

The newest snapshot may no longer have a number that you cite. Then that pin stays, the others move, and you see the lines that cite it:

```console
$ chartbook lock inputs --update
…
rainfall: not moved: its newest snapshot, at dc8ab2e, no longer has what this project uses; 2 already pinned
  claim/north_year: notes/summary.md:3, paper.tex:6
  Take it out of these lines, or use something else there. Then:
    chartbook lock inputs --update rainfall
chartbook.lock is unchanged.
Error: 1 pin was not moved.
```

A snapshot that somebody makes on another branch of `us_treasury_curve`, or of an old commit, is the newest until the next one, and `chartbook snapshot` says so as it makes it. To make `main`'s files the newest again, type `chartbook snapshot` in its folder on `main`.

Your own results were built on the old data, so build again and commit:

```bash
chartbook run
chartbook lock outputs --update
git commit -am "Move to the new yield curve"
chartbook snapshot
```

The second line says that your own dataframes were meant to change. Leave it out if `chartbook run` did not say that they had.

The diff of `chartbook.lock` in git shows the upstream commit and the hashes that changed. For a table, that includes the hash of its display file (a `.tex`, say): one drawn again over the same data is an update too.

To go back to the version you had, take the lockfile from the commit before the update, and build again:

```bash
git checkout HEAD~1 -- chartbook.lock
chartbook run
```

To stay on one snapshot whatever comes after it, name its commit in `chartbook.toml`, `"backofficedev/us_treasury_curve" = { commit = "b5dd3e8" }`, and run `chartbook lock inputs --update` once.

A dataset that is a folder has one hash there, and the number of its files. Where the store has both snapshots, `chartbook lock inputs --update` says how many of them changed and names the first few. For all of them, compare `files` in the two snapshots' records, `_chartbook/snapshot.json` in each snapshot's folder of the store.

Each downstream asset page in the catalog records the pinned upstream inputs, commit, and content hash it was built from:

```{image} ../_static/screenshots/tutorial-model-light.png
:alt: A model page showing the pinned upstream dataframe, commit, and verified content hash
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-model-dark.png
:alt: A model page showing the pinned upstream dataframe, commit, and verified content hash
:class: only-dark cb-screenshot
:align: center
```

## Cloning without a shared store

If a teammate clones `treasury-rate-forecasts` on a machine without your store, `chartbook run` stops and prints what to build first, in order:

```console
$ chartbook run
Error: backofficedev/treasury_rate_forecasts cannot be built yet: 1 pipeline it reads is not in the store at ~/.chartbook/store.
Build it first, one command at a time:

1. backofficedev/us_treasury_curve at b5dd3e8    ../us-treasury-curve (a clone of https://github.com/backofficedev/us-treasury-curve)
     chartbook run --snapshot --project-dir /Users/you/us-treasury-curve

Then here again:
     chartbook run --project-dir /Users/you/treasury-rate-forecasts
If a store that you share has it, wait for its sync, or add that store:
     chartbook store add NAME FOLDER
```

The lines also bring a commit that is on no branch any more, as after a squash merge or a rebase: they fetch it by its hash. Where nobody pushed the commit, the list says to ask whoever made the snapshot. They were told as they made it: in a store that other people use, `chartbook snapshot` says when its commit is not pushed yet.

For a dependency that names its folder (`path = "../us-treasury-curve"`) and is not in `chartbook.lock` yet, `chartbook run --upstream` does these steps for you.

(lock-your-own-data)=
## Check that your own data is the same

> "My coauthor pulls the same licensed data with her own account. How do we know we have the same rows?"

You cannot always share the data, or a store. You can share its fingerprint. `chartbook run` writes one for each of your dataframes to `chartbook.lock`: hashes, the row count and the last date, never the data itself.

**You, once.** Build, and commit the lockfile:

```console
$ chartbook run
acme/us_treasury_curve: build
Locked 1 output in chartbook.lock: fed_yield_curve (100 rows, through 2026-04-10)
```

**Your coauthor.** She clones the project and builds with her own account. The run checks her data against yours:

```console
$ chartbook run
1 output matches chartbook.lock:
  ✓ fed_yield_curve: rows match through 2026-04-10 (+22 newer rows through 2026-05-02)
```

Newer rows are fine: the ones you both have are the same. (To tell newer rows from changed ones, ChartBook needs the dataframe's `date_col` in `chartbook.toml`.) If an old value has changed, the run says so and still finishes:

```console
$ chartbook run
Warning: The output does not match chartbook.lock:
  ✗ fed_yield_curve: some rows between 2026-01-01 and 2026-04-10 differ; 22 newer rows through 2026-05-02
Built acme/us_treasury_curve.
If the data was meant to change:
  chartbook lock outputs --update
```

What to do then:

| You want to | Type |
|---|---|
| Accept the new data | `chartbook lock outputs`. It shows what changed and asks. Then commit `chartbook.lock` |
| Check without building | `chartbook lock --check`. It exits 1 if anything differs |
| Fail on newer rows too | `chartbook lock --check --strict-dates` |
| Stop locking outputs in this project | `lock_outputs = false` under `[project]`, and `chartbook lock outputs --clear` |

`chartbook run` only warns, so that a long build is never lost. `chartbook snapshot` and `chartbook run --frozen` stop on a difference.

Only dataframes are locked. A chart or a model often comes out as different bytes from the same data. To lock one that does not, or a plain file, write `lock_output = true` in its entry.

(older-than-its-data)=
## When a build leaves an output behind

A build tool leaves alone what it finds up to date. When it is wrong, because a script was renamed or a file is missing from its list, the data is new and the chart is of the old data. Where the chart names its data in `depends_on`, `chartbook run` says so:

```console
$ chartbook run
Built acme/prices.
Warning: chart/prices is older than its data: dataframe/prices changed, and ./_output/prices.html was not written again.
If the build writes this file, delete it, so that it does so again. If not, add it to the build, or make it again by hand.
If it is right as it is, say so in chartbook.toml: take data that it does not use out of `depends_on`, or mark it `keep = true`, to be left while the data changes. Then:
  chartbook run
```

`chartbook run` still finishes. `chartbook run --check` and `chartbook audit` fail and `chartbook snapshot` makes no snapshot until the output is written again. A second run, a commit or `chartbook lock outputs --update` does not change that.

`chartbook snapshot --as-is` takes the files all the same, as it does after a build that failed, or files built another way. The snapshot then keeps the reason it would have been refused, for whoever reads it later. `chartbook ls versions`, `chartbook lineage` and the catalog show it under that snapshot:

```console
$ chartbook ls versions
acme/prices   53b1a54   2026-12-29 17:48 UTC
    Taken with --as-is: chart/prices is older than its data: dataframe/prices changed, and ./_output/prices.html was not written again.
acme/prices   9c3105e   2026-12-28 09:15 UTC
```

A snapshot made before 0.9.0 did not record this, so nothing is said of it.

- **What counts as a change** is a dataframe with other rows, or a pin that moved. The same rows written again are no change. A chart of `dataframe/clean` is held against `clean`, and not against the raw data below it.
- **What counts as written** is the file written again, with other bytes or the same. To open it, or to sync it, does not count. A script that writes its chart only where it differs leaves it older each time the data changes: have it always write. If you looked and the chart is right this once, `touch` it and type `chartbook run`.
- **What a chart does not use** does not belong in its `depends_on`. A chart of monthly data that names the daily data too is older after each day.
- **What ChartBook cannot know, it does not say:** the first build in a clone, data that git or `chartbook restore` put there, a build that reads a linked folder, or a plain `chartbook run` where `chartbook.lock` locks no outputs (`chartbook run --snapshot` does say it there).
- **An output with `keep = true`** is left on purpose, and is not named ({doc}`keeping-costly-outputs`). So mark a chart that you draw by hand once a month, or a model that you train once a week, of data that is pulled each day.
- **The source of a paper** (`.tex`, `.qmd`, `.md` and the like, under `[files]` and in git) is prose, as a note is, and is not named. The PDF made from it is.

(cannot-pull-here)=
## When you cannot pull the data here

Some data can only be pulled in one place, such as a computer with a Bloomberg Terminal. You can still change the code, build, and snapshot elsewhere, from the files of the last pull:

1. **Let the build do without the pull.** Have the pull step of your build script run only when asked to, for example with `BLOOMBERG_TERMINAL_OPEN=1`. Without it, the step uses the files that are there, and stops with a clear message if one is missing.
2. **Build as always:** `chartbook run`, then `chartbook snapshot`. Everything after the pull is made again from those files, so the snapshot needs no `--as-is`. If you changed the pull step itself since the last pull, wait: the files are still of the old code, and no command can tell you.
3. **Pull again when you are back at the terminal,** then `chartbook run`. Newer rows match the lock if the dataframe has a `date_col`. If old values changed, look at what differs before you type `chartbook lock outputs --update`.

If the files are not on this computer, `chartbook restore dataframe/NAME` puts a declared output back from a snapshot.

If the build cannot run here at all, `chartbook lock outputs --as-is`, a commit of `chartbook.lock`, and `chartbook snapshot --as-is` take the files on disk as they are. Use them only if every output you declare is there, and the code you have committed is the code that made it: the snapshot's label says so.

## When a project needs a later ChartBook

If a coworker's ChartBook is later than yours, a project or its `chartbook.lock` may need that one. Your command then stops, and its last line is the one to type, such as `Upgrade: uv tool upgrade chartbook-cli`. The `chartbook` in each project stays as it is pinned there ({ref}`more <update-notice>`).

## When git cannot merge `chartbook.lock`

If you and a coauthor both changed the lockfile, git leaves a conflict in it. Do not edit it by hand. Take one side (`--ours` or `--theirs`), and let ChartBook write the rest:

```bash
git checkout --ours chartbook.lock
chartbook lock inputs
chartbook run
chartbook lock outputs --update
git add chartbook.lock
```

Resolve any conflicts in your code first, since `chartbook run` builds from it.

The side you take is a whole file. `chartbook lock inputs` adds what only the other side had moved, and says so:

```console
$ chartbook lock inputs
backofficedev/us_macro_indicators: 5 already pinned
  From the other side of the merge, which alone changed it: now at 83f3a52.
backofficedev/us_treasury_curve: 6 already pinned
Wrote chartbook.lock.
```

A dependency that you both moved to different snapshots stays as the side you took has it. The answer names the commit of the other side, and the two lines that take that one.

Until you type `chartbook lock inputs`, `chartbook lock --check` and `chartbook run --check` fail, and name each dependency that only the other side had moved. Once the lockfile is added to git, the older pin may be the one you want, so they go on to say it and no longer fail.

git may also join the two files with no conflict, where each of you updated a different dependency. Nobody has built with both updates yet, so type `chartbook run` and `chartbook lock outputs --update` all the same.

## When the build changes `uv.lock`

If `uv.lock` (or `pixi.lock`) changed while the build ran, `chartbook run` says so. Commit it and run once more before `chartbook snapshot`, so that the snapshot is of the packages the commit names.

## Working on two pipelines at once

If you are editing `us_treasury_curve` and `treasury_rate_forecasts` side by side and want `treasury_rate_forecasts` to read `us_treasury_curve`'s local working files temporarily without snapshotting every edit:

```bash
chartbook link backofficedev/us_treasury_curve ../us-treasury-curve
```

The link is in `chartbook.links.toml`. It is yours alone: do not commit it. While it is there, `chartbook snapshot` refuses, since your build read files that no snapshot holds.

When you are done, snapshot `us_treasury_curve`, delete `chartbook.links.toml`, and build on the snapshot:

```bash
chartbook lock inputs --update
chartbook run
```

If your build makes only what is out of date (`doit`, `make`), first delete the files that the linked build made, or it leaves them as they are. The last lines of the linked run name them.

For incremental/partitioned datasets, model aliases, and `mode = "results"` dependencies, see {doc}`../reference/configuration` and {doc}`a-whole-paper`.

## Next

- {doc}`catalogs-and-data` — read a co-author's snapshots, and keep yours beside them
- {doc}`audit-a-result` — trace a result's full upstream lineage
