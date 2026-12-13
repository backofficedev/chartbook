# Tables, Live Notes and a Paper's Numbers

A results table is often the thing a paper is built around: a regression written by `esttab`,
`modelsummary` or `pandas.to_latex`, or a summary table your script saves as HTML. ChartBook
keeps such a table as an asset of its own, shows it on the site without TeX installed, checks
the numbers in it, and lets a note or a paper use it where it is.

## Three ways to declare a table

A table always has a `path`. What else it has decides what ChartBook can do with it.

**A display file alone.** The exhibit your script writes, as it is:

```toml
[tables.t2]
path = "./_output/t2.tex"          # or .html, .md, .png, .svg, .pdf
preview_path = "./_output/t2.png"  # optional: a picture for a paper or a card
```

**Data alone.** A small `.csv` or `.toml` file that is the table, committed in git:

```toml
[tables.summary]
path = "./tables/summary.csv"
key_cols = ["sample", "horizon"]   # or key_col = "sample"; the columns whose values name a row
units = { mean = "pct", n = "count" }
```

A `.toml` table holds groups of values, as a claim's data does:

```toml
# tables/fit.toml
[ols]
beta = { value = 0.42, se = 0.08, p_value = 0.001, n = 1200 }
r2 = 0.31
```

**Both.** The display file, and the numbers behind it in `data_path` (or inline under
`[tables.t2.data]`):

```toml
[tables.t2]
path = "./_output/t2.tex"
data_path = "./tables/t2.toml"
depends_on = ["dataframe/panel"]
```

Your script writes the data with `chartbook.tables`:

```python
from chartbook import tables

tables.write("t2", {"ols": {"beta": tables.val(fit.params["x"], se=fit.bse["x"], p_value=fit.pvalues["x"])}})
```

`tables.write` writes a `.toml` data file (`data_path`, or a `.toml` `path`), or a `.csv` keyed by
one `key_col`. A `.csv` keyed by several `key_cols` is refused: write that file with your own
script (`df.write_csv(tables.path("summary"))` for a table whose `path` is the `.csv`), or keep
the table's data in a `.toml` file instead.

It reads it back, here or in another pipeline, with `tables.load("t2")`, `tables.get("table/t2#ols/beta")`
or `tables.path("t2")` for the display file. On the command line: `chartbook ls tables`,
`chartbook tables show t2`, `chartbook tables get table/t2#ols/beta`, `chartbook tables write`.

**Addressing one value.** After `#` comes where the value is: a group and a value in a `.toml`
table (`table/t2#ols/beta`, its standard error `table/t2#ols/beta/se`), or a row and a column in a
`.csv` table. The row is named by its key: with `key_col = "sample"`, `table/summary#full/mean`;
with `key_cols = ["sample", "horizon"]`, one part for each key column, in their order, then the
column: `table/summary#full/1/mean` is the `mean` of the row whose `sample` is `full` and whose
`horizon` is `1`. The same address works in `tables.get`, `chartbook tables get`, a
`[..](cb:table/summary#full/1/mean)` link and `\cbcheck`.

**Commit the data files.** A table's `.csv`, `.toml` and `data_path` live in git, like a claim's;
`chartbook run --check` fails on one git does not track (`--allow-untracked` while drafting).
The display file can be built and ignored by git: it is kept in the store with each snapshot.

## A `.tex` table on the site, with no TeX

ChartBook reads a `.tex` table itself, with no TeX installation: `tabular`, `tabularx`,
`longtable`, `threeparttable`, booktabs rules, `\multicolumn`, `\multirow` (kableExtra's
`\multirow{-2}` too), siunitx columns, `\sym{***}` stars, a caption and table notes. It does not
read `tblr` (tabularray), which current `modelsummary` writes by default: ask it for a `tabular`
with `output = "latex_tabular"`, or use kableExtra's `tabular` output. The site draws it as a table, its math with KaTeX
(React) or MathJax (Sphinx). The MkDocs site shows a cell's math as its TeX source, unless the
site configures MathJax or Arithmatex itself.

What it reads is bounded: a file of at most 512 KB, 500 rows and 50 columns. It never follows
`\input` or `\include`. A table it cannot read is not drawn: its page shows its data, if it has
any, and its file's name.

An `.html` table is shown in a sandboxed frame, as a chart is. On a site built from a store, every
`.html` chart and table is copied with a content-security policy at its start: it can draw, and
run its own scripts, but it can fetch nothing from the web.

## Checking the numbers in a table

`\cbcheck{value}{ref}` in a `.tex` table checks a number against a claim or a table, as it does in
a paper ({doc}`claims`). Written by a regression package, a value usually carries decorations;
these are read as the number they show:

| Written | Read as |
|---|---|
| `.42`, `{-}.42`, `{0.42}`, `\num[round-precision=2]{0.42}` | 0.42, −0.42 |
| `0.42\sym{***}`, `0.42$^{***}$`, `\mathbf{0.42}^{***}`, `0.42**`, `0.42\tnote{a}`, `.42\dagger` | 0.42 (stars noted) |
| `(0.08)`, `{(0.08)}`, for a `/se` part | 0.08 |

`\sym{...}` and `\textsuperscript{...}` are read as decorations only when they hold stars, daggers
or one note letter (`\textsuperscript{a}`); `10\textsuperscript{3}` is not a plain number, and fails.
A zero keeps the value's sign: `-0.0` for −0.04, never `0.0`. Digits grouped by commas start
with 1 to 3 digits, never 0: `0,500` is refused, not read as 500.

A value with stars whose `p_value` is above 0.10 is a warning: the stars say more than the data.
`chartbook run --check`, `chartbook claims check-tex` and `chartbook audit` say it, and none of them
fails for it.

```latex
beta & \cbcheck{.42\sym{***}}{table/t2\#ols/beta} \\
     & \cbcheck{(0.08)}{table/t2\#ols/beta/se} \\
```

`\#` and `\_` in a reference are read as `#` and `_`, so a reference survives `tabularx` and
`\caption`. `chartbook run --check` reads the `.tex` files of every table after the files
`[project] tex_files` lists, in that order. On the site, each checked cell shows what it was
checked against when you hover over it.

## Live notes: an asset drawn in place

A picture whose address is `cb:` draws the asset itself, when it stands alone on its line:

```markdown
The curve inverted in mid-2022.

![The 10-year minus 2-year spread](cb:chart/spread)

![Table 2: the baseline regression](cb:table/t2)
```

An embed draws the whole asset: a chart as on its page; a table from its `.tex`, its file, or
its data; a claim as its values. The caption is the picture's text, linked to the asset's page.
Anywhere else (in a sentence, a heading or a table cell) the same picture is a link, and so is
every embed past the fiftieth that a page draws. Only charts, tables and claims are drawn and
count toward the fifty.

A value is linked, not embedded: write `[0.42](cb:claim/fit#beta)` or
`[1.25](cb:table/t2#full/1/mean)`. On the site the link goes to the value's row on the asset's
page, and hovering over it shows the value and its unit.

A note has nothing to draw, and `chartbook run --check` refuses an embed of one
(`![…](cb:note/method)`). Link it instead: `[the method](cb:note/method)`.

This works in a README, a note, a site page, a write-up and a notebook's Markdown, on the React,
Sphinx and MkDocs sites. An embed of an asset that does not exist fails `chartbook run --check`,
as a `cb:` link does.

## Values in a LaTeX paper: `chartbook export tex`

A paper can take its numbers from the pipeline rather than from a typed copy:

```bash
chartbook export tex paper/chartbook-values.tex
```

writes one file of macros: every value of this pipeline's claims and structured tables, and
every value of another pipeline's that the paper cites, read through `chartbook.lock`:

```latex
\input{chartbook-values.tex}
...
The fit is $R^2 = \cbval{claim/fit}{r2}$, with \num{\cbval{table/t2}{ols/n}} firms.
\cbtable{t2}
\cbchart[width=0.8\textwidth]{yields}
```

`\cbval{asset}{part}` expands to the value, so it works inside `\num`, a caption or a footnote,
with babel and the `underscore` package. A name the export does not have stops the paper with
an error naming it. `\cbtable` inputs a table's `.tex` (or includes its picture) and `\cbchart` a
chart's `preview_path`, by paths relative to the paper's folder (`--relative-to` to say another).
An HTML table with no preview stops the paper where it is used, and the export says so. A table of
data alone (a `.csv` or `.toml` `path`) has its values in the export and no `\cbtable`; the export
says so only if the paper cites one with `\cbtable`.

A `.tex` table that checks its numbers with `\cbcheck` compiles as it is: the export defines
`\cbcheck{value}{ref}` inside `\cbtable` to print the value, unless the paper defines it itself
(before or after it inputs the export).

The file is a build output, made by the build: end the build script with the export, so that
`chartbook run` writes it after the values it holds.

```python
# the last step of src/build.py, or a task at the end of dodo.py
import subprocess
subprocess.run(["chartbook", "export", "tex", "paper/chartbook-values.tex"], check=True)
```

Commit it or let git ignore it, as you do other outputs. Where the paper is in `[project] tex_files`
and the file is not there yet (a fresh clone, with the export ignored by git), `chartbook run --check`
fails nothing for it: it warns that `\input{chartbook-values.tex}` names a file git ignores and the
build has not written yet, that the citations in it are unchecked, and names the export command
that writes it. An `\input` of any other project file that is not there, a misspelled
`\input{sections/intor}`, fails `chartbook run --check`, `chartbook claims check-tex` and
`chartbook audit --check`. An `\input` of a file outside the project is never read, and warned of. Nothing about the export needs
TeX installed until you compile the paper.

## Auditing a table

`chartbook audit table/t2` reports a table's checks, reviews, upstream claims with no review and
expired licenses, as `chartbook claims audit` does for claims; with no target it audits every
claim and table. `chartbook audit --impact dataframe/panel` lists the claims and tables
downstream of an asset, and the `\cbcheck` citations of them in your papers ({doc}`reviews`).

## Tables from another pipeline

A dependency's structured tables are pinned in `chartbook.lock` with its claims. A dependency
with `mode = "results"` pins only its claims and structured tables, from git at the pinned
commit, with no build and no store: for a paper that cites a pipeline whose data it cannot have
({doc}`depending-on-pipelines`). A table whose display file git ignores has no display there:
`tables.path()` says so, and its data still reads.
