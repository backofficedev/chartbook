# Protect Costly Outputs

> "An LLM run over ten years of filings cost \$400. An agent cleaned the folder and started it again."

Some outputs—LLM extraction runs, long simulations, GPU training—are too expensive to rebuild by accident. Mark them with `keep = true` in `chartbook.toml`.

## 1. Mark the asset `keep = true`

```toml
[dataframes.filings_extracted]
name = "Extracted 10-K Filings"
path = "./_data/filings_extracted.parquet"
keep = true
```

When `keep = true` is set:

1. **Every version stays in your store** across snapshots, also after you rename the asset or take it out of `chartbook.toml`. To let old versions go, take `keep` out of the entry and make a snapshot; `chartbook store gc` then clears them. A branch that still has the mark in its `chartbook.toml` holds the versions that its own snapshots made, while that branch is there, in your clone or on a remote: `main`'s versions stay when an experiment that comes after it takes the mark out, and a branch's stay after it is rebased, and after it is merged. So merge the mark before you delete a branch that alone has it. To let versions go for good, take the mark out on each branch that has it, or delete the branch: `chartbook store gc --verbose` names the branch that holds a version. Branches are read in your clone. Someone who clears a shared store on a computer with no clone of your repository goes by the newest snapshot alone.
2. **If the output is missing on disk** (for example, after someone cleaned `_data/` or cloned fresh) while a snapshot exists in the store, **`chartbook run` stops before running the build script** and prompts you to restore it instead of remaking it:

```console
$ chartbook run
Error: acme/filings: filings_extracted is kept, and is not on disk (./_data/filings_extracted.parquet).
The store has its version from 630dfac, made 2026-12-13 16:38 UTC.
Nothing was built. To put it back:
  chartbook restore
To make it again, which the build does:
  chartbook run --remake
```

An output that is a folder, or a glob, and has lost some of its files stops the run the same way, and the message names them: `1 of its 3 files is not on disk (./_data/filings: year=2024/part.parquet)`. `chartbook restore` puts them back beside the others. It has lost files where it has fewer than the last build here left, or than the version in your store, and none of another name: a folder that something wrote again under other names is a new version.

After you rename the output, the store has it under its old name until your next snapshot. The run stops for it all the same, and `chartbook restore` finds it, by its path or by the bytes that `chartbook.lock` has for it.

The run also stops where the store is away, since nobody can say then whether it has the output. Connect the store and try again. A folder that `CHARTBOOK_STORE`, your settings or your catalog names for new snapshots (its first store that is not read-only), and that is not there, is such a store, also on a computer that never saw it: a drive that is not mounted looks the same as a new store. So is a catalog that your settings name and that is not there. To start a new one there, make the folder, and then build: the message has the line that makes it, and `chartbook run --remake`, which builds without the store's answer, each on a line of its own:

```console
$ chartbook run
Error: acme/filings: filings_extracted is kept, and is not on disk.
Whether a snapshot holds it cannot be told. No store is at `/Volumes/team/store`, which CHARTBOOK_STORE names: its drive may not be mounted, or the name may have a slip in it.
Nothing was built. If a new store is to be there, make its folder first:
  mkdir -p /Volumes/team/store
To build without the store's answer:
  chartbook run --remake
```

An empty folder that this computer never saw a store in is taken for a new store. This computer notes a store that your catalog or your settings name. Of a store that only `CHARTBOOK_STORE` names it notes, for each project folder, that a snapshot of it went there. So a folder that is there and empty, as the place a drive is mounted at can be while the drive is away, stops the run of a project whose snapshots went there, and the message says `chartbook run --remake`. It stops no other project: a new, empty store builds at once. The note is in ChartBook's cache: where that was cleared, or in a new clone, the empty folder is taken for a new store. Another store of your catalog, which this computer never saw and which does not list this pipeline, stops nothing: a warning says that it is away.

If a `chartbook snapshot` is killed before it ends, type it again: on the same computer `chartbook restore` and `chartbook run` pass over what it left, and say so. On another computer that shares the store they wait for it, a day at most, since from there it looks like a snapshot that is still being made. All of that is where another snapshot has the output, which then comes back from that one.

Where the only snapshot that may hold a kept output has no record, nothing is passed over, on the same computer or after a day. Its record may still be arriving in a sync, or its maker's computer stopped before it wrote it. `chartbook run` stops and names the snapshot's folder, and `chartbook restore` exits 1 with the same reason, until the record comes or the store's owner clears the folder with `chartbook store gc`. Wait for the sync, or make the snapshot again on the computer that still has the output. To make the output again, type the line the message ends with, `chartbook run --remake`.

In a shallow clone, as most CI services make, git lacks the older commits, and their snapshots are not found by them. The run stops where the store has the output from such a commit. `git fetch --unshallow` gets the history, and then `chartbook restore` finds it. In GitHub Actions, give `actions/checkout` the option `fetch-depth: 0`.

## 2. Restore on a fresh clone

```bash
chartbook restore
```

`chartbook restore` puts your pipeline's missing `keep = true` outputs back on disk from your store. It takes the newest version that passes `chartbook.lock`: the locked rows, or the locked rows with newer dates after them, in the format the manifest gives now. A file whose `path` you have changed since is put back at the new one. Where the file of a newer one is missing or damaged in the store, it takes an older one that passes, and says so. Where none passes, it takes the newest and says so. An output that `chartbook.lock` does not lock, such as a model, comes back in the version made on your branch, with its scores file. After a rebase that is still your branch's version, in a colleague's clone too, as long as the clone has the commit the snapshot was made at: a clone made after the rebase does not, and gets the version of the branch you rebased on, so make a snapshot of the branch again after a rebase that others will clone. With several stores, no such output comes back while the one your catalog sends the pipeline to is away, since it may have a newer version. Where the catalog sends it to none, the newest at hand comes back, and the command says that a store that is away may have a newer one. A scores file that is there already is not written over: the command says so if it is of another version. A folder that lost some of its files gets them back where the files that are there are the ones of the version that comes back; beside the files of another version none is put, and the command says to move the folder away first, or to build. A table's picture is put back only from a snapshot of the data that is on disk; where there is none, a build draws it. Pass `--remake` to `chartbook run` only when you genuinely intend to recompute them.

```{image} ../_static/screenshots/tutorial-versions-light.png
:alt: Snapshots tab showing the snapshots in the store ready to restore by commit
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-versions-dark.png
:alt: Snapshots tab showing the snapshots in the store ready to restore by commit
:class: only-dark cb-screenshot
:align: center
```

## 3. After you switch branches

A build leaves a kept file that is there. So after `git checkout main`, the model on disk is still the one you trained on the other branch. `chartbook run` says so, and how to have this branch's version back:

```console
$ chartbook run
Built acme/filings.
Warning: model/forecaster is kept, and what is on disk is the version of 8d57e11, a commit of another branch.
To have the version of 618a624 back, delete ./_data/forecaster.pt, then:
  chartbook restore
```

If the model's scores file is the other branch's too, it is named beside the model: delete both. Where only the scores are, that file alone is named, and nothing is refused for it. Until the model is this branch's, `chartbook snapshot` makes no snapshot, since it would say that this branch made the other one's model. Where the model is meant to be this branch's too, `chartbook snapshot --as-is` takes it. A model that came with its branch's work is taken with nothing said: after you merge or squash the branch, or cherry-pick the commit. It goes the other way too: go from `main` to a branch that is ahead, and `main`'s older model is said to be there. A branch that renamed the output is told the same, since the other branch's model is at the same path. ChartBook can only tell where both branches have a snapshot of theirs, so make one before you switch.

## 4. Tell your build tool

`chartbook restore` puts the file back, but your build tool decides whether to make it again. In `doit`, give the costly task its target and `uptodate`, and no `file_dep`. It then runs only when the file is missing:

```python
def task_extract_filings():
    return {
        "actions": ["python src/extract_filings.py"],
        "targets": ["_data/filings_extracted.parquet"],
        "uptodate": [True],
    }
```

So nothing makes it again when its inputs change. If the asset names them in `depends_on`, `chartbook lock outputs` and `chartbook snapshot` tell you when one changed and the kept output did not. To make it again, delete its file and run `chartbook run --remake`.

For everything else about `keep`, see {doc}`../reference/configuration`.
