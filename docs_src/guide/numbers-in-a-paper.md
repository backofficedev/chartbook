# Keep the Numbers in Your Paper True

> "My paper says oil rose 15%. The data is refreshed, it is now 13%, and nothing tells me the sentence is wrong."

Tie each number to the data once. After that, every build checks it, in your notes, your notebooks and your LaTeX paper, to the decimals you wrote. When the data moves, you get a list of the sentences to change, each with its line and the number to write.

Start with one number. It takes a few minutes, and the rest of a paper works the same way.

## 1. Tie one number to the data

You can do this in a project of your own that has a `chartbook.toml` ({doc}`convert-a-project`). To try it apart, make a small one. You need the `chartbook` command (`uv tool install chartbook-cli`), and the small `chartbook` package for the script:

:::::{tab-set}
:sync-group: shell

::::{tab-item} macOS / Linux
:sync: bash
```bash
mkdir oil-note
cd oil-note
git init
uv venv --python 3.13
source .venv/bin/activate
uv pip install chartbook
```
::::

::::{tab-item} Windows PowerShell
:sync: powershell
```powershell
mkdir oil-note
cd oil-note
git init
uv venv --python 3.13
.venv\Scripts\Activate.ps1
uv pip install chartbook
```
::::

:::::

**Your build writes the number.** `claims.write` puts it in a small text file, with its unit:

```{literalinclude} ../_examples/oil-note/build.py
:language: python
:caption: "`build.py`"
```

**`chartbook.toml` holds the sentence.** Sentence and numbers together are a **claim**. You have not seen the numbers yet, so write placeholders, in the form that each will have:

```{code-block} toml
:caption: "`chartbook.toml`"

[project]
name = "Oil Note"

[scripts]
build = "python build.py"

[claims.price_rise]
name = "How far oil rose"
body = "Oil rose [0.0%](#rise) by [January 1, 2000](#as_of)."
data_path = "claims/price_rise.toml"
```

In the brackets is what a reader sees. After it, `#rise` names the value that it is checked against. Add a front page:

```{literalinclude} ../_examples/oil-note/README.md
:language: markdown
:caption: "`README.md`"
```

And say what git leaves out:

```{code-block} text
:caption: "`.gitignore`"

.venv/
docs/
```

Now build. The first time, ChartBook asks whether you trust the folder: type `y`.

```console
$ chartbook run
oil_note: build
Error: oil_note: post-build check failed:
  chartbook.toml:9: [claims.price_rise] body: [0.0%](#rise): Value mismatch:
      prose wrote '0.0%', expected 15.0 pct.
  chartbook.toml:9: [claims.price_rise] body: [January 1, 2000](#as_of): Date
      mismatch: prose wrote 'January 1, 2000', stored value is '2024-02-29'.
```

This is the check at work. It names the file and the line, and what to write there. It never rewrites your sentence, since only you can tell whether the words still fit. Put the two values in:

```{literalinclude} ../_examples/oil-note/chartbook.toml
:language: toml
:start-at: body =
:end-at: body =
```

```console
$ chartbook run
oil_note: build
Built oil_note.
For other pipelines to read it, commit, then:
  chartbook snapshot
```

Your first number is tied to the data. Commit it:

```bash
git add .
git commit -m "The first checked number"
```

`claims/price_rise.toml` goes into git with the rest. So each change of a number shows in `git diff`, and a co-author has the numbers without the data.

## 2. Cite it in a note

The same number, in a page of text:

```{literalinclude} ../_examples/oil-note/notes/summary.md
:language: markdown
:caption: "`notes/summary.md`"
```

Outside the claim's own sentence, a link says which claim it means: `cb:claim/` and its name, then `#` and the value. Declare the note at the end of `chartbook.toml`:

```{literalinclude} ../_examples/oil-note/chartbook.toml
:language: toml
:start-at: "[notes.summary]"
```

Then `chartbook run`. Had you typed 13.4% by mistake, it would say so:

```console
$ chartbook run
oil_note: build
Error: oil_note: post-build check failed:
  notes/summary.md:3: [13.4%](cb:claim/price_rise#rise): Value mismatch: prose
      wrote '13.4%', expected 15.0 pct.
```

A Markdown cell of a notebook takes the same link.

## 3. Cite it in a LaTeX paper

In LaTeX, you write the number in `\cbcheck`, and after it what it is checked against. The `#` is written `\#` there:

```{literalinclude} ../_examples/oil-note/paper.tex
:language: latex
:caption: "`paper.tex`"
```

`chartbook-values.tex` is a file that ChartBook writes. It defines `\cbcheck`, so LaTeX prints the number as you typed it. Two lines of `chartbook.toml` change: `tex_files` says which paper to check, and the build writes that file as its last step:

```{literalinclude} ../_examples/oil-note/chartbook.toml
:language: toml
:end-before: "[claims"
```

Add what LaTeX and the build write to `.gitignore`:

```{literalinclude} ../_examples/oil-note/.gitignore
:language: text
:caption: "`.gitignore`"
```

Build, and compile the paper as you always do:

```bash
chartbook run
pdflatex paper.tex
```

The run checked the paper too. After you edit the text, you can check it alone, without a build:

```console
$ chartbook claims check-tex
OK: 1 \cbcheck citation verified.
```

With a number that is wrong, it names the line:

```console
$ chartbook claims check-tex
FAIL [1] paper.tex:6: \cbcheck{13.4\%}{claim/price_rise#rise}: Value mismatch:
    prose wrote '13.4\%', expected 15.0 pct.

1 of 1 \cbcheck citation failed.
```

(links-in-the-pdf)=
## 4. Links in the PDF

A reader of your PDF can click a number and see where it comes from: the claim's page in your catalog, with the exact value, the file it is in and its history.

The links need two things:

- **`\usepackage{hyperref}`** in the paper, as above. Without it LaTeX makes no links, and warns of it.
- **A catalog on the web.** A PDF cannot link to a folder on your computer, so the address begins with `http://` or `https://`.

To see it work, let your own computer serve the catalog. First put the project in it, and press **Enter** at each question:

```bash
git add .
git commit -m "A paper with a checked number"
chartbook snapshot
chartbook catalog open
```

In a second terminal, serve the catalog's folder. It is served to your own computer only, until you stop it with Ctrl+C:

```bash
uv run --no-project python -m http.server -b 127.0.0.1 -d "$HOME/.chartbook/docs"
```

Back in the first, export with that address, and compile:

```bash
chartbook export tex chartbook-values.tex --catalog-url http://127.0.0.1:8000 --underline-links
pdflatex paper.tex
```

Open `paper.pdf`. The 15.0% is underlined, and a click opens this page:

```{image} ../_static/screenshots/note-claim-light.png
:alt: The claim's page in the catalog: the sentence, its two values as stored, and the note that cites it
:class: only-light cb-screenshot
:align: center
```

```{image} ../_static/screenshots/note-claim-dark.png
:alt: The claim's page in the catalog: the sentence, its two values as stored, and the note that cites it
:class: only-dark cb-screenshot
:align: center
```

For your co-authors, put the catalog where they can open it ({doc}`catalogs-and-data`), and write its address in the build, so that every run makes the links:

```toml
[scripts]
build = "python build.py && chartbook export tex chartbook-values.tex --catalog-url https://catalog.example.com --underline-links"
```

- **For print,** write `\cbLinksfalse` after the `\input`. The same paper then has no links. `\cbUnderlinefalse` takes out only the lines.
- **Why underline?** Otherwise a PDF shows a link by its colour at most, and a reader cannot tell a linked number from words set in the same colour. {ref}`links-of-your-own-look` has other looks.
- **To put in a value that you did not type,** `\cbvallink{claim/price_rise}{rise}` prints the stored one, with its link. `\cbval` prints it with no link.

The {doc}`tutorial <../tutorials/explore-a-catalog>` has a whole paper made this way. Its build makes both, `paper/main.pdf` for print and `paper/main-proofread.pdf` for review, and each number in orange is a link:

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

## 5. After a data refresh

This is what it is for. Say the last price is now 79.1: change `80.5` to `79.1` in `build.py`, and build.

```console
$ chartbook run
oil_note: build
Wrote chartbook-values.tex: 2 values, 0 exhibits
Error: oil_note: post-build check failed:
  chartbook.toml:10: [claims.price_rise] body: [15.0%](#rise): Value mismatch:
      prose wrote '15.0%', expected 13.0 pct.
  notes/summary.md:3: [15.0%](cb:claim/price_rise#rise): Value mismatch: prose
      wrote '15.0%', expected 13.0 pct.
  paper.tex:6: \cbcheck{15.0\%}{claim/price_rise#rise}: Value mismatch: prose
      wrote '15.0\%', expected 13.0 pct.
```

One number changed, and each place that says it is named: the claim, the note and the paper. Write 13.0% in all three, build again, and the project is true once more.

Where many are wrong, the run shows the first five, and how many more there are. `chartbook run --check` lists them all, and builds nothing.

**Read every sentence you change.** A slope that changed sign, or a forecast that no longer beats its benchmark, needs new words, and no check reads words.

### Let your agent do the typing

For dozens of numbers, a script or an agent can put them in. `chartbook run --check --json` gives each as data, an entry of `problems` in its `result`:

```json
{"file": "/work/oil-note/paper.tex", "line": 6, "position": 19,
 "cited": "15.0\\%", "expected": "13.0\\%", "fault": "value",
 "ref": "claim/price_rise#rise",
 "stored_value": 13.0, "stored_unit": "pct", "message": "..."}
```

`cited` is what the text has, character for character, and `expected` is the stored value written the same way: the same unit words, decimals and LaTeX, so `79 basis points` comes back as `61 basis points` and `December 31, 2025` as `March 31, 2026`. `position` is where `cited` starts on the line, counted from 1.

1. Put `expected` in place of `cited` at each `file`, `line` and `position`. On a line with several, start from the right.
2. Read every sentence that changed.
3. Look for the copies typed without a link, in a title or a caption: `chartbook claims unlinked`, below.
4. Run `chartbook run --check` again.

`expected` is null where no number would be right by itself: a unit that cannot be converted, a key that is not there, or another unit typed after the number. `fault` says which, and the message says what to do. `chartbook claims check-tex --json` and `chartbook audit --json` give the same fields.

### Find the numbers you never linked

A number is checked only where it is linked. Type it again without the link, in a section title or a caption, and the next refresh leaves it as it was. `chartbook claims unlinked` lists such numbers in the claims' text, the notes and pages, and the paper. In a longer paper:

```bash
chartbook claims unlinked
```

```text
chartbook.toml:13: [claims.curve_slope] body: 95.2 basis points: differs from
    claim/curve_slope#slope, now 94.83 bps (linked on line 13)
notes/outlook.md:47: 4.26%: matches claim/curve_slope#ten_year, now 4.2631 pct
    (linked on line 12)
paper/main.tex:40: 95.2 basis points: differs from claim/curve_slope#slope, now
    94.83 bps (linked on line 46)
paper/main.tex:63: 92 basis points: differs from claim/curve_slope#slope, now
    94.83 bps (linked on line 80)
...

11 numbers typed without a link beside a cited value: 4 differ from it (4 files
read, 30 cited numbers).
Where one is meant to be the cited value, link it as the citation is linked: the
check then names it when it goes stale.
```

Read the lines that say `differs from` first. Line 40 is a section title that kept the old number. Line 63 is another quantity, a standard deviation that happens to be close, and is right as it is. Only you can tell the two apart, so this is a report and stops nothing.

Run it before you correct the linked numbers too. A copy is then still written as its citation is, and is listed however far the value has moved. {ref}`What is listed <numbers-with-no-link>` has the rule, and `--all`.

## 6. Tables and figures

A table of results, a regression for example, is declared with the file a reader sees and the numbers behind it. This one is the tutorial paper's:

```toml
[tables.rmse_by_horizon]
name = "Table 1: forecast errors by horizon"
path = "./_output/rmse_by_horizon.tex"
data_path = "./tables/rmse_by_horizon.csv"
key_cols = ["model", "horizon"]
units = { rmse = "bps", mae = "bps" }
depends_on = ["treasury_rate_forecasts:table/forecast_eval"]
```

Any cell can be cited by its row and its column, as a claim's value is: `cb:table/rmse_by_horizon#ar1/20/rmse` in Markdown, and `table/rmse_by_horizon\#ar1/20/rmse` in LaTeX. The row is named by the `key_cols`, here a model and a horizon.

Those names take letters A to Z, digits, `.`, `_` and `-` only. Where a row is a city, a country or a firm, add a column of short codes and make that the key: `sao_paulo` in `city_id`, with `São Paulo` in `city` for people to read.

In the paper, `\cbtable{rmse_by_horizon}` puts in the table's `.tex` file, and `\cbchart{rmse_by_horizon}` the picture of the chart of that name, its PDF or PNG.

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

## 7. Cite another project's numbers without its data

Your paper may cite a number that another project computed. You need neither its data nor a build of it. Name the project, with `mode = "results"`:

```toml
[dependencies]
"backofficedev/us_treasury_curve" = { git = "https://github.com/backofficedev/us-treasury-curve", mode = "results" }
"backofficedev/treasury_rate_forecasts" = { git = "https://github.com/backofficedev/treasury-rate-forecasts", mode = "results" }
```

`chartbook lock inputs` reads only the committed claims and tables from the pinned commit: no store, no build, and no raw data needed. Then link its numbers with the project's name in front, in a note, a notebook's Markdown and a claim's body alike:

```markdown
The 10-year yield ended the year at [4.26%](cb:us_treasury_curve:claim/curve_at_end#ten_year).
```

A table's cell is `cb:treasury_rate_forecasts:table/forecast_eval#h1/rmse`. In LaTeX the same reference goes in `\cbcheck`: `\cbcheck{3.47\%}{us_treasury_curve:claim/curve_at_end\#two_year}`.

A claim of yours may rest on theirs. Say so with `depends_on`, and an audit can follow the number back:

```toml
[claims.forecast_band]
name = "A band around the twenty-day forecast"
body = "From [4.26%](#ten_year) on [December 31, 2025](#as_of), the AR(1) forecast puts the 10-year yield twenty trading days later at [4.26%](#forecast). Two root mean squared errors either side, [48 bps](#half_width), give [3.78%](#low) to [4.74%](#high)."
depends_on = ["us_treasury_curve:claim/curve_at_end", "treasury_rate_forecasts:table/forecast_eval"]
data_path = "./claims/forecast_band.toml"
```

For data of your own, it is `depends_on = ["dataframe/prices"]`.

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

**Until a dependency is pinned,** none of the numbers cited from it is compared with anything. `chartbook run --check` and `chartbook audit` warn of it, and the audit's first line counts them: `1 number linked in its text, 1 more not compared`.

**A pin stays where it is until you move it.** Where a store of yours has a snapshot of that project which is newer than the commit pinned, `chartbook run` and `chartbook lock inputs` say what changed and the line that moves the pin:

```text
backofficedev/us_treasury_curve: 3 already pinned, 1 changed upstream (claim/curve_at_end)
To move the pins to what is newest:
  chartbook lock inputs --update
```

Where claims of your own rest on that project, type `chartbook run` next. Until then their numbers are the ones made before the pins moved, and `chartbook run --check` and `chartbook audit` fail on the computer you build on, and say so.

Only the store is asked, never the network. A commit pushed upstream that is in no store of yours is not known of until you type `chartbook lock inputs --update`. A snapshot whose commit its owner has not pushed cannot be moved to yet, and the update says so. A dependency with a `rev` that is a tag or a commit is told nothing, since that version was chosen.

## 8. Hand a reviewer the list

For somebody who checks the paper number by number, write the list of its citations, as a page and as an Excel workbook:

```bash
chartbook claims check-tex --appendix notes/fact-check.md --appendix fact-check.xlsx --catalog-url https://catalog.example.com
```

- **`notes/fact-check.md`,** declared as a note (`[notes.fact_check]`), is a table on your project's site.
- **`fact-check.xlsx`** has two sheets. `Document Citations` has every `\cbcheck` and `\cbval` with file, line, written text, stored value, status, and an `Open in Catalog` link, and every `\cbtable` and `\cbchart`. `Assets & Lineage` has the content hashes, how the reviews stand in the audit's words, and what each asset was made from.

## Good to know

- **Only the number and its unit go inside the brackets:** `[4.31%](#ten_year)`. The words around it, as in "4.31% a year", stay outside.
- **A number is checked to the decimals you wrote.** `4%`, `4.3%` and `4.31%` are all right for a stored `4.312 pct`.
- **A figure you round on purpose** says how round it is: `[2,300](#payrolls?tol=50)` for a stored `2344`. The message of the mismatch names the tolerance to write.
- **A share stored as `0.05`** is checked against `5%` where its unit says so: `claims.val(0.05, unit="decimal")`. Without the unit the check fails, and says to add it.
- **A fall** is stored with its minus, so `fell [0.3%](#change)` does not match a stored `-0.3`. Have your script write the size of the fall under a key of its own, and link that.
- **No Python?** `chartbook claims write price_rise --from-json values.json` writes the same file from an R, Stata or shell build, where `values.json` holds `{"rise": {"value": 15.0, "unit": "pct"}, "as_of": "2024-02-29"}`.
- **A link that only looks like one fails,** with the form to write, so that no number merely seems checked.

{doc}`../reference/claims-and-tables` has each way of writing a number and what the check makes of it, every message about a paper's files, units, and how tables are drawn.

## Next

- {doc}`audit-a-result` — trace what every number in the paper rests on, and record reviews
- {doc}`catalogs-and-data` — put the catalog where your co-authors can open it
