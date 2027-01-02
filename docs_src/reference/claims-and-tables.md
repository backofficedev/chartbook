# Claims, Tables, and Reviews Reference

Detailed rules for units, `cb:` links, LaTeX tables and `\cbcheck`, review policies, `verified_by`, and auditor plugins. For the workflow, see {doc}`../guide/numbers-in-a-paper` and {doc}`../guide/audit-a-result`.

## Units and conversions

A declared unit lets ChartBook convert across conventions (`4.94 pct` vs `0.0494 decimal` vs `494 bps`) and refuses to guess when none is declared.

| Kind | Units |
|---|---|
| Ratios and returns | `decimal`, `pct` (or `%`), `pp`, `bps` |
| Money | `USD`, `USD:k`, `USD:M`, `USD:B`, `USD:T` (any ISO 4217 code, and `BTC`, `ETH`; currencies never convert into each other. Other capitals, `ROE` or `GDP`, are labels) |
| Counts | `count`, `count:k`, `count:M`, `count:B` |
| Time | `sec`, `min`, `hr`, `day`, `wk`; and `mo`, `qtr`, `yr`, which never convert to days |
| Test statistics | `stat` |

Any unit can be per period: `pct/mo`, `USD:B/yr`. Values in the same period convert (`pct/mo` to `bps/mo`); different periods never do, since annualizing a return is a modeling choice. A unit ChartBook does not know (`"index (2015=100)"`) is kept as a label and never converted.

### Units and bounds on dataframe columns

```toml
[dataframes.yields.series.dgs10]
name = "10-year yield"
unit = "pct"
range = { min = 0, max = 25 }
```

`bounds = "probability"`, `"correlation"`, or `"nonnegative"` are shorthands. Missing values are skipped; `NaN` and infinities fail `chartbook run --check`. The older `units = "Percent"` still loads as `pct`.

(claims-shown-by)=
## A claim that shows a chart

`shown_by` puts a chart under the sentence, with limits chosen for what it says:

```toml
[claims.slope]
body = "The curve steepened through 2026."
shown_by = [{ asset = "chart/yields", x_range = ["2024-01", "2026-12"] }]
```

| Key | Meaning |
|---|---|
| `asset` | The chart, of this project or of another: `"chart/yields"`, `"acme/rates:chart/yields"`. A table is shown whole |
| `x_range` | Where the axis begins and ends. `["2024-01", "2026-12"]` takes both months whole, `["2024"]` is all since then, `["2024", "2024"]` is 2024 alone, and `["", "2026-12"]` all until then |
| `y_range`, `y2_range` | The same of the axis on the left, and of the one on the right: `[-1, 1]`. Left out, they fit what is seen. `chartbook run --check` warns where the limits leave out a point that the claim cites |
| `caption` | The words under the chart, in place of its name |

`shown_by = ["chart/yields"]` shows it whole. The claim's page says the limits, and links to the whole chart. Limits need {ref}`a chart written as text <config-text-charts>`. On a site built with Sphinx, another project's chart is a link with the limits beside it.

In a catalog, a claim that pins an older snapshot of another project shows the chart as that snapshot had it.

- **The chart is part of what the claim says.** New limits reopen the review of its text, and not the review of how the chart is made.
- **The claim comes from it.** What a claim shows, and each asset that it cites a number of, is among what it was made from, in its lineage, on its page and in `chartbook audit`. You do not repeat it in `depends_on`.
- **It is short for a picture at the end of the text:** `![](cb:chart/yields?x_range=2024-01..2026-12)`. Type that yourself to have the chart in another place, in a claim whose text is a file (`body_path`), or in a note or a README.

## `cb:` links and query parameters

- Inside a claim's own `body`, `#key` names one of its values.
- Everywhere else (notes, site pages, write-ups, notebook Markdown), use `cb:` with the asset kind: `cb:dataframe/yields`, `cb:claim/peak_10y#peak`, `cb:table/fit#ols/beta`.
- A point of {ref}`a chart written as text <config-text-charts>` is cited by its line and its date, or the name that a bar stands over: `[4.18%](cb:chart/yields#dgs10/2026-12-31)`. A date with no point fails, and the message names the nearest ones. In the address of a time, the colons are dashes: `2026-12-31T09-30-00`. A chart that a script drew has no points to cite: put the number in a claim.
- A number linked with `cb:` in an asset's `description` is checked too. The asset's page shows a description as it is typed, so a text with links goes in `docs`.
- Another pipeline's value takes the pipeline's name first, in a claim's body too: `[4.26%](cb:rates:claim/curve_at_end#ten_year)`, or with its scope, `cb:acme/rates:claim/curve_at_end#ten_year`. The pipeline is one of `[dependencies]`, named by its key there or by its own ID: after `chartbook add acme/rates --as rates`, `cb:rates:claim/...` and `cb:acme/rates:claim/...` are the same.
- An HTML anchor is read as the Markdown link of the same address and text: `<a href="#ten_year">4.26%</a>` in a claim's own `body`, `<a href="cb:claim/peak_10y#peak">4.98%</a>` elsewhere. One in code or in a comment is no link.
- A link that reads as a reference and is none fails `chartbook run --check`, with the form to write. In a claim's body: a key with no `#` (`[9.9%](year_ago)`), and a link to a number that is no key, no file and no address. Anywhere: a reference with no `cb:` (`[9.9%](claim/growth#latest)`, `[9.9%](rates:claim/curve_at_end#ten_year)`). In a note or a notebook: a number linked to `#latest`, where the page has no such heading. A link to a file that is there, a heading of the page, a web or mail address or a footnote is not touched. An address is read as Markdown reads it: a backslash before `#` or `_` (`[9.9%](#year\_ago)`, `[9.9%](cb:claim/growth\#latest)`) is no part of it, and the number is checked.
- A number linked to a whole claim fails, since it is held to nothing: `[4.26%](cb:claim/curve)`. The message lists the claim's keys and has the link to write, `[4.26%](cb:claim/curve#ten_year)`. Words linked to a claim (`[the slope](cb:claim/curve)`) are a reference to it. In LaTeX, `\cbcheck{4.26\%}{claim/curve}` fails too.
- `chartbook audit` fails each link that `chartbook run --check` fails, wherever it is written: a claim, a note, a page of the site, the README, a notebook.
- A page that is there and cannot be read fails both: a notebook that is no whole JSON, or a page that is no UTF-8 text. So does one that a merge left git's conflict marks in (`<<<<<<<`, outside a code block), and a LaTeX file. A PDF or a Word file is no note: declare it under `[files]`.
- A name that is not declared is one problem, with the nearest name: `broken cross-link 'cb:claim/grwoth#latest' — claim 'grwoth' is not declared in pipeline 'acme/p'. Did you mean 'growth'?`
- The dollar sign may stand in the link or before it: `[$31.20](cb:claim/pay#now)`, `$[31.20](cb:claim/pay#now)`. A `$` right before a link opens no mathematics.
- `?tol=0.05` widens the numeric match tolerance.
- `?as=bps` checks against a converted value when the stored value has a unit.
- **A unit typed right after the number is checked too,** where the label has none: `[341.2](#hy) percent` fails for a stored `341.2 bps`, and `[341.2](#hy) basis points` and `[3.41](#hy?as=pct) percent` are right. So after `\cbcheck` and `\cbval`. Read are `%`, percent, per cent, pct, percentage points, pp, basis points, bps and bp for a rate, and thousand, million, billion and trillion (mn, bn, tn) for a count or an amount of money; after money, k, M, B and T too, with no space before them. A minus is not read there: write it inside the link. Only the scale is compared, so a period (`percent a year`) and percent for percentage points pass. Nothing is said for a value with no unit, or whose unit is a label ChartBook does not convert. With `--json`, `fault` is `unit` and `expected` is null, since the words or the link have to change and not the number alone.
- `?scale=100` checks a unitless value multiplied by that factor (`[42](cb:claim/fit#share?scale=100)` for a stored `0.42`). A value with a unit ChartBook converts takes `?as=`, never `?scale=`; one whose unit is a label takes `?scale=`.
- Only digits are checked; a label with no digit (`[the peak](#peak)`) checks only that the key exists. Mixing digits and words (`[about 5 percent](#peak)`) is refused, except where the stored value is that very text: a stored `"AR(1)"` is cited as `[AR(1)](#model)`. A label is read as its reader sees it: `[**5%**](#peak)` is `5%`.
- A number is checked to the decimals you wrote: `[4.3%](#peak)` passes for a stored `4.312`, and `[4.31%](#peak)` too. A negative value that rounds to zero is written with its minus or without: a stored `-0.02` is `[0.0%](#low)` or `[-0.0%](#low)`. A positive one never takes a minus. The message of a number that does not match has the one to type, as your text writes it: `the data says '0.0%'`. For a number rounded further, `[2,300](#jobs?tol=50)` for a stored `2344`, give the tolerance: the message of a round figure that does not match names it (`If '2,300' is a round figure, say how round it is: ?tol=50 after the key.`).
- `chartbook run --check` lists the numbers that do not match. `chartbook docs build` builds the site all the same, and warns of how many there are.
- A standalone `![Caption](cb:chart/curve)` embeds a chart, table, or claim in place (up to 50 embeds per page; notes cannot be embedded).

### A link that only looks like one

A number is checked only where its link names a value. A link that reads as a reference and is none fails, with the form to write:

| Where | Written | To write |
|---|---|---|
| a claim's body | `[4.31%](ten_year)`: the key, with no `#` | `[4.31%](#ten_year)` |
| a claim's body or write-up | `{ten_year}` or `{ten_year:.2f}`: the key in braces, which a reader sees as they are | `[4.31%](#ten_year)` |
| a claim's body, a note, a notebook | `[4.31%](claim/forecast_band#ten_year)`: no `cb:` | `[4.31%](cb:claim/forecast_band#ten_year)` |
| a note, a notebook | `[4.31%](#ten_year)`: a key, where only a claim's own body has keys | `[4.31%](cb:claim/forecast_band#ten_year)` |
| anywhere | `[4.31%](cb:claim/forecast_band)`: the claim, and none of its values | `[4.31%](cb:claim/forecast_band#ten_year)` |
| a `.tex` file that git tracks | `\cbcheck{4.31\%}{claim/forecast_band\#ten_year}`, in a file that is not in `tex_files` and that no file there reads in | `tex_files = ["paper/outlook.tex"]` under `[project]` in `chartbook.toml` |

```console
$ chartbook run --check
notes/outlook.md:5: [9.9%](claim/growth#latest): this reads as a reference, and without cb: it is no link to one: nothing is checked. Write [9.9%](cb:claim/growth#latest).
```

A link to a file that is there, to a heading of the page (`[Growth](#growth)`), to a web address or a footnote is left alone. Words linked to a whole claim, `[the forecast](cb:claim/forecast_band)`, are a reference to it, and pass.

### Before the first build

Until the build has written a claim's data file, `chartbook run --check` says once that it is not there, and compares no number of the claim. The first `chartbook run` builds, and then stops on the numbers that are not the stored ones. So a sentence can be written before its numbers exist, with a placeholder in the form each will have: `[0.0%](#ten_year)`, `[January 1, 2000](#as_of)`, `[0 bps](#half_width)`. The message gives the value to write, to the decimals of the placeholder.

### The unit after a number

A unit may stand in the link or right after it, and is checked in both places: `[341.2 bps](#hy)`, `[341.2](#hy) basis points`. When a provider goes from percent to basis points, the words after the link are wrong and the number may be right. The check says so, with the two ways to put it right:

```text
notes/outlook.md:12: [341.2](cb:claim/credit#hy): the text after the number says percent, and the stored value is 341.2 bps. Write basis points after it, or [3.412](cb:claim/credit#hy?as=pct).
```

So it does for `\cbcheck{341.2}{claim/credit\#hy}\%` and for `\cbval{claim/credit}{hy}\%`, which prints the stored number as it is. `chartbook lock inputs --update` says it first, where the column is another pipeline's: `the unit of 'hy' was pct and is bps`.

To write `$8.1 billion`, with the word, put the sign and the word outside the link: `$[8.1](cb:claim/debt#total?as=USD:B) billion`, or `\$\cbcheck{8.1}{claim/debt#total?as=USD:B} billion` in LaTeX. With the sign in the link, the scale is a letter in it too, as in `[$8.1B](cb:claim/debt#total)`. For `[$3.1](cb:claim/debt#total) billion` and a stored `4.2e9` in USD, the check says to write `[$4.2B](cb:claim/debt#total)`. A `?tol=` is read in the unit of the number, so with one the check says in words what to change, and gives no link to copy.

(a-value-with-no-unit)=
### A stored value with no unit

A share stored as `0.1432` is checked against `14.3%` where its unit says so: `claims.val(0.1432, unit="decimal")`. Without the unit nobody can tell whether it is a share or a percent. The check then offers no number to type. It says how to store the unit:

```text
notes/outlook.md:12: [12.0%](cb:claim/credit#recovery): the text says '12.0%', and the stored value is 0.1432, with no unit. If it is a share, store it with one: { value = 0.1432, unit = "decimal" }. If it is in percent: unit = "pct".
```

For a cell of a table it gives the line for its column: `units = { recovery = "decimal" }`. For a value stored with more beside it, such as its standard error, it says what to add there: `add unit = "decimal" to recovery, beside its value`. Once the unit is stored, the check says what to type.

A fall is stored with its minus, so `fell [0.3%](#change)` does not match a stored `-0.3`. Have your script write the size of the fall under a key of its own, `decline = { value = 0.3, unit = "pct" }`, and link that. Of a point of a chart, write the change with its sign: `a change of [-0.3 percentage points](cb:chart/rates#slope/2026-12)`.

## How a number is written

A written number is right when the stored value, in the unit written, is within half a unit of the last place written: `4.26%`, `4.3%` and `4%` are all right for a stored `4.2568 pct`. A value exactly half way is right both ways, since programs differ on it: for `2.675`, a person and Excel write `2.68`, and Python, R and Stata `2.67`. A value that rounds to zero is `0.0%`, and where it is negative `-0.0%` is right too: both for `-0.04 pct`, and only `0.0%` for `0.04 pct`.

What `chartbook run --check` makes of each way to write a value in a Markdown link (in `\cbcheck`, `%` is `\%` and `$` is `\$`). "Refused" is a way of writing that is not read, whatever is stored: put the words outside the brackets. "Not checked" has no digit, so only the key is looked for.

| Written | Stored | It is |
|---|---|---|
| `4.26%`, `4.26 %`, `4.26 percent`, `4.26 pct`, `4.26 pp`, `4.26 percentage points`, `4.26` | `4.2568 pct` | right |
| `426 bps`, `426bp`, `426 basis points`, `0.0426 decimal` | `4.2568 pct` | right |
| `4.36%`, `4.26 bps`, `0.0426`, `$4.26` | `4.2568 pct` | wrong |
| `4.26 per cent`, `4.26 p.p.`, `4.26% a year`, `about 4.26%`, `>4%`, `4.2–4.3%`, `4.2 to 4.3 percent`, `4.26 ± 0.1` | `4.2568 pct` | refused |
| `~4%`, `≈4%` | `4.2568 pct` | refused without `?tol=` |
| `$1.2T`, `$1,200B`, `$1.2 T`, `1.2 USD:T`, `1.2` | `1.2 USD:T` | right |
| `$1.2`, `$1.2M`, `€1.2T` | `1.2 USD:T` | wrong |
| `$1.2 trillion`, `$1.2tn`, `1.2 trillion`, `USD 1.2T`, `US$1.2T`, `($1.2T)` | `1.2 USD:T` | refused |
| `1,234.5`, `1234.5`, `1,234.50`, `1,234`, `1,235` | `1234.5` | right |
| `1 234,5`, `1.234,5`, `1234,5`, `1 234.5`, `1'234.5` | `1234.5` | refused |
| `-0.3`, `−0.3`, `- 0.3`, `-0.30` | `-0.3` | right |
| `0.3`, `+0.3` | `-0.3` | wrong |
| `(0.3)`, `–0.3`, `-.3` | `-0.3` | refused |
| `0.0%`, `0%`, `-0.0%`, `-0%` | `-0.04 pct` | right |
| `0.0%`, `0%` | `0.04 pct` | right |
| `-0.0%`, `-0%` | `0.04 pct` | wrong |
| `0.001`, `0.0010`, `0.00` | `0.001` | right |
| `1e-3`, `.001`, `1×10^-3` | `0.001` | refused |
| `3`, `3.0`, `3.00` | `3` | right |
| `2.67`, `2.68`, `2.7`, `3` | `2.675` | right |
| `2x`, `2×`, `2 times`, `2nd`, `1/2`, `2:1`, `½` | `2` | refused |
| `two`, `twice`, `the second` | `2` | not checked |
| `4.3%`, `4.3 bps`, `$4.3B`, `4.3` | `4.3` | right |
| `5%` | `0.05` | wrong |
| `5%`, `500 bps`, `0.05` | `0.05 decimal` | right |
| `December 31, 2025`, `31 December 2025`, `Dec 31, 2025`, `Dec. 31, 2025`, `2025-12-31` | `2025-12-31` | right |
| `December 2025`, `Dec 2025`, `2025-12`, `Q4 2025`, `2025Q4`, `2025 Q4`, `2025` | `2025-12-31` | right |
| `December 30, 2025`, `January 2026`, `Q3 2025`, `2026`, `31` | `2025-12-31` | wrong |
| `12/31/2025`, `31/12/2025`, `31.12.2025`, `December 31st, 2025`, `December 31 2025`, `Q4`, `4Q25`, `FY2025`, `year-end 2025` | `2025-12-31` | refused |
| `December`, `year end` | `2025-12-31` | not checked |
| `AR(1)` | `"AR(1)"` | right |
| `AR(2)`, `1` | `"AR(1)"` | wrong |

A value stored with no unit, as `4.3` is here, is matched as the bare number under any unit written. `[policy.units] require_units = true` (below) refuses a claim or a table without units.

A number that is wrong is named by its file and line, in the same words by `chartbook run`, `chartbook run --check`, `chartbook claims check-tex` and `chartbook audit`. They are listed in one order, in `--json` too: `chartbook.toml` (and the files it includes), then the notes and pages by the names of their files, then the paper, each from its first line to its last.

```text
notes/yield_outlook.md:7: [79 bps](cb:us_treasury_curve:claim/curve_at_end#slope_10y_2y): the text says '79 bps', the data says '61 bps' (exactly 0.6073 pp).
```

What `the data says` in quotes is what to type there, as it stands: in the unit, to the decimals and in the form of your text, `4.37\%` in LaTeX and `March 31, 2026` for a date written so. In parentheses is the stored value, where it tells you more: digits that were rounded away, or the day of a quarter. Where nothing you could type would be right, as for a `5%` whose stored `0.05` {ref}`has no unit <a-value-with-no-unit>`, the message has `the stored value is 0.05, with no unit` in its place, and what to do. A stored number is shown without the noise of binary arithmetic: `3.5746`, where a script left `3.5746000000000007`. `chartbook claims get` and `--json` give it with every digit. With `--json` each has `cited`, the text as written, and `expected`, the stored value written the same way (`61 bps`), at its `file`, `line` and `position`: {doc}`../guide/numbers-in-a-paper` says how to bring a paper up to date with them, and {doc}`json` has every key.

(numbers-with-no-link)=
### Numbers with no link

`chartbook claims unlinked [PATHS...]` lists the numbers typed without a link that sit beside a cited value, by file and line, each with the citation, the value stored now, and whether the number matches it. It reads what `chartbook run --check` reads and each asset's `name`, which is the title of its page, or only the files you name, and a LaTeX file that is named is read whether or not `tex_files` has it. It exits 0 whatever it finds, and warns of a page it could not read, and of citations with no stored value, as before the first build. {doc}`../guide/numbers-in-a-paper` says when to use it.

- **Beside a cited value** is a number that a citation in the same file writes too, to the same decimals and in the same unit; or one in the unit of a citation, within 5% of the value stored for it. With no unit it must have as many decimals as the citation. Or it is a citation's number without its minus, as a fall in words is: `fell by 12.2%` beside a linked `-12.2%`, which the line says with `linked on line 6 as -12.2%, with the other sign`. It matches while `-12.2%` would. Written as several citations are that hold different values, it may be a copy of any: up to three are named, one it differs from first, and all are in `also_beside` with `--json`. In a table only the first counts, since the rows of a column are often close to each other. For LaTeX, the citations are those of the whole paper.
- **Before or after a correction.** A copy is written as its citation is until the citation is corrected, and so is listed however far the value has moved. After the correction, a copy more than 5% away is only in `--all`. `chartbook snapshot` looks too, and warns: a pipeline with no build script, or one built another way and snapshotted with `--as-is`, never passes `chartbook run`.
- **`--all`** lists every number typed with a unit, with decimals or with grouped thousands (`1,250`).
- **Never listed:** years, dates and counts; the number of a table, a figure or a section; what is in code, mathematics, a comment, an address, a label or a reference, a link or a citation; the list of references; a LaTeX length; and a file that the build or `chartbook export tex` writes.
- **`--json`** gives each with `file`, `line`, `position`, `typed`, and `beside`, with `ref`, `stored_value` and `matches`: {doc}`json`.

(findings-as-data)=
### The findings as data

`chartbook run --check --json` gives each number that is wrong as an entry of `problems` in its `result`, for a script or an agent that types the new ones in:

```json
{"file": "/work/oil-note/paper.tex", "line": 6, "position": 19,
 "cited": "15.0\\%", "expected": "13.0\\%", "fault": "value",
 "ref": "claim/price_rise#rise",
 "stored_value": 13.0, "stored_unit": "pct", "message": "..."}
```

`cited` is what the text has, character for character, and `expected` is the stored value written the same way: the same unit words, decimals and LaTeX, so `79 basis points` comes back as `61 basis points` and `December 31, 2025` as `March 31, 2026`. `position` is where `cited` starts on the line, counted from 1.

`expected` is null where no number would be right by itself: a unit that cannot be converted, a key that is not there, or another unit typed after the number. `fault` says which, and the message says what to do. `chartbook claims check-tex --json` and `chartbook audit --json` give the same fields.

(pins-of-cited-numbers)=
### Numbers of another project

`chartbook lock inputs` reads the claims and tables of a dependency with `mode = "results"` from the commit it pins: no store, no build and no raw data.

**Until a dependency is pinned,** none of the numbers cited from it is compared with anything. `chartbook run --check` and `chartbook audit` warn of it, and the audit's first line counts them: `1 number linked in its text, 1 more not compared`.

**A pin stays where it is until you move it.** Where a store of yours has a snapshot of that project which is newer than the commit pinned, `chartbook run` and `chartbook lock inputs` say what changed and the line that moves the pin:

```text
backofficedev/us_treasury_curve: 2 changed upstream (claim/curve_at_end, table/year_end_yields)
To move the pins to what is newest:
  chartbook lock inputs --update
```

Where claims of your own rest on that project, type `chartbook run` next. Until then their numbers are the ones made before the pins moved, and `chartbook run --check` and `chartbook audit` fail on the computer you build on, and say so.

Only the store is asked, never the network. A commit pushed upstream that is in no store of yours is not known of until you type `chartbook lock inputs --update`. A snapshot whose commit its owner has not pushed cannot be moved to yet, and the update says so. A dependency with a `rev` that is a tag or a commit is told nothing, since that version was chosen.

## Tables: display, data, and `.tex` limits

A table can declare a display file (`path = "./_output/t2.tex"`), structured data in git (`path = "./tables/summary.csv"` or `.toml`), or both (`path` + `data_path` or `[tables.t2.data]`).

When another pipeline depends on a table that has data, its `chartbook.lock` names three things: the table's data, its display file and its preview, each by its hash. `tables.path("acme/paper:table/t2")` gives the display file the lockfile names. If the store does not have that file, or has it with other bytes, it stops and says what to do. Nothing else does: `tables.load` still reads the data, and `chartbook run` and `chartbook snapshot` print a warning and go on. `chartbook lock inputs --check` exits 1 when the pinned file can still be recovered, or the pin itself is broken (its commit is gone from git, or git holds another file there). It warns when only a new drawing exists or could be made. A display file drawn again over the same data does not change the table's own hash: `chartbook lock inputs` says it changed upstream, and `--update` moves to it. A read of the data compares names and sizes; `chartbook lineage --rehash` reads every byte. For a `git` dependency, or one with `mode = "results"`, a display file that git ignores is named only where your store has a snapshot of the pinned commit that holds it.

- `tables.write` writes a `.toml` data file or a `.csv` keyed by one `key_col`. A `.csv` keyed by several `key_cols` is written by your own script (`df.write_csv(tables.data_path("summary"))`).
- Addressing a cell: `table/t2#ols/beta` (or `table/t2#ols/beta/se` for a standard error) in `.toml`; `table/summary#full/1/mean` in `.csv` with `key_cols = ["sample", "horizon"]`.
- **`.tex` rendering limits:** ChartBook reads `tabular`, `tabularx`, `longtable`, `threeparttable`, booktabs rules, `\multicolumn`, `\multirow`, siunitx columns, `\sym{***}` stars, captions, and table notes without TeX installed. It does not read `tblr` (tabularray; use `output = "latex_tabular"` in `modelsummary`). Files are bounded to 512 KB, 500 rows, and 50 columns; `\input` and `\include` inside a table file are not followed. A cell with a command of two or more arguments that ChartBook does not know, `\cbval` among them, leaves the whole table undrawn: write the number with `\cbcheck` instead, or give the table a `preview_path`, which is shown in its place.

## LaTeX checking: `\cbcheck`, decorations, and `export tex`

In LaTeX, `\cbcheck{written}{ref}` checks `written` against a claim value, a table cell or a point of a chart (`claim/...`, `table/...` or `chart/...`). `\#`, `\_` and `\&` inside `ref` are read as `#`, `_` and `&`.

Common regression-table decorations are stripped when parsing `written`:

| Written | Read as |
|---|---|
| `.42`, `{0.42}`, `\num[round-precision=2]{0.42}` | 0.42 |
| `{-}.42`, `-.42`, `$-0.42$` | −0.42 |
| `0.42\sym{***}`, `0.42$^{***}$`, `\mathbf{0.42}^{***}`, `0.42**`, `0.42\tnote{a}`, `.42\dagger` | 0.42 (stars noted) |
| `(0.08)`, `{(0.08)}`, for a `/se` part | 0.08 |

`\sym{...}` and `\textsuperscript{...}` are read as decorations only for stars, daggers, or a single note letter (`\textsuperscript{a}`). A value with stars whose `p_value` is above 0.10 produces a warning (not a failure).

- **Checking and fact-checking workbooks:** `chartbook claims check-tex paper.tex --appendix appendix.tex --appendix fact-check.xlsx --catalog-url https://catalog.example/` checks all `\cbcheck` citations and writes numbered fact-checker appendices: LaTeX (`.tex`), Markdown (`.md`), or a styled Excel IV&V / legal sign-off workbook (`.xlsx`) with `Document Citations` and `Assets & Lineage` sheets and clickable catalog links. Listing `tex_files = ["paper/main.tex"]` in `[project]` makes `chartbook run --check` check them automatically.
- **A macro that is nearly ChartBook's fails.** ChartBook's macros are `\cbcheck`, `\cbval`, `\cbvallink`, `\cbtable`, `\cbchart`, `\cbfigure`, `\cbnotes`, `\cbchecklink`, `\cbclaimsappendix` and the `\cbLinks` switch. Another `\cb…` macro fails the check where its name is close to one of these (`\cbchek`, `\cbvall`) or it is given a reference (`\cbnumber{claim/fit\#beta}`), unless the paper or a `.sty` or `.cls` file beside it defines it. Those of `changebar` (`\cbstart`, `\cbend`) are known.
- **The `#` of a reference** is written `\#`. A bare `#` is read too, and the export defines both, but LaTeX stops at a bare one inside a caption or a heading.
- **Only LaTeX source is read.** A file whose name ends as that of a Word, PowerPoint or Excel file or a PDF does, or whose content is not text, is refused: `paper.docx is a Word file, and check-tex reads LaTeX source (.tex): no number in it was checked.` A number outside LaTeX goes in a note, which `chartbook run --check` checks. A text file with another ending that holds `\cbcheck` is read as before.
- **When there is nothing to check,** the answer is not `OK`: `paper.tex holds no \cbcheck citation: nothing was checked.` The exit code is 1 where the files were named on the command line, and 0 for the files of `tex_files` (a paper may have no citation yet; `chartbook run --check` passes). A file with `\cbval`, `\cbtable` or `\cbchart` and no `\cbcheck` has those checked, and says how many. With `--json`: `citation_count`, and `tex_files`, the files read.
- **Which files are read:** the paper, and what it reads in with `\input`, `\include`, `\subfile`, `\import`, `\subimport` or `\InputIfFileExists`, and the file of a table it puts in with `\cbtable`. Paths are looked for as LaTeX does, from the main file's folder, and for an imported file from its own folder first. A section listed in `tex_files` by itself (a file with no `\documentclass`) reads its own files in from the folder of the paper listed beside it. Comments, `verbatim`, and what follows `\end{document}` or `\endinput` are skipped.
- **A file with citations that `tex_files` does not reach fails.** A `.tex` file that git tracks in the project's folder and that uses `\cbcheck`, `\cbval`, `\cbvallink`, `\cbtable` or `\cbchart` is one of `tex_files`, a table's file, or read in by one of them; otherwise its numbers are not checked. `chartbook run --check`, `chartbook run` after its build and `chartbook audit` fail on it, once for the file, at the line of its first citation: `paper/outlook.tex:3: 2 \cbcheck citations here are not checked: the file is not in tex_files, and no file there reads it in. To check them, under [project] in chartbook.toml: tex_files = ["paper/outlook.tex"]` (with `--json`, `fault` is `unlisted`). Where several files are outside it, each line lists them all, without those that another of them reads in. `chartbook snapshot` warns of it. Not counted: a citation that a file that is read has too (the same macro and the same arguments), as where a build puts tracked sections together into the file the paper reads in; a file git does not track, a macro in a comment, in `verbatim` or in a definition, the file `chartbook export tex` writes, a file that is not text, a file below a folder with a `chartbook.toml` of its own, and any file of a project that is not in git. There is no setting to switch this off: an old draft stays out by not being tracked, or by having no macro. While an `\input` names a file that is not there, what the paper reads is not known whole, and no file fails for this.
- **A macro of your own round `\cbcheck`,** `\newcommand{\chk}[2]{\cbcheck{#1}{claim/fit\##2}}`, is not read: what you give to `\chk` is not checked, and a note says so. Write `\cbcheck` where the number is.
- **When a file is not there:** `\input{sections/intro}` or `\input{intro.tex}` fails the check. There is only a note, and the citations in the file are not checked, where git ignores the file (the build has not written it yet) or the project is not in git, the path is made of a macro (`\input{\PathToOutput/t.tex}`; list that file in `tex_files`), or the file is outside the project. A file the paper itself asks about first (`\IfFileExists`) never fails, nor does a bare name such as `\input{intro}`, which LaTeX may find elsewhere. The files that a build writes and has not written yet are one note, with how many there are, the first few, and `chartbook run`, the line that writes them; with `--json`, `warnings` has a text for each, with its file and line. After a `chartbook run` whose build did not write them, the note says that.
- **Exporting macros:** `chartbook export tex paper/chartbook-values.tex` writes `\cbval{claim/...}{key}`, `\cbvallink{claim/...}{key}`, `\cbtable{...}`, `\cbchart{...}`, `\cbfigure{...}` and `\cbnotes{...}` macros for `\input` in LaTeX. It draws the charts written as text first. Of their points, the file holds those that the paper cites: after you cite a new one, export again. Pass `--catalog-url https://catalog.example/` to enable clickable `\href` links in `\cbvallink` and `\cbcheck` (toggleable in LaTeX with `\cbLinkstrue` / `\cbLinksfalse`; `\cbval` stays purely expandable). `--underline-links` draws a line under each linked number, in the link's colour (`\cbUnderlinetrue` / `\cbUnderlinefalse`; `\cbLinkStyle` is the macro each link's text is set in, to redefine). (With `--json`, `chartbook claims check-tex` lists each citation with its `macro`: `cbcheck`, `cbval`, `cbtable` or `cbchart`. See {doc}`json`.)
- **Splitting manifests:** `[project] includes = ["./claims/*.toml"]` lets you split asset declarations across TOML files; paths inside them remain relative to the pipeline folder.

### A paper's files, and what the check says of them

`tex_files = ["paper/main.tex"]` under `[project]` names the paper. The check reads it and the files it reads in. A `.tex` file that git tracks and that cites, and that is reached from nowhere, fails once for the file, with the line to write:

```console
$ chartbook run --check
paper/outlook.tex:3: 2 \cbcheck citations here are not checked: the file is not in tex_files, and no file there reads it in. To check them, under [project] in chartbook.toml: tex_files = ["paper/main.tex", "paper/outlook.tex"]
```

To keep an old draft out of the check, do not track it in git, or take the macros out of it.

A paper may be put together by the build: git tracks `sections/intro.tex` and others, the build writes `_output/sections_01.tex` of them, and `paper/main.tex` reads that in. The sections need not be in `tex_files`. A citation of theirs that is also in a file that is read, the same macro with the same number and the same reference, is checked there. A section the build leaves out is said, once the build has run.

In a clone that is not built yet, the files that the build writes are not there. That is a note and no failure, and until then no other `.tex` file fails for being outside `tex_files`:

```console
$ chartbook run --check
Warning: paper/main.tex reads in 6 files that git ignores and the build has not written yet, so their citations are unchecked: _output/sections_01.tex, _output/sections_02.tex, _output/t1.tex, _output/t2.tex and 2 more.
To build:
  chartbook run
```

Add the file that `chartbook export tex` writes to `.gitignore`: the build writes it, and `chartbook snapshot` refuses a build that changed a file git tracks. Where it is older than the values it holds, the paper would print the old ones. `chartbook run --check`, `chartbook audit` and `chartbook claims check-tex` fail then: run the build again. In a fresh clone the file is not there yet, and that is no failure.

A slip that LaTeX would report only as an undefined macro, and a draft with a macro of your own would not report at all, fails the check as well:

```console
$ chartbook claims check-tex
FAIL paper.tex:2: \cbchek{7.5\%}{claim/inflation_now\#peak}: \cbchek is no macro of ChartBook's, so nothing here is checked; did you mean \cbcheck?
```

(links-of-your-own-look)=
### The values and the links of a paper

- **`\cbval`** gives the stored value as it is, not rounded and with no unit (`4.2568`). Only the noise of binary arithmetic is left out (`310.4` for `310.40000000000003`). It works in captions and inside siunitx's `\num`, which can round it: `\num[round-mode=places,round-precision=2]{\cbval{...}{...}}`.
- **`\cbvallink`** is the same value with a link to the catalog, where `--catalog-url` was given to `chartbook export tex`. `\cbcheck` links the number you typed.
- **Links need `hyperref`.** Where the export has links and the paper does not load `\usepackage{hyperref}`, the numbers are printed with no link, and LaTeX warns: `Package chartbook Warning: No number is linked: add \usepackage{hyperref} to the preamble.`
- **`--catalog-url`** is the address of a catalog's site on the web ({ref}`how to put it there <catalog-on-the-web>`), and begins with `http://` or `https://`. Given a folder or a `file://` address, which a PDF cannot open, `chartbook export tex` and `chartbook claims check-tex` stop, and print the lines that serve your catalog's site on your own computer, to try the links there. Each link is that address and the page of the claim or the table: `https://catalog.example.com/#/p/oil_note/claim/price_rise?part=rise`.
- **A look of your own:** `\renewcommand\cbLinkStyle[1]{\textbf{#1}}` after the `\input`. In a citation of several words, set them with `\textbf{...}` and not `\bfseries`: each word is underlined by itself, so that the line can break, and a declaration ends with the first.

(paper-figure-macros)=
### The figures of a paper

| Macro | It prints |
|---|---|
| `\cbchart[width=3in]{yields}` | The picture alone. A chart written as text is as wide as the text if you give no width |
| `\cbnotes{yields}` | The note and the line of sources, to go under a picture in a figure of your own |
| `\cbfigure[width=3in]{yields}` | The whole figure: the chart's `name` as its caption, the label `fig:yields`, the picture, the note and the sources. As wide as the text, if you give no width |

The note is the chart's `caption`, printed as you typed it, and the sources are {ref}`the same line as on the site <config-chart-sources>`. All three take a chart that a script drew too, where it has a picture that LaTeX can read.

- **As a claim shows it:** each of the three takes `claim/NAME` too, and prints the chart with {ref}`the limits of that claim <claims-shown-by>`: `\cbfigure{claim/slope}`, with the label `fig:claim/slope`. Of a claim that shows several charts, `claim/slope/2` is the second.
- **A figure across two columns** is one of your own, `\begin{figure*}`, with `\cbchart` and `\cbnotes` in it. `\cbfigure` is a whole figure and goes in no other.
- **After a change of a name, a caption or a source,** export again. Until then `chartbook run --check` says that the paper's file has the old words.
- **The paper needs `\usepackage{graphicx}`.** Without it LaTeX stops and says so.
- **Put `chartbook export tex` in your build,** before LaTeX runs, so that the paper has the charts of the data it was built from.
- **Another project's chart** is printed through a claim of yours that shows it: `shown_by = ["acme/rates:chart/yields"]`, then `\cbfigure{claim/NAME}`.
- **A chart that cannot be drawn** of its data is left out of the file, and LaTeX stops where the paper has it.

## Reading claims, tables and charts from Python or CLI

```python
from chartbook import charts, claims, tables

c = claims.load("peak_10y")
c["peak"].value          # 5.0213
c["peak"].as_unit("bps") # 502.13

tables.get("table/table6#S1B1/alpha").as_unit("bps/mo")
tables.load("table/table6").to_dataframe()  # a polars DataFrame, where the data is a .csv

charts.get("chart/yields#dgs10/2026-12-31").value   # 4.18
charts.load("chart/yields")["dgs10"].values         # every point of one line, by its date
```

CLI commands: `chartbook ls claims`, `chartbook claims show <name>`, `chartbook claims get claim/<name>#<key> --as bps`, `chartbook claims write`, `chartbook ls tables`, `chartbook tables show <name>`, `chartbook tables get table/<name>#<row>/<col>`, `chartbook tables write`, `chartbook charts get chart/<name>#<line>/<date>`, `chartbook charts draw`.

(review-policies)=
## Reviews: scopes, policies, `verified_by`, and auditors

| `--scope` | Of | Says | Ends when |
|---|---|---|---|
| `method` | dataframes, tables, charts, models, notebooks, claims | it is made the right way | what `chartbook.toml` declares of it changes, or the code it names. Never when its data is refreshed: the method makes the numbers |
| `text` | claims, notes, files | what is written is right, the typed numbers included | a word or a typed number of it changes, or a typed number is no longer the stored one |

A claim takes both, so `chartbook review add claim/x` with no `--scope` stops and prints the two lines to type. Of anything else there is one, and `--scope` may be left out.

- **What a method is:** what the asset's entry declares: `depends_on`, `units`, `bounds`, `verified_by`, the format of the data, a table's key columns, and its write-up (`docs`). Where its data comes from (`sources`, `providers`, `pull_method`) is part of it, and so is a field of your own. Never the data, a path, or `publish`, `keep` and `lock`; and never what only describes it: `name`, `description`, `tags`, `aliases`, `collection`, `maintainer`, `license` and its dates, `restrictions`, who to ask for access. Change those and no reviewer is called back. Of a claim it is all of that and not its sentence (`body`), which its text review reads. In a write-up, a number that is a link to its value (`[4.26%](cb:claim/curve#ten_year)`) is left out, since you type it again at each refresh; the link's key stays in, and so does every word.
- **What a method is, of {ref}`a chart written as text <config-text-charts>`:** all that the chart prints too: its name, and the name and unit of each line, also where the dataframe's entry gives them. So a review of the chart ends when its dataframe calls a column by another name or unit, and a review of the dataframe does not end for a name.
- **What a text is:** a claim's `body` as it is typed, each number in it too, and the file of a note or of a `[files.x]`. `4.4%` for `4.37%` is another text. A stored value that moves and still rounds to the number that is typed changes no text. Nor does git, which ends the lines of a file its own way on Windows: a review given there holds on every computer. A file that is not text is reviewed by its bytes.
- **A wrong number is nobody's to approve.** While a number typed in a claim or a note is not the stored one, a text review of it is out of date (`it says “175,000” and the data says “142,000”`) and a new approval is refused; a rejection is not. `chartbook review ls` begins with such numbers. Type the number again, and the text can be reviewed. The same holds where the number that is cited is gone, because its column, its row or its date was taken out. In a dependency's claim its owner types it, and you pin the new version.
- **A sign-off.** A review of a note is the sign-off of that document. It does not notice new numbers in a table or a chart that the note draws: those are made by a method, which has a review of its own. Nor does it notice new words in a claim that the note draws: the reader of that claim is called back.
- **What neither covers:** a title (`name`), how a printed table is laid out, previews.
- **Its code, where the asset names it** (`code`, {ref}`config-code`; it is optional): a method review then covers those files, and ends when one of them changes, a comment in it too. The audit says which: `src/payrolls.py changed since`, `src/pull_cpi.py was added`, `src/old.py is gone`, and prints the `git diff` that shows it. An asset that names code for the first time asks for its method reviews again, once: `its code was named since`.

- **Where reviews live:** `./reviews/<asset>.toml` by default (or `[project] reviews`: e.g., `reviews = ["./audit/*.toml"]` writes `./audit/<asset>.toml`). Files are append-only in git and never change the asset's own hash.
- **A review says what it was given for.** `chartbook review add` writes it beside the hash: of a method `reviewed_definition`, what was declared, and with named code `code_named`, `code_hash`, `reviewed_code` (each file with its hash, where they are at most 50) and `at_commit`; of a text `reviewed_body`, the sentence, where it is short, and `reviewed_text`, the numbers it shows, or of a note `at_commit`. Once the review is out of date, `chartbook audit`, `chartbook review ls`, `chartbook get-docs` and every site say in the same words what changed: `it said “175,000” and says “142,000”`; `it is made from dataframe/monthly too`. The hash alone decides whether the review holds.
- **Who records one.** At a terminal, the reviewer is the name git has for you, or the one in `--set reviewer=NAME`, and the review is marked `reviewer_type = "human"`. Away from a terminal (an agent, a script, CI) the reviewer has to be named, `--set reviewer=NAME`, and the review is marked `reviewer_type = "ai"` unless you give another word of your own. Refused there: the name git has for you, a name that has a person's review in this project, and `reviewer_type=human`. A `reviewer_type` that is not `human` is beside the name wherever a review is shown: `codex (ai, approved)`, `Max (manual, approved)`.
- **Who is the same reviewer.** One name, in whatever capitals, and one sort: a person and a program are two reviewers even with one name, so what an agent records takes the place of nothing that a person said. A review with no `reviewer_type`, written by hand or by a ChartBook from before 0.9.2, is taken for a person's. If a program gave it, write `reviewer_type = "ai"` in it. `min_count` counts a name once, whichever sort.
- **What is left to review.** `chartbook review ls` lists the reviews that are out of date with none current in their place, those that a rule below asks for and nobody gave, and last those whose reviewer did not approve, with the reason. Whoever writes a rejected text changes it first. A rejected method waits for its reviewer to approve it, since ChartBook cannot tell that it was mended where no code is named: the list prints the line, and `chartbook review add` offers it to that reviewer alone. Where a rule asks for two approvals (`min_count = 2`), who has given one is not asked again, and is told how many wait for someone else. An asset nobody reviewed and no rule asks about is not on it. `chartbook review add` with no asset goes through the list one at a time; `--scope` picks a part of it. What a rule asks of a role, or was reviewed in one before, is left out, and counted at the end, until `--set role=ROLE` says that the role is yours.
- **Reviews recorded before 0.9.2** had other scopes, and are read as they were. `definition` counts as a method review, and ends by its old rule: when the definition it names changes, the sentence of a claim included. `value` of a claim, a note or a file counts as a text review, and ends when its data or its definition changes. `value` of a table, a dataframe, a chart or a model was of the data itself: it is shown as `numbers reviewed` (or `file reviewed`), ends when the data changes (of a model, its scores too), and no new one can be made, since the method covers the numbers. One of a dependency's model that was pinned by its commit ends when the pin is made again: `its pin had no scores when it was reviewed`. A `definition` review of a note or a file is history: it is shown, and never asked for again.
- **Which fields a review has:** any you like, and each is shown. ChartBook reads `verdict` (what a policy matches and what gives the line its mark), `reviewer`, `role` and `reviewed_at`. A name that is nearly one of these, `verdit`, is said by `chartbook run --check` and by `chartbook review add`, and so is `status = "approved"` in a review written by hand with no `verdict`.
- **Which review is a person's last word:** the one with the latest `reviewed_at`, whatever its time zone. One written by hand may leave its moment open, with no `reviewed_at`, a day alone, or a time with no zone. It is then after the reviews above it in its file and before those below, as far as their times allow. So a rejection added below an approval takes it back. Where that does not settle it, as between two files, the approval counts as the earlier: give both a time with a zone, `2026-12-01T10:00:00Z`. A `reviewed_at` that is no date (`yesterday`) is refused, by `chartbook review add` and by every command that reads the file; `chartbook review add` writes the time it is where you give none.
- **Policies (`[[policy.reviews]]` and `[policy.units]`):** a review rule counts approvals. A rejection, a review with no verdict, or a verdict in a word of your own meets a rule only where the rule's `match` names that verdict. Where a project has no `[policy]`, the rules of your computer's catalog hold, for the badges of its pages too. The pages of one snapshot follow the project's own rules. A rule with no `reviewer_type` in its `match` is met by an AI's approval too: write `match = { reviewer_type = "human" }` where you mean a person. An approval with changes or conditions (`accepted with changes`, `ok but ...`, `approved pending ...`) is no approval. A review from before 0.9.2 does not say whether it was by a person, so it does not meet such a rule: one typed at a terminal does.
- **A review of an asset that is not there** counts for nothing: a typo in `asset`, an asset renamed or removed since, in this project or in a dependency (one that `chartbook.lock` does not pin). `chartbook audit` and `chartbook run --check` fail and name the file, and `chartbook review ls` lists it.
- **What to do with such reviews.** After a rename, correct their `asset` lines. If the asset is gone, delete its file in `reviews/`, or its entries where the file has those of others too. Each such asset is one line of the audit, and `chartbook run` says how many there are.
- **Which verdicts are approvals:** an approval is a verdict that begins with a word of approval (`approved`, `accepted`, `passed`, `verified`, `confirmed`, `checked`, `replicated`, `reproduced`, `cleared`, `signed off`, `ok`, `lgtm`) and says nothing that negates or qualifies it. `Approved: all good` and `approved (second pass)` are approvals: what follows a colon, a dash or a comma, or stands in brackets, is a comment, and is read by the same rule. `approved in principle`, `approved pending the fix`, `Approved: but fix the unit`, `checked and wrong` and `approved - not the footnote` are none. In doubt, a verdict is no approval. `chartbook audit` and `chartbook review ls` name each verdict that begins as an approval and is not counted as one, once, with the words that take it back (`--json`: `verdicts_not_counted`). A plain `--verdict approved` counts.

```toml
[[policy.reviews]]
kinds = ["table", "claim"]
scope = "method"
label = "The lead approved how it is made"
match = { reviewer_type = "human", role = "lead" }

[[policy.reviews]]
kinds = ["claim"]
scope = "text"
match = { reviewer_type = "human" }
label = "A person read every claim"

[[policy.reviews]]
kinds = ["note"]
scope = "text"
match = { reviewer_type = "human", role = "signoff" }
label = "The document is signed"

[policy.units]
require_units = true  # or ["claims", "tables"]
```

- **Dependencies (`[policy.dependencies]`):**
  - `reviews = "own"` (default): only reviews in this repository count; review dependency assets locally with `chartbook review add dep:claim/name --scope text --verdict approved`.
  - `reviews = "adopt"`: adopt current reviews from the dependency's pinned commit or snapshot. Its code is read there too: when the pin moves to a version whose named code changed, the method review is out of date and says which file.
  - Whole-dependency review: `chartbook review add acme/rates --verdict approved --set reviewer=desk` vouches for all of `acme/rates` at the pinned commit/snapshot.

- **Automated verifiers (`verified_by`):**

```toml
verified_by = [
    { tool = "pytest", target = "tests/test_spreads.py::test_bounds" },
    { tool = "command", run = "Rscript tests/check_spreads.R" },
    { tool = "lean", file = "proofs/Bounds.lean", theorem = "spread_nonneg" },
]
```

  `chartbook run --check` verifies the files exist; `chartbook audit --run-verifiers` executes them (only in trusted folders; dependency verifiers are never run). A `pytest` verifier runs in the Python ChartBook runs in. Where ChartBook was installed by itself (`uv tool install`, `pipx` or `uvx`), it runs in the project's `.venv` or pixi environment, else in the one you have active.

- **Things that share a source.** `Note: claim/both rests on things that share a source, so those do not confirm each other.` is no failure. Two claims it is made from rest on the same dataframe, say: that they agree is one piece of evidence, not two. `chartbook audit claim/both` names the source.

- **Auditor plugins:** Packages can register `chartbook.auditors` entry points, run via `chartbook audit --auditor NAME` or enabled in `~/.chartbook/settings.toml` (`[auditors] enabled = ["my_auditor"]`). A plugin has to be in the environment ChartBook runs in: `uv tool install chartbook-cli --with my-auditor`.
