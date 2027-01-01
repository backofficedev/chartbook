# Bring a Project You Already Have

> "My project works. I want its data and charts where I can find them, without rewriting anything."

You add one file, `chartbook.toml`. It says what you type to build the project, and what that makes. Your scripts, your folders and your build tool stay as they are.

Start with one dataset and one chart. The rest can follow when you like. This is where five minutes lead: your chart on a page of its own.

```{image} ../_static/screenshots/convert-chart-light.png
:alt: The chart's page in the catalog: its name, its project and the picture
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/convert-chart-dark.png
:alt: The chart's page in the catalog: its name, its project and the picture
:class: only-dark cb-screenshot
:align: center
```

You need `git` and the `chartbook` command, which you install once for all your projects:

```bash
uv tool install chartbook-cli
```

Without [uv](https://docs.astral.sh/uv/): `pipx install chartbook-cli`.

::::::{dropdown} No project at hand? Make a small one to try this on
:icon: beaker

Two scripts: one makes a dataset, the other draws it. Make a folder with an environment for them:

:::::{tab-set}
:sync-group: shell

::::{tab-item} macOS / Linux
:sync: bash
```bash
mkdir oil-prices
cd oil-prices
uv venv --python 3.13
source .venv/bin/activate
uv pip install pandas pyarrow matplotlib
```
::::

::::{tab-item} Windows PowerShell
:sync: powershell
```powershell
mkdir oil-prices
cd oil-prices
uv venv --python 3.13
.venv\Scripts\Activate.ps1
uv pip install pandas pyarrow matplotlib
```
::::

:::::

Save this file in it:

`"`clean.py`"`:

```python
import numpy as np
import pandas as pd

# Made-up prices, where yours would read a file and clean it
n = np.arange(60)
prices = pd.DataFrame({
    "date": pd.date_range("2024-01-02", periods=60),
    "price": 70 + n / 6 + 2 * np.sin(n / 4),
})
prices.to_parquet("prices.parquet")
```

And this one:

`"`plot.py`"`:

```python
import matplotlib.pyplot as plt
import pandas as pd

prices = pd.read_parquet("prices.parquet")
fig, ax = plt.subplots(figsize=(8, 4))
ax.plot(prices["date"], prices["price"])
ax.set_ylabel("Dollars per barrel")
fig.autofmt_xdate()
fig.savefig("oil.png", dpi=150)
```

The project has no ChartBook in it yet. The steps below bring it in.
::::::

## 1. Say what the project makes

If the folder is not in git yet, put it there first:

```bash
git init
```

The project here has two scripts, `clean.py` and `plot.py`. They write `prices.parquet` and `oil.png`. Beside them goes this file:

`"`chartbook.toml`"`:

```toml
[project]
name = "Oil Prices"

[scripts]
build = "python clean.py && python plot.py"

[dataframes.prices]
name = "Daily Oil Prices"
path = "prices.parquet"
date_col = "date"

[charts.oil]
name = "The Price of Oil"
path = "oil.png"
depends_on = ["dataframe/prices"]
```

- **`build`** is what you type today to make everything, on one line. `make`, `Rscript run.R` or `uv run doit` is as good.
- **`name`** is the title that the catalog shows.
- **`path`** is where a file is now, from this folder. Move nothing. A name with a space is fine.
- **`date_col`** is the column of dates. If the data has none, leave the line out.
- **`depends_on`** says which data the chart is drawn from. The catalog then links the two.
- The names in brackets, `prices` and `oil`, are yours to choose. You type them later to find or load the thing, so keep them short.

Two more files belong beside it. Keep yours if you have them. `README.md` is the project's front page in the catalog:

`"`README.md`"`:

```markdown
# Oil Prices

Daily oil prices, and one chart of them.
```

And `.gitignore` says what git leaves out: your environment, what the build makes, and `docs/`, where ChartBook puts a site of this project alone if you ask for one:

`"`.gitignore`"`:

```text
.venv/
docs/
prices.parquet
oil.png
```

If you keep some outputs in git already, leave them there. That works too.

## 2. Build it, as you always do

Type `chartbook run` in the environment that your scripts run in (`conda activate …`, or `source .venv/bin/activate`). The first time, it shows the command it is about to run and asks whether you trust the folder. It is your own, so type `y`:

```console
$ chartbook run
…
Trust this folder? [y/N]: y
…
oil_prices: build
Locked 1 output in chartbook.lock: prices (60 rows, through 2024-03-01)
Built oil_prices.
Commit, then put it in your catalog, where other projects can read it too:
  chartbook snapshot
```

It ran your two scripts, and checked that both files are there and that the data can be read. If a script fails, or a file you declared is missing, it stops and says which.

`oil_prices` is the project's name in ChartBook. It is the folder's name, or `you/oil_prices` once the project is on GitHub ({ref}`more on that <on-github>`).

`chartbook.lock` is new. It holds a fingerprint of your data, never the data. With it, you or a co-author can tell later whether a new build gave the same rows.

## 3. Commit, and take a snapshot

```bash
git add .
git commit -m "Add chartbook.toml"
```

Then take the snapshot. At the question, press **Enter**:

```console
$ chartbook snapshot
Snapshot made: oil_prices at fdbd3e4
  2 assets; 6 files, 59.1 KB
There was no store at ~/.chartbook/store, so a new one was made there.
You have no catalog yet, the site that shows your snapshots.
Make one for your store at ~/.chartbook/store? [Y/n]:
Made ~/.chartbook/catalog.toml.
To see it in your catalog:
  chartbook catalog open
```

A snapshot is a copy of what the build made. It goes to your **store**, a folder on your own computer, and not to git. You commit first because the snapshot is named by the commit: next year, the chart still says which code drew it.

## 4. Look at it

```bash
chartbook catalog open
```

The first time, it asks whether to build the site. Press **Enter**, and your browser opens:

```{image} ../_static/screenshots/convert-home-light.png
:alt: The catalog's home page, with the new project, its dataset and its chart
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/convert-home-dark.png
:alt: The catalog's home page, with the new project, its dataset and its chart
:class: only-dark cb-screenshot
:align: center
```

Click the chart, and you are on the page at the top of this guide.

That is all it takes. From now on the round is `chartbook run`, commit, `chartbook snapshot`.

## Add more, when you like

Nothing below is needed. Take one at a time, and type `chartbook run` after each.

### More outputs

Each output gets an entry of its own, under the section of its kind:

| Kind | Section | Typical files |
|---|---|---|
| Dataframe | `[dataframes.<id>]` | `.parquet`, `.csv`, or a partitioned folder |
| Chart | `[charts.<id>]` | `.html`, `.png`, `.svg`, `.pdf` |
| Table | `[tables.<id>]` | `.tex`, `.html`, `.csv`, `.toml` |
| Claim | `[claims.<id>]` | A sentence with numbers in it, and a `.toml` of their values |
| Model | `[models.<id>]` | A trained model (`.pkl`, `.joblib`, …) |
| Notebook | `[notebooks.<id>]` | `.ipynb`, shown as you saved it. The build does not run it, unless your own command does |
| Note | `[notes.<id>]` | A page of text, `.md` or `.ipynb` |
| File | `[files.<id>]` | Any other output |

- **Excel, Stata, pickle.** A dataframe is a table that ChartBook can read: parquet, CSV, JSON lines or Arrow. For `.xlsx`, `.dta` or `.pkl`, have the build write the table as parquet too and declare that. Or declare the file under `[files]`, where it is kept and listed but not read.
- **Quarto and R Markdown.** An `.html` report should be one file. They put its pictures in a folder beside it, which your own site shows and a catalog does not have. Write `embed-resources: true` in Quarto, or `self_contained: true` in R Markdown.
- **Something private.** Every asset has `publish = true` unless you say otherwise. `publish = false` keeps one out of a site you publish.

Every key there is: {doc}`../reference/configuration`.

### What the columns mean

Six months from now you will want to know what a column holds. Write it where the data is declared:

```toml
[dataframes.prices]
name = "Daily Oil Prices"
description = "The spot price of a barrel, one row a day."
path = "prices.parquet"
date_col = "date"
docs = "Made by `clean.py`. Days without a price are left out."

[dataframes.prices.series.price]
name = "Spot price"
unit = "USD"
description = "Price of a barrel at the close"
```

`docs` is the write-up on the dataset's page. For a longer one, write a Markdown file and name it with `docs_path = "docs_src/prices.md"`. The `series` tables say what each column holds; the site shows the unit and the description in the Columns tab.

To see what is in the data as you write, type `chartbook create-data-glimpses`. It writes `data_glimpses.md` in the current folder, with the columns, their types, sample values and statistics of each dataframe that you declared. It is for you, or for an assistant, to read: `--no-samples` leaves the values out. Commit the file, or name it in `.gitignore`, since `chartbook snapshot` stops at a file that git does not know.

### What is still missing

`chartbook run --check` builds nothing. It reads `chartbook.toml` and your notes, and says which links are broken and what is not described yet:

```console
$ chartbook run --check
chartbook.toml: OK (1 dataframe, 1 chart)
18 recommended fields are empty, which is no problem:
  [project]             description, maintainer, contributors, os_compatib…
  [dataframes.prices]   description, sources, providers, provider_links, ta…
  [charts.oil]          description, tags, frequency, observation_period, r…
```

- **Empty fields** stop nothing. They are for your readers, and can wait.
- **A warning** is advice, and the check still passes. A misspelled key is one: the warning names the key that is closest.
- **An error** has to be fixed: a broken link, a number that no longer matches, or a `chartbook.lock` that git does not track.
- **An output that is not there** is listed as `not built yet`, which is no error either. The first ten are listed, and then how many more there are.

A script reads the same findings with `chartbook run --check --json` ({doc}`../reference/json`).

### File names out of your scripts

Your scripts can go on writing `prices.parquet`. Or they ask ChartBook for the path, so that it stands in one place only. That needs the small `chartbook` package in the environment of your scripts:

```bash
uv pip install chartbook
```

```python
from chartbook import data

prices.to_parquet(data.path("prices"))
```

For intermediate files that are no output, `data.scratch()` gives a folder that stays out of your way.

### Data from another project

Read it by name instead of by a path into the other folder, and it stays the same until you say otherwise: {doc}`depending-on-pipelines`.

## You build with make or doit

Write that as the build command, and keep your `Makefile` or `dodo.py`:

```toml
[scripts]
build = "make"
```

From then on, type `chartbook run` where you typed `make`. It costs nothing extra: `make` still builds only what is out of date. ChartBook sees the build start and end, and so knows that the files in a snapshot are the ones this code made.

If the build cannot be started from here, on a cluster say, copy the results into place, commit, and take them as they are:

```bash
chartbook snapshot --as-is
```

The catalog marks that snapshot, since its files were not built with `chartbook run`.

## Let your agent write it

A coding agent can write `chartbook.toml` for a project with fifty outputs. In the project's folder, teach it ChartBook once:

```console
$ chartbook install agents
Installed the skill in ~/.claude/skills/chartbook (ChartBook 0.9.2)
Wrote AGENTS.md: a ChartBook section, for the agents that read that file (ChartBook 0.9.2).
```

Then ask:

```{code-block} text
:class: cb-prompt

Write a chartbook.toml for this project. Declare the datasets and charts that my build makes, with one line on what each is. Do not change my scripts. Then use `chartbook run` and `chartbook run --check` until both pass. Leave the snapshot to me.
```

Read what it wrote, above all the descriptions. Then commit, and type `chartbook snapshot` yourself. {doc}`agents` has more.

## Next

- {doc}`find-your-work` — search everything you have brought in, from the browser or the terminal
- {doc}`numbers-in-a-paper` — tie the numbers in your text to the data
- {doc}`catalogs-and-data` — share the results with your co-authors
