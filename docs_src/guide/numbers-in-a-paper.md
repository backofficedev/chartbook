# Keep the Numbers in Your Paper True

> "My paper says the 10-year yield peaked at 4.98%. The data is refreshed, the peak is now 5.02%, and nothing tells me the sentence is wrong."

When a paper's numbers are typed by hand, a data refresh silently turns prose stale. In ChartBook, a number is a **claim** or a **table cell** committed in git by your build. `chartbook run` and `chartbook run --check` check every linked number in Markdown and LaTeX to the precision you wrote—and a paper can cite another pipeline's numbers without ever touching its raw data.

## 1. Declare a claim and write its values

In `us-rates-outlook/chartbook.toml`, a claim pairs a human-readable sentence with a small TOML data file committed in git:

```toml
[claims.forecast_band]
name = "A band around the twenty-day forecast"
body = "From [4.26%](#ten_year) on [December 31, 2025](#as_of), the AR(1) forecast puts the 10-year yield twenty trading days later at [4.26%](#forecast). Two root mean squared errors either side, [48 bps](#half_width), give [3.78%](#low) to [4.74%](#high)."
depends_on = ["us_treasury_curve:claim/curve_at_end", "treasury_rate_forecasts:table/forecast_eval"]
data_path = "./claims/forecast_band.toml"
```

`depends_on` names what the numbers rest on. The two here are another pipeline's, so that pipeline goes under `[dependencies]` first, as in step 3; for your own, write `depends_on = ["dataframe/yields"]`, or leave the line out.

Write each number in `body` as `[displayed value](#key)` so ChartBook can check it against that key in `data_path`. Your build script writes the values with `claims.write`:

```python
from datetime import date

from chartbook import claims

claims.write("forecast_band", {
    "ten_year": claims.val(4.2568, unit="pct"),
    "as_of": date(2025, 12, 31),
    "forecast": claims.val(4.26, unit="pct"),
    "half_width": claims.val(47.6, unit="bps"),
    "low": claims.val(3.78, unit="pct"),
    "high": claims.val(4.74, unit="pct"),
})
```

`chartbook run --check` checks `[4.26%](#ten_year)` against the stored `4.2568 pct` to the two decimals written in the prose. If a data refresh moves the value, the run fails:

```console
$ chartbook run
backofficedev/us_rates_outlook: build
Error: backofficedev/us_rates_outlook: post-build check failed:
  chartbook.toml:39: [claims.forecast_band] body: [4.26%](#ten_year): Value mismatch: prose wrote
  '4.26%', expected 4.31 pct (exact 4.312 pct). Nothing after it was run.
```

After a refresh that moves many numbers, the run shows the first five that are wrong and how many more there are, and its last line is the command that lists them all, each with its file and line: `chartbook run --check`.

Only the number and its unit go inside the brackets, `[4.31%](#ten_year)`: the words around it, as in "4.31% a year", stay outside.

A share stored as `0.05` is checked against `5%` where its unit says so: `claims.val(0.05, unit="decimal")`. Without the unit the check fails, and says to add it.

Fix the prose, not just the number—ChartBook never rewrites your sentences.

Every command names a stale number the same way, by the file and the line it is on: `chartbook run`, `chartbook run --check`, `chartbook claims check-tex` and `chartbook audit`. The message gives the stored value rounded as you wrote it (`expected`), the value in full where that says more (`exact`), and the value as it is stored where its unit is another (`stored 0.6073 pp` of a slope written in bps).

### After a refresh: bring the numbers up to date

A refresh of the data can move dozens of numbers at once. `chartbook run --check --json` gives each as data, an entry of `problems` in its `result`:

```json
{"file": "/work/us-rates-outlook/paper/main.tex", "line": 91, "position": 10,
 "cited": "4.26\\%", "expected": "4.37\\%", "fault": "value",
 "ref": "us_treasury_curve:claim/curve_at_end#ten_year",
 "stored_value": 4.3663, "stored_unit": "pct", "message": "..."}
```

`cited` is what the text has, character for character, and `expected` is the stored value written the same way: the same unit words, decimals and LaTeX, so `79 basis points` comes back as `61 basis points` and `December 31, 2025` as `March 31, 2026`. `position` is where `cited` starts on the line, counted from 1.

1. Put `expected` in place of `cited` at each `file`, `line` and `position`. On a line with several, start from the right.
2. Read every sentence you changed. A slope that changed sign, or a forecast that no longer beats its benchmark, needs new words, and no check reads words.
3. Run `chartbook run --check` again.

`expected` is null where no number would be right: a unit that cannot be converted, a key that is not there. `fault` says which, and the message says what to do. `chartbook claims check-tex --json` and `chartbook audit --json` give the same fields.

`chartbook snapshot` looks too, and warns: a pipeline with no build script, or one built another way and snapshotted with `--as-is`, never passes `chartbook run`. Each way of writing a number, and what the check makes of it, is in {doc}`../reference/claims-and-tables`.

```{image} ../_static/screenshots/guide-claim-light.png
:alt: Claim page showing verified inline numbers linked to their exact stored TOML values and upstream dependencies
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-claim-dark.png
:alt: Claim page showing verified inline numbers linked to their exact stored TOML values and upstream dependencies
:class: only-dark cb-screenshot
:align: center
```

## 2. Declare a table

A results table (for example, a regression or summary table) is declared under `[tables.<id>]` with its display file and structured data:

```toml
[tables.rmse_by_horizon]
name = "Table 1: forecast errors by horizon"
path = "./_output/rmse_by_horizon.tex"
data_path = "./tables/rmse_by_horizon.csv"
key_cols = ["model", "horizon"]
units = { rmse = "bps", mae = "bps" }
depends_on = ["treasury_rate_forecasts:table/forecast_eval"]
```

You can address any cell using its `key_cols` values and column name (`table/rmse_by_horizon#ar1/20/rmse`)—written as `cb:table/rmse_by_horizon#ar1/20/rmse` in Markdown links and with `\#` escaped (`table/rmse_by_horizon\#ar1/20/rmse`) in LaTeX.

Keys and column names are parts of that address, so they take letters A to Z, digits, `.`, `_` and `-` only. Where a row is a city, a country or a firm, add a column of short codes and make that the key: `sao_paulo` in `city_id`, with `São Paulo` in `city` for people to read.

```{image} ../_static/screenshots/guide-table-light.png
:alt: Rendered Table 1 page in the catalog with its underlying data tab, source, and upstream dependency
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/guide-table-dark.png
:alt: Rendered Table 1 page in the catalog with its underlying data tab, source, and upstream dependency
:class: only-dark cb-screenshot
:align: center
```

## 3. Cite another pipeline's numbers without its data

When a paper cites results from another pipeline whose underlying data you do not want to copy or rebuild, depend on it with `mode = "results"`:

```toml
[dependencies]
"backofficedev/us_treasury_curve" = { git = "https://github.com/backofficedev/us-treasury-curve", mode = "results" }
"backofficedev/treasury_rate_forecasts" = { git = "https://github.com/backofficedev/treasury-rate-forecasts", mode = "results" }
```

`chartbook lock inputs` reads only the committed claims and tables from the pinned commit—no store, no build, and no raw data needed.

## 4. Export values and check your LaTeX paper

As the last step of your build, export macros for LaTeX:

```bash
chartbook export tex paper/chartbook-values.tex
```

Add `paper/chartbook-values.tex` to `.gitignore`. The build writes it, and `chartbook snapshot` refuses a build that changed a file git tracks.

In `paper/main.tex`, `\input{chartbook-values.tex}` and use:

- `\cbval{us_treasury_curve:claim/curve_at_end}{ten_year}` — inserts the stored value as it is, not rounded and with no unit (`4.2568`). It works in captions and inside siunitx's `\num`, which can round it: `\num[round-mode=places,round-precision=2]{\cbval{...}{...}}`. Use `\cbvallink{...}{...}` for a clickable catalog link when `--catalog-url` is passed to `chartbook export tex` (toggle links off for camera-ready PDFs with `\cbLinksfalse` in your preamble).
- `\cbtable{rmse_by_horizon}` — inputs the generated `.tex` table.
- `\cbchart{rmse_by_horizon}` — inserts the figure's PDF/PNG.
- `\cbcheck{3.47\%}{us_treasury_curve:claim/curve_at_end\#two_year}` — checks a number you typed in prose against its source (and links to the catalog when `--catalog-url` is set).

Add `tex_files = ["paper/main.tex"]` under `[project]` in `chartbook.toml`, and `chartbook run --check` verifies every `\cbcheck` and `\cbval` in `main.tex` and in the files it reads in, with `\input`, `\include`, `\subfile` or `\import` (or run `chartbook claims check-tex` directly):

```console
$ chartbook claims check-tex
OK: 54 \cbcheck citations verified.
```

The check also fails where `paper/chartbook-values.tex` is older than the values it holds: run the build again.

If a number in `paper/main.tex` drifts from its source, the check fails with the exact line and expected value:

```console
$ chartbook claims check-tex
FAIL [4] paper/main.tex:93: \cbcheck{3.57\%}{us_treasury_curve:claim/curve_at_end#two_year}: Value mismatch: prose wrote '3.57\%', expected 3.47 pct (exact 3.4717 pct).

1 of 54 \cbcheck citations failed.
```

When `--catalog-url` is passed to `chartbook export tex`, every `\cbcheck` and `\cbvallink` in your proofreading PDF becomes a clickable hyperlink straight to that claim or table cell in your catalog—while setting `\cbLinksfalse` produces a clean, unlinked print PDF from the exact same `main.tex` (as in `us-rates-outlook`, which builds both `paper/main.pdf` for print and `paper/main-proofread.pdf` for review):

```{image} ../_static/screenshots/report-pdf-spread-light.png
:alt: Cover and verified two-column page of the ChartBook Demo Outlook PDF with orange catalog-linked numbers
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/report-pdf-spread-dark.png
:alt: Cover and verified two-column page of the ChartBook Demo Outlook PDF with orange catalog-linked numbers
:class: only-dark cb-screenshot
:align: center
```

Rather than appending a fact-check list to the PDF itself, emit a standalone Markdown summary (rendered as an HTML page in your ChartBook site and catalog) and, optionally, an Excel workbook for SharePoint or spreadsheet review:

```bash
chartbook claims check-tex \
  --appendix notes/fact-check.md \
  --appendix paper/fact-check.xlsx \
  --catalog-url https://catalog.example.com
```

- **`notes/fact-check.md`** (declared under `[notes.fact_check]`): renders as an HTML table inside your ChartBook site alongside the HTML note counterpart (`notes/yield_outlook.md`) of your report.
- **`paper/fact-check.xlsx`** (optional): contains two sheets—**`Document Citations`** (every `\cbcheck` and `\cbval` with file, line, written text, stored value, status, and `"Open in Catalog"` link, and every `\cbtable` and `\cbchart`) and **`Assets & Lineage`** (content hashes, current reviews, and upstream cone).

For units, `?tol`/`?as`/`?scale` modifiers, regression-table decorations (`\sym{***}`, standard errors in parentheses), `.tex` rendering limits, and `chartbook claims check-tex --appendix`, see {doc}`../reference/claims-and-tables`.

## Next

- {doc}`audit-a-result` — trace what every number in the paper rests on and record reviews
