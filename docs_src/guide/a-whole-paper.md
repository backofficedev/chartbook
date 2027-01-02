# Check a Whole Paper

> "My paper has three tables, numbers from two other projects, and a reviewer who goes through it line by line."

{doc}`numbers-in-a-paper` ties one number to the data. The rest of a paper goes the same way. This page has what is new in a longer one; take the part you need.

The examples are from the tutorial's paper. [Open its PDF](https://backofficedev.github.io/chartbook/_static/examples/us-rates-outlook.pdf) and click an underlined number, or see [its files](https://github.com/backofficedev/us-rates-outlook).

```{image} ../_static/screenshots/tutorial-proofread.png
:alt: A page of the tutorial's paper. Each number in the text and in the table that is checked is orange and underlined.
:class: cb-screenshot
:align: center
```

(paper-set-up)=
**If you start here,** set up the paper first, as {doc}`numbers-in-a-paper` does step by step. Two lines of `chartbook.toml` name the paper, and have each build write the file of macros:

```toml
[project]
tex_files = ["paper.tex"]

[scripts]
build = "python build.py && chartbook export tex chartbook-values.tex"
```

Put your own script in place of `python build.py`. The paper reads that file in its preamble, which gives it every `\cb…` macro on this page:

```latex
\usepackage{graphicx}
\input{chartbook-values.tex}
```

Run `chartbook run` before you compile the paper.

(paper-table-cells)=
## Cite a cell of a table

Your text says "an error of 23.80 basis points", and the number is in Table 1. Declare the table with two files, the one that a reader sees and the numbers behind it:

```toml
[tables.rmse_by_horizon]
name = "Forecast errors by horizon"
path = "./_output/rmse_by_horizon.tex"
data_path = "./tables/rmse_by_horizon.csv"
key_cols = ["model", "horizon"]
units = { rmse = "bps", mae = "bps" }
```

Your script writes both. The small `.csv` goes into git, so that a change of a number shows in `git diff`. `key_cols` are the columns that name a row: here a model and a horizon.

Ask what there is to cite:

```console
$ chartbook tables show rmse_by_horizon
table/rmse_by_horizon   Forecast errors by horizon
…
  model       horizon   rmse    mae
  ar1         1         5.47    4.11
  ar1         5         11.78   8.9
  ar1         20        23.8    18.02
  no_change   1         5.47    4.11
  no_change   5         11.79   8.89
  no_change   20        23.88   18.08
```

A cell is named by its row and then its column, `ar1/20/rmse`:

```latex
At twenty days the error is \cbcheck{23.80}{table/rmse_by_horizon\#ar1/20/rmse} basis points.
```

```markdown
At twenty days the error is [23.80 bps](cb:table/rmse_by_horizon#ar1/20/rmse).
```

These names take the letters A to Z, digits, `.`, `_` and `-`. Where a row is a city or a firm, add a column of short codes and make that the key: `sao_paulo` in `city_id`, with `São Paulo` in `city` for people to read.

## Put in the tables and figures

Two more macros put in what the build made:

```latex
\cbtable{rmse_by_horizon}
\cbchart[width=0.82\linewidth]{rmse_by_horizon}
```

`\cbtable` reads in the table's `.tex` file, and `\cbchart` puts in the picture of the chart of that name, its PDF or PNG. In the catalog the table has a page of its own:

```{image} ../_static/screenshots/guide-table-light.png
:alt: The table's page in the catalog, with the table as in the paper, its data and what it was made from
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-table-dark.png
:alt: The table's page in the catalog, with the table as in the paper, its data and what it was made from
:class: only-dark cb-screenshot
:align: center
```

(paper-text-charts)=
## Write a chart in a few lines

A chart of lines or bars over the columns of a dataset needs no script. Put it in `chartbook.toml`, with the names and the source beside the data:

```toml
[project]
sources_last = "Authors' analysis"

[dataframes.treasury_yields]
path = "./_data/treasury_yields.parquet"
date_col = "date"
sources = ["FRED"]
series.dgs10 = { name = "10-year Treasury yield", unit = "pct" }
series.dgs2 = { name = "2-year Treasury yield", unit = "pct" }
series.effr = { name = "Federal funds rate", unit = "pct" }

[charts.yields]
name = "Treasury yields"
caption = "Daily, constant maturity."
data = "dataframe/treasury_yields"
y = ["dgs10", "dgs2"]
```

One macro puts the whole figure in the paper:

```latex
Yields rose through the year (Figure~\ref{fig:yields}).

\cbfigure{yields}
```

`\cbfigure` needs the two lines of the preamble {ref}`above <paper-set-up>`. It prints the caption "Treasury yields", the chart, and two lines under it: `Note: Daily, constant maturity.` and `Sources: FRED, Authors' analysis`. ChartBook writes the sources from the data, and `chartbook run --check` says so when the paper has old ones. For a figure laid out your own way, `\cbchart{yields}` is the picture and `\cbnotes{yields}` the two lines.

You can cite any point of the chart, by its line and its date:

```latex
The ten-year yield ended the year at \cbcheck{4.18}{chart/yields\#dgs10/2026-12-31} percent.
```

```markdown
The ten-year yield ended the year at [4.18%](cb:chart/yields#dgs10/2026-12-31).
```

To give all the charts of the paper your own colours and letters, write {ref}`one line in chartbook.toml <config-chart-style>`.

On the site, click a point for its address. The link in the paper opens the chart with that point marked. {ref}`All the keys <config-text-charts>`.

**A formula, and a second axis.** To draw the difference of the two, with the policy rate on the right:

```toml
[charts.slope]
name = "The yield curve and the policy rate"
data = "dataframe/treasury_yields"
y.slope = { formula = "dgs10 - dgs2", label = "10-year less 2-year" }
y2.policy_rate = "effr"
```

**A log axis, and shaded recessions.** Growth over many years is read on a log axis, where equal slopes are equal rates of growth:

```toml
[charts.gdp_chart]
name = "Real GDP"
data = "dataframe/fred"
y = ["GDPC1"]
y_scale = "log"
shade = [{ label = "NBER recessions", data = "dataframe/nber_recessions", start = "peak", end = "trough" }]
```

`nber_recessions` is a small table with a row for each recession, from its peak to its trough, and the line of sources names where it is from. Dates can also be typed in place: `shade = [{ label = "Test sample", x = ["2015-02-26", ""] }]`, where `""` is an open end.

**When to write a script instead.** For a scatter, a histogram or a map, and for a chart that looks like no other. A lag, a percent change or a join is for a script too, but only to write the column: the chart of it can still be text.

**The part that a sentence is about.** A claim can show the chart with dates of its own, and the paper prints it so:

```toml
[claims.steeper]
body = "The curve [steepened](cb:chart/slope) through 2026."
shown_by = [{ asset = "chart/slope", x_range = ["2024-01", "2026-12"] }]
```

```latex
\cbfigure{claim/steeper}
```

Whoever reviewed the sentence is asked again when you change the dates, and whoever reviewed the chart is not. {ref}`More about it <claims-shown-by>`.

(paper-other-projects)=
## Cite another project's numbers

A number in your paper may come from another project, yours or a co-author's. You need neither its data nor a build of it. Name the project in `chartbook.toml`:

```toml
[dependencies]
"backofficedev/us_treasury_curve" = { git = "https://github.com/backofficedev/us-treasury-curve", mode = "results" }
```

`mode = "results"` asks for its claims and tables only. Then fetch them:

```console
$ chartbook lock inputs
backofficedev/us_treasury_curve: fetched https://github.com/backofficedev/us-treasury-curve at 9825608
backofficedev/us_treasury_curve: 2 pinned
Wrote chartbook.lock.
```

They are now pinned: `chartbook.lock` says which version you cite, and it stays that one until you ask for a newer. See what the other project has to cite:

```console
$ chartbook claims show us_treasury_curve:claim/curve_at_end
…
  as_of = 2025-12-31
  slope_10y_2y = 0.7851 pp
  ten_year = 4.2568 pct
  two_year = 3.4717 pct
```

Put the project's name in front, and cite as before:

```latex
The 2-year yield was \cbcheck{3.47\%}{us_treasury_curve:claim/curve_at_end\#two_year}.
```

```markdown
The 2-year yield was [3.47%](cb:us_treasury_curve:claim/curve_at_end#two_year).
```

`us_treasury_curve` is short for `backofficedev/us_treasury_curve`. The part after the `/` is enough as long as no other project that you read, or have in your catalog, has the same one. If two do, ChartBook stops and names both.

**A claim of yours may rest on theirs.** Say so with `depends_on`. The catalog then links the two, and an audit can follow the number back:

```toml
[claims.forecast_band]
name = "A band around the twenty-day forecast"
body = "From [4.26%](#ten_year) on [December 31, 2025](#as_of), the AR(1) forecast puts the 10-year yield twenty trading days later at [4.26%](#forecast). …"
depends_on = ["us_treasury_curve:claim/curve_at_end", "treasury_rate_forecasts:table/forecast_eval"]
data_path = "./claims/forecast_band.toml"
```

```{image} ../_static/screenshots/guide-claim-light.png
:alt: The claim's page in the catalog, with its sentence, its exact values and what it was made from
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-claim-dark.png
:alt: The claim's page in the catalog, with its sentence, its exact values and what it was made from
:class: only-dark cb-screenshot
:align: center
```

**When they have newer numbers,** move to them, and build:

```bash
chartbook lock inputs --update
chartbook run
```

The run names each sentence of yours that is now wrong, as it does after a refresh of your own data. {ref}`pins-of-cited-numbers` says when ChartBook tells you of newer numbers.

(paper-agent)=
## Let your agent type the new numbers

A refresh can change dozens of numbers. The check gives each one as data, with its place and the text to write there, so an agent can do the typing:

```{code-block} text
:class: cb-prompt

The data has changed. First run `chartbook claims unlinked`, and keep the numbers it says differ: they are old, and no check reads them. Then use `chartbook run --check --json`. Each entry of `problems` with an `expected` has a file, a line and a position: put `expected` there in place of `cited`. On one line, start from the right, so that the other positions on it still hold. Change no other word. Repeat until no number is wrong. Correct the numbers from the first list too. Then read each sentence you changed, and list the ones whose words no longer fit.
```

The last sentence matters most. "Rose" may have to become "fell", and that is yours to decide.

`chartbook claims unlinked` comes first because it finds a copy typed without a link, in a title or a caption, by the old number that the linked one still has. Once the linked number is right, the copy matches nothing. {ref}`findings-as-data` has every field, for a script of your own.

(paper-reviewer)=
## Hand a reviewer the list

For somebody who checks the paper number by number, write the list of its citations, as a page and as an Excel workbook:

```bash
chartbook claims check-tex --appendix notes/fact-check.md --appendix fact-check.xlsx --catalog-url https://catalog.example.com
```

Each number has a line, in the order of the paper:

| # | Status | Source | Written | Claim Ref | Stored Value |
|---|---|---|---|---|---|
| 19 | OK | `paper/main.tex:153` | `4.26\%` | `claim/forecast_band#forecast` | `4.2602` |
| 20 | OK | `paper/main.tex:155` | `48 bps` | `claim/forecast_band#half_width` | `47.6` |
| 21 | OK | `paper/main.tex:157` | `3.78\%` | `claim/forecast_band#low` | `3.7842` |

The file also has the unit, and a fingerprint of what the number is stored in.

- **`notes/fact-check.md`** is a page of your project's site, once you declare it as a note (`[notes.fact_check]`).
- **`fact-check.xlsx`** has two sheets. `Document Citations` has these lines, each with an `Open in Catalog` link, and the tables and figures. `Assets & Lineage` has what each was made from, its fingerprint, and how its reviews stand.

The address is that of your catalog, if it is {ref}`on the web <catalog-on-the-web>`. If not, leave `--catalog-url` out. The list is the same, without the links.

## Next

- {doc}`audit-a-result` — trace what every number in the paper rests on, and record who reviewed it
- {doc}`depending-on-pipelines` — read another project's data, and not only its numbers
- {doc}`../reference/claims-and-tables` — every way to write a number, units, and how tables are drawn
