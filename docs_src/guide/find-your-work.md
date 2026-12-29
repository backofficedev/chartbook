# Find Your Work Again

> "My charts live in scripts nobody can find. Six months later I don't know which file made Figure 3, or what the columns mean."

When every script writes to ad-hoc folders, you lose track of which script produced which chart and what the columns mean. A single `chartbook.toml` manifest fixes that: it declares what each output is, where it lives, and what it came from; every project renders identically on the site; and `chartbook run` fails if a declared output was not created, or is a dataframe that cannot be read.

## Declare what your pipeline makes

A pipeline declares a build script, a dataframe, and a chart built from it. This is that part of `us-macro-indicators/chartbook.toml`, in short; the file in the repository declares more charts, which its build makes too:

```toml
[project]
name = "US Macro Indicators"
description = "Macroeconomic series and charts from FRED."

[scripts]
build = "uv run doit"  # or "python src/build.py", "make", etc.

[dataframes.fred]
name = "FRED Economic Data"
path = "./_data/fred.parquet"
date_col = "DATE"
docs_path = "./docs_src/dataframes/fred.md"

[dataframes.fred.series.GDP]
name = "GDP"
unit = "USD:B"
description = "Gross domestic product, in current dollars"

[charts.gdp_chart]
name = "GDP Over Time"
description = "Interactive line chart showing US Gross Domestic Product over time."
depends_on = ["dataframe/fred"]
units = "Billions of Dollars"
path = "./_output/01_gdp_chart.html"
docs_path = "./docs_src/charts/gdp_chart.md"
```

The `series` table says what one column holds. The site shows its unit and description in the dataframe's Columns tab. Its name is in the build's `index.json`, and not on the site yet.

### Asset kinds

Every output you declare has an explicit kind:

| Kind | Section | Typical files |
|---|---|---|
| Dataframe | `[dataframes.<id>]` | `.parquet`, `.csv`, or a partitioned folder |
| Chart | `[charts.<id>]` | `.html`, `.png`, `.svg`, `.pdf` |
| Table | `[tables.<id>]` | `.tex`, `.html`, `.csv`, `.toml` |
| Claim | `[claims.<id>]` | Prose statement + optional `.toml` values |
| Model | `[models.<id>]` | Trained model artifacts (`.pkl`, `.joblib`, …) |
| Notebook | `[notebooks.<id>]` | `.ipynb` |
| Note | `[notes.<id>]` | `.md` or `.ipynb` page, at `path` |
| File | `[files.<id>]` | Any other output |

- A dataframe is a table that ChartBook can read: parquet, CSV, JSON lines or Arrow. For an Excel (`.xlsx`), Stata (`.dta`) or pickle file, have the build write the table as parquet too and declare that, or declare the file under `[files]`, where it is kept and listed but not read.
- An `.html` report should be one file. Quarto and R Markdown put its pictures in a folder beside it, which your own site shows and a catalog does not have. Write `embed-resources: true` in Quarto, or `self_contained: true` in R Markdown.
- Use `depends_on = ["dataframe/fred"]` on any asset to record what it was built from.
- Set `publish = false` on any asset you want to keep private when publishing a site (by default, every asset has `publish = true`).
- For all manifest keys, see {doc}`../reference/configuration`.

```{image} ../_static/screenshots/guide-chart-light.png
:alt: Chart page in a ChartBook site showing the interactive Term Premium (10Y-1Y) plot, units, and source metadata
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-chart-dark.png
:alt: Chart page in a ChartBook site showing the interactive Term Premium (10Y-1Y) plot, units, and source metadata
:class: only-dark cb-screenshot
:align: center
```

## Write outputs by name

Instead of hardcoding `./_data/fred.parquet` in your Python script, ask ChartBook where the asset lives:

```python
from chartbook import data

df.to_parquet(data.path("fred"))
```

If you need temporary space for intermediate files that are not declared assets, use `data.scratch()` so they stay out of your asset folders.

## Check your declarations

`chartbook run` stops if the build did not make something you declared. `chartbook run --check` builds nothing: it reads `chartbook.toml` and your notes, and says which links are broken and what is not described yet:

```console
$ chartbook run
backofficedev/us_macro_indicators: build
Locked 1 output in chartbook.lock: fred (312 rows, through 2025-12-01)
Built backofficedev/us_macro_indicators.
For other pipelines to read it, commit, then:
  chartbook snapshot

$ git add chartbook.lock
$ chartbook run --check
chartbook.toml: OK (1 dataframe, 1 chart)
14 recommended fields are empty, which is no problem:
  [project]            maintainer, contributors, os_compatibility
  [dataframes.fred]    description, sources, providers, provider_links, tags, pull_method
  [charts.gdp_chart]   tags, frequency, observation_period, release_lag, release_timing
```

The tutorial's repositories keep `chartbook.lock` out of git, so leave the `git add` out there.

An empty field stops nothing. A warning is advice, and the check still passes. A misspelled key is one: the warning names the key that is closest. A broken link, a number that no longer matches, or a `chartbook.lock` that git does not track is an error. An output that is not there is listed as `not built yet`, which is no error either: ten of them, and how many more. A script reads the same findings with `chartbook run --check --json` ({doc}`../reference/json`).

To see what is in the data, type `chartbook create-data-glimpses`. It writes `data_glimpses.md` in the current folder, with the columns, their types, sample values and statistics of each dataframe that you declared. It is for you, or for an assistant, to read: `--no-samples` leaves the values out.

## Link and embed assets in Markdown

In your `README.md`, a note, or an asset's write-up (`docs` or `docs_path`), link to assets with `cb:` links so ChartBook checks them and turns them into navigable links on the site:

```markdown
See the [FRED dataset](cb:dataframe/fred) for the underlying series.

![US GDP over time](cb:chart/gdp_chart)
```

A `![caption](cb:chart/...)` or `![caption](cb:table/...)` on its own line embeds the interactive chart or rendered table directly in the page. An ordinary link to the file of a declared note or notebook opens its page. Where a `cb:` link names nothing you have, `chartbook docs build` says how many do and still builds the site, and `chartbook run --check` lists each. On the catalog site, every asset page also lists **Cited by**—every note or claim that links to it.

```{image} ../_static/screenshots/tutorial-pipeline-light.png
:alt: Pipeline overview page organizing every declared chart, table, model, and claim in one place
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/tutorial-pipeline-dark.png
:alt: Pipeline overview page organizing every declared chart, table, model, and claim in one place
:class: only-dark cb-screenshot
:align: center
```

## Search from the terminal

Once a pipeline has a snapshot, `chartbook search` finds its assets from any folder, by name, by what a claim says, by the words of a write-up, by the name of a column, by its source, or by who maintains it:

```bash
chartbook search term premium
chartbook search "10-year yield"
chartbook search SVENY10 --type dataframe
chartbook search DGS10
chartbook search curve --tag "Yield Curve"
```

Several words are one search, with quotes around them or without. The results come in the order the site's search gives them: one rule, in the terminal and in the browser.

1. Names first: a name that says what you typed, then a name that has each of its words. An asset whose entry gives no `name` goes by its key, as a site shows it.
2. Then claims. A claim's body is what it says, so `10-year yield` brings up the claim whose body states the 10-year yield, before any description or write-up that mentions it. A claim is also found by the keys of its values: `ten-year`, `ten year` and `ten_year` all find the claim with the key `ten_year`.
3. Then tags, descriptions, IDs, the columns of a dataset and the columns and rows of a table, an asset's `sources`, `providers` and the series code at the end of a `provider_links` address (`DGS10`), the maintainer and contributors, and the words of write-ups, a pipeline's pages and notebooks. A dataset's ID is found written with its kind or without, `acme/rates:dataframe/yields` or `acme/rates:yields`.

Several words are found in any order, each where it starts a word: `yield` finds `yields`, and `ten` does not find `often`. The words `a`, `an`, `and`, `at`, `in`, `of`, `the` and `to` are not looked for, unless they are all you typed. A digit and its word are two things: `ten-year` does not find `10-year`. In the browser, the words of your search are marked in each result where they start a word.

Each line gives the ID that `data.load()`, `chartbook add` and `chartbook get-docs` take. Capitals count in a tag, and nowhere else. To list everything every pipeline has instead, type `chartbook ls`.

To list one kind, name it: `chartbook ls dataframes`, `ls charts`, `ls tables`, `ls notebooks`, `ls notes`, `ls models`, `ls files` or `ls claims`. Each lists that kind for every pipeline in the catalog, as its newest snapshot has it. In a project, the list begins with the project's own, as its `chartbook.toml` declares them now, whether or not a snapshot has them yet. Each of those is named by its `KIND/NAME`, as the project's own commands take it, and marked `this folder`; they stand for that pipeline in the list:

```console
$ chartbook ls claims
claim/curve_slope                                    Yield curve level and 10y-2y slope         this folder
claim/forecast_band                                  A band around the twenty-day forecast      this folder
backofficedev/us_treasury_curve:claim/curve_at_end   The yield curve at the end of the sample
```

So the same line answers "which claims are there to cite?" in a paper's project and in an empty folder. A table marked `no data` is a file to show, with no value to cite.

## Next

- {doc}`catalogs-and-data` — share your built pipelines with your team in a single catalog
- {doc}`depending-on-pipelines` — read this pipeline's cleaned data from another project
