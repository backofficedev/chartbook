# Upgrading to 0.8.0

ChartBook 0.8.0 locks what your project makes as well as what it reads, and gives every store an owner. Stores from 0.7 work as they are, and `chartbook.toml` keeps its format. Coming from 0.6 or earlier, do {doc}`upgrading-to-0.7.0` first.

## Once in each project

Install 0.8.0 in the project's environment (`uv add "chartbook==0.8.0"`, or `pip install "chartbook==0.8.0"`), build, and commit:

```bash
chartbook run
chartbook lock inputs
git add chartbook.lock chartbook.toml
git commit -m "Move to ChartBook 0.8"
chartbook snapshot
```

- `chartbook run` writes `chartbook.lock` in the new format, adds the hashes of your dataframes to it, and tells each store you read from that this project uses it.
- `chartbook lock inputs` moves no pin unless you say yes. If your `chartbook.toml` has a `requires_chartbook` line, it raises it, so that an older ChartBook says to upgrade and does not stumble on the lockfile.
- Everyone who works on the project needs 0.8.0 from then on, since 0.7 cannot read the new lockfile. If the `chartbook` you type is not the one in the project's environment (one installed with `uv tool`, say), upgrade both.

If a build takes hours, or the project has no build script, lock what is on disk instead of running it. This tells the stores too:

```bash
chartbook lock inputs
chartbook lock outputs --as-is
git add chartbook.lock chartbook.toml
git commit -m "Move to ChartBook 0.8"
chartbook snapshot --as-is
```

If you ran `chartbook install agents` in the project, run it again, so that your agent learns the new commands. A project made by `chartbook init` also has its own copy of the Claude skill: `chartbook install claude-skill --project` brings that one up to date. Commit what they change.

## Once for each store

After your projects have run once, take the stores that are yours:

```bash
chartbook store info
chartbook store own default
chartbook store gc
```

The first lists your stores, and who owns each. The second takes the one named `default`: use the name from the list. The third shows what can go, and asks. With only one store, `chartbook store own` needs no name. A store made before 0.8.0 has no owner, and `gc` skips it until someone takes it. Do not skip the first part: `gc` keeps what the store's notes say is in use, and a project that you have not moved to 0.8.0 may have no note yet.

`store own` may list old notes it could not change, because their projects are not on this computer or have no `chartbook.lock` there, and ask to remove them. Answer no if any of them may still be in use. Until they are removed, they keep their snapshots.

Everyone who uses a shared store should upgrade, and run their own projects once, before its owner's first gc. ChartBook 0.7 knows nothing of owners, and its `store gc` stops at the new notes: do not remove a note because it says so.

A mistake can be put back with `chartbook store gc --undo` for 30 days. See {ref}`clean-up-stores`.

## Commands that changed

Look for these in your scripts, CI and READMEs:

| Before | Now |
|---|---|
| `chartbook pin` | `chartbook lock inputs` |
| `chartbook pin --update` | `chartbook lock inputs --update` |
| `chartbook pin --check` | `chartbook lock --check` |
| `chartbook store gc --store NAME` | `chartbook store gc`: one gc for all your stores |
| `chartbook store gc --forget-missing`, `--forget-note` | `chartbook store forget EMAIL [PROJECT]` |

## What you may notice

- **CI that runs `chartbook run --frozen` fails until the outputs are locked.** Commit the new `chartbook.lock` first.
- **`chartbook snapshot` stops when your data no longer matches the lockfile.** If you meant the change, run `chartbook lock outputs`, commit `chartbook.lock`, and snapshot again. Newer rows alone are not a mismatch where the dataframe has a `date_col`.
- **A project that should not lock its outputs** sets `lock_outputs = false` under `[project]`, and runs `chartbook lock outputs --clear` if some are locked already.
- **`chartbook.plotting` is removed.** Projects that called `chartbook.plotting.line(...)` should generate `.html`, `.png`, `.svg`, or `.pdf` files directly with `plotly`, `matplotlib`, or any other plotting library and declare `path` (and optional `preview_path` for LaTeX) in `[charts.<name>]`.
- **ChartBook no longer brings `plotly`, `matplotlib`, `kaleido`, `fredapi` or `pandas-datareader` with it.** A project that imports one of them and does not list it stops with `ModuleNotFoundError` in a fresh environment: add it to the project's own `pyproject.toml` or `requirements.txt` (`uv add plotly`).

See {doc}`guide/depending-on-pipelines` for how output locks work, and {doc}`changelog` for everything else.
