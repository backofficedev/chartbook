Rate Forecast
=============

## About this project

A small model in one pipeline, trained on data from another.

The data is the Federal Reserve's zero-coupon yield curve. The `yield_curve` example next door pulls it and declares it as the dataframe `fed_yield_curve`. This pipeline does not pull it again. It says that it depends on that pipeline, in `chartbook.toml`:

```toml
[dependencies]
"backofficedev/yield_curve" = { path = "../yield_curve" }

[models.rate_forecast]
path = "./_models/rate_forecast.json"
depends_on = ["yield_curve:dataframe/fed_yield_curve"]
```

and its training script asks for the dataframe by name:

```python
from chartbook import data

curve = data.load("yield_curve:fed_yield_curve", format="pandas")
```

## Quick Start

Build `yield_curve` first, in its own folder, and declare the build ready:

```bash
cd ../yield_curve
chartbook run --snapshot     # build it, and copy what it built into the store, labelled with the commit
```

Then, here:

```bash
chartbook run
```

That one command does two things, in order:

1. Pins `yield_curve`'s snapshot, and writes `chartbook.lock`.
2. Builds this pipeline: trains the model on the pinned copy, and builds the site.

"Builds" means it runs the `build` script this pipeline names in its `chartbook.toml`:

```toml
[scripts]
build = "doit"
```

`chartbook run` does not build `yield_curve`, and does not read its folder. That folder is somebody's work. This pipeline reads the snapshot.

The same by hand:

```bash
chartbook lock inputs      # pin yield_curve's snapshot; writes chartbook.lock
doit                       # train the model on the pinned copy, and build the site
```

`doit` runs `chartbook lock inputs` itself, so the second command alone is enough.

## What a snapshot and a pin do here

`chartbook snapshot`, run in `yield_curve`, copies what it has built into the store (`examples/_store/` when `examples/dodo.py` runs it; your machine's store, `~/.chartbook/store/` by default, when you type it yourself) and labels it with the commit `yield_curve` is at. It needs everything in that folder to be committed.

`chartbook lock inputs`, run here, writes the hash of each of those files to `chartbook.lock`, with the commit. From then on, `data.load("yield_curve:fed_yield_curve")` reads that copy, not `../yield_curve/_data/`.

So if `yield_curve` is rebuilt tomorrow with a newer download, this model is **not** retrained on it. Nothing here is even told, until `yield_curve`'s owner runs `chartbook snapshot` again. After that, `chartbook lock inputs` says so, and still does not move:

```console
$ chartbook lock inputs
backofficedev/yield_curve: 12 already pinned, 1 changed upstream since it was pinned
  changed upstream: backofficedev/yield_curve:fed_yield_curve
chartbook.lock is unchanged.
1 pinned asset(s) have changed upstream. `chartbook lock inputs --update` moves the pins.
```

`chartbook run` says the same: it never moves a pin.

To train on the newer snapshot, move the pin and build again:

```bash
chartbook lock inputs --update
doit
```

`doit` retrains exactly when `chartbook.lock` changes, because the lockfile is the training task's dependency.

## A table and a claim, for others to cite

`src/evaluate_forecasts.py` fits the same kind of line at 1, 5 and 20 trading days and compares its out-of-sample errors with those of no change. It writes:

- the table `forecast_eval`: `_output/forecast_eval.tex`, built, and its numbers in `tables/forecast_eval.toml`, committed. Each number in the `.tex` is a `\cbcheck` of that file, which `chartbook run --check` checks.
- the claim `forecast_vs_random_walk`: `claims/forecast_vs_random_walk.toml`, committed.

`../rates_paper` cites both, from git, with `mode = "results"`. When new data moves these numbers, the files change, and git shows the new numbers in a diff. Commit them before `chartbook snapshot`.

## A note on `chartbook.lock`

In your own project, **commit `chartbook.lock`**. It is what records which data the project was built against, and a change to it should show up in a diff.

This example git-ignores it, and that is an exception. `yield_curve` pulls live data, so the bytes differ on every build and a committed lockfile would name data nobody could get back.
