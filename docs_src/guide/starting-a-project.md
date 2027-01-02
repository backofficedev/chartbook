# Start a New Project From the Template

> "I am starting a new project, and my coding agent will write most of it. I want it set up the right way from the first day."

One command makes a project that already works: it pulls data, draws a chart, builds a site, and tells your agent how to add to it. You start by looking at something that runs, and change it into yours.

You need [uv](https://docs.astral.sh/uv/), `git`, and the `chartbook` command:

```bash
uv tool install chartbook-cli
```

Have a project already? {doc}`convert-a-project` instead.

## 1. Make the project

In the folder where you keep your projects, type `chartbook init --git`. It asks for a name and a few choices. **Enter** takes the answer in round brackets, and that is right for most. Your name and email are the ones git has. Here is what was typed for this page:

```console
$ chartbook init --git
[1/19] Project name, the site's title (My Data Science Project): Bank Lending
[2/19] Folder name, from the project name (Enter keeps it) (bank_lending):
[3/19] One-line description (A data science project): How banks lend.
[4/19] Your name (Ana Silva):
[5/19] Your email (ana@example.edu):
…
[14/19] Data from FRED (downloaded) [y/n] (n):
[15/19] The Fed's yield curve (downloaded) [y/n] (n): y
[16/19] Data from the OFR API (downloaded; with FRED, adds a chart) [y/n] (n):
[17/19] Data from Bloomberg (needs a Bloomberg Terminal) [y/n] (n):
…
```

- **Questions 6 to 13** ask for the Python version, how packages are installed, and whether to have LaTeX, a notebook, R, Stata, a site and a GitHub workflow. Press **Enter** at each, unless you use one of them.
- **Say yes to one of the downloaded sources.** They need no account, and with one you see real data and a real chart in a moment. You can take it out later.
- **Bloomberg and CRSP need a login of yours.** Say yes only if you have one: the build then asks for the data.
- **`--git`** puts the project in git with a first commit, so that you can see each change your agent makes.

It ends with what to type next:

```console
Made bank_lending. To begin:
  cd bank_lending
  uv run chartbook run
  uv run chartbook docs open

The run builds the project and its site. Commit what it wrote, chartbook.lock too. Then see what is still missing:
  uv run chartbook run --check
…
```

You can leave out the `uv run` in front, as this page does: the build finds the project's own environment by itself.

## 2. Build it, and look

The build runs step by step. The first time takes a minute or two, since it also makes the project's own Python environment:

```console
$ cd bank_lending
$ chartbook run
bank_lending: build
.  config
.  pull:fed_yield_curve
.  charts:treasury_yields
.  run_notebooks:01_example_notebook_interactive.ipynb.py
…
.  chartbook_docs
Built the site: docs/index.html
Locked 1 output in chartbook.lock: fed_yield_curve (17,058 rows, through 2026-10-30)
Built bank_lending.
Commit, then put it in your catalog, where other projects can read it too:
  chartbook snapshot
```

The lines that `…` stands for are the example notebook being run, a warning of Jupyter's among them.

Open the site it made:

```bash
chartbook docs open
```

```{image} ../_static/screenshots/template-chart-light.png
:alt: The new project's site, open at its chart of Treasury yields
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/template-chart-dark.png
:alt: The new project's site, open at its chart of Treasury yields
:class: only-dark cb-screenshot
:align: center
```

Type `chartbook run` a second time, and it is done in seconds. Only what changed is built.

## 3. See what goes where

| In `bank_lending/` | What it is |
|---|---|
| `chartbook.toml` | What the project makes: each dataset, chart and notebook |
| `dodo.py` | The steps of the build, and what each one needs |
| `src/` | The scripts: `load_*.py` and `pull_*.py` get data, `chart_*.py` draw |
| `docs_src/` | The text pages of the site |
| `data_manual/` | Data that no script can get again, kept in git |
| `_data/`, `_output/` | What the build makes, not in git |
| `.claude/skills/` | What Claude Code reads to know ChartBook |

You need not learn `dodo.py`. Your agent writes it.

## 4. Tell your agent

Claude Code finds its instructions in the project already. For Cursor, Codex and the others, add an `AGENTS.md`:

```console
$ chartbook install agents
Installed the skill in ~/.claude/skills/chartbook (ChartBook 0.9.3)
Wrote AGENTS.md: a ChartBook section, for the agents that read that file (ChartBook 0.9.3).
```

Commit it with what the first build made:

```bash
git add .
git commit -m "First build"
```

`chartbook.lock` and `uv.lock` are among them. They say which data and which packages the results came from.

## 5. Ask for what you want

Open your agent in the project's folder, and say what you want to see. You need not say how:

- "Add a chart of the 10-year Treasury yield less the 2-year."
- "Pull the prime rate from FRED in a step of its own, and declare it as a dataset. Say what each column means."
- "Read `prices` from my `oil_prices` project, and plot it beside the 10-year yield."

The first request takes one entry in `chartbook.toml`, and no script. ChartBook draws such a chart itself ({ref}`config-text-charts`):

```toml
[charts.term_spread]
name = "The 10-Year Less the 2-Year"
description = "The slope of the Treasury curve. Below zero, the curve is inverted."
data = "dataframe/fed_yield_curve"
y.spread = { formula = "SVENY10 - SVENY02", label = "10-year less 2-year", unit = "pp" }
```

```console
$ chartbook run
bank_lending: build
-- config
-- pull:fed_yield_curve
-- charts:treasury_yields
…
Built bank_lending.
```

The two dashes mark a step that was left alone: the data was not pulled again. ChartBook drew the new chart as it built the site.

The other two need data that is not there yet: a new pull, and two datasets joined in one. So the agent writes a script in `src/`, adds its step to `dodo.py`, declares what it makes in `chartbook.toml`, then runs and checks. A chart that is no line or bar, such as a scatter, takes a script too.

## 6. Read the change, then keep it

Agents build. People decide what others may rely on. So look at what changed:

```bash
git add .
git diff --staged
chartbook docs open
```

Is the chart right? Does its description say what it shows? Then commit:

```bash
git commit -m "Add the term spread"
```

And put the result in your catalog. It asks once whether to make one: press **Enter**.

```console
$ chartbook snapshot
Snapshot made: bank_lending at 8aae84e
  4 assets; 14 files, 5.8 MB
There was no store at ~/.chartbook/store, so a new one was made there.
You have no catalog yet, the site that shows your snapshots.
Make one for your store at ~/.chartbook/store? [Y/n]:
Made ~/.chartbook/catalog.toml.
To see it in your catalog:
  chartbook catalog open
```

The snapshot is a copy of the results in a folder on your computer, under the commit that made them. `chartbook catalog open` shows it, and your other projects can read it.

## Good to know

- **To answer no questions,** type `chartbook init --name "Bank Lending" --git`. Every other question takes the answer in round brackets, so there is no data source in it yet.
- **To have it on GitHub too,** type `chartbook init --github`. It makes a private repository with the `gh` command, and pushes the first commit.
- **pip, conda or pixi instead of uv** is one of the questions. The project's `README.md` then has the lines for yours.
- **A key or a user name** that a source needs goes in a file named `.env`, which git leaves out. `.env.example` shows the form.

## Next

- {doc}`agents` — how your agent finds and reads data that your other projects made
- {doc}`depending-on-pipelines` — read another project's data at a version that stays the same
- {doc}`numbers-in-a-paper` — tie the numbers in your text to the data
