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

A figure you round on purpose, `2,300` for a stored `2344`, says how round it is: `[2,300](#payrolls?tol=50)`. The message of the mismatch names the tolerance to write.

### Before the first build: placeholders

A sentence is written before its numbers exist, and a number that is not the stored one fails. So write the sentence with placeholders, in the form each number will have: `[0.0%](#ten_year)`, `[January 1, 2000](#as_of)`, `[0 bps](#half_width)`. Until the build has written the claim's data file, `chartbook run --check` says once that it is not there. The first `chartbook run` builds, and then stops on the placeholders; `chartbook run --check` lists each with the value to write, to the decimals of the placeholder:

```console
$ chartbook run --check
chartbook.toml:10: [claims.growth] body: [0.0%](#latest): Value mismatch: prose wrote '0.0%', expected 2.5 pct (exact 2.4567 pct).
chartbook.toml:10: [claims.growth] body: [January 1, 2000](#as_of): Date mismatch: prose wrote 'January 1, 2000', stored value is '2026-03-31'.
```

Write them in, as after a refresh below, and run again.

### A link that only looks like one fails

A number is checked only where its link names a value. A link that reads as a reference and is none was passed over in silence, and so was a number linked to a whole claim. Both now fail, with the form to write:

| Where | Written | To write |
|---|---|---|
| a claim's body | `[4.31%](ten_year)`: the key, with no `#` | `[4.31%](#ten_year)` |
| a claim's body or write-up | `{ten_year}` or `{ten_year:.2f}`: the key in braces, which a reader sees as they are | `[4.31%](#ten_year)` |
| a claim's body, a note, a notebook | `[4.31%](claim/forecast_band#ten_year)`: no `cb:` | `[4.31%](cb:claim/forecast_band#ten_year)` |
| a note, a notebook | `[4.31%](#ten_year)`: a key, where only a claim's own body has keys | `[4.31%](cb:claim/forecast_band#ten_year)` |
| anywhere | `[4.31%](cb:claim/forecast_band)`: the claim, and none of its values | `[4.31%](cb:claim/forecast_band#ten_year)` |
| a `.tex` file that git tracks | `\cbcheck{4.31\%}{claim/forecast_band\#ten_year}`, in a file that is not in `tex_files` and that no file there reads in | `tex_files = ["paper/outlook.tex"]` under `[project]` in `chartbook.toml` (step 4 below) |

```console
$ chartbook run --check
notes/outlook.md:5: [9.9%](claim/growth#latest): this reads as a reference, and without cb: it is no link to one: nothing is checked. Write [9.9%](cb:claim/growth#latest).
```

A link to a file that is there, to a heading of the page (`[Growth](#growth)`), to a web address or a footnote is left alone. A name mistyped, `cb:claim/grwoth#latest`, is one problem, and names the claim you may have meant. Words linked to a whole claim, `[the forecast](cb:claim/forecast_band)`, are a reference to it, and pass.

A link written in HTML, `<a href="cb:claim/forecast_band#ten_year">4.31%</a>`, is read as the Markdown link is: checked against the stored value, and refused where the Markdown link would be.

A share stored as `0.05` is checked against `5%` where its unit says so: `claims.val(0.05, unit="decimal")`. Without the unit the check fails, and says to add it.

Fix the prose, not just the number—ChartBook never rewrites your sentences.

Every command names a stale number the same way, by the file and the line it is on: `chartbook run`, `chartbook run --check`, `chartbook claims check-tex` and `chartbook audit`. They list them in one order: `chartbook.toml`, then the notes and pages, then the paper. The message gives the stored value rounded as you wrote it (`expected`), the value in full where that says more (`exact`), and the value as it is stored where its unit is another (`stored 0.6073 pp` of a slope written in bps).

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
3. Look for the copies you typed without a link, in a title or a caption, which no check reads: `chartbook claims unlinked`, below.
4. Run `chartbook run --check` again.

`expected` is null where no number would be right by itself: a unit that cannot be converted, a key that is not there, or another unit typed after the number. `fault` says which, and the message says what to do. `chartbook claims check-tex --json` and `chartbook audit --json` give the same fields.

### The unit after a number

A unit may stand in the link or right after it, and is checked in both places: `[341.2 bps](#hy)`, `[341.2](#hy) basis points`. When a provider goes from percent to basis points, the words after the link are wrong and the number may be right. The check says so, with the two ways to put it right:

```text
notes/outlook.md:12: [341.2](cb:claim/credit#hy): the text after the number says percent, and the stored value is 341.2 bps. Write basis points after it, or [3.412](cb:claim/credit#hy?as=pct).
```

So it does for `\cbcheck{341.2}{claim/credit\#hy}\%` and for `\cbval{claim/credit}{hy}\%`, which prints the stored number as it is. `chartbook lock inputs --update` says it first, where the column is another pipeline's: `the unit of 'hy' was pct and is bps`.

A fall is stored with its minus, so `fell [0.3%](#change)` does not match a stored `-0.3`. Have your script write the size of the fall under a key of its own, `decline = { value = 0.3, unit = "pct" }`, and link that.

### Numbers you typed without a link

A number is checked only where it is linked. Type it again without the link, in a section title or a caption, and the next refresh leaves it as it was while the linked one is corrected. `chartbook claims unlinked` lists such numbers in the claims' text, the notes and pages, and the paper of `tex_files`:

```console
$ chartbook claims unlinked
chartbook.toml:13: [claims.curve_slope] body: 95.2 basis points: differs from claim/curve_slope#slope, now 94.83 bps (linked on line 13)
notes/outlook.md:47: 4.26%: matches claim/curve_slope#ten_year, now 4.2631 pct (linked on line 12)
paper/main.tex:40: 95.2 basis points: differs from claim/curve_slope#slope, now 94.83 bps (linked on line 46)
paper/main.tex:63: 92 basis points: differs from claim/curve_slope#slope, now 94.83 bps (linked on line 80)
...

11 numbers typed without a link beside a cited value: 4 differ from it (4 files read, 30 cited numbers).
Where one is meant to be the cited value, link it as the citation is linked: the check then names it when it goes stale.
```

After a refresh, read the lines that say `differs from` first. Line 40 is a section title that kept the old number. Line 63 is another quantity, a standard deviation that happens to be close, and is right as it is: only you can tell the two apart, so this is a report, it exits 0, and no other command repeats it. A number written as two citations are, 2.1% for growth and for a forecast, may be a copy of either: the line names both, the one it differs from first.

A number is listed when it is written as a citation in the same file is (anywhere in the paper, for LaTeX), or has the same unit and is within 5% of the stored value. Run it before you correct the linked numbers as well: a copy is then still written as its citation is, and is listed however far the value has moved. After the correction, a copy more than 5% away is only in `chartbook claims unlinked --all`, which lists every number typed with a unit or decimals and no link. Name files to read only those: `chartbook claims unlinked paper/main.tex`.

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

Until a dependency is pinned, none of the numbers cited from it is compared with anything. `chartbook run --check` and `chartbook audit` warn of it, and the audit's first line counts them: `1 number linked in its text, 1 more not compared`.

A pin stays where it is until you move it. Where a store of yours has a snapshot of that pipeline which is newer than the commit pinned, `chartbook run` and `chartbook lock inputs` say what changed and the line that moves the pin:

```text
backofficedev/us_treasury_curve: 3 already pinned, 1 changed upstream (claim/curve_at_end)
To move the pins to what is newest:
  chartbook lock inputs --update
```

Where claims of your own rest on that pipeline, type `chartbook run` next. Until then their numbers are the ones made before the pins moved, and `chartbook run --check` and `chartbook audit` fail on the computer you build on, and say so.

Only the store is asked, never the network. A commit pushed upstream that is in no store of yours is not known of until you type `chartbook lock inputs --update`. A snapshot whose commit its owner has not pushed cannot be moved to yet, and the update says so. A dependency with a `rev` that is a tag or a commit is told nothing, since that version was chosen.

A number of that pipeline is linked with `cb:`, the pipeline's name and the claim, in a note, a notebook's Markdown and a claim's body alike:

```markdown
The 10-year yield ended the year at [4.26%](cb:us_treasury_curve:claim/curve_at_end#ten_year).
```

A table's cell is `cb:treasury_rate_forecasts:table/forecast_eval#h1/rmse`. In LaTeX the same reference goes in `\cbcheck`, as in the next step.

## 4. Export values and check your LaTeX paper

As the last step of your build, export macros for LaTeX:

```bash
chartbook export tex paper/chartbook-values.tex
```

Add `paper/chartbook-values.tex` to `.gitignore`. The build writes it, and `chartbook snapshot` refuses a build that changed a file git tracks.

In `paper/main.tex`, `\input{chartbook-values.tex}` and use:

- `\cbval{us_treasury_curve:claim/curve_at_end}{ten_year}` — inserts the stored value as it is, not rounded and with no unit (`4.2568`); only the noise of binary arithmetic is left out (`310.4` for `310.40000000000003`). It works in captions and inside siunitx's `\num`, which can round it: `\num[round-mode=places,round-precision=2]{\cbval{...}{...}}`. Use `\cbvallink{...}{...}` for a clickable catalog link when `--catalog-url` is passed to `chartbook export tex` (toggle links off for camera-ready PDFs with `\cbLinksfalse` in your preamble).
- `\cbtable{rmse_by_horizon}` — inputs the generated `.tex` table.
- `\cbchart{rmse_by_horizon}` — inserts the figure's PDF/PNG.
- `\cbcheck{3.47\%}{us_treasury_curve:claim/curve_at_end\#two_year}` — checks a number you typed in prose against its source (and links to the catalog when `--catalog-url` is set).

Add `tex_files = ["paper/main.tex"]` under `[project]` in `chartbook.toml`, and `chartbook run --check` verifies every `\cbcheck` and `\cbval` in `main.tex` and in the files it reads in, with `\input`, `\include`, `\subfile` or `\import` (or run `chartbook claims check-tex` directly):

```console
$ chartbook claims check-tex
OK: 54 \cbcheck citations verified.
```

A `.tex` file that git tracks and that uses `\cbcheck`, `\cbval`, `\cbtable` or `\cbchart` has to be one of `tex_files`, or be read in by one. Otherwise nothing checks its numbers, and they would look checked. So `chartbook run --check`, `chartbook run` and `chartbook audit` fail on it, once for the file, with the line to write, and `chartbook snapshot` warns of it:

```console
$ chartbook run --check
paper/outlook.tex:3: 2 \cbcheck citations here are not checked: the file is not in tex_files, and no file there reads it in. To check them, under [project] in chartbook.toml: tex_files = ["paper/main.tex", "paper/outlook.tex"]
```

A paper may be put together by the build: git tracks `sections/intro.tex` and others, the build writes `_output/sections_01.tex` of them, and `paper/main.tex` reads that in. The sections need not be in `tex_files`. A citation of theirs that is also in a file that is read, the same macro with the same number and the same reference, is checked there. A section the build leaves out is said, once the build has run.

In a clone that is not built yet, the files that the build writes are not there. That is a note and no failure, and until then no other `.tex` file fails for being outside `tex_files`:

```console
$ chartbook run --check
Warning: paper/main.tex reads in 6 files that git ignores and the build has not written yet, so their citations are unchecked: _output/sections_01.tex, _output/sections_02.tex, _output/t1.tex, _output/t2.tex and 2 more.
To build:
  chartbook run
```

To keep an old draft out of the check, do not track it in git, or take the macros out of it. A macro in a comment or in a `\newcommand` is no use of it, and the file `chartbook export tex` writes is passed over. A project that is not in git is checked as far as `tex_files` reaches, as before.

Where `paper/chartbook-values.tex` is older than the values it holds, the paper would print the old ones. `chartbook run --check`, `chartbook audit` and `chartbook claims check-tex` fail: run the build again. In a fresh clone the file is not there yet, and that is no failure.

If a number in `paper/main.tex` drifts from its source, the check fails with the exact line and expected value:

```console
$ chartbook claims check-tex
FAIL [4] paper/main.tex:93: \cbcheck{3.57\%}{us_treasury_curve:claim/curve_at_end#two_year}: Value mismatch: prose wrote '3.57\%', expected 3.47 pct (exact 3.4717 pct).

1 of 54 \cbcheck citations failed.
```

A slip that LaTeX would report only as an undefined macro, and a draft with a macro of your own would not report at all, fails the check as well. A `\cb…` macro that is not ChartBook's and is close to one, `\cbchek{3.47\%}{…}`, checks nothing, and the check names the one you meant:

```console
$ chartbook claims check-tex
FAIL paper.tex:2: \cbchek{7.5\%}{claim/inflation_now\#peak}: \cbchek is no macro of ChartBook's, so nothing here is checked; did you mean \cbcheck?
```

A macro the paper defines itself, or one of a package such as `changebar`, is left alone.

`chartbook claims check-tex` reads LaTeX source only. Given a Word file or a PDF, it stops and says that no number in it was checked. Given a file with no `\cbcheck` in it, it says so in place of `OK`:

```console
$ chartbook claims check-tex notes.tex
notes.tex holds no \cbcheck citation: nothing was checked.
```

That is exit code 1 where you named the file, since the check you asked for was not made, and 0 for the files of `tex_files`, where a paper may have no citation yet.

A PDF shows a link by its colour at most, and a reader cannot tell a linked number from words the paper sets in the same colour. `--underline-links` draws a line under each:

```bash
chartbook export tex paper/chartbook-values.tex --catalog-url https://catalog.example.com --underline-links
```

`\cbUnderlinefalse` in the paper takes the lines out, and `\renewcommand\cbLinkStyle[1]{\textbf{#1}}` after the `\input` gives the links a look of your own. In a citation of several words, set them with `\textbf{...}` and not `\bfseries`: each word is underlined by itself, so that the line can break, and a declaration ends with the first.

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
- **`paper/fact-check.xlsx`** (optional): contains two sheets—**`Document Citations`** (every `\cbcheck` and `\cbval` with file, line, written text, stored value, status, and `"Open in Catalog"` link, and every `\cbtable` and `\cbchart`) and **`Assets & Lineage`** (content hashes, how the reviews stand in the audit's words, and upstream cone).

For units, `?tol`/`?as`/`?scale` modifiers, regression-table decorations (`\sym{***}`, standard errors in parentheses), `.tex` rendering limits, and `chartbook claims check-tex --appendix`, see {doc}`../reference/claims-and-tables`.

## Next

- {doc}`audit-a-result` — trace what every number in the paper rests on and record reviews
