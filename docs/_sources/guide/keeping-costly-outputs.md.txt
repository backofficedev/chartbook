# Protect Costly Outputs

> "An LLM run over ten years of filings cost \$400. An agent cleaned the folder and started it again."

Some outputs are too expensive to make again by accident: a paid LLM run, a long simulation, a trained model. Mark one with `keep = true`, and ChartBook keeps every version of it and stops before a build would make it again.

## 1. Mark the asset `keep = true`

```toml
[dataframes.filings_extracted]
name = "Extracted 10-K Filings"
path = "./_data/filings_extracted.parquet"
keep = true
```

Two things follow.

**Every version stays in your store.** `chartbook store gc` never clears one, also after you rename the asset or take it out of `chartbook.toml`. To let old versions go, take `keep` out of its entry, commit, and make a snapshot.

**A run stops where the output is missing.** Say that someone cleaned `_data/`, or cloned the project fresh. Nothing is made again until you choose:

```console
$ chartbook run
Error: acme/filings: filings_extracted is kept, and is not on disk (./_data/filings_extracted.parquet).
The store has its version from 630dfac, made 2026-12-13 16:38 UTC.
Nothing was built. To put it back:
  chartbook restore
To make it again, which the build does:
  chartbook run --remake
```

A folder that has lost some of its files stops the run the same way, and the message names them. So does a store that is away (a drive that is not mounted, say), since nobody can tell then whether it has the output: connect it and try again ({ref}`store-away`).

On GitHub Actions, give `actions/checkout` the option `fetch-depth: 0`. A shallow clone lacks the older commits, and so cannot find their snapshots.

## 2. Restore on a fresh clone

```bash
chartbook restore
```

This puts each missing `keep = true` output back on disk from your store, in the newest version that passes `chartbook.lock`. An output that the lockfile does not lock, such as a model, comes back in the version made on your branch. It writes over nothing that is there ({ref}`what it picks, case by case <config-keep>`).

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

Until you do, `chartbook snapshot` makes no snapshot, since it would say that this branch made the other one's model. Where the model is meant to be this branch's too, `chartbook snapshot --as-is` takes it. A model that came with its branch's work, by a merge or a cherry-pick, is taken with nothing said.

ChartBook can only tell where both branches have a snapshot of theirs, so make one before you switch.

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

For every case of `keep` and `chartbook restore`, see {ref}`config-keep`.
