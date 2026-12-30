# Quickstart

> "I have a script that writes a dataset and a chart. I want them documented and findable, without changing how I build them."

Add three small files (`chartbook.toml`, `README.md`, and `.gitignore`) beside your scripts. Your build tool stays as it is.

**Prerequisites:** Python 3.10+, `git`, and [uv](https://docs.astral.sh/uv/). Without uv, [pipx](https://pipx.pypa.io/) and `pip` work too.

```{raw} html
<div class="cb-video-wrap">
  <video autoplay loop muted playsinline controls aria-label="Terminal recording: chartbook run, commit, chartbook snapshot, and chartbook ls on a minimal pipeline">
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

Then make a folder with its own environment. (To use a folder of your own instead, go to {ref}`own-folder`.)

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

`chartbook.toml`:

```toml
[project]
name = "My Pipeline"
description = "A demo pipeline: two random walks and a chart of them"

[scripts]
build = "python src/build_chart.py"

[dataframes.walks]
name = "Random Walks"
description = "Two simulated random walk series"
sources = ["Simulated"]
path = "./_data/walks.parquet"
date_col = "date"
docs = "365 daily observations of two cumulative-sum series."

[charts.random_walks]
name = "Two Random Walks"
description = "Cumulative sums of daily standard-normal draws"
depends_on = ["dataframe/walks"]
path = "./_output/random_walks.png"
docs = "Both series are pure noise. Any pattern you see is your brain's doing."
```

Add `README.md` (your pipeline's home page in the catalog) and `.gitignore`:

`README.md`:

```markdown
# My Pipeline

Two random walks, and a chart of them.
```

`.gitignore`:

```text
# What the pipeline makes, and its environment: git keeps the code, the store keeps the data
.venv/
_data/
_output/
docs/
```

## 3. Write your build script

Keep using Python, R, Stata, SQL, or a Makefile. Here is a small Python script that asks ChartBook where `walks` lives instead of hardcoding a path:

`src/build_chart.py`:

```python
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from chartbook import data

rng = np.random.default_rng(seed=42)
df = pd.DataFrame({
    "date": pd.date_range("2024-01-01", periods=365, freq="D"),
    "walk_a": rng.standard_normal(365).cumsum() + 100,
    "walk_b": rng.standard_normal(365).cumsum() + 100,
})
df.to_parquet(data.path("walks"))  # chartbook.toml says where "walks" goes

Path("_output").mkdir(parents=True, exist_ok=True)
fig, ax = plt.subplots(figsize=(8, 4.5))
ax.plot(df["date"], df["walk_a"], label="walk_a")
ax.plot(df["date"], df["walk_b"], label="walk_b")
ax.set_title("Two Random Walks")
ax.legend()
fig.tight_layout()
fig.savefig("_output/random_walks.png", dpi=150)
plt.close(fig)
```

## 4. Run, commit, and snapshot

Run the build:

```bash
chartbook run
```

The first time you run a new folder, ChartBook asks once whether you trust it (type `y`). Then it runs `python src/build_chart.py` and checks that `_data/walks.parquet` and `_output/random_walks.png` were created:

```text
my_pipeline: build
Locked 1 output in chartbook.lock: walks (365 rows, through 2024-12-30)
Built my_pipeline.
For other pipelines to read it, commit, then:
  chartbook snapshot
```

`chartbook.lock` is new. It holds a fingerprint of `walks`, never the data, so that anyone who builds this project later can check that they got the same rows.

Commit your code and the lockfile, and take a snapshot:

```bash
git add -A
git commit -m "First pipeline"
chartbook snapshot
```

```text
Snapshot made: my_pipeline at b99c7e7
  2 assets; 6 files, 110.5 KB
There was no store at ~/.chartbook/store, so a new one was made there.
To see it in your catalog:
  chartbook catalog open
No catalog yet, to show it in.
Create one over your store at ~/.chartbook/store? [Y/n]:
```

Press **Enter** to create your local catalog over your store (the folder at `~/.chartbook/store` where ChartBook saves snapshots).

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

## The everyday commands

Seven commands handle almost everything you do day to day:

| You type | It does |
|---|---|
| `chartbook init` | Once: starts a project from the template, in a new folder |
| `chartbook run` | Builds this pipeline: locks inputs and outputs, runs its build script, and checks declared assets |
| `chartbook lock inputs` | Locks unlocked upstream dependencies in `chartbook.lock` (`--update` moves existing locks forward) |
| `chartbook lock outputs` | Updates or clears this pipeline's own output data hashes in `chartbook.lock` |
| `chartbook snapshot` | Puts that build in your store, labelled with its commit, where other pipelines read it and the catalog shows it. Commit first |
| `chartbook catalog open` | Opens the catalog in your browser: every snapshot in your stores |
| `chartbook install agents` | Once per project: teaches your coding agent ChartBook |

:::{tip} Want a full project template?
If you want a ready-made project with `uv`, `uv run doit`, example notebooks, and pre-wired data sources, run `chartbook init`.
:::

(own-folder)=
## A folder you have already

You need no template and no new layout. For a folder with two scripts, a parquet file, a chart and a notebook, activate the environment that the scripts run in, and write this `chartbook.toml` beside them:

```toml
[project]
name = "Oil Prices"

[scripts]
build = "python clean.py && python plot.py"

[dataframes.prices]
path = "prices.parquet"
date_col = "Date"

[charts.oil]
name = "Oil Prices"
path = "oil chart.png"
depends_on = ["dataframe/prices"]

[notebooks.explore]
path = "explore.ipynb"
```

- `build` is what you type today to make everything, on one line. The scripts stay as they are.
- `path` is where each file is now, from this folder. A name with a space is fine.
- `depends_on` says which data the chart is drawn from. The catalog shows it on both pages.
- A notebook is shown as you saved it. The build does not run it.

Add a `README.md` if there is none, and a `.gitignore` with `.venv/`, `docs/` and whatever the build makes that you do not keep in git. Then go on with step 4 above. Leave out what you do not want to show yet: one dataframe or one chart is enough to begin with.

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

- {doc}`guide/catalogs-and-data` — share a store with your team, and clean up old snapshots
- {doc}`guide/find-your-work` — organize a pipeline's charts, datasets, and docs
- {doc}`guide/depending-on-pipelines` — read another project's data at a pinned version, and check that a fresh pull of your own data is the same
- {doc}`guide/agents` — teach Claude Code, Cursor, or other agents to use your catalog
- {doc}`guide/numbers-in-a-paper` — check every number in your prose and LaTeX against the build
- {doc}`tutorials/explore-a-catalog` — tour the four example pipelines end to end
