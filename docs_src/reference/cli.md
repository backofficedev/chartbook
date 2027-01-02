# CLI Reference

Every command in the `chartbook` CLI, generated from the commands themselves.

Each takes `--json`, for a script or an agent: {doc}`json`.

Type a command in the project's folder or in any folder inside it. In one inside, the command finds the project above and says which: `Using the project in .., found above the current folder.` A path that you type is from the folder you are in, also an output folder: `chartbook docs build ../site` in `src/` writes `site/` in the project. With `--project-dir FOLDER` it is that folder and no other, and an output folder is inside it. (`chartbook path` alone looks above the folder that `--project-dir` names.)

## The everyday commands

| You type | It does |
|---|---|
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook run` | Builds this pipeline: locks inputs and outputs, runs its build script, and checks declared assets |
| `chartbook lock inputs` | Locks unlocked upstream dependencies in `chartbook.lock` (`--update` moves existing locks forward) |
| `chartbook lock outputs` | Updates or clears this pipeline's own output data hashes in `chartbook.lock` |
| `chartbook snapshot` | Puts that build in your store, labelled with its commit, where other pipelines read it and the catalog shows it. Commit first |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |

## All commands

| Command | Why you use it |
|---|---|
| `chartbook add` | Declare a dependency on another pipeline by ID and pin its newest snapshot. |
| `chartbook audit` | Trace what a claim, table, or asset rests on, check review policies, or see `--impact`. Exits 1 where it prints `FAILED`. |
| `chartbook catalog` | Build, open, initialize, or manage the catalog over your stores. |
| `chartbook charts` | Draw the charts written as text (`charts draw`, with `--style` to try other colours; `chartbook run` does it after the build), or print one point (`charts get chart/yields#dgs10/2026-12-31`). |
| `chartbook claims` | Inspect, read, write, and check declared claims and `\cbcheck` citations in LaTeX. `claims unlinked` lists the numbers typed without a link beside a cited value. |
| `chartbook config` | Show or set the default catalog path for data loading. |
| `chartbook create-data-glimpses` | Generate summary glimpses for declared dataframes. |
| `chartbook data` | Look up dataset paths or docs from the catalog. |
| `chartbook docs` | Build or open this pipeline's documentation site (catalogs use `chartbook catalog build` / `open`). |
| `chartbook export` | Export a pipeline's values and exhibits (e.g., `export tex` for LaTeX papers). |
| `chartbook get-docs` | Print the page of a cataloged asset, which begins with its name, ID and snapshot (of a chart written as text, its dataframe and each line's formula and unit too), or a pipeline's README, without loading data. |
| `chartbook index` | Say what changed between two builds of a site, from the `index.json` each writes (`index diff`). |
| `chartbook init` | Scaffold a new project from the cookiecutter template. |
| `chartbook install` | Install coding-agent skills and instructions (`install agents`, `install claude-skill`). |
| `chartbook lineage` | Show every upstream snapshot and commit this pipeline depends on. |
| `chartbook link` | Temporarily read a dependency's local working folder while developing two pipelines together. |
| `chartbook lock` | Lock, check, update, or clear upstream `inputs` and own `outputs` in `chartbook.lock`. |
| `chartbook ls` | List the pipelines in your stores and every asset of each, or one kind of every pipeline (`ls dataframes`, `ls claims`, and so for each kind; in a project, its own first), or a pipeline's versions, or the stores. |
| `chartbook path` | Print the on-disk path of an asset in this pipeline or a pinned dependency. |
| `chartbook publish` | Stage a pipeline's publishable files into an output directory. |
| `chartbook restore` | Put missing `keep = true` outputs, the files that a kept folder has lost, or the outputs you name, back on disk from this pipeline's snapshots: the newest version that passes `chartbook.lock`, else the newest. |
| `chartbook review` | List what is left to review (`review ls`), record a review of how an asset is made or of what is written (`review add ASSET --scope method --verdict approved`), and go through the list one at a time (`review add`). |
| `chartbook run` | Lock inputs and outputs, run the build script, and fail where a declared output is not there or a dataframe cannot be read (add `--check` for strict checks). |
| `chartbook search` | Search the assets, write-ups and pipelines of your catalog, by type, pipeline and tag too. Words are found in any order, each from its beginning. |
| `chartbook snapshot` | Freeze a committed build in your store for downstream pipelines and the catalog. |
| `chartbook store` | Add, list, inspect, take (`store own`), or clean up (`store gc`, `store forget`) stores, move a pipeline from one to another (`store move`), or send its snapshots to someone (`store export`, `store import`). |
| `chartbook tables` | Inspect, read, or write structured data for declared tables. |
| `chartbook trust` | Mark a pipeline folder, and its git worktrees, as trusted so its build scripts can run as yours. |
| `chartbook upgrade` | Preview or rewrite a 0.6 / v1 `chartbook.toml` in current grammar. ChartBook itself: `uv tool upgrade chartbook-cli` ({ref}`more <update-notice>`). |

```{click} chartbook.cli:main
:prog: chartbook
:nested: full
```
