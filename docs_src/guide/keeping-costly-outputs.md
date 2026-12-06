# Protecting Expensive Outputs

Most pipeline outputs are cheap to rebuild. Some aren't:

- **Paid LLM or API batch runs** (e.g., running an LLM over 10 years of filings)
- **Trained ML models** (GPU hours and non-deterministic weights)
- **Slow or quota-limited vendor pulls** (Bloomberg, WRDS)
- **Point-in-time scrapes or vintages** that can never be reproduced once the source changes
- **Hand-labeled datasets** curated by humans

Mark any of these with `keep = true` in `chartbook.toml`. ChartBook will preserve every version in your store during garbage collection, restore missing files with `chartbook restore`, and stop `chartbook run` (or an agent!) from accidentally overwriting or recomputing them.

## Mark it

```toml
[dataframes.embeddings]
path = "./_data/embeddings.parquet"
docs = "Sentence embeddings of every filing, one row per paragraph."
keep = true

[models.forecaster]
path = "./_models/forecaster.pt"
keep = true
```

`keep = true` goes on any dataframe, chart, notebook, note, model or files asset. `chartbook snapshot` (or
`chartbook run --snapshot`) records the mark with the asset, and {ref}`chartbook store gc
<chartbook-store-gc>` then keeps every version of it: for each distinct set of bytes the asset has
had in a snapshot, the newest snapshot holding them stays, with `--aggressive` or without. What
stays is what you paid for and no more: a version made twice to the same bytes is one object in
the store.

`gc` says what the marks keep, in a dry run too:

```text
Kept for `keep = true`: 3 version(s) of acme/docs:embeddings, 4.2 GB, in 3 snapshot(s)
```

To stop keeping an asset, take `keep` out, commit, run `chartbook snapshot`, and the next `gc`
lets the old versions go. What counts is the manifest in the pipeline's folder, or, where the
folder is not on the machine running `gc`, the newest snapshot's record of it, so the mark and
its lifting both travel to a store a team shares.

## Get it back

After a clean, or in a fresh clone:

```console
$ chartbook restore
embeddings: put back at ./_data/embeddings.parquet from the snapshot at 4f2a91c, made 2026-09-30 14:02 UTC (1.2 GB)
```

With no argument, every kept asset that is not on disk is put back, from the pipeline's newest
snapshot that holds it. Name an asset to put that one back, kept or not: `chartbook restore
model/forecaster`. A file that is on disk is never written over, and an asset arrives whole or not
at all: stop the command part way (Ctrl-C) and nothing of the asset is at its path, so run it
again. See {ref}`chartbook restore <chartbook-restore>`.

## The build stops before it remakes it

When a kept asset is not on disk and the store has a version of it, `chartbook run` stops before
the build script runs:

```text
Error: acme/docs: embeddings is kept, and is not on disk (./_data/embeddings.parquet). The store has its version from 4f2a91c, made 2026-09-30 14:02 UTC.
  chartbook restore           puts it back
  chartbook run --remake      runs the build without it, which makes it again
Nothing was built.
```

The first time an asset is ever made, nothing stops: the store has no version yet. `--remake` is
for the time you mean it. To make an asset again on purpose, after a change to the code that
makes it, delete the file, then run with `--remake`: with the file on disk nothing stops, and a
build tool set up as below does not run the step either. The flag covers every kept asset at
once; to remake one and keep another, restore the other first. The stop covers the pipelines the
command was given, and a catalog's members; a `git` dependency built in ChartBook's own copy is
not stopped. `chartbook run --check` lists a kept asset that is missing, with `chartbook restore` as the way back, and
fails nothing for it: it runs no build.

## Make your build tool skip it

Restoring the file gets you to where your build tool can skip the step. Whether it does is its
own rule. With doit, a task is up to date when its targets exist and its `file_dep` have not
changed since the task last ran; a fresh clone has no record of a last run, so a task with a
`file_dep` runs anyway. For a costly task, name the target and nothing else:

```python
def task_embed():
    return {
        "actions": ["python src/embed.py"],
        "targets": [data.path("embeddings")],
        "uptodate": [True],   # run only when the target is missing
    }
```

It then runs only when the file is missing, which is exactly when you asked for it: after
`chartbook run --remake`, or after you delete the file yourself.

## In CI

A runner starts from nothing. Run `chartbook restore` before the build, then `chartbook run
--frozen`. A store the runner may only read is enough, since restore only reads it. With no
names, `restore` exits 0 even when a kept asset has no snapshot yet (the first build), so the
step can run before every build. One thing the runner needs: the repository's history. Snapshots
are found through the commits the clone has, so a shallow clone, `fetch-depth: 1` in
`actions/checkout`, finds none of them; fetch the whole history (`fetch-depth: 0`).
