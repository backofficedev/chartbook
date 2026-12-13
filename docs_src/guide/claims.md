# Checking the Numbers You Write

A report says "the 10-year yield peaked at 4.98%". Next month the data is refreshed, the peak
moves to 5.02%, and the sentence is now wrong. Nothing tells you.

A **claim** fixes that. It is a sentence, or a handful of numbers, kept in git as plain text and
tied to the code that made it. ChartBook checks every number you link to a claim, in Markdown
and in LaTeX, and stops when one no longer matches.

## A claim is a sentence

The smallest claim is just text:

```toml
[claims.trace_reporting_stable]
body = "TRACE reporting lags did not change in 2023 Q3."
```

It gets an address, `claim/trace_reporting_stable`, a page on the site, and a place in the
lineage. Numbers are optional.

## Give it numbers from your build

Most claims carry values that a script computes. Say where they live with `data_path`, and link
the numbers in `body` to them:

```toml
[claims.peak_10y]
name = "The 10-year yield's peak"
body = "The 10-year yield peaked at [4.98%](#peak) on [October 19, 2023](#peak_date)."
depends_on = ["dataframe/yields"]
data_path = "./claims/data/peak_10y.toml"
```

The build script writes the values with `claims.write`:

```python
from chartbook import claims

peak = df.sort("dgs10").tail(1)
claims.write("peak_10y", {
    "peak": claims.val(peak["dgs10"][0], unit="pct"),
    "peak_date": peak["date"][0],
})
```

which leaves a small file you commit:

```toml
peak = { value = 4.98142, unit = "pct" }
peak_date = 2023-10-19
```

`depends_on` lists what the claim was made from, each with its kind: `dataframe/yields`,
`chart/curve`, `model/forecaster`, `claim/other`, or `acme/rates:dataframe/yields` in a
dependency. It is the claim's lineage, and the audit walks it ({doc}`reviews`). Every kind of
asset takes the same key.

**Commit the claim files.** A claim's data lives in git, not in the store, so anyone with the
repository can read and check it. `chartbook run --check` fails on a claim file git does not track;
`--allow-untracked` lets you draft before committing.

## What the check says

`[4.98%](#peak)` is checked against the stored `4.98142 pct`, to the precision you wrote: two
decimals here, so anything that rounds to 4.98 passes. After a refresh that moves the peak, the
build stops:

```console
$ chartbook run
acme/rates: build
Error: acme/rates: post-build check failed:
  chartbook.toml: [claims.peak_10y] body: line 1: [4.98%](#peak): Value mismatch: prose wrote
  '4.98%', expected 5.02 pct (exact 5.0213 pct, stored 5.0213 pct). Nothing after it was run.
```

Fix the sentence, not just the number: the wording around it may need to change too. ChartBook
never rewrites your prose.

Only digits are checked. A label with no digit, `[the peak](#peak)` or `[one half](#share)`, is a
link and nothing more: the check says the value exists, not that the words match it. Write a
number you want checked in digits, `[50%](#share)`. A label that mixes digits and words
(`[about 5 percent](#peak)`) is refused: put only the number in the brackets.

`chartbook run --check` runs the same checks without building.

## Units

A unit makes the check safe across conventions. FRED stores `4.94` meaning 4.94%; CRSP stores
`0.0494` meaning the same thing. With a unit declared, ChartBook converts exactly, and refuses to
guess when there is none.

| Kind | Units |
|---|---|
| Ratios and returns | `decimal`, `pct` (or `%`), `pp`, `bps` |
| Money | `USD`, `USD:k`, `USD:M`, `USD:B`, `USD:T` (any ISO 4217 code, and `BTC`, `ETH`; currencies never convert into each other. Other capitals, `ROE` or `GDP`, are labels) |
| Counts | `count`, `count:k`, `count:M`, `count:B` |
| Time | `sec`, `min`, `hr`, `day`, `wk`; and `mo`, `qtr`, `yr`, which never convert to days |
| Test statistics | `stat` |

Any unit can be per period: `pct/mo`, `USD:B/yr`. Values in the same period convert (`pct/mo` to
`bps/mo`); different periods never do, since annualizing a return is a modeling choice. A unit
ChartBook does not know (`"index (2015=100)"`) is kept as a label and never converted.

So `[498 bps](#peak)` and `[5%](#peak)` both pass against `4.98142 pct`. A bare `[498](#peak)`
fails: with no unit written, the number is read as `pct`.

### Units on a dataframe's columns

The same units go on dataframe series, with optional bounds that `chartbook run --check` tests
against the data:

```toml
[dataframes.yields.series.dgs10]
name = "10-year yield"
unit = "pct"
range = { min = 0, max = 25 }
```

```console
$ chartbook run --check
chartbook.toml: [dataframes.yields.series.dgs10] range: column 'dgs10': value 498.142 exceeds range.max (25)
```

`bounds = "probability"`, `"correlation"` or `"nonnegative"` are shorthands. Missing values are
skipped; `NaN` and infinities fail. The old `units = "Percent"` still loads, as `pct`.

## Link from anywhere with `cb:`

Inside a claim's own `body`, `#key` names one of its values. Everywhere else (notes, site pages,
write-ups, notebook Markdown) use a `cb:` link, which can point at any asset:

```markdown
Yields topped out at [5.0%](cb:claim/peak_10y#peak?tol=0.05) in late 2023; see the [data](cb:dataframe/yields).
```

A `cb:` link names the asset's kind: `cb:dataframe/yields`, not `cb:yields`.

- A link to a claim value is checked like `#key`, and so is a link to a table's cell
  (`[0.42](cb:table/fit#ols/beta)`). `?tol=0.05` widens the match; `?as=bps` checks
  against a converted value, for a value with a declared unit; `?scale=100` checks a value with
  no unit multiplied by that number (`[42](cb:claim/fit#share?scale=100)` for a stored `0.42`).
  A value with a unit takes `?as=`, never `?scale=`.
- A link to an asset that does not exist fails the check, typo included:
  `broken cross-link 'cb:dataframe/yeilds' — dataframe 'yeilds' is not declared in pipeline 'acme/rates'.`
- The site turns each link into a link to the asset's page, and every page lists what links to it
  under **Cited by**.
- A link alone on its line with a `!` in front, `![The yield curve](cb:chart/curve)`, draws a
  chart, a table or a claim in place on the page ({doc}`tables`).

## Tables

A paper's table is a table asset, not a claim. A small CSV with a key column:

```toml
[tables.table6]
path = "./tables/table6.csv"
key_col = "portfolio"
units = { alpha = "pct/mo", t_alpha = "stat", r2 = "decimal" }
```

`table/table6#S1B1/alpha` is one cell: row `S1B1`, column `alpha`. A CSV is for a table a reader
looks at. A large table belongs in a dataframe. Tables have their own page,
{doc}`tables`.

## Checking a LaTeX paper

Wrap each number in `\cbcheck{written}{claim}`. Define the macro once, so LaTeX prints just the
number:

```latex
\newcommand{\cbcheck}[2]{#1}

The 10-year yield peaked at \cbcheck{5.02\%}{claim/peak_10y#peak} on
\cbcheck{October 19, 2023}{claim/peak_10y#peak_date}.
```

```console
$ chartbook claims check-tex paper.tex --appendix appendix.tex
OK: 2 \cbcheck citation(s) verified.
```

The second argument names its kind, `claim/...` or `table/...`; `table/table6#S1B1/alpha` checks
one cell of a table.

List the paper in `[project] tex_files = ["paper.tex"]` and `chartbook run --check` checks it too;
files it `\input`s are followed. `--appendix` writes a numbered list of every citation, in reading
order, for a fact-checker: LaTeX you can `\input` when the file ends in `.tex`, a Markdown table
otherwise.

For a table in a paper, your own script writes the `tabular`, and `[tables.*]` declares it.
ChartBook does not lay out tables. `chartbook export tex values.tex` writes a file of macros the
paper can `\input` instead: `\cbval{claim/peak_10y}{peak}` for a value, `\cbtable{table6}` and
`\cbchart{curve}` for an exhibit ({doc}`../reference/cli`).

## Reading claims

```python
from chartbook import claims

c = claims.load("peak_10y")
c["peak"].value              # 5.0213
c["peak"].as_unit("bps")     # 502.13

from chartbook import tables

tables.get("table/table6#S1B1/alpha").as_unit("bps/mo")
tables.load("table/table6").to_dataframe()    # a polars DataFrame
```

From a shell, R or Stata:

```console
$ chartbook claims get claim/peak_10y#peak --as bps
502.13
$ chartbook claims show peak_10y
$ chartbook ls claims
```

A script in another language writes claim data with `chartbook claims write NAME --set key=value`
or `--from-json FILE`.

## Claims from another pipeline, without its data

A report often cites numbers from a pipeline whose data you cannot have (WRDS, CRSP). Depend on
its claims alone:

```toml
[dependencies]
"acme/rates" = { git = "https://github.com/acme/rates", rev = "a1b2c3d", mode = "results" }
```

`chartbook pin` reads the committed claim and table files from that commit, with no build, no
store and no credentials, and pins each claim, and each table with data behind it (a `.csv`, a
`.toml` or `data`), in `chartbook.lock`. Then:

```markdown
Long rates peaked at [5.0%](cb:acme/rates:claim/peak_10y#peak?tol=0.05).
```

is checked like a local link, and `\cbcheck{5.02\%}{acme/rates:claim/peak_10y#peak}` works in LaTeX.
Asking such a dependency for a dataframe fails with a message saying to drop `mode = "results"`.
`{ path = "../rates", mode = "results" }` does the same for a folder, reading its last commit.

## Splitting claims across files

A long report can keep its claims out of `chartbook.toml`:

```toml
[project]
includes = ["./claims/*.toml"]
```

Each file holds asset tables, `[claims.<name>]` here, though any kind may go in one. Paths inside
them are relative to the pipeline's folder, where `chartbook.toml` is. A name used twice is an
error. A layout that works: `claims/*.toml` for the claims, `claims/data/` for the values your
code writes, and `reviews/` for reviews ({doc}`reviews`).

For every field, see {ref}`[claims] <config-claims>` in the configuration reference.
