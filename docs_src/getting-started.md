# Quickstart

> "I have a script that writes a dataset and a chart. I want them documented and findable, without changing how I build them."

Add three small files (`chartbook.toml`, `README.md`, and `.gitignore`) beside your scripts. Your build tool stays as it is.

**Prerequisites:** Python 3.10+, `git`, and [uv](https://docs.astral.sh/uv/). Without uv, [pipx](https://pipx.pypa.io/) and `pip` work too.

```{raw} html
<div class="cb-video-wrap">
  <video loop muted playsinline controls preload="none" poster="_static/tapes/quickstart-poster.png" aria-label="Terminal recording: chartbook run, commit, chartbook snapshot, and chartbook ls on a minimal pipeline">
    <source src="_static/tapes/quickstart.webm" type="video/webm">
    <source src="_static/tapes/quickstart.mp4" type="video/mp4">
  </video>
</div>
```

## 1. Install ChartBook and create a folder

Install the `chartbook` command once. Every project on your computer uses it:

```bash
uv tool install chartbook-cli
```

Without uv: `pipx install chartbook-cli`, or `pip install chartbook-cli` in the conda environment you work in.

Later, `uv tool upgrade chartbook-cli` brings a newer one. `chartbook` tells you when there is one, at most once a day, with the line that upgrades yours ({ref}`how it knows, and how to turn it off <update-notice>`).

Then make a folder with its own environment. (To use a folder of your own instead, go to {doc}`guide/convert-a-project`.)

::::{tab-set}
:sync-group: shell

:::{tab-item} macOS / Linux
:sync: bash
```bash
mkdir -p my-pipeline/src
cd my-pipeline
git init
uv venv --python 3.13
source .venv/bin/activate
uv pip install chartbook pandas pyarrow matplotlib
```
:::

:::{tab-item} Windows PowerShell
:sync: powershell
```powershell
mkdir my-pipeline\src
cd my-pipeline
git init
uv venv --python 3.13
.venv\Scripts\Activate.ps1
uv pip install chartbook pandas pyarrow matplotlib
```
:::

:::{tab-item} pip, without uv
:sync: pip
```bash
mkdir -p my-pipeline/src
cd my-pipeline
git init
python3 -m venv .venv
source .venv/bin/activate
pip install chartbook pandas pyarrow matplotlib
```

In PowerShell on Windows, make it with `python -m venv .venv` and activate it with `.venv\Scripts\Activate.ps1`.
:::

::::

On Windows, other shells activate it with another line: Git Bash with `source .venv/Scripts/activate`, and cmd with `.venv\Scripts\activate.bat`. If PowerShell says that running scripts is disabled on this system, type `Set-ExecutionPolicy -Scope Process RemoteSigned` first, which holds for that window alone.

Keep this environment active for the steps below. The last line is for this page's build script. `chartbook` there is a small package that lets a script read and place data by name. pandas, pyarrow (which pandas writes parquet with) and matplotlib are the script's own choice, at any version you like.

To have everything in one environment instead, install `chartbook-cli` there in place of `chartbook`.

## 2. Declare what your pipeline builds

Add `chartbook.toml` to tell ChartBook **how to run your build** and **what it produces**:

```{literalinclude} _examples/quickstart/chartbook.toml
:language: toml
:caption: "`chartbook.toml`"
```

Add `README.md` (your pipeline's home page in the catalog) and `.gitignore`:

```{literalinclude} _examples/quickstart/README.md
:language: markdown
:caption: "`README.md`"
```

```{literalinclude} _examples/quickstart/.gitignore
:language: text
:caption: "`.gitignore`"
```

## 3. Write your build script

Keep using Python, R, Stata, SQL, or a Makefile. Here is a small Python script that asks ChartBook where `walks` lives instead of hardcoding a path:

```{literalinclude} _examples/quickstart/src/build_chart.py
:language: python
:caption: "`src/build_chart.py`"
:emphasize-lines: 15
```

## 4. Run, commit, and snapshot

The first time you run a new folder, ChartBook asks once whether you trust it (type `y`). Then it runs `python src/build_chart.py`, and checks that `_data/walks.parquet` and `_output/random_walks.png` were created:

```console
$ chartbook run
my_pipeline: build
Locked 1 output in chartbook.lock: walks (365 rows, through 2024-12-30)
Built my_pipeline.
Commit, then put it in your catalog, where other projects can read it too:
  chartbook snapshot
```

`chartbook.lock` is new. It holds a fingerprint of `walks`, never the data, so that anyone who builds this project later can check that they got the same rows.

Commit your code and the lockfile:

```bash
git add -A
git commit -m "First pipeline"
```

Then take a snapshot. At the question, press **Enter**:

```console
$ chartbook snapshot
Snapshot made: my_pipeline at b99c7e7
  2 assets; 6 files, 110.7 KB
There was no store at ~/.chartbook/store, so a new one was made there.
You have no catalog yet, the site that shows your snapshots.
Make one for your store at ~/.chartbook/store? [Y/n]:
Made ~/.chartbook/catalog.toml.
To see it in your catalog:
  chartbook catalog open
```

A snapshot is a copy of what the build made. It goes to your *store*, the folder `~/.chartbook/store`, and your *catalog* is the site that shows what is in it.

## 5. Open your catalog

```bash
chartbook catalog open
```

The first time, it asks whether to build the catalog's site. Press **Enter**. ChartBook builds the site and opens it in your browser.

```{image} _static/screenshots/quickstart-site-light.png
:alt: The catalog's home page, with the new pipeline, its chart, and what was worked on lately
:class: only-light cb-screenshot
:align: center
```

```{image} _static/screenshots/quickstart-site-dark.png
:alt: The catalog's home page, with the new pipeline, its chart, and what was worked on lately
:class: only-dark cb-screenshot
:align: center
```

Each chart page renders the figure beside its description and upstream lineage; each dataframe page shows its schema, row count, date span, and data glimpse:

```{image} _static/screenshots/quickstart-chart-light.png
:alt: A chart page showing the Two Random Walks plot and its upstream dataframe dependency
:class: only-light cb-screenshot
:align: center
```

```{image} _static/screenshots/quickstart-chart-dark.png
:alt: A chart page showing the Two Random Walks plot and its upstream dataframe dependency
:class: only-dark cb-screenshot
:align: center
```

```{image} _static/screenshots/quickstart-dataframe-light.png
:alt: A dataframe page showing its schema, row count, date span, and preview rows
:class: only-light cb-screenshot
:align: center
```

```{image} _static/screenshots/quickstart-dataframe-dark.png
:alt: A dataframe page showing its schema, row count, date span, and preview rows
:class: only-dark cb-screenshot
:align: center
```

## When you change something

Edit the code, then build again with `chartbook run`. If your data has changed, `chartbook run` says that it differs from `chartbook.lock`, and a snapshot is refused until you say that you meant it, with `chartbook lock outputs --update`:

```bash
chartbook run
chartbook lock outputs --update
git commit -am "What changed"
chartbook snapshot
```

Leave the second line out if the data should not have changed, and find out why it did.

`chartbook run --check` lists what `chartbook.toml` could still say. Errors have to be fixed. What it calls recommended is for your readers, and can wait.

## Let ChartBook draw a chart

A chart of lines or bars over the columns of a dataset needs no script. Add this to `chartbook.toml`, and type `chartbook run` once more:

```toml
[charts.both_walks]
name = "Two Random Walks, drawn by ChartBook"
data = "dataframe/walks"
y = ["walk_a", "walk_b"]
```

On the site (`chartbook docs build`, then `chartbook docs open`), the chart can be zoomed, and a click on a point gives its address. Type that in a note, and ChartBook checks the number: `[100.3](cb:chart/both_walks#walk_a/2024-01-01)`. For a LaTeX paper, `\cbfigure{both_walks}` prints it with its caption and sources. {ref}`Bars, a second axis, a log axis, a formula and shaded recessions <config-text-charts>` take a line each.

Keep a script, as in step 3, for any other kind of chart, such as a scatter or a histogram. Numbers that have yet to be computed, such as a change from a year earlier, are a column for your script to write. The chart of that column can be five lines again.

## The everyday commands

Three commands for every day, and three for now and then:

:::{div} cb-commands
| You type | It does |
|---|---|
| `chartbook run` | Builds this project with your own build command, and checks that it made everything you declared |
| `chartbook snapshot` | After a commit: keeps a copy of what was built, where your other projects and the catalog find it |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook lock inputs --update` | Moves this project to newer data of the projects it reads |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |
:::

:::{admonition} Want a full project template?
:class: tip

If you want a ready-made project with `uv`, `uv run doit`, example notebooks, and pre-wired data sources, run `chartbook init`.
:::

(own-folder)=
## A folder you have already

You need no template and no new layout. A folder with scripts of your own takes one file beside them, `chartbook.toml`, which says what you type to build it and which files that makes. {doc}`guide/convert-a-project` goes through it in five minutes.

(on-github)=
## When you put it on GitHub

A pipeline's ID is the name that `data.load()` and the catalog know it by. Here it is `my_pipeline`, after the folder. Once git has an `origin` remote it is `you/my_pipeline`, after the repository, and your stores then hold two pipelines, one under each name.

So add the remote before your first snapshot. Or, to keep the name it has, write it down in `chartbook.toml`:

```toml
[project]
id = "my_pipeline"
```

`chartbook run` and `chartbook snapshot` say so when the ID has changed.

## Pick your use case

- {doc}`guide/convert-a-project` — bring in a project you already have, without rewriting it
- {doc}`guide/starting-a-project` — start a new one from the template, set up for your coding agent
- {doc}`guide/find-your-work` — search and list everything your projects have made
- {doc}`guide/depending-on-pipelines` — read another project's data at a pinned version, and check that a fresh pull of your own data is the same
- {doc}`guide/catalogs-and-data` — share a folder of results with your co-authors, and keep snapshots of your own beside theirs
- {doc}`guide/agents` — teach Claude Code, Cursor, or other agents to use your catalog
- {doc}`guide/numbers-in-a-paper` — check every number in your prose and LaTeX against the build
- {doc}`tutorials/explore-a-catalog` — build three small projects that read each other, and break a number in the last one
