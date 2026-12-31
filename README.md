# ChartBook

**Package management for data science projects.**

[![PyPI - Version](https://img.shields.io/pypi/v/chartbook?logo=pypi)](https://pypi.org/project/chartbook)
[![PyPI - Python Version](https://img.shields.io/pypi/pyversions/chartbook?logo=python)](https://pypi.org/project/chartbook)
[![GitHub Stars](https://img.shields.io/github/stars/backofficedev/chartbook?style=flat&logo=github)](https://github.com/backofficedev/chartbook)
[![Documentation](https://img.shields.io/badge/docs-backofficedev.github.io%2Fchartbook-blue)](https://backofficedev.github.io/chartbook/)

Coding agents make analysis cheap to produce and hard to trust. A chart appears, but which data made it, which version of that data, and could anyone make it again? Across dozens of projects those questions pile up, and every agent session starts without knowing what the last one built.

ChartBook treats each project like a package. A project declares what it makes (datasets, charts, models) and what it depends on. `chartbook snapshot` freezes a committed build, and `chartbook.lock` records the upstream snapshots it reads (`inputs`) and the hashes of its own dataframes (`outputs`), so anyone who clones the repo can check their data without a shared store. Your code and your build tool stay as they are: Python, R, Stata, SQL, a Makefile.

```bash
uv tool install chartbook-cli
```

That is the `chartbook` command, installed once for every project (without uv: `pipx install chartbook-cli`). A project whose scripts load data by name also adds the small `chartbook` package to its own environment (`uv add chartbook`, or `pip install chartbook`), which leaves the versions of polars, pandas and the rest to the project.

## What it lets you do

- **Depend:** read another project's dataset by name with `data.load("us_treasury_curve:repo_public")`, pinned by content hash. Nothing moves until you run `chartbook lock inputs --update`.
- **Verify:** `chartbook.lock` also holds hashes of this pipeline's own dataframes, never the data itself, so anyone who clones the repo and pulls the same licensed data can check that the rows match with `chartbook lock --check`. No shared store is needed.
- **Reproduce:** every snapshot records its commit and the exact upstream versions it was pinned to, so a rebuild starts from the same code and the same upstream data.
- **Trace:** `chartbook lineage` follows a pipeline's pins back through every upstream snapshot, commit and hash, and the catalog shows which dataset each chart and model came from. Your projects become one knowledge graph of what was made from what.
- **Check:** a number in a note or a paper is linked to the value it came from, `[4.26%](cb:claim/curve_slope#ten_year)` in Markdown or `\cbcheck` in LaTeX. After a data refresh, `chartbook run --check` names every number that is no longer the stored one, by file and line, and `chartbook audit` shows what each claim rests on, who reviewed it, and whether that review still stands.
- **Find:** one catalog covers every project, asset and version in your stores, with schemas and docs.
- **Expose:** `chartbook install agents` teaches your coding agents to use the catalog: a skill for Claude Code, and an `AGENTS.md` section for Cursor, Codex and others. They search it, read the docs and load data by name instead of guessing paths.
- **Unify:** every project uses the same small manifest and looks the same in the catalog. There is nothing you have to design per project.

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

## Minimal by design: a pipeline in three files

A pipeline is just a git folder with a `chartbook.toml` manifest, your code, and a `README.md`. The [5-Minute Quickstart](https://backofficedev.github.io/chartbook/getting-started.html) walks through this example.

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

`src/build_chart.py`, which uses pandas and matplotlib (in an environment you have activated: `uv pip install chartbook pandas pyarrow matplotlib`):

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

Add a `README.md`, and a `.gitignore` that lists `.venv/`, `docs/`, `_data/` and `_output/`. If the folder is not in git yet, type `git init` first. Then run it, commit, snapshot, and browse:

```bash
chartbook run
git add -A
git commit -m "First pipeline"
chartbook snapshot
chartbook catalog open
```

Any other pipeline—or any coding agent—can now load that dataset by name, pinned to those exact bytes:

```python
from chartbook import data

walks = data.load("my_pipeline:walks").collect()  # a polars DataFrame; add .to_pandas() for pandas
```

## One catalog for your team and your agents

| Question | Your team, in the browser | Your agents, in the terminal |
|---|---|---|
| **What exists?** | Catalog home page & search | `chartbook ls --json` or `llms.txt` |
| **What is it?** | Dataset or chart page | `chartbook get-docs us_treasury_curve:repo_public` |
| **How do I use it?** | Copy-paste snippet on the page | `data.load("us_treasury_curve:repo_public")` or `chartbook path` |
| **Can I trust it?** | Provenance table & Snapshots tab | `chartbook lineage --json` & `chartbook.lock` |

## Documentation

Full documentation is at [backofficedev.github.io/chartbook](https://backofficedev.github.io/chartbook).

- [Quickstart](https://backofficedev.github.io/chartbook/getting-started.html) — build, snapshot, and browse your first pipeline in 5 minutes
- [Bring a Project You Already Have](https://backofficedev.github.io/chartbook/guide/convert-a-project.html) — one file beside the scripts you have, and nothing rewritten
- [Start a New Project From the Template](https://backofficedev.github.io/chartbook/guide/starting-a-project.html) — set up for you and your coding agent
- [Let Your Agent Use It](https://backofficedev.github.io/chartbook/guide/agents.html) — how a coding agent finds and reads what your projects made
- [Use Another Project's Data](https://backofficedev.github.io/chartbook/guide/depending-on-pipelines.html) — snapshots, pins, and `chartbook.lock`
- [Share With Your Co-authors](https://backofficedev.github.io/chartbook/guide/catalogs-and-data.html) — read a store somebody shared, write to your own, and clean up old snapshots
- [Keep the Numbers in Your Paper True](https://backofficedev.github.io/chartbook/guide/numbers-in-a-paper.html) — claims and table cells, checked against the build after every data refresh
- [Audit What a Result Rests On](https://backofficedev.github.io/chartbook/guide/audit-a-result.html) — what a number rests on, and who reviewed it
- [Upgrading to 0.9.0](https://backofficedev.github.io/chartbook/upgrading-to-0.9.0.html) — two packages: what to do once on your computer and in each project
- [Tutorial: Three Projects, One Catalog](https://backofficedev.github.io/chartbook/tutorials/explore-a-catalog.html) — build a dataset, a forecast that reads it, and a paper whose numbers are checked against both
- [CLI Reference](https://backofficedev.github.io/chartbook/reference/cli.html) and [Configuration Reference](https://backofficedev.github.io/chartbook/reference/configuration.html)

## Contributing

Contributions are welcome. See [CONTRIBUTING](https://backofficedev.github.io/chartbook/contributing.html) for guidelines.

To work on ChartBook itself you only need [uv](https://docs.astral.sh/uv/):

```bash
uv sync
uv run doit
```

`uv sync` installs the package and the development tools from `uv.lock`; `uv run doit` builds the docs and the package, and runs the test matrix.

`uv run doit build_package` skips the test matrix, and `uv run doit test` runs the suite on one Python.

### Building from source needs Node for one part

A site is drawn, unless your settings name another writer, by a React app that comes compiled in the wheel on PyPI, so installing from PyPI needs nothing more. Building ChartBook from source (`pip install git+https://github.com/backofficedev/chartbook`, `pip install .`, `uv build`) compiles that app with [Node](https://nodejs.org/) 24 or later. Without Node the build still succeeds, with a warning, and leaves the React app out: everything else works, and building a site says what is missing. In a development checkout (`uv sync`), build it once yourself: `cd web && npm ci && npm run build` ([web/README.md](web/README.md)).

## License

Modified BSD License
