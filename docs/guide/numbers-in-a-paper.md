# Keep the Numbers in Your Paper True

> "My paper says oil rose 15%. The data is refreshed, it is now 13%, and nothing tells me the sentence is wrong."

Tie each number to the data once. After that, every build checks it, in your notes, your notebooks and your LaTeX paper, to the decimals you wrote. When the data moves, you get a list of the sentences to change, each with its line and the number to write.

Start with one number. It takes a few minutes, and the rest of a paper works the same way.

## 1. Tie one number to the data

Try it first in a small folder of its own. In a project of yours, the same lines go into its `chartbook.toml` ({doc}`convert-a-project`). You need git, [uv](https://docs.astral.sh/uv/) and the `chartbook` command:

```bash
uv tool install chartbook-cli
```

Make the folder. The last line installs `chartbook`, a small package that lets your script write the number:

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

`"`build.py`"`:

```python
from datetime import date

from chartbook import claims

first, last = 70.0, 80.5  # your own calculation goes here

claims.write("price_rise", {
    "rise": claims.val((last / first - 1) * 100, unit="pct"),
    "as_of": date(2024, 2, 29),
})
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

In the brackets is what a reader sees. After it, `#rise` names the value that it is checked against.

Now build. The first time, ChartBook asks whether you trust the folder: type `y`.

```console
$ chartbook run
oil_note: build
Error: oil_note: post-build check failed:
  chartbook.toml:9: [claims.price_rise] body: [0.0%](#rise): the text says '0.0%', the data says '15.0%'.
  chartbook.toml:9: [claims.price_rise] body: [January 1, 2000](#as_of): the text says 'January 1, 2000', the data says 'February 29, 2024'.
```

This is the check at work. It names the file, the line, and what to write there. It never rewrites your sentence, since only you can tell whether the words still fit. Put the two values in:

```toml
[project]
name = "Oil Note"
tex_files = ["paper.tex"]

[scripts]
build = "python build.py && chartbook export tex chartbook-values.tex"

[claims.price_rise]
name = "How far oil rose"
body = "Oil rose [15.0%](#rise) by [February 29, 2024](#as_of)."
data_path = "claims/price_rise.toml"

[notes.summary]
name = "Summary"
path = "notes/summary.md"
```

```console
$ chartbook run
oil_note: build
Built oil_note.
Commit, then put it in your catalog, where other projects can read it too:
  chartbook snapshot
```

Your first number is tied to the data. Before you commit, give the project a front page, and say what git leaves out:

`"`README.md`"`:

```markdown
# Oil Note

How far the price of oil rose, in a note and a paper.
```

```{code-block} text
:caption: "`.gitignore`"

.venv/
```


```bash
git add .
git commit -m "The first checked number"
```

`claims/price_rise.toml` goes into git with the rest. So each change of a number shows in `git diff`, and a co-author has the numbers without the data.

## 2. Cite it in a note

The same number, in a page of text:

`"`notes/summary.md`"`:

```markdown
# Summary

Oil rose [15.0%](cb:claim/price_rise#rise) in the first two months of the year.
```

Outside the claim's own sentence, a link says which claim it means: `cb:claim/` and its name, then `#` and the value. Declare the note at the end of `chartbook.toml`:

```toml
[project]
name = "Oil Note"
tex_files = ["paper.tex"]

[scripts]
build = "python build.py && chartbook export tex chartbook-values.tex"

[claims.price_rise]
name = "How far oil rose"
body = "Oil rose [15.0%](#rise) by [February 29, 2024](#as_of)."
data_path = "claims/price_rise.toml"

[notes.summary]
name = "Summary"
path = "notes/summary.md"
```

Then `chartbook run`. Had you typed 13.4% by mistake, it would say so:

```console
$ chartbook run
oil_note: build
Error: oil_note: post-build check failed:
  notes/summary.md:3: [13.4%](cb:claim/price_rise#rise): the text says '13.4%', the data says '15.0%'.
```

A Markdown cell of a notebook takes the same link.

## 3. Cite it in a LaTeX paper

In LaTeX, you write the number in `\cbcheck`, and after it what it is checked against. The `#` is written `\#` there:

`"`paper.tex`"`:

```latex
\documentclass{article}
\usepackage[hidelinks]{hyperref}
\input{chartbook-values.tex}

\begin{document}
Oil rose \cbcheck{15.0\%}{claim/price_rise\#rise}
in the first two months of the year.
\end{document}
```

`chartbook-values.tex` is a file that ChartBook writes. It defines `\cbcheck`, so LaTeX prints the number as you typed it. Two lines of `chartbook.toml` change: `tex_files` says which paper to check, and the build writes that file as its last step:

```toml
[project]
name = "Oil Note"
tex_files = ["paper.tex"]

[scripts]
build = "python build.py && chartbook export tex chartbook-values.tex"

[claims.price_rise]
name = "How far oil rose"
body = "Oil rose [15.0%](#rise) by [February 29, 2024](#as_of)."
data_path = "claims/price_rise.toml"

[notes.summary]
name = "Summary"
path = "notes/summary.md"
```

Add what LaTeX and the build write to `.gitignore`:

`"`.gitignore`"`:

```text
.venv/
docs/

# What the build writes for the paper, and what LaTeX makes
chartbook-values.tex
paper.*
!paper.tex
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
FAIL paper.tex:6: \cbcheck{13.4\%}{claim/price_rise#rise}: the text says '13.4\%', the data says '15.0\%'.

1 of 1 \cbcheck citation failed.
```

## 4. After a data refresh

This is what it is for. Say the last price is now 79.1: change `80.5` to `79.1` in `build.py`, and build.

```console
$ chartbook run
oil_note: build
Wrote chartbook-values.tex: 2 values, 0 exhibits
Error: oil_note: post-build check failed:
  chartbook.toml:10: [claims.price_rise] body: [15.0%](#rise): the text says '15.0%', the data says '13.0%'.
  notes/summary.md:3: [15.0%](cb:claim/price_rise#rise): the text says '15.0%', the data says '13.0%'.
  paper.tex:6: \cbcheck{15.0\%}{claim/price_rise#rise}: the text says '15.0\%', the data says '13.0\%'.
```

One number changed, and each place that says it is named: the claim, the note and the paper. In a paper of yours, you now write 13.0% in all three, and build again. Here, put `80.5` back in `build.py` and build, since the last step goes on with 15.0%.

Where many are wrong, the run shows the first five, and how many more there are. `chartbook run --check` lists them all, and builds nothing. For dozens, {ref}`let your agent type them in <paper-agent>`.

**Read every sentence you change.** A slope that changed sign, or a forecast that no longer beats its benchmark, needs new words, and no check reads words.

### Find the numbers you never linked

A number is checked only where it is linked. Type it again without the link, in a section title or a caption, and the next refresh leaves it as it was. `chartbook claims unlinked` lists such numbers in the claims' text, the notes and pages, and the paper. In a longer paper:

```console
$ chartbook claims unlinked
chartbook.toml:13: [claims.curve_slope] body: 95.2 basis points: differs from claim/curve_slope#slope, now 94.83 bps (linked on line 13)
…
paper/main.tex:40: 95.2 basis points: differs from claim/curve_slope#slope, now 94.83 bps (linked on line 46)
paper/main.tex:63: 92 basis points: differs from claim/curve_slope#slope, now 94.83 bps (linked on line 80)
…

11 numbers typed without a link beside a cited value: 4 differ from it (4 files read, 30 cited numbers).
Where one is meant to be the cited value, link it as the citation is linked: the check then names it when it goes stale.
```

Read the lines that say `differs from` first. Line 40 is a section title that kept the old number. Line 63 is another quantity, a standard deviation that happens to be close, and is right as it is. Only you can tell the two apart, so this is a report and stops nothing.

Run it before you correct the linked numbers too. An unlinked copy is found by the old number that it shares with a linked one, so it is then listed however far the value has moved. So is a fall in words: `fell by 12.2%` is found by a linked `-12.2%`, whether the data now says -15% or +9.6%. {ref}`What is listed <numbers-with-no-link>` has the rule, and `--all`.

(links-in-the-pdf)=
## 5. Links in the PDF, if you want them

A reader of your PDF can click a number and see where it comes from: the claim's page in your catalog, with the exact value, the file it is in and its history.

The links need two things:

- **The `hyperref` package** in the paper, as above. Without it LaTeX makes no links, and warns of it. Its option `hidelinks` leaves out the coloured box that LaTeX draws round each link.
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

For your co-authors, {ref}`put the catalog on the web <catalog-on-the-web>`, and write its address in the build, so that every run makes the links:

```toml
[scripts]
build = "python build.py && chartbook export tex chartbook-values.tex --catalog-url https://catalog.example.com --underline-links"
```

- **For print,** write `\cbLinksfalse` after the `\input`. The same paper then has no links. `\cbUnderlinefalse` takes out only the lines.
- **Why underline?** Otherwise nothing shows a reader that the number is a link. {ref}`links-of-your-own-look` has other looks.
- **To put in a value that you did not type,** `\cbvallink{claim/price_rise}{rise}` prints the stored one, with its link. `\cbval` prints it with no link.

To see a whole paper made this way, [open the tutorial's PDF](https://backofficedev.github.io/chartbook/_static/examples/us-rates-outlook.pdf) and click an underlined number.

## When the paper grows

A second number takes the same two lines. {doc}`a-whole-paper` has what is new in a longer paper:

- {ref}`Cite a cell of a table <paper-table-cells>`
- {ref}`Cite another project's numbers <paper-other-projects>`, without its data
- {ref}`Hand a reviewer the list <paper-reviewer>` of every number, as a page or in Excel

## Good to know

- **Only the number and its unit go inside the brackets:** `[4.31%](#ten_year)`. The words around it, as in "4.31% a year", stay outside.
- **A number is checked to the decimals you wrote.** `4%`, `4.3%` and `4.31%` are all right for a stored `4.312 pct`.
- **A figure you round on purpose** says how round it is: `[2,300](#payrolls?tol=50)` for a stored `2344`. The message of the mismatch names the tolerance to write.
- **A fall** is stored with its minus, so `fell [0.3%](#change)` does not match a stored `-0.3`. Have your script write the size of the fall under a key of its own, and link that.
- **No Python?** `chartbook claims write price_rise --from-json values.json` writes the same file from an R, Stata or shell build, where `values.json` holds `{"rise": {"value": 15.0, "unit": "pct"}, "as_of": "2024-02-29"}`.

{doc}`../reference/claims-and-tables` has each way of writing a number and what the check makes of it, every message about a paper's files, units, and how tables are drawn.

## Next

- {doc}`a-whole-paper` — table cells, other projects' numbers, and a list for a reviewer
- {doc}`audit-a-result` — trace what every number in the paper rests on, and record reviews
- {doc}`catalogs-and-data` — read a co-author's results, and share yours
