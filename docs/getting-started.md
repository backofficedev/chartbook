# Quickstart

> "I have a script that writes a dataset and a chart. I want them documented and findable, without changing how I build them."

Add three small files (`chartbook.toml`, `README.md`, and `.gitignore`) beside your scripts. Your build tool stays as it is.

**Prerequisites:** Python 3.10+, `git`, and [uv](https://docs.astral.sh/uv/). Plain `pip` works too.

```{raw} html
<div class="cb-video-wrap">
  <video autoplay loop muted playsinline controls aria-label="Terminal recording: chartbook run, commit, chartbook snapshot, and chartbook ls on a minimal pipeline">
    <source src="_static/tapes/quickstart.webm" type="video/webm">
    <source src="_static/tapes/quickstart.mp4" type="video/mp4">
  </video>
</div>
```

## 1. Create a folder and install ChartBook

::::{tab-set}
:sync-group: shell

:::{tab-item} macOS / Linux
:sync: bash
```bash
mkdir -p my-pipeline/src
cd my-pipeline
git init
uv venv
source .venv/bin/activate
uv pip install chartbook matplotlib
```
:::

:::{tab-item} Windows PowerShell
:sync: powershell
```powershell
mkdir my-pipeline\src
cd my-pipeline
git init
uv venv
.venv\Scripts\Activate.ps1
uv pip install chartbook matplotlib
```
:::

:::{tab-item} pip, without uv
:sync: pip
```bash
mkdir -p my-pipeline/src
cd my-pipeline
git init
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install chartbook matplotlib
```
:::

::::

Keep this environment active for the steps below. matplotlib draws this page's chart: ChartBook brings no plotting library, so install the one your scripts use.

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
Locked 1 output(s) in chartbook.lock:
  walks: 365 rows, through 2024-12-30
Commit chartbook.lock so others can verify their pulls.
Ran build in 1 pipeline(s).
my_pipeline: built.
  For other pipelines and the catalog: commit, then `chartbook snapshot`.
```

`chartbook.lock` is new. It holds a fingerprint of `walks`, never the data, so that anyone who builds this project later can check that they got the same rows.

Commit your code and the lockfile, and take a snapshot:

```bash
git add -A
git commit -m "First pipeline"
chartbook snapshot
```

```text
my_pipeline at b99c7e7: 2 asset(s) in the store
Snapshot made: 6 files, 54.3 KB.
A pipeline that depends on this one gets it with `chartbook lock inputs --update`.
No catalog yet, to show it in.
Create one over your store at /Users/you/.chartbook/store? [Y/n]:
```

Press **Enter** to create your local catalog over your store (the folder at `~/.chartbook/store` where ChartBook saves snapshots).

## 5. Open your catalog

```bash
chartbook catalog open
```

The first time, it asks whether to build the catalog's site. Press **Enter**. ChartBook builds the site and opens it in your browser.

```{image} _static/screenshots/quickstart-site-light.png
:alt: The catalog site showing the pipeline README, charts, and dataframes in the sidebar
:class: only-light cb-screenshot
:align: center
```

```{image} _static/screenshots/quickstart-site-dark.png
:alt: The catalog site showing the pipeline README, charts, and dataframes in the sidebar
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

## Pick your use case

- {doc}`guide/catalogs-and-data` — share a store with your team, and clean up old snapshots
- {doc}`guide/find-your-work` — organize a pipeline's charts, datasets, and docs
- {doc}`guide/depending-on-pipelines` — read another project's data at a pinned version, and check that a fresh pull of your own data is the same
- {doc}`guide/agents` — teach Claude Code, Cursor, or other agents to use your catalog
- {doc}`guide/numbers-in-a-paper` — check every number in your prose and LaTeX against the build
- {doc}`tutorials/explore-a-catalog` — tour the four example pipelines end to end
